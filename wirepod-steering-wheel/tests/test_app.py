from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.intents import ACTIONS, INTENTS, KNOWN_INTENTS, is_supported  # noqa: E402
from app.main import create_app  # noqa: E402

CORE = "http://core:8000"
ADAPTER = "http://wirepod-grpc-adapter:8000"
ADAPTER_PATHS = {
    "/intent",
    "/move",
    "/settings",
    "/eye_color",
    "/eye_color/current",
    "/say",
    "/play",
    "/volume",
    "/photo",
}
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
        self.adapter_payload: dict[str, Any] = {"ok": True}
        self.core_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == f"{CORE}/api/robots":
            if self.core_status >= 400:
                return httpx.Response(self.core_status, json={"detail": "core boom"})
            return httpx.Response(200, json=ROBOTS)
        if url.startswith(ADAPTER):
            path = url.removeprefix(ADAPTER)
            if path in ADAPTER_PATHS:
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


def adapter_request(backend: Backend) -> tuple[str, dict[str, Any]]:
    request = backend.requests[-1]
    return (
        str(request.url).removeprefix(ADAPTER),
        json.loads(request.content) if request.content else {},
    )


def test_health() -> None:
    client, _ = make_client()

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": "wirepod-steering-wheel"}


def test_catalog_contains_all_cloud_intents_and_supported_actions() -> None:
    client, _ = make_client()

    response = client.get("/intents")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["intents"]) == 65
    assert len(KNOWN_INTENTS) == 65
    assert len(INTENTS) == 65
    by_name = {item["name"]: item for item in payload["intents"]}
    assert set(by_name) == set(KNOWN_INTENTS)
    assert by_name["intent_imperative_dance"]["supported"] is True
    assert by_name["intent_imperative_dance"]["transport"] == "app_intent"
    assert by_name["intent_imperative_forward"]["transport"] == "move"
    assert by_name["intent_imperative_eyecolor"]["transport"] == "settings"
    assert by_name["intent_greeting_hello"]["transport"] == "say"
    assert by_name["intent_clock_time"]["supported"] is False
    assert payload["actions"]
    assert {action["id"] for action in payload["actions"]} == {a.id for a in ACTIONS}
    for action in payload["actions"]:
        assert action["intent"] in KNOWN_INTENTS
        assert is_supported(action["intent"]), action


def test_catalog_marks_documented_intents_and_actions() -> None:
    client, _ = make_client()

    payload = client.get("/intents").json()
    documented_actions = {a["id"] for a in payload["actions"] if a["documented"]}
    assert documented_actions == {
        "volume_1",
        "volume_2",
        "volume_3",
        "volume_4",
        "volume_5",
        "noaudio",
        "eyecolor_blue",
        "eyecolor_green",
        "eyecolor_lime",
        "eyecolor_orange",
        "eyecolor_purple",
        "eyecolor_teal",
        "eyecolor_yellow",
    }
    documented_intents = {i["name"] for i in payload["intents"] if i["documented"]}
    assert documented_intents == {
        "intent_imperative_volumelevel_extend",
        "intent_system_noaudio",
        "intent_imperative_eyecolor",
        "intent_imperative_eyecolor_specific_extend",
    }
    assert all("documented" in action for action in payload["actions"])
    assert all("documented" in intent for intent in payload["intents"])


def test_catalog_marks_quick_actions() -> None:
    client, _ = make_client()

    payload = client.get("/intents").json()
    quick = {a["id"] for a in payload["actions"] if a["quick"]}
    assert quick == {"explore", "sleep", "charger"}
    assert all("quick" in action for action in payload["actions"])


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


def test_send_intent_maps_cloud_name_to_app_intent() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_explore_start", "param": ""},
    )

    assert response.status_code == 200
    assert response.json()["ok"] is True
    path, body = adapter_request(backend)
    assert path == "/intent"
    assert body == {"esn": "0c01", "intent": "explore_start", "param": ""}


