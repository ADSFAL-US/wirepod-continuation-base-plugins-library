from __future__ import annotations

import base64
import logging
import queue
import threading
from collections.abc import Callable, Iterator

logger = logging.getLogger(__name__)

MIC_HELPER_SCRIPT = r'''
import errno
import os
import signal
import time
import urllib2

PATH = "/data/data/com.anki.victor/cache/speechRecognizerRaw.pcm"
PID_PATH = "/data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid"
OLD_PID_PATH = "/data/data/com.anki.victor/cache/micstream.pid"
CLIP_DIR = "/data/data/com.anki.victor/cache/micdata/debugCapture"
BASE = "http://127.0.0.1:8889/consolevarset?key=SaveRawMicInput&value="
MAX_BYTES = 4 * 1024 * 1024
CHUNK = 4096
SLEEP = 0.015


def write_pid():
    try:
        with open(PID_PATH, "w") as pid_file:
            pid_file.write(str(os.getpid()))
    except Exception:
        pass


def remove_pid():
    try:
        os.unlink(PID_PATH)
    except Exception:
        pass


def kill_previous(path):
    try:
        with open(path, "r") as pid_file:
            old_pid = int(pid_file.read().strip())
        if old_pid > 1 and old_pid != os.getpid():
            os.kill(old_pid, signal.SIGTERM)
    except Exception:
        pass


def set_capture(enabled):
    try:
        urllib2.urlopen(BASE + ("true" if enabled else "false"), timeout=3).read()
    except Exception:
        pass


def clean_clips():
    try:
        names = os.listdir(CLIP_DIR)
    except Exception:
        return
    for name in names:
        if not name.startswith("miccapture_"):
            continue
        folder = os.path.join(CLIP_DIR, name)
        try:
            for filename in os.listdir(folder):
                try:
                    os.unlink(os.path.join(folder, filename))
                except Exception:
                    pass
            os.rmdir(folder)
        except Exception:
            pass


def write_out(data):
    offset = 0
    size = len(data)
    while offset < size:
        chunk = data[offset:offset + 4096]
        try:
            written = os.write(1, chunk)
        except OSError as exc:
            if exc.errno == errno.EPIPE:
                return False
            return False
        except Exception:
            return False
        if not written or written < 0:
            return False
        offset += written
    return True


def wait_file():
    while True:
        try:
            return open(PATH, "rb")
        except IOError:
            time.sleep(0.02)


def read_available(f):
    while True:
        data = f.read(CHUNK)
        if not data:
            return
        if not write_out(data):
            return


def start_capture():
    set_capture(False)
    time.sleep(0.05)
    try:
        os.unlink(PATH)
    except OSError:
        pass
    set_capture(True)
    return wait_file()


def rotate(f):
    read_available(f)
    set_capture(False)
    time.sleep(0.06)
    read_available(f)
    try:
        f.close()
    except Exception:
        pass
    try:
        os.unlink(PATH)
    except OSError:
        pass
    set_capture(True)
    return wait_file()


def bye(signum, frame):
    set_capture(False)
    remove_pid()
    os._exit(0)


def main():
    kill_previous(PID_PATH)
    kill_previous(OLD_PID_PATH)
    time.sleep(0.1)
    write_pid()
    clean_clips()
    f = start_capture()
    try:
        while True:
            data = f.read(CHUNK)
            if data:
                if not write_out(data):
                    return
                continue
            try:
                size = os.fstat(f.fileno()).st_size
            except OSError:
                size = 0
            if size >= MAX_BYTES:
                f = rotate(f)
                continue
            time.sleep(SLEEP)
    finally:
        try:
            f.close()
        except Exception:
            pass
        set_capture(False)
        remove_pid()


try:
    signal.signal(signal.SIGHUP, bye)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
except Exception:
    pass

try:
    main()
except Exception:
    try:
        set_capture(False)
    except Exception:
        pass
    remove_pid()
'''

