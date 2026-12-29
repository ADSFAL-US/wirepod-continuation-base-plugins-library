from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import PROVIDER
from app.main import create_app

API_KEY = "Bearer test-key"
BASE_URL = "https://custom.test/v1"
CHAT_PAYLOAD = {
    "model": "test-model",
    "messages": [{"role": "user", "content": "hello"}],
    "tools": [{"type": "function", "function": {"name": "ping", "parameters": {}}}],
}
CHAT_RESPONSE = {
    "id": "chatcmpl-1",
    "object": "chat.completion",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
}


def make_client(handler: Callable[[httpx.Request], httpx.Response]) -> TestClient:
    app = create_app(PROVIDER, transport=httpx.MockTransport(handler))
    return TestClient(app)


def auth_headers(**extra: str) -> dict[str, str]:
    headers = dict(extra)
    if PROVIDER.requires_api_key:
        headers["Authorization"] = API_KEY
    return headers


def required_base_url() -> str:
    if PROVIDER.default_base_url is not None:
        return PROVIDER.default_base_url
    return BASE_URL


def base_headers() -> dict[str, str]:
    headers = auth_headers()
    if PROVIDER.default_base_url is None:
        headers["X-Wirepod-Base-Url"] = BASE_URL
    return headers


def test_health() -> None:
    client = make_client(lambda request: httpx.Response(200, json={}))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": PROVIDER.plugin_name}


def test_info_reports_capabilities() -> None:
    client = make_client(lambda request: httpx.Response(200, json={}))

    response = client.get("/info")

    assert response.status_code == 200
    assert response.json() == {
        "id": PROVIDER.provider_id,
        "name": PROVIDER.display_name,
        "plugin": PROVIDER.plugin_name,
        "requires_api_key": PROVIDER.requires_api_key,
        "supports_base_url": PROVIDER.supports_base_url,
        "default_base_url": PROVIDER.default_base_url,
        "base_url_required": PROVIDER.supports_base_url and PROVIDER.default_base_url is None,
    }


def test_chat_forwards_openai_request_and_response() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=CHAT_RESPONSE)

    client = make_client(handler)

    response = client.post("/v1/chat/completions", json=CHAT_PAYLOAD, headers=base_headers())

    assert response.status_code == 200
    assert response.json() == CHAT_RESPONSE
    assert seen["method"] == "POST"
    assert seen["url"] == f"{required_base_url()}/chat/completions"
    assert seen["body"] == CHAT_PAYLOAD
    expected_auth = API_KEY if PROVIDER.requires_api_key else None
    assert seen["authorization"] == expected_auth


def test_chat_base_url_override() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json=CHAT_RESPONSE)

    client = make_client(handler)

    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers=auth_headers(**{"X-Wirepod-Base-Url": f"{BASE_URL}/"}),
    )

    assert response.status_code == 200
    assert seen["url"] == f"{BASE_URL}/chat/completions"


@pytest.mark.skipif(PROVIDER.requires_api_key, reason="provider requires api key")
def test_optional_api_key_is_forwarded_when_provided() -> None:
    seen: dict[str, str | None] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(200, json=CHAT_RESPONSE)

    client = make_client(handler)

    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"Authorization": API_KEY, "X-Wirepod-Base-Url": BASE_URL},
    )

    assert response.status_code == 200
    assert seen["authorization"] == API_KEY


@pytest.mark.skipif(not PROVIDER.requires_api_key, reason="provider does not require api key")
def test_chat_requires_api_key() -> None:
    client = make_client(lambda request: httpx.Response(200, json=CHAT_RESPONSE))

    response = client.post(
        "/v1/chat/completions",
        json=CHAT_PAYLOAD,
        headers={"X-Wirepod-Base-Url": BASE_URL},
    )

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"


@pytest.mark.skipif(PROVIDER.default_base_url is not None, reason="provider has default base url")
def test_chat_requires_base_url() -> None:
    client = make_client(lambda request: httpx.Response(200, json=CHAT_RESPONSE))

    response = client.post("/v1/chat/completions", json=CHAT_PAYLOAD, headers=auth_headers())

    assert response.status_code == 400
    assert "X-Wirepod-Base-Url" in response.json()["error"]["message"]


def test_models_proxies_dynamic_list() -> None:
    seen: dict[str, object] = {}
    models_payload = {"object": "list", "data": [{"id": "model-a"}, {"id": "model-b"}]}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        return httpx.Response(200, json=models_payload)

    client = make_client(handler)

    response = client.get("/v1/models", headers=base_headers())

    assert response.status_code == 200
    body = response.json()
    if PROVIDER.model_catalog:
        catalog_ids = [model_id for model_id, _ in PROVIDER.model_catalog]
        assert [item["id"] for item in body["data"][: len(catalog_ids)]] == catalog_ids
        labels = {item["id"]: item.get("name") for item in body["data"]}
        for model_id, label in PROVIDER.model_catalog:
            assert labels[model_id] == label
        assert [item["id"] for item in body["data"][len(catalog_ids) :]] == [
            "model-a",
            "model-b",
        ]
    else:
        assert body == models_payload
    assert seen["method"] == "GET"
    assert seen["url"] == f"{required_base_url()}/models"
    expected_auth = API_KEY if PROVIDER.requires_api_key else None
    assert seen["authorization"] == expected_auth


def test_upstream_error_is_passed_through() -> None:
    upstream_error = {"error": {"message": "invalid api key", "type": "authentication_error"}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json=upstream_error)

    client = make_client(handler)

    response = client.post("/v1/chat/completions", json=CHAT_PAYLOAD, headers=base_headers())

    assert response.status_code == 401
    assert response.json() == upstream_error


def test_upstream_non_json_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="service unavailable")

    client = make_client(handler)

    response = client.post("/v1/chat/completions", json=CHAT_PAYLOAD, headers=base_headers())

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["type"] == "upstream_error"
    assert "service unavailable" in body["error"]["message"]


def test_network_error_returns_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler)

    response = client.post("/v1/chat/completions", json=CHAT_PAYLOAD, headers=base_headers())

    assert response.status_code == 502
    assert response.json()["error"]["type"] == "upstream_error"


def test_streaming_is_rejected() -> None:
    client = make_client(lambda request: httpx.Response(200, json={}))

    response = client.post(
        "/v1/chat/completions",
        json={"model": "test-model", "messages": [], "stream": True},
        headers=base_headers(),
    )

    assert response.status_code == 400
    assert "streaming" in response.json()["error"]["message"]
