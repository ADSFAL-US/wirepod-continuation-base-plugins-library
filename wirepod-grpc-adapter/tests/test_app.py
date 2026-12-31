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
    check_response_status,
    check_update_settings_response,
    decode_response_status,
    encode_app_intent_request,
    encode_behavior_control_request,
    encode_control_release_request,
    encode_drive_wheels_request,
    encode_say_text_request,
    encode_update_settings_request,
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


def test_encode_update_settings_request_eye_color() -> None:
    payload = encode_update_settings_request(eye_color=4)

    assert payload == b"\x0a\x04\x10\x04\x1a\x00"


def test_encode_update_settings_request_custom_eye_color() -> None:
    payload = encode_update_settings_request(custom_eye_color=(0.5, 1.0))

    assert payload == b"\x0a\x0e\x1a\x0c\x0d\x00\x00\x00\x3f\x15\x00\x00\x80\x3f\x18\x01"


def test_encode_update_settings_request_volume() -> None:
    payload = encode_update_settings_request(volume_level=5)

    assert payload == b"\x0a\x02\x38\x05"


def test_encode_update_settings_request_requires_setting() -> None:
    with pytest.raises(ValueError, match="setting"):
        encode_update_settings_request()


def test_decode_response_status() -> None:
    assert decode_response_status(b"\x0a\x02\x08\x03") == 3
    assert decode_response_status(b"\x0a\x02\x08\x64") == 100
    assert decode_response_status(b"") is None


def test_check_response_status_accepts_success_and_rejects_errors() -> None:
    check_response_status(APP_INTENT_METHOD, b"\x0a\x02\x08\x03")
    check_response_status(APP_INTENT_METHOD, b"")
    with pytest.raises(GrpcAdapterError, match="FORBIDDEN"):
        check_response_status(APP_INTENT_METHOD, b"\x0a\x02\x08\x64")


def test_check_update_settings_response_rejects_update_in_progress() -> None:
    check_update_settings_response(b"\x0a\x02\x08\x03")
    check_update_settings_response(b"")
    with pytest.raises(GrpcAdapterError, match="ERROR_UPDATE_IN_PROGRESS"):
        check_update_settings_response(b"\x0a\x02\x08\x03\x10\x01")


def test_encode_say_text_request() -> None:
    payload = encode_say_text_request("Hi", duration_scalar=1.0)

    assert payload == b"\x0a\x02Hi\x10\x01\x1d\x00\x00\x80\x3f"


def test_encode_drive_wheels_request_contains_four_floats() -> None:
    payload = encode_drive_wheels_request(120.0, -120.0)

    assert len(payload) == 4 * 5
    assert payload[0] == 0x0D
    assert payload[5] == 0x15
    assert payload[10] == 0x1D
    assert payload[15] == 0x25


def test_encode_behavior_control_and_release() -> None:
    assert encode_behavior_control_request() == b"\x12\x02\x08\x14"
    assert encode_control_release_request() == b"\x0a\x00"


def make_ops_client(
    *,
    events: list[tuple[str, Any]],
) -> TestClient:
    def handler(request: httpx.Request) -> httpx.Response:
        events.append(("core", str(request.url)))
        return connection_handler(request)

    def move_sender(ip: str, guid: str, left: float, right: float, duration: float) -> None:
        events.append(("move", ip, guid, left, right, duration))

    def settings_sender(
        ip: str,
        guid: str,
        eye_color: int | None,
        volume_level: int | None,
    ) -> None:
        events.append(("settings", ip, guid, eye_color, volume_level))

    def eye_color_sender(
        ip: str,
        guid: str,
        hue: float,
        saturation: float,
    ) -> None:
        events.append(("eye_color", ip, guid, hue, saturation))

    def speech_sender(
        ip: str,
        guid: str,
        text: str,
        use_vector_voice: bool,
        duration_scalar: float,
    ) -> None:
        events.append(("say", ip, guid, text, use_vector_voice, duration_scalar))

    def intent_sender(ip: str, guid: str, intent: str, param: str) -> None:
        events.append(("intent", ip, guid, intent, param))

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(handler),
        intent_sender=intent_sender,
        move_sender=move_sender,
        settings_sender=settings_sender,
        eye_color_sender=eye_color_sender,
        speech_sender=speech_sender,
    )
    return TestClient(app)


