from __future__ import annotations

import json
from typing import Any

import grpc
import httpx
import pytest
from fastapi.testclient import TestClient

from app.grpc_client import (
    APP_INTENT_METHOD,
    GrpcAdapterError,
    PeerCertificate,
    RobotGrpcClient,
    encode_app_intent_request,
)
from app.main import create_app

CORE = "http://core:8000"
CONNECTION_URL = f"{CORE}/api/robots/0c01/connection"


def make_client(handler, sender=None) -> TestClient:
    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(handler),
        intent_sender=sender,
    )
    return TestClient(app)


def connection_handler(request: httpx.Request) -> httpx.Response:
    if str(request.url) == CONNECTION_URL:
        return httpx.Response(
            200,
            json={"esn": "0c01", "ip": "192.168.1.50", "guid": "token-123"},
        )
    return httpx.Response(404, json={"detail": "not found"})


def test_health() -> None:
    client = make_client(lambda request: httpx.Response(200, json={}))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": "wirepod-grpc-adapter"}


def test_send_intent_resolves_robot_and_calls_sender() -> None:
    calls: list[tuple[str, str, str, str]] = []

    def sender(ip: str, guid: str, intent: str, param: str) -> None:
        calls.append((ip, guid, intent, param))

    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return connection_handler(request)

    client = make_client(handler, sender)
    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_imperative_dance", "param": ""},
    )

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "esn": "0c01",
        "intent": "intent_imperative_dance",
        "param": "",
    }
    assert calls == [("192.168.1.50", "token-123", "intent_imperative_dance", "")]
    assert seen_urls == [CONNECTION_URL]


def test_send_intent_passes_param() -> None:
    captured: list[tuple[str, str, str, str]] = []

    def sender(ip: str, guid: str, intent: str, param: str) -> None:
        captured.append((ip, guid, intent, param))

    client = make_client(connection_handler, sender)
    response = client.post(
        "/intent",
        json={
            "esn": "0c01",
            "intent": "intent_imperative_volumelevel_extend",
            "param": json.dumps({"volume_level": "VOLUME_3"}),
        },
    )

    assert response.status_code == 200
    assert captured == [
        (
            "192.168.1.50",
            "token-123",
            "intent_imperative_volumelevel_extend",
            '{"volume_level": "VOLUME_3"}',
        )
    ]


def test_send_intent_unknown_robot_returns_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "robot 'ghost' not found"})

    client = make_client(handler, lambda *_: None)
    response = client.post("/intent", json={"esn": "ghost", "intent": "intent_greeting_hello"})

    assert response.status_code == 404
    assert "not found" in response.json()["detail"]


def test_send_intent_missing_guid_returns_409() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"esn": "0c01", "ip": "192.168.1.50", "guid": ""},
        )

    client = make_client(handler, lambda *_: None)
    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 409
    assert "guid" in response.json()["detail"]


def test_send_intent_grpc_failure_returns_502() -> None:
    def sender(*_: str) -> None:
        raise GrpcAdapterError("robot gRPC error (UNAVAILABLE): offline")

    client = make_client(connection_handler, sender)
    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 502
    assert "UNAVAILABLE" in response.json()["detail"]


def test_send_intent_core_unreachable_returns_502() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(handler, lambda *_: None)
    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 502
    assert "cannot reach core" in response.json()["detail"]


def test_send_intent_empty_intent_is_rejected() -> None:
    client = make_client(connection_handler, lambda *_: None)
    response = client.post("/intent", json={"esn": "0c01", "intent": "  "})

    assert response.status_code == 422


def test_encode_app_intent_request_omits_empty_param() -> None:
    payload = encode_app_intent_request("intent_imperative_dance")

    assert payload[0] == 0x0A
    assert b"intent_imperative_dance" in payload
    assert payload.count(b"intent_imperative_dance") == 1
    assert len(payload) == 2 + len(b"intent_imperative_dance")


def test_encode_app_intent_request_with_param_has_second_field() -> None:
    payload = encode_app_intent_request("intent_test", "value")

    expected = b"\x0a\x0bintent_test\x12\x05value"
    assert payload == expected


class FakeRpcError(grpc.RpcError):
    def __init__(self, code: str, details: str) -> None:
        super().__init__(details)
        self._code = code
        self._details = details

    def code(self):
        return self

    def name(self) -> str:
        return self._code

    def details(self) -> str:
        return self._details


class FakeCall:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    def __call__(self, payload: bytes, **kwargs: Any) -> bytes:
        self.calls.append((payload, kwargs))
        if self.error is not None:
            raise self.error
        return b""


class FakeChannel:
    def __init__(self, call: FakeCall) -> None:
        self.call = call
        self.method: str | None = None
        self.closed = False

    def unary_unary(self, method: str, **kwargs: Any) -> FakeCall:
        self.method = method
        return self.call

    def close(self) -> None:
        self.closed = True


def _client_with_fake_channel(
    call: FakeCall,
) -> tuple[RobotGrpcClient, FakeChannel, dict[str, Any]]:
    channel = FakeChannel(call)
    captured: dict[str, Any] = {}
    peer = PeerCertificate(pem=b"CERT", server_name="Vector-0C01")

    def factory(target: str, credentials: Any, options: Any = None) -> FakeChannel:
        captured["target"] = target
        captured["options"] = options
        return channel

    client = RobotGrpcClient(
        port=443,
        timeout=7.0,
        cert_fetcher=lambda host, port, timeout: peer,
        channel_factory=factory,
    )
    return client, channel, captured


def test_robot_grpc_client_calls_app_intent_with_auth() -> None:
    call = FakeCall()
    client, channel, captured = _client_with_fake_channel(call)

    client.send_app_intent("192.168.1.50", "token-123", "intent_imperative_dance", '{"a":1}')

    assert captured["target"] == "192.168.1.50:443"
    assert capture_option(captured["options"], "grpc.ssl_target_name_override") == "Vector-0C01"
    assert channel.method == APP_INTENT_METHOD
    assert channel.closed is True
    assert len(call.calls) == 1
    payload, kwargs = call.calls[0]
    assert payload == encode_app_intent_request("intent_imperative_dance", '{"a":1}')
    assert kwargs["timeout"] == 7.0
    assert kwargs["metadata"] == (("authorization", "Bearer token-123"),)


def capture_option(options: Any, key: str) -> Any:
    for option_key, value in options or ():
        if option_key == key:
            return value
    return None


def test_robot_grpc_client_maps_rpc_error() -> None:
    call = FakeCall(
        error=FakeRpcError("UNAVAILABLE", "connection refused"),
    )
    client, channel, _ = _client_with_fake_channel(call)

    with pytest.raises(GrpcAdapterError, match="UNAVAILABLE"):
        client.send_app_intent("192.168.1.50", "token-123", "intent_imperative_dance")

    assert channel.closed is True
