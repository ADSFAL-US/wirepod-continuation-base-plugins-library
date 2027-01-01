from __future__ import annotations

import math
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import config
from .intents import (
    KNOWN_INTENTS,
    IntentParamError,
    catalog,
    is_known_intent,
    plan_intent,
)


class SendIntentRequest(BaseModel):
    esn: str
    intent: str
    param: str = ""


class ToolCallRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class SpeakRequest(BaseModel):
    esn: str
    audio_base64: str
    sample_rate: int = 16000
    volume: int = 100


class VolumeRequest(BaseModel):
    esn: str


class EyeColorRequest(BaseModel):
    esn: str
    hue: float
    saturation: float


class EyeColorCurrentRequest(BaseModel):
    esn: str


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_robots",
            "description": "Получить список подключённых роботов Vector (ESN, имя, IP, статус).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_intents",
            "description": (
                "Получить каталог доступных облачных интентов Vector и готовых действий "
                "для управления роботом."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_intent",
            "description": (
                "Отправить интент роботу Vector. Полезные интенты: intent_imperative_dance, "
                "intent_imperative_come, intent_imperative_forward, intent_imperative_backup, "
                "intent_imperative_turnleft, intent_imperative_turnright, "
                "intent_imperative_lookatme, intent_system_sleep, intent_system_charger. "
                "Полный список — list_intents. "
                "Для параметризованных интентов param — JSON-строка параметров."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "esn": {
                        "type": "string",
                        "description": "ESN робота из списка list_robots",
                    },
                    "intent": {
                        "type": "string",
                        "description": "Имя интента, например intent_imperative_dance",
                    },
                    "param": {
                        "type": "string",
                        "description": (
                            "Необязательная JSON-строка параметров интента "
                            '(например {"volume_level": "VOLUME_3"})'
                        ),
                    },
                },
                "required": ["esn", "intent"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_photo",
            "description": (
                "Сделать фото с камеры робота Vector, чтобы посмотреть, что происходит вокруг. "
                "Результат содержит base64 JPEG, который агент приложит к следующему запросу "
                "к vision-модели."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "esn": {
                        "type": "string",
                        "description": "ESN робота из списка list_robots",
                    },
                    "high_resolution": {
                        "type": "boolean",
                        "description": "Снимать в высоком разрешении (по умолчанию true)",
                    },
                },
                "required": ["esn"],
            },
        },
    },
]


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
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return message
        if isinstance(error, str):
            return error
    return response.reason_phrase


