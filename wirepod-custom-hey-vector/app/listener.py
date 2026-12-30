from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from .audio import PcmHighPass, PcmNoiseSuppressor, resample_pcm16
from .config import MIC_STREAM_SAMPLE_RATE, TARGET_SAMPLE_RATE
from .recognizer import WakeSession

logger = logging.getLogger(__name__)

StreamFactory = Callable[[str], Iterator[bytes]]
TriggerCallback = Callable[[str, str], Any]
SessionFactory = Callable[[Any, str], Any]


class WakeWorker:
    def __init__(
        self,
        *,
        esn: str,
        model: Any,
        phrase: str,
        open_stream: StreamFactory,
        trigger: TriggerCallback,
        input_gain: float = 4.0,
        cooldown_sec: float = 2.0,
        noise_suppression: bool = True,
        source_rate: int = MIC_STREAM_SAMPLE_RATE,
        target_rate: int = TARGET_SAMPLE_RATE,
        session_factory: SessionFactory | None = None,
        clock: Callable[[], float] = time.monotonic,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._esn = esn
        self._model = model
        self._phrase = phrase
        self._open_stream = open_stream
        self._trigger = trigger
        self._input_gain = input_gain
        self._cooldown_sec = cooldown_sec
        self._noise_suppression = noise_suppression
        self._source_rate = source_rate
        self._target_rate = target_rate
        self._session_factory = session_factory or self._default_session
        self._clock = clock
        self._stop_event = stop_event or threading.Event()

    @staticmethod
    def _default_session(model: Any, phrase: str) -> WakeSession:
        return WakeSession(model, phrase)

    def run(self) -> None:
        session = self._session_factory(self._model, self._phrase)
        highpass = PcmHighPass(
            cutoff_hz=120.0,
            sample_rate=self._source_rate,
        )
        suppressor = (
            PcmNoiseSuppressor(sample_rate=self._source_rate)
            if self._noise_suppression
            else None
        )
        last_trigger = float("-inf")
        last_text = ""
        buffer = bytearray()
        try:
            for chunk in self._open_stream(self._esn):
                if self._stop_event.is_set():
                    return
                buffer.extend(chunk)
                if len(buffer) < 64:
                    continue
                even = len(buffer) - (len(buffer) % 2)
                if even <= 0:
                    continue
                data = bytes(buffer[:even])
                del buffer[:even]
                filtered = highpass.process(data)
                if suppressor is not None:
                    filtered = suppressor.process(filtered)
                pcm = resample_pcm16(
                    filtered,
                    self._source_rate,
                    self._target_rate,
                    gain=self._input_gain,
                )
                if not pcm:
                    continue
                result = session.accept(pcm)
                if result.text != last_text:
                    last_text = result.text
                    heard = result.text.strip()
                    if heard and heard != "[unk]":
                        logger.info("heard %r on %s", heard, self._esn)
                if not result.detected:
                    continue
                now = self._clock()
                if now - last_trigger < self._cooldown_sec:
                    continue
                last_trigger = now
                logger.info(
                    "wake phrase '%s' detected for %s (text=%r)",
                    self._phrase,
                    self._esn,
                    result.text,
                )
                try:
                    self._trigger(self._esn, self._phrase)
                except Exception as exc:  # noqa: BLE001 - trigger failure must not kill stream
                    logger.warning("failed to trigger wake word: %s", exc)
        except Exception as exc:  # noqa: BLE001 - stream errors are logged and retried later
            logger.warning("audio feed for %s stopped: %s", self._esn, exc)
