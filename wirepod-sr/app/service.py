from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .audio import (
    PcmHighPass,
    PcmNoiseSuppressor,
    PcmRingBuffer,
    pcm_rms,
    resample_pcm16,
)
from .config import (
    MIC_STREAM_SAMPLE_RATE,
    PLUGIN_NAME,
    TARGET_SAMPLE_RATE,
    SrSettings,
)
from .config import robot_ssh_url as default_robot_ssh_url
from .engines import BaseEngine, create_engine
from .models import ModelStore
from .phrase import strip_leading_phrase
from .vad import VadCollector

logger = logging.getLogger(__name__)


@dataclass
class ActiveSession:
    esn: str
    wake_phrase: str
    collector: VadCollector


class SrService:
    def __init__(
        self,
        *,
        core_url: str,
        grpc_adapter_url: str = "",
        robot_ssh_url: str | None = None,
        agent_url: str,
        store: ModelStore,
        transport: httpx.BaseTransport | None = None,
        stream_transport: httpx.BaseTransport | None = None,
        agent_transport: httpx.BaseTransport | None = None,
        poll_interval: float = 2.0,
        pre_roll_sec: float = 0.3,
        engine_factory: Callable[[str, Path], BaseEngine] = create_engine,
        open_stream: Callable[[str], Iterator[bytes]] | None = None,
        send_to_agent: Callable[[str, str], Any] | None = None,
        manage_stream: bool = True,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._grpc_adapter_url = grpc_adapter_url.rstrip("/")
        self._robot_ssh_url = (robot_ssh_url or default_robot_ssh_url()).rstrip("/")
        self._agent_url = agent_url.rstrip("/")
        self._store = store
        self._transport = transport
        self._stream_transport = stream_transport
        self._agent_transport = agent_transport
        self._poll_interval = poll_interval
        self._pre_roll_sec = pre_roll_sec
        self._engine_factory = engine_factory
        self._open_stream = open_stream or self._default_open_stream
        self._send_to_agent = send_to_agent or self._default_send_to_agent
        self._manage_stream = manage_stream

        self._lock = threading.RLock()
        self._settings = SrSettings()
        self._ring = PcmRingBuffer(int(TARGET_SAMPLE_RATE * pre_roll_sec) * 2)
        self._idle_rms: deque[float] = deque(maxlen=80)
        self._engine: BaseEngine | None = None
        self._engine_key: tuple[str, str] | None = None
        self._engine_error = ""
        self._active: ActiveSession | None = None
        self._last_result: dict[str, Any] = {"status": "idle"}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._stream_thread: threading.Thread | None = None
        self._stream_stop: threading.Event | None = None
        self._stream_robot: str | None = None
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
        self._stop_stream()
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
        if not self._manage_stream:
            return
        with self._lock:
            current_robot = self._stream_robot
        robot = settings.robot or current_robot or self._resolve_robot("")
        if not robot:
            reason = "no active robot found; waiting"
            if reason != self._waiting_reason:
                logger.info(reason)
                self._waiting_reason = reason
            return
        self._waiting_reason = ""
        self._ensure_stream(robot)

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

    def listen(self, esn: str, wake_phrase: str = "") -> dict[str, Any]:
        esn_clean = esn.strip()
        if not esn_clean:
            raise ValueError("esn is required")
        with self._lock:
            if self._engine is None:
                raise RuntimeError(self._engine_error or "speech recognition model is not loaded")
            settings = self._settings
        if self._manage_stream:
            self._ensure_stream(esn_clean)
        with self._lock:
            noise_floor = min(self._idle_rms) if self._idle_rms else 0.0
            collector = VadCollector(
                sample_rate=TARGET_SAMPLE_RATE,
                silence_timeout=settings.silence_timeout,
                max_utterance=settings.max_utterance,
                wait_timeout=settings.wait_timeout,
                speech_threshold=settings.speech_threshold,
                noise_floor=noise_floor,
                pre_roll=self._ring.snapshot(),
            )
            self._active = ActiveSession(
                esn=esn_clean,
                wake_phrase=wake_phrase.strip(),
                collector=collector,
            )
            self._last_result = {"status": "listening", "esn": esn_clean}
        return {
            "status": "listening",
            "esn": esn_clean,
            "engine": settings.engine,
            "model": settings.model,
        }

    def process_audio_chunk(
        self,
        raw_pcm: bytes,
        highpass: PcmHighPass | None = None,
        suppressor: PcmNoiseSuppressor | None = None,
    ) -> None:
        with self._lock:
            settings = self._settings
        filter_ = highpass or PcmHighPass(sample_rate=MIC_STREAM_SAMPLE_RATE)
        filtered = filter_.process(raw_pcm)
        if settings.noise_suppression:
            if suppressor is None:
                suppressor = PcmNoiseSuppressor(sample_rate=MIC_STREAM_SAMPLE_RATE)
            filtered = suppressor.process(filtered)
        pcm = resample_pcm16(
            filtered,
            MIC_STREAM_SAMPLE_RATE,
            TARGET_SAMPLE_RATE,
            gain=settings.input_gain,
        )
        self.process_pcm16(pcm)

    def process_pcm16(self, pcm: bytes) -> None:
        if not pcm:
            return
        session_to_finalize: ActiveSession | None = None
        with self._lock:
            self._ring.append(pcm)
            session = self._active
            if session is None:
                rms = pcm_rms(pcm)
                if rms > 0.0:
                    self._idle_rms.append(rms)
                return
            done = session.collector.accept(pcm)
            if done:
                self._active = None
                session_to_finalize = session
                self._last_result = {
                    "status": "processing",
                    "esn": session.esn,
                    "had_speech": session.collector.had_speech,
                }
        if session_to_finalize is not None:
            thread = threading.Thread(
                target=self._finalize_session,
                args=(session_to_finalize,),
                name="sr-finalize",
                daemon=True,
            )
            thread.start()

    def _finalize_session(self, session: ActiveSession) -> None:
        if not session.collector.had_speech:
            with self._lock:
                self._last_result = {"status": "no_speech", "esn": session.esn}
            return
        with self._lock:
            engine = self._engine
            settings = self._settings
        if engine is None:
            with self._lock:
                self._last_result = {"status": "error", "detail": "engine is not loaded"}
            return
        pcm = session.collector.audio_bytes()
        try:
            text = engine.transcribe(pcm, settings.language)
        except Exception as exc:  # noqa: BLE001 - transcription errors are reported to API
            logger.warning("transcription failed: %s", exc)
            with self._lock:
                self._last_result = {"status": "error", "detail": str(exc)}
            return
        text = strip_leading_phrase(text, session.wake_phrase).strip()
        if not text:
            with self._lock:
                self._last_result = {"status": "empty", "esn": session.esn}
            return
        with self._lock:
            self._last_result = {
                "status": "recognized",
                "esn": session.esn,
                "text": text,
            }
        try:
            self._send_to_agent(session.esn, text)
        except Exception as exc:  # noqa: BLE001 - agent errors are logged and exposed
            logger.warning("failed to send text to agent: %s", exc)
            with self._lock:
                self._last_result = {
                    "status": "agent_error",
                    "esn": session.esn,
                    "text": text,
                    "detail": str(exc),
                }
            return
        with self._lock:
            self._last_result = {
                "status": "sent_to_agent",
                "esn": session.esn,
                "text": text,
            }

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
                    "robot": self._settings.robot,
                },
                "engine_loaded": self._engine is not None,
                "engine_error": self._engine_error,
                "listening": self._active is not None,
                "stream_robot": self._stream_robot,
                "last_result": dict(self._last_result),
            }

    def _ensure_stream(self, robot: str) -> None:
        with self._lock:
            if (
                self._stream_thread is not None
                and self._stream_thread.is_alive()
                and self._stream_robot == robot
            ):
                return
        self._stop_stream()
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._stream_loop,
            args=(robot, stop_event),
            name=f"sr-audio-{robot}",
            daemon=True,
        )
        with self._lock:
            self._stream_stop = stop_event
            self._stream_robot = robot
            self._stream_thread = thread
        thread.start()

    def _stop_stream(self) -> None:
        with self._lock:
            stop_event = self._stream_stop
            thread = self._stream_thread
            self._stream_stop = None
            self._stream_thread = None
            self._stream_robot = None
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1)

    def _stream_loop(self, robot: str, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            buffer = bytearray()
            highpass = PcmHighPass(sample_rate=MIC_STREAM_SAMPLE_RATE)
            suppressor = PcmNoiseSuppressor(sample_rate=MIC_STREAM_SAMPLE_RATE)
            try:
                for chunk in self._open_stream(robot):
                    if stop_event.is_set():
                        return
                    if not chunk:
                        continue
                    buffer.extend(chunk)
                    if len(buffer) < 64:
                        continue
                    even = len(buffer) - (len(buffer) % 2)
                    if even <= 0:
                        continue
                    data = bytes(buffer[:even])
                    del buffer[:even]
                    self.process_audio_chunk(data, highpass, suppressor)
            except Exception as exc:  # noqa: BLE001 - reconnect on stream errors
                logger.warning("audio stream for %s stopped: %s", robot, exc)
            stop_event.wait(1.0)

    def _load_settings(self) -> SrSettings:
        url = f"{self._core_url}/api/plugins/{PLUGIN_NAME}/options"
        with httpx.Client(transport=self._transport, timeout=10.0) as client:
            response = client.get(url)
        if response.status_code >= 400:
            raise RuntimeError(f"core returned {response.status_code} for plugin options")
        payload = response.json()
        values = payload.get("values") if isinstance(payload, dict) else None
        return SrSettings.from_values(values if isinstance(values, dict) else {})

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
