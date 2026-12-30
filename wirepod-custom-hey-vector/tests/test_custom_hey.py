from __future__ import annotations

import base64
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.audio import PcmHighPass, PcmNoiseSuppressor, remove_dc_pcm16, resample_pcm16
from app.catalog import VOSK_TINY_MODELS
from app.config import HeySettings
from app.listener import WakeWorker
from app.main import create_app
from app.models import ModelError, ModelStore
from app.phrase import contains_phrase, phrase_words, strip_leading_phrase
from app.porcupine import model_cache_path, write_cached_model
from app.recognizer import WakeResult, WakeSession
from app.service import HeyVectorService

MODEL_ID = "vosk-model-small-en-us-0.15"


def make_model_zip(root_name: str = MODEL_ID) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{root_name}/conf/mfcc.conf", "--fake")
        archive.writestr(f"{root_name}/am/final.mdl", "fake")
    return buffer.getvalue()


def test_contains_phrase_matches_exact_words_only() -> None:
    assert contains_phrase("Hey, Vector! what time is it", "hey vector")
    assert contains_phrase("vector", "vector")
    assert not contains_phrase("vectorized systems", "vector")
    assert not contains_phrase("векторный поиск", "вектор")
    assert not contains_phrase("they vector", "hey vector")
    assert not contains_phrase("hey", "hey vector")
    assert not contains_phrase("anything", "   ")


def test_phrase_helpers_normalize_case_and_punctuation() -> None:
    assert phrase_words("Hey, VECTOR!") == ["hey", "vector"]
    assert (
        strip_leading_phrase("Hey Vector, what is the time?", "hey vector")
        == "what is the time?"
    )
    assert strip_leading_phrase("what is the time?", "hey vector") == "what is the time?"


def test_resample_pcm16_changes_length_and_gain() -> None:
    pcm = (1000).to_bytes(2, "little", signed=True) * 15625

    resampled = resample_pcm16(pcm, 15625, 16000, gain=2.0)

    assert len(resampled) == 16000 * 2
    sample = int.from_bytes(resampled[:2], "little", signed=True)
    assert sample == 2000


def test_model_store_downloads_missing_model_archive(tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=make_model_zip())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))

    assert not store.is_downloaded(MODEL_ID)
    store._download_model(MODEL_ID)

    assert requested == [VOSK_TINY_MODELS[MODEL_ID].mirror_url]
    assert store.is_downloaded(MODEL_ID)
    assert store.status(MODEL_ID).status == "downloaded"
    assert (store.model_dir(MODEL_ID) / "conf" / "mfcc.conf").is_file()


def test_model_store_falls_back_to_official_model_archive(tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if str(request.url) == VOSK_TINY_MODELS[MODEL_ID].mirror_url:
            return httpx.Response(503)
        return httpx.Response(200, content=make_model_zip())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))
    store._download_model(MODEL_ID)

    assert requested == [
        VOSK_TINY_MODELS[MODEL_ID].mirror_url,
        VOSK_TINY_MODELS[MODEL_ID].url,
    ]
    assert store.is_downloaded(MODEL_ID)


def test_model_store_reports_failed_download_sources(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))

    with pytest.raises(ModelError, match="HTTP 503"):
        store._download_model(MODEL_ID)


def test_model_store_rejects_unknown_model(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)

    with pytest.raises(ModelError, match="unknown model"):
        store.start_download("nope")


def test_model_store_rejects_unsafe_archive_path(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("../evil.txt", "oops")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=buffer.getvalue())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))

    with pytest.raises(ModelError, match="unsafe path"):
        store._download_model(MODEL_ID)
    assert not (tmp_path.parent / "evil.txt").exists()


def test_wake_session_detects_phrase_and_resets() -> None:
    results: list[tuple[str, str]] = []

    grammars: list[str] = []

    class FakeRecognizer:
        def __init__(self) -> None:
            self.accept_calls = 0
            self.resets = 0

        def AcceptWaveform(self, _pcm: bytes) -> bool:
            self.accept_calls += 1
            return self.accept_calls != 1

        def Result(self) -> str:
            return json.dumps({"text": "hey vector what time"})

        def PartialResult(self) -> str:
            return json.dumps({"partial": "hey"})

        def Reset(self) -> None:
            self.resets += 1

    fake_rec = FakeRecognizer()

    class FakeVosk:
        @staticmethod
        def KaldiRecognizer(
            model: Any,
            rate: float,
            grammar: str | None = None,
        ) -> FakeRecognizer:
            results.append((str(model), str(rate)))
            if grammar:
                grammars.append(grammar)
            return fake_rec

    session = WakeSession("model", "hey vector", vosk_module=FakeVosk)

    first = session.accept(b"\x00\x00")
    second = session.accept(b"\x00\x00")

    assert first.detected is False
    assert second.detected is True
    assert second.text == "hey vector what time"
    assert fake_rec.resets == 1
    assert results == [("model", "16000.0")]
    assert grammars and "hey vector" in grammars[0]
    assert "[unk]" in grammars[0]


