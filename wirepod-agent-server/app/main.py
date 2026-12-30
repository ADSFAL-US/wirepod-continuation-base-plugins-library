from __future__ import annotations

import logging
import os
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .agent import AgentRuntime
from .config import DEFAULT_CORE_URL, PLUGIN_NAME
from .errors import AgentError

logging.basicConfig(
    level=os.environ.get("WIREPOD_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


class MessageRequest(BaseModel):
    message: str
    history: list[dict[str, Any]] = Field(default_factory=list)


class VoiceMessageRequest(BaseModel):
    message: str
    esn: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)


def create_app(
    *,
    core_url: str | None = None,
    tts_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    resolved_core_url = (
        core_url or os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL)
    ).rstrip("/")
    runtime = AgentRuntime(resolved_core_url, transport=transport, tts_url=tts_url)
    app = FastAPI(title=PLUGIN_NAME, version="0.1.0")

    @app.exception_handler(AgentError)
    async def handle_agent_error(_request: Request, exc: AgentError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"message": exc.message, "type": exc.error_type}},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": PLUGIN_NAME}

    @app.get("/providers")
    def providers() -> dict[str, Any]:
        return {"providers": [provider.as_dict() for provider in runtime.discover_providers()]}

    @app.get("/models")
    def models() -> dict[str, Any]:
        settings = runtime.load_settings()
        return runtime.list_models(settings)

    @app.get("/tools")
    def tools() -> dict[str, Any]:
        descriptors = runtime.discover_plugins()
        definitions, _ = runtime.collect_tools(descriptors)
        return {"tools": definitions}

    @app.post("/message")
    def message(request: MessageRequest) -> dict[str, Any]:
        history = [item for item in request.history if isinstance(item, dict)]
        return runtime.run_message(request.message, history)

    @app.post("/voice_message")
    def voice_message(request: VoiceMessageRequest) -> dict[str, Any]:
        history = [item for item in request.history if isinstance(item, dict)]
        return runtime.run_voice_message(request.esn, request.message, history)

    @app.post("/options/providers")
    def option_providers() -> dict[str, Any]:
        return runtime.option_choices_providers()

    @app.post("/options/models")
    def option_models(body: dict[str, Any]) -> dict[str, Any]:
        return runtime.option_choices_models(body)

    return app


app = create_app()
