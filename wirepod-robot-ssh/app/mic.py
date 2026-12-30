from __future__ import annotations

import base64
import logging
import queue
import threading
from collections.abc import Callable, Iterator

logger = logging.getLogger(__name__)

MIC_HELPER_SCRIPT = r'''
import os
import signal
import struct
import time
import urllib2

BASE = "http://127.0.0.1:8889"
CLIP_DIR = "/data/data/com.anki.victor/cache/micdata/debugCapture"
PID_PATH = "/data/data/com.anki.victor/cache/micstream.pid"
OLD_PID_PATH = "/data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid"
CLIP_MS = 1200
POLL_INTERVAL = 0.03
MIN_WAIT = 0.55
RETRY_CALL_DELAY = 0.08
CLIP_TIMEOUT = 4.0
SLEEP = 0.02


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


def http_get(path):
    try:
        return urllib2.urlopen(BASE + path, timeout=3).read()
    except Exception:
        return ""


def set_var(key, value):
    http_get("/consolevarset?key=" + key + "&value=" + str(value))


def write_out(data):
    offset = 0
    size = len(data)
    while offset < size:
        chunk = data[offset:offset + 4096]
        try:
            written = os.write(1, chunk)
        except Exception:
            return False
        if not written or written < 0:
            return False
        offset += written
    return True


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


def dir_stamp():
    try:
        st = os.stat(CLIP_DIR)
    except Exception:
        return None
    return st.st_mtime


def find_newest_wav():
    try:
        names = os.listdir(CLIP_DIR)
    except Exception:
        return None
    best = None
    for name in names:
        if not name.startswith("miccapture_"):
            continue
        path = os.path.join(CLIP_DIR, name, name + ".wav")
        try:
            st = os.stat(path)
        except Exception:
            continue
        if st.st_size < 44:
            continue
        key = (st.st_mtime, st.st_size, path)
        if best is None or key[:2] > best[:2]:
            best = key
    return best


def read_wav_pcm(path):
    try:
        wav = open(path, "rb")
    except Exception:
        return None
    try:
        head = wav.read(4096)
        if len(head) < 12 or head[0:4] != "RIFF" or head[8:12] != "WAVE":
            return None
        pos = 12
        data_offset = None
        data_size = None
        while pos + 8 <= len(head):
            chunk_id = head[pos:pos + 4]
            size = struct.unpack("<I", head[pos + 4:pos + 8])[0]
            if chunk_id == "data":
                data_offset = pos + 8
                data_size = size
                break
            pos += 8 + size + (size & 1)
        if data_offset is None or data_size is None:
            return None
        try:
            st = os.stat(path)
        except Exception:
            return None
        if st.st_size < data_offset + data_size:
            return None
        wav.seek(data_offset)
        pcm = wav.read(data_size)
        if len(pcm) != data_size:
            return None
        return pcm
    except Exception:
        return None
    finally:
        try:
            wav.close()
        except Exception:
            pass


def bye(signum, frame):
    set_var("SaveRawMicInput", "false")
    remove_pid()
    os._exit(0)


def call_record():
    http_get("/consolefunccall?func=RecordMicDataClip")


def main():
    set_var("SaveRawMicInput", "false")
    set_var("MicData_ClipRecordTime_ms", CLIP_MS)
    clean_clips()
    time.sleep(0.2)
    clean_clips()
    last_sig = None
    while True:
        stamp = dir_stamp()
        call_record()
        started = time.time()
        deadline = started + CLIP_TIMEOUT
        retried = False
        pcm = None
        sig = None
        while time.time() < deadline:
            time.sleep(POLL_INTERVAL)
            now = time.time()
            if not retried and now - started >= RETRY_CALL_DELAY:
                call_record()
                retried = True
            if now - started < MIN_WAIT:
                continue
            if dir_stamp() == stamp:
                continue
            found = find_newest_wav()
            if found is None:
                continue
            if last_sig is not None and found[:2] == last_sig[:2] and found[2] == last_sig[2]:
                continue
            candidate = read_wav_pcm(found[2])
            if candidate is None:
                continue
            sig = found
            pcm = candidate
            break
        if pcm is None:
            continue
        last_sig = sig
        if not write_out(pcm):
            return
        time.sleep(SLEEP)


try:
    signal.signal(signal.SIGHUP, bye)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
except Exception:
    pass

kill_previous(PID_PATH)
kill_previous(OLD_PID_PATH)
time.sleep(0.1)
write_pid()
try:
    main()
except Exception:
    try:
        set_var("SaveRawMicInput", "false")
    except Exception:
        pass
    remove_pid()
'''

MIC_CLEANUP_COMMAND = (
    "if [ -f /data/data/com.anki.victor/cache/micstream.pid ]; then "
    "kill $(cat /data/data/com.anki.victor/cache/micstream.pid) "
    "2>/dev/null; fi; "
    "if [ -f /data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid ]; then "
    "kill $(cat /data/data/com.anki.victor/cache/speechRecognizerRaw.pcm.pid) "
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
            logger.info("microphone stream for %s ended", key[0])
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