def test_move_endpoint_calls_move_sender() -> None:
    events: list[tuple[str, Any]] = []
    client = make_ops_client(events=events)

    response = client.post(
        "/move",
        json={"esn": "0c01", "left": 120, "right": 120, "duration": 0.8},
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert ("move", "192.168.1.50", "token-123", 120.0, 120.0, 0.8) in events


def test_move_endpoint_rejects_bad_values() -> None:
    client = make_ops_client(events=[])

    too_fast = client.post("/move", json={"esn": "0c01", "left": 900, "right": 0})
    too_long = client.post(
        "/move",
        json={"esn": "0c01", "left": 1, "right": 1, "duration": 20},
    )

    assert too_fast.status_code == 422
    assert too_long.status_code == 422


def test_settings_endpoint_maps_eye_color_and_volume() -> None:
    events: list[tuple[str, Any]] = []
    client = make_ops_client(events=events)

    eye = client.post(
        "/settings",
        json={"esn": "0c01", "eye_color": "COLOR_BLUE"},
    )
    volume = client.post(
        "/settings",
        json={"esn": "0c01", "volume_level": "VOLUME_3"},
    )
    mute = client.post(
        "/settings",
        json={"esn": "0c01", "volume_level": "VOLUME_MUTE"},
    )

    assert eye.status_code == 200
    assert eye.json()["eye_color"] == "COLOR_BLUE"
    assert volume.status_code == 200
    assert mute.status_code == 200
    assert ("settings", "192.168.1.50", "token-123", 4, None) in events
    assert ("settings", "192.168.1.50", "token-123", None, 3) in events
    assert ("settings", "192.168.1.50", "token-123", None, 0) in events


def test_eye_color_endpoint_forwards_custom_color() -> None:
    events: list[tuple[str, Any]] = []
    client = make_ops_client(events=events)

    response = client.post(
        "/eye_color",
        json={"esn": "0c01", "hue": 0.6, "saturation": 0.75},
    )

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "esn": "0c01",
        "hue": 0.6,
        "saturation": 0.75,
    }
    assert ("eye_color", "192.168.1.50", "token-123", 0.6, 0.75) in events


def test_eye_color_endpoint_validates_ranges() -> None:
    client = make_ops_client(events=[])

    bad_hue = client.post(
        "/eye_color",
        json={"esn": "0c01", "hue": 1.2, "saturation": 0.5},
    )
    bad_sat = client.post(
        "/eye_color",
        json={"esn": "0c01", "hue": 0.5, "saturation": -0.1},
    )

    assert bad_hue.status_code == 422
    assert bad_sat.status_code == 422


def test_settings_endpoint_validates_unknown_enum() -> None:
    client = make_ops_client(events=[])

    response = client.post(
        "/settings",
        json={"esn": "0c01", "eye_color": "COLOR_NEON"},
    )
    empty = client.post("/settings", json={"esn": "0c01"})

    assert response.status_code == 422
    assert empty.status_code == 422


def test_say_endpoint_calls_speech_sender() -> None:
    events: list[tuple[str, Any]] = []
    client = make_ops_client(events=events)

    response = client.post("/say", json={"esn": "0c01", "text": "Hello!"})
    empty = client.post("/say", json={"esn": "0c01", "text": "   "})

    assert response.status_code == 200
    assert ("say", "192.168.1.50", "token-123", "Hello!", True, 1.0) in events
    assert empty.status_code == 422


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


class FakeResponses:
    def __init__(self, messages: list[bytes]) -> None:
        self._messages = messages
        self.cancelled = False

    def __iter__(self) -> FakeResponses:
        return self

    def __next__(self) -> bytes:
        if not self._messages:
            raise StopIteration
        return self._messages.pop(0)

    def cancel(self) -> None:
        self.cancelled = True


