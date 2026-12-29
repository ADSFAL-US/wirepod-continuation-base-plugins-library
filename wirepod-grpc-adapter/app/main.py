from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import config
from .grpc_client import GrpcAdapterError, RobotGrpcClient


class IntentRequest(BaseModel):
    esn: str
    intent: str
    param: str = ""


IntentSender = Callable[[str, str, str, str], None]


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
    timeout: float = 10.0,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    client = RobotGrpcClient(port=config.robot_grpc_port(), timeout=config.grpc_timeout())
    send_intent_grpc: IntentSender = intent_sender or client.send_app_intent
    app = FastAPI(title=config.PLUGIN_NAME, version="0.1.0")

    def resolve_connection(esn: str) -> tuple[str, str]:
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
        return ip.strip(), guid.strip()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.PLUGIN_NAME}

    @app.post("/intent")
    def send_intent(request: IntentRequest) -> dict[str, Any]:
        intent_clean = request.intent.strip()
        if not intent_clean:
            raise HTTPException(status_code=422, detail="intent is required")
        esn_clean = request.esn.strip()
        ip, guid = resolve_connection(esn_clean)
        try:
            send_intent_grpc(ip, guid, intent_clean, request.param)
        except GrpcAdapterError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "esn": esn_clean,
            "intent": intent_clean,
            "param": request.param,
        }

    return app


app = create_app()
