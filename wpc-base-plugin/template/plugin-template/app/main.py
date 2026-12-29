from __future__ import annotations

import os

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

PLUGIN_NAME = "__PLUGIN_NAME__"
DESCRIPTION = "__PLUGIN_DESCRIPTION__"

DEFAULT_GREETING = "Hello from wirepod"
DEFAULT_CORE_URL = "http://core:8000"

app = FastAPI(title=PLUGIN_NAME, description=DESCRIPTION, version="0.1.0")


class GreetRequest(BaseModel):
    name: str = "robot"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "plugin": PLUGIN_NAME}


@app.post("/greet")
def greet(request: GreetRequest) -> dict[str, str]:
    return {"message": f"{_greeting()}, {request.name}!"}


def _greeting() -> str:
    core_url = os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/")
    try:
        with httpx.Client(timeout=3.0) as client:
            response = client.get(f"{core_url}/api/plugins/{PLUGIN_NAME}/options")
            response.raise_for_status()
            value = response.json().get("values", {}).get("greeting")
            if isinstance(value, str) and value:
                return value
    except (httpx.HTTPError, ValueError):
        # core may be unavailable (unit tests, startup race): fall back to the default
        pass
    return DEFAULT_GREETING
