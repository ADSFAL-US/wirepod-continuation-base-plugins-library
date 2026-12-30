from __future__ import annotations

import base64
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import config
from .config import TtsSettings
from .fx import PostFxError, apply_post_fx, wrap_wav
from .models import VoiceError, VoiceStore
from .piper import PiperSynthesizer, SynthError
from .voices import catalog_payload

_FX_PROCESSOR = Callable[[bytes, int, TtsSettings], bytes]


class SynthesizeRequest(BaseModel):
    text: str
    voice: str | None = None
    response_format: str = "pcm"


class SpeakRequest(BaseModel):
    text: str
    esn: str = ""
    voice: str | None = None


class ConfirmVoiceRequest(BaseModel):
    voice: str | None = None


def sanitize_tts_text(text: str) -> str:
    cleaned = re.sub(r"[*_`#>~]+", " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    return cleaned.strip()


def default_fx_processor(pcm: bytes, source_rate: int, settings: TtsSettings) -> bytes:
    return apply_post_fx(
        pcm,
        source_rate,
        pitch=settings.pitch,
        tempo=settings.tempo,
        robot_fx=settings.robot_fx,
    )


def _response_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str):
            return detail
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
    return response.reason_phrase


def create_app(
    *,
    core_url: str | None = None,
    steering_url: str | None = None,
    cache_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    steering_transport: httpx.BaseTransport | None = None,
    voice_store: VoiceStore | None = None,
    synthesizer: PiperSynthesizer | None = None,
    fx_processor: _FX_PROCESSOR | None = None,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    resolved_steering_url = (steering_url or config.steering_url()).rstrip("/")
    store = voice_store or VoiceStore(cache_dir or config.cache_dir(), transport=transport)
    piper = synthesizer or PiperSynthesizer()
    process_fx = fx_processor or default_fx_processor
    app = FastAPI(title=config.PLUGIN_NAME, version="0.1.0")

    def load_settings() -> TtsSettings:
        url = f"{resolved_core_url}/api/plugins/{config.PLUGIN_NAME}/options"
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                response = client.get(url)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"cannot reach core: {exc}") from exc
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"core returned {response.status_code} for plugin options",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502, detail="core returned invalid options JSON"
            ) from exc
        values = payload.get("values") if isinstance(payload, dict) else None
        return TtsSettings.from_values(values if isinstance(values, dict) else {})

    def load_selected_voice() -> str:
        url = f"{resolved_core_url}/api/plugins/{config.PLUGIN_NAME}/options"
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                response = client.get(url)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"cannot reach core: {exc}") from exc
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"core returned {response.status_code} for plugin options",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502, detail="core returned invalid options JSON"
            ) from exc
        values = payload.get("values") if isinstance(payload, dict) else None
        voice_id = values.get("voice") if isinstance(values, dict) else None
        if not isinstance(voice_id, str) or not voice_id:
            raise HTTPException(status_code=409, detail="voice is not selected in plugin options")
        return voice_id

    def resolve_robot(esn: str, configured: str) -> str:
        candidate = esn.strip() or configured.strip()
        if candidate:
            return candidate
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                response = client.get(f"{resolved_core_url}/api/robots")
        except httpx.HTTPError:
            return ""
        if response.status_code >= 400:
            return ""
        try:
            robots = response.json()
        except ValueError:
            return ""
        if not isinstance(robots, list):
            return ""
        for item in robots:
            if (
                isinstance(item, dict)
                and item.get("status") == "active"
                and isinstance(item.get("esn"), str)
            ):
                return str(item["esn"])
        for item in robots:
            if isinstance(item, dict) and isinstance(item.get("esn"), str) and item["esn"]:
                return str(item["esn"])
        return ""

    def fetch_robot_volume(esn: str) -> int:
        try:
            with httpx.Client(transport=steering_transport, timeout=10.0) as client:
                response = client.post(
                    f"{resolved_steering_url}/volume",
                    json={"esn": esn},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"cannot reach steering-wheel: {exc}",
            ) from exc
        if response.status_code >= 400:
            status_code = 502 if response.status_code >= 500 else response.status_code
            raise HTTPException(status_code=status_code, detail=_response_detail(response))
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail="steering-wheel returned invalid JSON",
            ) from exc
        raw_volume = payload.get("volume") if isinstance(payload, dict) else None
        if isinstance(raw_volume, bool) or not isinstance(raw_volume, (int, float)):
            raise HTTPException(
                status_code=502,
                detail="steering-wheel returned invalid robot volume",
            )
        volume = int(raw_volume)
        if not 0 <= volume <= 5:
            raise HTTPException(
                status_code=502,
                detail="robot volume must be between 0 and 5",
            )
        return volume

    def synthesize_to_pcm(
        text: str,
        voice_override: str | None,
    ) -> tuple[TtsSettings, str, bytes, str]:
        settings = load_settings()
        voice_id = (
            voice_override.strip()
            if isinstance(voice_override, str) and voice_override.strip()
            else settings.voice
        )
        try:
            store.spec(voice_id)
        except VoiceError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if not store.is_downloaded(voice_id):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"voice '{voice_id}' is not downloaded; select it and confirm "
                    "download via confirm_model"
                ),
            )
        clean_text = sanitize_tts_text(text)
        if not clean_text:
            raise HTTPException(status_code=422, detail="text is empty")
        try:
            result = piper.synthesize(clean_text, store.onnx_path(voice_id), speed=settings.speed)
        except SynthError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        try:
            pcm = process_fx(result.pcm, result.sample_rate, settings)
        except PostFxError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return settings, voice_id, pcm, clean_text

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.PLUGIN_NAME}

    @app.post("/options/voices")
    def option_voices(_body: dict[str, Any] | None = None) -> dict[str, Any]:
        options: list[dict[str, Any]] = []
        for spec in catalog_payload():
            status = store.status(spec.id)
            downloaded = store.is_downloaded(spec.id)
            suffix = ""
            if downloaded:
                suffix = " · скачан"
            elif status.status == "downloading":
                suffix = " · загружается"
            elif status.status == "error":
                suffix = " · ошибка загрузки"
            options.append(
                {
                    "value": spec.id,
                    "label": f"{spec.label}{suffix}",
                    "meta": {
                        "downloaded": downloaded,
                        "status": status.status,
                        "language": spec.language,
                        "quality": spec.quality,
                        "size_mb": spec.size_mb,
                    },
                }
            )
        return {"options": options}

    @app.post("/options/robots")
    def option_robots(_body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                response = client.get(f"{resolved_core_url}/api/robots")
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"cannot reach core: {exc}") from exc
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"core returned {response.status_code} for robot list",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="core returned invalid robot list") from exc
        robots = payload if isinstance(payload, list) else []
        options: list[dict[str, Any]] = []
        for item in robots:
            if not isinstance(item, dict):
                continue
            esn = item.get("esn")
            if not isinstance(esn, str) or not esn:
                continue
            name = item.get("name")
            label = f"{name} ({esn})" if isinstance(name, str) and name else esn
            options.append(
                {
                    "value": esn,
                    "label": label,
                    "meta": {"status": str(item.get("status") or "")},
                }
            )
        return {"options": options}

    @app.post("/models/confirm")
    def confirm_model(body: ConfirmVoiceRequest | None = None) -> dict[str, Any]:
        voice_id = body.voice.strip() if body and isinstance(body.voice, str) else ""
        if not voice_id:
            voice_id = load_selected_voice()
        try:
            status = store.start_download(voice_id)
        except VoiceError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        payload = status.as_dict()
        payload["message"] = (
            "голос уже скачан"
            if status.status == "downloaded"
            else "загрузка голоса начата"
        )
        return payload

    @app.get("/models/status")
    def model_status() -> dict[str, Any]:
        return {
            "models": [
                {
                    **status.as_dict(),
                    "downloaded": store.is_downloaded(status.voice),
                }
                for status in store.all_statuses()
            ]
        }

    @app.post("/synthesize")
    def synthesize(request: SynthesizeRequest) -> dict[str, Any]:
        _settings, voice_id, pcm, clean_text = synthesize_to_pcm(
            request.text, request.voice
        )
        response_format = request.response_format.strip().lower() or "pcm"
        if response_format == "wav":
            audio = wrap_wav(pcm, config.TARGET_SAMPLE_RATE)
            fmt = "wav"
        elif response_format == "pcm":
            audio = pcm
            fmt = "pcm_s16le"
        else:
            raise HTTPException(
                status_code=422,
                detail="response_format must be 'pcm' or 'wav'",
            )
        return {
            "audio_base64": base64.b64encode(audio).decode("ascii"),
            "format": fmt,
            "sample_rate": config.TARGET_SAMPLE_RATE,
            "duration": round(len(pcm) / 2 / config.TARGET_SAMPLE_RATE, 3),
            "bytes": len(pcm),
            "voice": voice_id,
            "text": clean_text,
        }

    @app.post("/speak")
    def speak(request: SpeakRequest) -> dict[str, Any]:
        settings, voice_id, pcm, clean_text = synthesize_to_pcm(
            request.text, request.voice
        )
        esn = resolve_robot(request.esn, settings.robot)
        if not esn:
            raise HTTPException(
                status_code=409,
                detail="robot is not selected and no active robot was found",
            )
        robot_volume = fetch_robot_volume(esn)
        payload = {
            "esn": esn,
            "audio_base64": base64.b64encode(pcm).decode("ascii"),
            "sample_rate": config.TARGET_SAMPLE_RATE,
            "volume": robot_volume * 20,
        }
        try:
            with httpx.Client(
                transport=steering_transport,
                timeout=180.0,
            ) as client:
                response = client.post(f"{resolved_steering_url}/speak", json=payload)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"cannot reach steering-wheel: {exc}",
            ) from exc
        if response.status_code >= 400:
            status_code = 502 if response.status_code >= 500 else response.status_code
            raise HTTPException(status_code=status_code, detail=_response_detail(response))
        try:
            playback = response.json()
        except ValueError:
            playback = {}
        return {
            "ok": True,
            "esn": esn,
            "voice": voice_id,
            "text": clean_text,
            "bytes": len(pcm),
            "duration": round(len(pcm) / 2 / config.TARGET_SAMPLE_RATE, 3),
            "playback": playback if isinstance(playback, dict) else {},
        }

    return app


app = create_app()
