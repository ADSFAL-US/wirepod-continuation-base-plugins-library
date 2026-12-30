from __future__ import annotations

import base64
import io
import json
import queue
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.audio import (
    PcmHighPass,
    PcmNoiseSuppressor,
    PcmRingBuffer,
    remove_dc_pcm16,
    resample_pcm16,
)
from app.catalog import ALL_MODELS, VOSK_MODELS
from app.config import SrSettings
from app.engines import VoskEngine, WhisperEngine
from app.intake import QueuedReader, collect_intent_audio
from app.main import create_app
from app.models import ModelError, ModelStore
from app.phrase import strip_leading_phrase
from app.service import SrService
from app.vad import VadCollector

VOSK_ID = "vosk-model-small-en-us-0.15"


def make_model_zip(root_name: str = VOSK_ID) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{root_name}/conf/mfcc.conf", "--fake")
        archive.writestr(f"{root_name}/am/final.mdl", "fake")
    return buffer.getvalue()


def pcm_tone(seconds: float, amplitude: int = 1000, rate: int = 16000) -> bytes:
    count = int(seconds * rate)
    return (amplitude).to_bytes(2, "little", signed=True) * count


def test_vad_collector_detects_speech_and_silence_end() -> None:
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.5,
        speech_threshold=100.0,
        pre_roll=b"\x01\x00" * 10,
    )

    assert collector.accept(pcm_tone(0.2, 1000)) is False
    assert collector.had_speech is True
    assert collector.accept(pcm_tone(0.1, 0)) is True
    assert collector.done is True
    assert collector.audio_bytes().startswith(b"\x01\x00" * 10)


def test_vad_collector_times_out_without_speech() -> None:
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.1,
        speech_threshold=100.0,
    )

    assert collector.accept(pcm_tone(0.12, 0)) is True
    assert collector.had_speech is False


def test_vad_collector_uses_noise_floor_threshold() -> None:
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.5,
        speech_threshold=100.0,
        noise_floor=400.0,
        noise_ratio=2.0,
    )

    assert collector.accept(pcm_tone(0.2, 500)) is False
    assert collector.had_speech is False
    assert collector.accept(pcm_tone(0.2, 1000)) is False
    assert collector.had_speech is True
    assert collector.accept(pcm_tone(0.1, 0)) is True


def test_resample_and_ring_buffer() -> None:
    pcm = pcm_tone(1.0, 500, rate=15625)
    resampled = resample_pcm16(pcm, 15625, 16000, gain=2.0)
    assert len(resampled) == 32000
    assert int.from_bytes(resampled[:2], "little", signed=True) == 1000

    ring = PcmRingBuffer(max_bytes=8)
    ring.append(b"\x01\x00\x02\x00")
    ring.append(b"\x03\x00\x04\x00\x05\x00")
    assert ring.snapshot() == b"\x03\x00\x04\x00\x05\x00"


def test_high_pass_removes_dc_offset_across_chunks() -> None:
    import numpy as np

    highpass = PcmHighPass(cutoff_hz=120.0, sample_rate=16000)
    wave = [1000 + (300 if index % 2 else -300) for index in range(1600)]
    raw = np.asarray(wave, dtype="<i2").tobytes()
    first = highpass.process(raw[:1600], gain=2.0)
    second = highpass.process(raw[1600:], gain=2.0)
    values = np.frombuffer(first + second, dtype="<i2").astype(np.float32)
    tail = values[400:]
    assert abs(float(tail.mean())) < 20
    assert float(tail.std()) > 100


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


def test_service_streams_audio_from_robot_ssh(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, stream=httpx.ByteStream(b"\x01\x00\x02\x00"))

    service = SrService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        robot_ssh_url="http://wirepod-robot-ssh:8000",
        agent_url="http://wirepod-agent-server:8000",
        store=ModelStore(tmp_path),
        stream_transport=httpx.MockTransport(handler),
        manage_stream=False,
    )
    chunks = list(service._default_open_stream("0c01"))
    assert chunks == [b"\x01\x00\x02\x00"]
    assert requests[0].url.path == "/mic/stream"
    assert requests[0].url.params["esn"] == "0c01"


