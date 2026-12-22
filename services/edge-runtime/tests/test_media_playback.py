import errno
import os
import socket
import sqlite3
import struct
import subprocess
import time
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from pathlib import Path

import pytest

from support import run, service_process
from test_media_http import AUTH, DIRECTORY, TOKEN_ENV, probe_ready, request
from test_media_verification import check_ledger, local_media, publish_bytes
from test_recording import sealed_mp4


def resource(file_id):
    return f"{DIRECTORY}/{file_id}/content"


def test_media_playback_returns_full_mp4_and_decodes_over_http(root, sealed_mp4, local_media):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        assert request(port, resource(file_id))[0] == 401
        status, headers, body = request(port, resource(file_id), AUTH)
        assert status == 200 and body == data
        assert headers["Content-Type"] == "video/mp4"
        assert headers["Content-Length"] == str(len(data))
        assert headers["Accept-Ranges"] == "bytes" and headers["Cache-Control"] == "no-store"
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-headers", f"Authorization: {AUTH}\r\n",
             "-i", f"http://127.0.0.1:{port}{resource(file_id)}", "-map", "0:v:0", "-f", "null", "-"],
            capture_output=True, timeout=20,
        )
        assert result.returncode == 0, result.stderr
    assert path.read_bytes() == data
    check_ledger(root, captures, envelope_ids, blocked=False)


def test_media_playback_honors_single_ranges_and_rejects_invalid_ranges(root, sealed_mp4, local_media):
    data = sealed_mp4.read_bytes()
    file_id, path, _, _ = publish_bytes(root, data)
    size = len(data)
    valid = {
        "bytes=0-0": (0, 0),
        "bytes=0003-0042": (3, 42),
        "bytes=12-": (12, size - 1),
        "bytes=-17": (size - 17, size - 1),
        f"bytes={size-1}-": (size - 1, size - 1),
        f"bytes={size-4}-" + "9" * 100: (size - 4, size - 1),
        "bytes=-" + "9" * 100: (0, size - 1),
    }
    unsatisfiable = ((f"bytes={size}-",), ("bytes=47-46",), ("bytes=-0",), ("bytes=-",),
                     ("bytes=0-1,4-5",), ("bytes=0-1", "bytes=4-5"),
                     ("bytes=" + "9" * 100 + "-",))
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        for value, (first, last) in valid.items():
            status, headers, body = request(port, resource(file_id), AUTH, ranges=(value,))
            assert status == 206
            assert headers["Content-Type"] == "video/mp4"
            assert headers["Content-Length"] == str(last - first + 1)
            assert headers["Content-Range"] == f"bytes {first}-{last}/{size}"
            assert body == data[first:last + 1]
        for ranges in unsatisfiable:
            status, headers, body = request(port, resource(file_id), AUTH, ranges=ranges)
            assert (status, body) == (416, {"error": "range_not_satisfiable"})
            assert headers["Content-Range"] == f"bytes */{size}"
        status, _, body = request(port, resource(file_id), AUTH, ranges=("items=0-1",))
        assert (status, body) == (200, data)
        status, _, body = request(port, resource(file_id), AUTH, ranges=("bytes=0-1",), if_range='"unmatched"')
        assert (status, body) == (200, data)
    assert path.read_bytes() == data


def test_media_playback_checks_digest_even_for_a_one_byte_range(root, sealed_mp4, local_media):
    data = sealed_mp4.read_bytes()
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    with service_process(root, **local_media) as (_, port):
        assert probe_ready(port, "ready")[0] == 200
        saved = path.stat()
        altered = data[:-1] + bytes([data[-1] ^ 1])
        path.write_bytes(altered)
        os.utime(path, ns=(saved.st_atime_ns, saved.st_mtime_ns))
        status, headers, body = request(port, resource(file_id), AUTH, ranges=("bytes=0-0",))
        assert (status, body) == (409, {"error": "file_digest_mismatch"})
        assert headers.get_content_type() == "application/json"
        assert request(port, resource(file_id), AUTH)[0] == 404
    assert path.read_bytes() == altered
    check_ledger(root, captures, envelope_ids, blocked=True)


def descriptor_is_open(pid, path):
    for entry in Path(f"/proc/{pid}/fd").iterdir():
        try:
            if os.readlink(entry) == str(path):
                return True
        except FileNotFoundError:
            continue
    return False


