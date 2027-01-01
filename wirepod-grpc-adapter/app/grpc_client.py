from __future__ import annotations

import json
import math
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
AUDIO_FEED_METHOD = "/Anki.Vector.external_interface.ExternalInterface/AudioFeed"
PLAYBACK_METHOD = (
    "/Anki.Vector.external_interface.ExternalInterface/ExternalAudioStreamPlayback"
)
CAPTURE_IMAGE_METHOD = (
    "/Anki.Vector.external_interface.ExternalInterface/CaptureSingleImage"
)
PULL_JDOCS_METHOD = "/Anki.Vector.external_interface.ExternalInterface/PullJdocs"

DEFAULT_BEHAVIOR_PRIORITY = 20
MAX_AUDIO_CHUNK_BYTES = 1024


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
    custom_eye_color: tuple[float, float] | None = None,
) -> bytes:
    """Serialize UpdateSettingsRequest with RobotSettingsConfig fields."""
    settings = b""
    if eye_color is not None:
        settings += _encode_varint_field(2, eye_color)
        # A preset eye color only applies when the custom color is disabled.
        settings += _encode_length_delimited(3, b"")
    if custom_eye_color is not None:
        hue, saturation = custom_eye_color
        custom = (
            _encode_float_field(1, hue)
            + _encode_float_field(2, saturation)
            + _encode_varint_field(3, 1)
        )
        settings += _encode_length_delimited(3, custom)
    if volume_level is not None:
        settings += _encode_varint_field(7, volume_level)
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


