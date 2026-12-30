from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

PLUGIN_NAME = "wirepod-robot-ssh"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_USERNAME = "root"
DEFAULT_PORT = 22
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_COMMAND_TIMEOUT = 30.0


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


@dataclass(frozen=True)
class SshSettings:
    robot: str = ""
    username: str = DEFAULT_USERNAME
    port: int = DEFAULT_PORT
    ssh_key: str = ""
    passphrase: str = ""
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT
    command_timeout: float = DEFAULT_COMMAND_TIMEOUT

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> SshSettings:
        robot = values.get("robot")
        username = values.get("username")
        ssh_key = values.get("ssh_key")
        passphrase = values.get("passphrase")
        port_value = _number_value(values.get("port"), DEFAULT_PORT)
        return cls(
            robot=robot.strip() if isinstance(robot, str) else "",
            username=(
                username.strip()
                if isinstance(username, str) and username.strip()
                else DEFAULT_USERNAME
            ),
            port=int(max(1, min(port_value, 65535))),
            ssh_key=ssh_key if isinstance(ssh_key, str) else "",
            passphrase=passphrase if isinstance(passphrase, str) else "",
            connect_timeout=max(
                1.0,
                min(
                    _number_value(values.get("connect_timeout"), DEFAULT_CONNECT_TIMEOUT),
                    60.0,
                ),
            ),
            command_timeout=max(
                1.0,
                min(
                    _number_value(values.get("command_timeout"), DEFAULT_COMMAND_TIMEOUT),
                    300.0,
                ),
            ),
        )


def _number_value(value: Any, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return float(default)
