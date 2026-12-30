from __future__ import annotations

import io
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

MAX_OUTPUT_BYTES = 256 * 1024
_KEY_RE = re.compile(r"(-----BEGIN [^-]+-----)(.*?)(-----END [^-]+-----)", re.DOTALL)
LEGACY_RSA_DISABLED_ALGORITHMS = {"pubkeys": ["rsa-sha2-512", "rsa-sha2-256"]}


class SshError(Exception):
    pass


class SshKeyError(SshError):
    pass


class SshConnectionError(SshError):
    pass


class SshCommandTimeout(SshError):
    pass


@dataclass(frozen=True)
class SshCommandResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    truncated: bool = False


def format_private_key(key_text: str) -> str:
    """Normalize a pasted private key, including a key collapsed into one line."""
    cleaned = key_text.strip().replace("\r\n", "\n").replace("\r", "\n")
    if not cleaned:
        raise SshKeyError("SSH-ключ не задан")
    match = _KEY_RE.search(cleaned)
    if match is None:
        raise SshKeyError("не удалось найти заголовок приватного SSH-ключа")
    header, body, footer = match.group(1), match.group(2), match.group(3)
    body_text = body.strip()
    if "\n" in body_text or "\r" in body_text:
        body_lines = [line.strip() for line in body_text.splitlines() if line.strip()]
        body_text = "\n".join(body_lines)
    else:
        compact = re.sub(r"\s+", "", body_text)
        width = 70 if "OPENSSH" in header else 64
        body_text = "\n".join(compact[i : i + width] for i in range(0, len(compact), width))
    if not body_text:
        raise SshKeyError("приватный SSH-ключ пустой")
    return f"{header}\n{body_text}\n{footer}\n"


def load_private_key(key_text: str, passphrase: str = "") -> Any:
    import paramiko

    normalized = format_private_key(key_text)
    password = passphrase or None
    last_error: Exception | None = None
    for key_class in (
        paramiko.Ed25519Key,
        paramiko.RSAKey,
        paramiko.ECDSAKey,
        paramiko.DSSKey,
    ):
        try:
            return key_class.from_private_key(io.StringIO(normalized), password=password)
        except paramiko.PasswordRequiredException as exc:
            raise SshKeyError("SSH-ключ зашифрован — укажите пароль ключа в настройках") from exc
        except paramiko.SSHException as exc:
            last_error = exc
            if "encrypted" in str(exc).lower() or "password" in str(exc).lower():
                raise SshKeyError(
                    "SSH-ключ зашифрован — укажите пароль ключа в настройках"
                ) from exc
        except (TypeError, ValueError) as exc:
            last_error = exc
    detail = str(last_error) if last_error else "неподдерживаемый формат ключа"
    raise SshKeyError(f"не удалось разобрать приватный SSH-ключ: {detail}")


def _append_output(buffer: bytearray, data: bytes, limit: int) -> tuple[bytes, bool]:
    remaining = limit - len(buffer)
    if remaining <= 0:
        return b"", True
    if len(data) <= remaining:
        buffer.extend(data)
        return data, False
    buffer.extend(data[:remaining])
    return data[:remaining], True


def _connect_client(
    paramiko: Any,
    host: str,
    port: int,
    username: str,
    pkey: Any,
    connect_timeout: float,
    *,
    disabled_algorithms: dict[str, list[str]] | None = None,
) -> Any:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=host,
            port=port,
            username=username,
            pkey=pkey,
            timeout=connect_timeout,
            banner_timeout=connect_timeout,
            auth_timeout=connect_timeout,
            look_for_keys=False,
            allow_agent=False,
            disabled_algorithms=disabled_algorithms,
        )
        transport = client.get_transport()
        set_keepalive = getattr(transport, "set_keepalive", None)
        if callable(set_keepalive):
            set_keepalive(5)
        return client
    except Exception:
        client.close()
        raise


def _connect_with_legacy_fallback(
    paramiko: Any,
    host: str,
    port: int,
    username: str,
    pkey: Any,
    connect_timeout: float,
) -> Any:
    try:
        return _connect_client(
            paramiko, host, port, username, pkey, connect_timeout
        )
    except paramiko.AuthenticationException as first_exc:
        if getattr(pkey, "get_name", lambda: "")() != "ssh-rsa":
            raise SshConnectionError(
                "SSH-аутентификация не прошла: проверьте ключ и пользователя"
            ) from first_exc
        try:
            return _connect_client(
                paramiko,
                host,
                port,
                username,
                pkey,
                connect_timeout,
                disabled_algorithms=LEGACY_RSA_DISABLED_ALGORITHMS,
            )
        except paramiko.AuthenticationException as exc:
            raise SshConnectionError(
                "SSH-аутентификация не прошла: проверьте ключ и пользователя"
            ) from exc
        except (TimeoutError, paramiko.SSHException, OSError) as exc:
            raise SshConnectionError(
                f"не удалось подключиться по SSH к {host}:{port}: {exc}"
            ) from exc
    except (TimeoutError, paramiko.SSHException, OSError) as exc:
        raise SshConnectionError(
            f"не удалось подключиться по SSH к {host}:{port}: {exc}"
        ) from exc


