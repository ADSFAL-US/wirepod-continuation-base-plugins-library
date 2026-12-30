from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np


class EngineError(Exception):
    pass


class BaseEngine:
    def transcribe(self, pcm: bytes, language: str = "auto") -> str:
        raise NotImplementedError


class WhisperEngine(BaseEngine):
    def __init__(
        self,
        model_path: Path,
        *,
        model_factory: Callable[..., Any] | None = None,
    ) -> None:
        if model_factory is None:
            from faster_whisper import WhisperModel as model_factory
        self._model = model_factory(
            str(model_path),
            device="cpu",
            compute_type="int8",
        )

    def transcribe(self, pcm: bytes, language: str = "auto") -> str:
        if not pcm:
            return ""
        if len(pcm) % 2:
            pcm = pcm[:-1]
        audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        lang = language.strip() if isinstance(language, str) else ""
        if not lang or lang.lower() == "auto":
            lang_arg = None
        else:
            lang_arg = lang.split("-")[0].split("_")[0].lower()
        segments, _info = self._model.transcribe(
            audio,
            language=lang_arg,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        parts: list[str] = []
        for segment in segments:
            text = getattr(segment, "text", "")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
        return " ".join(parts).strip()


class VoskEngine(BaseEngine):
    def __init__(
        self,
        model_path: Path,
        *,
        vosk_module: Any | None = None,
    ) -> None:
        if vosk_module is None:
            import vosk as vosk_module
        self._vosk = vosk_module
        try:
            vosk_module.SetLogLevel(-1)
        except AttributeError:
            pass
        self._model = vosk_module.Model(str(model_path))

    def transcribe(self, pcm: bytes, language: str = "auto") -> str:
        if not pcm:
            return ""
        if len(pcm) % 2:
            pcm = pcm[:-1]
        recognizer = self._vosk.KaldiRecognizer(self._model, 16000.0)
        last_result = ""
        chunk_size = 4000
        for offset in range(0, len(pcm), chunk_size):
            chunk = pcm[offset : offset + chunk_size]
            if recognizer.AcceptWaveform(chunk):
                text = _json_text(recognizer.Result(), "text")
                if text:
                    last_result = text
        final_text = _json_text(recognizer.FinalResult(), "text")
        return (final_text or last_result).strip()


def _json_text(payload: str, key: str) -> str:
    import json

    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    value = data.get(key)
    return value if isinstance(value, str) else ""


def create_engine(engine: str, model_path: Path) -> BaseEngine:
    normalized = engine.strip().lower()
    if normalized == "whisper":
        return WhisperEngine(model_path)
    if normalized == "vosk":
        return VoskEngine(model_path)
    raise EngineError(f"unknown speech recognition engine '{engine}'")
