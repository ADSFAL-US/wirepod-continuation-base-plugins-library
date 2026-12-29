from __future__ import annotations

import os

PLUGIN_NAME = "wirepod-steering-wheel"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_GRPC_ADAPTER_URL = "http://wirepod-grpc-adapter:8000"
DEFAULT_TIMEOUT = 15.0


def core_url() -> str:
    return os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")


def grpc_adapter_url() -> str:
    return os.environ.get("WIREPOD_GRPC_ADAPTER_URL", DEFAULT_GRPC_ADAPTER_URL).rstrip("/")


def request_timeout() -> float:
    raw = os.environ.get("WIREPOD_STEERING_TIMEOUT", str(DEFAULT_TIMEOUT))
    try:
        timeout = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT
    return timeout if timeout > 0 else DEFAULT_TIMEOUT