def run_ssh_command(
    host: str,
    port: int,
    username: str,
    key_text: str,
    passphrase: str,
    command: str,
    *,
    connect_timeout: float,
    command_timeout: float,
    max_output: int = MAX_OUTPUT_BYTES,
) -> SshCommandResult:
    import paramiko

    pkey = load_private_key(key_text, passphrase)
    started = time.monotonic()
    channel: Any = None
    client = _connect_with_legacy_fallback(
        paramiko, host, port, username, pkey, connect_timeout
    )
    try:
        transport = client.get_transport()
        if transport is None or not transport.is_active():
            raise SshConnectionError("SSH-соединение закрылось сразу после подключения")
        try:
            channel = transport.open_session(timeout=connect_timeout)
            channel.exec_command(command)
        except (paramiko.SSHException, OSError) as exc:
            raise SshConnectionError(f"не удалось запустить команду по SSH: {exc}") from exc
        out = bytearray()
        err = bytearray()
        truncated = False
        deadline = started + command_timeout
        while True:
            received = False
            while channel.recv_ready():
                data = channel.recv(65536)
                if not data:
                    break
                received = True
                _, cut = _append_output(out, data, max_output)
                truncated = truncated or cut
            while channel.recv_stderr_ready():
                data = channel.recv_stderr(65536)
                if not data:
                    break
                received = True
                _, cut = _append_output(err, data, max_output)
                truncated = truncated or cut
            if (
                channel.exit_status_ready()
                and not channel.recv_ready()
                and not channel.recv_stderr_ready()
            ):
                break
            if time.monotonic() >= deadline:
                raise SshCommandTimeout(
                    f"команда не завершилась за {command_timeout:g} секунд"
                )
            if not received:
                time.sleep(0.02)
        exit_code = int(channel.recv_exit_status())
    finally:
        if channel is not None:
            channel.close()
        client.close()
    duration_ms = int((time.monotonic() - started) * 1000)
    return SshCommandResult(
        exit_code=exit_code,
        stdout=out.decode("utf-8", errors="replace"),
        stderr=err.decode("utf-8", errors="replace"),
        duration_ms=duration_ms,
        truncated=truncated,
    )


def stream_ssh_command(
    host: str,
    port: int,
    username: str,
    key_text: str,
    passphrase: str,
    command: str,
    *,
    connect_timeout: float,
    idle_timeout: float = 5.0,
) -> Iterator[bytes]:
    """Run a long-lived SSH command and yield its stdout chunks as they arrive."""
    import paramiko

    pkey = load_private_key(key_text, passphrase)
    client = _connect_with_legacy_fallback(
        paramiko, host, port, username, pkey, connect_timeout
    )
    channel: Any = None
    try:
        transport = client.get_transport()
        if transport is None or not transport.is_active():
            raise SshConnectionError("SSH-соединение закрылось сразу после подключения")
        try:
            channel = transport.open_session(timeout=connect_timeout)
            channel.exec_command(command)
            channel.settimeout(0.5)
        except (paramiko.SSHException, OSError) as exc:
            raise SshConnectionError(f"не удалось запустить поток по SSH: {exc}") from exc
        stderr_buffer = bytearray()
        last_data = time.monotonic()
        while True:
            try:
                data = channel.recv(65536)
            except TimeoutError:
                data = None
            if data:
                last_data = time.monotonic()
                yield data
            elif data == b"":
                break
            while channel.recv_stderr_ready():
                err = channel.recv_stderr(65536)
                if err and len(stderr_buffer) < 4096:
                    stderr_buffer.extend(err[: 4096 - len(stderr_buffer)])
            if (
                channel.exit_status_ready()
                and not channel.recv_ready()
                and not channel.recv_stderr_ready()
            ):
                break
            if idle_timeout > 0 and time.monotonic() - last_data >= idle_timeout:
                raise SshConnectionError(
                    f"SSH-поток не передаёт данные более {idle_timeout:g} секунд"
                )
        if channel.exit_status_ready():
            exit_code = int(channel.recv_exit_status())
            if exit_code not in (0, -1):
                detail = stderr_buffer.decode("utf-8", errors="replace").strip()
                message = f"поток на роботе завершился с кодом {exit_code}"
                if detail:
                    message = f"{message}: {detail}"
                raise SshConnectionError(message)
    finally:
        if channel is not None:
            channel.close()
        client.close()
