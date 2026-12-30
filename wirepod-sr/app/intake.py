from __future__ import annotations

import queue
import threading
from collections.abc import Iterator
from typing import Any

from .vad import VadCollector


class QueuedReader:
    """File-like reader that blocks until more streamed bytes arrive."""

    def __init__(self) -> None:
        self._chunks: queue.Queue[bytes | None] = queue.Queue()
        self._buffer = bytearray()
        self._eof = False
        self._stopped = False

    def push(self, chunk: bytes) -> None:
        if chunk and not self._stopped:
            self._chunks.put(bytes(chunk))

    def finish(self) -> None:
        if not self._stopped:
            self._chunks.put(None)

    def stop(self) -> None:
        self._stopped = True
        self._chunks.put(None)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        if self._stopped and not self._buffer:
            return b""
        while not self._buffer and not self._eof:
            item = self._chunks.get()
            if self._stopped:
                return b""
            if item is None:
                self._eof = True
                break
            self._buffer.extend(item)
        if not self._buffer:
            return b""
        if size is None or size < 0:
            data = bytes(self._buffer)
            self._buffer.clear()
            return data
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        return data


def iter_ogg_opus_pcm(reader: Any, *, sample_rate: int = 16000) -> Iterator[bytes]:
    """Decode an Ogg/Opus stream into mono s16le PCM at ``sample_rate``."""
    import av  # imported lazily so unit tests do not need PyAV

    container = av.open(reader, format="ogg")
    try:
        if not container.streams.audio:
            raise RuntimeError("ogg stream has no audio track")
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                yield resampled.to_ndarray().tobytes()
        for resampled in resampler.resample(None):
            yield resampled.to_ndarray().tobytes()
    finally:
        container.close()


def _iter_queued(chunks: queue.Queue[bytes | None]) -> Iterator[bytes]:
    while True:
        item = chunks.get()
        if item is None:
            return
        yield item


def collect_intent_audio(
    chunks: queue.Queue[bytes | None],
    encoding: str,
    collector: VadCollector,
) -> bytes | None:
    """Collect one utterance from a queued audio stream.

    Returns ``None`` when no speech was detected, otherwise 16 kHz mono PCM16.
    """
    normalized = encoding.strip().lower()
    if normalized == "opus":
        reader = QueuedReader()

        def pump() -> None:
            try:
                for chunk in _iter_queued(chunks):
                    reader.push(chunk)
            finally:
                reader.finish()

        threading.Thread(target=pump, name="sr-opus-feed", daemon=True).start()
        iterator = iter_ogg_opus_pcm(reader)
        try:
            for pcm in iterator:
                if collector.accept(pcm):
                    break
        finally:
            iterator.close()
            reader.stop()
    elif normalized == "pcm":
        for chunk in _iter_queued(chunks):
            if collector.accept(chunk):
                break
    else:
        raise ValueError(f"unsupported audio encoding '{encoding}'")

    if not collector.had_speech:
        return None
    return collector.audio_bytes()
