from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import ssh as ssh_module
from app.config import SshSettings
from app.main import create_app
from app.mic import MIC_HELPER_SCRIPT, build_mic_stream_command
from app.ssh import (
    SshCommandResult,
    SshCommandTimeout,
    SshConnectionError,
    SshKeyError,
    format_private_key,
    run_ssh_command,
)

CORE = "http://core:8000"
PLUGIN = "wirepod-robot-ssh"
KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"
ROBOTS = [
    {"esn": "0c02", "name": "Vector", "ip": "192.168.1.97", "status": "active"},
    {"esn": "0c03", "name": "", "ip": "", "status": "inactive"},
]
OPTIONS = {
    "values": {
        "robot": "",
        "username": "root",
        "port": 22,
        "ssh_key": KEY,
        "passphrase": "",
        "connect_timeout": 7,
        "command_timeout": 25,
    }
}


class Backend:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.options = OPTIONS
        self.options_status = 200
        self.robots_status = 200
        self.connection_status = 200
        self.connection_payload: dict[str, Any] = {
            "esn": "0c02",
            "ip": "192.168.1.97",
            "guid": "token",
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == f"{CORE}/api/plugins/{PLUGIN}/options":
            if self.options_status >= 400:
                return httpx.Response(self.options_status, json={"detail": "options boom"})
            return httpx.Response(200, json=self.options)
        if url == f"{CORE}/api/robots":
            if self.robots_status >= 400:
                return httpx.Response(self.robots_status, json={"detail": "robots boom"})
            return httpx.Response(200, json=ROBOTS)
        if url.endswith("/connection"):
            if self.connection_status >= 400:
                return httpx.Response(
                    self.connection_status, json={"detail": "not found"}
                )
            return httpx.Response(200, json=self.connection_payload)
        return httpx.Response(404, json={"detail": f"unexpected {url}"})


class Runner:
    def __init__(self, result: SshCommandResult | None = None, error: Exception | None = None):
        self.calls: list[dict[str, Any]] = []
        self.result = result or SshCommandResult(
            exit_code=0,
            stdout="Linux vector 4.4\n",
            stderr="",
            duration_ms=123,
        )
        self.error = error

    def __call__(self, *args: Any, **kwargs: Any) -> SshCommandResult:
        self.calls.append({"args": args, "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        return self.result


def make_client(
    backend: Backend | None = None, runner: Runner | None = None
) -> tuple[TestClient, Backend, Runner]:
    backend = backend or Backend()
    runner = runner or Runner()
    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(backend),
        ssh_runner=runner,
    )
    return TestClient(app), backend, runner


def test_health() -> None:
    client, _, _ = make_client()

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "plugin": PLUGIN}


def test_status_and_option_robots() -> None:
    client, _, runner = make_client()

    status = client.post("/status", json={})
    robots = client.post("/options/robots", json={})

    assert status.status_code == 200
    assert status.json() == {
        "key_configured": True,
        "default_robot": "",
        "username": "root",
        "port": 22,
        "connect_timeout": 7.0,
        "command_timeout": 25.0,
    }
    assert robots.status_code == 200
    assert robots.json() == {
        "options": [
            {
                "value": "0c02",
                "label": "Vector (0c02)",
                "meta": {"status": "active"},
            },
            {"value": "0c03", "label": "0c03", "meta": {"status": "inactive"}},
        ]
    }
    assert runner.calls == []


def test_status_reports_missing_key_and_core_errors() -> None:
    backend = Backend()
    backend.options = {"values": {"ssh_key": ""}}
    client, _, _ = make_client(backend)

    status = client.post("/status", json={})
    backend.options_status = 500
    failed = client.post("/status", json={})

    assert status.status_code == 200
    assert status.json()["key_configured"] is False
    assert failed.status_code == 502


def test_exec_resolves_robot_and_returns_output() -> None:
    client, backend, runner = make_client()

    response = client.post(
        "/exec",
        json={"esn": "", "command": "  uname -a  ", "timeout": 12},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "ok": True,
        "esn": "0c02",
        "ip": "192.168.1.97",
        "username": "root",
        "port": 22,
        "command": "uname -a",
        "exit_code": 0,
        "stdout": "Linux vector 4.4\n",
        "stderr": "",
        "duration_ms": 123,
        "truncated": False,
    }
    call = runner.calls[0]
    assert call["args"] == (
        "192.168.1.97",
        22,
        "root",
        KEY,
        "",
        "uname -a",
    )
    assert call["kwargs"] == {"connect_timeout": 7.0, "command_timeout": 12.0}
    assert [request.url.path for request in backend.requests][-1] == (
        "/api/robots/0c02/connection"
    )


def test_exec_uses_configured_robot_and_default_timeout() -> None:
    backend = Backend()
    backend.options = {
        "values": {**OPTIONS["values"], "robot": "0c03"}
    }
    backend.connection_payload = {"esn": "0c03", "ip": "192.168.1.98", "guid": "g"}
    client, _, runner = make_client(backend)

    response = client.post("/exec", json={"command": "id"})

    assert response.status_code == 200
    assert response.json()["esn"] == "0c03"
    call = runner.calls[0]
    assert call["args"][0] == "192.168.1.98"
    assert call["kwargs"]["command_timeout"] == 25.0
    connection_urls = [
        str(request.url)
        for request in backend.requests
        if request.url.path.endswith("/connection")
    ]
    assert connection_urls == [f"{CORE}/api/robots/0c03/connection"]


def test_exec_requires_command_and_key() -> None:
    backend = Backend()
    backend.options = {"values": {**OPTIONS["values"], "ssh_key": ""}}
    client, _, runner = make_client(backend)

    empty = client.post("/exec", json={"command": "   "})
    no_key = client.post("/exec", json={"command": "id"})

    assert empty.status_code == 422
    assert no_key.status_code == 409
    assert "SSH-ключ не задан" in no_key.json()["detail"]
    assert runner.calls == []


def test_exec_maps_ssh_errors() -> None:
    cases = [
        (SshKeyError("bad key"), 422),
        (SshConnectionError("connect failed"), 502),
        (SshCommandTimeout("too slow"), 504),
        (SshConnectionError("auth failed"), 502),
    ]
    for error, expected_status in cases:
        client, _, _ = make_client(runner=Runner(error=error))

        response = client.post("/exec", json={"command": "id"})

        assert response.status_code == expected_status
        assert str(error) in response.json()["detail"]


def test_exec_reports_nonzero_exit_code_as_result() -> None:
    runner = Runner(
        result=SshCommandResult(
            exit_code=2,
            stdout="",
            stderr="no such file\n",
            duration_ms=5,
            truncated=True,
        )
    )
    client, _, _ = make_client(runner=runner)

    response = client.post("/exec", json={"command": "cat /missing"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["exit_code"] == 2
    assert payload["stderr"] == "no such file\n"
    assert payload["truncated"] is True


def test_test_connection_uses_uname_and_short_timeout() -> None:
    client, _, runner = make_client()

    response = client.post("/test", json={"esn": "0c02"})

    assert response.status_code == 200
    assert runner.calls[0]["args"][5] == "uname -a"
    assert runner.calls[0]["kwargs"]["command_timeout"] == 15.0


def test_connection_lookup_failures() -> None:
    backend = Backend()
    backend.connection_status = 404
    client, _, runner = make_client(backend)

    response = client.post("/exec", json={"command": "id"})

    assert response.status_code == 404
    assert runner.calls == []

    backend.connection_status = 200
    backend.connection_payload = {"esn": "0c02", "ip": ""}
    response = client.post("/exec", json={"command": "id"})

    assert response.status_code == 409


def test_robot_resolution_prefers_active_robot() -> None:
    backend = Backend()
    backend.connection_payload = {"esn": "0c02", "ip": "192.168.1.97", "guid": "g"}
    client, _, _runner = make_client(backend)

    response = client.post("/exec", json={"command": "id"})

    assert response.status_code == 200
    connection_urls = [
        str(request.url)
        for request in backend.requests
        if request.url.path.endswith("/connection")
    ]
    assert connection_urls == [f"{CORE}/api/robots/0c02/connection"]

    backend.robots_status = 500
    failed = client.post("/exec", json={"command": "id"})

    assert failed.status_code == 502


def test_settings_parsing_clamps_values() -> None:
    settings = SshSettings.from_values(
        {
            "username": "  ",
            "port": 99999,
            "connect_timeout": 0,
            "command_timeout": 5000,
            "ssh_key": 123,
            "passphrase": None,
        }
    )

    assert settings.username == "root"
    assert settings.port == 65535
    assert settings.connect_timeout == 1.0
    assert settings.command_timeout == 300.0
    assert settings.ssh_key == ""
    assert settings.passphrase == ""


def test_run_ssh_command_retries_rsa_with_legacy_pubkey_algorithms(monkeypatch) -> None:
    class AuthenticationException(Exception):
        pass

    class SSHException(Exception):
        pass

    class FakeChannel:
        def __init__(self) -> None:
            self.pending = [b"ok\n"]
            self.closed = False

        def exec_command(self, command: str) -> None:
            self.command = command

        def recv_ready(self) -> bool:
            return bool(self.pending)

        def recv(self, _size: int) -> bytes:
            return self.pending.pop(0)

        def recv_stderr_ready(self) -> bool:
            return False

        def exit_status_ready(self) -> bool:
            return not self.pending

        def recv_exit_status(self) -> int:
            return 0

        def close(self) -> None:
            self.closed = True

    calls: list[dict[str, Any]] = []

    class FakeClient:
        def set_missing_host_key_policy(self, policy: Any) -> None:
            self.policy = policy

        def connect(self, **kwargs: Any) -> None:
            calls.append(kwargs)
            if len(calls) == 1:
                raise AuthenticationException("Algorithm negotiation failed")

        def get_transport(self) -> Any:
            channel = FakeChannel()
            self.channel = channel
            return types.SimpleNamespace(
                is_active=lambda: True,
                open_session=lambda timeout: channel,
            )

        def close(self) -> None:
            pass

    fake_paramiko = types.ModuleType("paramiko")
    fake_paramiko.AuthenticationException = AuthenticationException
    fake_paramiko.SSHException = SSHException
    fake_paramiko.SSHClient = FakeClient
    fake_paramiko.AutoAddPolicy = lambda: object()
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)
    pkey = types.SimpleNamespace(get_name=lambda: "ssh-rsa")
    monkeypatch.setattr(ssh_module, "load_private_key", lambda key, passphrase: pkey)

    result = run_ssh_command(
        "192.168.1.97",
        22,
        "root",
        "KEY",
        "",
        "uname -a",
        connect_timeout=5,
        command_timeout=10,
    )

    assert len(calls) == 2
    assert calls[0]["disabled_algorithms"] is None
    assert calls[1]["disabled_algorithms"] == {
        "pubkeys": ["rsa-sha2-512", "rsa-sha2-256"]
    }
    assert result.stdout == "ok\n"
    assert result.exit_code == 0


def test_run_ssh_command_does_not_retry_non_rsa_auth_failure(monkeypatch) -> None:
    class AuthenticationException(Exception):
        pass

    calls: list[dict[str, Any]] = []

    class FakeClient:
        def set_missing_host_key_policy(self, policy: Any) -> None:
            pass

        def connect(self, **kwargs: Any) -> None:
            calls.append(kwargs)
            raise AuthenticationException("bad key")

        def close(self) -> None:
            pass

    fake_paramiko = types.ModuleType("paramiko")
    fake_paramiko.AuthenticationException = AuthenticationException
    fake_paramiko.SSHException = Exception
    fake_paramiko.SSHClient = FakeClient
    fake_paramiko.AutoAddPolicy = lambda: object()
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)
    pkey = types.SimpleNamespace(get_name=lambda: "ssh-ed25519")
    monkeypatch.setattr(ssh_module, "load_private_key", lambda key, passphrase: pkey)

    try:
        run_ssh_command(
            "192.168.1.97",
            22,
            "root",
            "KEY",
            "",
            "id",
            connect_timeout=5,
            command_timeout=10,
        )
    except SshConnectionError as exc:
        assert "аутентификация" in str(exc)
    else:
        raise AssertionError("expected SshConnectionError")

    assert len(calls) == 1


def test_format_private_key_wraps_single_line_body() -> None:
    compact = "A" * 140
    key = f"-----BEGIN OPENSSH PRIVATE KEY-----{compact}-----END OPENSSH PRIVATE KEY-----"

    formatted = format_private_key(key)

    lines = formatted.strip().splitlines()
    assert lines[0] == "-----BEGIN OPENSSH PRIVATE KEY-----"
    assert lines[-1] == "-----END OPENSSH PRIVATE KEY-----"
    assert lines[1:-1] == ["A" * 70, "A" * 70]
    assert formatted.endswith("\n")


def test_format_private_key_preserves_multiline_and_rejects_invalid() -> None:
    multiline = (
        "-----BEGIN RSA PRIVATE KEY-----\r\n"
        "  line1  \r\n"
        "\r\n"
        "line2\r\n"
        "-----END RSA PRIVATE KEY-----"
    )

    formatted = format_private_key(multiline)

    assert formatted == (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "line1\n"
        "line2\n"
        "-----END RSA PRIVATE KEY-----\n"
    )
    for invalid in ("", "not a key", "-----BEGIN X-----\n\n-----END X-----"):
        try:
            format_private_key(invalid)
        except SshKeyError:
            pass
        else:
            raise AssertionError(f"expected SshKeyError for {invalid!r}")


def test_mic_stream_command_embeds_helper_script() -> None:
    import base64

    command = build_mic_stream_command()
    encoded = command.split()[1]
    assert base64.b64decode(encoded).decode("utf-8") == MIC_HELPER_SCRIPT
    assert "SaveRawMicInput" in MIC_HELPER_SCRIPT
    assert "speechRecognizerRaw.pcm" in MIC_HELPER_SCRIPT
    assert "RecordMicDataClip" not in MIC_HELPER_SCRIPT


def test_mic_stream_returns_chunks_and_runs_cleanup() -> None:
    calls: list[dict[str, Any]] = []

    def fake_opener(
        host: str,
        port: int,
        username: str,
        key: str,
        passphrase: str,
        command: str,
        *,
        connect_timeout: float,
    ):
        calls.append(
            {
                "host": host,
                "port": port,
                "username": username,
                "key": key,
                "passphrase": passphrase,
                "command": command,
                "connect_timeout": connect_timeout,
            }
        )
        yield b"\x01\x00\x02\x00"
        yield b"\x03\x00"

    backend = Backend()
    runner = Runner()
    app = create_app(
        core_url=CORE,
        transport=httpx.MockTransport(backend),
        ssh_runner=runner,
        stream_opener=fake_opener,
    )
    client = TestClient(app)

    response = client.get("/mic/stream?esn=0c02")

    assert response.status_code == 200
    assert response.content == b"\x01\x00\x02\x00\x03\x00"
    assert response.headers["x-audio-sample-rate"] == "16000"
    assert response.headers["x-audio-channels"] == "1"
    assert calls[0]["host"] == "192.168.1.97"
    assert calls[0]["command"] == build_mic_stream_command()
    assert runner.calls
    cleanup = runner.calls[-1]
    assert "SaveRawMicInput&value=false" in cleanup["args"][5]
    assert cleanup["kwargs"]["command_timeout"] == 5.0


def test_mic_stream_requires_key() -> None:
    backend = Backend()
    backend.options = {"values": {**OPTIONS["values"], "ssh_key": ""}}
    client, _, _ = make_client(backend)

    response = client.get("/mic/stream?esn=0c02")

    assert response.status_code == 409
    assert "SSH-ключ не задан" in response.json()["detail"]