MIC_CLEANUP_COMMAND = (
    "if [ -f /data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid ]; then "
    "kill $(cat /data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid) "
    "2>/dev/null; fi; "
    "if [ -f /data/data/com.anki.victor/cache/micstream.pid ]; then "
    "kill $(cat /data/data/com.anki.victor/cache/micstream.pid) "
    "2>/dev/null; fi; "
    "sleep 0.1; "
    "curl -sS --max-time 5 "
    "'http://127.0.0.1:8889/consolevarset?key=SaveRawMicInput&value=false' "
    ">/dev/null 2>&1; "
    "rm -f /data/data/com.anki.victor/cache/speechRecognizerRaw.pcm "
    "/data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid "
    "/data/data/com.anki.victor/cache/micstream.pid; "
    "rm -rf /data/data/com.anki.victor/cache/micdata/debugCapture/miccapture_*"
)

StreamOpener = Callable[[], Iterator[bytes]]
CleanupCallback = Callable[[], None]


def build_mic_stream_command() -> str:
    encoded = base64.b64encode(MIC_HELPER_SCRIPT.encode("utf-8")).decode("ascii")
    return f"echo {encoded} | base64 -d | python"


class MicStreamHub:
    """Share one robot-side microphone stream between HTTP subscribers."""

    def __init__(self, *, queue_size: int = 256) -> None:
        self._queue_size = max(1, queue_size)
        self._lock = threading.Lock()
        self._workers: dict[
            tuple[str, ...],
            tuple[
                threading.Thread,
                set[queue.Queue[bytes | None]],
                threading.Event,
                CleanupCallback | None,
            ],
        ] = {}

    def subscribe(
        self,
        key: tuple[str, ...],
        opener: StreamOpener,
        cleanup: CleanupCallback | None = None,
    ) -> Iterator[bytes]:
        subscriber: queue.Queue[bytes | None] = queue.Queue(maxsize=self._queue_size)
        with self._lock:
            entry = self._workers.get(key)
            if entry is None or not entry[0].is_alive():
                subscribers: set[queue.Queue[bytes | None]] = {subscriber}
                stop_event = threading.Event()
                thread = threading.Thread(
                    target=self._worker,
                    args=(key, opener, cleanup, subscribers, stop_event),
                    name=f"mic-stream-{key[0]}",
                    daemon=True,
                )
                self._workers[key] = (thread, subscribers, stop_event, cleanup)
                thread.start()
            else:
                entry[1].add(subscriber)
        return self._iterate(key, subscriber)

    def _iterate(
        self,
        key: tuple[str, ...],
        subscriber: queue.Queue[bytes | None],
    ) -> Iterator[bytes]:
        to_join: threading.Thread | None = None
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
                if current is not None and subscriber in current[1]:
                    current[1].discard(subscriber)
                    if not current[1]:
                        current[2].set()
                        self._workers.pop(key, None)
                        to_join = current[0]
            if to_join is not None and to_join is not threading.current_thread():
                to_join.join(timeout=5.0)

    def _worker(
        self,
        key: tuple[str, ...],
        opener: StreamOpener,
        cleanup: CleanupCallback | None,
        subscribers: set[queue.Queue[bytes | None]],
        stop_event: threading.Event,
    ) -> None:
        stream: Iterator[bytes] | None = None
        try:
            stream = opener()
            for chunk in stream:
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
                        pass
        except Exception as exc:  # noqa: BLE001 - stream errors stop the shared worker
            logger.warning("microphone stream for %s stopped: %s", key[0], exc)
        finally:
            if stream is not None:
                close = getattr(stream, "close", None)
                if close is not None:
                    try:
                        close()
                    except Exception as exc:  # noqa: BLE001 - close errors must not mask cleanup
                        logger.debug("stream close for %s failed: %s", key[0], exc)
            if cleanup is not None:
                try:
                    cleanup()
                except Exception as exc:  # noqa: BLE001 - cleanup must not hide stream end
                    logger.warning(
                        "microphone stream cleanup for %s failed: %s", key[0], exc
                    )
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