def test_wake_worker_triggers_with_cooldown() -> None:
    triggers: list[tuple[str, str]] = []
    now = [0.0]

    class FakeSession:
        def __init__(self) -> None:
            self.index = 0

        def accept(self, _pcm: bytes) -> WakeResult:
            self.index += 1
            return WakeResult(self.index in (1, 2, 3), f"chunk {self.index}")

    def open_stream(_esn: str):
        yield b"\x00\x00" * 100
        now[0] = 1.0
        yield b"\x00\x00" * 100
        now[0] = 4.0
        yield b"\x00\x00" * 100

    worker = WakeWorker(
        esn="0c01",
        model="model",
        phrase="hey vector",
        open_stream=open_stream,
        trigger=lambda esn, phrase: triggers.append((esn, phrase)),
        input_gain=1.0,
        cooldown_sec=2.0,
        noise_suppression=False,
        session_factory=lambda _model, _phrase: FakeSession(),
        clock=lambda: now[0],
    )

    worker.run()

    assert triggers == [("0c01", "hey vector"), ("0c01", "hey vector")]


def test_api_options_and_confirm_download(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=make_model_zip())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))
    app = create_app(store=store, start_service=False)
    client = TestClient(app)

    models_response = client.post("/options/models", json={})
    assert models_response.status_code == 200
    first = models_response.json()["options"][0]
    assert first["value"] == MODEL_ID
    assert first["meta"]["downloaded"] is False

    confirm_response = client.post("/models/confirm", json={"model": MODEL_ID})
    assert confirm_response.status_code == 200
    assert confirm_response.json()["model"] == MODEL_ID
    for _ in range(100):
        if store.is_downloaded(MODEL_ID):
            break
        time.sleep(0.02)
    assert store.is_downloaded(MODEL_ID)

    models_response = client.post("/options/models", json={})
    assert models_response.json()["options"][0]["meta"]["downloaded"] is True

    status_response = client.get("/models/status")
    assert status_response.status_code == 200
    entry = next(item for item in status_response.json()["models"] if item["model"] == MODEL_ID)
    assert entry["downloaded"] is True


def test_api_option_robots_reads_core() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/api/robots"):
            return httpx.Response(
                200,
                json=[
                    {"esn": "0c01", "name": "Vector", "status": "active"},
                    {"esn": "0c02", "name": "", "status": "inactive"},
                ],
            )
        return httpx.Response(404)

    app = create_app(transport=httpx.MockTransport(handler), start_service=False)
    client = TestClient(app)

    response = client.post("/options/robots", json={})

    assert response.status_code == 200
    options = response.json()["options"]
    assert [item["value"] for item in options] == ["0c01", "0c02"]
    assert options[0]["label"] == "Vector (0c01)"
    assert options[1]["label"] == "0c02"


def test_api_check_phrase() -> None:
    app = create_app(start_service=False)
    client = TestClient(app)

    response = client.post(
        "/check_phrase",
        json={"text": "Hey, vector! Let's go", "phrase": "hey vector"},
    )

    assert response.status_code == 200
    assert response.json()["matched"] is True
    assert response.json()["phrase_words"] == ["hey", "vector"]


def test_settings_from_values_handles_defaults() -> None:
    settings = HeySettings.from_values({"model": " ", "input_gain": -5, "cooldown_sec": "x"})

    assert settings.model == MODEL_ID
    assert settings.wake_phrase == "hey vector"
    assert settings.input_gain == 0.1
    assert settings.cooldown_sec == 2.0
    assert settings.robot == ""
    assert settings.disable_default_wakeword is False
    assert settings.noise_suppression is True
    assert settings.native_porcupine is False
    assert settings.porcupine_sensitivity == 0.6


