from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.config import TtsSettings
from app.fx import (
    PostFxError,
    apply_post_fx,
    build_ffmpeg_command,
    build_filter_chain,
    wrap_wav,
)
from app.main import create_app, sanitize_tts_text
from app.models import VoiceError, VoiceStore
from app.piper import PiperSynthesizer, SynthError
from app.voices import VOICES, catalog_payload
from fastapi.testclient import TestClient

VOICE_ID = "ru_RU-irina-medium"


def make_core_handler(values: dict[str, Any] | None = None) -> Any:
    resolved = {
        "voice": VOICE_ID,
        "pitch": 1.2,
        "tempo": 1.0,
        "speed": 1.0,
        "robot_fx": True,
        "robot": "0c01",
    }
    if values:
        resolved.update(values)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/api/plugins/wirepod-tts/options"):
            return httpx.Response(200, json={"schema": [], "values": resolved})
        if url.endswith("/api/robots"):
            return httpx.Response(
                200, json=[{"esn": "0c01", "name": "Vector", "status": "active"}]
            )
        return httpx.Response(404, json={"detail": "unexpected"})

    return handler


def create_downloaded_voice(tmp_path: Path, voice_id: str = VOICE_ID) -> Path:
    directory = tmp_path / "voices" / voice_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{voice_id}.onnx").write_bytes(b"onnx")
    (directory / f"{voice_id}.onnx.json").write_text("{}", encoding="utf-8")
    return directory


class FakeVoice:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def synthesize(self, text: str, **_kwargs: Any) -> list[Any]:
        self.calls.append(text)
        return [
            SimpleNamespace(sample_rate=22050, audio_int16_bytes=b"\x01\x00" * 50),
            SimpleNamespace(sample_rate=22050, audio_int16_bytes=b"\x02\x00" * 50),
        ]


def test_catalog_has_russian_and_english_voices() -> None:
    ids = {spec.id for spec in catalog_payload()}
    assert VOICE_ID in ids
    assert "en_US-amy-medium" in ids
    assert VOICES[VOICE_ID].onnx_url.startswith("https://huggingface.co/")


def test_voice_store_downloads_both_files(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith(".onnx"):
            return httpx.Response(200, content=b"onnx-bytes")
        if url.endswith(".onnx.json"):
            return httpx.Response(200, content=b"{}")
        return httpx.Response(404)

    store = VoiceStore(tmp_path, transport=httpx.MockTransport(handler))

    assert not store.is_downloaded(VOICE_ID)
    store._download_voice(VOICE_ID)  # noqa: SLF001

    assert store.is_downloaded(VOICE_ID)
    assert store.onnx_path(VOICE_ID).read_bytes() == b"onnx-bytes"
    assert store.json_path(VOICE_ID).read_text(encoding="utf-8") == "{}"


def test_voice_store_rejects_unknown_voice(tmp_path: Path) -> None:
    store = VoiceStore(tmp_path)
    with pytest.raises(VoiceError, match="unknown voice"):
        store.start_download("nope")


def test_piper_synthesizer_joins_chunks(tmp_path: Path) -> None:
    create_downloaded_voice(tmp_path)
    fake = FakeVoice()
    synth = PiperSynthesizer(voice_loader=lambda _path: fake)

    result = synth.synthesize("привет", tmp_path / "voices" / VOICE_ID / f"{VOICE_ID}.onnx")

    assert result.sample_rate == 22050
    assert result.pcm == b"\x01\x00" * 50 + b"\x02\x00" * 50
    assert fake.calls == ["привет"]
    assert synth.synthesize("ещё", tmp_path / "voices" / VOICE_ID / f"{VOICE_ID}.onnx")
    assert fake.calls == ["привет", "ещё"]


def test_piper_synthesizer_rejects_empty_text(tmp_path: Path) -> None:
    create_downloaded_voice(tmp_path)
    synth = PiperSynthesizer(voice_loader=lambda _path: FakeVoice())
    with pytest.raises(SynthError, match="empty"):
        synth.synthesize("  ", tmp_path / "voices" / VOICE_ID / f"{VOICE_ID}.onnx")


def test_filter_chain_contains_pitch_and_robot_fx() -> None:
    filters = build_filter_chain(22050, pitch=1.2, tempo=1.1, robot_fx=True)
    joined = ",".join(filters)

    assert "asetrate=26460" in joined
    assert "aresample=22050" in joined
    assert "atempo=" in joined
    assert "highpass=f=110" in joined
    assert "acrusher=bits=10" in joined
    assert "loudnorm=I=-16" in joined

    plain = build_filter_chain(22050, pitch=1.0, tempo=1.0, robot_fx=False)
    assert plain == ["loudnorm=I=-16:TP=-1.5:LRA=10"]


def test_ffmpeg_command_resamples_to_16k() -> None:
    command = build_ffmpeg_command(22050, ["loudnorm=I=-16"])

    assert command[:2] == ["ffmpeg", "-y"]
    assert command[-7:] == ["-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"]


def test_apply_post_fx_uses_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> Any:
        captured["command"] = command
        captured["input"] = kwargs["input"]
        return SimpleNamespace(returncode=0, stdout=b"\x10\x00\x20\x00", stderr=b"")

    monkeypatch.setattr("app.fx.subprocess.run", fake_run)

    result = apply_post_fx(b"\x01\x00" * 10, 22050, pitch=1.2)

    assert result == b"\x10\x00\x20\x00"
    assert captured["command"][0] == "ffmpeg"
    assert captured["input"] == b"\x01\x00" * 10


def test_apply_post_fx_reports_ffmpeg_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*_args: Any, **_kwargs: Any) -> Any:
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"bad filter")

    monkeypatch.setattr("app.fx.subprocess.run", fake_run)
    with pytest.raises(PostFxError, match="bad filter"):
        apply_post_fx(b"\x01\x00", 22050)


