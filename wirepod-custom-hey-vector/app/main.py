from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import config
from .catalog import catalog_payload
from .models import ModelError, ModelStore
from .phrase import contains_phrase, normalize_words, phrase_words
from .service import HeyVectorService

logging.basicConfig(
    level=os.environ.get("WIREPOD_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


class CheckPhraseRequest(BaseModel):
    text: str
    phrase: str = ""


class ConfirmModelRequest(BaseModel):
    model: str | None = None


def create_app(
    *,
    core_url: str | None = None,
    grpc_adapter_url: str | None = None,
    robot_ssh_url: str | None = None,
    sr_url: str | None = None,
    cache_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    store: ModelStore | None = None,
    service: HeyVectorService | None = None,
    start_service: bool = True,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    resolved_grpc_url = (grpc_adapter_url or config.grpc_adapter_url()).rstrip("/")
    resolved_robot_ssh_url = (robot_ssh_url or config.robot_ssh_url()).rstrip("/")
    resolved_sr_url = (sr_url or config.sr_url()).rstrip("/")
    resolved_cache_dir = cache_dir or config.cache_dir()
    model_store = store or ModelStore(resolved_cache_dir, transport=transport)
    hey_service = service or HeyVectorService(
        core_url=resolved_core_url,
        grpc_adapter_url=resolved_grpc_url,
        robot_ssh_url=resolved_robot_ssh_url,
        sr_url=resolved_sr_url,
        store=model_store,
        transport=transport,
        poll_interval=config.poll_interval(),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_service:
            hey_service.start()
        try:
            yield
        finally:
            if start_service:
                hey_service.stop()

    app = FastAPI(title=config.PLUGIN_NAME, version="0.1.0", lifespan=lifespan)

    def load_selected_model() -> str:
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
        model_id = values.get("model") if isinstance(values, dict) else None
        if not isinstance(model_id, str) or not model_id:
            raise HTTPException(status_code=409, detail="model is not selected in plugin options")
        return model_id

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.PLUGIN_NAME}

    @app.post("/options/models")
    def option_models(_body: dict[str, Any] | None = None) -> dict[str, Any]:
        options: list[dict[str, Any]] = []
        for spec in catalog_payload():
            status = model_store.status(spec.id)
            downloaded = model_store.is_downloaded(spec.id)
            suffix = ""
            if downloaded:
                suffix = " · скачано"
            elif status.status == "downloading":
                suffix = " · загружается"
            elif status.status == "error":
                suffix = " · ошибка загрузки"
            label = f"{spec.label}{suffix}"
            options.append(
                {
                    "value": spec.id,
                    "label": label,
                    "meta": {
                        "downloaded": downloaded,
                        "status": status.status,
                        "language": spec.language,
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
    def confirm_model(body: ConfirmModelRequest | None = None) -> dict[str, Any]:
        model_id = body.model.strip() if body and isinstance(body.model, str) else ""
        if not model_id:
            model_id = load_selected_model()
        try:
            status = model_store.start_download(model_id)
        except ModelError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        payload = status.as_dict()
        payload["message"] = (
            "модель уже скачана"
            if status.status == "downloaded"
            else "загрузка модели начата"
        )
        return payload

    @app.get("/models/status")
    def model_status() -> dict[str, Any]:
        return {
            "models": [
                {
                    **status.as_dict(),
                    "downloaded": model_store.is_downloaded(status.model),
                }
                for status in model_store.all_statuses()
            ]
        }

    @app.post("/check_phrase")
    def check_phrase(request: CheckPhraseRequest) -> dict[str, Any]:
        phrase = request.phrase.strip() or config.DEFAULT_WAKE_PHRASE
        return {
            "matched": contains_phrase(request.text, phrase),
            "text_words": normalize_words(request.text),
            "phrase_words": phrase_words(phrase),
        }

    return app


app = create_app()