def test_settings_parses_disable_default_wakeword() -> None:
    assert HeySettings.from_values({"disable_default_wakeword": True}).disable_default_wakeword
    assert HeySettings.from_values({"disable_default_wakeword": "true"}).disable_default_wakeword
    assert not HeySettings.from_values({"disable_default_wakeword": "false"}).disable_default_wakeword
    assert not HeySettings.from_values({"disable_default_wakeword": "garbage"}).disable_default_wakeword
    assert not HeySettings.from_values({"noise_suppression": "false"}).noise_suppression
    assert HeySettings.from_values({"native_porcupine": True}).native_porcupine
    assert not HeySettings.from_values({"native_porcupine": "false"}).native_porcupine
    assert HeySettings.from_values({"porcupine_sensitivity": 0.7}).porcupine_sensitivity == 0.7
    assert HeySettings.from_values({"porcupine_sensitivity": 5}).porcupine_sensitivity == 1.0
    assert HeySettings.from_values({"porcupine_sensitivity": -1}).porcupine_sensitivity == 0.0


def test_noise_suppressor_attenuates_stationary_noise_and_passes_speech() -> None:
    import numpy as np

    rng = np.random.default_rng(0)
    samples = np.arange(16000, dtype=np.float32)
    noise = rng.normal(0, 200, 16000).astype(np.float32)
    speech = 2000.0 * np.sin(2.0 * np.pi * 440.0 * samples / 16000.0)
    mixed = np.concatenate([noise[:8000], noise[:8000] + speech[:8000]])
    pcm = np.clip(mixed, -32768, 32767).astype("<i2").tobytes()
    output = np.frombuffer(
        PcmNoiseSuppressor().process(pcm),
        dtype="<i2",
    ).astype(np.float32)
    noise_part = output[4000:7000]
    speech_part = output[12000:15000]
    noise_rms = float(np.sqrt(np.mean(noise_part * noise_part)))
    speech_rms = float(np.sqrt(np.mean(speech_part * speech_part)))
    assert noise_rms < 120.0
    assert speech_rms > noise_rms * 4.0


def test_remove_dc_pcm16_removes_offset_and_keeps_ac() -> None:
    pcm = b"".join(
        (1000 + (100 if index % 2 else -100)).to_bytes(2, "little", signed=True)
        for index in range(1000)
    )

    cleaned = remove_dc_pcm16(pcm)
    values = [
        int.from_bytes(cleaned[i : i + 2], "little", signed=True)
        for i in range(0, len(cleaned), 2)
    ]

    assert abs(sum(values) / len(values)) < 1
    assert min(values) <= -99
    assert max(values) >= 99


def test_high_pass_removes_dc_offset_across_chunks() -> None:
    import numpy as np

    highpass = PcmHighPass(cutoff_hz=120.0, sample_rate=16000)
    wave = [
        1000 + (300 if index % 2 else -300)
        for index in range(1600)
    ]
    raw = np.asarray(wave, dtype="<i2").tobytes()
    first = highpass.process(raw[:1600], gain=2.0)
    second = highpass.process(raw[1600:], gain=2.0)
    values = np.frombuffer(first + second, dtype="<i2").astype(np.float32)
    tail = values[400:]
    assert abs(float(tail.mean())) < 20
    assert float(tail.std()) > 100


def test_service_streams_audio_from_robot_ssh(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, stream=httpx.ByteStream(b"\x01\x00\x02\x00"))

    service = HeyVectorService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        stream_transport=httpx.MockTransport(handler),
    )

    chunks = list(service._default_open_stream("0c01"))

    assert chunks == [b"\x01\x00\x02\x00"]
    assert requests[0].url.path == "/mic/stream"
    assert requests[0].url.params["esn"] == "0c01"


