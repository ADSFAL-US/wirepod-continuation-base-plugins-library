from __future__ import annotations

from collections import deque

import numpy as np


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