def test_wrap_wav_has_expected_header() -> None:
    wav = wrap_wav(b"\x00\x00" * 100, 16000)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"


def test_sanitize_text_strips_markdown() -> None:
    assert sanitize_tts_text("**Привет**, _мир_!") == "Привет, мир!"


def test_api_options_and_confirm_voice(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith(".onnx"):
            return httpx.Response(200, content=b"onnx")
        if url.endswith(".onnx.json"):
            return httpx.Response(200, content=b"{}")
        return httpx.Response(404)

    store = VoiceStore(tmp_path, transport=httpx.MockTransport(handler))
    app = create_app(
        core_url="http://core:8000",
        steering_url="http://wirepod-steering-wheel:8000",
        transport=httpx.MockTransport(make_core_handler()),
        voice_store=store,
    )
    client = TestClient(app)

    voices_response = client.post("/options/voices", json={})
    assert voices_response.status_code == 200
    entry = next(
        item for item in voices_response.json()["options"] if item["value"] == VOICE_ID
    )
    assert entry["meta"]["downloaded"] is False

    confirm = client.post("/models/confirm", json={"voice": VOICE_ID})
    assert confirm.status_code == 200
    for _ in range(100):
        if store.is_downloaded(VOICE_ID):
            break
        time.sleep(0.02)
    assert store.is_downloaded(VOICE_ID)

    status = client.get("/models/status")
    assert status.status_code == 200
    entry = next(item for item in status.json()["models"] if item["voice"] == VOICE_ID)
    assert entry["downloaded"] is True


def test_api_synthesize_and_speak(tmp_path: Path) -> None:
    create_downloaded_voice(tmp_path)
    fake_voice = FakeVoice()
    steering_requests: list[httpx.Request] = []

    def steering_handler(request: httpx.Request) -> httpx.Response:
        steering_requests.append(request)
        if str(request.url) == "http://wirepod-steering-wheel:8000/volume":
            return httpx.Response(200, json={"ok": True, "esn": "0c01", "volume": 3})
        return httpx.Response(200, json={"ok": True, "esn": "0c01"})

    def fx_processor(pcm: bytes, _rate: int, _settings: TtsSettings) -> bytes:
        return pcm + b"\x03\x00"

    app = create_app(
        core_url="http://core:8000",
        steering_url="http://wirepod-steering-wheel:8000",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(make_core_handler()),
        steering_transport=httpx.MockTransport(steering_handler),
        synthesizer=PiperSynthesizer(voice_loader=lambda _path: fake_voice),
        fx_processor=fx_processor,
    )
    client = TestClient(app)

    synth = client.post(
        "/synthesize",
        json={"text": "**Привет** мир", "response_format": "pcm"},
    )
    assert synth.status_code == 200
    payload = synth.json()
    assert payload["format"] == "pcm_s16le"
    assert payload["sample_rate"] == 16000
    assert payload["voice"] == VOICE_ID
    assert payload["text"] == "Привет мир"
    expected = b"\x01\x00" * 50 + b"\x02\x00" * 50 + b"\x03\x00"
    assert base64.b64decode(payload["audio_base64"]) == expected

    wav = client.post("/synthesize", json={"text": "Привет", "response_format": "wav"})
    assert wav.status_code == 200
    assert wav.json()["format"] == "wav"
    assert base64.b64decode(wav.json()["audio_base64"])[:4] == b"RIFF"

    speak = client.post("/speak", json={"text": "Привет", "esn": "0c01"})
    assert speak.status_code == 200
    assert speak.json()["ok"] is True
    assert speak.json()["playback"] == {"ok": True, "esn": "0c01"}
    assert len(steering_requests) == 2
    volume_request, speech_request = steering_requests
    assert str(volume_request.url) == "http://wirepod-steering-wheel:8000/volume"
    assert json.loads(volume_request.content) == {"esn": "0c01"}
    body = json.loads(speech_request.content)
    assert str(speech_request.url) == "http://wirepod-steering-wheel:8000/speak"
    assert body["esn"] == "0c01"
    assert body["sample_rate"] == 16000
    assert body["volume"] == 60
    assert base64.b64decode(body["audio_base64"]) == expected


def test_api_synthesize_requires_downloaded_voice(tmp_path: Path) -> None:
    app = create_app(
        core_url="http://core:8000",
        steering_url="http://wirepod-steering-wheel:8000",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(make_core_handler()),
        synthesizer=PiperSynthesizer(voice_loader=lambda _path: FakeVoice()),
        fx_processor=lambda pcm, _rate, _settings: pcm,
    )
    client = TestClient(app)

    response = client.post("/synthesize", json={"text": "Привет"})

    assert response.status_code == 409
    assert "not downloaded" in response.json()["detail"]


def test_settings_from_values_defaults() -> None:
    settings = TtsSettings.from_values({"pitch": 5, "robot_fx": "yes"})

    assert settings.voice == VOICE_ID
    assert settings.pitch == 2.0
    assert settings.robot_fx is True
    assert settings.tempo == 1.0
