import hashlib
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Event

import pytest

from edge_runtime.adapters import FakeClock, Response, WorkerCheckpoint
from edge_runtime.binding import IsolatedBindingRegistry
from edge_runtime.db import PREVIOUS, LedgerError, connect, digest, initialize, revision, upgrade
from edge_runtime.protocol import SCOPE_FIELDS, utc_value
from edge_runtime.runtime import RecoveryEvidence
from support import (NOW, PAYLOAD, SCOPE, ack_ok, admit, child, child_preamble, cli_env, command,
                     initialize_runtime, pull, raw_page, receipt, rows, run, uid)
from test_ledger import projection
from test_recovery import ready, service


MEDIA = b"remediation fixture"
DB = "db/edge-runtime.sqlite3"


@pytest.mark.parametrize("variant", ["foreign", "same_node", "missing", "before_dispatch"])
def test_REG_C1_runtime_database_replacement(root, tmp_path, variant):
    alternate = tmp_path / "alternate"
    scope = (*SCOPE[:2], uid(77)) if variant == "foreign" else SCOPE
    proof = IsolatedBindingRegistry(tmp_path / "alternate-bindings")
    proof.register_fixture(scope)
    initialize(alternate, scope, NOW, binding_registry=proof)
    with run(alternate, scope=scope) as different:
        assert different.diagnostics()["ready"]
        foreign = {**command(), **dict(zip(SCOPE_FIELDS, scope))}
        assert pull(different, [foreign], 1)
        assert different.accept(uid(1))

    def replace_db():
        (root / DB).rename(tmp_path / "saved.sqlite3")
        if variant != "missing":
            (alternate / DB).rename(root / DB)

    with run(root) as rt:
        admit(rt)
        old = rows(rt, "outbox")[0]
        calls = list(rt.cloud.calls)
        if variant == "before_dispatch":
            rt.fault = lambda name: replace_db() if name == "dispatch_before_authorization" else None
            with pytest.raises(LedgerError):
                rt.dispatch()
        else:
            replace_db()
        diag = rt.diagnostics()
        assert not diag["ready"] and diag["reason"] == "active_ledger_invalid"
        assert diag["pending"] == 0 and "pending_flows" not in diag
        assert all(value not in json.dumps(diag) for value in (scope[2], old["event_id"], str(root)))
        with pytest.raises(LedgerError):
            rt.dispatch()
        assert rt.cloud.calls == calls
    with closing(connect(tmp_path / "saved.sqlite3", read_only=True)) as conn:
        assert conn.execute("SELECT envelope FROM outbox").fetchone()[0] == old["envelope"]


@pytest.mark.parametrize("change", ["rename", "recreate"])
def test_REG_C2_marker_change_does_not_release_process_lock(root, change):
    with service(root) as (first, check):
        assert ready(check, "ready")[0] == 200
        marker = root / "runtime.lock"
        if change == "rename":
            marker.rename(marker.with_suffix(".saved"))
        else:
            marker.unlink()
            marker.touch()
        with service(root) as (_, other):
            assert ready(other, "not_ready")[0] == 503
        for action in ("init", "upgrade", "verify-files"):
            result = subprocess.run([sys.executable, "-m", "edge_runtime.cli", action],
                                    env=cli_env(root), capture_output=True, timeout=5)
            assert result.returncode == 1
        assert check("/readyz")[0] == 200
        first.kill()
        assert first.wait(timeout=5) < 0
    with service(root) as (_, other):
        assert ready(other, "ready")[0] == 200


class RecordingWorker:
    def __init__(self, failure=None):
        self.failure = failure
        self.stops = []

    def step(self, run_id, position, *, stop):
        if stop:
            self.stops.append((run_id, position))
            if self.failure == "error":
                raise OSError("worker did not stop")
            if self.failure == "wrong_run":
                return WorkerCheckpoint(uid(99), position, True)
        return WorkerCheckpoint(run_id, position if stop else position + 1, stop)