def _decode_varint(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if offset >= len(data):
            raise ValueError("truncated varint")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")


def _decode_fields(data: bytes) -> list[tuple[int, int, int | bytes]]:
    fields: list[tuple[int, int, int | bytes]] = []
    offset = 0
    while offset < len(data):
        tag, offset = _decode_varint(data, offset)
        field_number = tag >> 3
        wire_type = tag & 7
        if wire_type == 0:
            value, offset = _decode_varint(data, offset)
            fields.append((field_number, wire_type, value))
        elif wire_type == 1:
            if offset + 8 > len(data):
                raise ValueError("truncated fixed64 field")
            fields.append((field_number, wire_type, data[offset : offset + 8]))
            offset += 8
        elif wire_type == 2:
            length, offset = _decode_varint(data, offset)
            if offset + length > len(data):
                raise ValueError("truncated length-delimited field")
            fields.append((field_number, wire_type, data[offset : offset + length]))
            offset += length
        elif wire_type == 5:
            if offset + 4 > len(data):
                raise ValueError("truncated fixed32 field")
            fields.append((field_number, wire_type, data[offset : offset + 4]))
            offset += 4
        else:
            raise ValueError(f"unsupported wire type {wire_type}")
    return fields


def encode_audio_prepare_request(sample_rate: int, volume: int) -> bytes:
    prepare = _encode_varint_field(1, sample_rate) + _encode_varint_field(2, volume)
    return _encode_length_delimited(1, prepare)


def encode_audio_chunk_request(samples: bytes) -> bytes:
    chunk = _encode_varint_field(1, len(samples)) + _encode_length_delimited(2, samples)
    return _encode_length_delimited(2, chunk)


def encode_audio_complete_request() -> bytes:
    return _encode_length_delimited(3, b"")


def encode_capture_image_request(high_resolution: bool) -> bytes:
    if not high_resolution:
        return b""
    return _encode_varint_field(1, 1)


def encode_pull_jdocs_request(jdoc_types: tuple[int, ...] = (0,)) -> bytes:
    """Serialize PullJdocsRequest with packed jdoc_types (0 = ROBOT_SETTINGS)."""
    packed = b"".join(_encode_varint(int(jdoc_type)) for jdoc_type in jdoc_types)
    return _encode_length_delimited(1, packed)


def encode_audio_stream_requests(
    pcm: bytes,
    *,
    sample_rate: int,
    volume: int,
    pace: bool = True,
) -> Iterator[bytes]:
    yield encode_audio_prepare_request(sample_rate, volume)
    if len(pcm) % 2:
        pcm = pcm[:-1]
    sent_samples = 0
    started = time.monotonic()
    for offset in range(0, len(pcm), MAX_AUDIO_CHUNK_BYTES):
        chunk = pcm[offset : offset + MAX_AUDIO_CHUNK_BYTES]
        yield encode_audio_chunk_request(chunk)
        sent_samples += len(chunk) // 2
        if pace:
            expected = sent_samples / sample_rate
            lead = expected - (time.monotonic() - started)
            if lead > 0.25:
                time.sleep(lead - 0.25)
    yield encode_audio_complete_request()


def decode_audio_feed_response(raw: bytes) -> bytes:
    """Extract PCM samples from AudioFeedResponse.

    Firmware uses field 5 for signal_power (samples), while the bundled SDK
    proto numbers it as field 3. Accept either length-delimited field.
    """
    try:
        fields = _decode_fields(raw)
    except ValueError as exc:
        raise GrpcAdapterError(f"invalid audio feed response: {exc}") from exc
    by_number: dict[int, bytes] = {}
    for field_number, wire_type, value in fields:
        if wire_type == 2 and isinstance(value, bytes) and value:
            by_number.setdefault(field_number, value)
    for number in (5, 3):
        samples = by_number.get(number)
        if samples:
            return samples
    return b""


def decode_capture_image_response(raw: bytes) -> tuple[bytes, int]:
    try:
        fields = _decode_fields(raw)
    except ValueError as exc:
        raise GrpcAdapterError(f"invalid capture image response: {exc}") from exc
    encoding = 0
    data = b""
    status_text = ""
    for field_number, wire_type, value in fields:
        if field_number == 1 and wire_type == 2 and isinstance(value, bytes):
            try:
                status_fields = _decode_fields(value)
            except ValueError:
                status_fields = []
            for status_number, status_wire, status_value in status_fields:
                if (
                    status_number == 2
                    and status_wire == 2
                    and isinstance(status_value, bytes)
                ):
                    status_text = status_value.decode("utf-8", errors="replace")
        elif field_number == 4 and wire_type == 0 and isinstance(value, int):
            encoding = value
        elif field_number == 5 and wire_type == 2 and isinstance(value, bytes):
            data = value
    if not data:
        detail = f": {status_text}" if status_text else ""
        raise GrpcAdapterError(f"robot returned no image data{detail}")
    return data, encoding


RESPONSE_STATUS_NAMES: dict[int, str] = {
    0: "UNKNOWN",
    1: "RESPONSE_RECEIVED",
    2: "REQUEST_PROCESSING",
    3: "OK",
    100: "FORBIDDEN",
    101: "NOT_FOUND",
    102: "ERROR_UPDATE_IN_PROGRESS",
}
SUCCESS_RESPONSE_CODES = frozenset({1, 2, 3})
RESULT_CODE_NAMES: dict[int, str] = {
    0: "SETTINGS_ACCEPTED",
    1: "ERROR_UPDATE_IN_PROGRESS",
}


def decode_response_status(raw: bytes) -> int | None:
    """Extract ResponseStatus.code (field 1) from a unary response, if present."""
    try:
        fields = _decode_fields(raw)
    except ValueError:
        return None
    for field_number, wire_type, value in fields:
        if field_number != 1 or wire_type != 2 or not isinstance(value, bytes):
            continue
        try:
            status_fields = _decode_fields(value)
        except ValueError:
            return None
        for status_number, status_wire, status_value in status_fields:
            if status_number == 1 and status_wire == 0 and isinstance(status_value, int):
                return status_value
        return 0
    return None


def check_response_status(method: str, raw: bytes) -> None:
    code = decode_response_status(raw)
    if code is None or code in SUCCESS_RESPONSE_CODES:
        return
    name = RESPONSE_STATUS_NAMES.get(code, f"CODE_{code}")
    raise GrpcAdapterError(f"robot rejected {method}: {name} ({code})")


def check_update_settings_response(raw: bytes) -> None:
    try:
        fields = _decode_fields(raw)
    except ValueError:
        return
    for field_number, wire_type, value in fields:
        if field_number != 2 or wire_type != 0 or not isinstance(value, int):
            continue
        if value == 0:
            return
        name = RESULT_CODE_NAMES.get(value, f"CODE_{value}")
        raise GrpcAdapterError(f"robot rejected settings update: {name} ({value})")


def decode_robot_settings(raw: bytes) -> dict[str, Any]:
    """Extract the JSON payload from a PullJdocsResponse RobotSettings jdoc."""
    try:
        response_fields = _decode_fields(raw)
    except ValueError as exc:
        raise GrpcAdapterError(f"invalid PullJdocs response: {exc}") from exc
    json_doc = ""
    for field_number, wire_type, value in response_fields:
        if field_number != 2 or wire_type != 2 or not isinstance(value, bytes):
            continue
        try:
            named_fields = _decode_fields(value)
        except ValueError:
            continue
        for named_number, named_wire, named_value in named_fields:
            if named_number != 2 or named_wire != 2 or not isinstance(named_value, bytes):
                continue
            try:
                doc_fields = _decode_fields(named_value)
            except ValueError:
                continue
            for doc_number, doc_wire, doc_value in doc_fields:
                if doc_number == 4 and doc_wire == 2 and isinstance(doc_value, bytes):
                    json_doc = doc_value.decode("utf-8", errors="replace")
    if not json_doc:
        raise GrpcAdapterError("robot returned no RobotSettings jdoc")
    try:
        payload = json.loads(json_doc)
    except (TypeError, ValueError) as exc:
        raise GrpcAdapterError("robot returned invalid RobotSettings jdoc") from exc
    if not isinstance(payload, dict):
        raise GrpcAdapterError("robot returned invalid RobotSettings jdoc")
    return payload


def decode_robot_settings_volume(raw: bytes) -> int:
    """Extract master_volume (0..5) from a PullJdocsResponse RobotSettings jdoc."""
    payload = decode_robot_settings(raw)
    raw_volume = payload.get("master_volume")
    if isinstance(raw_volume, bool) or not isinstance(raw_volume, (int, float)):
        raise GrpcAdapterError("robot RobotSettings jdoc has no master_volume")
    volume = int(raw_volume)
    if not 0 <= volume <= 5:
        raise GrpcAdapterError("robot master_volume must be between 0 and 5")
    return volume


def decode_robot_settings_eye_color(raw: bytes) -> dict[str, Any]:
    """Extract eye color state from a PullJdocsResponse RobotSettings jdoc."""
    payload = decode_robot_settings(raw)
    custom = payload.get("custom_eye_color")
    if isinstance(custom, dict) and custom.get("enabled") is True:
        raw_hue = custom.get("hue")
        raw_saturation = custom.get("saturation")
        if (
            isinstance(raw_hue, bool)
            or not isinstance(raw_hue, (int, float))
            or isinstance(raw_saturation, bool)
            or not isinstance(raw_saturation, (int, float))
        ):
            raise GrpcAdapterError(
                "robot RobotSettings jdoc has invalid custom_eye_color"
            )
        hue = float(raw_hue)
        saturation = float(raw_saturation)
        if (
            not math.isfinite(hue)
            or not math.isfinite(saturation)
            or not 0.0 <= hue <= 1.0
            or not 0.0 <= saturation <= 1.0
        ):
            raise GrpcAdapterError(
                "robot RobotSettings jdoc has invalid custom_eye_color"
            )
        return {
            "hue": hue,
            "saturation": saturation,
            "custom": True,
            "eye_color": None,
        }
    raw_color = payload.get("eye_color")
    if (
        isinstance(raw_color, bool)
        or not isinstance(raw_color, (int, float))
        or int(raw_color) != raw_color
    ):
        raise GrpcAdapterError("robot RobotSettings jdoc has no eye_color")
    return {
        "hue": None,
        "saturation": None,
        "custom": False,
        "eye_color": int(raw_color),
    }


def _check_playback_response(raw: bytes) -> None:
    if not raw:
        return
    try:
        fields = _decode_fields(raw)
    except ValueError:
        return
    for field_number, wire_type, value in fields:
        if wire_type == 2 and field_number == 3 and isinstance(value, bytes):
            raise GrpcAdapterError("robot reported audio playback failure")
        if wire_type == 2 and field_number == 2 and isinstance(value, bytes):
            raise GrpcAdapterError("robot audio buffer overrun")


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
        raw = result if isinstance(result, bytes) else b""
        check_response_status(method, raw)
        return raw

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
        custom_eye_color: tuple[float, float] | None = None,
    ) -> None:
        payload = encode_update_settings_request(
            eye_color=eye_color,
            volume_level=volume_level,
            custom_eye_color=custom_eye_color,
        )

        def action(channel: Any, metadata: tuple[tuple[str, str], ...]) -> None:
            raw = self._unary(
                channel,
                UPDATE_SETTINGS_METHOD,
                payload,
                metadata,
            )
            check_update_settings_response(raw)

        self._with_channel(ip, guid, action)

    def set_eye_color(
        self,
        ip: str,
        guid: str,
        hue: float,
        saturation: float,
    ) -> None:
        if not 0.0 <= hue <= 1.0:
            raise GrpcAdapterError("hue must be between 0 and 1")
        if not 0.0 <= saturation <= 1.0:
            raise GrpcAdapterError("saturation must be between 0 and 1")
        self.update_settings(
            ip,
            guid,
            custom_eye_color=(hue, saturation),
        )

    def _pull_robot_settings(self, ip: str, guid: str) -> bytes:
        raw = self._with_channel(
            ip,
            guid,
            lambda channel, metadata: self._unary(
                channel,
                PULL_JDOCS_METHOD,
                encode_pull_jdocs_request(),
                metadata,
            ),
        )
        return bytes(raw)

    def get_volume(self, ip: str, guid: str) -> int:
        return decode_robot_settings_volume(self._pull_robot_settings(ip, guid))

    def get_eye_color(self, ip: str, guid: str) -> dict[str, Any]:
        return decode_robot_settings_eye_color(self._pull_robot_settings(ip, guid))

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

    def play_audio(
        self,
        ip: str,
        guid: str,
        pcm: bytes,
        *,
        sample_rate: int = 16000,
        volume: int = 100,
        pace: bool = True,
    ) -> None:
        if not pcm:
            raise GrpcAdapterError("audio is empty")
        if not 8000 <= sample_rate <= 16025:
            raise GrpcAdapterError("sample rate must be between 8000 and 16025 Hz")
        if not 0 <= volume <= 100:
            raise GrpcAdapterError("volume must be between 0 and 100")
        duration = len(pcm) / 2 / sample_rate
        timeout = max(self._timeout, duration + 15.0)

        def action(channel: Any, metadata: tuple[tuple[str, str], ...]) -> None:
            stream_stream = channel.stream_stream(
                PLAYBACK_METHOD,
                request_serializer=lambda data: data,
                response_deserializer=lambda data: data,
            )
            requests = encode_audio_stream_requests(
                pcm,
                sample_rate=sample_rate,
                volume=volume,
                pace=pace,
            )
            responses = stream_stream(
                requests,
                timeout=timeout,
                metadata=metadata,
            )
            for raw in responses:
                _check_playback_response(bytes(raw))

        self._with_channel(ip, guid, action)

    def capture_photo(
        self,
        ip: str,
        guid: str,
        *,
        high_resolution: bool = True,
    ) -> tuple[bytes, int]:
        raw = self._with_channel(
            ip,
            guid,
            lambda channel, metadata: self._unary(
                channel,
                CAPTURE_IMAGE_METHOD,
                encode_capture_image_request(high_resolution),
                metadata,
                timeout=max(self._timeout, 20.0),
            ),
        )
        return decode_capture_image_response(bytes(raw))

    def stream_audio_feed(
        self,
        ip: str,
        guid: str,
        *,
        timeout: float | None = None,
    ) -> Iterator[bytes]:
        if not ip:
            raise GrpcAdapterError("robot ip is empty")
        if not guid:
            raise GrpcAdapterError("robot guid is empty")
        channel = self._get_channel(ip, guid)
        metadata = (("authorization", f"Bearer {guid}"),)
        try:
            call = channel.unary_stream(
                AUDIO_FEED_METHOD,
                request_serializer=lambda data: data,
                response_deserializer=lambda data: data,
            )
            responses = call(
                b"",
                timeout=timeout,
                metadata=metadata,
            )
            for raw in responses:
                samples = decode_audio_feed_response(bytes(raw))
                if samples:
                    yield samples
        except grpc.RpcError as exc:
            raise GrpcAdapterError(_rpc_error_message(exc)) from exc
        except (OSError, ValueError) as exc:
            raise GrpcAdapterError(f"robot audio feed failed: {exc}") from exc
