from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelSpec:
    id: str
    engine: str
    label: str
    language: str
    size_mb: int
    url: str = ""
    repo_id: str = ""
    mirror_url: str = ""


VOSK_MIRROR_BASE = "https://huggingface.co/csukuangfj/vosk-models/resolve/main/asr"


def _vosk_mirror(language: str, model_id: str) -> str:
    return f"{VOSK_MIRROR_BASE}/{language}/{model_id}.zip"


VOSK_MODELS: dict[str, ModelSpec] = {
    "vosk-model-small-en-us-0.15": ModelSpec(
        id="vosk-model-small-en-us-0.15",
        engine="vosk",
        label="Vosk English small (40 МБ)",
        language="en",
        size_mb=40,
        url="https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
        mirror_url=_vosk_mirror("en", "vosk-model-small-en-us-0.15"),
    ),
    "vosk-model-en-us-0.22-lgraph": ModelSpec(
        id="vosk-model-en-us-0.22-lgraph",
        engine="vosk",
        label="Vosk English lgraph (128 МБ)",
        language="en",
        size_mb=128,
        url="https://alphacephei.com/vosk/models/vosk-model-en-us-0.22-lgraph.zip",
        mirror_url=_vosk_mirror("en", "vosk-model-en-us-0.22-lgraph"),
    ),
    "vosk-model-small-ru-0.22": ModelSpec(
        id="vosk-model-small-ru-0.22",
        engine="vosk",
        label="Vosk Русский small (45 МБ)",
        language="ru",
        size_mb=45,
        url="https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip",
        mirror_url=_vosk_mirror("ru", "vosk-model-small-ru-0.22"),
    ),
    "vosk-model-ru-0.42": ModelSpec(
        id="vosk-model-ru-0.42",
        engine="vosk",
        label="Vosk Русский 0.42 (1.8 ГБ)",
        language="ru",
        size_mb=1800,
        url="https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip",
        mirror_url=_vosk_mirror("ru", "vosk-model-ru-0.42"),
    ),
    "vosk-model-small-de-0.15": ModelSpec(
        id="vosk-model-small-de-0.15",
        engine="vosk",
        label="Vosk Deutsch small (45 МБ)",
        language="de",
        size_mb=45,
        url="https://alphacephei.com/vosk/models/vosk-model-small-de-0.15.zip",
        mirror_url=_vosk_mirror("de", "vosk-model-small-de-0.15"),
    ),
    "vosk-model-small-fr-0.22": ModelSpec(
        id="vosk-model-small-fr-0.22",
        engine="vosk",
        label="Vosk Français small (41 МБ)",
        language="fr",
        size_mb=41,
        url="https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
        mirror_url=_vosk_mirror("fr", "vosk-model-small-fr-0.22"),
    ),
    "vosk-model-small-es-0.42": ModelSpec(
        id="vosk-model-small-es-0.42",
        engine="vosk",
        label="Vosk Español small (39 МБ)",
        language="es",
        size_mb=39,
        url="https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
        mirror_url=_vosk_mirror("es", "vosk-model-small-es-0.42"),
    ),
    "vosk-model-small-it-0.22": ModelSpec(
        id="vosk-model-small-it-0.22",
        engine="vosk",
        label="Vosk Italiano small (48 МБ)",
        language="it",
        size_mb=48,
        url="https://alphacephei.com/vosk/models/vosk-model-small-it-0.22.zip",
        mirror_url=_vosk_mirror("it", "vosk-model-small-it-0.22"),
    ),
    "vosk-model-small-uk-v3-small": ModelSpec(
        id="vosk-model-small-uk-v3-small",
        engine="vosk",
        label="Vosk Українська small (37 МБ)",
        language="uk",
        size_mb=37,
        url="https://alphacephei.com/vosk/models/vosk-model-small-uk-v3-small.zip",
        mirror_url=_vosk_mirror("uk", "vosk-model-small-uk-v3-small"),
    ),
}

WHISPER_MODELS: dict[str, ModelSpec] = {
    "tiny": ModelSpec(
        id="tiny",
        engine="whisper",
        label="Whisper tiny (75 МБ)",
        language="multi",
        size_mb=75,
        repo_id="Systran/faster-whisper-tiny",
    ),
    "base": ModelSpec(
        id="base",
        engine="whisper",
        label="Whisper base (145 МБ)",
        language="multi",
        size_mb=145,
        repo_id="Systran/faster-whisper-base",
    ),
    "small": ModelSpec(
        id="small",
        engine="whisper",
        label="Whisper small (480 МБ)",
        language="multi",
        size_mb=480,
        repo_id="Systran/faster-whisper-small",
    ),
    "medium": ModelSpec(
        id="medium",
        engine="whisper",
        label="Whisper medium (1.5 ГБ)",
        language="multi",
        size_mb=1500,
        repo_id="Systran/faster-whisper-medium",
    ),
    "large-v3-turbo": ModelSpec(
        id="large-v3-turbo",
        engine="whisper",
        label="Whisper large-v3-turbo (1.6 ГБ)",
        language="multi",
        size_mb=1600,
        repo_id="mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    ),
    "large-v3": ModelSpec(
        id="large-v3",
        engine="whisper",
        label="Whisper large-v3 (3.1 ГБ)",
        language="multi",
        size_mb=3100,
        repo_id="Systran/faster-whisper-large-v3",
    ),
}

ALL_MODELS: dict[str, ModelSpec] = {**VOSK_MODELS, **WHISPER_MODELS}


def models_for_engine(engine: str) -> list[ModelSpec]:
    normalized = engine.strip().lower()
    if normalized == "vosk":
        source = VOSK_MODELS
    elif normalized == "whisper":
        source = WHISPER_MODELS
    else:
        source = {}
    return list(source.values())


def catalog_payload() -> list[ModelSpec]:
    return list(ALL_MODELS.values())
