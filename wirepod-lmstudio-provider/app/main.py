from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Annotated, Any

import httpx
from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

from .config import PROVIDER, ProviderConfig

BASE_URL_HEADER = "X-Wirepod-Base-Url"
API_KEY_HEADER = "Authorization"


class ProviderRequestError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


def _error_response(status_code: int, message: str, error_type: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"message": message, "type": error_type}},
    )


def create_app(
    config: ProviderConfig = PROVIDER,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 300.0,
) -> FastAPI:
    app = FastAPI(title=config.display_name, version="0.1.0")

    def resolve_target(authorization: str | None, base_url: str | None) -> tuple[str, dict[str, str]]:
        api_key = (authorization or "").strip()
        if config.requires_api_key and not api_key:
            raise ProviderRequestError(
                400, f"header '{API_KEY_HEADER}: Bearer ...' is required for '{config.provider_id}'"
            )
        override = (base_url or "").strip().rstrip("/")
        chosen = override or (config.default_base_url or "").rstrip("/")
        if not chosen:
            raise ProviderRequestError(
                400, f"header '{BASE_URL_HEADER}' is required for '{config.provider_id}'"
            )
        headers: dict[str, str] = {"Accept": "application/json"}
        if api_key:
            headers[API_KEY_HEADER] = api_key
        return chosen, headers

    def forward(
        method: str,
        upstream_path: str,
        *,
        authorization: str | None,
        base_url: str | None,
        payload: dict[str, Any] | None = None,
        transform: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> JSONResponse:
        try:
            target, headers = resolve_target(authorization, base_url)
        except ProviderRequestError as exc:
            return _error_response(exc.status_code, str(exc))
        url = f"{target}{upstream_path}"
        try:
            with httpx.Client(timeout=timeout, transport=transport) as client:
                response = client.request(method, url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            return _error_response(502, f"cannot reach upstream {url}: {exc}", "upstream_error")
        if transform is not None and response.status_code < 400:
            try:
                body = response.json()
            except ValueError:
                return _upstream_response(response)
            if isinstance(body, dict):
                return JSONResponse(status_code=response.status_code, content=transform(body))
        return _upstream_response(response)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": config.plugin_name}

    @app.get("/info")
    def info() -> dict[str, Any]:
        return {
            "id": config.provider_id,
            "name": config.display_name,
            "plugin": config.plugin_name,
            "requires_api_key": config.requires_api_key,
            "supports_base_url": config.supports_base_url,
            "default_base_url": config.default_base_url,
            "base_url_required": config.supports_base_url and config.default_base_url is None,
        }

    @app.get("/v1/models")
    def models(
        authorization: Annotated[str | None, Header()] = None,
        base_url: Annotated[str | None, Header(alias=BASE_URL_HEADER)] = None,
    ) -> JSONResponse:
        transform: Callable[[dict[str, Any]], dict[str, Any]] | None = None
        if config.model_catalog:
            transform = partial(_merge_model_catalog, config=config)
        return forward(
            "GET",
            "/models",
            authorization=authorization,
            base_url=base_url if config.supports_base_url else None,
            transform=transform,
        )

    @app.post("/v1/chat/completions")
    def chat_completions(
        payload: dict[str, Any],
        authorization: Annotated[str | None, Header()] = None,
        base_url: Annotated[str | None, Header(alias=BASE_URL_HEADER)] = None,
    ) -> JSONResponse:
        if payload.get("stream"):
            return _error_response(400, "streaming is not supported")
        return forward(
            "POST",
            "/chat/completions",
            authorization=authorization,
            base_url=base_url if config.supports_base_url else None,
            payload=payload,
        )

    return app


def _merge_model_catalog(body: dict[str, Any], *, config: ProviderConfig) -> dict[str, Any]:
    raw_models = body.get("data")
    by_id: dict[str, dict[str, Any]] = {}
    if isinstance(raw_models, list):
        for item in raw_models:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                by_id[item["id"]] = item
    merged: list[dict[str, Any]] = []
    known: set[str] = set()
    for model_id, label in config.model_catalog:
        known.add(model_id)
        existing = by_id.get(model_id)
        if existing is not None:
            model = dict(existing)
            model["name"] = label
        else:
            model = {
                "id": model_id,
                "object": "model",
                "owned_by": config.provider_id,
                "name": label,
                "legacy": True,
            }
        merged.append(model)
    for model_id, item in by_id.items():
        if model_id not in known:
            merged.append(dict(item))
    result = dict(body)
    result.setdefault("object", "list")
    result["data"] = merged
    return result


def _upstream_response(response: httpx.Response) -> JSONResponse:
    try:
        body = response.json()
    except ValueError:
        body = {
            "error": {
                "message": response.text.strip() or response.reason_phrase,
                "type": "upstream_error",
            }
        }
    return JSONResponse(status_code=response.status_code, content=body)


app = create_app()
