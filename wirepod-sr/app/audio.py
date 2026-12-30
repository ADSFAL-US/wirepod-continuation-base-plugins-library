from __future__ import annotations

from collections import deque

import numpy as np


class PcmHighPass:
    """Stateful one-pole high-pass for raw mono 16-bit PCM microphone audio."""

    def __init__(self, *, cutoff_hz: float = 120.0, sample_rate: int = 16000) -> None:
        rc = 1.0 / (2.0 * np.pi * max(1.0, cutoff_hz))
        self._alpha = rc / (rc + 1.0 / max(1, sample_rate))
        self._prev_x = 0.0
        self._prev_y = 0.0

    def process(self, pcm: bytes, *, gain: float = 1.0) -> bytes:
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if not pcm:
            return b""
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        filtered = np.empty_like(samples)
        alpha = self._alpha
        prev_x = self._prev_x
        prev_y = self._prev_y
        for index in range(samples.size):
            current = float(samples[index])
            prev_y = alpha * (prev_y + current - prev_x)
            prev_x = current
            filtered[index] = prev_y
        self._prev_x = prev_x
        self._prev_y = prev_y
        if gain != 1.0:
            filtered *= gain
        clipped = np.clip(filtered, -32768, 32767).astype("<i2")
        return clipped.tobytes()


