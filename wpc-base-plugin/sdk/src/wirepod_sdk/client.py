from __future__ import annotations

from dataclasses import dataclass
from types import TracebackType
from typing import Any
from urllib.parse import quote

import httpx

from .env import DEFAULT_CORE_URL, PluginEnvironment


class CoreError(Exception):
    pass


@dataclass(frozen=True)
class MethodResult:
    status_code: int
    body: Any


class CoreClient:
    def __init__(
        self,
        base_url: str = DEFAULT_CORE_URL,
        plugin_name: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._plugin_name = plugin_name
        self._client = httpx.Client(
            base_url=self._base_url, timeout=timeout, transport=transport
        )

    @classmethod
    def from_env(cls) -> CoreClient:
        env = PluginEnvironment.from_env()
        return cls(env.core_url, env.plugin_name or None)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> CoreClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def list_plugins(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/api/plugins")
        if not isinstance(data, list):
            raise CoreError("unexpected plugin list response from core")
        return data

    def get_options(self) -> dict[str, Any]:
        name = self._require_plugin_name()
        data = self._request("GET", f"/api/plugins/{quote(name, safe='')}/options")
        if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
            raise CoreError("unexpected options response from core")
        return dict(data["values"])

    def update_options(self, values: dict[str, Any]) -> dict[str, Any]:
        name = self._require_plugin_name()
        data = self._request(
            "PUT",
            f"/api/plugins/{quote(name, safe='')}/options",
            json={"values": values},
        )
        if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
            raise CoreError("unexpected options response from core")
        return dict(data["values"])

    def call_method(
        self,
        plugin: str,
        method_id: str,
        payload: dict[str, Any] | None = None,
    ) -> MethodResult:
        path = (
            f"/api/plugins/{quote(plugin, safe='')}"
            f"/methods/{quote(method_id, safe='')}"
        )
        data = self._request("POST", path, json=payload or {})
        if not isinstance(data, dict) or not isinstance(data.get("status_code"), int):
            raise CoreError("unexpected method call response from core")
        return MethodResult(status_code=int(data["status_code"]), body=data.get("body"))

    def _require_plugin_name(self) -> str:
        if not self._plugin_name:
            raise CoreError(
                "plugin name is unknown: set WIREPOD_PLUGIN_NAME or pass plugin_name"
            )
        return self._plugin_name

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise CoreError(f"cannot reach core at {self._base_url}: {exc}") from exc
        if response.status_code >= 400:
            raise CoreError(
                f"core returned {response.status_code}: {_error_detail(response)}"
            )
        try:
            return response.json()
        except ValueError:
            return response.text


def _error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or response.reason_phrase
    if isinstance(payload, dict) and isinstance(payload.get("detail"), str):
        return payload["detail"]
    return response.reason_phrase
