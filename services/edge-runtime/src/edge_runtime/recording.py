import errno
import hashlib
import json
import os
import random
import selectors
import signal
import socket
import stat
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from queue import SimpleQueue
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from .protocol import uuid_value


SEGMENT_SECONDS = 10
MAX_SEGMENT_BYTES = 16 * 1024 * 1024
DEFAULT_MAX_PENDING_SEGMENTS = 3
DEFAULT_MAX_SCRATCH_BYTES = 64 * 1024 * 1024
FIRST_FRAME_SECONDS = 10
STREAM_IDLE_SECONDS = 5
EXIT_GRACE_SECONDS = 2
STABLE_STREAM_SECONDS = 30
RETRY_BASE_SECONDS = (1, 2, 4, 8, 16, 30)
RETRYABLE_REASONS = {"recording_first_frame_timeout", "recording_stream_timeout", "recording_source_unavailable",
                     "recording_source_eof"}


class RecordingError(Exception):
    pass


def _segment_name(index):
    return f"segment-{index:06d}.mp4"


def _capture_id(assignment_id, segment_id):
    return str(uuid5(NAMESPACE_URL, f"urn:zhiyong:edge:recording:{assignment_id}:{segment_id}"))


def _snapshot(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _check_unchanged(path, fd, before):
    current = os.fstat(fd)
    if current.st_size > MAX_SEGMENT_BYTES:
        raise RecordingError("segment_too_large")
    try:
        named = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        raise RecordingError("segment_changed") from None
    if _snapshot(current) != _snapshot(before) or _snapshot(named) != _snapshot(before):
        raise RecordingError("segment_changed")


def read_sealed_segment(path):
    """Return the evidence and immutable bytes of a muxer-announced segment."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise RecordingError("unsafe_segment") from None

    try:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_uid != os.geteuid() or before.st_mode & 0o077):
            raise RecordingError("unsafe_segment")
        if before.st_size > MAX_SEGMENT_BYTES:
            raise RecordingError("segment_too_large")

        with os.fdopen(fd, "rb", buffering=0, closefd=False) as media:
            content = media.read(before.st_size)
            extra = media.read(1)
        _check_unchanged(path, fd, before)
        if len(content) != before.st_size or extra:
            raise RecordingError("segment_changed")

        source = f"/proc/self/fd/{fd}"
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-f", "mov", "-show_entries",
                 "stream=codec_type,avg_frame_rate:format=duration", "-of", "json", source],
                capture_output=True, pass_fds=(fd,), start_new_session=True, timeout=60, check=True,
            )
            metadata = json.loads(probe.stdout)
            stream, = metadata["streams"]
            duration = Fraction(metadata["format"]["duration"])
            frame_rate = Fraction(stream["avg_frame_rate"])
            if stream["codec_type"] != "video" or duration <= 0 or frame_rate <= 0:
                raise ValueError("invalid_video_stream")
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-abort_on", "empty_output",
                 "-f", "mov", "-err_detect", "explode", "-i", source, "-map", "0:v:0", "-f", "null", "-"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(fd,), start_new_session=True, timeout=60, check=True,
            )
        except (subprocess.SubprocessError, ValueError, KeyError, ZeroDivisionError):
            raise RecordingError("segment_invalid_mp4") from None

        _check_unchanged(path, fd, before)
    finally:
        os.close(fd)

    evidence = {"name": path.name, "duration_seconds": float(duration), "frame_rate": str(frame_rate),
                "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    return evidence, content


def _scratch_usage(directory):
    count = total = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name.startswith("segment-") and entry.name.endswith(".mp4"):
                count += 1
                total += entry.stat(follow_symlinks=False).st_size
    return count, total


def _scratch_limit(directory, handed_off, max_pending, max_bytes):
    count, total = _scratch_usage(directory)
    if total >= max_bytes:
        return "recording_scratch_limit"
    if count - handed_off > max_pending:
        return "recording_pending_limit"


def _source_key(url):
    if url.scheme == "rtsp":
        stream = url.path or "/"
        port = url.port or 554
    else:
        stream = parse_qs(url.query).get("streamid", [""])[0]
        port = url.port
    endpoint = json.dumps([url.scheme, url.hostname.rstrip("."), port, stream])
    return hashlib.sha256(endpoint.encode()).hexdigest()


@contextmanager
def _claim_source(digest):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as claim:
        try:
            claim.bind(f"\0zhiyong-edge-record-{os.geteuid()}-{digest}")
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                raise RecordingError("recording_source_in_use") from None
            raise
        yield claim.fileno()


class _Watchdog:
    def __init__(self, clock):
        self.clock = clock
        self.started = clock()
        self.last_progress = None
        self.stable_since = None
        self.stable = False
        self.high_water = {b"frame": 0, b"out_time_us": 0}
        self.sample = {}
        self.kill_at = None
        self.reason = None
        self.input_failure = None
        self.source_eof = False

    def progress(self, line):
        # FFmpeg shares stderr between structured progress and error diagnostics.
        # Classify known failures without retaining or logging FFmpeg's text.
        message = line.lower()
        context, _, diagnostic = message.partition(b"] ")
        if not context.startswith(b"[") or b" @ " not in context:
            diagnostic = message
        if context.startswith(b"[in#0/") and diagnostic == b"[verbose] eof while reading input":
            self.source_eof = True
        error_log = diagnostic.startswith((b"[error] ", b"[fatal] "))
        if error_log and any(hint in message for hint in (
            b"no space left on device", b"disk quota exceeded", b"read-only file system",
        )):
            self.input_failure = "recording_storage_failed"
        elif error_log and self.input_failure != "recording_storage_failed":
            if b"401 unauthorized" in message or b"403 forbidden" in message:
                self.input_failure = "recording_source_rejected"
            elif self.input_failure != "recording_source_rejected" and (
                any(hint in message for hint in (
                    b"connection refused", b"connection timed out", b"connection reset by peer", b"network is unreachable",
                    b"no route to host", b"404 not found", b"503 service unavailable", b"error during demuxing: input/output error",
                )) or (message.startswith(b"[srt @") and b"failed: input/output error" in message)
            ):
                self.input_failure = "recording_source_unavailable"

        key, _, value = line.partition(b"=")
        value = value.strip()
        if key in self.high_water and value.isdigit():
            self.sample[key] = int(value)
        if key == b"progress" and value in (b"continue", b"end"):
            if any(number > self.high_water[counter] for counter, number in self.sample.items()):
                now = self.clock()
                if self.last_progress is None or now - self.last_progress >= STREAM_IDLE_SECONDS:
                    self.stable_since = now
                self.last_progress = now
                self.stable |= now - self.stable_since >= STABLE_STREAM_SECONDS
                for counter, number in self.sample.items():
                    self.high_water[counter] = max(self.high_water[counter], number)
            self.sample.clear()

    def check(self, process, stopping, budget_reason):
        now = self.clock()
        if budget_reason and self.kill_at != float("inf"):
            self.reason = self.reason or budget_reason
            self.kill_at = float("inf")
            process.kill()
        elif self.kill_at is not None:
            if now >= self.kill_at:
                self.kill_at = float("inf")
                process.kill()
        else:
            if not stopping and self.last_progress is None and now - self.started >= FIRST_FRAME_SECONDS:
                self.reason = "recording_first_frame_timeout"
            if not stopping and self.last_progress is not None and now - self.last_progress >= STREAM_IDLE_SECONDS:
                self.reason = "recording_stream_timeout"
            if stopping or self.reason:
                self.kill_at = now + EXIT_GRACE_SECONDS
                process.terminate()


def _supervise(process, watchdog, is_stopping, budget, notices):
    """Drain both FFmpeg pipes and supervise its lifetime independently of handoff."""
    try:
        with selectors.DefaultSelector() as selector:
            for pipe, output in ((process.stdout, notices.put), (process.stderr, watchdog.progress)):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ, output)
            partial = {process.stdout: b"", process.stderr: b""}
            while selector.get_map() or process.poll() is None:
                for key, _ in selector.select(0.1):
                    chunk = os.read(key.fd, 4096)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        if key.fileobj is process.stdout and partial[key.fileobj] and not watchdog.reason:
                            raise RecordingError("invalid_segment_notice")
                        continue
                    lines = (partial[key.fileobj] + chunk).split(b"\n")
                    partial[key.fileobj] = lines.pop()
                    for line in lines:
                        if key.fileobj is process.stderr or watchdog.reason is None:
                            key.data(line)
                if process.poll() is None:
                    try:
                        reason = budget()
                    except OSError:
                        reason = "recording_scratch_check_failed"
                    watchdog.check(process, is_stopping(), reason)
        return process.wait(), watchdog.reason
    except BaseException:
        process.kill()
        process.wait()
        raise
    finally:
        notices.put(None)


def _record_attempt(command, directory, claim, watchdog, cancelled, report, accept, max_pending, max_bytes):
    if cancelled():
        return
    notices = SimpleQueue()
    handed_off = 0
    attempt_id = UUID(directory.name.removeprefix("recording-"))

    def budget():
        return _scratch_limit(directory, handed_off, max_pending, max_bytes)

    with ThreadPoolExecutor(max_workers=1) as worker:
        with subprocess.Popen(command, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              pass_fds=(claim,), start_new_session=True, umask=0o077) as process:
            result = None
            try:
                result = worker.submit(_supervise, process, watchdog, cancelled, budget, notices)
                report({"event": "recording_started", "directory": str(directory), "recorder_pid": process.pid})
                for line in iter(notices.get, None):
                    if cancelled() == "recording_assignment_ineligible":
                        continue
                    name = _segment_name(handed_off)
                    if line != name.encode("ascii"):
                        raise RecordingError("invalid_segment_notice")
                    segment, content = read_sealed_segment(directory / name)
                    segment["segment_id"] = str(uuid5(attempt_id, name))
                    if cancelled() == "recording_assignment_ineligible":
                        del content
                        continue
                    publication = accept(segment, content) if accept is not None else None
                    del content
                    report({"event": "segment_sealed", **segment, **(publication or {})})
                    handed_off += 1
                code, reason = result.result()
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
                if result is not None:
                    # The supervisor owns the pipe readers until it drains them.
                    result.exception()
    unfinished = directory / _segment_name(handed_off)
    unfinished_info = unfinished.stat() if unfinished.exists() else None
    if code == -signal.SIGXFSZ or (code and unfinished_info and unfinished_info.st_size >= MAX_SEGMENT_BYTES):
        raise RecordingError("segment_too_large")
    if watchdog.input_failure in {"recording_storage_failed", "recording_source_rejected"}:
        raise RecordingError(watchdog.input_failure)
    if reason:
        raise RecordingError(reason)
    if code and watchdog.input_failure:
        raise RecordingError(watchdog.input_failure)
    if unfinished_info:
        raise RecordingError("segment_unsealed")
    if code and not cancelled():
        raise RecordingError("recording_process_failed")
    if reason := budget():
        raise RecordingError(reason)
    if watchdog.source_eof and not cancelled():
        raise RecordingError("recording_source_eof")


def _wait_retry(delay, cancelled, clock, sleep):
    deadline = clock() + delay
    while not cancelled():
        remaining = deadline - clock()
        if remaining <= 0:
            return
        sleep(min(0.1, remaining))


def record_segments(source, scratch_dir, duration, report, *, accept=None, eligible=None, reconnect=False,
                    max_pending=DEFAULT_MAX_PENDING_SEGMENTS, max_scratch_bytes=DEFAULT_MAX_SCRATCH_BYTES,
                    clock=time.monotonic, sleep=time.sleep, rng=None):
    """Record and hand off verified segments, with an optional reconnect loop for one source."""
    url = urlsplit(source)
    if url.scheme not in {"rtsp", "srt"} or not url.hostname:
        raise RecordingError("invalid_recording_source")
    if duration is not None and duration <= 0:
        raise RecordingError("invalid_recording_duration")
    if max_pending <= 0 or max_scratch_bytes <= 0:
        raise RecordingError("invalid_recording_budget")

    parent = Path(scratch_dir).resolve(strict=True)
    parent_info = parent.stat()
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.geteuid() or parent_info.st_mode & 0o022:
        raise RecordingError("unsafe_recording_directory")
    transport = ["-rtsp_transport", "tcp"] if url.scheme == "rtsp" else []
    command = [
        "prlimit", f"--fsize={MAX_SEGMENT_BYTES}:{MAX_SEGMENT_BYTES}", "--core=0:0", "--",
        # The Debian FFmpeg demuxer reports upstream EOF at verbose level, even when it exits 0.
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "level+verbose", "-nostats",
        "-stats_period", "1", "-progress", "pipe:2",
        "-xerror", *transport, "-i", source, "-map", "0:v:0", "-c:v", "copy",
    ]
    segment_options = ["-f", "segment", "-segment_format", "mp4", "-segment_time", str(SEGMENT_SECONDS),
                       "-reset_timestamps", "1", "-segment_list_type", "flat", "-segment_list", "pipe:1", "segment-%06d.mp4"]

    source_key = _source_key(url)
    random_source = rng if rng is not None else random.Random()
    remaining_us = duration * 1_000_000 if duration is not None else None
    remaining_bytes = max_scratch_bytes
    attempt = retries = 0
    stopping = False
    eligibility_lost = False
    eligibility_gate = Lock()

    def stop(*_):
        nonlocal stopping
        stopping = True

    def cancelled():
        nonlocal eligibility_lost
        if eligible is not None:
            with eligibility_gate:
                eligibility_lost = eligibility_lost or not eligible()
                if eligibility_lost:
                    return "recording_assignment_ineligible"
        if stopping:
            return "recording_operator_stop"

    def emit(event):
        report({**event, "protocol": url.scheme, "source_ref": source_key[:12], "attempt": attempt})

    handlers = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        with _claim_source(source_key) as claim:
            while not cancelled():
                attempt += 1
                directory = parent / f"recording-{uuid4()}"
                directory.mkdir(mode=0o700)
                watchdog = _Watchdog(clock)
                limit = ["-t", f"{remaining_us}us"] if remaining_us is not None else []
                try:
                    _record_attempt([*command, *limit, *segment_options], directory, claim, watchdog,
                                    cancelled, emit, accept, max_pending, remaining_bytes)
                except RecordingError as error:
                    reason = str(error)
                    if cancelled() == "recording_assignment_ineligible" or (
                        stopping and reason in RETRYABLE_REASONS | {"segment_unsealed"}
                    ):
                        break
                    if not reconnect or reason not in RETRYABLE_REASONS:
                        raise
                else:
                    break

                remaining_bytes -= _scratch_usage(directory)[1]
                if not any(directory.iterdir()):
                    directory.rmdir()
                if remaining_bytes <= 0:
                    raise RecordingError("recording_scratch_limit")
                if remaining_us is not None:
                    remaining_us -= watchdog.high_water[b"out_time_us"]
                    if remaining_us <= 0:
                        break
                if watchdog.stable:
                    retries = 0
                    emit({"event": "recording_backoff_reset", "stable_seconds": STABLE_STREAM_SECONDS})
                base = RETRY_BASE_SECONDS[min(retries, len(RETRY_BASE_SECONDS) - 1)]
                delay = random_source.uniform(base / 2, base)
                if cancelled():
                    break
                emit({"event": "recording_retry_wait", "reason": reason, "base_seconds": base, "delay_seconds": delay})
                retries += 1
                _wait_retry(delay, cancelled, clock, sleep)
            if stop_reason := cancelled():
                emit({"event": "recording_stopped", "reason": stop_reason})
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def record_assignment(runtime, source, scratch_dir, duration, report, *, assignment_id, run_id, device_id, **options):
    """Publish verified camera segments through the Runtime that owns the data lock."""
    assignment_id, run_id, device_id = (uuid_value(value) for value in (assignment_id, run_id, device_id))

    def eligible():
        return runtime.recording_allowed(assignment_id, run_id)

    def publish(segment, content):
        segment_id = uuid_value(segment["segment_id"])
        payload = {"capture_id": _capture_id(assignment_id, segment_id), "device_id": device_id}
        file_id = runtime.files.stage(assignment_id, payload, content, recording_run_id=run_id,
                                      recording_segment_id=segment_id)
        fact = runtime.files.publish(file_id) if file_id is not None else None
        if fact is None:
            raise RecordingError("recording_publish_refused" if eligible() else "recording_assignment_ineligible")
        event_id, sequence = fact
        return {"file_id": file_id, "capture_id": payload["capture_id"], "event_id": event_id, "sequence": sequence}

    if not eligible():
        raise RecordingError("recording_assignment_ineligible")
    record_segments(source, scratch_dir, duration, report, accept=publish, eligible=eligible, **options)


def replay_assignment_segment(runtime, assignment_id, segment_id, path):
    """Verify a previously reserved segment and return its existing publication identity."""
    assignment_id, segment_id = (uuid_value(value) for value in (assignment_id, segment_id))
    capture_id = _capture_id(assignment_id, segment_id)
    evidence = read_sealed_segment(Path(path))[0]
    file_id, (event_id, sequence) = runtime.files.replay_recording(assignment_id, capture_id, segment_id, evidence)
    return {"event": "segment_replayed", "segment_id": segment_id, "capture_id": capture_id, "file_id": file_id,
            "event_id": event_id, "sequence": sequence, "sha256": evidence["sha256"], "bytes": evidence["bytes"]}