def create_app(
    *,
    core_url: str | None = None,
    grpc_adapter_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 15.0,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    resolved_adapter_url = (grpc_adapter_url or config.grpc_adapter_url()).rstrip("/")
    app = FastAPI(title=config.PLUGIN_NAME, version="0.1.0")

    def request(
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        request_timeout: float | None = None,
    ) -> httpx.Response:
        try:
            with httpx.Client(
                transport=transport,
                timeout=request_timeout or timeout,
            ) as client:
                return client.request(method, url, json=json_body)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"cannot reach upstream {url}: {exc}",
            ) from exc

    def fetch_robots() -> list[dict[str, Any]]:
        response = request("GET", f"{resolved_core_url}/api/robots")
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
                detail="core returned invalid robot list JSON",
            ) from exc
        if not isinstance(payload, list):
            raise HTTPException(
                status_code=502,
                detail="core returned unexpected robot list payload",
            )
        return [item for item in payload if isinstance(item, dict)]

    def call_adapter(
        path: str,
        payload: dict[str, Any],
        *,
        request_timeout: float | None = None,
    ) -> dict[str, Any]:
        response = request(
            "POST",
            f"{resolved_adapter_url}{path}",
            json_body=payload,
            request_timeout=request_timeout,
        )
        if response.status_code >= 400:
            status_code = 502 if response.status_code >= 500 else response.status_code
            raise HTTPException(
                status_code=status_code,
                detail=_response_detail(response),
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail="grpc-adapter returned invalid JSON",
            ) from exc
        if not isinstance(body, dict):
            raise HTTPException(
                status_code=502,
                detail="grpc-adapter returned unexpected payload",
            )
        return body

    def forward_intent(esn: str, intent: str, param: str) -> dict[str, Any]:
        esn_clean = esn.strip()
        intent_clean = intent.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        if not intent_clean:
            raise HTTPException(status_code=422, detail="intent is required")
        if not is_known_intent(intent_clean):
            raise HTTPException(
                status_code=400,
                detail=f"unknown intent '{intent_clean}'",
            )
        try:
            plan = plan_intent(intent_clean, param)
        except IntentParamError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if plan is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"intent '{intent_clean}' is cloud-only and cannot be delivered "
                    "through Vector SDK AppIntent"
                ),
            )
        if plan.kind == "app_intent":
            return call_adapter(
                "/intent",
                {
                    "esn": esn_clean,
                    "intent": plan.intent,
                    "param": plan.param,
                },
            )
        if plan.kind == "move":
            return call_adapter(
                "/move",
                {
                    "esn": esn_clean,
                    "left": plan.left,
                    "right": plan.right,
                    "duration": plan.duration,
                },
            )
        if plan.kind == "settings":
            payload: dict[str, Any] = {"esn": esn_clean}
            if plan.eye_color is not None:
                payload["eye_color"] = plan.eye_color
            if plan.volume_level is not None:
                payload["volume_level"] = plan.volume_level
            return call_adapter("/settings", payload)
        if plan.kind == "say":
            return call_adapter(
                "/say",
                {
                    "esn": esn_clean,
                    "text": plan.text,
                },
            )
        raise HTTPException(
            status_code=500,
            detail=f"unsupported dispatch kind '{plan.kind}'",
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.PLUGIN_NAME}

    @app.get("/robots")
    def robots() -> dict[str, Any]:
        return {"robots": fetch_robots()}

    @app.get("/intents")
    def intents() -> dict[str, Any]:
        return catalog()

    @app.post("/intent")
    def send_intent(request: SendIntentRequest) -> dict[str, Any]:
        return forward_intent(request.esn, request.intent, request.param)

    @app.post("/eye_color")
    def set_eye_color(request: EyeColorRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        if not math.isfinite(request.hue) or not 0.0 <= request.hue <= 1.0:
            raise HTTPException(status_code=422, detail="hue must be between 0 and 1")
        if not math.isfinite(request.saturation) or not 0.0 <= request.saturation <= 1.0:
            raise HTTPException(
                status_code=422,
                detail="saturation must be between 0 and 1",
            )
        return call_adapter(
            "/eye_color",
            {
                "esn": esn_clean,
                "hue": request.hue,
                "saturation": request.saturation,
            },
        )

    @app.post("/eye_color/current")
    def current_eye_color(request: EyeColorCurrentRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        return call_adapter("/eye_color/current", {"esn": esn_clean})

    @app.post("/speak")
    def speak(request: SpeakRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        if not request.audio_base64.strip():
            raise HTTPException(status_code=422, detail="audio_base64 is required")
        return call_adapter(
            "/play",
            {
                "esn": esn_clean,
                "audio_base64": request.audio_base64,
                "sample_rate": request.sample_rate,
                "volume": request.volume,
            },
            request_timeout=max(timeout, 120.0),
        )

    @app.post("/volume")
    def volume(request: VolumeRequest) -> dict[str, Any]:
        esn_clean = request.esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        return call_adapter("/volume", {"esn": esn_clean})

    @app.get("/tools")
    def tools() -> dict[str, Any]:
        return {"tools": TOOL_DEFINITIONS}

    @app.post("/tools/call")
    def tool_call(call: ToolCallRequest) -> dict[str, Any]:
        name = call.name.strip()
        arguments = call.arguments
        if name == "list_robots":
            return {"content": {"robots": fetch_robots()}}
        if name == "list_intents":
            payload = catalog()
            payload["known_intents_count"] = len(KNOWN_INTENTS)
            return {"content": payload}
        if name == "send_intent":
            esn = arguments.get("esn")
            intent = arguments.get("intent")
            param = arguments.get("param", "")
            if not isinstance(esn, str) or not isinstance(intent, str):
                raise HTTPException(
                    status_code=400,
                    detail="send_intent requires string arguments 'esn' and 'intent'",
                )
            if param is None:
                param = ""
            if not isinstance(param, str):
                raise HTTPException(
                    status_code=400,
                    detail="send_intent argument 'param' must be a string",
                )
            try:
                result = forward_intent(esn, intent, param)
            except HTTPException as exc:
                return {"content": f"error: {exc.detail}"}
            return {"content": result}
        if name == "take_photo":
            esn = arguments.get("esn")
            if not isinstance(esn, str):
                raise HTTPException(
                    status_code=400,
                    detail="take_photo requires string argument 'esn'",
                )
            high_resolution = arguments.get("high_resolution", True)
            if not isinstance(high_resolution, bool):
                high_resolution = True
            try:
                result = call_adapter(
                    "/photo",
                    {"esn": esn.strip(), "high_resolution": high_resolution},
                    request_timeout=max(timeout, 30.0),
                )
            except HTTPException as exc:
                return {"content": f"error: {exc.detail}"}
            return {"content": result}
        raise HTTPException(status_code=404, detail=f"unknown tool '{name}'")

    return app


app = create_app()
