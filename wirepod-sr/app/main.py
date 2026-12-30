from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import os
import queue
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from . import config
from .catalog import ALL_MODELS, models_for_engine
from .intake import collect_intent_audio
from .models import ModelError, ModelStore
from .service import SrService
from .vad import VadCollector

logging.basicConfig(
    level=os.environ.get("WIREPOD_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


class ConfirmModelRequest(BaseModel):
    engine: str | None = None
    model: str | None = None


class ListenRequest(BaseModel):
    esn: str
    wake_phrase: str = ""


class TranscribeRequest(BaseModel):
    audio_base64: str
    language: str | None = None


def create_app(
    *,
    core_url: str | None = None,
    grpc_adapter_url: str | None = None,
    robot_ssh_url: str | None = None,
    agent_url: str | None = None,
    cache_dir: Path | None = None,
    transport: httpx.BaseTransport | None = None,
    store: ModelStore | None = None,
    service: SrService | None = None,
    start_service: bool = True,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    resolved_grpc_url = (grpc_adapter_url or config.grpc_adapter_url()).rstrip("/")
    resolved_robot_ssh_url = (robot_ssh_url or config.robot_ssh_url()).rstrip("/")
    resolved_agent_url = (agent_url or config.agent_url()).rstrip("/")
    model_store = store or ModelStore(cache_dir or config.cache_dir(), transport=transport)
    sr_service = service or SrService(
        core_url=resolved_core_url,
        grpc_adapter_url=resolved_grpc_url,
        robot_ssh_url=resolved_robot_ssh_url,
        agent_url=resolved_agent_url,
        store=model_store,
        transport=transport,
        poll_interval=config.poll_interval(),
        pre_roll_sec=config.pre_roll_sec(),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_service:
            sr_service.start()
        try:
            yield
        finally:
            if start_service:
                sr_service.stop()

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
    def option_models(body: dict[str, Any] | None = None) -> dict[str, Any]:
        engine = "whisper"
        if isinstance(body, dict) and isinstance(body.get("engine"), str):
            engine = str(body["engine"]).strip().lower() or engine
        options: list[dict[str, Any]] = []
        for spec in models_for_engine(engine):
            status = model_store.status(spec.id)
            downloaded = model_store.is_downloaded(spec.id)
            suffix = ""
            if downloaded:
                suffix = " · скачано"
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
                        "engine": spec.engine,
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
        spec = ALL_MODELS.get(model_id)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"unknown model '{model_id}'")
        if body and isinstance(body.engine, str) and body.engine.strip():
            explicit_engine = body.engine.strip().lower()
            if explicit_engine != spec.engine:
                raise HTTPException(
                    status_code=409,
                    detail=f"model '{model_id}' belongs to engine '{spec.engine}'",
                )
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

    @app.post("/listen")
    def listen(request: ListenRequest) -> dict[str, Any]:
        try:
            return sr_service.listen(request.esn, request.wake_phrase)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/intent_stream")
    async def intent_stream(
        request: Request,
        esn: str = "",
        encoding: str = "opus",
        wake_phrase: str = "hey vector",
    ) -> dict[str, Any]:
        esn_clean = esn.strip()
        if not esn_clean:
            raise HTTPException(status_code=422, detail="esn is required")
        encoding_clean = encoding.strip().lower()
        if encoding_clean not in ("opus", "pcm"):
            raise HTTPException(
                status_code=422,
                detail=f"unsupported audio encoding '{encoding}'",
            )
        settings = sr_service.settings
        collector = VadCollector(
            silence_timeout=settings.silence_timeout,
            max_utterance=settings.max_utterance,
            wait_timeout=settings.wait_timeout,
            speech_threshold=settings.speech_threshold,
        )
        chunks: queue.Queue[bytes | None] = queue.Queue()
        task = asyncio.create_task(
            asyncio.to_thread(collect_intent_audio, chunks, encoding_clean, collector)
        )
        try:
            async for chunk in request.stream():
                if chunk:
                    chunks.put(bytes(chunk))
                if task.done():
                    break
        finally:
            chunks.put(None)
        try:
            pcm = await task
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.warning("intent stream audio decode failed: %s", exc)
            raise HTTPException(
                status_code=500,
                detail=f"audio decode failed: {exc}",
            ) from exc
        if pcm is None:
            return {"status": "no_speech", "esn": esn_clean}
        try:
            return await asyncio.to_thread(
                sr_service.handle_utterance,
                pcm,
                esn_clean,
                wake_phrase=wake_phrase,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/transcribe")
    def transcribe(request: TranscribeRequest) -> dict[str, Any]:
        try:
            pcm = base64.b64decode(request.audio_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=422, detail="audio_base64 is not valid base64") from exc
        if len(pcm) % 2:
            raise HTTPException(
                status_code=422,
                detail="audio must be 16-bit PCM (even byte length)",
            )
        try:
            text = sr_service.transcribe_pcm(pcm, request.language)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"text": text}

    @app.get("/status")
    def status() -> dict[str, Any]:
        return sr_service.status_snapshot()

    return app


app = create_app()
