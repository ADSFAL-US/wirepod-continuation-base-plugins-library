from __future__ import annotations

import base64
import logging
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

from .config import PLUGIN_NAME, HeySettings
from .config import robot_ssh_url as default_robot_ssh_url
from .models import ModelStore
from .porcupine import (
    PORCUPINE_DIR,
    PORCUPINE_MODEL_PATH,
    PORCUPINE_SENSITIVITY2_PATH,
    PORCUPINE_SENSITIVITY_PATH,
    PorcupineError,
    format_sensitivity,
    generate_model,
    model_cache_path,
    model_sha256,
    normalize_wake_phrase,
    parse_robot_state,
    read_cached_model,
    sensitivity_matches,
    write_cached_model,
)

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
PORCUPINE_RETRY_SEC = 120.0
PORCUPINE_REBOOT_GRACE_SEC = 25.0
PORCUPINE_CHECK_SEC = 30.0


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
        load_model: Callable[[Path], Any] | None = None,
        open_stream: Callable[[str], Iterator[bytes]] | None = None,
        trigger: Callable[[str, str], Any] | None = None,
        session_factory: Callable[[Any, str], Any] | None = None,
        optimizer_transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._core_url = core_url.rstrip("/")
        self._grpc_adapter_url = grpc_adapter_url.rstrip("/")
        self._robot_ssh_url = (robot_ssh_url or default_robot_ssh_url()).rstrip("/")
        self._store = store
        self._transport = transport
        self._stream_transport = stream_transport
        self._poll_interval = poll_interval
        self._load_model = load_model or _default_load_model
        self._open_stream = open_stream or self._default_open_stream
        self._trigger = trigger or self._trigger_wake_word
        self._session_factory = session_factory
        self._optimizer_transport = optimizer_transport
        self._clock = clock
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
        self._native_retry_at = 0.0
        self._native_key: tuple[str, str, str] | None = None
        self._native_logged_key: tuple[str, str, str] | None = None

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
            self._sync_native_porcupine(esn, settings)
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
        from .listener import WakeWorker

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

    def _sync_native_porcupine(self, esn: str, settings: HeySettings) -> None:
        now = self._clock()
        phrase = settings.wake_phrase
        expected_sens = format_sensitivity(settings.porcupine_sensitivity)
        settings_key = (esn, normalize_wake_phrase(phrase), expected_sens)
        if settings_key == self._native_key and now < self._native_retry_at:
            return
        self._native_key = settings_key
        cache_path = model_cache_path(self._store.root, phrase)
        try:
            model = read_cached_model(cache_path)
            if model is None:
                logger.info("generating Porcupine model for %r", phrase)
                model = generate_model(
                    phrase,
                    settings.porcupine_optimizer_url,
                    transport=self._optimizer_transport,
                )
                write_cached_model(cache_path, model)
                logger.info(
                    "cached Porcupine model for %r (%d bytes)", phrase, len(model)
                )
            digest = model_sha256(model)
            model_hash, sens1, sens2 = self._read_robot_porcupine_state(esn)
            model_changed = model_hash != digest
            sens_changed = not (
                sensitivity_matches(sens1, settings.porcupine_sensitivity)
                and sensitivity_matches(sens2, settings.porcupine_sensitivity)
            )
            if not model_changed and not sens_changed:
                key = (esn, digest, expected_sens)
                if key != self._native_logged_key:
                    logger.info(
                        "Porcupine model and sensitivity are up to date on %s", esn
                    )
                    self._native_logged_key = key
                self._native_retry_at = now + PORCUPINE_CHECK_SEC
                return
            if model_changed:
                logger.info("uploading Porcupine model to %s", esn)
                self._upload_porcupine_model(esn, model)
            if sens_changed:
                logger.info(
                    "writing Porcupine sensitivity %s to %s", expected_sens, esn
                )
                self._write_porcupine_sensitivity(esn, expected_sens)
            model_hash, sens1, sens2 = self._read_robot_porcupine_state(esn)
            if model_hash != digest or not (
                sensitivity_matches(sens1, settings.porcupine_sensitivity)
                and sensitivity_matches(sens2, settings.porcupine_sensitivity)
            ):
                raise PorcupineError(
                    "robot state verification failed after Porcupine deploy"
                )
            logger.info(
                "Porcupine model/sensitivity updated on %s; rebooting robot", esn
            )
            self._reboot_robot(esn)
            self._native_logged_key = None
            self._native_retry_at = now + PORCUPINE_REBOOT_GRACE_SEC
        except PorcupineError as exc:
            logger.warning("native Porcupine sync failed: %s", exc)
            self._native_retry_at = now + PORCUPINE_RETRY_SEC
        except Exception as exc:  # noqa: BLE001 - supervisor must survive deploy errors
            logger.warning("native Porcupine sync failed: %s", exc)
            self._native_retry_at = now + PORCUPINE_RETRY_SEC

    def _read_robot_porcupine_state(self, esn: str) -> tuple[str, str, str]:
        command = (
            f"sha256sum {PORCUPINE_MODEL_PATH} 2>/dev/null || true; "
            f"s1=$(cat {PORCUPINE_SENSITIVITY_PATH} 2>/dev/null); "
            f"s2=$(cat {PORCUPINE_SENSITIVITY2_PATH} 2>/dev/null); "
            "printf 's1=%s\\ns2=%s\\n' \"$s1\" \"$s2\""
        )
        body = self._exec_ssh(esn, command)
        return parse_robot_state(str(body.get("stdout") or ""))

    def _upload_porcupine_model(self, esn: str, model: bytes) -> None:
        encoded = base64.b64encode(model).decode("ascii")
        command = (
            f"mkdir -p {PORCUPINE_DIR} && "
            f"printf '%s' '{encoded}' | base64 -d > {PORCUPINE_MODEL_PATH}.tmp && "
            f"cat {PORCUPINE_MODEL_PATH}.tmp > {PORCUPINE_MODEL_PATH} && "
            f"rm -f {PORCUPINE_MODEL_PATH}.tmp && "
            f"chmod 660 {PORCUPINE_MODEL_PATH} && "
            f"(chown anki:anki {PORCUPINE_MODEL_PATH} 2>/dev/null || true)"
        )
        self._exec_ssh(esn, command)

    def _write_porcupine_sensitivity(self, esn: str, value: str) -> None:
        command = (
            f"mkdir -p {PORCUPINE_DIR} && "
            f"printf '%s\\n' '{value}' > {PORCUPINE_SENSITIVITY_PATH} && "
            f"printf '%s\\n' '{value}' > {PORCUPINE_SENSITIVITY2_PATH} && "
            f"chmod 660 {PORCUPINE_SENSITIVITY_PATH} {PORCUPINE_SENSITIVITY2_PATH} && "
            f"(chown anki:anki {PORCUPINE_SENSITIVITY_PATH} "
            f"{PORCUPINE_SENSITIVITY2_PATH} 2>/dev/null || true)"
        )
        self._exec_ssh(esn, command)

    def _reboot_robot(self, esn: str) -> None:
        command = (
            "sync; "
            "(nohup sh -c 'sleep 1; /sbin/reboot' >/dev/null 2>&1 </dev/null &); "
            "echo reboot-scheduled"
        )
        self._exec_ssh(esn, command)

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


def _default_load_model(path: Path) -> Any:
    from .recognizer import load_vosk_model

    return load_vosk_model(path)
