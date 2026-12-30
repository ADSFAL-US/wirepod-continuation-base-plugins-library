from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VoskModelSpec:
    id: str
    label: str
    language: str
    url: str
    size_mb: int
    tiny: bool = True
    mirror_url: str = ""


VOSK_MIRROR_BASE = "https://huggingface.co/csukuangfj/vosk-models/resolve/main/asr"


def _vosk_mirror(language: str, model_id: str) -> str:
    return f"{VOSK_MIRROR_BASE}/{language}/{model_id}.zip"


VOSK_TINY_MODELS: dict[str, VoskModelSpec] = {
    "vosk-model-small-en-us-0.15": VoskModelSpec(
        id="vosk-model-small-en-us-0.15",
        label="English (tiny, 40 МБ)",
        language="en",
        url="https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
        size_mb=40,
        mirror_url=_vosk_mirror("en", "vosk-model-small-en-us-0.15"),
    ),
    "vosk-model-small-ru-0.22": VoskModelSpec(
        id="vosk-model-small-ru-0.22",
        label="Русский (tiny, 45 МБ)",
        language="ru",
        url="https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip",
        size_mb=45,
        mirror_url=_vosk_mirror("ru", "vosk-model-small-ru-0.22"),
    ),
    "vosk-model-small-de-0.15": VoskModelSpec(
        id="vosk-model-small-de-0.15",
        label="Deutsch (tiny, 45 МБ)",
        language="de",
        url="https://alphacephei.com/vosk/models/vosk-model-small-de-0.15.zip",
        size_mb=45,
        mirror_url=_vosk_mirror("de", "vosk-model-small-de-0.15"),
    ),
    "vosk-model-small-fr-0.22": VoskModelSpec(
        id="vosk-model-small-fr-0.22",
        label="Français (tiny, 41 МБ)",
        language="fr",
        url="https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
        size_mb=41,
        mirror_url=_vosk_mirror("fr", "vosk-model-small-fr-0.22"),
    ),
    "vosk-model-small-es-0.42": VoskModelSpec(
        id="vosk-model-small-es-0.42",
        label="Español (tiny, 39 МБ)",
        language="es",
        url="https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
        size_mb=39,
        mirror_url=_vosk_mirror("es", "vosk-model-small-es-0.42"),
    ),
    "vosk-model-small-it-0.22": VoskModelSpec(
        id="vosk-model-small-it-0.22",
        label="Italiano (tiny, 48 МБ)",
        language="it",
        url="https://alphacephei.com/vosk/models/vosk-model-small-it-0.22.zip",
        size_mb=48,
        mirror_url=_vosk_mirror("it", "vosk-model-small-it-0.22"),
    ),
    "vosk-model-small-uk-v3-small": VoskModelSpec(
        id="vosk-model-small-uk-v3-small",
        label="Українська (tiny, 37 МБ)",
        language="uk",
        url="https://alphacephei.com/vosk/models/vosk-model-small-uk-v3-small.zip",
        size_mb=37,
        mirror_url=_vosk_mirror("uk", "vosk-model-small-uk-v3-small"),
    ),
}


def catalog_payload() -> list[VoskModelSpec]:
    return list(VOSK_TINY_MODELS.values())
