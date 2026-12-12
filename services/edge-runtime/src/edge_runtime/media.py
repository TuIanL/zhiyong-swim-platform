import json
import math
import os
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from typing import BinaryIO

from .files import FileIntegrityError
from .protocol import ContractError, capture_payload, parse, utc_value, uuid_value
from .recording import MAX_SEGMENT_BYTES, _snapshot


_RECORDINGS = """
WITH recordings AS (
    SELECT f.file_id, f.assignment_id, f.capture_id, c.payload, f.occurred_at,
           f.expected_size AS expected_size_bytes, f.expected_hash AS expected_sha256,
           CASE WHEN length(f.occurred_at) = 20
                THEN substr(f.occurred_at, 1, 19) || '.000000Z'
                ELSE f.occurred_at END AS sort_time
    FROM file_record AS f JOIN capture AS c
      ON c.file_id = f.file_id AND c.assignment_id = f.assignment_id AND c.capture_id = f.capture_id
    WHERE f.state = 'available'
      AND json_type(f.payload, '$.recording_run_id') = 'text'
      AND coalesce(json_extract(f.payload, '$.recording_denied'), 0) = 0
      AND NOT EXISTS (
          SELECT 1 FROM recovery AS r
          WHERE r.scope = 'assignment' AND r.subject = f.assignment_id AND r.resolved IS NULL
      )
)
SELECT * FROM recordings
"""


class RecordingQueryError(ValueError):
    pass


def _item(row):
    item = dict(row)
    item["device_id"] = capture_payload(parse(item.pop("payload")))["device_id"]
    del item["sort_time"]
    del item["assignment_id"]
    return item


def list_recordings(runtime, *, limit=20, cursor=None):
    """Read a page of eligible recording facts from the active Runtime."""
    runtime._ready()
    if type(limit) is not int or not 1 <= limit <= 50:
        raise RecordingQueryError("invalid_recording_limit")

    query = _RECORDINGS
    params = ()
    if cursor is not None:
        if not isinstance(cursor, str) or len(cursor) != 64:
            raise RecordingQueryError("invalid_recording_cursor")
        sort_time, _, file_id = cursor.partition("|")
        if len(sort_time) != 27 or sort_time[19] != "." or not sort_time.endswith("Z"):
            raise RecordingQueryError("invalid_recording_cursor")
        try:
            utc_value(sort_time)
            uuid_value(file_id)
        except ContractError:
            raise RecordingQueryError("invalid_recording_cursor") from None
        query += " WHERE (sort_time, file_id) < (?, ?)"
        params = (sort_time, file_id)

    with runtime.db.read() as conn:
        rows = conn.execute(query + " ORDER BY sort_time DESC, file_id DESC LIMIT ?", (*params, limit + 1)).fetchall()
    page = rows[:limit]
    next_cursor = f"{page[-1]['sort_time']}|{page[-1]['file_id']}" if len(rows) > limit else None
    return {"items": [_item(row) for row in page], "next_cursor": next_cursor}


def _recording_row(runtime, file_id):
    runtime._ready()
    with runtime.db.read() as conn:
        return conn.execute(_RECORDINGS + " WHERE file_id = ?", (uuid_value(file_id),)).fetchone()


def get_recording(runtime, file_id):
    """Read one eligible recording by its file identity."""
    row = _recording_row(runtime, file_id)
    return _item(row) if row is not None else None


def open_recording(runtime, file_id):
    """Open a catalogued recording through FileStore's bounded reference."""
    if get_recording(runtime, file_id) is None:
        return None
    return runtime.files.reference(file_id, max_bytes=MAX_SEGMENT_BYTES)


class RecordingProbeTimeout(Exception):
    pass


def _duration_seconds(fd):
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-f", "mov", "-protocol_whitelist", "file", "-enable_drefs", "0",
             "-select_streams", "v:0", "-show_entries", "format=duration:stream=codec_type", "-of", "json",
             f"/proc/self/fd/{fd}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            pass_fds=(fd,), timeout=5, check=True,
        )
        metadata = json.loads(probe.stdout)
        stream, = metadata["streams"]
        duration = float(metadata["format"]["duration"])
        if stream["codec_type"] != "video" or not math.isfinite(duration) or duration <= 0:
            raise ValueError
        return duration
    except subprocess.TimeoutExpired:
        raise RecordingProbeTimeout from None
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError, OverflowError):
        raise FileIntegrityError("invalid_recording_mp4") from None


@dataclass(frozen=True)
class CheckedRecording:
    handle: BinaryIO
    size_bytes: int
    sha256: str
    expected_size_bytes: int
    expected_sha256: str
    snapshot: tuple[int, ...]

    def ensure_unchanged(self):
        if _snapshot(os.fstat(self.handle.fileno())) != self.snapshot:
            raise FileIntegrityError("file_changed")

    def read(self, count):
        try:
            chunk = self.handle.read(count)
            self.ensure_unchanged()
        except OSError:
            raise FileIntegrityError("file_read_failed") from None
        if not chunk:
            raise FileIntegrityError("file_size_mismatch")
        return chunk


@contextmanager
def checked_recording(runtime, file_id):
    """Check the ledger and hold one file reference through its entire use."""
    row = _recording_row(runtime, file_id)
    if row is None:
        yield None
        return
    handle = runtime.files.reference(file_id, max_bytes=MAX_SEGMENT_BYTES, report_integrity=True)
    if handle is None:
        yield None
        return

    try:
        with handle:
            fd = handle.fileno()
            before = os.fstat(fd)
            size = before.st_size
            if size > MAX_SEGMENT_BYTES:
                raise FileIntegrityError("file_size_limit")
            if size != row["expected_size_bytes"]:
                raise FileIntegrityError("file_size_mismatch")
            if size == 0:
                raise FileIntegrityError("invalid_recording_mp4")
            try:
                digest = runtime.files._digest(fd, size)
            except OSError:
                runtime.files._problem(row["assignment_id"], "file_unavailable")
                raise
            if digest != row["expected_sha256"]:
                raise FileIntegrityError("file_digest_mismatch")
            recording = CheckedRecording(handle, size, digest, row["expected_size_bytes"],
                                         row["expected_sha256"], _snapshot(before))
            recording.ensure_unchanged()
            handle.seek(0)
            runtime._ready()
            yield recording
    except FileIntegrityError:
        runtime.files._problem(row["assignment_id"], "file_unavailable")
        raise


def verify_recording(runtime, file_id):
    """Measure a published recording through a single, bounded file reference."""
    with checked_recording(runtime, file_id) as recording:
        if recording is None:
            return None
        duration = _duration_seconds(recording.handle.fileno())
        recording.ensure_unchanged()
        runtime._ready()
        return {"file_id": file_id, "duration_seconds": duration, "size_bytes": recording.size_bytes,
                "sha256": recording.sha256, "expected_size_bytes": recording.expected_size_bytes,
                "expected_sha256": recording.expected_sha256}
