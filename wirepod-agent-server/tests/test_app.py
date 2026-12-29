from __future__ import annotations

import json

import httpx
from conftest import (
    API_KEY,
    CHAT_URL,
    LMSTUDIO_BASE_URL,
    FakeBackend,
    chat_reply,
    default_options,
    make_client,
    tool_call_reply,
)

from app.config import PLUGIN_NAME


def _chat_requests(backend: FakeBackend) -> list[httpx.Request]:
    return [
        request
        for request in backend.requests
        if str(request.url) in (CHAT_URL, "http://wirepod-lmstudio-provider:8000/v1/chat/completions")
    ]


def test_option_providers_returns_dynamic_choices_with_meta() -> None:
    client = make_client(FakeBackend())

    response = client.post("/options/providers", json={})

    assert response.status_code == 200
    options = response.json()["options"]
    assert [option["value"] for option in options] == ["openai", "lmstudio"]
    openai = options[0]
    assert openai["label"] == "OpenAI"
    assert openai["meta"]["requires_api_key"] is True
    assert openai["meta"]["api_key_supported"] is True
    assert openai["meta"]["supports_base_url"] is True
    assert options[1]["meta"]["requires_api_key"] is False


def test_option_models_uses_draft_provider_credentials() -> None:
    backend = FakeBackend()
    client = make_client(backend)

    response = client.post(
        "/options/models",
        json={
            "provider": "openai",
            "model": "",
            "api_key": "sk-draft",
            "base_url": "",
            "system_prompt": "",
            "max_tool_rounds": 5,
        },
    )

    assert response.status_code == 200
    assert response.json() == {"options": [{"value": "gpt-test", "label": "GPT Test"}]}
    request = backend.requests[-1]
    assert str(request.url) == "http://wirepod-openai-provider:8000/v1/models"
    assert request.headers["authorization"] == "Bearer sk-draft"


def test_option_models_supports_lmstudio_draft() -> None:
    backend = FakeBackend()
    client = make_client(backend)

    response = client.post(
        "/options/models",
        json={
            "provider": "lmstudio",
            "model": "",
            "api_key": "",
            "base_url": LMSTUDIO_BASE_URL,
        },
    )

    assert response.status_code == 200
    assert response.json() == {"options": [{"value": "local-model", "label": "local-model"}]}
    request = backend.requests[-1]
    assert request.headers["x-wirepod-base-url"] == LMSTUDIO_BASE_URL
    assert "authorization" not in request.headers


def test_option_models_reports_errors() -> None:
    client = make_client(FakeBackend())

    response = client.post("/options/models", json={"provider": ""})

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "config_error"


def test_health() -> None:
    client = make_client(FakeBackend())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": PLUGIN_NAME}


def test_providers_are_discovered_dynamically() -> None:
    client = make_client(FakeBackend())

    response = client.get("/providers")

    assert response.status_code == 200
    providers = response.json()["providers"]
    assert [provider["id"] for provider in providers] == ["openai", "lmstudio"]
    assert providers[0]["plugin"] == "wirepod-openai-provider"
    assert providers[0]["requires_api_key"] is True
    assert providers[1]["base_url_required"] is True


def test_models_uses_configured_provider_credentials() -> None:
    backend = FakeBackend()
    client = make_client(backend)

    response = client.get("/models")

    assert response.status_code == 200
    assert response.json() == {
        "object": "list",
        "data": [{"id": "gpt-test", "name": "GPT Test"}],
    }
    request = backend.requests[-1]
    assert str(request.url) == "http://wirepod-openai-provider:8000/v1/models"
    assert request.headers["authorization"] == API_KEY


def test_models_supports_lmstudio_without_api_key() -> None:
    backend = FakeBackend(
        options=default_options(
            provider="wirepod-lmstudio-provider",
            api_key="",
            base_url=LMSTUDIO_BASE_URL,
        )
    )
    client = make_client(backend)

    response = client.get("/models")

    assert response.status_code == 200
    request = backend.requests[-1]
    assert str(request.url) == "http://wirepod-lmstudio-provider:8000/v1/models"
    assert "authorization" not in request.headers
    assert request.headers["x-wirepod-base-url"] == LMSTUDIO_BASE_URL


