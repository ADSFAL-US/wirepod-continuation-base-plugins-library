from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from wirepod_sdk import (
    DEFAULT_CORE_URL,
    CoreClient,
    CoreError,
    PluginEnvironment,
    create_plugin_app,
)


def make_client(handler: Callable[[httpx.Request], httpx.Response], name: str = "wirepod-demo"):
    return CoreClient(
        "http://core:8000",
        name,
        transport=httpx.MockTransport(handler),
    )


def test_environment_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("WIREPOD_CORE_URL", "WIREPOD_PLUGIN_NAME", "WIREPOD_NETWORK"):
        monkeypatch.delenv(variable, raising=False)

    env = PluginEnvironment.from_env()

    assert env.core_url == DEFAULT_CORE_URL
    assert env.plugin_name == ""
    assert env.network == "wirepod"


def test_environment_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WIREPOD_CORE_URL", "http://custom:9000/")
    monkeypatch.setenv("WIREPOD_PLUGIN_NAME", "wirepod-demo")
    monkeypatch.setenv("WIREPOD_NETWORK", "custom-net")

    env = PluginEnvironment.from_env()

    assert env.core_url == "http://custom:9000"
    assert env.plugin_name == "wirepod-demo"
    assert env.network == "custom-net"


def test_get_options_calls_core() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"schema": [], "values": {"theme": "dark"}})

    with make_client(handler) as core:
        assert core.get_options() == {"theme": "dark"}

    assert seen["method"] == "GET"
    assert seen["url"] == "http://core:8000/api/plugins/wirepod-demo/options"


def test_update_options_sends_values() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"schema": [], "values": {"theme": "light"}})

    with make_client(handler) as core:
        result = core.update_options({"theme": "light"})

    assert result == {"theme": "light"}
    assert seen["method"] == "PUT"
    assert seen["url"] == "http://core:8000/api/plugins/wirepod-demo/options"
    assert seen["body"] == {"values": {"theme": "light"}}


def test_call_method_returns_result() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"status_code": 200, "body": {"pong": True}})

    with make_client(handler) as core:
        result = core.call_method("wirepod-other", "ping", {"value": 1})

    assert result.status_code == 200
    assert result.body == {"pong": True}
    assert seen["method"] == "POST"
    assert seen["url"] == "http://core:8000/api/plugins/wirepod-other/methods/ping"
    assert seen["body"] == {"value": 1}


def test_list_plugins_returns_payload() -> None:
    payload = [{"name": "wirepod-demo", "status": "running"}]

    with make_client(lambda request: httpx.Response(200, json=payload)) as core:
        assert core.list_plugins() == payload


def test_missing_plugin_name_is_reported() -> None:
    client = CoreClient("http://core:8000", None)

    with pytest.raises(CoreError, match="plugin name is unknown"):
        client.get_options()
    client.close()


def test_core_error_includes_detail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "plugin 'wirepod-demo' not found"})

    with make_client(handler) as core, pytest.raises(CoreError) as excinfo:
        core.get_options()

    assert "404" in str(excinfo.value)
    assert "plugin 'wirepod-demo' not found" in str(excinfo.value)


def test_core_connection_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with make_client(handler) as core, pytest.raises(CoreError, match="cannot reach core"):
        core.call_method("wirepod-other", "ping")


def test_unexpected_response_shape_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"values": []})

    with make_client(handler) as core, pytest.raises(CoreError, match="unexpected options"):
        core.get_options()


def test_create_plugin_app_exposes_health() -> None:
    app = create_plugin_app("wirepod-demo")
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": "wirepod-demo"}


def test_create_plugin_app_requires_name() -> None:
    with pytest.raises(ValueError, match="plugin name"):
        create_plugin_app("")