def test_send_intent_maps_eye_color_to_settings() -> None:
    client, backend = make_client()
    param = json.dumps({"eye_color": "COLOR_BLUE"})

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_imperative_eyecolor", "param": param},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/settings"
    assert body == {"esn": "0c01", "eye_color": "COLOR_BLUE"}


def test_send_intent_maps_volume_level_to_settings() -> None:
    client, backend = make_client()
    param = json.dumps({"volume_level": "VOLUME_3"})

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_imperative_volumelevel_extend", "param": param},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/settings"
    assert body == {"esn": "0c01", "volume_level": "VOLUME_3"}


def test_send_intent_noaudio_mutes_volume() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_system_noaudio"},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/settings"
    assert body == {"esn": "0c01", "volume_level": "VOLUME_MUTE"}


def test_send_intent_maps_movement_to_move() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_imperative_forward"},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/move"
    assert body == {"esn": "0c01", "left": 120.0, "right": 120.0, "duration": 0.8}


def test_send_intent_maps_play_intent_to_play_specific() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_play_rollcube"},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/intent"
    assert body == {
        "esn": "0c01",
        "intent": "intent_play_specific",
        "param": '{"entity_behavior": "roll_cube"}',
    }


def test_send_intent_maps_speech_fallback_to_say() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_greeting_hello"},
    )

    assert response.status_code == 200
    path, body = adapter_request(backend)
    assert path == "/say"
    assert body == {"esn": "0c01", "text": "Hello!"}


def test_send_intent_converts_timer_and_username_params() -> None:
    client, backend = make_client()

    timer = client.post(
        "/intent",
        json={
            "esn": "0c01",
            "intent": "intent_clock_settimer_extend",
            "param": '{"timer_duration": 5}',
        },
    )
    path, body = adapter_request(backend)
    assert timer.status_code == 200
    assert path == "/intent"
    assert body["intent"] == "intent_clock_settimer"
    assert body["param"] == "xxxxx"

    username = client.post(
        "/intent",
        json={
            "esn": "0c01",
            "intent": "intent_names_username_extend",
            "param": '{"username": "Alice"}',
        },
    )
    path, body = adapter_request(backend)
    assert username.status_code == 200
    assert body == {"esn": "0c01", "intent": "intent_meet_victor", "param": "Alice"}


def test_send_intent_rejects_invalid_param() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={
            "esn": "0c01",
            "intent": "intent_imperative_eyecolor",
            "param": '{"eye_color": "COLOR_NEON"}',
        },
    )

    assert response.status_code == 400
    assert "eye_color" in response.json()["detail"]
    assert backend.requests == []


def test_send_intent_rejects_unsupported_cloud_intent() -> None:
    client, backend = make_client()

    response = client.post(
        "/intent",
        json={"esn": "0c01", "intent": "intent_clock_time"},
    )

    assert response.status_code == 400
    assert "cloud-only" in response.json()["detail"]
    assert backend.requests == []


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
    assert names == ["list_robots", "list_intents", "send_intent", "take_photo"]
    send_schema = tools[2]["function"]["parameters"]
    assert set(send_schema["required"]) == {"esn", "intent"}
    photo_schema = tools[3]["function"]["parameters"]
    assert set(photo_schema["required"]) == {"esn"}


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
    path, body = adapter_request(backend)
    assert path == "/intent"
    assert body["intent"] == "intent_imperative_dance"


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


