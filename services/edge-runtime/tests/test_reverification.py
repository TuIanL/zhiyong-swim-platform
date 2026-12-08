import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from shutil import copy2
from threading import Event

import pytest

from edge_runtime.adapters import FakeClock, Response
from edge_runtime.db import HEAD, PREVIOUS, LedgerError, connect, hash_file, initialize, upgrade
from support import NOW, PAYLOAD, SCOPE, ack_ok, admit, initialize_runtime, pull, raw_page, receipt, rows, run, uid


NODE_SNAPSHOT = {"command_head": 2, "acked_through": 1}
DB = "db/edge-runtime.sqlite3"


@pytest.mark.parametrize("delayed", [True, False], ids=["valid-delayed", "known-regression"])
def test_REVERIFY_W2_reconcile_uses_request_watermarks(root, delayed):
    with run(root) as rt:
        admit(rt, 2, running=False)
        assert rt.apply_projection(None, NODE_SNAPSHOT) == "applied"
        started, proceed = Event(), Event()

        def node_response(request, assignment):
            assert assignment is None
            started.set()
            assert proceed.wait(3)
            return Response(request.request_id, request.scope, 200, NODE_SNAPSHOT)

        rt.cloud.script["reconcile"].append(node_response)
        if not delayed:
            rt.cloud.script["ack"].append(ack_ok)
            assert rt.ack()
        with ThreadPoolExecutor(1) as pool:
            operation = pool.submit(rt.reconcile)
            try:
                assert started.wait(3)
                if delayed:
                    rt.cloud.script["ack"].append(ack_ok)
                    assert rt.ack()
            finally:
                proceed.set()
            operation.result(timeout=4)
        assert rows(rt, "command_ack")[0]["observed"] == 2
        assert [(r["command_head"], r["acked_through"]) for r in rows(rt, "sync_node")] == [(2, 1)]
        if delayed:
            assert not rows(rt, "recovery")
            rt.cloud.script["send"].extend([receipt, receipt])
            assert rt.dispatch() == 2
        else:
            assert rows(rt, "recovery")[0]["reason"] == "reconcile_command_watermark_regressed"
            assert rt.dispatch() == 0


def test_REVERIFY_W4_old_generations_stay_ineligible_after_restart(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, running=False)
        envelope = rows(rt, "outbox")[0]["envelope"]
        for generation in (0, 1):
            rt.cloud.generation = generation
            rt.cloud.script["ack"].append((401, None))
            assert not rt.ack()
            assert rt.cloud.calls[-1][1].credential_generation == generation
            clock.advance(3)
    with run(root, clock=clock) as rt:
        for generation in (0, 1):
            rt.cloud.generation = generation
            assert rt.diagnostics()["sync"] == "paused"
            rt.sync_once()
            assert not rt.ack()
            assert rt.dispatch() == 0
        assert not rt.cloud.calls
        assert not rows(rt, "hold")
        rt.cloud.generation = 3
        assert pull(rt, [], 1)
        rt.cloud.script["reconcile"].append((200, {"command_head": 1, "acked_through": 0}))
        rt.reconcile()
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1
        assert rt.cloud.calls[-1][2] == (envelope,)
    with run(root, clock=clock) as rt:
        rt.cloud.generation = 2
        assert not rt.ack() and not rt.cloud.calls
        assert rows(rt, "outbox")[0]["envelope"] == envelope
        assert rows(rt, "outbox")[0]["receipt"] is not None
        assert not rows(rt, "hold")


@pytest.mark.parametrize("invalid", [{}, {"acked_through": 2}], ids=["body", "watermark"])
def test_REVERIFY_W5_invalid_ack_spends_and_retains_p06_budget(root, invalid):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, running=False)
        rt.cloud.script["commands"].append((200, raw_page([], 1, after=1)))
        rt.cloud.script["ack"].extend([(200, invalid)] * 4)
        for attempt in range(1, 5):
            rt.sync_once()
            retry = next((r for r in rows(rt, "sync_stream") if r["stream"] == "ack:1"), None)
            assert retry is not None and retry["attempts"] == attempt
            assert rows(rt, "command_ack")[0]["observed"] is None
            if attempt < 4:
                clock.advance(max(1, retry["due"] - clock.now()))
        assert retry["paused"] and retry["due"] - clock.now() >= 60
        assert [name for name, *_ in rt.cloud.calls].count("ack") == 4
    with run(root, clock=clock) as rt:
        assert not rt.ack() and not rt.cloud.calls
        clock.advance(retry["due"] - clock.now())
        rt.cloud.script["ack"].append((200, invalid))
        assert not rt.ack()
        assert not rt.ack() and len(rt.cloud.calls) == 1
        retry = next(r for r in rows(rt, "sync_stream") if r["stream"] == "ack:1")
        assert retry["paused"] and retry["due"] - clock.now() >= 60
        clock.advance(retry["due"] - clock.now())
        rt.cloud.script["ack"].append(ack_ok)
        assert rt.ack() and rows(rt, "command_ack")[0]["observed"] == 1
        assert not [r for r in rows(rt, "sync_stream") if r["stream"] == "ack:1"]


