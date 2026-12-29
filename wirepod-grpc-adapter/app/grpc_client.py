from __future__ import annotations

import os
import socket
import ssl
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import grpc

APP_INTENT_METHOD = "/Anki.Vector.external_interface.ExternalInterface/AppIntent"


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


def _encode_string_field(field_number: int, value: str) -> bytes:
    payload = value.encode("utf-8")
    tag = _encode_varint((field_number << 3) | 2)
    return tag + _encode_varint(len(payload)) + payload


def encode_app_intent_request(intent: str, param: str = "") -> bytes:
    """Serialize AppIntentRequest {intent=1, param=2} without generated stubs."""
    payload = _encode_string_field(1, intent)
    if param:
        payload += _encode_string_field(2, param)
    return payload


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

    def send_app_intent(
        self,
        ip: str,
        guid: str,
        intent: str,
        param: str = "",
    ) -> None:
        if not ip:
            raise GrpcAdapterError("robot ip is empty")
        if not guid:
            raise GrpcAdapterError("robot guid is empty")
        if not intent:
            raise GrpcAdapterError("intent is empty")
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
        try:
            call = channel.unary_unary(
                APP_INTENT_METHOD,
                request_serializer=lambda data: data,
                response_deserializer=lambda data: data,
            )
            call(
                encode_app_intent_request(intent, param),
                timeout=self._timeout,
                metadata=(("authorization", f"Bearer {guid}"),),
            )
        except grpc.RpcError as exc:
            code_value = exc.code() if hasattr(exc, "code") else None
            code_attr = getattr(code_value, "name", code_value)
            code = code_attr() if callable(code_attr) else code_attr
            details = exc.details() if hasattr(exc, "details") else str(exc)
            raise GrpcAdapterError(
                f"robot gRPC error ({code or 'UNKNOWN'}): {details}"
            ) from exc
        except (OSError, ValueError) as exc:
            raise GrpcAdapterError(f"robot gRPC request failed: {exc}") from exc
        finally:
            channel.close()
