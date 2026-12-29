from __future__ import annotations

import os

PLUGIN_NAME = "wirepod-grpc-adapter"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_ROBOT_GRPC_PORT = 443
DEFAULT_GRPC_TIMEOUT = 10.0


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


def robot_grpc_port() -> int:
    raw = os.environ.get("WIREPOD_ROBOT_GRPC_PORT", str(DEFAULT_ROBOT_GRPC_PORT))
    try:
        port = int(raw)
    except ValueError:
        return DEFAULT_ROBOT_GRPC_PORT
    return port if 1 <= port <= 65535 else DEFAULT_ROBOT_GRPC_PORT


def grpc_timeout() -> float:
    raw = os.environ.get("WIREPOD_ROBOT_GRPC_TIMEOUT", str(DEFAULT_GRPC_TIMEOUT))
    try:
        timeout = float(raw)
    except ValueError:
        return DEFAULT_GRPC_TIMEOUT
    return timeout if timeout > 0 else DEFAULT_GRPC_TIMEOUT
