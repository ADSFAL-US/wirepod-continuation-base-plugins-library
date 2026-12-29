from __future__ import annotations

import os
import queue
import socket
import ssl
import struct
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import grpc

APP_INTENT_METHOD = "/Anki.Vector.external_interface.ExternalInterface/AppIntent"
UPDATE_SETTINGS_METHOD = "/Anki.Vector.external_interface.ExternalInterface/UpdateSettings"
SAY_TEXT_METHOD = "/Anki.Vector.external_interface.ExternalInterface/SayText"
DRIVE_WHEELS_METHOD = "/Anki.Vector.external_interface.ExternalInterface/DriveWheels"
STOP_ALL_MOTORS_METHOD = "/Anki.Vector.external_interface.ExternalInterface/StopAllMotors"
BEHAVIOR_CONTROL_METHOD = "/Anki.Vector.external_interface.ExternalInterface/BehaviorControl"

DEFAULT_BEHAVIOR_PRIORITY = 20


class GrpcAdapterError(Exception):
    pass


def _encode_varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("varint must be non-negative")
    encoded = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            encoded.append(byte | 0x80)
        else:
            encoded.append(byte)
            return bytes(encoded)


def _encode_length_delimited(field_number: int, payload: bytes) -> bytes:
    tag = _encode_varint((field_number << 3) | 2)
    return tag + _encode_varint(len(payload)) + payload


def _encode_string_field(field_number: int, value: str) -> bytes:
    return _encode_length_delimited(field_number, value.encode("utf-8"))


def _encode_varint_field(field_number: int, value: int) -> bytes:
    return _encode_varint(field_number << 3) + _encode_varint(value)


def _encode_float_field(field_number: int, value: float) -> bytes:
    tag = _encode_varint((field_number << 3) | 5)
    return tag + struct.pack("<f", float(value))


def encode_app_intent_request(intent: str, param: str = "") -> bytes:
    """Serialize AppIntentRequest {intent=1, param=2} without generated stubs."""
    payload = _encode_string_field(1, intent)
    if param:
        payload += _encode_string_field(2, param)
    return payload


def encode_update_settings_request(
    *,
    eye_color: int | None = None,
    volume_level: int | None = None,
) -> bytes:
    """Serialize UpdateSettingsRequest with RobotSettingsConfig fields."""
    settings = b""
    if eye_color is not None:
        settings += _encode_varint_field(2, eye_color)
    if volume_level is not None:
        settings += _encode_varint_field(6, volume_level)
    if not settings:
        raise ValueError("at least one setting is required")
    return _encode_length_delimited(1, settings)


def encode_say_text_request(
    text: str,
    *,
    use_vector_voice: bool = True,
    duration_scalar: float = 1.0,
) -> bytes:
    payload = _encode_string_field(1, text)
    if use_vector_voice:
        payload += _encode_varint_field(2, 1)
    payload += _encode_float_field(3, duration_scalar)
    return payload


def encode_drive_wheels_request(left_mmps: float, right_mmps: float) -> bytes:
    return (
        _encode_float_field(1, left_mmps)
        + _encode_float_field(2, right_mmps)
        + _encode_float_field(3, left_mmps)
        + _encode_float_field(4, right_mmps)
    )


def encode_behavior_control_request(priority: int = DEFAULT_BEHAVIOR_PRIORITY) -> bytes:
    control_request = _encode_varint_field(1, priority)
    return _encode_length_delimited(2, control_request)


def encode_control_release_request() -> bytes:
    return _encode_length_delimited(1, b"")


@dataclass(frozen=True)
class PeerCertificate:
    pem: bytes
    server_name: str | None = None


