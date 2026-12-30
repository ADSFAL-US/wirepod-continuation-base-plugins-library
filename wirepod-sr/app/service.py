from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .config import PLUGIN_NAME, SrSettings
from .engines import BaseEngine, create_engine
from .models import ModelStore
from .phrase import strip_leading_phrase

logger = logging.getLogger(__name__)


class SrService:
    def __init__(
        self,
        *,
        core_url: str,
        grpc_adapter_url: str = "",
        agent_url: str,
        store: ModelStore,
        transport: httpx.BaseTransport | None = None,
        agent_transport: httpx.BaseTransport | None = None,
        poll_interval: float = 2.0,
        engine_factory: Callable[[str, Path], BaseEngine] = create_engine,
        send_to_agent: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._grpc_adapter_url = grpc_adapter_url.rstrip("/")
        self._agent_url = agent_url.rstrip("/")
        self._store = store
        self._transport = transport
        self._agent_transport = agent_transport
        self._poll_interval = poll_interval
        self._engine_factory = engine_factory
        self._send_to_agent = send_to_agent or self._default_send_to_agent

        self._lock = threading.RLock()
        self._settings = SrSettings()
        self._engine: BaseEngine | None = None
        self._engine_key: tuple[str, str] | None = None
        self._engine_error = ""
        self._last_result: dict[str, Any] = {"status": "idle"}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._waiting_reason = ""

    @property
    def settings(self) -> SrSettings:
        with self._lock:
            return self._settings

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="sr-supervisor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.reconcile()
            except Exception as exc:  # noqa: BLE001 - supervisor must survive transient errors
                logger.warning("sr reconcile failed: %s", exc)
            self._stop.wait(self._poll_interval)

    def reconcile(self) -> None:
        settings = self._load_settings()
        with self._lock:
            self._settings = settings
        if not self._store.is_downloaded(settings.model):
            reason = f"model {settings.model} is not downloaded yet; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            self._set_engine(None, None, "")
            return
        spec = self._store.spec(settings.model)
        if spec.engine != settings.engine:
            self._set_engine(None, None, f"model {settings.model} belongs to {spec.engine}")
            return
        model_path = self._store.model_dir(settings.model)
        key = (settings.engine, str(model_path))
        with self._lock:
            loaded = self._engine is not None and self._engine_key == key
        if not loaded:
            try:
                engine = self._engine_factory(settings.engine, model_path)
            except Exception as exc:  # noqa: BLE001 - model load errors must be surfaced
                self._set_engine(None, key, f"failed to load {settings.engine}: {exc}")
                return
            self._set_engine(engine, key, "")
            logger.info("loaded %s model %s", settings.engine, settings.model)
        self._waiting_reason = ""

    def _set_engine(
        self,
        engine: BaseEngine | None,
        key: tuple[str, str] | None,
        error: str,
    ) -> None:
        with self._lock:
            self._engine = engine
            self._engine_key = key
            self._engine_error = error

    def transcribe_pcm(self, pcm: bytes, language: str | None = None) -> str:
        with self._lock:
            if self._engine is None:
                raise RuntimeError(self._engine_error or "speech recognition model is not loaded")
            engine = self._engine
            settings = self._settings
        return engine.transcribe(pcm, language or settings.language)

    def handle_utterance(
        self,
        pcm: bytes,
        esn: str,
        *,
        wake_phrase: str = "",
    ) -> dict[str, Any]:
        """Transcribe a complete utterance and dispatch it to the agent in the background."""
        esn_clean = esn.strip()
        if not esn_clean:
            raise ValueError("esn is required")
        if len(pcm) % 2:
            pcm = pcm[:-1]
        with self._lock:
            if self._engine is None:
                raise RuntimeError(self._engine_error or "speech recognition model is not loaded")
            engine = self._engine
            settings = self._settings
        if not pcm:
            with self._lock:
                self._last_result = {"status": "empty", "esn": esn_clean}
            return {"status": "empty", "esn": esn_clean}
        try:
            text = engine.transcribe(pcm, settings.language)
        except Exception as exc:
            logger.warning("transcription failed: %s", exc)
            with self._lock:
                self._last_result = {"status": "error", "detail": str(exc)}
            raise RuntimeError(f"transcription failed: {exc}") from exc
        text = strip_leading_phrase(text, wake_phrase).strip() if wake_phrase else text.strip()
        if not text:
            with self._lock:
                self._last_result = {"status": "empty", "esn": esn_clean}
            return {"status": "empty", "esn": esn_clean}
        with self._lock:
            self._last_result = {
                "status": "recognized",
                "esn": esn_clean,
                "text": text,
            }
        threading.Thread(
            target=self._dispatch_utterance,
            args=(esn_clean, text),
            name="sr-dispatch",
            daemon=True,
        ).start()
        return {"status": "recognized", "esn": esn_clean, "text": text}

    def _dispatch_utterance(self, esn: str, text: str) -> None:
        try:
            self._send_to_agent(esn, text)
        except Exception as exc:  # noqa: BLE001 - agent errors are logged and exposed
            logger.warning("failed to send text to agent: %s", exc)
            with self._lock:
                self._last_result = {
                    "status": "agent_error",
                    "esn": esn,
                    "text": text,
                    "detail": str(exc),
                }
            return
        with self._lock:
            self._last_result = {
                "status": "sent_to_agent",
                "esn": esn,
                "text": text,
            }

    def status_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "settings": {
                    "engine": self._settings.engine,
                    "model": self._settings.model,
                    "language": self._settings.language,
                },
                "engine_loaded": self._engine is not None,
                "engine_error": self._engine_error,
                "last_result": dict(self._last_result),
            }

    def _load_settings(self) -> SrSettings:
        url = f"{self._core_url}/api/plugins/{PLUGIN_NAME}/options"
        with httpx.Client(transport=self._transport, timeout=10.0) as client:
            response = client.get(url)
        if response.status_code >= 400:
            raise RuntimeError(f"core returned {response.status_code} for plugin options")
        payload = response.json()
        values = payload.get("values") if isinstance(payload, dict) else None
        return SrSettings.from_values(values if isinstance(values, dict) else {})

    def _default_send_to_agent(self, esn: str, text: str) -> None:
        with httpx.Client(transport=self._agent_transport, timeout=600.0) as client:
            response = client.post(
                f"{self._agent_url}/voice_message",
                json={"esn": esn, "message": text},
            )
        if response.status_code >= 400:
            raise RuntimeError(
                f"agent returned {response.status_code}: {response.text[:300]}"
            )