def test_message_returns_reply_and_sends_openai_payload() -> None:
    backend = FakeBackend(chat_responses=[chat_reply("hello back")])
    client = make_client(backend)

    response = client.post(
        "/message",
        json={
            "message": "hi",
            "history": [{"role": "assistant", "content": "earlier"}],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == "hello back"
    assert payload["tool_calls"] == []
    requests = _chat_requests(backend)
    assert len(requests) == 1
    sent = json.loads(requests[0].content)
    assert sent["model"] == "gpt-test"
    assert sent["messages"] == [
        {"role": "system", "content": "You are a test bot."},
        {"role": "assistant", "content": "earlier"},
        {"role": "user", "content": "hi"},
    ]
    assert "tools" not in sent
    assert requests[0].headers["authorization"] == API_KEY


def test_message_omits_empty_system_prompt_and_passes_base_url() -> None:
    backend = FakeBackend(
        options=default_options(system_prompt="", base_url="https://proxy.test/v1"),
        chat_responses=[chat_reply("ok")],
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "hi"})

    assert response.status_code == 200
    request = _chat_requests(backend)[0]
    sent = json.loads(request.content)
    assert sent["messages"] == [{"role": "user", "content": "hi"}]
    assert request.headers["x-wirepod-base-url"] == "https://proxy.test/v1"


def test_tools_endpoint_lists_http_addon_tools() -> None:
    backend = FakeBackend(http_addon=True)
    client = make_client(backend)

    response = client.get("/tools")

    assert response.status_code == 200
    tools = response.json()["tools"]
    assert len(tools) == 1
    function = tools[0]["function"]
    assert function["name"] == "tools-addon__weather"
    assert function["description"] == "Get weather"
    assert function["parameters"]["required"] == ["city"]


def test_message_executes_http_addon_tool_calls() -> None:
    backend = FakeBackend(
        http_addon=True,
        chat_responses=[
            tool_call_reply("tools-addon__weather", {"city": "Moscow"}),
            chat_reply("It is sunny."),
        ],
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "weather in Moscow?"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == "It is sunny."
    assert backend.tool_calls == [{"name": "weather", "arguments": {"city": "Moscow"}}]
    requests = _chat_requests(backend)
    assert len(requests) == 2
    first = json.loads(requests[0].content)
    assert [tool["function"]["name"] for tool in first["tools"]] == [
        "tools-addon__weather"
    ]
    second = json.loads(requests[1].content)
    tool_messages = [message for message in second["messages"] if message["role"] == "tool"]
    assert tool_messages == [
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": '{"forecast": "sunny"}',
        }
    ]
    assert payload["tool_calls"] == [
        {
            "name": "tools-addon__weather",
            "arguments": {"city": "Moscow"},
            "result": '{"forecast": "sunny"}',
        }
    ]


def test_tools_endpoint_lists_mcp_tools() -> None:
    backend = FakeBackend(mcp_addon=True)
    client = make_client(backend)

    response = client.get("/tools")

    assert response.status_code == 200
    assert backend.mcp_tools_listed is True
    tools = response.json()["tools"]
    assert [tool["function"]["name"] for tool in tools] == ["mcp-addon__mcp_echo"]
    assert tools[0]["function"]["parameters"]["required"] == ["text"]


def test_message_executes_mcp_tool_calls() -> None:
    backend = FakeBackend(
        mcp_addon=True,
        chat_responses=[
            tool_call_reply("mcp-addon__mcp_echo", {"text": "hi"}),
            chat_reply("Echoed"),
        ],
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "say hi"})

    assert response.status_code == 200
    assert response.json()["reply"] == "Echoed"
    assert backend.mcp_calls == [{"name": "echo", "arguments": {"text": "hi"}}]
    second = json.loads(_chat_requests(backend)[1].content)
    tool_messages = [message for message in second["messages"] if message["role"] == "tool"]
    assert tool_messages[0]["content"] == "echo: hi"


def test_provider_error_is_reported() -> None:
    backend = FakeBackend(
        chat_responses=[
            httpx.Response(
                401,
                json={"error": {"message": "bad key", "type": "authentication_error"}},
            )
        ]
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "hi"})

    assert response.status_code == 401
    error = response.json()["error"]
    assert error["type"] == "upstream_error"
    assert "bad key" in error["message"]


def test_missing_provider_is_reported() -> None:
    client = make_client(FakeBackend(options=default_options(provider="")))

    response = client.get("/models")

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["type"] == "config_error"
    assert "not configured" in error["message"]


def test_unknown_provider_is_reported() -> None:
    client = make_client(FakeBackend(options=default_options(provider="ghost")))

    response = client.get("/models")

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["type"] == "config_error"
    assert "not installed" in error["message"]


def test_unknown_tool_returns_error_to_model() -> None:
    backend = FakeBackend(
        chat_responses=[tool_call_reply("missing_tool", {}), chat_reply("fixed")]
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json()["reply"] == "fixed"
    second = json.loads(_chat_requests(backend)[1].content)
    tool_messages = [message for message in second["messages"] if message["role"] == "tool"]
    assert "unknown tool" in tool_messages[0]["content"]


def test_max_tool_rounds_is_enforced() -> None:
    backend = FakeBackend(
        http_addon=True,
        options=default_options(max_tool_rounds=1),
        chat_responses=[tool_call_reply("tools-addon__weather", {"city": "X"})],
    )
    client = make_client(backend)

    response = client.post("/message", json={"message": "hi"})

    assert response.status_code == 502
    assert "maximum tool call rounds" in response.json()["error"]["message"]
    assert len(backend.tool_calls) == 1