def _certificate_name(pem_text: str) -> str | None:
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(pem_text)
        decoded: dict[str, Any] = ssl._ssl._test_decode_cert(path)  # noqa: SLF001
    except (OSError, ValueError, AttributeError):
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            # temp file already gone or inaccessible; nothing to clean up
            pass
    for rdn in decoded.get("subject", []):
        for key, value in rdn:
            if key == "commonName" and value:
                return str(value)
    for entry in decoded.get("subjectAltName", []):
        if len(entry) == 2 and entry[0] == "DNS" and entry[1]:
            return str(entry[1])
    return None


def fetch_peer_certificate(
    host: str,
    port: int = 443,
    timeout: float = 10.0,
) -> PeerCertificate:
    """Fetch the robot's self-signed TLS certificate for gRPC channel pinning."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls_socket:
                der = tls_socket.getpeercert(binary_form=True)
    except OSError as exc:
        raise GrpcAdapterError(f"cannot fetch TLS certificate from {host}:{port}: {exc}") from exc
    if not der:
        raise GrpcAdapterError(f"{host}:{port} did not present a TLS certificate")
    pem_text = ssl.DER_cert_to_PEM_cert(der)
    return PeerCertificate(pem=pem_text.encode("ascii"), server_name=_certificate_name(pem_text))


def _rpc_error_message(exc: grpc.RpcError) -> str:
    code_value = exc.code() if hasattr(exc, "code") else None
    code_attr = getattr(code_value, "name", code_value)
    code = code_attr() if callable(code_attr) else code_attr
    details = exc.details() if hasattr(exc, "details") else str(exc)
    return f"robot gRPC error ({code or 'UNKNOWN'}): {details}"


class RobotGrpcClient:
    def __init__(
        self,
        *,
        port: int = 443,
        timeout: float = 10.0,
        cert_fetcher: Callable[[str, int, float], PeerCertificate] = fetch_peer_certificate,
        channel_factory: Callable[..., Any] = grpc.secure_channel,
    ) -> None:
        self._port = port
        self._timeout = timeout
        self._cert_fetcher = cert_fetcher
        self._channel_factory = channel_factory
        self._channels: dict[tuple[str, str], Any] = {}
        self._channels_lock = threading.Lock()

    def _get_channel(self, ip: str, guid: str) -> Any:
        key = (ip, guid)
        with self._channels_lock:
            cached = self._channels.get(key)
        if cached is not None:
            return cached
        try:
            peer = self._cert_fetcher(ip, self._port, self._timeout)
        except GrpcAdapterError:
            raise
        except (OSError, ssl.SSLError) as exc:
            raise GrpcAdapterError(f"cannot fetch robot TLS certificate: {exc}") from exc
        credentials = grpc.ssl_channel_credentials(root_certificates=peer.pem)
        options: tuple[tuple[str, Any], ...] = ()
        if peer.server_name:
            options = (("grpc.ssl_target_name_override", peer.server_name),)
        channel = self._channel_factory(
            f"{ip}:{self._port}",
            credentials,
            options=options,
        )
        with self._channels_lock:
            existing = self._channels.get(key)
            if existing is not None:
                channel.close()
                return existing
            self._channels[key] = channel
            return channel

    def _with_channel(
        self,
        ip: str,
        guid: str,
        action: Callable[[Any, tuple[tuple[str, str], ...]], Any],
    ) -> Any:
        if not ip:
            raise GrpcAdapterError("robot ip is empty")
        if not guid:
            raise GrpcAdapterError("robot guid is empty")
        channel = self._get_channel(ip, guid)
        metadata = (("authorization", f"Bearer {guid}"),)
        try:
            return action(channel, metadata)
        except grpc.RpcError as exc:
            raise GrpcAdapterError(_rpc_error_message(exc)) from exc
        except GrpcAdapterError:
            raise
        except (OSError, ValueError) as exc:
            raise GrpcAdapterError(f"robot gRPC request failed: {exc}") from exc

    def _unary(
        self,
        channel: Any,
        method: str,
        payload: bytes,
        metadata: tuple[tuple[str, str], ...],
        *,
        timeout: float | None = None,
    ) -> bytes:
        call = channel.unary_unary(
            method,
            request_serializer=lambda data: data,
            response_deserializer=lambda data: data,
        )
        result = call(payload, timeout=timeout or self._timeout, metadata=metadata)
        return result if isinstance(result, bytes) else b""

    def _with_behavior_control(
        self,
        channel: Any,
        metadata: tuple[tuple[str, str], ...],
        *,
        timeout: float,
        action: Callable[[], None],
    ) -> None:
        requests: queue.Queue[bytes | None] = queue.Queue()

        def request_iterator() -> Iterator[bytes]:
            while True:
                item = requests.get()
                if item is None:
                    return
                yield item

        stream_method = channel.stream_stream(
            BEHAVIOR_CONTROL_METHOD,
            request_serializer=lambda data: data,
            response_deserializer=lambda data: data,
        )
        responses = stream_method(
            request_iterator(),
            timeout=timeout,
            metadata=metadata,
        )
        try:
            requests.put(encode_behavior_control_request())
            try:
                next(responses)
            except StopIteration as exc:
                raise GrpcAdapterError("behavior control stream closed") from exc
            action()
        finally:
            requests.put(encode_control_release_request())
            requests.put(None)
            with suppress(grpc.RpcError, OSError, ValueError):
                responses.cancel()

    def send_app_intent(
        self,
        ip: str,
        guid: str,
        intent: str,
        param: str = "",
    ) -> None:
        if not intent:
            raise GrpcAdapterError("intent is empty")
        payload = encode_app_intent_request(intent, param)
        self._with_channel(
            ip,
            guid,
            lambda channel, metadata: self._unary(
                channel,
                APP_INTENT_METHOD,
                payload,
                metadata,
            ),
        )

    def update_settings(
        self,
        ip: str,
        guid: str,
        *,
        eye_color: int | None = None,
        volume_level: int | None = None,
    ) -> None:
        payload = encode_update_settings_request(
            eye_color=eye_color,
            volume_level=volume_level,
        )
        self._with_channel(
            ip,
            guid,
            lambda channel, metadata: self._unary(
                channel,
                UPDATE_SETTINGS_METHOD,
                payload,
                metadata,
            ),
        )

    def say_text(
        self,
        ip: str,
        guid: str,
        text: str,
        *,
        use_vector_voice: bool = True,
        duration_scalar: float = 1.0,
    ) -> None:
        if not text.strip():
            raise GrpcAdapterError("text is empty")
        payload = encode_say_text_request(
            text,
            use_vector_voice=use_vector_voice,
            duration_scalar=duration_scalar,
        )

        def action(channel: Any, metadata: tuple[tuple[str, str], ...]) -> None:
            self._with_behavior_control(
                channel,
                metadata,
                timeout=self._timeout + 10.0,
                action=lambda: self._unary(
                    channel,
                    SAY_TEXT_METHOD,
                    payload,
                    metadata,
                ),
            )

        self._with_channel(ip, guid, action)

    def move(
        self,
        ip: str,
        guid: str,
        left_mmps: float,
        right_mmps: float,
        duration: float,
    ) -> None:
        if duration <= 0 or duration > 10:
            raise GrpcAdapterError("duration must be between 0 and 10 seconds")
        payload = encode_drive_wheels_request(left_mmps, right_mmps)

        def action(channel: Any, metadata: tuple[tuple[str, str], ...]) -> None:
            def drive() -> None:
                try:
                    self._unary(channel, DRIVE_WHEELS_METHOD, payload, metadata)
                    time.sleep(duration)
                finally:
                    with suppress(GrpcAdapterError):
                        self._unary(
                            channel,
                            STOP_ALL_MOTORS_METHOD,
                            b"",
                            metadata,
                            timeout=min(self._timeout, 3.0),
                        )

            self._with_behavior_control(
                channel,
                metadata,
                timeout=self._timeout + duration,
                action=drive,
            )

        self._with_channel(ip, guid, action)
