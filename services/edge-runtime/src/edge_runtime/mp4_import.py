"""Import an operator-selected composite MP4 into the isolated Edge ledger."""

import json
import math
import os
import re
import stat
import subprocess
from pathlib import Path
from tempfile import TemporaryFile

from .db import LedgerError
from .protocol import uuid_value


# An explicit ceiling for the local trial, derived from the current Cloud
# object ceiling. This is separate from the recording and playback limits.
MAX_TRIAL_BYTES = 2 * 1024 * 1024 * 1024


def _probe_mp4(fd):
    with TemporaryFile() as output, TemporaryFile() as diagnostics:
        try:
            subprocess.run(
                ["prlimit", "--fsize=65536:65536", "--core=0:0", "--", "ffprobe",
                 "-v", "error", "-f", "mov", "-protocol_whitelist", "file",
                 "-enable_drefs", "0", "-max_alloc", "67108864", "-select_streams", "v:0",
                 "-count_packets", "-show_entries",
                 "stream=codec_type,nb_read_packets:format=duration:format_tags=major_brand,compatible_brands",
                 "-of", "json", f"/proc/self/fd/{fd}"],
                stdin=subprocess.DEVNULL, stdout=output, stderr=diagnostics,
                pass_fds=(fd,), timeout=60, check=True,
            )
            if diagnostics.tell():
                raise ValueError("probe reported corrupted input")
            output.seek(0)
            result = json.load(output)
            stream, = result["streams"]
            container = result["format"]
            tags = container["tags"]
            compatible = tags.get("compatible_brands", "")
            brands = [tags.get("major_brand", ""), *(compatible[i:i + 4] for i in range(0, len(compatible), 4))]
            mp4 = any(re.fullmatch(r"isom|iso[2-9]|mp4[12]|avc1|hvc1|dash", brand) for brand in brands)
            duration = float(container["duration"])
            if (not mp4 or stream["codec_type"] != "video" or int(stream["nb_read_packets"]) <= 0
                    or not math.isfinite(duration) or duration <= 0):
                raise ValueError("not a supported MP4 video")
            return duration
        except subprocess.TimeoutExpired:
            raise LedgerError("import_probe_timeout") from None
        except (subprocess.CalledProcessError, ValueError, KeyError, TypeError, OverflowError):
            raise LedgerError("import_invalid_mp4") from None


def _snapshot(fd):
    info = os.fstat(fd)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def import_mp4(runtime, path, *, assignment_id, run_id, device_id, capture_id, max_bytes):
    runtime._ready()
    assignment_id, run_id, device_id, capture_id = map(uuid_value, (assignment_id, run_id, device_id, capture_id))
    if not 1 <= max_bytes <= MAX_TRIAL_BYTES:
        raise LedgerError("invalid_import_size_limit")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise LedgerError("import_source_unavailable") from None
    try:
        info = os.fstat(fd)
        location = Path(os.readlink(f"/proc/self/fd/{fd}"))
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or location.is_relative_to(runtime.layout.root):
            raise LedgerError("unsafe_import_source")
        size = info.st_size
        if not 0 < size <= max_bytes:
            raise LedgerError("import_size_limit")
        before = _snapshot(fd)
        duration = _probe_mp4(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        sha256 = runtime.files._digest(fd, size)
        with os.fdopen(fd, "rb", buffering=0, closefd=False) as source:
            if source.read(1) or _snapshot(fd) != before:
                raise LedgerError("import_source_changed")
            source.seek(0)
            file_id = runtime.files.stage_stream(
                assignment_id, {"capture_id": capture_id, "device_id": device_id}, source,
                size=size, sha256=sha256, run_id=run_id,
            )
    finally:
        os.close(fd)
    fact = runtime.files.publish(file_id) if file_id else None
    if fact is None:
        raise LedgerError("import_publish_refused")
    event_id, sequence = fact
    return {"file_id": file_id, "capture_id": capture_id, "event_id": event_id, "sequence": sequence,
            "size_bytes": size, "sha256": sha256, "duration_seconds": duration}
