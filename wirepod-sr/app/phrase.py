from __future__ import annotations

import re

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize_words(text: str) -> list[str]:
    return [match.group(0).lower() for match in _WORD_RE.finditer(text)]


def phrase_words(phrase: str) -> list[str]:
    return normalize_words(phrase)


def strip_leading_phrase(text: str, phrase: str) -> str:
    """Remove wake phrase words from the beginning of recognized text.

    Pre-roll may start mid-phrase, so leading tokens that belong to the wake
    phrase word set are stripped up to the phrase length.
    """
    wanted = phrase_words(phrase)
    if not wanted:
        return text.strip()
    wanted_set = set(wanted)
    matches = list(_WORD_RE.finditer(text))
    index = 0
    while index < len(matches) and index < len(wanted):
        if matches[index].group(0).lower() not in wanted_set:
            break
        index += 1
    if index == 0:
        return text.strip()
    end = matches[index - 1].end()
    return text[end:].lstrip(" ,.!?:;-").strip()
