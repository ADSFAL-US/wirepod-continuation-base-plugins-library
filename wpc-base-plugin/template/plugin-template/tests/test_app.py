from __future__ import annotations

import app.main as plugin_main
import pytest
from fastapi.testclient import TestClient

client = TestClient(plugin_main.app)


@pytest.fixture(autouse=True)
def offline_core(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WIREPOD_CORE_URL", "http://127.0.0.1:9")


def test_health_reports_plugin_name() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": plugin_main.PLUGIN_NAME}


def test_greet_falls_back_to_default_greeting() -> None:
    response = client.post("/greet", json={"name": "robot"})

    assert response.status_code == 200
    assert response.json() == {"message": "Hello from wirepod, robot!"}


def test_greet_uses_configured_greeting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plugin_main, "_greeting", lambda: "Привет")

    response = client.post("/greet", json={"name": "Борис"})

    assert response.status_code == 200
    assert response.json() == {"message": "Привет, Борис!"}
