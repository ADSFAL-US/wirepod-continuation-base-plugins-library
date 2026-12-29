from __future__ import annotations

import json
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.config import PLUGIN_NAME
from app.main import create_app

CORE = "http://core:8000"
API_KEY = "Bearer sk-test"
CHAT_URL = "http://wirepod-openai-provider:8000/v1/chat/completions"
LMSTUDIO_CHAT_URL = "http://wirepod-lmstudio-provider:8000/v1/chat/completions"
LMSTUDIO_BASE_URL = "http://host.docker.internal:1234/v1"
WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "weather",
        "description": "Get weather",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}


def base_plugins(*, http_addon: bool = False, mcp_addon: bool = False) -> list[dict[str, Any]]:
    plugins: list[dict[str, Any]] = [
        {
            "name": "wirepod-wui",
            "status": "running",
            "methods": [{"id": "health", "http_method": "GET", "path": "/health"}],
        },
        {
            "name": "wirepod-openai-provider",
            "status": "running",
            "methods": [
                {"id": "info", "http_method": "GET", "path": "/info"},
                {"id": "models", "http_method": "GET", "path": "/v1/models"},
                {"id": "chat", "http_method": "POST", "path": "/v1/chat/completions"},
            ],
        },
        {
            "name": "wirepod-lmstudio-provider",
            "status": "running",
            "methods": [
                {"id": "info", "http_method": "GET", "path": "/info"},
                {"id": "models", "http_method": "GET", "path": "/v1/models"},
                {"id": "chat", "http_method": "POST", "path": "/v1/chat/completions"},
            ],
        },
        {"name": PLUGIN_NAME, "status": "running", "methods": []},
        {"name": "broken-provider", "status": "error", "methods": []},
    ]
    if http_addon:
        plugins.append(
            {
                "name": "wirepod-tools-addon",
                "status": "running",
                "methods": [
                    {"id": "tools", "http_method": "GET", "path": "/tools"},
                    {"id": "tool_call", "http_method": "POST", "path": "/tools/call"},
                ],
            }
        )
    if mcp_addon:
        plugins.append(
            {
                "name": "wirepod-mcp-addon",
                "status": "running",
                "methods": [{"id": "mcp", "http_method": "POST", "path": "/mcp"}],
            }
        )
    return plugins


def default_options(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "provider": "openai",
        "model": "gpt-test",
        "api_key": "sk-test",
        "base_url": "",
        "system_prompt": "You are a test bot.",
        "max_tool_rounds": 4,
    }
    values.update(overrides)
    return values


class FakeBackend:
    def __init__(
        self,
        *,
        options: dict[str, Any] | None = None,
        http_addon: bool = False,
        mcp_addon: bool = False,
        chat_responses: list[dict[str, Any] | httpx.Response] | None = None,
    ) -> None:
        self.options = options if options is not None else default_options()
        self.plugins = base_plugins(http_addon=http_addon, mcp_addon=mcp_addon)
        self.chat_responses = list(chat_responses or [])
        self.requests: list[httpx.Request] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.mcp_calls: list[dict[str, Any]] = []
        self.mcp_tools_listed = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        body = _json_body(request)
        if url == f"{CORE}/api/plugins/{PLUGIN_NAME}/options":
            return httpx.Response(200, json={"schema": [], "values": self.options})
        if url == f"{CORE}/api/plugins":
            return httpx.Response(200, json=self.plugins)
        if url == "http://wirepod-openai-provider:8000/info":
            return httpx.Response(
                200,
                json={
                    "id": "openai",
                    "name": "OpenAI",
                    "plugin": "wirepod-openai-provider",
                    "requires_api_key": True,
                    "supports_base_url": True,
                    "default_base_url": "https://api.openai.com/v1",
                    "base_url_required": False,
                },
            )
        if url == "http://wirepod-lmstudio-provider:8000/info":
            return httpx.Response(
                200,
                json={
                    "id": "lmstudio",
                    "name": "LM Studio",
                    "plugin": "wirepod-lmstudio-provider",
                    "requires_api_key": False,
                    "supports_base_url": True,
                    "default_base_url": None,
                    "base_url_required": True,
                },
            )
        if url == "http://wirepod-openai-provider:8000/v1/models":
            return httpx.Response(
                200,
                json={"object": "list", "data": [{"id": "gpt-test", "name": "GPT Test"}]},
            )
        if url == "http://wirepod-lmstudio-provider:8000/v1/models":
            return httpx.Response(
                200, json={"object": "list", "data": [{"id": "local-model"}]}
            )
        if url == "http://wirepod-tools-addon:8000/tools":
            return httpx.Response(200, json={"tools": [WEATHER_TOOL]})
        if url == "http://wirepod-tools-addon:8000/tools/call":
            self.tool_calls.append(body)
            return httpx.Response(200, json={"content": {"forecast": "sunny"}})
        if url == "http://wirepod-mcp-addon:8000/mcp":
            return self._handle_mcp(request, body)
        if url == CHAT_URL:
            return self._chat_response()
        if url == LMSTUDIO_CHAT_URL:
            return self._chat_response()
        raise AssertionError(f"unexpected request: {request.method} {url}")

    def _chat_response(self) -> httpx.Response:
        if not self.chat_responses:
            raise AssertionError("no queued chat response")
        response = self.chat_responses.pop(0)
        if isinstance(response, httpx.Response):
            return response
        return httpx.Response(200, json=response)

    def _handle_mcp(self, request: httpx.Request, body: dict[str, Any]) -> httpx.Response:
        method = body.get("method")
        request_id = body.get("id")
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-123"},
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fake-mcp", "version": "1.0"},
                    },
                },
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if request.headers.get("mcp-session-id") != "sess-123":
            return httpx.Response(400, text="missing session")
        if method == "tools/list":
            self.mcp_tools_listed = True
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "tools": [
                            {
                                "name": "echo",
                                "description": "Echo text",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"text": {"type": "string"}},
                                    "required": ["text"],
                                },
                            }
                        ]
                    },
                },
            )
        if method == "tools/call":
            params = body.get("params") or {}
            self.mcp_calls.append(params)
            arguments = params.get("arguments") or {}
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": f"echo: {arguments.get('text', '')}"}
                        ]
                    },
                },
            )
        return httpx.Response(400, text=f"unknown method {method}")


def make_client(backend: FakeBackend) -> TestClient:
    app = create_app(core_url=CORE, transport=httpx.MockTransport(backend.handler))
    return TestClient(app)


def chat_reply(content: str | None) -> dict[str, Any]:
    return {
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}}
        ]
    }


def tool_call_reply(name: str, arguments: dict[str, Any], call_id: str = "call_1") -> dict[str, Any]:
    return {
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
            }
        ]
    }


def _json_body(request: httpx.Request) -> dict[str, Any]:
    if not request.content:
        return {}
    try:
        payload = json.loads(request.content)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}