@pytest.mark.parametrize("mode", ["cancel", "hold", "both", "wrong_run", "error", "late"])
def test_REG_C3_recovery_does_not_swallow_stop(root, mode):
    worker = RecordingWorker(mode)
    with run(root, worker=worker) as rt:
        admit(rt)
        step = rt.tick_worker(uid(1))
        if mode == "late":
            assert rt.finish(uid(1), step.run_id, "failed")
        rt.diagnose("assignment", uid(1), "first_reason")
        if mode in ("hold", "both"):
            rt.hold("trusted_local_stop", "fixture")
        if mode != "hold":
            assert pull(rt, [command(2, cancel=True)], 2)
        historical = [r["envelope"] for r in rows(rt, "outbox")]
        result = rt.tick_worker(uid(1))
        assert [r["envelope"] for r in rows(rt, "outbox")][:len(historical)] == historical
        assert rows(rt, "recovery")[0]["reason"] == "first_reason"
        if mode == "late":
            assert not worker.stops and result is None
            assert rows(rt, "assignment")[0]["phase"] == "failed"
            return
        assert worker.stops == [(step.run_id, step.position)]
        stop = rows(rt, "worker_stop")[0]
        assert stop["run_id"] == step.run_id
        if mode in ("wrong_run", "error"):
            assert result is None and not stop["proved"]
            assert len(rows(rt, "outbox")) == 1 and len(rows(rt, "recovery")) == 2
        elif mode == "hold":
            assert result.stopped and stop["proved"] and len(rows(rt, "outbox")) == 1
        else:
            assert result.stopped and stop["proved"]
            assert json.loads(rows(rt, "outbox")[-1]["envelope"])["payload"] == {"outcome": "stopped_by_cancel"}
            assert rt.tick_worker(uid(1)) is None


def test_REG_C3_pending_stop_resumes_after_process_exit(root):
    child(root, child_preamble() + """
with run(root, fault=fail_at('worker_stop_before_proof_commit')) as rt:
    admit(rt)
    rt.diagnose('assignment', uid(1), 'blocked')
    assert pull(rt, [command(2, cancel=True)], 2)
    rt.tick_worker(uid(1))
""")
    with run(root) as rt:
        assert not rows(rt, "worker_stop")[0]["proved"]
        assert rt.tick_worker(uid(1)).stopped
        assert rows(rt, "worker_stop")[0]["proved"]
        saved = rows(rt, "outbox")
        assert len(saved) == 2
    with run(root) as rt:
        assert rt.tick_worker(uid(1)) is None and rows(rt, "outbox") == saved