class FakeChannel:
    def __init__(self, call: FakeCall) -> None:
        self.call = call
        self.method: str | None = None
        self.closed = False
        self.unary_methods: list[str] = []
        self.stream_request_iterator: Any = None
        self.stream_metadata: Any = None
        self.responses = FakeResponses([b"\x0a\x00"])
        self.stream_calls = 0

    def unary_unary(self, method: str, **kwargs: Any) -> FakeCall:
        self.method = method
        self.unary_methods.append(method)
        return self.call

    def stream_stream(self, method: str, **kwargs: Any) -> Any:
        self.method = method

        def invoke(request_iterator: Any, **call_kwargs: Any) -> FakeResponses:
            self.stream_request_iterator = request_iterator
            self.stream_metadata = call_kwargs.get("metadata")
            self.stream_calls += 1
            return self.responses

        return invoke

    def close(self) -> None:
        self.closed = True


def _client_with_fake_channel(
    call: FakeCall,
) -> tuple[RobotGrpcClient, FakeChannel, dict[str, Any]]:
    channel = FakeChannel(call)
    captured: dict[str, Any] = {"factory_calls": 0, "cert_fetches": 0}
    peer = PeerCertificate(pem=b"CERT", server_name="Vector-0C01")

    def cert_fetcher(host: str, port: int, timeout: float) -> PeerCertificate:
        captured["cert_fetches"] += 1
        return peer

    def factory(target: str, credentials: Any, options: Any = None) -> FakeChannel:
        captured["factory_calls"] += 1
        captured["target"] = target
        captured["options"] = options
        return channel

    client = RobotGrpcClient(
        port=443,
        timeout=7.0,
        cert_fetcher=cert_fetcher,
        channel_factory=factory,
    )
    return client, channel, captured


def test_robot_grpc_client_calls_app_intent_with_auth() -> None:
    call = FakeCall()
    client, channel, captured = _client_with_fake_channel(call)

    client.send_app_intent("192.168.1.50", "token-123", "intent_imperative_dance", '{"a":1}')
    client.send_app_intent("192.168.1.50", "token-123", "intent_imperative_dance")
    client.send_app_intent("192.168.1.50", "other-token", "intent_imperative_dance")

    assert captured["target"] == "192.168.1.50:443"
    assert capture_option(captured["options"], "grpc.ssl_target_name_override") == "Vector-0C01"
    assert captured["cert_fetches"] == 2
    assert captured["factory_calls"] == 2
    assert channel.method == APP_INTENT_METHOD
    assert channel.closed is False
    assert len(call.calls) == 3
    payload, kwargs = call.calls[0]
    assert payload == encode_app_intent_request("intent_imperative_dance", '{"a":1}')
    assert kwargs["timeout"] == 7.0
    assert kwargs["metadata"] == (("authorization", "Bearer token-123"),)
    assert call.calls[1][1]["metadata"] == (("authorization", "Bearer token-123"),)
    assert call.calls[2][1]["metadata"] == (("authorization", "Bearer other-token"),)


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

    assert channel.closed is False


def test_robot_grpc_client_move_uses_behavior_stream_and_stops() -> None:
    call = FakeCall()
    client, channel, _ = _client_with_fake_channel(call)

    client.move("192.168.1.50", "token-123", 120.0, 120.0, 0.01)

    assert channel.stream_calls == 1
    assert channel.responses.cancelled is True
    assert channel.stream_metadata == (("authorization", "Bearer token-123"),)
    assert channel.unary_methods == [
        "/Anki.Vector.external_interface.ExternalInterface/DriveWheels",
        "/Anki.Vector.external_interface.ExternalInterface/StopAllMotors",
    ]
    sent = list(channel.stream_request_iterator)
    assert sent == [encode_behavior_control_request(), encode_control_release_request()]


def test_robot_grpc_client_say_text_uses_behavior_control() -> None:
    call = FakeCall()
    client, channel, _ = _client_with_fake_channel(call)

    client.say_text("192.168.1.50", "token-123", "Hello!")

    assert channel.stream_calls == 1
    assert channel.stream_metadata == (("authorization", "Bearer token-123"),)
    assert channel.unary_methods == [
        "/Anki.Vector.external_interface.ExternalInterface/SayText",
    ]
    assert channel.responses.cancelled is True
    sent = list(channel.stream_request_iterator)
    assert sent == [encode_behavior_control_request(), encode_control_release_request()]
