from __future__ import annotations

import shutil
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .voices import VOICES, VoiceSpec


class VoiceError(Exception):
    pass


@dataclass(frozen=True)
class VoiceStatus:
    voice: str
    status: str
    detail: str = ""
    path: str = ""

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"voice": self.voice, "status": self.status}
        if self.detail:
            payload["detail"] = self.detail
        if self.path:
            payload["path"] = self.path
        return payload


class VoiceStore:
    def __init__(
        self,
        root: Path,
        catalog: dict[str, VoiceSpec] | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 300.0,
    ) -> None:
        self._root = root
        self._catalog = catalog if catalog is not None else VOICES
        self._transport = transport
        self._timeout = timeout
        self._lock = threading.RLock()
        self._statuses: dict[str, VoiceStatus] = {}

    def spec(self, voice_id: str) -> VoiceSpec:
        spec = self._catalog.get(voice_id)
        if spec is None:
            raise VoiceError(f"unknown voice '{voice_id}'")
        return spec

    def voice_dir(self, voice_id: str) -> Path:
        self.spec(voice_id)
        return self._root / "voices" / voice_id

    def onnx_path(self, voice_id: str) -> Path:
        spec = self.spec(voice_id)
        return self.voice_dir(voice_id) / Path(spec.onnx_path).name

    def json_path(self, voice_id: str) -> Path:
        spec = self.spec(voice_id)
        return self.voice_dir(voice_id) / Path(spec.json_path).name

    def is_downloaded(self, voice_id: str) -> bool:
        try:
            return self.onnx_path(voice_id).is_file() and self.json_path(voice_id).is_file()
        except VoiceError:
            return False

    def status(self, voice_id: str) -> VoiceStatus:
        self.spec(voice_id)
        with self._lock:
            current = self._statuses.get(voice_id)
        if self.is_downloaded(voice_id):
            return VoiceStatus(
                voice_id, "downloaded", path=str(self.voice_dir(voice_id))
            )
        if current is not None:
            return current
        return VoiceStatus(voice_id, "not_downloaded")

    def all_statuses(self) -> list[VoiceStatus]:
        return [self.status(voice_id) for voice_id in self._catalog]

    def start_download(self, voice_id: str) -> VoiceStatus:
        self.spec(voice_id)
        with self._lock:
            if self.is_downloaded(voice_id):
                status = VoiceStatus(
                    voice_id, "downloaded", path=str(self.voice_dir(voice_id))
                )
                self._statuses[voice_id] = status
                return status
            current = self._statuses.get(voice_id)
            if current is not None and current.status == "downloading":
                return current
            status = VoiceStatus(voice_id, "downloading")
            self._statuses[voice_id] = status
        thread = threading.Thread(
            target=self._run_download,
            args=(voice_id,),
            name=f"tts-voice-{voice_id}",
            daemon=True,
        )
        thread.start()
        return status

    def _run_download(self, voice_id: str) -> None:
        try:
            self._download_voice(voice_id)
        except Exception as exc:  # noqa: BLE001 - background download must report any failure
            with self._lock:
                self._statuses[voice_id] = VoiceStatus(
                    voice_id, "error", detail=str(exc)
                )
            return
        with self._lock:
            self._statuses[voice_id] = VoiceStatus(
                voice_id, "downloaded", path=str(self.voice_dir(voice_id))
            )

    def _download_voice(self, voice_id: str) -> None:
        spec = self.spec(voice_id)
        self._root.mkdir(parents=True, exist_ok=True)
        target = self.voice_dir(voice_id)
        temp_root = self._root / ".tmp" / f"{voice_id}-{uuid.uuid4().hex}"
        try:
            temp_root.mkdir(parents=True, exist_ok=True)
            onnx_tmp = temp_root / Path(spec.onnx_path).name
            json_tmp = temp_root / Path(spec.json_path).name
            self._stream_download(spec.onnx_url, onnx_tmp)
            self._stream_download(spec.json_url, json_tmp)
            if onnx_tmp.stat().st_size == 0 or json_tmp.stat().st_size == 0:
                raise VoiceError("downloaded voice files are empty")
            tmp_target = temp_root / "final"
            tmp_target.mkdir(parents=True, exist_ok=True)
            shutil.move(str(onnx_tmp), str(tmp_target / onnx_tmp.name))
            shutil.move(str(json_tmp), str(tmp_target / json_tmp.name))
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(tmp_target), str(target))
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    def _stream_download(self, url: str, destination: Path) -> None:
        timeout = httpx.Timeout(
            connect=15.0,
            read=self._timeout,
            write=30.0,
            pool=15.0,
        )
        try:
            with httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                transport=self._transport,
            ) as client:
                with client.stream("GET", url) as response:
                    if response.status_code >= 400:
                        raise VoiceError(
                            f"download failed with HTTP {response.status_code}"
                        )
                    with destination.open("wb") as handle:
                        for chunk in response.iter_bytes(chunk_size=65536):
                            if chunk:
                                handle.write(chunk)
        except httpx.HTTPError as exc:
            raise VoiceError(f"download failed: {exc}") from exc
