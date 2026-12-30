from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PLUGIN_NAME = "wirepod-tts"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_STEERING_URL = "http://wirepod-steering-wheel:8000"
DEFAULT_CACHE_DIR = "/cache"
DEFAULT_VOICE = "ru_RU-irina-medium"
DEFAULT_PITCH = 1.16
DEFAULT_TEMPO = 1.0
DEFAULT_SPEED = 1.0
DEFAULT_ROBOT_FX = True
DEFAULT_VOLUME = 80
TARGET_SAMPLE_RATE = 16000


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


def steering_url() -> str:
    return os.environ.get("WIREPOD_STEERING_URL", DEFAULT_STEERING_URL).rstrip("/")


def cache_dir() -> Path:
    return Path(os.environ.get("WIREPOD_CACHE_DIR", DEFAULT_CACHE_DIR))


@dataclass(frozen=True)
class TtsSettings:
    voice: str = DEFAULT_VOICE
    pitch: float = DEFAULT_PITCH
    tempo: float = DEFAULT_TEMPO
    speed: float = DEFAULT_SPEED
    robot_fx: bool = DEFAULT_ROBOT_FX
    volume: int = DEFAULT_VOLUME
    robot: str = ""

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> TtsSettings:
        voice = values.get("voice")
        robot = values.get("robot")
        robot_fx = values.get("robot_fx")
        return cls(
            voice=voice.strip() if isinstance(voice, str) and voice.strip() else DEFAULT_VOICE,
            pitch=max(
                0.6,
                min(_number_value(values.get("pitch"), DEFAULT_PITCH), 2.0),
            ),
            tempo=max(
                0.5,
                min(_number_value(values.get("tempo"), DEFAULT_TEMPO), 2.0),
            ),
            speed=max(
                0.5,
                min(_number_value(values.get("speed"), DEFAULT_SPEED), 2.0),
            ),
            robot_fx=robot_fx if isinstance(robot_fx, bool) else DEFAULT_ROBOT_FX,
            volume=max(
                0,
                min(
                    int(_number_value(values.get("volume"), float(DEFAULT_VOLUME))),
                    100,
                ),
            ),
            robot=robot.strip() if isinstance(robot, str) else "",
        )


def _number_value(value: Any, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return default
