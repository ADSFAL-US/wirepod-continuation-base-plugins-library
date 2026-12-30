from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PLUGIN_NAME = "wirepod-sr"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_GRPC_ADAPTER_URL = "http://wirepod-grpc-adapter:8000"
DEFAULT_ROBOT_SSH_URL = "http://wirepod-robot-ssh:8000"
DEFAULT_AGENT_URL = "http://wirepod-agent-server:8000"
DEFAULT_CACHE_DIR = "/cache"
DEFAULT_ENGINE = "whisper"
DEFAULT_MODEL = "base"
DEFAULT_LANGUAGE = "auto"
DEFAULT_SILENCE_TIMEOUT = 1.2
DEFAULT_MAX_UTTERANCE = 15.0
DEFAULT_WAIT_TIMEOUT = 6.0
DEFAULT_INPUT_GAIN = 4.0
DEFAULT_SPEECH_THRESHOLD = 250.0
DEFAULT_POLL_INTERVAL = 2.0
DEFAULT_PRE_ROLL_SEC = 0.3
MIC_STREAM_SAMPLE_RATE = 16000
AUDIO_FEED_SAMPLE_RATE = MIC_STREAM_SAMPLE_RATE
TARGET_SAMPLE_RATE = 16000


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


def grpc_adapter_url() -> str:
    return os.environ.get("WIREPOD_GRPC_ADAPTER_URL", DEFAULT_GRPC_ADAPTER_URL).rstrip("/")


def robot_ssh_url() -> str:
    return os.environ.get("WIREPOD_ROBOT_SSH_URL", DEFAULT_ROBOT_SSH_URL).rstrip("/")


def agent_url() -> str:
    return os.environ.get("WIREPOD_AGENT_URL", DEFAULT_AGENT_URL).rstrip("/")


def cache_dir() -> Path:
    return Path(os.environ.get("WIREPOD_CACHE_DIR", DEFAULT_CACHE_DIR))


def poll_interval() -> float:
    raw = os.environ.get("WIREPOD_SR_POLL_INTERVAL", str(DEFAULT_POLL_INTERVAL))
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_POLL_INTERVAL
    return value if value >= 0.2 else DEFAULT_POLL_INTERVAL


def pre_roll_sec() -> float:
    raw = os.environ.get("WIREPOD_SR_PRE_ROLL", str(DEFAULT_PRE_ROLL_SEC))
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_PRE_ROLL_SEC
    return max(0.0, min(value, 2.0))


@dataclass(frozen=True)
class SrSettings:
    engine: str = DEFAULT_ENGINE
    model: str = DEFAULT_MODEL
    language: str = DEFAULT_LANGUAGE
    robot: str = ""
    silence_timeout: float = DEFAULT_SILENCE_TIMEOUT
    max_utterance: float = DEFAULT_MAX_UTTERANCE
    wait_timeout: float = DEFAULT_WAIT_TIMEOUT
    input_gain: float = DEFAULT_INPUT_GAIN
    speech_threshold: float = DEFAULT_SPEECH_THRESHOLD
    noise_suppression: bool = True

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> SrSettings:
        engine = values.get("engine")
        model = values.get("model")
        language = values.get("language")
        robot = values.get("robot")
        resolved_engine = (
            engine.strip().lower()
            if isinstance(engine, str) and engine.strip().lower() in ("whisper", "vosk")
            else DEFAULT_ENGINE
        )
        return cls(
            engine=resolved_engine,
            model=(
                model.strip()
                if isinstance(model, str) and model.strip()
                else DEFAULT_MODEL
            ),
            language=(
                language.strip()
                if isinstance(language, str) and language.strip()
                else DEFAULT_LANGUAGE
            ),
            robot=robot.strip() if isinstance(robot, str) else "",
            silence_timeout=max(
                0.05,
                min(
                    _number_value(values.get("silence_timeout"), DEFAULT_SILENCE_TIMEOUT),
                    10.0,
                ),
            ),
            max_utterance=max(
                1.0,
                min(
                    _number_value(values.get("max_utterance"), DEFAULT_MAX_UTTERANCE),
                    60.0,
                ),
            ),
            wait_timeout=max(
                0.05,
                min(
                    _number_value(values.get("wait_timeout"), DEFAULT_WAIT_TIMEOUT),
                    30.0,
                ),
            ),
            input_gain=max(
                0.1,
                min(_number_value(values.get("input_gain"), DEFAULT_INPUT_GAIN), 50.0),
            ),
            speech_threshold=max(
                1.0,
                min(
                    _number_value(
                        values.get("speech_threshold"), DEFAULT_SPEECH_THRESHOLD
                    ),
                    20000.0,
                ),
            ),
            noise_suppression=_bool_value(
                values.get("noise_suppression"), True
            ),
        )


def _number_value(value: Any, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return default


def _bool_value(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("1", "true", "yes", "on"):
            return True
        if normalized in ("0", "false", "no", "off", ""):
            return False
    return default
