from __future__ import annotations

import base64
from typing import Any

import httpx
from app.audio_hub import AudioHub
from app.grpc_client import (
    _encode_length_delimited as encode_bytes_field,
)
from app.grpc_client import (
    _encode_varint_field as encode_varint_field,
)
from app.grpc_client import (
    decode_audio_feed_response,
    decode_capture_image_response,
    decode_robot_settings_eye_color,
    decode_robot_settings_volume,
    encode_audio_chunk_request,
    encode_audio_complete_request,
    encode_audio_prepare_request,
    encode_audio_stream_requests,
    encode_capture_image_request,
    encode_pull_jdocs_request,
)
from app.main import create_app
from fastapi.testclient import TestClient

CORE = "http://core:8000"
CONNECTION_URL = f"{CORE}/api/robots/0c01/connection"


def connection_handler(request: httpx.Request) -> httpx.Response:
    if str(request.url) == CONNECTION_URL:
        return httpx.Response(
            200,
            json={"esn": "0c01", "ip": "192.168.1.50", "guid": "token-123"},
        )
    return httpx.Response(404, json={"detail": "not found"})


def test_decode_audio_feed_response_reads_firmware_field_five() -> None:
    raw = encode_varint_field(1, 123) + encode_bytes_field(5, b"\x01\x02\x03\x04")

    assert decode_audio_feed_response(raw) == b"\x01\x02\x03\x04"


def test_decode_audio_feed_response_falls_back_to_sdk_field_three() -> None:
    raw = encode_varint_field(1, 123) + encode_bytes_field(3, b"\x05\x06")

    assert decode_audio_feed_response(raw) == b"\x05\x06"


def test_encode_audio_stream_requests_starts_and_completes() -> None:
    messages = list(
        encode_audio_stream_requests(
            b"\x00" * 2048,
            sample_rate=16000,
            volume=80,
            pace=False,
        )
    )

    assert len(messages) == 4
    assert messages[0] == encode_audio_prepare_request(16000, 80)
    assert messages[1] == encode_audio_chunk_request(b"\x00" * 1024)
    assert messages[-1] == encode_audio_complete_request()


def test_decode_capture_image_response_extracts_encoding_and_data() -> None:
    status = encode_bytes_field(2, b"ok")
    raw = (
        encode_bytes_field(1, status)
        + encode_varint_field(4, 7)
        + encode_bytes_field(5, b"jpeg-bytes")
    )

    data, encoding = decode_capture_image_response(raw)

    assert data == b"jpeg-bytes"
    assert encoding == 7


def test_capture_image_request_encodes_high_resolution_flag() -> None:
    assert encode_capture_image_request(True) == encode_varint_field(1, 1)
    assert encode_capture_image_request(False) == b""


def test_pull_jdocs_request_encodes_packed_robot_settings() -> None:
    assert encode_pull_jdocs_request() == encode_bytes_field(1, b"\x00")


def test_decode_robot_settings_volume_reads_master_volume() -> None:
    doc = encode_bytes_field(4, b'{"master_volume": 4, "locale": "ru-RU"}')
    named_jdoc = encode_bytes_field(2, doc)
    raw = encode_bytes_field(2, named_jdoc)

    assert decode_robot_settings_volume(raw) == 4


def test_decode_robot_settings_eye_color_reads_custom_color() -> None:
    doc = encode_bytes_field(
        4,
        b'{"eye_color": 0, "custom_eye_color": {"enabled": true, "hue": 0.6, "saturation": 0.75}}',
    )
    named_jdoc = encode_bytes_field(2, doc)
    raw = encode_bytes_field(2, named_jdoc)

    assert decode_robot_settings_eye_color(raw) == {
        "hue": 0.6,
        "saturation": 0.75,
        "custom": True,
        "eye_color": None,
    }


def test_decode_robot_settings_eye_color_reads_preset_color() -> None:
    doc = encode_bytes_field(
        4,
        b'{"eye_color": 4, "custom_eye_color": {"enabled": false, "hue": 0.6, "saturation": 0.75}}',
    )
    named_jdoc = encode_bytes_field(2, doc)
    raw = encode_bytes_field(2, named_jdoc)

    assert decode_robot_settings_eye_color(raw) == {
        "hue": None,
        "saturation": None,
        "custom": False,
        "eye_color": 4,
    }


