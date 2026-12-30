from __future__ import annotations

from dataclasses import dataclass

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"


@dataclass(frozen=True)
class VoiceSpec:
    id: str
    label: str
    language: str
    quality: str
    onnx_path: str
    json_path: str
    size_mb: int = 0

    @property
    def onnx_url(self) -> str:
        return f"{HF_BASE}{self.onnx_path}"

    @property
    def json_url(self) -> str:
        return f"{HF_BASE}{self.json_path}"


def _voice(
    voice_id: str,
    label: str,
    language: str,
    quality: str,
    path: str,
    size_mb: int,
) -> VoiceSpec:
    return VoiceSpec(
        id=voice_id,
        label=label,
        language=language,
        quality=quality,
        onnx_path=f"{path}/{voice_id}.onnx",
        json_path=f"{path}/{voice_id}.onnx.json",
        size_mb=size_mb,
    )


VOICES: dict[str, VoiceSpec] = {
    "ru_RU-irina-medium": _voice(
        "ru_RU-irina-medium",
        "Русский · Irina (medium)",
        "ru",
        "medium",
        "ru/ru_RU/irina/medium",
        60,
    ),
    "ru_RU-dmitri-medium": _voice(
        "ru_RU-dmitri-medium",
        "Русский · Dmitri (medium)",
        "ru",
        "medium",
        "ru/ru_RU/dmitri/medium",
        60,
    ),
    "ru_RU-denis-medium": _voice(
        "ru_RU-denis-medium",
        "Русский · Denis (medium)",
        "ru",
        "medium",
        "ru/ru_RU/denis/medium",
        60,
    ),
    "ru_RU-ruslan-medium": _voice(
        "ru_RU-ruslan-medium",
        "Русский · Ruslan (medium)",
        "ru",
        "medium",
        "ru/ru_RU/ruslan/medium",
        60,
    ),
    "en_US-amy-medium": _voice(
        "en_US-amy-medium",
        "English US · Amy (medium)",
        "en",
        "medium",
        "en/en_US/amy/medium",
        60,
    ),
    "en_US-lessac-medium": _voice(
        "en_US-lessac-medium",
        "English US · Lessac (medium)",
        "en",
        "medium",
        "en/en_US/lessac/medium",
        60,
    ),
    "en_US-lessac-high": _voice(
        "en_US-lessac-high",
        "English US · Lessac (high)",
        "en",
        "high",
        "en/en_US/lessac/high",
        110,
    ),
    "en_US-ryan-high": _voice(
        "en_US-ryan-high",
        "English US · Ryan (high)",
        "en",
        "high",
        "en/en_US/ryan/high",
        110,
    ),
    "en_US-ljspeech-high": _voice(
        "en_US-ljspeech-high",
        "English US · LJSpeech (high)",
        "en",
        "high",
        "en/en_US/ljspeech/high",
        110,
    ),
    "en_GB-alba-medium": _voice(
        "en_GB-alba-medium",
        "English GB · Alba (medium)",
        "en",
        "medium",
        "en/en_GB/alba/medium",
        60,
    ),
    "de_DE-thorsten-medium": _voice(
        "de_DE-thorsten-medium",
        "Deutsch · Thorsten (medium)",
        "de",
        "medium",
        "de/de_DE/thorsten/medium",
        60,
    ),
    "fr_FR-siwis-medium": _voice(
        "fr_FR-siwis-medium",
        "Français · Siwis (medium)",
        "fr",
        "medium",
        "fr/fr_FR/siwis/medium",
        60,
    ),
    "es_ES-davefx-medium": _voice(
        "es_ES-davefx-medium",
        "Español · DaveFX (medium)",
        "es",
        "medium",
        "es/es_ES/davefx/medium",
        60,
    ),
    "it_IT-paola-medium": _voice(
        "it_IT-paola-medium",
        "Italiano · Paola (medium)",
        "it",
        "medium",
        "it/it_IT/paola/medium",
        60,
    ),
    "uk_UA-lada-medium": _voice(
        "uk_UA-lada-medium",
        "Українська · Lada (medium)",
        "uk",
        "medium",
        "uk/uk_UA/lada/medium",
        60,
    ),
}


def catalog_payload() -> list[VoiceSpec]:
    return list(VOICES.values())