@pytest.mark.parametrize("case", ["mutable-active", "other-installation", "missing-proof", "bad-proof"])
def test_REVERIFY_W8_activated_manifest_retains_installation_continuity(tmp_path, case):
    root = initialize_runtime(tmp_path / "upgraded", target=PREVIOUS)
    upgrade(root, SCOPE)
    manifest = root / "db/upgrade-manifest.json"
    meta = json.loads(manifest.read_text())
    assert meta["state"] == "activated"
    with run(root) as rt:
        original = rows(rt, "identity")[0]["runtime_instance_id"]
        admit(rt)
    if case == "mutable-active":
        assert hash_file(root / DB) != meta["candidate_hash"]
        with run(root) as rt:
            assert rows(rt, "identity")[0]["runtime_instance_id"] == original
            assert rows(rt, "outbox")[0]["sequence"] == 1
    else:
        snapshot = root / "db" / meta["snapshot"]
        if case == "other-installation":
            other = initialize_runtime(tmp_path / "different")
            active = root / DB
            active.rename(active.with_suffix(".retained"))
            copy2(other / DB, active)
        elif case == "missing-proof":
            snapshot.rename(snapshot.with_suffix(".retained"))
        else:
            with snapshot.open("ab") as handle:
                handle.write(b"invalid synthetic proof")
        with pytest.raises(LedgerError, match="upgrade_identity_(mismatch|unproven)"), run(root):
            pass
        assert manifest.read_text() and json.loads(manifest.read_text()) == meta
        with closing(connect(root / DB, read_only=True)) as ledger:
            assert ledger.execute("SELECT count(*) FROM identity").fetchone()[0] == 1
        if case == "bad-proof":
            assert snapshot.read_bytes().endswith(b"invalid synthetic proof")
        else:
            assert list((root / "db").glob("*.retained"))


def test_REVERIFY_W8_native_current_schema_needs_no_upgrade_proof(root):
    manifest = root / "db/upgrade-manifest.json"
    with run(root) as rt:
        admit(rt)
        identity = rows(rt, "identity")
        outbox = rows(rt, "outbox")
        assert identity[0]["schema_version"] == HEAD
    initialize(root, SCOPE, NOW)
    upgrade(root, SCOPE)
    with run(root) as rt:
        assert rt.diagnostics()["ready"]
        assert rows(rt, "identity") == identity
        assert rows(rt, "outbox") == outbox
    assert not manifest.exists()


def test_REVERIFY_W8_upgraded_ledger_requires_its_manifest(tmp_path):
    from test_recovery import ready, service

    root = initialize_runtime(tmp_path / "upgraded", target=PREVIOUS)
    upgrade(root, SCOPE)
    manifest = root / "db/upgrade-manifest.json"
    retained_manifest = manifest.with_suffix(".retained")
    with run(root) as rt:
        admit(rt)
        saved = {table: rows(rt, table) for table in ("identity", "inbox", "outbox")}
    assert saved["identity"][0]["schema_version"] == PREVIOUS
    snapshot = root / "db" / json.loads(manifest.read_text())["snapshot"]
    snapshot_hash = hash_file(snapshot)
    manifest.rename(retained_manifest)

    with service(root) as (_, request):
        code, report = ready(request, "not_ready")
        assert code == 503 and report["reason"] == "upgrade_manifest_missing"
    with pytest.raises(LedgerError, match="^upgrade_manifest_missing$"):
        initialize(root, SCOPE, NOW)
    with pytest.raises(LedgerError, match="^upgrade_manifest_missing$"):
        upgrade(root, SCOPE)
    assert not manifest.exists() and hash_file(snapshot) == snapshot_hash
    with closing(connect(root / DB, read_only=True)) as conn:
        for table, expected in saved.items():
            assert [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")] == expected

    retained_manifest.rename(manifest)
    with run(root) as rt:
        assert rt.diagnostics()["ready"]
        assert {table: rows(rt, table) for table in saved} == saved


@pytest.mark.parametrize("bad_stage", [False, True])
def test_REVERIFY_W10_audits_both_known_objects_under_recovery(root, bad_stage):
    original = b"synthetic capture"
    with run(root) as rt:
        admit(rt)
        ident = rt.files.stage(uid(1), PAYLOAD, original)
        rt.diagnose("assignment", uid(1), "unrelated_recovery")
    staged = root / "files/staging" / (ident + ".media")
    final = root / "files/objects" / (ident + ".media")
    staging_bytes = b"damaged staging" if bad_stage else original
    if bad_stage:
        staged.write_bytes(staging_bytes)
    final.write_bytes(b"unverified final")
    with run(root) as rt:
        assert rt.files.stats["hashed"] == 2
        assert rt.files.scan(False, exhaustive=True)["hashed"] == 2
        reasons = {r["reason"] for r in rows(rt, "recovery")}
        assert {"file_publish_collision", "final_file_digest_mismatch", "unrelated_recovery"} <= reasons
        assert ("staging_file_digest_mismatch" in reasons) == bad_stage
        assert rows(rt, "file_record")[0]["state"] == "staged_verified"
        assert not rows(rt, "capture") and len(rows(rt, "outbox")) == 1
        assert rt.files.reference(ident) is None
    assert staged.read_bytes() == staging_bytes
    assert final.read_bytes() == b"unverified final"
