from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .phrase import contains_phrase, phrase_words


@dataclass(frozen=True)
class WakeResult:
    detected: bool
    text: str = ""


def build_wake_grammar(phrase: str) -> str:
    """Build a small Vosk grammar so short wake phrases are decoded reliably."""
    words = phrase_words(phrase)
    if not words:
        return ""
    base = " ".join(words)
    variants = [base]
    if len(words) == 1:
        word = words[0]
        if re.search(r"[а-яё]", word):
            variants = [word, "эй " + word, "хей " + word, "hey " + word]
        else:
            variants = [word, "hey " + word]
    variants.append("[unk]")
    return json.dumps(variants, ensure_ascii=False)


def load_vosk_model(model_dir: Path) -> Any:
    import vosk  # imported lazily so unit tests do not need the native wheel

    try:
        vosk.SetLogLevel(-1)
    except AttributeError:
        pass
    return vosk.Model(str(model_dir))


class WakeSession:
    """Streaming Vosk recognizer with exact-word wake phrase detection."""

    def __init__(
        self,
        model: Any,
        phrase: str,
        *,
        vosk_module: Any | None = None,
        sample_rate: int = 16000,
    ) -> None:
        if vosk_module is None:
            import vosk as vosk_module
        self._phrase = phrase
        grammar = build_wake_grammar(phrase)
        if grammar:
            self._recognizer = vosk_module.KaldiRecognizer(
                model,
                float(sample_rate),
                grammar,
            )
        else:
            self._recognizer = vosk_module.KaldiRecognizer(model, float(sample_rate))

    def accept(self, pcm: bytes) -> WakeResult:
        if not pcm:
            return WakeResult(False)
        completed = bool(self._recognizer.AcceptWaveform(pcm))
        if completed:
            text = _result_text(self._recognizer.Result(), "text")
        else:
            text = _result_text(self._recognizer.PartialResult(), "partial")
        if contains_phrase(text, self._phrase):
            self._recognizer.Reset()
            return WakeResult(True, text)
        return WakeResult(False, text)


def _result_text(payload: str, key: str) -> str:
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    value = data.get(key)
    return value if isinstance(value, str) else ""
