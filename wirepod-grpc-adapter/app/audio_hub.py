from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Iterator

logger = logging.getLogger(__name__)

FeedOpener = Callable[[str, str], Iterator[bytes]]


class AudioHub:
    """Fan-out one robot AudioFeed stream to multiple HTTP subscribers."""

    def __init__(self, opener: FeedOpener, *, queue_size: int = 128) -> None:
        self._opener = opener
        self._queue_size = max(1, queue_size)
        self._lock = threading.Lock()
        self._workers: dict[
            tuple[str, str],
            tuple[
                threading.Thread,
                set[queue.Queue[bytes | None]],
                threading.Event,
            ],
        ] = {}

    def subscribe(self, ip: str, guid: str) -> Iterator[bytes]:
        key = (ip, guid)
        subscriber: queue.Queue[bytes | None] = queue.Queue(maxsize=self._queue_size)
        with self._lock:
            entry = self._workers.get(key)
            if entry is None or not entry[0].is_alive():
                subscribers: set[queue.Queue[bytes | None]] = {subscriber}
                stop_event = threading.Event()
                thread = threading.Thread(
                    target=self._worker,
                    args=(key, subscribers, stop_event),
                    name=f"audio-hub-{ip}",
                    daemon=True,
                )
                self._workers[key] = (thread, subscribers, stop_event)
                thread.start()
            else:
                entry[1].add(subscriber)
        return self._iterate(key, subscriber)

    def _iterate(
        self,
        key: tuple[str, str],
        subscriber: queue.Queue[bytes | None],
    ) -> Iterator[bytes]:
        try:
            while True:
                try:
                    chunk = subscriber.get(timeout=1.0)
                except queue.Empty:
                    with self._lock:
                        current = self._workers.get(key)
                        alive = current is not None and current[0].is_alive()
                    if not alive:
                        return
                    continue
                if chunk is None:
                    return
                yield chunk
        finally:
            with self._lock:
                current = self._workers.get(key)
                if current is not None:
                    current[1].discard(subscriber)
                    if not current[1]:
                        current[2].set()
                        self._workers.pop(key, None)

    def _worker(
        self,
        key: tuple[str, str],
        subscribers: set[queue.Queue[bytes | None]],
        stop_event: threading.Event,
    ) -> None:
        ip, guid = key
        try:
            for chunk in self._opener(ip, guid):
                if stop_event.is_set():
                    return
                if not chunk:
                    continue
                with self._lock:
                    targets = list(subscribers)
                for target in targets:
                    try:
                        target.put_nowait(chunk)
                    except queue.Full:
                        # Slow consumer: drop a chunk instead of blocking the robot stream.
                        pass
        except Exception as exc:  # noqa: BLE001 - hub must notify subscribers and stop
            logger.warning("audio feed hub for %s stopped: %s", ip, exc)
        finally:
            with self._lock:
                targets = list(subscribers)
                for target in targets:
                    try:
                        target.put_nowait(None)
                    except queue.Full:
                        pass
                current = self._workers.get(key)
                if current is not None and current[0] is threading.current_thread():
                    self._workers.pop(key, None)

    def active_workers(self) -> int:
        with self._lock:
            return len(self._workers)
