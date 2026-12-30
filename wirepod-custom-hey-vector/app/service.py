from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

from .config import PLUGIN_NAME, HeySettings
from .listener import WakeWorker
from .models import ModelStore
from .recognizer import load_vosk_model

logger = logging.getLogger(__name__)


class HeyVectorService:
    def __init__(
        self,
        *,
        core_url: str,
        grpc_adapter_url: str,
        sr_url: str,
        store: ModelStore,
        transport: httpx.BaseTransport | None = None,
        stream_transport: httpx.BaseTransport | None = None,
        trigger_transport: httpx.BaseTransport | None = None,
        poll_interval: float = 2.0,
        load_model: Callable[[Path], Any] = load_vosk_model,
        open_stream: Callable[[str], Iterator[bytes]] | None = None,
        trigger: Callable[[str, str], Any] | None = None,
        session_factory: Callable[[Any, str], Any] | None = None,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._grpc_adapter_url = grpc_adapter_url.rstrip("/")
        self._sr_url = sr_url.rstrip("/")
        self._store = store
        self._transport = transport
        self._stream_transport = stream_transport
        self._trigger_transport = trigger_transport
        self._poll_interval = poll_interval
        self._load_model = load_model
        self._open_stream = open_stream or self._default_open_stream
        self._trigger = trigger or self._default_trigger
        self._session_factory = session_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._worker_stop: threading.Event | None = None
        self._worker_key: tuple[Any, ...] | None = None
        self._model: Any | None = None
        self._model_path: str | None = None
        self._waiting_reason = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="hey-vector-supervisor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._stop_worker()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.reconcile()
            except Exception as exc:  # noqa: BLE001 - supervisor must survive transient errors
                logger.warning("hey-vector reconcile failed: %s", exc)
            self._stop.wait(self._poll_interval)

    def reconcile(self) -> None:
        settings = self._load_settings()
        if not self._store.is_downloaded(settings.model):
            reason = f"model {settings.model} is not downloaded yet; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            self._stop_worker()
            return
        model_path = self._store.model_dir(settings.model)
        esn = self._resolve_robot(settings.robot)
        if not esn:
            reason = "no active robot found; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            self._stop_worker()
            return
        self._waiting_reason = ""
        key = (
            settings.model,
            str(model_path),
            esn,
            settings.wake_phrase,
            settings.input_gain,
            settings.cooldown_sec,
        )
        if (
            self._worker_thread is not None
            and self._worker_thread.is_alive()
            and self._worker_key == key
        ):
            return
        self._stop_worker()
        model = self._ensure_model(settings.model, model_path)
        stop_event = threading.Event()
        worker = WakeWorker(
            esn=esn,
            model=model,
            phrase=settings.wake_phrase,
            open_stream=self._open_stream,
            trigger=self._trigger,
            input_gain=settings.input_gain,
            cooldown_sec=settings.cooldown_sec,
            session_factory=self._session_factory,
            stop_event=stop_event,
        )
        thread = threading.Thread(
            target=worker.run,
            name=f"hey-vector-listener-{esn}",
            daemon=True,
        )
        self._worker_stop = stop_event
        self._worker_thread = thread
        self._worker_key = key
        thread.start()
        logger.info(
            "listening for '%s' on %s (model %s)",
            settings.wake_phrase,
            esn,
            settings.model,
        )

    def _stop_worker(self) -> None:
        if self._worker_stop is not None:
            self._worker_stop.set()
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=2)
        self._worker_stop = None
        self._worker_thread = None
        self._worker_key = None

    def _ensure_model(self, model_id: str, model_path: Path) -> Any:
        path_text = str(model_path)
        if self._model is not None and self._model_path == path_text:
            return self._model
        self._model = None
        self._model_path = None
        logger.info("loading vosk model %s from %s", model_id, model_path)
        model = self._load_model(model_path)
        self._model = model
        self._model_path = path_text
        return model

    def _load_settings(self) -> HeySettings:
        url = f"{self._core_url}/api/plugins/{PLUGIN_NAME}/options"
        with httpx.Client(transport=self._transport, timeout=10.0) as client:
            response = client.get(url)
        if response.status_code >= 400:
            raise RuntimeError(f"core returned {response.status_code} for plugin options")
        payload = response.json()
        values = payload.get("values") if isinstance(payload, dict) else None
        return HeySettings.from_values(values if isinstance(values, dict) else {})

    def _resolve_robot(self, configured: str) -> str:
        if configured:
            return configured
        with httpx.Client(transport=self._transport, timeout=10.0) as client:
            response = client.get(f"{self._core_url}/api/robots")
        if response.status_code >= 400:
            return ""
        payload = response.json()
        if not isinstance(payload, list):
            return ""
        robots = [item for item in payload if isinstance(item, dict)]
        for robot in robots:
            if robot.get("status") == "active" and isinstance(robot.get("esn"), str):
                return str(robot["esn"])
        for robot in robots:
            esn = robot.get("esn")
            if isinstance(esn, str) and esn:
                return esn
        return ""

    def _default_open_stream(self, esn: str) -> Iterator[bytes]:
        timeout = httpx.Timeout(connect=10.0, read=None, write=10.0, pool=10.0)
        with httpx.Client(
            transport=self._stream_transport,
            timeout=timeout,
        ) as client:
            with client.stream(
                "GET",
                f"{self._grpc_adapter_url}/audio/stream",
                params={"esn": esn},
            ) as response:
                if response.status_code >= 400:
                    raise RuntimeError(
                        f"grpc-adapter audio stream returned {response.status_code}"
                    )
                for chunk in response.iter_raw():
                    if chunk:
                        yield chunk

    def _default_trigger(self, esn: str, phrase: str) -> None:
        with httpx.Client(transport=self._trigger_transport, timeout=10.0) as client:
            response = client.post(
                f"{self._sr_url}/listen",
                json={"esn": esn, "wake_phrase": phrase},
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"wirepod-sr listen returned {response.status_code}: {response.text}"
            )