def test_service_toggles_standard_wakeword_via_ssh_plugin(tmp_path: Path) -> None:
    model_dir = tmp_path / "vosk" / MODEL_ID
    model_dir.mkdir(parents=True)
    (model_dir / ".ready").write_text("ok", encoding="utf-8")
    values = {
        "model": MODEL_ID,
        "wake_phrase": "hey vector",
        "robot": "0c01",
        "input_gain": 4,
        "cooldown_sec": 2,
        "disable_default_wakeword": False,
    }
    ssh_commands: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "http://core:8000/api/plugins/wirepod-custom-hey-vector/options":
            return httpx.Response(200, json={"schema": [], "values": values})
        if url.endswith("/api/plugins/wirepod-robot-ssh/methods/exec_command"):
            payload = json.loads(request.content)
            ssh_commands.append(payload)
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "body": {"ok": True, "exit_code": 0, "stdout": "false<br>\n"},
                },
            )
        return httpx.Response(404)

    class FakeSession:
        def accept(self, _pcm: bytes) -> WakeResult:
            return WakeResult(False)

    service = HeyVectorService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        transport=httpx.MockTransport(handler),
        load_model=lambda _path: "model",
        open_stream=lambda _esn: iter([]),
        session_factory=lambda _model, _phrase: FakeSession(),
    )
    try:
        service.reconcile()
        assert ssh_commands[-1]["esn"] == "0c01"
        assert "SuppressTriggerResponse&value=false" in ssh_commands[-1]["command"]
        assert "RespondsToTriggerWord&value=true" in ssh_commands[-1]["command"]

        values["disable_default_wakeword"] = True
        service.reconcile()
        assert "SuppressTriggerResponse&value=true" in ssh_commands[-1]["command"]
        assert "RespondsToTriggerWord&value=true" in ssh_commands[-1]["command"]
        assert "RespondsToTriggerWord&value=false" not in ssh_commands[-1]["command"]

        service.reconcile()
        assert len(ssh_commands) == 2
    finally:
        service.stop()

    assert "SuppressTriggerResponse&value=false" in ssh_commands[-1]["command"]
    assert "RespondsToTriggerWord&value=true" in ssh_commands[-1]["command"]
    assert len(ssh_commands) == 3


def test_service_native_porcupine_keeps_robot_trigger_enabled(tmp_path: Path) -> None:
    model = b"\x55" * 84
    write_cached_model(model_cache_path(tmp_path, "vector"), model)
    digest = hashlib.sha256(model).hexdigest()
    ssh_commands: list[dict[str, Any]] = []
    streams: list[str] = []
    values = {
        "model": MODEL_ID,
        "wake_phrase": "vector",
        "robot": "0c01",
        "input_gain": 4,
        "cooldown_sec": 2,
        "disable_default_wakeword": True,
        "native_porcupine": True,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "http://core:8000/api/plugins/wirepod-custom-hey-vector/options":
            return httpx.Response(200, json={"schema": [], "values": values})
        if url.endswith("/api/plugins/wirepod-robot-ssh/methods/exec_command"):
            payload = json.loads(request.content)
            ssh_commands.append(payload)
            stdout = "false<br>\n"
            if "sha256sum" in payload["command"]:
                stdout = f"{digest}  /data/data/com.anki.victor/persistent/picovoice/custom_1-5-0.ppn\ns1=0.60\ns2=0.60\n"
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "body": {"ok": True, "exit_code": 0, "stdout": stdout},
                },
            )
        return httpx.Response(404)

    service = HeyVectorService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        transport=httpx.MockTransport(handler),
        load_model=lambda _path: (_ for _ in ()).throw(AssertionError("model loaded")),
        open_stream=lambda esn: streams.append(esn) or iter([]),
    )
    try:
        service.reconcile()
        service.reconcile()
    finally:
        service.stop()

    assert streams == []
    assert len(ssh_commands) == 2
    assert "SuppressTriggerResponse&value=false" in ssh_commands[0]["command"]
    assert "RespondsToTriggerWord&value=true" in ssh_commands[0]["command"]
    assert "sha256sum" in ssh_commands[1]["command"]
    assert not any("reboot" in item["command"] for item in ssh_commands)


