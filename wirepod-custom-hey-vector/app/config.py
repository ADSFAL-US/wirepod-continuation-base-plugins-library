from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PLUGIN_NAME = "wirepod-custom-hey-vector"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_GRPC_ADAPTER_URL = "http://wirepod-grpc-adapter:8000"
DEFAULT_ROBOT_SSH_URL = "http://wirepod-robot-ssh:8000"
DEFAULT_CACHE_DIR = "/cache"
DEFAULT_MODEL = "vosk-model-small-en-us-0.15"
DEFAULT_WAKE_PHRASE = "hey vector"
DEFAULT_INPUT_GAIN = 4.0
DEFAULT_COOLDOWN_SEC = 2.0
DEFAULT_POLL_INTERVAL = 2.0
DEFAULT_PORCUPINE_SENSITIVITY = 0.60
DEFAULT_PORCUPINE_OPTIMIZER_URL = "http://pvic.xyz:8079/wakeword-pv/create-model"
MIC_STREAM_SAMPLE_RATE = 16000
AUDIO_FEED_SAMPLE_RATE = MIC_STREAM_SAMPLE_RATE
TARGET_SAMPLE_RATE = 16000


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


def grpc_adapter_url() -> str:
    return os.environ.get("WIREPOD_GRPC_ADAPTER_URL", DEFAULT_GRPC_ADAPTER_URL).rstrip("/")


def robot_ssh_url() -> str:
    return os.environ.get("WIREPOD_ROBOT_SSH_URL", DEFAULT_ROBOT_SSH_URL).rstrip("/")


def cache_dir() -> Path:
    return Path(os.environ.get("WIREPOD_CACHE_DIR", DEFAULT_CACHE_DIR))


def porcupine_optimizer_url() -> str:
    return os.environ.get(
        "WIREPOD_PORCUPINE_OPTIMIZER_URL", DEFAULT_PORCUPINE_OPTIMIZER_URL
    ).strip()


def poll_interval() -> float:
    raw = os.environ.get("WIREPOD_HEY_POLL_INTERVAL", str(DEFAULT_POLL_INTERVAL))
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_POLL_INTERVAL
    return value if value >= 0.2 else DEFAULT_POLL_INTERVAL


@dataclass(frozen=True)
class HeySettings:
    model: str = DEFAULT_MODEL
    wake_phrase: str = DEFAULT_WAKE_PHRASE
    robot: str = ""
    input_gain: float = DEFAULT_INPUT_GAIN
    cooldown_sec: float = DEFAULT_COOLDOWN_SEC
    disable_default_wakeword: bool = False
    noise_suppression: bool = True
    native_porcupine: bool = False
    porcupine_sensitivity: float = DEFAULT_PORCUPINE_SENSITIVITY
    porcupine_optimizer_url: str = DEFAULT_PORCUPINE_OPTIMIZER_URL

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> HeySettings:
        model = values.get("model")
        phrase = values.get("wake_phrase")
        robot = values.get("robot")
        gain = _number_value(values.get("input_gain"), DEFAULT_INPUT_GAIN)
        cooldown = _number_value(values.get("cooldown_sec"), DEFAULT_COOLDOWN_SEC)
        return cls(
            model=model.strip() if isinstance(model, str) and model.strip() else DEFAULT_MODEL,
            wake_phrase=(
                phrase.strip()
                if isinstance(phrase, str) and phrase.strip()
                else DEFAULT_WAKE_PHRASE
            ),
            robot=robot.strip() if isinstance(robot, str) else "",
            input_gain=max(0.1, min(gain, 50.0)),
            cooldown_sec=max(0.0, min(cooldown, 60.0)),
            disable_default_wakeword=_bool_value(
                values.get("disable_default_wakeword"), False
            ),
            noise_suppression=_bool_value(
                values.get("noise_suppression"), True
            ),
            native_porcupine=_bool_value(
                values.get("native_porcupine"), False
            ),
            porcupine_sensitivity=max(
                0.0,
                min(
                    _number_value(
                        values.get("porcupine_sensitivity"),
                        DEFAULT_PORCUPINE_SENSITIVITY,
                    ),
                    1.0,
                ),
            ),
            porcupine_optimizer_url=(
                porcupine_optimizer_url() or DEFAULT_PORCUPINE_OPTIMIZER_URL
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
