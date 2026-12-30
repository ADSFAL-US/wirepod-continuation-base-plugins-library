from __future__ import annotations

import base64
import binascii
import hashlib
import re
from pathlib import Path
from typing import Any

import httpx

PORCUPINE_MODEL_PATH = (
    "/data/data/com.anki.victor/persistent/picovoice/custom_1-5-0.ppn"
)
PORCUPINE_SENSITIVITY_PATH = (
    "/data/data/com.anki.victor/persistent/picovoice/sensitivity"
)
PORCUPINE_SENSITIVITY2_PATH = (
    "/data/data/com.anki.victor/persistent/picovoice/sensitivity2"
)
PORCUPINE_DIR = "/data/data/com.anki.victor/persistent/picovoice"
MAX_MODEL_BYTES = 64 * 1024
MIN_MODEL_BYTES = 16


class PorcupineError(Exception):
    pass


def normalize_wake_phrase(phrase: str) -> str:
    return " ".join(phrase.strip().lower().split())


def model_cache_path(cache_root: Path, phrase: str) -> Path:
    normalized = normalize_wake_phrase(phrase)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    return cache_root / "porcupine" / f"{digest}.ppn"


def read_cached_model(path: Path) -> bytes | None:
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < MIN_MODEL_BYTES or len(data) > MAX_MODEL_BYTES:
        return None
    return data


def write_cached_model(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def generate_model(
    keyword: str,
    optimizer_url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 90.0,
) -> bytes:
    keyword = normalize_wake_phrase(keyword)
    if not keyword:
        raise PorcupineError("wake phrase is empty")
    if not optimizer_url:
        raise PorcupineError("Porcupine optimizer URL is not configured")
    try:
        with httpx.Client(transport=transport, timeout=timeout) as client:
            response = client.post(optimizer_url, json={"keyword": keyword})
    except httpx.HTTPError as exc:
        raise PorcupineError(f"cannot reach Porcupine optimizer: {exc}") from exc
    if response.status_code >= 400:
        detail = _error_detail(response)
        lower = detail.lower()
        if "pronunciation" in lower or "could not find" in lower:
            raise PorcupineError(
                "legacy Porcupine 1.5 optimizer only supports English "
                f"pronunciations; phrase {keyword!r} was rejected: {detail}"
            )
        raise PorcupineError(
            f"Porcupine optimizer returned HTTP {response.status_code}: {detail}"
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise PorcupineError("Porcupine optimizer returned invalid JSON") from exc
    encoded = payload.get("file") if isinstance(payload, dict) else None
    if not isinstance(encoded, str) or not encoded:
        raise PorcupineError("Porcupine optimizer response has no model data")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PorcupineError("Porcupine optimizer returned invalid base64") from exc
    if len(data) < MIN_MODEL_BYTES or len(data) > MAX_MODEL_BYTES:
        raise PorcupineError(
            f"Porcupine optimizer returned unexpected model size: {len(data)}"
        )
    return data


def _error_detail(response: httpx.Response) -> str:
    try:
        payload: Any = response.json()
    except ValueError:
        return response.text.strip()[:300] or response.reason_phrase
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()[:300]
    return response.text.strip()[:300] or response.reason_phrase


def model_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def format_sensitivity(value: float) -> str:
    return f"{max(0.0, min(float(value), 1.0)):.2f}"


def parse_sensitivity(raw: str) -> float | None:
    try:
        return float(raw.strip())
    except (TypeError, ValueError):
        return None


def sensitivity_matches(raw: str, expected: float) -> bool:
    value = parse_sensitivity(raw)
    return value is not None and abs(value - expected) < 1e-6


def parse_robot_state(stdout: str) -> tuple[str, str, str]:
    model_hash = ""
    sensitivity = ""
    sensitivity2 = ""
    for line in stdout.splitlines():
        stripped = line.strip()
        match = re.match(r"^([0-9a-fA-F]{64})\b", stripped)
        if match and not model_hash:
            model_hash = match.group(1).lower()
            continue
        if stripped.startswith("s1="):
            sensitivity = stripped[3:].strip()
        elif stripped.startswith("s2="):
            sensitivity2 = stripped[3:].strip()
    return model_hash, sensitivity, sensitivity2
