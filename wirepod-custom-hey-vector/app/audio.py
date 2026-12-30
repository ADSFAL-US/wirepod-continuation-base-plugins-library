from __future__ import annotations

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
