import errno
import json
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import pytest

from edge_runtime.db import HEAD, LEGACY, LedgerError, connect, initialize, revision, upgrade
from edge_runtime.paths import Layout
from support import (NOW, PAYLOAD, SCOPE, admit, child, child_preamble, cli_env, fail_at,
                     initialize_runtime, rows, run, uid)

MEDIA = b"synthetic-media-0123456789"


def prep(root):
    with run(root) as rt:
        admit(rt)


def abort_file(root, phase):
    child(root, child_preamble() + f"""
with run(root, fault=fail_at({phase!r})) as rt:
    file_id=rt.files.stage(uid(1), PAYLOAD, {MEDIA!r})
    rt.files.publish(file_id)
""")


def verify_one(rt):
    record = rows(rt, "file_record")[0]
    assert record["state"] == "available"
    assert record["published_at"] and record["verified_metadata"]
    fact, = rows(rt, "capture")
    assert fact["file_id"] == record["file_id"]
    events = rows(rt, "outbox")
    assert [r["sequence"] for r in events] == [1, 2]
    assert fact["event_id"] == events[1]["event_id"]
    assert rows(rt, "assignment")[0]["next_sequence"] == 3
    with rt.files.reference(record["file_id"]) as handle:
        assert handle.read() == MEDIA
    return fact["event_id"]


