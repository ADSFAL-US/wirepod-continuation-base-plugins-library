from __future__ import annotations

import json
from typing import Any

import httpx
from app.agent import AgentRuntime, _visible_content
from app.main import create_app
from fastapi.testclient import TestClient

CORE = "http://core:8000"
TTS = "http://wirepod-tts:8000"
PROVIDER = "wirepod-test-provider"
CHAT_URL = f"http://{PROVIDER}:8000/v1/chat/completions"
STEERING = "http://wirepod-steering-wheel:8000"

PLUGINS = [
    {
        "name": PROVIDER,
        "status": "running",
        "methods": [
            {"id": "info", "http_method": "GET", "path": "/info"},
            {"id": "chat", "http_method": "POST", "path": "/v1/chat/completions"},
            {"id": "models", "http_method": "GET", "path": "/v1/models"},
        ],
    },
    {
        "name": "wirepod-steering-wheel",
        "status": "running",
        "methods": [
            {"id": "tools", "http_method": "GET", "path": "/tools"},
            {"id": "tool_call", "http_method": "POST", "path": "/tools/call"},
        ],
    },
]


def options_payload(speak: bool = True) -> dict[str, Any]:
    return {
        "schema": [],
        "values": {
            "provider": "test",
            "model": "test-model",
            "api_key": "",
            "base_url": "",
            "system_prompt": "Ты робот.",
            "max_tool_rounds": 5,
            "speak_responses": speak,
        },
    }


class Backend:
    def __init__(self) -> None:
        self.chat_requests: list[dict[str, Any]] = []
        self.tts_requests: list[dict[str, Any]] = []
        self.tool_requests: list[dict[str, Any]] = []
        self.chat_responses: list[dict[str, Any]] = []
        self.tts_status = 200
        self.speak = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"{CORE}/api/plugins/wirepod-agent-server/options":
            return httpx.Response(200, json=options_payload(self.speak))
        if url == f"{CORE}/api/plugins":
            return httpx.Response(200, json=PLUGINS)
        if url == f"http://{PROVIDER}:8000/info":
            return httpx.Response(
                200,
                json={
                    "id": "test",
                    "name": "Test",
                    "requires_api_key": False,
                    "supports_base_url": False,
                    "default_base_url": None,
                    "base_url_required": False,
                },
            )
        if url == CHAT_URL:
            body = json.loads(request.content)
            self.chat_requests.append(body)
            response = self.chat_responses.pop(0)
            return httpx.Response(200, json={"choices": [{"message": response}]})
        if url == f"{STEERING}/tools":
            return httpx.Response(
                200,
                json={
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "take_photo",
                                "description": "photo",
                                "parameters": {"type": "object", "properties": {}},
                            },
                        }
                    ]
                },
            )
        if url == f"{STEERING}/tools/call":
            body = json.loads(request.content)
            self.tool_requests.append(body)
            return httpx.Response(
                200,
                json={
                    "content": {
                        "ok": True,
                        "esn": "0c01",
                        "image_base64": "YWJj",
                        "mime_type": "image/jpeg",
                        "encoding": 7,
                    }
                },
            )
        if url == f"{TTS}/speak":
            body = json.loads(request.content)
            self.tts_requests.append(body)
            if self.tts_status >= 400:
                return httpx.Response(self.tts_status, json={"detail": "tts boom"})
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"detail": f"unexpected {url}"})


def test_visible_content_strips_think_blocks() -> None:
    assert _visible_content("<think>секрет</think>\nПривет!") == "Привет!"
    assert _visible_content(None) == ""
    assert _visible_content("a<think>b</think>c") == "ac"


def test_voice_loop_speaks_each_response_and_attaches_photo() -> None:
    backend = Backend()
    backend.chat_responses = [
        {
            "role": "assistant",
            "content": "<think>надо посмотреть</think>Сейчас посмотрю.",
            "reasoning_content": "скрытые размышления",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "steering-wheel__take_photo",
                        "arguments": json.dumps({"esn": "0c01"}),
                    },
                }
            ],
        },
        {
            "role": "assistant",
            "content": "<think>вижу кота</think>Вижу кота.",
            "reasoning_content": "ещё размышления",
        },
    ]
    app = create_app(
        core_url=CORE,
        tts_url=TTS,
        transport=httpx.MockTransport(backend),
    )
    client = TestClient(app)

    response = client.post(
        "/voice_message",
        json={"esn": "0c01", "message": "что ты видишь?"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == "Вижу кота."
    assert payload["spoken_responses"] == ["Сейчас посмотрю.", "Вижу кота."]
    assert payload["voice_errors"] == []
    assert payload["esn"] == "0c01"
    assert [item["text"] for item in backend.tts_requests] == [
        "Сейчас посмотрю.",
        "Вижу кота.",
    ]
    assert all(item["esn"] == "0c01" for item in backend.tts_requests)
    assert "скрытые размышления" not in json.dumps(backend.tts_requests, ensure_ascii=False)
    assert backend.tool_requests == [
        {"name": "take_photo", "arguments": {"esn": "0c01"}}
    ]

    second_request = backend.chat_requests[1]
    image_messages = [
        item
        for item in second_request["messages"]
        if item.get("role") == "user" and isinstance(item.get("content"), list)
    ]
    assert len(image_messages) == 1
    image_url = image_messages[0]["content"][1]["image_url"]["url"]
    assert image_url == "data:image/jpeg;base64,YWJj"
    assert "reasoning_content" not in json.dumps(second_request)
    assert "надо посмотреть" not in json.dumps(second_request, ensure_ascii=False)


def test_voice_message_reports_tts_failure_without_breaking_loop() -> None:
    backend = Backend()
    backend.tts_status = 500
    backend.chat_responses = [{"role": "assistant", "content": "Привет"}]
    app = create_app(core_url=CORE, tts_url=TTS, transport=httpx.MockTransport(backend))
    client = TestClient(app)

    response = client.post(
        "/voice_message",
        json={"esn": "0c01", "message": "привет"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == "Привет"
    assert payload["spoken_responses"] == []
    assert len(payload["voice_errors"]) == 1
    assert "tts boom" in payload["voice_errors"][0]


def test_voice_message_skips_tts_when_disabled() -> None:
    backend = Backend()
    backend.speak = False
    backend.chat_responses = [{"role": "assistant", "content": "Привет"}]
    app = create_app(core_url=CORE, tts_url=TTS, transport=httpx.MockTransport(backend))
    client = TestClient(app)

    response = client.post(
        "/voice_message",
        json={"esn": "0c01", "message": "привет"},
    )

    assert response.status_code == 200
    assert backend.tts_requests == []


def test_voice_message_requires_esn() -> None:
    backend = Backend()
    app = create_app(core_url=CORE, tts_url=TTS, transport=httpx.MockTransport(backend))
    client = TestClient(app)

    response = client.post("/voice_message", json={"esn": "", "message": "привет"})

    assert response.status_code == 400


def test_runtime_speak_text_posts_to_tts() -> None:
    backend = Backend()
    runtime = AgentRuntime(CORE, transport=httpx.MockTransport(backend), tts_url=TTS)

    result = runtime.speak_text("0c01", "проверка")

    assert result == {"ok": True}
    assert backend.tts_requests == [{"text": "проверка", "esn": "0c01"}]