def wait_until(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def disconnect(peer):
    try:
        peer.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def ledger_clean(root):
    ledger = root / "db" / "edge-runtime.sqlite3"
    with closing(sqlite3.connect(ledger.as_uri() + "?mode=ro", uri=True)) as connection:
        return connection.execute("SELECT clean FROM runtime").fetchone()[0]


COORDINATOR_FAULT = """
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from edge_runtime.cli import main
from edge_runtime.db import LedgerError
from edge_runtime.runtime import Runtime

calls = 0

def work_once(runtime):
    global calls
    calls += 1
    mode = os.environ["TEST_COORDINATOR_FAULT"]
    if mode == "sqlite" and calls == 3:
        raise sqlite3.OperationalError("test coordinator fault")
    if mode == "value" and calls == 3:
        raise ValueError("test coordinator fault")
    if mode == "invalid" and Path(os.environ["TEST_INVALIDATE"]).exists():
        def worker_step(run_id, position, *, stop):
            assert stop and (run_id, position) == ("test-run", 7)
            os.fstat(runtime.db.fd)
            Path(os.environ["TEST_WORKER_STOPPED"]).write_text("stopped")

        runtime.worker = SimpleNamespace(step=worker_step)
        runtime.active_workers["test-assignment"] = ("test-run", 7)
        runtime.db.invalid = True
        runtime._io_failure("active_ledger_invalid")
        raise LedgerError("active_ledger_invalid")

Runtime.work_once = work_once
raise SystemExit(main())
"""


@pytest.mark.parametrize("fault", ["sqlite", "value", "none"])
def test_media_coordinator_shutdown_preserves_ledger_clean_marker(root, local_media, fault):
    extra = {**local_media["extra_env"], "TEST_COORDINATOR_FAULT": fault}
    with service_process(root, arguments=("--local-media",), extra_env=extra,
                         entrypoint=("-c", COORDINATOR_FAULT)) as (server, port):
        if fault == "none":
            assert probe_ready(port, "ready")[0] == 200
        else:
            assert probe_ready(port, "not_ready")[0] == 503
        assert ledger_clean(root) == 0
    assert server.returncode == 0
    assert ledger_clean(root) == (1 if fault == "none" else 0)


def test_media_invalid_ledger_stops_worker_before_draining_requests(root, sealed_mp4, tmp_path, local_media):
    original = sealed_mp4.read_bytes()
    padding = 15 * 1024 * 1024 - len(original)
    data = original + struct.pack(">I4s", padding, b"free") + bytes(padding - 8)
    file_id, path, _, _ = publish_bytes(root, data)
    trigger, stopped = tmp_path / "invalidate", tmp_path / "worker-stopped"
    extra = {**local_media["extra_env"], "TEST_COORDINATOR_FAULT": "invalid",
             "TEST_INVALIDATE": str(trigger), "TEST_WORKER_STOPPED": str(stopped)}
    with service_process(root, arguments=("--local-media",), extra_env=extra,
                         entrypoint=("-c", COORDINATOR_FAULT)) as (server, port):
        assert probe_ready(port, "ready")[0] == 200
        with ExitStack() as streams:
            assert open_slow_stream(streams, port, file_id, 0, AUTH) == data[:128]
            trigger.touch()
            assert probe_ready(port, "not_ready")[0] == 503
            assert wait_until(stopped.is_file)
            assert descriptor_is_open(server.pid, path)
            assert descriptor_is_open(server.pid, root / "db" / "edge-runtime.sqlite3")
            assert request(port, DIRECTORY, AUTH)[0] == 503
        assert wait_until(lambda: not descriptor_is_open(server.pid, path), timeout=6)
        assert server.poll() is None
    assert server.returncode == 0
    assert ledger_clean(root) == 0


def open_slow_stream(stack, port, file_id, start, auth):
    peer = stack.enter_context(closing(socket.socket()))
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    peer.settimeout(3)
    peer.connect(("127.0.0.1", port))
    connection = stack.enter_context(closing(HTTPConnection("127.0.0.1", port, timeout=3)))
    connection.sock = peer
    connection.request("GET", resource(file_id), headers={"Authorization": auth, "Range": f"bytes={start}-"})
    response = stack.enter_context(closing(connection.getresponse()))
    stack.callback(disconnect, peer)
    assert response.status == 206
    return response.read(128)


def test_media_playback_saturates_only_media_and_drains_threads(root, sealed_mp4, local_media):
    original = sealed_mp4.read_bytes()
    padding = 15 * 1024 * 1024 - len(original)
    data = original + struct.pack(">I4s", padding, b"free") + bytes(padding - 8)
    file_id, path, captures, envelope_ids = publish_bytes(root, data)
    token = "synthetic-media-concurrency-token-1"
    auth = f"Bearer {token}"
    media_config = {**local_media, "extra_env": {**local_media["extra_env"], TOKEN_ENV: token}}

    with service_process(root, **media_config) as (server, port):
        assert probe_ready(port, "ready")[0] == 200
        proc = Path(f"/proc/{server.pid}")

        def threads():
            return len(list((proc / "task").iterdir()))

        assert wait_until(lambda: threads() == 2)
        health_times = []
        with ExitStack() as streams:
            for start in (0, 512):
                assert open_slow_stream(streams, port, file_id, start, auth) == data[start:start + 128]
            assert threads() == 4 and descriptor_is_open(server.pid, path)
            for endpoint in ("/healthz", "/readyz") * 3:
                start = time.monotonic()
                status, _, _ = request(port, endpoint, timeout=1)
                health_times.append(time.monotonic() - start)
                assert status == 200 and health_times[-1] <= 1
            start = time.monotonic()
            status, _, body = request(port, resource(file_id), auth, ranges=("bytes=0-0",), timeout=1)
            overflow = time.monotonic() - start
            assert (status, body) == (503, {"error": "media_busy"}) and overflow <= 1
            assert request(port, DIRECTORY, auth, timeout=1)[0] == 503
            assert descriptor_is_open(server.pid, path)
        start = time.monotonic()
        # A stopped receiver can surface only when the existing 5-second write timeout expires.
        assert wait_until(lambda: threads() == 2 and not descriptor_is_open(server.pid, path), timeout=6)
        disconnect = time.monotonic() - start
        assert request(port, resource(file_id), auth, ranges=("bytes=-16",))[2] == data[-16:]

        with ExitStack() as streams:
            for offset in (0, 512):
                assert open_slow_stream(streams, port, file_id, offset, auth) == data[offset:offset + 128]
            assert threads() == 4 and descriptor_is_open(server.pid, path)
            start = time.monotonic()
            server.terminate()
            assert server.wait(timeout=8) == 0
            shutdown = time.monotonic() - start
        print(f"health_max={max(health_times):.3f}s media_busy={overflow:.3f}s "
              f"disconnect={disconnect:.3f}s shutdown={shutdown:.3f}s")

    assert not proc.exists()
    with closing(socket.socket()) as probe:
        assert probe.connect_ex(("127.0.0.1", port)) == errno.ECONNREFUSED
    assert path.read_bytes() == data
    with run(root) as runtime:
        assert runtime.diagnostics()["ready"]
    check_ledger(root, captures, envelope_ids, blocked=False)


@pytest.mark.parametrize("stop_service", [False, True], ids=["disconnect", "stop"])
def test_media_playback_releases_stream_and_runtime_resources(root, sealed_mp4, local_media, stop_service):
    original = sealed_mp4.read_bytes()
    padding = 15 * 1024 * 1024 - len(original)
    data = original + struct.pack(">I4s", padding, b"free") + bytes(padding - 8)
    file_id, path, captures, envelope_ids = publish_bytes(root, data)

    with service_process(root, **local_media) as (server, port):
        assert probe_ready(port, "ready")[0] == 200
        with closing(socket.socket()) as peer, closing(HTTPConnection("127.0.0.1", port, timeout=12)) as connection:
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            peer.settimeout(12)
            peer.connect(("127.0.0.1", port))
            connection.sock = peer
            connection.request("GET", resource(file_id), headers={"Authorization": AUTH})
            with closing(connection.getresponse()) as response:
                assert response.status == 200 and response.read(128) == data[:128]
                assert descriptor_is_open(server.pid, path)
                if stop_service:
                    server.terminate()
                    assert server.wait(timeout=9) == 0
                else:
                    peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    disconnect(peer)
        if not stop_service:
            assert probe_ready(port, "ready")[0] == 200
            assert wait_until(lambda: not descriptor_is_open(server.pid, path), timeout=6)
            assert request(port, resource(file_id), AUTH, ranges=("bytes=-16",))[2] == data[-16:]

    assert server.returncode == 0
    assert not Path(f"/proc/{server.pid}/fd").exists()
    with closing(socket.socket()) as probe:
        assert probe.connect_ex(("127.0.0.1", port)) == errno.ECONNREFUSED
    assert path.read_bytes() == data
    with run(root) as runtime:
        assert runtime.diagnostics()["ready"]
    check_ledger(root, captures, envelope_ids, blocked=False)