def test_eye_color_current_endpoint_returns_custom_color() -> None:
    calls: list[tuple[str, str]] = []

    def getter(ip: str, guid: str) -> dict[str, Any]:
        calls.append((ip, guid))
        return {"hue": 0.6, "saturation": 0.75, "custom": True, "eye_color": None}

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        eye_color_getter=getter,
    )
    client = TestClient(app)

    response = client.post("/eye_color/current", json={"esn": "0c01"})

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "esn": "0c01",
        "hue": 0.6,
        "saturation": 0.75,
        "custom": True,
        "eye_color": None,
    }
    assert calls == [("192.168.1.50", "token-123")]


def test_eye_color_current_endpoint_maps_preset_color() -> None:
    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        eye_color_getter=lambda ip, guid: {
            "hue": None,
            "saturation": None,
            "custom": False,
            "eye_color": 4,
        },
    )
    client = TestClient(app)

    response = client.post("/eye_color/current", json={"esn": "0c01"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["custom"] is False
    assert payload["eye_color"] == "COLOR_BLUE"
    assert payload["hue"] == 0.57
    assert payload["saturation"] == 1.0


def test_volume_endpoint_returns_robot_volume() -> None:
    calls: list[tuple[str, str]] = []

    def getter(ip: str, guid: str) -> int:
        calls.append((ip, guid))
        return 3

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        volume_getter=getter,
    )
    client = TestClient(app)

    response = client.post("/volume", json={"esn": "0c01"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "esn": "0c01", "volume": 3}
    assert calls == [("192.168.1.50", "token-123")]


def test_play_endpoint_decodes_audio_and_calls_player() -> None:
    calls: list[dict[str, Any]] = []

    def player(ip: str, guid: str, pcm: bytes, **kwargs: Any) -> None:
        calls.append({"ip": ip, "guid": guid, "pcm": pcm, **kwargs})

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        audio_player=player,
    )
    client = TestClient(app)
    pcm = b"\x01\x00\x02\x00"

    response = client.post(
        "/play",
        json={
            "esn": "0c01",
            "audio_base64": base64.b64encode(pcm).decode(),
            "sample_rate": 16000,
            "volume": 70,
        },
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert calls == [
        {
            "ip": "192.168.1.50",
            "guid": "token-123",
            "pcm": pcm,
            "sample_rate": 16000,
            "volume": 70,
        }
    ]


def test_play_endpoint_rejects_invalid_base64() -> None:
    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        audio_player=lambda *args, **kwargs: None,
    )
    client = TestClient(app)

    response = client.post("/play", json={"esn": "0c01", "audio_base64": "%%%"})

    assert response.status_code == 422


def test_photo_endpoint_returns_base64_image() -> None:
    def capturer(ip: str, guid: str, **kwargs: Any) -> tuple[bytes, int]:
        return b"jpeg", 7

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        photo_capturer=capturer,
    )
    client = TestClient(app)

    response = client.post("/photo", json={"esn": "0c01"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["mime_type"] == "image/jpeg"
    assert base64.b64decode(payload["image_base64"]) == b"jpeg"


def test_audio_hub_fans_out_stream_to_subscribers() -> None:
    import threading
    import time

    calls: list[tuple[str, str]] = []
    release = threading.Event()

    def opener(ip: str, guid: str) -> Any:
        calls.append((ip, guid))
        release.wait(2)
        yield b"\x01\x02"
        yield b"\x03\x04"

    hub = AudioHub(opener)
    first = hub.subscribe("192.168.1.50", "token")
    second = hub.subscribe("192.168.1.50", "token")
    release.set()

    assert next(first) == b"\x01\x02"
    assert next(second) == b"\x01\x02"
    assert next(first) == b"\x03\x04"
    assert next(second) == b"\x03\x04"
    assert calls == [("192.168.1.50", "token")]
    first.close()
    second.close()
    for _ in range(50):
        if hub.active_workers() == 0:
            break
        time.sleep(0.01)
    assert hub.active_workers() == 0


def test_audio_stream_endpoint_streams_pcm_chunks() -> None:
    def opener(ip: str, guid: str) -> Any:
        yield b"\x01\x02"
        yield b"\x03\x04"

    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(connection_handler),
        audio_feed_opener=opener,
    )
    client = TestClient(app)

    response = client.get("/audio/stream", params={"esn": "0c01"})

    assert response.status_code == 200
    assert response.content == b"\x01\x02\x03\x04"
    assert response.headers["x-audio-format"] == "s16le"