def test_REG_W1_ack_delayed_and_overrun(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        assert pull(rt, [command()], 1)
        def delayed(req, target):
            assert target == 1
            assert pull(rt, [command(2, 2)], 2)
            rt.cloud.script["ack"].append(ack_ok)
            assert rt.ack()
            return ack_ok(req, 1)
        rt.cloud.script["ack"].append(delayed)
        assert rt.ack() and rows(rt, "command_ack")[0]["observed"] == 2
        for invalid in (1, 3, True):
            rt.cloud.script["ack"].append((200, {"acked_through": invalid}))
            assert not rt.ack()
            assert not rt.cloud.script["ack"]
            assert rows(rt, "command_ack")[0]["observed"] == 2
            clock.advance(5)
        assert not rows(rt, "outbox")
    with run(root, clock=clock) as rt:
        rt.cloud.script["ack"].append(ack_ok)
        assert rt.ack() and rt.cloud.calls[-1][2] == (2,)


def test_REG_W1_ack_current_may_exceed_old_target(root):
    with run(root) as rt:
        assert pull(rt, [command()], 1)
        def delayed(req, target):
            assert target == 1
            assert pull(rt, [command(2, 2)], 2)
            return ack_ok(req, 2)
        rt.cloud.script["ack"].append(delayed)
        assert rt.ack()
        assert rows(rt, "command_ack")[0]["attempted"] == 1
        assert rows(rt, "command_ack")[0]["observed"] == 2


def test_REG_W2_node_head_lead_and_invalid_watermark(root):
    with run(root) as rt:
        assert pull(rt, [command()], 1)
        assert rt.apply_projection(None, {"command_head": 3, "acked_through": 1}) == "applied"
        assert rt.position()["applied"] == 1 and not rt.accept(uid(1))
        assert rt.apply_projection(None, {"command_head": 2, "acked_through": 1}) == "stale"
        assert rt.apply_projection(None, {"command_head": 1, "acked_through": 2}) == "invalid"
        assert rows(rt, "sync_node")[0]["command_head"] == 3
        assert rows(rt, "command_ack")[0]["observed"] is None
        assert not rows(rt, "outbox")


def test_REG_W2_ahead_keeps_exact_pending_and_older_replays(root):
    with run(root) as rt:
        admit(rt)
        assert rt.capture(uid(1), PAYLOAD)
        old = rows(rt, "outbox")
        body = projection(1, 1, "accepted")
        assert rt.apply_projection(uid(1), {**body, "next_edge_seq": 3}) == "applied"
        assert rows(rt, "outbox") == old
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == rt.dispatch() == 1
        confirmed = rows(rt, "outbox")
        assert rt.apply_projection(uid(1), {**body, "next_edge_seq": 4, "projection_revision": 2}) == "invalid"
        assert rows(rt, "task")[0]["cloud_projection_revision"] == 1
        assert rows(rt, "outbox") == confirmed
        recovery = rows(rt, "recovery")[0]
        assert rt.resolve(recovery["recovery_id"], "operator", "verified", RecoveryEvidence.checked(recovery, "fixture"))
        assert rt.apply_projection(uid(1), body) == "duplicate"
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == rt.dispatch() == 1
        assert rows(rt, "outbox") == confirmed
        assert [x[2][0] for x in rt.cloud.calls if x[0] == "send"] == [r["envelope"] for r in old] * 2


def conflict(code, **metadata):
    return 409, {"detail": {"code": code, "message": "synthetic fixture", **metadata}}


@pytest.mark.parametrize("code", ["sequence_gap", "event_conflict", "recovery_required", "unknown"])
def test_REG_W3_structured_downlink_conflict(root, code):
    with run(root) as rt:
        rt.cloud.script["commands"].append(conflict(code))
        assert not rt.pull() and rt.position()["applied"] == 0
        reasons = [r["reason"] for r in rows(rt, "recovery")]
        if code == "sequence_gap":
            assert not reasons
            rt.clock.advance(2)
            assert pull(rt, [command()], 1)
        else:
            assert reasons == [code if code != "unknown" else "invalid_conflict_response"]


def test_REG_W3_gap_replays_original_confirmed_prefix(root):
    with run(root) as rt:
        admit(rt)
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1
        assert rt.capture(uid(1), PAYLOAD)
        original = rows(rt, "outbox")
        rt.cloud.script["send"].append(conflict("sequence_gap", expected_sequence=1))
        assert rt.dispatch() == 0
        rt.clock.advance(2)
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == rt.dispatch() == 1
        sent = [x[2][0] for x in rt.cloud.calls if x[0] == "send"]
        assert sent == [r["envelope"] for r in original] * 2
        assert not rows(rt, "recovery")


@pytest.mark.parametrize("route", ["commands", "ack", "send", "reconcile"])
def test_REG_W4_current_401_invalidation_and_restart(root, route):
    with run(root) as rt:
        admit(rt, 2, running=False)
        rt.cloud.script[route].append((401, None))
        action = {"commands": rt.pull, "ack": rt.ack, "send": rt.dispatch, "reconcile": rt.reconcile}[route]
        action()
        num = len(rt.cloud.calls)
        assert not rt.dispatch() and not rt.ack()
        assert len(rt.cloud.calls) == num
        assert not rows(rt, "hold") and all(not o["receipt"] for o in rows(rt, "outbox"))
        assert rt.claim(uid(1)) and rt.tick_worker(uid(1))
    with run(root) as rt:
        assert rt.diagnostics()["sync"] == "paused" and not rt.pull()
        rt.cloud.generation += 1
        rt.clock.advance(2)
        assert pull(rt, [], 2)
        assert rt.dispatch() == 0
        rt.cloud.script["reconcile"].append((200, {"command_head": 2, "acked_through": 0}))
        rt.reconcile()
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == 2


@pytest.mark.parametrize("status", [200, 401])
def test_REG_W4_old_generation_receipt_or_401_cannot_affect_new(root, status):
    with run(root) as rt:
        admit(rt, running=False)
        def delayed(req, raw):
            rt.cloud.generation += 1
            response = receipt(req, raw)
            return replace(response, status=status)
        rt.cloud.script["send"].append(delayed)
        assert not rt.dispatch() and rows(rt, "outbox")[0]["receipt"] is None
        assert rt.diagnostics()["sync"] == "available"
        rt.clock.advance(2)
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1


def test_REG_W5_absolute_deadline_and_restart_cooldown(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, 2, running=False)
        rt.cloud.script["send"].extend([TimeoutError(), receipt])
        assert rt.dispatch() == 1
        first = rows(rt, "outbox")[0]["envelope"]
        clock.advance(27)
        def late(req, raw):
            assert req.total_timeout == 3 and req.connect_timeout == 2
            clock.advance(4)
            return receipt(req, raw)
        rt.cloud.script["send"].append(late)
        assert rt.dispatch() == 0
        assert rows(rt, "outbox")[0]["receipt"] is None
    for elapsed in [-60, 60, 20]:
        clock.advance(elapsed)
        with run(root, clock=clock) as rt:
            assert not rt.dispatch() and not rt.cloud.calls
            assert rt.apply_projection(uid(1), projection(1, 1, "accepted")) in ("applied", "duplicate")
            assert not rt.dispatch() and not rt.cloud.calls
    clock.advance(40)
    with run(root, clock=clock) as rt:
        rt.cloud.script["send"].append(TimeoutError())
        assert not rt.dispatch() and len(rt.cloud.calls) == 1
        assert not rt.dispatch() and len(rt.cloud.calls) == 1
    clock.advance(60)
    with run(root, clock=clock) as rt:
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1
        assert rt.cloud.calls[0][2][0] == first


def test_REG_W5_downlink_failed_probe_remains_paused(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        rt.cloud.script["commands"].extend([TimeoutError()] * 5)
        for _ in range(4):
            assert not rt.pull()
            clock.advance(rt.position()["empty_next"] - clock.now())
        assert not rt.pull()
        assert not rt.pull() and len(rt.cloud.calls) == 5
    with run(root, clock=clock) as rt:
        assert not rt.pull() and not rt.cloud.calls
        clock.advance(60)
        assert pull(rt, [command()], 1)


def test_REG_W6_in_flight_block_does_not_send_old_batch(root):
    with run(root) as rt:
        admit(rt, 3, running=False)
        started, resume = Event(), Event()
        def slow(req, envelope):
            started.set()
            assert resume.wait(2)
            return receipt(req, envelope)
        rt.cloud.script["send"].extend([slow, receipt])
        with ThreadPoolExecutor(1) as pool:
            batch = pool.submit(rt.dispatch)
            try:
                assert started.wait(2)
                rt.diagnose("assignment", uid(2), "blocked_in_flight")
            finally:
                resume.set()
            assert batch.result(timeout=4) == 2
        sent = [json.loads(x[2][0])["assignment_id"] for x in rt.cloud.calls if x[0] == "send"]
        assert sent == [uid(1), uid(3)]
        assert [bool(o["receipt"]) for o in rows(rt, "outbox")] == [True, False, True]


def test_REG_W7_real_deadline_keeps_recovery_open(root):
    with run(root) as rt:
        admit(rt)
        rt.diagnose("assignment", uid(1), "verify_work")
        recovery = rows(rt, "recovery")[0]["recovery_id"]
        rt.timing = replace(rt.timing, operator_budget=0.1)
        start = time.monotonic()
        assert not rt.resolve(recovery, "operator", "inspect", RecoveryEvidence.checked(rows(rt, "recovery")[0], "fixture", delay=2.0))
        assert time.monotonic() - start < 1
        audit = rows(rt, "recovery_attempt")[0]
        assert audit["outcome"] == "timeout" and audit["actor"] == "operator"
        assert rows(rt, "recovery")[0]["resolved"] is None
        assert not rt.tick_worker(uid(1))


@pytest.mark.parametrize("alter", [
    "DROP TRIGGER immutable_identity_update",
    """DROP TRIGGER immutable_identity_update;
        CREATE TRIGGER immutable_identity_update BEFORE UPDATE ON identity BEGIN SELECT 1; END""",
    "DROP INDEX outbox_pending; CREATE INDEX outbox_pending ON outbox(receipt)",
    "assignment_without_unique",
    """PRAGMA writable_schema=ON; UPDATE sqlite_master SET sql=replace(sql,' REFERENCES outbox','')
        WHERE name='capture'; PRAGMA writable_schema=OFF""",
    """PRAGMA writable_schema=ON; UPDATE sqlite_master SET sql=replace(sql,' CHECK(applied >= 0)','')
        WHERE name='cursor'; PRAGMA writable_schema=OFF""",
])
def test_REG_W8_same_revision_damaged_schema_not_ready(root, alter):
    with closing(connect(root / DB)) as conn:
        if alter == "assignment_without_unique":
            ddl = conn.execute("SELECT sql FROM sqlite_master WHERE name='assignment'").fetchone()[0]
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("DROP TABLE assignment")
            conn.execute(ddl.replace(" UNIQUE REFERENCES task", " REFERENCES task"))
        else:
            conn.executescript(alter)
    with pytest.raises(LedgerError, match="schema_structure_mismatch"), run(root):
        pass


def test_REG_W8_candidate_damage_preserves_previous_ledger(tmp_path):
    root = initialize_runtime(tmp_path / "old", target=PREVIOUS)
    def damage(stage):
        if stage == "migration_candidate_pre_validate":
            candidate = next((root / "db").glob("candidate-*.sqlite3"))
            with closing(connect(candidate)) as conn:
                conn.execute("DROP TRIGGER immutable_identity_delete")
    with pytest.raises(LedgerError, match="schema_structure_mismatch"):
        upgrade(root, SCOPE, fault=damage)
    with closing(connect(root / DB, read_only=True)) as conn:
        assert revision(conn) == PREVIOUS and conn.execute("SELECT applied FROM cursor").fetchone()[0] == 0
    upgrade(root, SCOPE)
    with run(root) as rt:
        assert rt.diagnostics()["ready"]


def test_REG_W8_prepared_manifest_digest_mismatch_preserves_old_ledger(tmp_path):
    root = initialize_runtime(tmp_path / "old", target=PREVIOUS)
    child(root, child_preamble() + """
from edge_runtime.db import upgrade
upgrade(root, SCOPE, fault=fail_at('migration_pre_replace'))
""")
    manifest = root / "db/upgrade-manifest.json"
    meta = json.loads(manifest.read_text())
    meta["source_hash"] = "a" * 64
    manifest.write_text(json.dumps(meta))
    with pytest.raises(LedgerError, match="upgrade_recovery_required"):
        upgrade(root, SCOPE, retry_prepared=True)
    with closing(connect(root / DB, read_only=True)) as conn:
        assert revision(conn) == PREVIOUS and conn.execute("SELECT count(*) FROM identity").fetchone()[0] == 1


@pytest.mark.parametrize("file_first", [True, False])
def test_REG_W9_shared_capture_reservation_concurrent_restart(root, file_first):
    with run(root) as rt:
        admit(rt)
        committed, continue_io = Event(), Event()
        if file_first:
            def interleave(label):
                if label == "file_during_write":
                    committed.set()
                    assert continue_io.wait(2)
            rt.files.fault = interleave
            with ThreadPoolExecutor(1) as pool:
                stage = pool.submit(rt.files.stage, uid(1), PAYLOAD, MEDIA)
                try:
                    assert committed.wait(2)
                    assert rt.capture(uid(1), PAYLOAD) is None
                finally:
                    continue_io.set()
                file_id = stage.result(timeout=4)
            assert not rows(rt, "capture") and rows(rt, "file_record")[0]["file_id"] == file_id
        else:
            fact = rt.capture(uid(1), PAYLOAD)
            assert rt.files.stage(uid(1), PAYLOAD, MEDIA) is None
            assert rt.capture(uid(1), PAYLOAD) == fact and not rows(rt, "file_record")
        assert rows(rt, "recovery")[0]["reason"] == "capture_conflict"
    with run(root) as rt:
        if file_first:
            recovery = rows(rt, "recovery")[0]
            assert rt.resolve(recovery["recovery_id"], "operator", "checked", RecoveryEvidence.checked(recovery, "fixture"))
            assert rt.files.stage(uid(1), PAYLOAD, MEDIA) == file_id
            fact = rt.files.publish(file_id)
            assert rt.files.publish(file_id) == fact
            assert rows(rt, "capture")[0]["file_id"] == file_id
        saved = rows(rt, "outbox")
        assert [x["sequence"] for x in saved] == [1, 2]
        assert digest(saved[-1]["envelope"]) == saved[-1]["digest"]
        assert rows(rt, "capture")[0]["event_id"] == fact[0]
    with run(root) as rt:
        assert rows(rt, "outbox") == saved and len(rows(rt, "capture")) == 1


def test_REG_W10_held_file_still_hashed_without_promotion(root):
    with run(root) as rt:
        admit(rt, 2)
        good = rt.files.stage(uid(1), PAYLOAD, MEDIA)
        damaged = rt.files.stage(uid(2), PAYLOAD, MEDIA)
        for assignment in (1, 2):
            rt.diagnose("assignment", uid(assignment), "existing_reason")
    file = root / "files/staging" / (damaged + ".media")
    file.write_bytes(b"x" * len(MEDIA))
    with run(root) as rt:
        assert rt.files.stats["hashed"] == 2
        result = rt.files.scan(False, exhaustive=True, recover=False)
        assert result["hashed"] == 2 and not rt.files.reference(good)
        assert {r["reason"] for r in rows(rt, "recovery")} >= {"existing_reason", "file_digest_mismatch"}
        assert [x["state"] for x in rows(rt, "file_record")] == ["staged_verified", "staged_verified"]
        assert not rows(rt, "capture") and file.read_bytes() == b"x" * len(MEDIA)


def test_REG_W11_missing_proof_and_existing_node_cannot_initialize(tmp_path):
    root = tmp_path / "first"
    registry = IsolatedBindingRegistry(tmp_path / "fixture-registry")
    with pytest.raises(LedgerError, match="new_binding_proof_required"):
        initialize(root, SCOPE, NOW)
    assert not (root / DB).exists()
    registry.register_fixture(SCOPE)
    initialize(root, SCOPE, NOW, binding_registry=registry)
    with pytest.raises(LedgerError, match="binding_recovery_required"):
        initialize(tmp_path / "lost", SCOPE, NOW, binding_registry=registry)
    assert not (tmp_path / "lost" / DB).exists()
    initialize(root, SCOPE, NOW)
    with service(tmp_path / "lost") as (_, request):
        assert ready(request, "recovery_required")[1]["reason"] == "ledger_missing"


def test_REG_W12_utc_canonical_envelope_and_fingerprint_survive_restart(root, monkeypatch):
    clock = FakeClock(1_800_000_000.123)
    payload = {**PAYLOAD, "device_observed_at_raw": "2026-12-01T05:00:00.123000+01:00"}
    with run(root, clock=clock) as rt:
        admit(rt)
        monkeypatch.setattr("edge_runtime.runtime.uuid4", lambda: uid(777))
        rt.capture(uid(1), payload)
        event = rows(rt, "outbox")[-1]
        body = json.loads(event["envelope"])
        assert body["occurred_at"].endswith(".123Z")
        assert body["payload"]["device_observed_at_raw"] == payload["device_observed_at_raw"]
        assert utc_value("2026-12-01T05:00:00.123000+01:00") == utc_value("2026-12-01T04:00:00.123Z")
        assert hashlib.sha256(event["envelope"].encode("utf-8")).hexdigest() == event["digest"]
        assert event["digest"] == "910b68a13d4315d6cdc189f2b73a78ab71de5b0d1c12a89a3dbec88eb77653d3"
    with run(root, clock=clock) as rt:
        assert rows(rt, "outbox")[-1] == event
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == rt.dispatch() == 1
        assert rt.cloud.calls[-1][2] == (event["envelope"],)

def test_REG_W5_only_authenticated_reconnect_resets_affected_stream(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, 2, running=False)
        for _ in range(4):
            rt.cloud.script["send"].extend([TimeoutError(), TimeoutError()])
            assert rt.dispatch() == 0
            clock.advance(max(row["next_attempt"] for row in rows(rt, "outbox")) - clock.now())
            if all(row["paused"] for row in rows(rt, "outbox")):
                break
        rt.clock.advance(-10)
        assert all(row["paused"] for row in rows(rt, "outbox"))
        assert not rt.db.write(lambda conn: rt._reconnect_observed(conn, 0))
        rt.synced_binding = (rt.scope, 0)
        rt.cloud.network.online = False
        rt.sync_once()
        rt.cloud.network.online = True
        rt.cloud.script["commands"].append((200, raw_page([], 2, after=2)))
        rt.cloud.script["ack"].append(ack_ok)
        rt.cloud.script["reconcile"].extend([
            (200, {"command_head": 2, "acked_through": 2}),
            (200, {**projection(1, 1, "assigned"), "acked_through": 2}),
            (200, {**projection(1, 1, "assigned"), "assignment_id": uid(2), "acked_through": 2, "next_edge_seq": 50}),
        ])
        rt.sync_once()
        assert [row["paused"] for row in rows(rt, "outbox")] == [0, 1]
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1
        count = len(rt.cloud.calls)
        rt.sync_once()
        assert len(rt.cloud.calls) == count
    with run(root, clock=clock) as rt:
        assert not rt.db.write(lambda conn: rt._reconnect_observed(conn, 0))
        assert rows(rt, "outbox")[1]["paused"]