def test_service_native_porcupine_generates_deploys_and_reboots_once(
    tmp_path: Path,
) -> None:
    optimizer_requests: list[dict[str, Any]] = []
    optimizer_model = b"\xAB" * 84
    expected_digest = hashlib.sha256(optimizer_model).hexdigest()
    ssh_commands: list[dict[str, Any]] = []
    robot_hash = ["", ""]
    robot_sensitivity = ["", ""]
    now = [0.0]
    values = {
        "model": MODEL_ID,
        "wake_phrase": "Vector",
        "robot": "0c01",
        "disable_default_wakeword": True,
        "native_porcupine": True,
        "porcupine_sensitivity": 0.6,
    }

    def core_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "http://core:8000/api/plugins/wirepod-custom-hey-vector/options":
            return httpx.Response(200, json={"schema": [], "values": values})
        if url.endswith("/api/plugins/wirepod-robot-ssh/methods/exec_command"):
            payload = json.loads(request.content)
            ssh_commands.append(payload)
            command = payload["command"]
            stdout = "false<br>\n"
            if "sha256sum" in command and "printf 's1=" in command:
                model_hash = robot_hash[0]
                stdout = f"s1={robot_sensitivity[0]}\ns2={robot_sensitivity[1]}\n"
                if model_hash:
                    stdout = (
                        f"{model_hash}  /data/data/com.anki.victor/persistent/"
                        f"picovoice/custom_1-5-0.ppn\n" + stdout
                    )
            elif "base64 -d >" in command:
                robot_hash[0] = expected_digest
            elif "printf '%s\\n'" in command and "sensitivity" in command:
                robot_sensitivity[0] = "0.60"
                robot_sensitivity[1] = "0.60"
            elif "reboot" in command:
                robot_hash[0] = expected_digest
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "body": {"ok": True, "exit_code": 0, "stdout": stdout},
                },
            )
        return httpx.Response(404)

    def optimizer_handler(request: httpx.Request) -> httpx.Response:
        optimizer_requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"file": base64.b64encode(optimizer_model).decode("ascii")},
        )

    service = HeyVectorService(
        core_url="http://core:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        transport=httpx.MockTransport(core_handler),
        optimizer_transport=httpx.MockTransport(optimizer_handler),
        load_model=lambda _path: (_ for _ in ()).throw(AssertionError("model loaded")),
        open_stream=lambda _esn: iter([]),
        clock=lambda: now[0],
    )
    try:
        service.reconcile()
        assert optimizer_requests == [{"keyword": "vector"}]
        assert model_cache_path(tmp_path, "vector").is_file()
        assert any("base64 -d >" in item["command"] for item in ssh_commands)
        assert any("sensitivity" in item["command"] for item in ssh_commands)
        assert sum("reboot" in item["command"] for item in ssh_commands) == 1
        assert any("SuppressTriggerResponse&value=false" in item["command"] for item in ssh_commands)

        now[0] = 10.0
        service.reconcile()
        assert sum("reboot" in item["command"] for item in ssh_commands) == 1

        now[0] = 30.0
        service.reconcile()
        assert optimizer_requests == [{"keyword": "vector"}]
        assert sum("reboot" in item["command"] for item in ssh_commands) == 1
    finally:
        service.stop()


def test_service_native_porcupine_failure_does_not_reboot_and_backs_off(
    tmp_path: Path,
) -> None:
    ssh_commands: list[dict[str, Any]] = []
    optimizer_calls = [0]
    now = [0.0]
    values = {
        "model": MODEL_ID,
        "wake_phrase": "vector",
        "robot": "0c01",
        "disable_default_wakeword": True,
        "native_porcupine": True,
    }

    def core_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "http://core:8000/api/plugins/wirepod-custom-hey-vector/options":
            return httpx.Response(200, json={"schema": [], "values": values})
        if url.endswith("/api/plugins/wirepod-robot-ssh/methods/exec_command"):
            payload = json.loads(request.content)
            ssh_commands.append(payload)
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "body": {"ok": True, "exit_code": 0, "stdout": "false<br>\n"},
                },
            )
        return httpx.Response(404)

    def optimizer_handler(_request: httpx.Request) -> httpx.Response:
        optimizer_calls[0] += 1
        return httpx.Response(200, json={"code": 2, "error": "could not find pronunciation"})

    service = HeyVectorService(
        core_url="http://core:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        transport=httpx.MockTransport(core_handler),
        optimizer_transport=httpx.MockTransport(optimizer_handler),
        clock=lambda: now[0],
    )
    try:
        service.reconcile()
        service.reconcile()
        assert optimizer_calls[0] == 1
        assert not any("reboot" in item["command"] for item in ssh_commands)
        now[0] = 121.0
        service.reconcile()
        assert optimizer_calls[0] == 2
        assert not any("reboot" in item["command"] for item in ssh_commands)
    finally:
        service.stop()


def test_service_trigger_simulates_button_press_via_ssh_plugin(tmp_path: Path) -> None:
    ssh_commands: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/api/plugins/wirepod-robot-ssh/methods/exec_command"):
            ssh_commands.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "body": {"ok": True, "exit_code": 0, "stdout": ""},
                },
            )
        return httpx.Response(404)

    service = HeyVectorService(
        core_url="http://core:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        store=ModelStore(tmp_path),
        transport=httpx.MockTransport(handler),
    )

    service._trigger_wake_word("0c01", "hey vector")

    assert ssh_commands == [
        {
            "esn": "0c01",
            "command": (
                "curl -sS --max-time 5 "
                "'http://127.0.0.1:8889/consolevarset"
                "?key=FakeButtonPressType&value=1' >/dev/null"
            ),
            "timeout": 10,
        }
    ]