def test_T11_partial_staging_bytes(root):
    prep(root)
    abort_file(root, "file_during_write")
    with run(root) as rt:
        record = rows(rt, "file_record")[0]
        assert record["state"] == "staging_intent"
        assert rt.files.reference(record["file_id"]) is None
        assert not rows(rt, "capture") and len(rows(rt, "outbox")) == 1
        path, = (root / "files/staging").iterdir()
        assert path.read_bytes() == MEDIA[:len(MEDIA) // 2]
        assert rt.diagnostics()["recovery"][0]["reason"] == "file_unverified"


def test_T12_rename_before_database_commit(root):
    prep(root)
    abort_file(root, "file_pre_published")
    with run(root) as rt:
        event = verify_one(rt)
    with run(root) as rt:
        assert verify_one(rt) == event


@pytest.mark.parametrize("corrupt", [False, True])
def test_T13_post_commit_exit(root, corrupt):
    prep(root)
    abort_file(root, "file_after_available")
    target, = (root / "files/objects").iterdir()
    if corrupt:
        target.write_bytes(b"x" * len(MEDIA))
    with run(root) as rt:
        if corrupt:
            row, = rows(rt, "file_record")
            assert not rt.files.reference(row["file_id"])
            assert rows(rt, "capture") and rt.diagnostics()["recovery"]
            assert target.read_bytes() == b"x" * len(MEDIA)
        else:
            verify_one(rt)


@contextmanager
def service(root, scope=SCOPE):
    server = subprocess.Popen([sys.executable, "-m", "edge_runtime.cli", "serve", "--port", "0"],
                              env=cli_env(root, scope), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        line = server.stdout.readline()
        assert line, server.stderr.read()
        details = json.loads(line)
        assert details["host"] == "127.0.0.1"
        url = f"http://127.0.0.1:{details['port']}"
        opener = build_opener(ProxyHandler({}))
        def request(path):
            try:
                with opener.open(url + path, timeout=2) as response:
                    return response.status, json.load(response)
            except HTTPError as exc:
                return exc.code, json.load(exc)
        yield server, request
    finally:
        if server.poll() is None:
            server.terminate()
        server.communicate(timeout=6)


def ready(request, state):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        code, body = request("/readyz")
        if body["state"] == state:
            return code, body
        time.sleep(0.04)
    raise AssertionError(body)


def test_T20_offline_loopback_and_invalid_volume(root):
    prep(root)
    with service(root) as (_, probe):
        assert probe("/healthz") == (200, {"alive": True})
        code, body = ready(probe, "ready")
        assert code == 200 and body["sync"] == "paused" and body["pending"] == 1
        assert str(root) not in json.dumps(body) and "envelope" not in json.dumps(body)
    (root / "files/objects").rename(root / "files/removed")
    with service(root) as (_, probe):
        # Directory absence is surfaced at the readiness boundary.
        code, state = ready(probe, "not_ready")
        assert code == 503 and not state["ready"]
        assert probe("/healthz")[0] == 200
    (root / "files/removed").rename(root / "files/objects")
    with run(root) as rt:
        assert len(rows(rt, "outbox")) == 1


def test_T23_single_runtime_process(root):
    with service(root) as (_, first):
        assert ready(first, "ready")[0] == 200
        with service(root) as (_, second):
            assert ready(second, "not_ready")[0] == 503


def test_T24_init_upgrade_share_lock(root):
    with service(root) as (_, first):
        assert ready(first, "ready")[0] == 200
        for command in ("init", "upgrade"):
            p = subprocess.run([sys.executable, "-m", "edge_runtime.cli", command], env=cli_env(root),
                               capture_output=True, timeout=8)
            assert p.returncode == 1
    with Layout(root):
        with service(root) as (_, second):
            assert ready(second, "not_ready")[0] == 503


def test_T25_sigkill_releases_lock(root):
    with service(root) as (proc, check):
        assert ready(check, "ready")[0] == 200
        proc.kill()
        assert proc.wait(timeout=5) < 0
    assert (root / "runtime.lock").is_file()
    with service(root) as (_, check):
        assert ready(check, "ready")[0] == 200


def test_T36_enospc_staging_final_and_db(root, monkeypatch):
    with run(root, fault=fail_at("file_during_write", OSError(errno.ENOSPC, "full"))) as rt:
        admit(rt, 3)
        with pytest.raises(OSError, match="full"):
            rt.files.stage(uid(1), PAYLOAD, MEDIA)
        assert rows(rt, "file_record")[0]["state"] == "staging_intent"
        assert rt.diagnostics()["recovery"][0]["reason"] == "file_staging_failed"
        rt.files.fault = lambda _: None
        second = rt.files.stage(uid(2), PAYLOAD, MEDIA)
        third = rt.files.stage(uid(3), PAYLOAD, MEDIA)
        def no_space(*_):
            raise OSError(errno.ENOSPC, "final_full")
        with monkeypatch.context() as patch:
            patch.setattr("edge_runtime.files.publish_noreplace", no_space)
            with pytest.raises(OSError, match="final_full"):
                rt.files.publish(second)
        assert (root / "files/staging" / (second + ".media")).read_bytes() == MEDIA
        def db_full(_):
            error = sqlite3.OperationalError("full")
            error.sqlite_errorcode = sqlite3.SQLITE_FULL
            raise error
        rt.db.fault = db_full
        with pytest.raises(sqlite3.OperationalError, match="full"):
            rt.files.publish(third)
        assert not rt.diagnostics()["ready"]
        assert (root / "files/objects" / (third + ".media")).read_bytes() == MEDIA
        assert not rows(rt, "capture") and len(rows(rt, "outbox")) == 3
    with run(root) as rt:
        assert rows(rt, "capture")[0]["file_id"] == third
        assert next(r for r in rows(rt, "file_record") if r["file_id"] == third)["state"] == "available"
        assert {r["subject"] for r in rows(rt, "recovery")} == {uid(1), uid(2)}


@pytest.mark.parametrize("fault", ["file_final_fsync", "file_staging_dir_fsync", "file_objects_dir_fsync", "stage_fsync"])
def test_T37_fsync_faults(root, fault):
    with run(root, fault=fail_at(fault, OSError(errno.EIO, "fsync_failed"))) as rt:
        admit(rt)
        with pytest.raises(OSError, match="fsync_failed"):
            ident = rt.files.stage(uid(1), PAYLOAD, MEDIA)
            rt.files.publish(ident)
        row, = rows(rt, "file_record")
        assert row["state"] in ("staging_intent", "staged_verified")
        assert not rt.files.reference(row["file_id"])
        assert not rows(rt, "capture") and len(rows(rt, "outbox")) == 1
        assert rt.diagnostics()["ready"] and rt.diagnostics()["recovery"]
    with run(root) as rt:
        assert not rows(rt, "capture")


def test_T38_cross_device_never_copies(root, monkeypatch):
    def cross_device(*_):
        raise OSError(errno.EXDEV, "cross_device")
    monkeypatch.setattr("edge_runtime.files.publish_noreplace", cross_device)
    with run(root) as rt:
        admit(rt)
        ident = rt.files.stage(uid(1), PAYLOAD, MEDIA)
        with pytest.raises(OSError, match="cross_device"):
            rt.files.publish(ident)
        assert (root / "files/staging" / (ident + ".media")).read_bytes() == MEDIA
        assert not list((root / "files/objects").iterdir())
        assert not rows(rt, "capture")


@pytest.mark.parametrize("kind", ["staging_symlink", "final_symlink", "hardlink", "existing_final", "root_replacement"])
def test_T39_path_boundaries(root, tmp_path, kind):
    outsider = tmp_path / "external-source"
    outsider.write_bytes(MEDIA)
    with run(root) as rt:
        admit(rt)
        for name in ("../external-source", str(outsider)):
            with pytest.raises(ValueError):
                rt.layout.open_file("staging", name)
        ident = rt.files.stage(uid(1), PAYLOAD, MEDIA)
        filename = ident + ".media"
        staging = root / "files/staging" / filename
        final = root / "files/objects" / filename
        if kind == "staging_symlink":
            staging.unlink()
            staging.symlink_to(outsider)
        elif kind == "final_symlink":
            final.symlink_to(outsider)
        elif kind == "hardlink":
            staging.unlink()
            os.link(outsider, staging)
        elif kind == "existing_final":
            final.write_bytes(b"keep")
        else:
            root.rename(root.with_name("moved"))
            root.mkdir(mode=0o700)
        with pytest.raises((OSError, LedgerError, ValueError)):
            rt.files.publish(ident)
        assert outsider.read_bytes() == MEDIA
        if kind == "root_replacement":
            root.rmdir()
            root.with_name("moved").rename(root)
            assert not rt.diagnostics()["ready"]
            with pytest.raises(LedgerError, match="active_ledger_invalid"):
                rows(rt, "capture")
        else:
            assert not rows(rt, "capture")
        if kind == "existing_final":
            assert final.read_bytes() == b"keep"
    if kind == "root_replacement":
        with closing(connect(root / "db/edge-runtime.sqlite3", read_only=True)) as conn:
            assert conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 0


@pytest.mark.parametrize("mode", ["missing", "corrupt"])
def test_T40_unavailable_and_orphan(root, mode):
    with run(root) as rt:
        admit(rt)
        ident = rt.files.stage(uid(1), PAYLOAD, MEDIA)
        rt.files.publish(ident)
    final = root / "files/objects" / (ident + ".media")
    orphan = root / "files/objects" / "unregistered-file"
    orphan.write_bytes(b"orphan")
    if mode == "missing":
        final.rename(final.with_suffix(".saved"))
    else:
        final.write_bytes(b"corrupt")
    with run(root) as rt:
        assert not rt.files.reference(ident)
        assert rt.diagnostics()["recovery"] and rows(rt, "capture")
        assert orphan.read_bytes() == b"orphan"
        assert (not final.exists() if mode == "missing" else final.read_bytes() == b"corrupt")


def prepare_legacy_ledger(root):
    with run(root) as rt:
        admit(rt)
        rt.capture(uid(1), PAYLOAD)
        facts = {table: rows(rt, table) for table in ("task", "assignment", "inbox", "outbox", "capture")}
        applied = rt.position()["applied"]

    legacy_root = initialize_runtime(root.with_name("legacy-ledger"), target=LEGACY)
    with closing(connect(legacy_root / "db/edge-runtime.sqlite3")) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for table, records in facts.items():
            for record in records:
                columns = ", ".join(record)
                values = ", ".join("?" for _ in record)
                conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({values})", tuple(record.values()))
        conn.execute("UPDATE cursor SET applied=?, caught_up=1 WHERE singleton=1", (applied,))
        identity = [dict(row) for row in conn.execute("SELECT * FROM identity")]
    return legacy_root, {"identity": identity, **facts}


@pytest.mark.parametrize("point", ["migration_before_ddl", "migration_during_ddl", "migration_pre_revision", "migration_validate"])
def test_T41_migration_failures_preserve_active(root, point):
    root, before = prepare_legacy_ledger(root)
    child(root, child_preamble() + f"""
from edge_runtime.db import upgrade
upgrade(root, SCOPE, fault=fail_at({point!r}))
""")
    path = root / "db/edge-runtime.sqlite3"
    with closing(connect(path, read_only=True)) as c:
        assert revision(c) == LEGACY
        assert before == {table: [dict(r) for r in c.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                          for table in before}
    assert list(path.parent.glob("snapshot-*.sqlite3"))
    upgrade(root, SCOPE)
    with run(root) as rt:
        assert before == {table: rows(rt, table) for table in before}


@pytest.mark.parametrize("point", ["migration_pre_replace", "migration_post_replace"])
def test_T42_manifest_crash_windows(root, point):
    root, before = prepare_legacy_ledger(root)
    child(root, child_preamble() + f"""
from edge_runtime.db import upgrade
upgrade(root, SCOPE, fault=fail_at({point!r}))
""")
    path = root / "db/upgrade-manifest.json"
    assert json.loads(path.read_text())["state"] == "prepared"
    if point == "migration_pre_replace":
        with pytest.raises(LedgerError, match="upgrade_recovery_required"), run(root):
            pass
        assert list(path.parent.glob("candidate-*.sqlite3"))
        upgrade(root, SCOPE, retry_prepared=True)
    with run(root) as rt:
        assert json.loads(path.read_text())["state"] == "activated"
        assert rows(rt, "alembic_version")[0]["version_num"] == HEAD
        assert before == {table: rows(rt, table) for table in before}
        assert list(path.parent.glob("snapshot-*.sqlite3"))


def test_T43_scan_tiers(root, record_property):
    with run(root) as rt:
        admit(rt, 2)
        first = rt.files.stage(uid(1), PAYLOAD, MEDIA)
        rt.files.publish(first)
        rt.files.stage(uid(2), PAYLOAD, MEDIA)
    (root / "files/objects" / "orphan").write_bytes(b"unchanged")
    started = time.perf_counter()
    with run(root) as rt:
        duration = time.perf_counter() - started
        metrics = rt.files.stats
        assert metrics["metadata"] == 1 and metrics["files"] == 2 and metrics["orphans"] == 1
        assert metrics["bytes"] == 2 * len(MEDIA) and rt.diagnostics()["ready"]
        detailed = rt.files.scan(False, exhaustive=True)
        assert detailed["hashed"] == 2 and detailed["metadata"] == 0
        for name, value in {**metrics, "full_hash_seconds": detailed["hash_seconds"], "readiness_seconds": duration}.items():
            record_property(name, value)


@pytest.mark.parametrize("phase,state", [
    ("file_pre_rename", "staged_verified"),
    ("file_pre_published", "staged_verified"),
    ("file_after_published", "published"),
    ("file_after_available", "available"),
])
def test_T46_all_commit_windows(root, phase, state):
    prep(root)
    abort_file(root, phase)
    with closing(connect(root / "db/edge-runtime.sqlite3", read_only=True)) as conn:
        row = conn.execute("SELECT * FROM file_record").fetchone()
        assert row["state"] == state
        old = conn.execute("SELECT event_id FROM capture").fetchone()
        assert bool(old) == (state == "available")
        assert conn.execute("SELECT count(*) FROM outbox").fetchone()[0] == (2 if old else 1)
        assert bool(row["published_at"]) == (state in ("published", "available"))
    with run(root) as rt:
        event = verify_one(rt)
        assert old is None or event == old[0]
    with run(root) as rt:
        assert event == verify_one(rt)