def test_strip_leading_phrase() -> None:
    assert strip_leading_phrase("hey vector, what time is it", "hey vector") == (
        "what time is it"
    )
    assert strip_leading_phrase("vector what time is it", "hey vector") == (
        "what time is it"
    )
    assert strip_leading_phrase("what time is it", "hey vector") == "what time is it"


def test_model_store_downloads_vosk_archive_from_mirror(tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=make_model_zip())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))
    store._download_model(VOSK_ID)

    assert requested == [VOSK_MODELS[VOSK_ID].mirror_url]
    assert store.is_downloaded(VOSK_ID)
    assert store.model_dir(VOSK_ID) == tmp_path / "vosk" / VOSK_ID
    assert store.status(VOSK_ID).status == "downloaded"


def test_model_store_falls_back_to_official_vosk_archive(tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if str(request.url) == VOSK_MODELS[VOSK_ID].mirror_url:
            return httpx.Response(503)
        return httpx.Response(200, content=make_model_zip())

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))
    store._download_model(VOSK_ID)

    assert requested == [VOSK_MODELS[VOSK_ID].mirror_url, VOSK_MODELS[VOSK_ID].url]
    assert store.is_downloaded(VOSK_ID)


def test_model_store_reports_failed_download_sources(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))

    with pytest.raises(ModelError, match="HTTP 503"):
        store._download_model(VOSK_ID)


def test_model_store_downloads_whisper_model(tmp_path: Path) -> None:
    def whisper_downloader(spec: Any, destination: Path) -> None:
        assert spec.id == "tiny"
        (destination / "config.json").write_text("{}", encoding="utf-8")
        (destination / "model.bin").write_bytes(b"model")

    store = ModelStore(tmp_path, whisper_downloader=whisper_downloader)
    store._download_model("tiny")

    assert store.is_downloaded("tiny")
    assert store.model_dir("tiny") == tmp_path / "whisper" / "tiny"
    assert "tiny" in ALL_MODELS


def test_model_store_rejects_unknown_model(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    with pytest.raises(ModelError, match="unknown model"):
        store.start_download("missing")


def test_whisper_engine_joins_segments_and_maps_language() -> None:
    calls: list[dict[str, Any]] = []

    class FakeModel:
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[Any], Any]:
            calls.append({"size": len(audio), **kwargs})
            return [SimpleNamespace(text=" hello "), SimpleNamespace(text="world")], None

    engine = WhisperEngine(Path("unused"), model_factory=lambda *a, **k: FakeModel())

    text = engine.transcribe(pcm_tone(0.1), "ru-RU")

    assert text == "hello world"
    assert calls[0]["language"] == "ru"
    assert calls[0]["size"] == 1600

    engine.transcribe(pcm_tone(0.1), "auto")
    assert calls[1]["language"] is None


def test_vosk_engine_uses_final_result() -> None:
    class FakeRecognizer:
        def __init__(self, model: Any, rate: float) -> None:
            self.calls = 0

        def AcceptWaveform(self, _chunk: bytes) -> bool:
            self.calls += 1
            return self.calls == 1

        def Result(self) -> str:
            return json.dumps({"text": "partial result"})

        def FinalResult(self) -> str:
            return json.dumps({"text": "final result"})

    fake_vosk = SimpleNamespace(
        SetLogLevel=lambda _level: None,
        Model=lambda _path: "model",
        KaldiRecognizer=FakeRecognizer,
    )
    engine = VoskEngine(Path("unused"), vosk_module=fake_vosk)

    assert engine.transcribe(pcm_tone(0.1)) == "final result"


def make_fake_engine(text: str) -> Any:
    class FakeEngine:
        def transcribe(self, pcm: bytes, language: str = "auto") -> str:
            return text

    return FakeEngine()


