from __future__ import annotations

import numpy as np


class VadCollector:
    """Energy-based end-of-utterance detector for 16 kHz mono PCM16."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        silence_timeout: float = 1.2,
        max_utterance: float = 15.0,
        wait_timeout: float = 6.0,
        speech_threshold: float = 250.0,
        noise_floor: float = 0.0,
        noise_ratio: float = 2.0,
        frame_ms: int = 20,
        min_speech_ms: int = 160,
        pre_roll: bytes = b"",
    ) -> None:
        self._sample_rate = sample_rate
        self._silence_timeout = max(0.0, silence_timeout)
        self._max_utterance = max(0.1, max_utterance)
        self._wait_timeout = max(0.1, wait_timeout)
        self._threshold = max(0.0, speech_threshold)
        self._noise_floor = max(0.0, noise_floor)
        self._noise_ratio = max(1.0, noise_ratio)
        self._frame_bytes = max(2, int(sample_rate * frame_ms / 1000) * 2)
        self._min_speech_frames = max(1, int(min_speech_ms / frame_ms))
        self._pre_roll = pre_roll if len(pre_roll) % 2 == 0 else pre_roll[:-1]
        self._live = bytearray()
        self._pending = bytearray()
        self._elapsed_audio = 0.0
        self._time_since_speech = 0.0
        self._active_frames = 0
        self._speech_started = False
        self._had_speech = False
        self._done = False
        self._frame_seconds = frame_ms / 1000.0

    @property
    def had_speech(self) -> bool:
        return self._had_speech

    @property
    def done(self) -> bool:
        return self._done

    def accept(self, pcm: bytes) -> bool:
        """Feed live PCM16; returns True once utterance collection should stop."""
        if self._done:
            return True
        if len(pcm) % 2:
            pcm = pcm[:-1]
        self._live.extend(pcm)
        self._pending.extend(pcm)
        while len(self._pending) >= self._frame_bytes and not self._done:
            frame = bytes(self._pending[: self._frame_bytes])
            del self._pending[: self._frame_bytes]
            self._process_frame(frame)
        if not self._done:
            if self._speech_started:
                if self._time_since_speech >= self._silence_timeout:
                    self._done = True
            elif self._elapsed_audio >= self._wait_timeout:
                self._done = True
            if self._elapsed_audio >= self._max_utterance:
                self._done = True
        return self._done

    def _process_frame(self, frame: bytes) -> None:
        self._elapsed_audio += self._frame_seconds
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
        if samples.size == 0:
            return
        rms = float(np.sqrt(np.mean(samples * samples)))
        threshold = max(self._threshold, self._noise_floor * self._noise_ratio)
        if rms >= threshold:
            self._active_frames += 1
            self._time_since_speech = 0.0
            if self._active_frames >= self._min_speech_frames:
                self._speech_started = True
                self._had_speech = True
        else:
            self._time_since_speech += self._frame_seconds
            self._active_frames = 0
            if rms > 0.0:
                if self._noise_floor <= 0.0:
                    self._noise_floor = rms
                else:
                    self._noise_floor = 0.95 * self._noise_floor + 0.05 * rms

    def audio_bytes(self) -> bytes:
        data = self._pre_roll + bytes(self._live)
        return data if len(data) % 2 == 0 else data[:-1]
