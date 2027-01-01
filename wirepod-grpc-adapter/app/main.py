from __future__ import annotations

import base64
import binascii
import logging
import math
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config
from .audio_hub import AudioHub
from .grpc_client import GrpcAdapterError, RobotGrpcClient

logger = logging.getLogger(config.PLUGIN_NAME)

EYE_COLOR_VALUES = {
    "COLOR_TEAL": 0,
    "COLOR_ORANGE": 1,
    "COLOR_YELLOW": 2,
    "COLOR_LIME": 3,
    "COLOR_BLUE": 4,
    "COLOR_PURPLE": 5,
    "COLOR_GREEN": 6,
}
EYE_COLOR_NAMES = {value: name for name, value in EYE_COLOR_VALUES.items()}
EYE_COLOR_PRESET_HSV = {
    "COLOR_TEAL": (0.42, 1.0),
    "COLOR_ORANGE": (0.05, 0.95),
    "COLOR_YELLOW": (0.11, 1.0),
    "COLOR_LIME": (0.21, 1.0),
    "COLOR_BLUE": (0.57, 1.0),
    "COLOR_PURPLE": (0.83, 0.76),
    "COLOR_GREEN": (0.33, 1.0),
}
VOLUME_LEVEL_VALUES = {
    "VOLUME_MUTE": 0,
    "VOLUME_1": 1,
    "VOLUME_2": 2,
    "VOLUME_3": 3,
    "VOLUME_4": 4,
    "VOLUME_5": 5,
}


class IntentRequest(BaseModel):
    esn: str
    intent: str
    param: str = ""


class MoveRequest(BaseModel):
    esn: str
    left: float
    right: float
    duration: float = 0.8


class SettingsRequest(BaseModel):
    esn: str
    eye_color: str | None = None
    volume_level: str | None = None


class EyeColorRequest(BaseModel):
    esn: str
    hue: float
    saturation: float


class SayRequest(BaseModel):
    esn: str
    text: str
    use_vector_voice: bool = True
    duration_scalar: float = 1.0


class PlayAudioRequest(BaseModel):
    esn: str
    audio_base64: str
    sample_rate: int = 16000
    volume: int = 100


class VolumeRequest(BaseModel):
    esn: str


class EyeColorCurrentRequest(BaseModel):
    esn: str


class PhotoRequest(BaseModel):
    esn: str
    high_resolution: bool = True


IntentSender = Callable[[str, str, str, str], None]
MoveSender = Callable[[str, str, float, float, float], None]
SettingsSender = Callable[[str, str, int | None, int | None], None]
EyeColorSender = Callable[[str, str, float, float], None]
EyeColorGetter = Callable[[str, str], dict[str, Any]]
SpeechSender = Callable[[str, str, str, bool, float], None]
AudioPlayer = Callable[..., None]
VolumeGetter = Callable[[str, str], int]
PhotoCapturer = Callable[..., tuple[bytes, int]]
AudioFeedOpener = Callable[..., Iterator[bytes]]


def _decode_audio(audio_base64: str) -> bytes:
    try:
        data = base64.b64decode(audio_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="audio_base64 is not valid base64") from exc
    if not data:
        raise HTTPException(status_code=422, detail="audio is empty")
    if len(data) % 2:
        raise HTTPException(status_code=422, detail="audio must be 16-bit PCM (even byte length)")
    return data


def _response_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str):
            return detail
    return response.reason_phrase


