from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SynthError(Exception):
    pass


@dataclass(frozen=True)
class PiperResult:
    sample_rate: int
    pcm: bytes


def _default_load_voice(onnx_path: Path) -> Any:
    try:
        from piper_tts import PiperVoice
    except ImportError:  # older piper-tts releases used the piper module
        from piper import PiperVoice
    return PiperVoice.load(str(onnx_path))


def _make_synthesis_config(speed: float) -> Any | None:
    if abs(speed - 1.0) <= 0.001:
        return None
    try:
        from piper_tts import SynthesisConfig
    except ImportError:
        try:
            from piper import SynthesisConfig
        except ImportError:
            return None
    return SynthesisConfig(length_scale=1.0 / max(0.1, speed))


class PiperSynthesizer:
    def __init__(
        self,
        *,
        voice_loader: Callable[[Path], Any] | None = None,
    ) -> None:
        self._voice_loader = voice_loader or _default_load_voice
        self._voices: dict[str, Any] = {}
        self._lock = threading.Lock()

    def _load_voice(self, onnx_path: Path) -> Any:
        key = str(onnx_path)
        with self._lock:
            cached = self._voices.get(key)
            if cached is not None:
                return cached
            voice = self._voice_loader(onnx_path)
            self._voices[key] = voice
            return voice

    def synthesize(self, text: str, onnx_path: Path, *, speed: float = 1.0) -> PiperResult:
        if not text.strip():
            raise SynthError("text is empty")
        if not onnx_path.is_file():
            raise SynthError(f"voice model is not downloaded: {onnx_path}")
        voice = self._load_voice(onnx_path)
        config = _make_synthesis_config(speed)
        if config is not None:
            chunks = voice.synthesize(text, syn_config=config)
        else:
            chunks = voice.synthesize(text)
        sample_rate = 0
        parts: list[bytes] = []
        for chunk in chunks:
            rate = getattr(chunk, "sample_rate", 0)
            pcm = getattr(chunk, "audio_int16_bytes", b"")
            if not isinstance(rate, int) or rate <= 0:
                raise SynthError("piper returned a chunk without sample_rate")
            if not isinstance(pcm, (bytes, bytearray)) or not pcm:
                continue
            if sample_rate == 0:
                sample_rate = rate
            elif rate != sample_rate:
                raise SynthError("piper returned chunks with different sample rates")
            parts.append(bytes(pcm))
        if not parts:
            raise SynthError("piper returned no audio")
        return PiperResult(sample_rate=sample_rate, pcm=b"".join(parts))
