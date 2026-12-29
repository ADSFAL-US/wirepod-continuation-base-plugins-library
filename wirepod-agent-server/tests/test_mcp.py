from __future__ import annotations

import json

import httpx
import pytest

from app.mcp import McpError, McpSession


def test_mcp_session_handles_sse_tools_list() -> None:
    calls: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        method = body.get("method")
        request_id = body.get("id")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "s1"},
                json={"jsonrpc": "2.0", "id": request_id, "result": {}},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        assert request.headers.get("mcp-session-id") == "s1"
        if method == "tools/list":
            payload = json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"tools": [{"name": "t", "inputSchema": {"type": "object"}}]},
                }
            )
            return httpx.Response(
                200,
                text=f"event: message\ndata: {payload}\n\n",
                headers={"Content-Type": "text/event-stream"},
            )
        if method == "tools/call":
            calls.append(body["params"])
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {"content": [{"type": "text", "text": "ok"}]},
                },
            )
        raise AssertionError(f"unexpected method {method}")

    with McpSession("http://mcp:8000", "/mcp", transport=httpx.MockTransport(handler)) as session:
        session.initialize()
        tools = session.list_tools()
        result = session.call_tool("t", {"a": 1})

    assert [tool["name"] for tool in tools] == ["t"]
    assert result == "ok"
    assert calls == [{"name": "t", "arguments": {"a": 1}}]


def test_mcp_error_result_is_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body.get("id"),
                "error": {"code": -32000, "message": "boom"},
            },
        )

    with (
        McpSession("http://mcp:8000", "/mcp", transport=httpx.MockTransport(handler)) as session,
        pytest.raises(McpError, match="boom"),
    ):
        session.initialize()


def test_mcp_transport_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with (
        McpSession("http://mcp:8000", "/mcp", transport=httpx.MockTransport(handler)) as session,
        pytest.raises(McpError, match="cannot reach MCP server"),
    ):
        session.initialize()
