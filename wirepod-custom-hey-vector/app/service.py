from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

from .config import PLUGIN_NAME, HeySettings
from .config import robot_ssh_url as default_robot_ssh_url
from .listener import WakeWorker
from .models import ModelStore
from .recognizer import load_vosk_model

logger = logging.getLogger(__name__)

SSH_PLUGIN = "wirepod-robot-ssh"
WAKEWORD_ANIM_SET_URL = (
    "http://127.0.0.1:8889/consolevarset"
    "?key=SuppressTriggerResponse&value={value}"
)
WAKEWORD_ANIM_GET_URL = (
    "http://127.0.0.1:8889/consolevarget?key=SuppressTriggerResponse"
)
WAKEWORD_ENGINE_SET_URL = (
    "http://127.0.0.1:8888/consolevarset"
    "?key=RespondsToTriggerWord&value={value}"
)
WAKEWORD_ENGINE_GET_URL = (
    "http://127.0.0.1:8888/consolevarget?key=RespondsToTriggerWord"
)
BUTTON_PRESS_URL = (
    "http://127.0.0.1:8889/consolevarset?key=FakeButtonPressType&value=1"
)
WAKEWORD_RETRY_SEC = 30.0
WAKEWORD_CHECK_SEC = 15.0


class HeyVectorService:
    def __init__(
        self,
        *,
        core_url: str,
        grpc_adapter_url: str = "",
        robot_ssh_url: str | None = None,
        store: ModelStore,
        transport: httpx.BaseTransport | None = None,
        stream_transport: httpx.BaseTransport | None = None,
        poll_interval: float = 2.0,
        load_model: Callable[[Path], Any] = load_vosk_model,
        open_stream: Callable[[str], Iterator[bytes]] | None = None,
        trigger: Callable[[str, str], Any] | None = None,
        session_factory: Callable[[Any, str], Any] | None = None,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._grpc_adapter_url = grpc_adapter_url.rstrip("/")
        self._robot_ssh_url = (robot_ssh_url or default_robot_ssh_url()).rstrip("/")
        self._store = store
        self._transport = transport
        self._stream_transport = stream_transport
        self._poll_interval = poll_interval
        self._load_model = load_model
        self._open_stream = open_stream or self._default_open_stream
        self._trigger = trigger or self._trigger_wake_word
        self._session_factory = session_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._worker_stop: threading.Event | None = None
        self._worker_key: tuple[Any, ...] | None = None
        self._model: Any | None = None
        self._model_path: str | None = None
        self._waiting_reason = ""
        self._wakeword_state: tuple[str, bool] | None = None
        self._wakeword_initialized = False
        self._wakeword_retry_at = 0.0
        self._wakeword_checked_at = 0.0
        self._wakeword_lock = threading.Lock()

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
        with self._wakeword_lock:
            state = self._wakeword_state
            self._wakeword_state = None
            self._wakeword_initialized = False
            self._wakeword_retry_at = 0.0
            self._wakeword_checked_at = 0.0
        if state is not None and state[1]:
            try:
                self._apply_wakeword_suppression(state[0], False)
                logger.info("standard wake word enabled again on %s", state[0])
            except Exception as exc:  # noqa: BLE001 - shutdown must not fail on SSH errors
                logger.warning(
                    "failed to restore standard wake word on %s: %s", state[0], exc
                )

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.reconcile()
            except Exception as exc:  # noqa: BLE001 - supervisor must survive transient errors
                logger.warning("hey-vector reconcile failed: %s", exc)
            self._stop.wait(self._poll_interval)

    def reconcile(self) -> None:
        settings = self._load_settings()
        esn = self._resolve_robot(settings.robot)
        if settings.native_porcupine:
            if not esn:
                reason = "no active robot found; waiting"
                if reason != self._waiting_reason:
                    logger.info(reason)
                    self._waiting_reason = reason
                self._stop_worker()
                return
            self._waiting_reason = ""
            self._sync_default_wakeword(esn, False)
            self._stop_worker()
            return
        if not self._store.is_downloaded(settings.model):
            reason = f"model {settings.model} is not downloaded yet; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            if esn:
                self._sync_default_wakeword(esn, False)
            self._stop_worker()
            return
        if not esn:
            reason = "no active robot found; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            self._stop_worker()
            return
        self._waiting_reason = ""
        self._sync_default_wakeword(esn, settings.disable_default_wakeword)
        model_path = self._store.model_dir(settings.model)
        key = (
            settings.model,
            str(model_path),
            esn,
            settings.wake_phrase,
            settings.input_gain,
            settings.cooldown_sec,
            settings.noise_suppression,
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
            noise_suppression=settings.noise_suppression,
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

    def _exec_ssh(self, esn: str, command: str) -> dict[str, Any]:
        url = (
            f"{self._core_url}/api/plugins/{SSH_PLUGIN}/methods/exec_command"
        )
        with httpx.Client(transport=self._transport, timeout=20.0) as client:
            response = client.post(
                url,
                json={"esn": esn, "command": command, "timeout": 10},
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"core returned {response.status_code} for {SSH_PLUGIN}: "
                f"{response.text[:300]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("core returned invalid SSH plugin response") from exc
        if isinstance(payload, dict) and "status_code" in payload:
            status_code = payload.get("status_code")
            if isinstance(status_code, int) and status_code >= 400:
                raise RuntimeError(
                    f"{SSH_PLUGIN} returned {status_code}: {payload.get('body')}"
                )
            body = payload.get("body")
        else:
            body = payload
        if not isinstance(body, dict):
            raise TypeError("SSH plugin returned unexpected response")
        if body.get("ok") is not True or int(body.get("exit_code", 1)) != 0:
            detail = body.get("stderr") or body.get("detail") or body
            raise RuntimeError(f"SSH command failed: {str(detail)[:300]}")
        return body

    def _apply_wakeword_suppression(self, esn: str, suppress: bool) -> None:
        # SuppressTriggerResponse silences the voice wake word inside vic-anim
        # before it reaches the engine, so the rear button keeps working.
        # RespondsToTriggerWord must stay true: the button emits a fake trigger
        # word, and setting it to false disables the button as well.
        anim_value = "true" if suppress else "false"
        command = (
            "printf 'engine='; "
            f"curl -sS --max-time 5 '{WAKEWORD_ENGINE_SET_URL.format(value='true')}'; "
            "printf '\\nanim='; "
            f"curl -sS --max-time 5 '{WAKEWORD_ANIM_SET_URL.format(value=anim_value)}'"
        )
        self._exec_ssh(esn, command)

    def _read_wakeword_matches(self, esn: str, suppress: bool) -> bool:
        anim_expected = "true" if suppress else "false"
        command = (
            "printf 'engine='; "
            f"curl -sS --max-time 5 '{WAKEWORD_ENGINE_GET_URL}'; "
            "printf '\\nanim='; "
            f"curl -sS --max-time 5 '{WAKEWORD_ANIM_GET_URL}'"
        )
        body = self._exec_ssh(esn, command)
        stdout = str(body.get("stdout") or "").lower().replace("<br>", " ")
        normalized = " ".join(stdout.split())
        return (
            "engine=true" in normalized
            and f"anim={anim_expected}" in normalized
        )

    def _sync_default_wakeword(self, esn: str, suppress: bool) -> None:
        with self._wakeword_lock:
            now = time.monotonic()
            state = self._wakeword_state
            if now < self._wakeword_retry_at:
                return
            if state is not None and state[1] and state[0] != esn:
                try:
                    self._apply_wakeword_suppression(state[0], False)
                except Exception as exc:  # noqa: BLE001 - retry with backoff
                    logger.warning(
                        "failed to restore standard wake word on %s: %s",
                        state[0],
                        exc,
                    )
                    self._wakeword_retry_at = now + WAKEWORD_RETRY_SEC
                    return
                self._wakeword_state = (state[0], False)
                self._wakeword_checked_at = now
                logger.info("standard wake word enabled again on %s", state[0])
            if (
                self._wakeword_initialized
                and self._wakeword_state == (esn, suppress)
            ):
                if now - self._wakeword_checked_at < WAKEWORD_CHECK_SEC:
                    return
                try:
                    if self._read_wakeword_matches(esn, suppress):
                        self._wakeword_checked_at = now
                        return
                except Exception as exc:  # noqa: BLE001 - retry with backoff
                    logger.warning(
                        "failed to check standard wake word on %s: %s",
                        esn,
                        exc,
                    )
                    self._wakeword_retry_at = now + WAKEWORD_RETRY_SEC
                    return
                logger.info(
                    "standard wake word state changed on %s; applying again",
                    esn,
                )
            try:
                self._apply_wakeword_suppression(esn, suppress)
            except Exception as exc:  # noqa: BLE001 - retry with backoff
                logger.warning(
                    "failed to set standard wake word suppressed=%s on %s: %s",
                    suppress,
                    esn,
                    exc,
                )
                self._wakeword_retry_at = now + WAKEWORD_RETRY_SEC
                return
            self._wakeword_state = (esn, suppress)
            self._wakeword_initialized = True
            self._wakeword_retry_at = 0.0
            self._wakeword_checked_at = now
            logger.info(
                "standard wake word %s on %s",
                "disabled" if suppress else "enabled",
                esn,
            )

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
        with (
            httpx.Client(
                transport=self._stream_transport,
                timeout=timeout,
            ) as client,
            client.stream(
                "GET",
                f"{self._robot_ssh_url}/mic/stream",
                params={"esn": esn},
            ) as response,
        ):
            if response.status_code >= 400:
                detail = response.read().decode("utf-8", errors="replace")[:300]
                raise RuntimeError(
                    f"robot-ssh mic stream returned {response.status_code}: {detail}"
                )
            for chunk in response.iter_raw():
                if chunk:
                    yield chunk

    def _trigger_wake_word(self, esn: str, phrase: str) -> None:
        # Simulate the rear button single press in vic-anim. The robot then
        # starts its normal StreamingIntent itself, so audio goes through the
        # same chipper -> wirepod-sr /intent_stream -> agent path as the button.
        del phrase
        command = f"curl -sS --max-time 5 '{BUTTON_PRESS_URL}' >/dev/null"
        self._exec_ssh(esn, command)