def test_speak_forwards_audio_to_grpc_adapter() -> None:
    client, backend = make_client()

    response = client.post(
        "/speak",
        json={
            "esn": "0c01",
            "audio_base64": "AQIDBA==",
            "sample_rate": 16000,
            "volume": 80,
        },
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    path, body = adapter_request(backend)
    assert path == "/play"
    assert body == {
        "esn": "0c01",
        "audio_base64": "AQIDBA==",
        "sample_rate": 16000,
        "volume": 80,
    }


def test_eye_color_forwards_custom_color_to_grpc_adapter() -> None:
    backend = Backend()
    backend.adapter_payload = {
        "ok": True,
        "esn": "0c01",
        "hue": 0.6,
        "saturation": 0.75,
    }
    client, _ = make_client(backend)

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
    assert adapter_request(backend) == (
        "/eye_color",
        {"esn": "0c01", "hue": 0.6, "saturation": 0.75},
    )


def test_current_eye_color_forwards_to_grpc_adapter() -> None:
    backend = Backend()
    backend.adapter_payload = {
        "ok": True,
        "esn": "0c01",
        "hue": 0.57,
        "saturation": 1.0,
        "custom": False,
        "eye_color": "COLOR_BLUE",
    }
    client, _ = make_client(backend)

    response = client.post("/eye_color/current", json={"esn": "0c01"})

    assert response.status_code == 200
    assert response.json() == backend.adapter_payload
    assert adapter_request(backend) == ("/eye_color/current", {"esn": "0c01"})


def test_current_eye_color_requires_esn() -> None:
    client, backend = make_client()

    response = client.post("/eye_color/current", json={"esn": "  "})

    assert response.status_code == 422
    assert backend.requests == []


def test_eye_color_validates_ranges_and_esn() -> None:
    client, _ = make_client()

    bad_hue = client.post(
        "/eye_color",
        json={"esn": "0c01", "hue": 1.1, "saturation": 0.5},
    )
    bad_sat = client.post(
        "/eye_color",
        json={"esn": "0c01", "hue": 0.5, "saturation": 1.5},
    )
    no_esn = client.post(
        "/eye_color",
        json={"esn": "  ", "hue": 0.5, "saturation": 0.5},
    )

    assert bad_hue.status_code == 422
    assert bad_sat.status_code == 422
    assert no_esn.status_code == 422


def test_volume_forwards_to_grpc_adapter() -> None:
    backend = Backend()
    backend.adapter_payload = {"ok": True, "esn": "0c01", "volume": 4}
    client, _ = make_client(backend)

    response = client.post("/volume", json={"esn": "0c01"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "esn": "0c01", "volume": 4}
    assert adapter_request(backend) == ("/volume", {"esn": "0c01"})


def test_volume_requires_esn() -> None:
    client, backend = make_client()

    response = client.post("/volume", json={"esn": "  "})

    assert response.status_code == 422
    assert backend.requests == []


def test_speak_maps_adapter_error() -> None:
    backend = Backend()
    backend.adapter_status = 422
    client, _ = make_client(backend)

    response = client.post(
        "/speak",
        json={"esn": "0c01", "audio_base64": "AQIDBA=="},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "adapter boom"


def test_tool_call_take_photo_returns_image_payload() -> None:
    backend = Backend()
    backend.adapter_payload = {
        "ok": True,
        "esn": "0c01",
        "image_base64": "anBlZw==",
        "mime_type": "image/jpeg",
        "encoding": 7,
    }
    client, _ = make_client(backend)

    response = client.post(
        "/tools/call",
        json={"name": "take_photo", "arguments": {"esn": "0c01"}},
    )

    assert response.status_code == 200
    content = response.json()["content"]
    assert content["image_base64"] == "anBlZw=="
    assert content["mime_type"] == "image/jpeg"
    path, body = adapter_request(backend)
    assert path == "/photo"
    assert body == {"esn": "0c01", "high_resolution": True}


def test_tool_call_take_photo_returns_error_content() -> None:
    backend = Backend()
    backend.adapter_status = 502
    client, _ = make_client(backend)

    response = client.post(
        "/tools/call",
        json={"name": "take_photo", "arguments": {"esn": "0c01"}},
    )

    assert response.status_code == 200
    assert response.json()["content"] == "error: adapter boom"
