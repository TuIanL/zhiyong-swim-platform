import hashlib
import os
import time
from pathlib import Path

import pytest

from support import admit, rows, run, service_process
from test_media import publish
from test_media_http import AUTH, DIRECTORY, TOKEN, TOKEN_ENV, probe_ready, request
from test_recording import sealed_mp4


@pytest.fixture
def local_media(root):
    return {"arguments": ("--local-media",), "extra_env": {TOKEN_ENV: TOKEN}}


def resource(file_id):
    return f"{DIRECTORY}/{file_id}/verification"


def publish_bytes(root, data):
    with run(root) as runtime:
        admit(runtime)
        file_id = publish(runtime, 101, data=data)
        captures = rows(runtime, "capture")
        envelope_ids = [(row["event_id"], row["sequence"], row["digest"]) for row in rows(runtime, "outbox")]
    return file_id, root / "files" / "objects" / f"{file_id}.media", captures, envelope_ids


def check_ledger(root, captures, envelope_ids, *, blocked):
    with run(root) as runtime:
        assert rows(runtime, "capture") == captures
        assert [(row["event_id"], row["sequence"], row["digest"]) for row in rows(runtime, "outbox")] == envelope_ids
        assert any(row["reason"] == "file_unavailable" for row in rows(runtime, "recovery")) == blocked


def test_media_verification_measures_published_mp4(root, sealed_mp4, local_media):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    digest = hashlib.sha256(data).hexdigest()
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        assert request(port, resource(file_id))[0] == 401
        assert request(port, resource("not-a-uuid"), AUTH)[0] == 404
        status, headers, body = request(port, resource(file_id), AUTH)
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert body == {"file_id": file_id, "duration_seconds": pytest.approx(1.0), "size_bytes": len(data),
                        "sha256": digest, "expected_size_bytes": len(data), "expected_sha256": digest}
    assert path.read_bytes() == data
    check_ledger(root, captures, envelope_ids, blocked=False)


@pytest.mark.parametrize("change, reason", [
    ("size", "file_size_mismatch"),
    ("digest", "file_digest_mismatch"),
    ("digest_preserved_mtime", "file_digest_mismatch"),
])
def test_media_verification_rejects_size_or_digest_mismatch(root, sealed_mp4, local_media, change, reason):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        before = path.stat()
        altered = data + b"x" if change == "size" else data[:-1] + bytes([data[-1] ^ 1])
        path.write_bytes(altered)
        if change == "digest_preserved_mtime":
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        status, _, body = request(port, resource(file_id), AUTH)
        assert (status, body) == (409, {"error": reason})
        assert request(port, resource(file_id), AUTH)[0] == 404
    assert path.read_bytes() == altered
    check_ledger(root, captures, envelope_ids, blocked=True)


@pytest.mark.parametrize("endpoint", ["verification", "content"])
def test_media_records_recovery_when_digest_read_fails(root, sealed_mp4, local_media, endpoint):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    entrypoint = ("-c", """
import errno
from unittest.mock import patch

from edge_runtime.cli import main
from edge_runtime.files import FileStore

digest = FileStore._digest

def fail_bounded_read(fd, size=None):
    if size is not None:
        raise OSError(errno.EIO, "synthetic recording read error")
    return digest(fd, size)

with patch.object(FileStore, "_digest", staticmethod(fail_bounded_read)):
    raise SystemExit(main())
""")
    target = f"{DIRECTORY}/{file_id}/{endpoint}"
    with service_process(root, entrypoint=entrypoint, **local_media) as (server, port):
        assert probe_ready(port, "ready")[0] == 200
        assert request(port, DIRECTORY, AUTH)[2]["items"][0]["file_id"] == file_id
        status, headers, body = request(port, target, AUTH)
        assert (status, body) == (503, {"error": "recordings_unavailable"})
        assert headers.get_content_type() == "application/json"
        assert headers["Cache-Control"] == "no-store"
        assert request(port, resource(file_id), AUTH)[0] == 404
        assert request(port, f"{DIRECTORY}/{file_id}/content", AUTH, ranges=("bytes=0-31",))[0] == 404
        assert request(port, DIRECTORY, AUTH)[2] == {"items": [], "next_cursor": None}
        assert probe_ready(port, "ready")[0] == 200
    assert server.returncode == 0
    assert path.read_bytes() == data
    check_ledger(root, captures, envelope_ids, blocked=True)


def test_media_verification_rejects_invalid_mp4_without_disclosing_probe_output(root, local_media):
    data = b"synthetic non-MP4 from an isolated ledger"
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        status, _, body = request(port, resource(file_id), AUTH)
        assert (status, body) == (409, {"error": "invalid_recording_mp4"})
        assert request(port, resource(file_id), AUTH)[0] == 404
    assert path.read_bytes() == data
    check_ledger(root, captures, envelope_ids, blocked=True)


def test_media_verification_times_out_reaps_probe_and_preserves_recording(root, tmp_path, local_media, sealed_mp4):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    probe = tmp_path / "ffprobe"
    probe_pid = tmp_path / "probe-pid"
    probe.write_text('#!/bin/sh\nprintf "%s\\n" "$$" > "$EDGE_TEST_PROBE_PID"\nexec sleep 30\n')
    probe.chmod(0o700)
    local_media["extra_env"].update(PATH=f"{tmp_path}:{os.environ['PATH']}", EDGE_TEST_PROBE_PID=str(probe_pid))
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        started = time.monotonic()
        status, _, body = request(port, resource(file_id), AUTH, timeout=12)
        elapsed = time.monotonic() - started
        assert (status, body) == (503, {"error": "recording_probe_timeout"})
        assert 4.9 <= elapsed < 12
        assert not Path("/proc", probe_pid.read_text().strip()).exists()
        assert request(port, DIRECTORY, AUTH)[2]["items"][0]["file_id"] == file_id
        assert request(port, "/healthz")[0] == 200
    assert path.read_bytes() == data
    check_ledger(root, captures, envelope_ids, blocked=False)