def make_service(
    tmp_path: Path,
    *,
    engine_text: str = "hey vector what time is it",
    sent: list[tuple[str, str]] | None = None,
    options_values: dict[str, Any] | None = None,
) -> SrService:
    model_id = VOSK_ID
    model_dir = tmp_path / "vosk" / model_id
    model_dir.mkdir(parents=True)
    (model_dir / ".ready").write_text("ok", encoding="utf-8")
    values = {
        "engine": "vosk",
        "model": model_id,
        "language": "en",
        "robot": "0c01",
        "silence_timeout": 0.06,
        "max_utterance": 1.0,
        "wait_timeout": 0.1,
        "input_gain": 1.0,
        "speech_threshold": 100.0,
    }
    if options_values:
        values.update(options_values)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/api/plugins/wirepod-sr/options"):
            return httpx.Response(200, json={"schema": [], "values": values})
        if str(request.url).endswith("/api/robots"):
            return httpx.Response(200, json=[{"esn": "0c01", "status": "active"}])
        return httpx.Response(404)

    store = ModelStore(tmp_path)
    sent_list = sent if sent is not None else []
    return SrService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        agent_url="http://wirepod-agent-server:8000",
        store=store,
        transport=httpx.MockTransport(handler),
        engine_factory=lambda _engine, _path: make_fake_engine(engine_text),
        send_to_agent=lambda esn, text: sent_list.append((esn, text)),
        manage_stream=False,
    )


