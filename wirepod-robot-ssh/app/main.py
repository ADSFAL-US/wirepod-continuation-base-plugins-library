from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config
from .config import PLUGIN_NAME, SshSettings
from .mic import (
    MIC_CLEANUP_COMMAND,
    MicStreamHub,
    build_mic_stream_command,
)
from .ssh import (
    SshCommandResult,
    SshCommandTimeout,
    SshConnectionError,
    SshError,
    SshKeyError,
    run_ssh_command,
    stream_ssh_command,
)

logging.basicConfig(
    level=os.environ.get("WIREPOD_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

SshRunner = Callable[..., SshCommandResult]
StreamOpener = Callable[..., Iterator[bytes]]
MAX_COMMAND_LENGTH = 8192


class ExecRequest(BaseModel):
    esn: str = ""
    command: str
    timeout: float | None = None


class RobotRequest(BaseModel):
    esn: str = ""


def create_app(
    *,
    core_url: str | None = None,
    transport: httpx.BaseTransport | None = None,
    ssh_runner: SshRunner | None = None,
    stream_opener: StreamOpener | None = None,
    mic_hub: MicStreamHub | None = None,
) -> FastAPI:
    resolved_core_url = (core_url or config.core_url()).rstrip("/")
    runner = ssh_runner or run_ssh_command
    opener = stream_opener or stream_ssh_command
    hub = mic_hub or MicStreamHub()
    app = FastAPI(title=PLUGIN_NAME, version="0.1.0")

    def core_get(path: str) -> httpx.Response:
        try:
            with httpx.Client(transport=transport, timeout=10.0) as client:
                return client.get(f"{resolved_core_url}{path}")
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"cannot reach core: {exc}",
            ) from exc

    def load_settings() -> SshSettings:
        response = core_get(f"/api/plugins/{PLUGIN_NAME}/options")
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
        return SshSettings.from_values(values if isinstance(values, dict) else {})

    def load_robots() -> list[dict[str, Any]]:
        response = core_get("/api/robots")
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"core returned {response.status_code} for robot list",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502, detail="core returned invalid robot list"
            ) from exc
        if not isinstance(payload, list):
            return []
        return [item for item in payload if isinstance(item, dict)]

    def resolve_robot(esn: str, settings: SshSettings) -> tuple[str, str]:
        candidate = esn.strip() or settings.robot.strip()
        if not candidate:
            robots = load_robots()
            for robot in robots:
                if robot.get("status") == "active" and isinstance(robot.get("esn"), str):
                    candidate = str(robot["esn"])
                    break
            if not candidate:
                for robot in robots:
                    if isinstance(robot.get("esn"), str) and robot["esn"]:
                        candidate = str(robot["esn"])
                        break
        if not candidate:
            raise HTTPException(
                status_code=409,
                detail="робот не выбран и активные роботы не найдены",
            )
        response = core_get(f"/api/robots/{quote(candidate, safe='')}/connection")
        if response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=f"робот '{candidate}' не найден",
            )
        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"core returned {response.status_code} for robot connection",
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502, detail="core returned invalid connection JSON"
            ) from exc
        ip = payload.get("ip") if isinstance(payload, dict) else None
        if not isinstance(ip, str) or not ip.strip():
            raise HTTPException(
                status_code=409,
                detail=f"у робота '{candidate}' неизвестен IP-адрес",
            )
        return candidate, ip.strip()

    def execute(
        esn: str,
        command: str,
        timeout: float | None,
    ) -> dict[str, Any]:
        command_clean = command.strip()
        if not command_clean:
            raise HTTPException(status_code=422, detail="command is required")
        if len(command_clean) > MAX_COMMAND_LENGTH:
            raise HTTPException(status_code=422, detail="command is too long")
        settings = load_settings()
        if not settings.ssh_key.strip():
            raise HTTPException(
                status_code=409,
                detail=(
                    "SSH-ключ не задан: откройте настройки плагина "
                    f"{PLUGIN_NAME} и вставьте приватный ключ"
                ),
            )
        resolved_esn, ip = resolve_robot(esn, settings)
        timeout_value = settings.command_timeout
        if timeout is not None:
            timeout_value = max(1.0, min(float(timeout), 300.0))
        try:
            result = runner(
                ip,
                settings.port,
                settings.username,
                settings.ssh_key,
                settings.passphrase,
                command_clean,
                connect_timeout=settings.connect_timeout,
                command_timeout=timeout_value,
            )
        except SshKeyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except SshCommandTimeout as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except SshConnectionError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except SshError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        logger.info(
            "ssh command robot=%s ip=%s exit=%s duration_ms=%s",
            resolved_esn,
            ip,
            result.exit_code,
            result.duration_ms,
        )
        return {
            "ok": result.exit_code == 0,
            "esn": resolved_esn,
            "ip": ip,
            "username": settings.username,
            "port": settings.port,
            "command": command_clean,
            "exit_code": result.exit_code,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "duration_ms": result.duration_ms,
            "truncated": result.truncated,
        }

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": PLUGIN_NAME}

    @app.post("/options/robots")
    def option_robots(_body: dict[str, Any] | None = None) -> dict[str, Any]:
        options: list[dict[str, Any]] = []
        for item in load_robots():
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

    @app.post("/status")
    def status(_body: RobotRequest | None = None) -> dict[str, Any]:
        settings = load_settings()
        return {
            "key_configured": bool(settings.ssh_key.strip()),
            "default_robot": settings.robot,
            "username": settings.username,
            "port": settings.port,
            "connect_timeout": settings.connect_timeout,
            "command_timeout": settings.command_timeout,
        }

    @app.post("/test")
    def test_connection(body: RobotRequest | None = None) -> dict[str, Any]:
        esn = body.esn if body is not None else ""
        return execute(esn, "uname -a", min(load_settings().command_timeout, 15.0))

    @app.post("/exec")
    def exec_command(body: ExecRequest) -> dict[str, Any]:
        return execute(body.esn, body.command, body.timeout)

    @app.get("/mic/stream")
    def mic_stream(esn: str = "") -> StreamingResponse:
        settings = load_settings()
        if not settings.ssh_key.strip():
            raise HTTPException(
                status_code=409,
                detail=(
                    "SSH-ключ не задан: откройте настройки плагина "
                    f"{PLUGIN_NAME} и вставьте приватный ключ"
                ),
            )
        resolved_esn, ip = resolve_robot(esn, settings)
        command = build_mic_stream_command()

        def open_stream() -> Iterator[bytes]:
            return opener(
                ip,
                settings.port,
                settings.username,
                settings.ssh_key,
                settings.passphrase,
                command,
                connect_timeout=settings.connect_timeout,
            )

        def cleanup() -> None:
            try:
                runner(
                    ip,
                    settings.port,
                    settings.username,
                    settings.ssh_key,
                    settings.passphrase,
                    MIC_CLEANUP_COMMAND,
                    connect_timeout=settings.connect_timeout,
                    command_timeout=5.0,
                )
            except SshError as exc:
                logger.warning(
                    "mic stream cleanup failed robot=%s ip=%s: %s",
                    resolved_esn,
                    ip,
                    exc,
                )

        key = (resolved_esn, ip, str(settings.port), settings.username)
        logger.info("mic stream subscribed robot=%s ip=%s", resolved_esn, ip)
        return StreamingResponse(
            hub.subscribe(key, open_stream, cleanup),
            media_type="application/octet-stream",
            headers={
                "X-Audio-Sample-Rate": "16000",
                "X-Audio-Format": "s16le",
                "X-Audio-Channels": "1",
                "Cache-Control": "no-store",
            },
        )

    return app


app = create_app()
