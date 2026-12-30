from __future__ import annotations

import re

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize_words(text: str) -> list[str]:
    return [match.group(0).lower() for match in _WORD_RE.finditer(text)]


def phrase_words(phrase: str) -> list[str]:
    return normalize_words(phrase)


def contains_phrase(text: str, phrase: str) -> bool:
    """Match wake phrase by exact words, never by substring.

    ``"vector"`` matches ``"Hey, Vector!"`` but not ``"vectorized"`` or
    ``"векторный"``. Multi-word phrases require every phrase word to be present
    as a separate recognized word.
    """
    wanted = phrase_words(phrase)
    if not wanted:
        return False
    words = normalize_words(text)
    return all(word in words for word in wanted)


def strip_leading_phrase(text: str, phrase: str) -> str:
    """Remove wake phrase words from the beginning of recognized text."""
    wanted = phrase_words(phrase)
    if not wanted:
        return text.strip()
    matches = list(_WORD_RE.finditer(text))
    index = 0
    for token in matches:
        if index >= len(wanted):
            break
        if token.group(0).lower() != wanted[index]:
            break
        index += 1
    if index < len(wanted):
        return text.strip()
    end = matches[index - 1].end()
    return text[end:].lstrip(" ,.!?:;-").strip()