def create_app(
    *,
    core_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
    intent_sender: IntentSender | None = None,
    move_sender: MoveSender | None = None,
    settings_sender: SettingsSender | None = None,
    eye_color_sender: EyeColorSender | None = None,
    eye_color_getter: EyeColorGetter | None = None,
    speech_sender: SpeechSender | None = None,
    audio_player: AudioPlayer | None = None,
    volume_getter: VolumeGetter | None = None,
    photo_capturer: PhotoCapturer | None = None,
    audio_feed_opener: AudioFeedOpener | None = None,
    timeout: float = 10.0,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    client = RobotGrpcClient(port=config.robot_grpc_port(), timeout=config.grpc_timeout())

    def default_intent_sender(ip: str, guid: str, intent: str, param: str) -> None:
        client.send_app_intent(ip, guid, intent, param)

    def default_move_sender(
        ip: str,
        guid: str,
        left: float,
        right: float,
        duration: float,
    ) -> None:
        client.move(ip, guid, left, right, duration)

    def default_settings_sender(
        ip: str,
        guid: str,
        eye_color: int | None,
        volume_level: int | None,
    ) -> None:
        client.update_settings(
            ip,
            guid,
            eye_color=eye_color,
            volume_level=volume_level,
        )

    def default_eye_color_sender(
        ip: str,
        guid: str,
        hue: float,
        saturation: float,
    ) -> None:
        client.set_eye_color(ip, guid, hue, saturation)

    def default_eye_color_getter(ip: str, guid: str) -> dict[str, Any]:
        return client.get_eye_color(ip, guid)

    def default_speech_sender(
        ip: str,
        guid: str,
        text: str,
        use_vector_voice: bool,
        duration_scalar: float,
    ) -> None:
        client.say_text(
            ip,
            guid,
            text,
            use_vector_voice=use_vector_voice,
            duration_scalar=duration_scalar,
        )

    def default_audio_player(
        ip: str,
        guid: str,
        pcm: bytes,
        *,
        sample_rate: int = 16000,
        volume: int = 100,
    ) -> None:
        client.play_audio(ip, guid, pcm, sample_rate=sample_rate, volume=volume)

    def default_volume_getter(ip: str, guid: str) -> int:
        return client.get_volume(ip, guid)

    def default_photo_capturer(
        ip: str,
        guid: str,
        *,
        high_resolution: bool = True,
    ) -> tuple[bytes, int]:
        return client.capture_photo(ip, guid, high_resolution=high_resolution)

    send_intent_grpc: IntentSender = intent_sender or default_intent_sender
    send_move_grpc: MoveSender = move_sender or default_move_sender
    send_settings_grpc: SettingsSender = settings_sender or default_settings_sender
    send_eye_color_grpc: EyeColorSender = eye_color_sender or default_eye_color_sender
    get_eye_color_grpc: EyeColorGetter = eye_color_getter or default_eye_color_getter
    send_speech_grpc: SpeechSender = speech_sender or default_speech_sender
    play_audio_grpc: AudioPlayer = audio_player or default_audio_player
    get_volume_grpc: VolumeGetter = volume_getter or default_volume_getter
    capture_photo_grpc: PhotoCapturer = photo_capturer or default_photo_capturer
    open_audio_feed: AudioFeedOpener = audio_feed_opener or client.stream_audio_feed
    audio_hub = AudioHub(open_audio_feed)

    app = FastAPI(title=config.PLUGIN_NAME, version="0.2.0")

    def resolve_connection(esn: str) -> tuple[str, str, str]:
        esn_clean = esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        url = f"/api/robots/{quote(esn_clean, safe='')}/connection"
        try:
            with httpx.Client(
                base_url=resolved_core_url,
                transport=transport,
                timeout=timeout,
            ) as core:
                response = core.get(url)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"cannot reach core: {exc}",
            ) from exc
        if response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=_response_detail(response) or f"robot '{esn_clean}' not found",
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"core returned {response.status_code}: "
                    f"{_response_detail(response)}"
                ),
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail="core returned invalid connection JSON",
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=502,
                detail="core returned unexpected connection payload",
            )
        ip = payload.get("ip")
        guid = payload.get("guid")
        if not isinstance(ip, str) or not ip.strip():
            raise HTTPException(
                status_code=409,
                detail=f"robot '{esn_clean}' has no known IP address",
            )
        if not isinstance(guid, str) or not guid.strip():
            raise HTTPException(
                status_code=409,
                detail=f"robot '{esn_clean}' has no SDK token (guid)",
            )
        return esn_clean, ip.strip(), guid.strip()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.PLUGIN_NAME}

    @app.post("/intent")
    def send_intent(request: IntentRequest) -> dict[str, Any]:
        intent_clean = request.intent.strip()
        if not intent_clean:
            raise HTTPException(status_code=422, detail="intent is required")
        esn_clean, ip, guid = resolve_connection(request.esn)
        try:
            send_intent_grpc(ip, guid, intent_clean, request.param)
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "intent": intent_clean,
            "param": request.param,
        }

    @app.post("/move")
    def move(request: MoveRequest) -> dict[str, Any]:
        if abs(request.left) > 500 or abs(request.right) > 500:
            raise HTTPException(status_code=422, detail="wheel speed must be within 500 mm/s")
        if request.duration <= 0 or request.duration > 10:
            raise HTTPException(status_code=422, detail="duration must be within 0..10 seconds")
        esn_clean, ip, guid = resolve_connection(request.esn)
        try:
            send_move_grpc(
                ip,
                guid,
                request.left,
                request.right,
                request.duration,
            )
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "left": request.left,
            "right": request.right,
            "duration": request.duration,
        }

    @app.post("/settings")
    def update_settings(request: SettingsRequest) -> dict[str, Any]:
        if request.eye_color is None and request.volume_level is None:
            raise HTTPException(
                status_code=422,
                detail="eye_color or volume_level is required",
            )
        eye_value: int | None = None
        if request.eye_color is not None:
            eye_clean = request.eye_color.strip().upper()
            if eye_clean not in EYE_COLOR_VALUES:
                raise HTTPException(
                    status_code=422,
                    detail=f"unknown eye_color '{request.eye_color}'",
                )
            eye_value = EYE_COLOR_VALUES[eye_clean]
        volume_value: int | None = None
        if request.volume_level is not None:
            volume_clean = request.volume_level.strip().upper()
            if volume_clean not in VOLUME_LEVEL_VALUES:
                raise HTTPException(
                    status_code=422,
                    detail=f"unknown volume_level '{request.volume_level}'",
                )
            volume_value = VOLUME_LEVEL_VALUES[volume_clean]
        esn_clean, ip, guid = resolve_connection(request.esn)
        try:
            send_settings_grpc(ip, guid, eye_value, volume_value)
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        result: dict[str, Any] = {"ok": True, "esn": esn_clean}
        if request.eye_color is not None:
            result["eye_color"] = request.eye_color.strip().upper()
        if request.volume_level is not None:
            result["volume_level"] = request.volume_level.strip().upper()
        return result

    @app.post("/eye_color")
    def set_eye_color(request: EyeColorRequest) -> dict[str, Any]:
        if not math.isfinite(request.hue) or not 0.0 <= request.hue <= 1.0:
            raise HTTPException(status_code=422, detail="hue must be between 0 and 1")
        if not math.isfinite(request.saturation) or not 0.0 <= request.saturation <= 1.0:
            raise HTTPException(
                status_code=422,
                detail="saturation must be between 0 and 1",
            )
        esn_clean, ip, guid = resolve_connection(request.esn)
        try:
            send_eye_color_grpc(ip, guid, request.hue, request.saturation)
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "hue": request.hue,
            "saturation": request.saturation,
        }

    @app.post("/eye_color/current")
    def get_eye_color(request: EyeColorCurrentRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        esn_clean, ip, guid = resolve_connection(esn_clean)
        try:
            state = get_eye_color_grpc(ip, guid)
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if state.get("custom"):
            hue = state.get("hue")
            saturation = state.get("saturation")
            if not isinstance(hue, (int, float)) or not isinstance(saturation, (int, float)):
                raise HTTPException(
                    status_code=502,
                    detail="robot returned invalid custom eye color",
                )
            return {
                "ok": True,
                "esn": esn_clean,
                "hue": float(hue),
                "saturation": float(saturation),
                "custom": True,
                "eye_color": None,
            }
        eye_color_value = state.get("eye_color")
        eye_color_name = EYE_COLOR_NAMES.get(eye_color_value)  # type: ignore[arg-type]
        if eye_color_name is None:
            raise HTTPException(
                status_code=502,
                detail=f"robot returned unknown eye_color '{eye_color_value}'",
            )
        hue, saturation = EYE_COLOR_PRESET_HSV[eye_color_name]
        return {
            "ok": True,
            "esn": esn_clean,
            "hue": hue,
            "saturation": saturation,
            "custom": False,
            "eye_color": eye_color_name,
        }

    @app.post("/say")
    def say(request: SayRequest) -> dict[str, Any]:
        text = request.text.strip()
        if not text:
            raise HTTPException(status_code=422, detail="text is required")
        if len(text) >= 600:
            raise HTTPException(status_code=422, detail="text is too long")
        if request.duration_scalar <= 0 or request.duration_scalar > 10:
            raise HTTPException(
                status_code=422,
                detail="duration_scalar must be within 0..10",
            )
        esn_clean, ip, guid = resolve_connection(request.esn)
        try:
            send_speech_grpc(
                ip,
                guid,
                text,
                request.use_vector_voice,
                request.duration_scalar,
            )
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"ok": True, "esn": esn_clean, "text": text}

    @app.post("/play")
    def play_audio(request: PlayAudioRequest) -> dict[str, Any]:
        pcm = _decode_audio(request.audio_base64)
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        if not 8000 <= request.sample_rate <= 16025:
            raise HTTPException(
                status_code=422,
                detail="sample_rate must be between 8000 and 16025 Hz",
            )
        if not 0 <= request.volume <= 100:
            raise HTTPException(status_code=422, detail="volume must be between 0 and 100")
        esn_clean, ip, guid = resolve_connection(esn_clean)
        try:
            play_audio_grpc(
                ip,
                guid,
                pcm,
                sample_rate=request.sample_rate,
                volume=request.volume,
            )
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "sample_rate": request.sample_rate,
            "bytes": len(pcm),
        }

    @app.post("/volume")
    def get_volume(request: VolumeRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        esn_clean, ip, guid = resolve_connection(esn_clean)
        try:
            volume = get_volume_grpc(ip, guid)
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "volume": volume,
        }

    @app.post("/photo")
    def capture_photo(request: PhotoRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        esn_clean, ip, guid = resolve_connection(esn_clean)
        try:
            data, encoding = capture_photo_grpc(
                ip,
                guid,
                high_resolution=request.high_resolution,
            )
        except GrpcAdapterError as exc:
            logger.warning("robot gRPC call failed: %s", exc)
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "image_base64": base64.b64encode(data).decode("ascii"),
            "mime_type": "image/jpeg",
            "encoding": encoding,
        }

    @app.get("/audio/stream")
    def audio_stream(esn: str) -> StreamingResponse:
        _esn_clean, ip, guid = resolve_connection(esn)
        return StreamingResponse(
            audio_hub.subscribe(ip, guid),
            media_type="application/octet-stream",
            headers={
                "X-Audio-Sample-Rate": str(config.audio_feed_sample_rate()),
                "X-Audio-Format": "s16le",
                "Cache-Control": "no-store",
            },
        )

    return app


app = create_app()
