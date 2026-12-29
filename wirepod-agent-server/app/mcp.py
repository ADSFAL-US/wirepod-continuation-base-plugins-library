from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, Self

import httpx

MCP_PROTOCOL_VERSION = "2025-03-26"


class McpError(Exception):
    pass


class McpSession:
    def __init__(
        self,
        base_url: str,
        path: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}{path}"
        self._client = httpx.Client(timeout=timeout, transport=transport)
        self._session_id: str | None = None
        self._next_id = 0

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def initialize(self) -> dict[str, Any]:
        result = self._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "wirepod-agent-server", "version": "0.1.0"},
            },
        )
        self._notification("notifications/initialized")
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        result = self._request("tools/list", {})
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise McpError("MCP tools/list returned an unexpected payload")
        return [tool for tool in tools if isinstance(tool, dict)]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        return _result_text(result)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(self, payload: dict[str, Any]) -> httpx.Response:
        try:
            return self._client.post(self._url, json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            raise McpError(f"cannot reach MCP server {self._url}: {exc}") from exc

    def _notification(self, method: str) -> None:
        response = self._post({"jsonrpc": "2.0", "method": method})
        if response.status_code >= 400:
            raise McpError(f"MCP notification {method} failed with {response.status_code}")

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        response = self._post(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id
        if response.status_code >= 400:
            raise McpError(
                f"MCP {method} failed with {response.status_code}: {response.text.strip()}"
            )
        payload = _parse_rpc_payload(response, request_id)
        error = payload.get("error")
        if error is not None:
            if isinstance(error, dict):
                message = str(error.get("message", error))
            else:
                message = str(error)
            raise McpError(f"MCP {method} error: {message}")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise McpError(f"MCP {method} returned an unexpected payload")
        return result


def _parse_rpc_payload(response: httpx.Response, request_id: int) -> dict[str, Any]:
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        for event in _iter_sse_events(response.text):
            if event.get("id") == request_id:
                return event
        raise McpError("MCP SSE response does not contain the matching request id")
    try:
        payload = response.json()
    except ValueError as exc:
        raise McpError("MCP server returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise McpError("MCP server returned unexpected JSON")
    return payload


def _iter_sse_events(text: str) -> Iterator[dict[str, Any]]:
    data_lines: list[str] = []

    def flush() -> Iterator[dict[str, Any]]:
        if not data_lines:
            return
        raw = "\n".join(data_lines)
        data_lines.clear()
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            return
        if isinstance(event, dict):
            yield event

    for line in text.splitlines():
        if not line.strip():
            yield from flush()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    yield from flush()


def _result_text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if isinstance(content, list):
        parts = [
            item["text"]
            for item in content
            if isinstance(item, dict)
            and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        ]
        if parts:
            return "\n".join(parts)
    structured = result.get("structuredContent")
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