class PcmNoiseSuppressor:
    """Lightweight spectral gate for steady background noise (PC fans, hum)."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        frame_size: int = 512,
        hop_size: int = 256,
        floor_gain: float = 0.3,
        over_subtraction: float = 1.2,
        noise_up: float = 0.05,
        noise_down: float = 0.25,
        low_cut_hz: float = 100.0,
        high_cut_hz: float = 5200.0,
    ) -> None:
        self._frame_size = max(64, frame_size)
        self._hop_size = max(16, min(hop_size, self._frame_size // 2))
        window = np.hanning(self._frame_size).astype(np.float32)
        self._window = np.sqrt(np.maximum(window, 1e-4))
        self._floor_gain = max(0.05, min(floor_gain, 1.0))
        self._over_subtraction = max(0.0, over_subtraction)
        self._noise_up = max(0.01, min(noise_up, 1.0))
        self._noise_down = max(0.01, min(noise_down, 1.0))
        self._sample_rate = max(1, sample_rate)
        self._pending = np.zeros(0, dtype=np.float32)
        self._tail = np.zeros(self._hop_size, dtype=np.float32)
        self._noise_power: np.ndarray | None = None
        self._previous_gain: np.ndarray | None = None
        self._band_mask = self._build_band_mask(
            low_cut_hz=low_cut_hz,
            high_cut_hz=high_cut_hz,
        )

    def _build_band_mask(
        self,
        *,
        low_cut_hz: float,
        high_cut_hz: float,
    ) -> np.ndarray:
        """Soft speech-band mask: trims rumble and high-frequency hiss."""
        freqs = np.fft.rfftfreq(
            self._frame_size,
            d=1.0 / self._sample_rate,
        ).astype(np.float32)
        mask = np.ones_like(freqs)
        if low_cut_hz > 0.0:
            low_start = max(1.0, low_cut_hz * 0.5)
            if low_cut_hz > low_start:
                mask *= np.clip(
                    (freqs - low_start) / (low_cut_hz - low_start),
                    0.0,
                    1.0,
                )
        nyquist = self._sample_rate / 2.0
        if 0.0 < high_cut_hz < nyquist:
            high_end = min(nyquist, high_cut_hz * 1.15)
            if high_end > high_cut_hz:
                mask *= np.clip(
                    (high_end - freqs) / (high_end - high_cut_hz),
                    0.0,
                    1.0,
                )
        return mask.astype(np.float32)

    def process(self, pcm: bytes) -> bytes:
        if len(pcm) % 2:
            pcm = pcm[:-1]
        if not pcm:
            return b""
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        if self._pending.size:
            self._pending = np.concatenate([self._pending, samples])
        else:
            self._pending = samples
        output_chunks: list[np.ndarray] = []
        while self._pending.size >= self._frame_size:
            frame = self._pending[: self._frame_size]
            self._pending = self._pending[self._hop_size :]
            spectrum = np.fft.rfft(frame * self._window)
            power = (spectrum.real * spectrum.real + spectrum.imag * spectrum.imag).astype(
                np.float32
            )
            if self._noise_power is None:
                self._noise_power = np.zeros_like(power)
            lower = power < self._noise_power
            alpha = np.where(lower, self._noise_down, self._noise_up).astype(np.float32)
            self._noise_power = (1.0 - alpha) * self._noise_power + alpha * power
            clean_power = np.maximum(
                power - self._over_subtraction * self._noise_power,
                0.0,
            )
            gain = np.sqrt(clean_power / (power + 1e-9))
            gain = np.maximum(gain, self._floor_gain) * self._band_mask
            if gain.size >= 3:
                smoothed = gain.copy()
                smoothed[1:-1] = (
                    0.25 * gain[:-2] + 0.5 * gain[1:-1] + 0.25 * gain[2:]
                )
                gain = smoothed
            if self._previous_gain is not None:
                gain = 0.5 * self._previous_gain + 0.5 * gain
            self._previous_gain = gain.astype(np.float32)
            clean = np.fft.irfft(spectrum * gain, n=self._frame_size).astype(np.float32)
            clean *= self._window
            output = self._tail + clean[: self._hop_size]
            self._tail = clean[self._hop_size :].copy()
            output_chunks.append(output)
        if not output_chunks:
            return b""
        result = np.concatenate(output_chunks)
        clipped = np.clip(result, -32768, 32767).astype("<i2")
        return clipped.tobytes()


def remove_dc_pcm16(pcm: bytes) -> bytes:
    """Remove the raw microphone DC offset from a mono 16-bit PCM chunk."""
    if len(pcm) % 2:
        pcm = pcm[:-1]
    if not pcm:
        return b""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    samples = samples - float(samples.mean())
    clipped = np.clip(samples, -32768, 32767).astype("<i2")
    return clipped.tobytes()


def resample_pcm16(
    pcm: bytes,
    source_rate: int,
    target_rate: int,
    *,
    gain: float = 1.0,
) -> bytes:
    """Resample mono 16-bit PCM and apply gain."""
    if len(pcm) % 2:
        pcm = pcm[:-1]
    if not pcm:
        return b""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if gain != 1.0:
        samples = samples * gain
    if source_rate != target_rate and samples.size > 1:
        out_len = max(1, round(samples.size * target_rate / source_rate))
        positions = np.linspace(0.0, samples.size - 1, out_len)
        samples = np.interp(positions, np.arange(samples.size), samples)
    clipped = np.clip(samples, -32768, 32767).astype("<i2")
    return clipped.tobytes()


def pcm_duration_seconds(pcm: bytes, sample_rate: int) -> float:
    return len(pcm) / 2 / sample_rate if sample_rate > 0 else 0.0


def pcm_rms(pcm: bytes) -> float:
    if len(pcm) % 2:
        pcm = pcm[:-1]
    if not pcm:
        return 0.0
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)))


class PcmRingBuffer:
    """Keeps the last N bytes of 16-bit PCM for pre-roll capture."""

    def __init__(self, max_bytes: int) -> None:
        self._max_bytes = max(0, max_bytes)
        self._chunks: deque[bytes] = deque()
        self._size = 0

    def append(self, chunk: bytes) -> None:
        if not chunk or self._max_bytes == 0:
            return
        if len(chunk) > self._max_bytes:
            chunk = chunk[-self._max_bytes :]
        self._chunks.append(chunk)
        self._size += len(chunk)
        while self._size > self._max_bytes and self._chunks:
            removed = self._chunks.popleft()
            self._size -= len(removed)

    def snapshot(self) -> bytes:
        if not self._chunks:
            return b""
        data = b"".join(self._chunks)
        if len(data) > self._max_bytes:
            data = data[-self._max_bytes :]
        return data if len(data) % 2 == 0 else data[:-1]

    def clear(self) -> None:
        self._chunks.clear()
        self._size = 0
