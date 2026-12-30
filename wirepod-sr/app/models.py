from __future__ import annotations

import logging
import shutil
import threading
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .catalog import ALL_MODELS, ModelSpec

logger = logging.getLogger(__name__)


class ModelError(Exception):
    pass


@dataclass(frozen=True)
class ModelStatus:
    model: str
    engine: str
    status: str
    detail: str = ""
    path: str = ""

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "engine": self.engine,
            "status": self.status,
        }
        if self.detail:
            payload["detail"] = self.detail
        if self.path:
            payload["path"] = self.path
        return payload


WhisperDownloader = Callable[[ModelSpec, Path], None]


def _default_whisper_downloader(spec: ModelSpec, destination: Path) -> None:
    from faster_whisper import download_model

    download_model(spec.id, output_dir=str(destination))


class ModelStore:
    def __init__(
        self,
        root: Path,
        catalog: dict[str, ModelSpec] | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 300.0,
        whisper_downloader: WhisperDownloader | None = None,
    ) -> None:
        self._root = root
        self._catalog = catalog if catalog is not None else ALL_MODELS
        self._transport = transport
        self._timeout = timeout
        self._whisper_downloader = whisper_downloader or _default_whisper_downloader
        self._lock = threading.RLock()
        self._statuses: dict[str, ModelStatus] = {}

    def spec(self, model_id: str) -> ModelSpec:
        spec = self._catalog.get(model_id)
        if spec is None:
            raise ModelError(f"unknown model '{model_id}'")
        return spec

    def model_dir(self, model_id: str) -> Path:
        spec = self.spec(model_id)
        return self._root / spec.engine / spec.id

    def is_downloaded(self, model_id: str) -> bool:
        try:
            spec = self.spec(model_id)
            directory = self.model_dir(model_id)
        except ModelError:
            return False
        if (directory / ".ready").is_file():
            return True
        if spec.engine == "vosk":
            return (directory / "conf").is_dir() and (directory / "am").is_dir()
        return (directory / "config.json").is_file() and (directory / "model.bin").is_file()

    def status(self, model_id: str) -> ModelStatus:
        spec = self.spec(model_id)
        with self._lock:
            current = self._statuses.get(model_id)
        if self.is_downloaded(model_id):
            return ModelStatus(
                model_id, spec.engine, "downloaded", path=str(self.model_dir(model_id))
            )
        if current is not None:
            return current
        return ModelStatus(model_id, spec.engine, "not_downloaded")

    def all_statuses(self) -> list[ModelStatus]:
        return [self.status(model_id) for model_id in self._catalog]

    def start_download(self, model_id: str) -> ModelStatus:
        spec = self.spec(model_id)
        with self._lock:
            if self.is_downloaded(model_id):
                status = ModelStatus(
                    model_id, spec.engine, "downloaded", path=str(self.model_dir(model_id))
                )
                self._statuses[model_id] = status
                return status
            current = self._statuses.get(model_id)
            if current is not None and current.status == "downloading":
                return current
            status = ModelStatus(model_id, spec.engine, "downloading")
            self._statuses[model_id] = status
        thread = threading.Thread(
            target=self._run_download,
            args=(model_id,),
            name=f"sr-model-{model_id}",
            daemon=True,
        )
        thread.start()
        return status

    def _run_download(self, model_id: str) -> None:
        spec = self.spec(model_id)
        logger.info("downloading %s model %s", spec.engine, model_id)
        try:
            self._download_model(model_id)
        except Exception as exc:  # noqa: BLE001 - background download must report any failure
            logger.warning("failed to download %s model %s: %s", spec.engine, model_id, exc)
            with self._lock:
                self._statuses[model_id] = ModelStatus(
                    model_id, spec.engine, "error", detail=str(exc)
                )
            return
        logger.info("downloaded %s model %s", spec.engine, model_id)
        with self._lock:
            self._statuses[model_id] = ModelStatus(
                model_id, spec.engine, "downloaded", path=str(self.model_dir(model_id))
            )

    def _download_model(self, model_id: str) -> None:
        spec = self.spec(model_id)
        self._root.mkdir(parents=True, exist_ok=True)
        target = self.model_dir(model_id)
        temp_root = self._root / ".tmp" / f"{spec.id}-{uuid.uuid4().hex}"
        extract_dir = temp_root / "extract"
        archive_path = temp_root / "model.zip"
        try:
            temp_root.mkdir(parents=True, exist_ok=True)
            extract_dir.mkdir(parents=True, exist_ok=True)
            if spec.engine == "vosk":
                self._stream_download(spec, archive_path)
                self._safe_extract(archive_path, extract_dir)
                model_root = self._find_model_root(extract_dir)
            else:
                self._whisper_downloader(spec, extract_dir)
                model_root = self._find_whisper_root(extract_dir)
            if target.exists():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(model_root), str(target))
            (target / ".ready").write_text(spec.id, encoding="utf-8")
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    def _stream_download(self, spec: ModelSpec, destination: Path) -> None:
        urls = [url for url in (spec.mirror_url, spec.url) if url]
        if not urls:
            raise ModelError(f"no download source configured for {spec.id}")
        errors: list[str] = []
        for url in urls:
            try:
                self._stream_download_one(url, destination)
            except (httpx.HTTPError, ModelError) as exc:
                destination.unlink(missing_ok=True)
                logger.warning("failed to download %s from %s: %s", spec.id, url, exc)
                errors.append(f"{url}: {exc}")
                continue
            logger.info("downloaded %s from %s", spec.id, url)
            return
        raise ModelError("download failed: " + "; ".join(errors))

    def _stream_download_one(self, url: str, destination: Path) -> None:
        timeout = httpx.Timeout(
            connect=15.0,
            read=self._timeout,
            write=30.0,
            pool=15.0,
        )
        with (
            httpx.Client(
                timeout=timeout,
                follow_redirects=True,
                transport=self._transport,
            ) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code >= 400:
                raise ModelError(f"HTTP {response.status_code}")
            with destination.open("wb") as handle:
                for chunk in response.iter_bytes(chunk_size=65536):
                    if chunk:
                        handle.write(chunk)

    @staticmethod
    def _safe_extract(archive_path: Path, destination: Path) -> None:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                base = destination.resolve()
                for member in archive.infolist():
                    target = (destination / member.filename).resolve()
                    if base != target and base not in target.parents:
                        raise ModelError(f"unsafe path in archive: {member.filename}")
                archive.extractall(destination)
        except zipfile.BadZipFile as exc:
            raise ModelError(f"invalid model archive: {exc}") from exc

    @staticmethod
    def _find_model_root(extract_dir: Path) -> Path:
        candidates = [extract_dir]
        candidates.extend(sorted(p for p in extract_dir.rglob("*") if p.is_dir()))
        for candidate in candidates:
            if (candidate / "conf").is_dir() and (candidate / "am").is_dir():
                return candidate
        entries = list(extract_dir.iterdir())
        children = [child for child in entries if child.is_dir()]
        if len(entries) == 1 and len(children) == 1:
            return children[0]
        return extract_dir

    @staticmethod
    def _find_whisper_root(extract_dir: Path) -> Path:
        if (extract_dir / "model.bin").is_file():
            return extract_dir
        entries = list(extract_dir.iterdir())
        children = [child for child in entries if child.is_dir()]
        if len(entries) == 1 and len(children) == 1:
            return children[0]
        return extract_dir
