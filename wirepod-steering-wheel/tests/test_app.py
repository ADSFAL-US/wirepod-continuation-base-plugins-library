from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.intents import ACTIONS, INTENTS, KNOWN_INTENTS  # noqa: E402
from app.main import create_app  # noqa: E402

CORE = "http://core:8000"
ADAPTER = "http://wirepod-grpc-adapter:8000"
ROBOTS = [
    {
        "esn": "0c01",
        "name": "Vector",
        "ip": "192.168.1.50",
        "status": "active",
    }
]


class Backend:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.adapter_status = 200
        self.adapter_payload: dict[str, Any] = {
            "ok": True,
            "esn": "0c01",
            "intent": "intent_imperative_dance",
            "param": "",
        }
        self.core_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == f"{CORE}/api/robots":
            if self.core_status >= 400:
                return httpx.Response(self.core_status, json={"detail": "core boom"})
            return httpx.Response(200, json=ROBOTS)
        if url == f"{ADAPTER}/intent":
            if self.adapter_status >= 400:
                return httpx.Response(
                    self.adapter_status,
                    json={"detail": "adapter boom"},
                )
            return httpx.Response(200, json=self.adapter_payload)
        return httpx.Response(404, json={"detail": f"unexpected {url}"})


def make_client(backend: Backend | None = None) -> tuple[TestClient, Backend]:
    backend = backend or Backend()
    app = create_app(
        core_url=CORE,
        grpc_adapter_url=ADAPTER,
        transport=httpx.MockTransport(backend),
    )
    return TestClient(app), backend


def test_health() -> None:
    client, _ = make_client()

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": "wirepod-steering-wheel"}


def test_catalog_contains_all_cloud_intents_and_actions() -> None:
    client, _ = make_client()

    response = client.get("/intents")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["intents"]) == 65
    assert len(KNOWN_INTENTS) == 65
    assert len(INTENTS) == 65
    names = {item["name"] for item in payload["intents"]}
    assert names == set(KNOWN_INTENTS)
    assert payload["actions"]
    assert {action["id"] for action in payload["actions"]} == {a.id for a in ACTIONS}
    for action in payload["actions"]:
        assert action["intent"] in KNOWN_INTENTS


def test_robots_proxies_core_list() -> None:
    client, backend = make_client()

    response = client.get("/robots")

    assert response.status_code == 200
    assert response.json() == {"robots": ROBOTS}
    assert [str(request.url) for request in backend.requests] == [f"{CORE}/api/robots"]


def test_robots_core_failure_returns_502() -> None:
    backend = Backend()
    backend.core_status = 500
    client, _ = make_client(backend)

    response = client.get("/robots")

    assert response.status_code == 502
    assert "core boom" in response.json()["detail"]


def test_send_intent_forwards_to_grpc_adapter() -> None:
    client, backend = make_client()
    param = json.dumps({"volume_level": "VOLUME_3"})

    response = client.post(
        "/intent",
        json={
            "esn": "0c01",
            "intent": "intent_imperative_volumelevel_extend",
            "param": param,
        },
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    adapter_request = backend.requests[-1]
    assert adapter_request.method == "POST"
    assert str(adapter_request.url) == f"{ADAPTER}/intent"
    assert json.loads(adapter_request.content) == {
        "esn": "0c01",
        "intent": "intent_imperative_volumelevel_extend",
        "param": param,
    }


def test_send_intent_rejects_unknown_intent_without_calling_adapter() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_not_real"},
    )

    assert response.status_code == 400
    assert "unknown intent" in response.json()["detail"]
    assert backend.requests == []


def test_send_intent_preserves_adapter_client_error() -> None:
    backend = Backend()
    backend.adapter_status = 404
    client, _ = make_client(backend)

    response = client.post(
        "/intent",
        json={"esn": "ghost", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "adapter boom"


def test_send_intent_maps_adapter_5xx_to_502() -> None:
    backend = Backend()
    backend.adapter_status = 503
    client, _ = make_client(backend)

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "adapter boom"


def test_tools_lists_agent_functions() -> None:
    client, _ = make_client()

    response = client.get("/tools")

    assert response.status_code == 200
    tools = response.json()["tools"]
    names = [tool["function"]["name"] for tool in tools]
    assert names == ["list_robots", "list_intents", "send_intent"]
    send_schema = tools[2]["function"]["parameters"]
    assert set(send_schema["required"]) == {"esn", "intent"}


def test_tool_call_list_robots() -> None:
    client, _ = make_client()

    response = client.post("/tools/call", json={"name": "list_robots", "arguments": {}})

    assert response.status_code == 200
    assert response.json() == {"content": {"robots": ROBOTS}}


def test_tool_call_list_intents() -> None:
    client, _ = make_client()

    response = client.post("/tools/call", json={"name": "list_intents", "arguments": {}})

    assert response.status_code == 200
    content = response.json()["content"]
    assert len(content["intents"]) == 65
    assert content["known_intents_count"] == 65
    assert content["actions"]


def test_tool_call_send_intent() -> None:
    client, backend = make_client()

    response = client.post(
        "/tools/call",
        json={
            "name": "send_intent",
            "arguments": {"esn": "0c01", "intent": "intent_imperative_dance"},
        },
    )

    assert response.status_code == 200
    assert response.json()["content"]["ok"] is True
    assert json.loads(backend.requests[-1].content)["intent"] == "intent_imperative_dance"


def test_tool_call_send_intent_returns_error_content_on_failure() -> None:
    backend = Backend()
    backend.adapter_status = 502
    client, _ = make_client(backend)

    response = client.post(
        "/tools/call",
        json={
            "name": "send_intent",
            "arguments": {"esn": "0c01", "intent": "intent_imperative_dance"},
        },
    )

    assert response.status_code == 200
    assert response.json()["content"] == "error: adapter boom"


def test_tool_call_unknown_tool_returns_404() -> None:
    client, _ = make_client()

    response = client.post("/tools/call", json={"name": "nope", "arguments": {}})

    assert response.status_code == 404


def test_tool_call_send_intent_validates_arguments() -> None:
    client, _ = make_client()

    response = client.post(
        "/tools/call",
        json={"name": "send_intent", "arguments": {"esn": 123, "intent": "intent_greeting_hello"}},
    )

    assert response.status_code == 400