def test_service_recognizes_and_strips_wake_phrase(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []
    service = make_service(tmp_path, sent=sent)
    service.reconcile()

    result = service.listen("0c01", "hey vector")
    assert result["status"] == "listening"

    service.process_pcm16(pcm_tone(0.2, 1000))
    service.process_pcm16(pcm_tone(0.1, 0))

    for _ in range(100):
        if sent:
            break
        time.sleep(0.02)

    assert sent == [("0c01", "what time is it")]
    snapshot = service.status_snapshot()
    assert snapshot["engine_loaded"] is True
    assert snapshot["last_result"]["status"] == "sent_to_agent"


def test_service_ignores_silence(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []
    service = make_service(tmp_path, sent=sent)
    service.reconcile()
    service.listen("0c01", "hey vector")

    service.process_pcm16(pcm_tone(0.12, 0))
    time.sleep(0.1)

    assert sent == []
    assert service.status_snapshot()["last_result"]["status"] == "no_speech"


def test_service_requires_loaded_engine(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    service = SrService(
        core_url="http://core:8000",
        grpc_adapter_url="http://wirepod-grpc-adapter:8000",
        agent_url="http://wirepod-agent-server:8000",
        store=store,
        manage_stream=False,
    )

    with pytest.raises(RuntimeError, match="not loaded"):
        service.listen("0c01")


def test_api_options_and_confirm_vosk(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith(VOSK_MODELS[VOSK_ID].url):
            return httpx.Response(200, content=make_model_zip())
        return httpx.Response(404, json={"detail": "unexpected"})

    store = ModelStore(tmp_path, transport=httpx.MockTransport(handler))
    app = create_app(store=store, start_service=False)
    client = TestClient(app)

    whisper_models = client.post("/options/models", json={"engine": "whisper"})
    assert any(item["value"] == "tiny" for item in whisper_models.json()["options"])
    vosk_models = client.post("/options/models", json={"engine": "vosk"})
    assert any(item["value"] == VOSK_ID for item in vosk_models.json()["options"])

    response = client.post("/models/confirm", json={"model": VOSK_ID, "engine": "vosk"})
    assert response.status_code == 200
    for _ in range(100):
        if store.is_downloaded(VOSK_ID):
            break
        time.sleep(0.02)
    assert store.is_downloaded(VOSK_ID)


def test_api_transcribe_and_listen(tmp_path: Path) -> None:
    service = make_service(tmp_path, engine_text="hello world")
    service.reconcile()
    app = create_app(store=service._store, service=service, start_service=False)
    client = TestClient(app)

    response = client.post(
        "/transcribe",
        json={"audio_base64": base64.b64encode(pcm_tone(0.1)).decode()},
    )
    assert response.status_code == 200
    assert response.json() == {"text": "hello world"}

    listen_response = client.post("/listen", json={"esn": "0c01", "wake_phrase": "hey"})
    assert listen_response.status_code == 200
    assert listen_response.json()["status"] == "listening"

    status_response = client.get("/status")
    assert status_response.json()["engine_loaded"] is True


def test_settings_from_values_defaults() -> None:
    settings = SrSettings.from_values({"engine": "bad", "silence_timeout": -1})

    assert settings.engine == "whisper"
    assert settings.model == "base"
    assert settings.silence_timeout == 0.05
    assert settings.max_utterance == 15.0
    assert settings.wait_timeout == 6.0
    assert settings.noise_suppression is True
    assert not SrSettings.from_values({"noise_suppression": "false"}).noise_suppression


def test_queued_reader_streams_chunks_and_eof() -> None:
    reader = QueuedReader()
    reader.push(b"abc")
    reader.push(b"de")

    assert reader.read(2) == b"ab"
    assert reader.read(2) == b"c"
    assert reader.read(10) == b"de"
    reader.finish()
    assert reader.read(10) == b""


def test_collect_intent_audio_pcm_detects_speech() -> None:
    chunks: queue.Queue[bytes | None] = queue.Queue()
    chunks.put(pcm_tone(0.2, 1000))
    chunks.put(pcm_tone(0.1, 0))
    chunks.put(None)
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.5,
        speech_threshold=100.0,
    )

    pcm = collect_intent_audio(chunks, "pcm", collector)

    assert pcm is not None
    assert len(pcm) >= 6400


def test_collect_intent_audio_pcm_returns_none_without_speech() -> None:
    chunks: queue.Queue[bytes | None] = queue.Queue()
    chunks.put(pcm_tone(0.1, 0))
    chunks.put(None)
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.1,
        speech_threshold=100.0,
    )

    assert collect_intent_audio(chunks, "pcm", collector) is None


def test_collect_intent_audio_opus_feeds_decoder(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks: queue.Queue[bytes | None] = queue.Queue()
    chunks.put(b"fake-opus")
    chunks.put(None)

    def fake_decode(reader: QueuedReader) -> Any:
        raw = b""
        while True:
            part = reader.read(4096)
            if not part:
                break
            raw += part
        assert raw == b"fake-opus"
        yield pcm_tone(0.2, 1000)
        yield pcm_tone(0.1, 0)

    monkeypatch.setattr("app.intake.iter_ogg_opus_pcm", fake_decode)
    collector = VadCollector(
        silence_timeout=0.06,
        max_utterance=2.0,
        wait_timeout=0.5,
        speech_threshold=100.0,
    )

    pcm = collect_intent_audio(chunks, "opus", collector)

    assert pcm is not None
    assert len(pcm) >= 6400


def test_service_handle_utterance_dispatches_to_agent(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []
    service = make_service(
        tmp_path,
        engine_text="hey vector what time is it",
        sent=sent,
    )
    service.reconcile()

    result = service.handle_utterance(pcm_tone(0.1, 1000), "0c01", wake_phrase="hey vector")

    assert result == {
        "status": "recognized",
        "esn": "0c01",
        "text": "what time is it",
    }
    for _ in range(100):
        if sent:
            break
        time.sleep(0.02)
    assert sent == [("0c01", "what time is it")]
    assert service.status_snapshot()["last_result"]["status"] == "sent_to_agent"


def test_api_intent_stream_pcm(tmp_path: Path) -> None:
    sent: list[tuple[str, str]] = []
    service = make_service(
        tmp_path,
        engine_text="hey vector hello there",
        sent=sent,
        options_values={
            "silence_timeout": 0.06,
            "wait_timeout": 0.1,
            "speech_threshold": 100.0,
        },
    )
    service.reconcile()
    app = create_app(store=service._store, service=service, start_service=False)
    client = TestClient(app)

    content = pcm_tone(0.2, 1000) + pcm_tone(0.1, 0)
    response = client.post("/intent_stream?esn=0c01&encoding=pcm", content=content)

    assert response.status_code == 200
    assert response.json() == {
        "status": "recognized",
        "esn": "0c01",
        "text": "hello there",
    }
    for _ in range(100):
        if sent:
            break
        time.sleep(0.02)
    assert sent == [("0c01", "hello there")]
