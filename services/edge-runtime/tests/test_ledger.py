import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event

import pytest

from edge_runtime.adapters import FakeClock, MockCloudAdapter, Response
from edge_runtime.db import HEAD, LEGACY, LedgerError, canonical, connect, initialize, upgrade
from edge_runtime.protocol import MAX_INTEGER, ContractError
from edge_runtime.runtime import RecoveryEvidence
from dataclasses import replace
from support import (NOW, PAYLOAD, SCOPE, ack_ok, admit, child, child_preamble, command,
                     fail_at, initialize_runtime, pull, raw_page, receipt, rows, run, uid)


def test_T01_explicit_initialize(tmp_path):
    directory = tmp_path / "unused"
    with pytest.raises(FileNotFoundError), run(directory):
        pass
    assert not directory.exists()
    initialize_runtime(directory)
    with run(directory) as rt:
        assert rt.diagnostics()["ready"]
        assert rows(rt, "alembic_version")[0]["version_num"] == HEAD
        assert rt.position()["applied"] == 0


def test_T02_repeat_init(root):
    with run(root) as rt:
        admit(rt)
        rt.capture(uid(1), PAYLOAD)
        before = {name: rows(rt, name) for name in ("identity", "inbox", "task", "outbox", "assignment")}
    initialize(root, SCOPE, NOW)
    with run(root) as rt:
        assert before == {name: rows(rt, name) for name in before}


def test_T03_upgrade_and_unknown(tmp_path):
    root = tmp_path / "legacy"
    initialize_runtime(root, target=LEGACY)
    with pytest.raises(LedgerError, match="schema_mismatch"), run(root):
        pass
    upgrade(root, SCOPE)
    with run(root) as rt:
        assert rows(rt, "identity")[0]["schema_version"] == LEGACY
        assert rows(rt, "alembic_version")[0]["version_num"] == HEAD
    with closing(connect(root / "db/edge-runtime.sqlite3")) as c:
        c.execute("UPDATE alembic_version SET version_num='unknown'")
    with pytest.raises(LedgerError, match="schema_mismatch"), run(root):
        pass
    with pytest.raises(LedgerError, match="schema_mismatch"):
        upgrade(root, SCOPE)


def test_T04_command_before_commit(root):
    child(root, child_preamble() + """
with run(root, fault=fail_at('command_before_commit')) as rt:
    pull(rt, [command()], 1)
""")
    with run(root) as rt:
        assert not rows(rt, "task") and not rows(rt, "inbox")
        assert rt.position()["applied"] == 0 and rt.position()["round_through"] == 1
        rt.cloud.script["ack"].append(ack_ok)
        assert rt.ack()
        assert rt.cloud.calls[-1][2] == (0,)


def test_T05_command_durable_before_ack(root):
    child(root, child_preamble() + """
with run(root, fault=fail_at('command_after_commit')) as rt:
    pull(rt, [command()], 1)
""")
    with run(root) as rt:
        assert rt.position()["applied"] == 1
        rt.cloud.script["ack"].extend([TimeoutError(), ack_ok])
        assert not rt.ack() and not rt.ack()
        assert len(rt.cloud.calls) == 1
        rt.clock.advance(2)
        assert rt.ack()
        assert [call[2] for call in rt.cloud.calls] == [(1,), (1,)]
        assert len(rows(rt, "inbox")) == 1 and not rows(rt, "outbox")
        assert rows(rt, "assignment")[0]["phase"] == "pending_acceptance"


def test_T06_acceptance_transaction(root):
    with run(root) as rt:
        assert pull(rt, [command()], 1)
        fault = rt.db.fault
        rt.db.fault = fail_at("db_before_commit", RuntimeError("before_commit"))
        with pytest.raises(RuntimeError, match="before_commit"):
            rt.accept(uid(1))
        rt.db.fault = fault
        assert not rows(rt, "outbox")
        assert rows(rt, "assignment")[0]["phase"] == "pending_acceptance"
        assert rt.accept(uid(1))[1] == 1
        assert rows(rt, "assignment")[0]["phase"] == "accepted"
        assert rows(rt, "assignment")[0]["run_id"] is None
        assert not rt.accept(uid(1))


def test_T07_capture_replay(root):
    with run(root) as rt:
        admit(rt)
        original = rt.capture(uid(1), PAYLOAD)
        before = rows(rt, "outbox")
        assert rt.capture(uid(1), dict(reversed(list(PAYLOAD.items())))) == original
        assert rows(rt, "outbox") == before


def test_T08_conflicting_capture(root):
    with run(root) as rt:
        admit(rt)
        rt.capture(uid(1), PAYLOAD)
        before = rows(rt, "outbox")
        assert rt.capture(uid(1), {**PAYLOAD, "device_id": uid(13)}) is None
        assert rows(rt, "outbox") == before
        assert rt.diagnostics()["recovery"][0]["reason"] == "capture_conflict"


def test_T09_assignment_sequences(root):
    with run(root) as rt:
        admit(rt, 2)
        assert rt.capture(uid(2), PAYLOAD)[1] == 2
        assert rt.capture(uid(1), PAYLOAD)[1] == 2
        assert rt.capture(uid(2), {**PAYLOAD, "capture_id": uid(99)})[1] == 3
        assert [r["next_sequence"] for r in rows(rt, "assignment")] == [3, 4]


def test_T10_receipt_scope_and_retry(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, running=False)
        rt.cloud.script["send"].append(TimeoutError())
        assert rt.dispatch() == 0
        envelope = rt.cloud.calls[-1][2][0]
    with run(root, clock=clock) as rt:
        bad = [
            lambda req, raw: Response(req.request_id, req.scope, 200, {}),
            lambda req, raw: Response(req.request_id, (uid(9), *req.scope[1:]), 200, receipt(req, raw).body),
            lambda req, raw: Response("different-request", req.scope, 200, receipt(req, raw).body),
            lambda req, raw: receipt(req, raw, event_id=uid(99)),
            lambda req, raw: receipt(req, raw, assignment_id=uid(99)),
            lambda req, raw: receipt(req, raw, sequence=3),
            lambda req, raw: receipt(req, raw, disposition="unknown"),
        ]
        for answer in bad:
            rt.cloud.script["send"].append(answer)
            clock.advance(90)
            assert rt.dispatch() == 0
            assert rows(rt, "outbox")[0]["receipt"] is None
            assert rt.cloud.calls[-1][2] == (envelope,)
        matched = []
        def proper(req, raw):
            response = receipt(req, raw)
            matched.append((req, response))
            return response
        rt.cloud.script["send"].append(proper)
        clock.advance(90)
        assert rt.dispatch() == 1
        after = rows(rt, "outbox")[0]
        assert after["envelope"] == envelope and after["receipt"]
        assert rt._receipt(after, *matched[0])
        assert rows(rt, "outbox")[0] == after


def test_T14_running_checkpoint(root):
    child(root, child_preamble() + """
with run(root) as rt:
    admit(rt)
    rt.tick_worker(uid(1))
    os._exit(87)
""")
    with run(root) as rt:
        before = rows(rt, "assignment")[0]
        assert before["checkpoint"] == 1
        rt.cloud.network.online = False
        next_checkpoint = rt.tick_worker(uid(1))
        assert next_checkpoint.run_id == before["run_id"] and next_checkpoint.position == 2
        assert len(rows(rt, "outbox")) == 1


def test_T15_hold_persistence_and_auth(root):
    with run(root) as rt:
        admit(rt, 2, running=False)
        rt.cloud.script["commands"].append((401, None))
        assert not rt.pull() and rt.diagnostics()["sync"] == "paused"
        for offline, auth in [(True, True), (False, False)]:
            rt.cloud.network.online = not offline
            rt.cloud.authenticated = auth
            assert not rt.pull() and rt.diagnostics()["holds"] == 0
        first = rt.hold("verified_node_disabled", "mock:registry")
        second = rt.hold("trusted_local_stop", "mock:operator")
    with run(root) as rt:
        rt.cloud.generation += 1
        assert not rt.claim(uid(1)) and rt.diagnostics()["holds"] == 2
        assert not rt.release_hold(first, "operator", "tested", verified=False)
        assert rt.release_hold(first, "operator", "tested", verified=True)
        assert not rt.claim(uid(2))
        assert rt.release_hold(second, "operator", "tested", verified=True)
        assert rt.claim(uid(2))
        assert all(r["released"] and r["actor"] and r["justification"] for r in rows(rt, "hold"))


def test_T16_late_cancelled_facts(root):
    with run(root) as rt:
        admit(rt)
        rt.cloud.network.online = False
        rt.capture(uid(1), PAYLOAD)
        run_id = rows(rt, "assignment")[0]["run_id"]
        rt.finish(uid(1), run_id, "completed")
        facts = [row["envelope"] for row in rows(rt, "outbox")]
        assert not rt.dispatch()
        rt.cloud.network.online = True
        assert pull(rt, [command(2, cancel=True)], 2)
        assert rt.apply_projection(uid(1), projection(4, 2, "cancelled")) == "applied"
        assert not rt.accept(uid(1)) and not rt.claim(uid(1))
        for _ in range(3):
            rt.cloud.script["send"].append(lambda req, raw: receipt(req, raw, disposition="conflict_recorded", code="task_cancelled"))
            assert rt.dispatch() == 1
        assert [row["envelope"] for row in rows(rt, "outbox")] == facts
        assert rows(rt, "task")[0]["cloud_task_status"] == "cancelled"
        assert rows(rt, "assignment")[0]["phase"] == "completed"


def test_T17_retry_budget(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        admit(rt, running=False)
        immutable = rows(rt, "outbox")[0]["envelope"]
        for i in range(4):
            rt.cloud.script["send"].append(TimeoutError())
            assert not rt.dispatch()
            pending = rows(rt, "outbox")[0]
            assert pending["envelope"] == immutable and pending["receipt"] is None
            assert pending["failures"] == i + 1
            if i < 3:
                delay = pending["next_attempt"] - clock.now()
                assert 0.8 * 2 ** i - 1e-6 <= delay <= 1.2 * 2 ** i + 1e-6
                clock.advance(delay)
        assert pending["paused"] and pending["next_attempt"] >= clock.now() + 60
    with run(root, clock=clock) as rt:
        assert not rt.dispatch() and not rt.cloud.calls
        clock.advance(60)
        rt.cloud.script["send"].append(receipt)
        assert rt.dispatch() == 1


def test_T18_manual_scope_and_timeout(root):
    with run(root) as rt:
        admit(rt, 2, running=False)
        rt.diagnose("assignment", uid(1), "example")
        rt.diagnose("assignment", uid(1), "other_reason")
        envelope = rows(rt, "outbox")[0]["envelope"]
    with run(root) as rt:
        records = rows(rt, "recovery")
        assert not rt.claim(uid(1)) and rt.claim(uid(2))
        rt.timing = replace(rt.timing, operator_budget=0.1)
        assert not rt.resolve(records[0]["recovery_id"], "operator", "verified", RecoveryEvidence.checked(records[0], "fixture", delay=0.5))
        rt.timing = replace(rt.timing, operator_budget=300)
        assert rt.resolve(records[0]["recovery_id"], "operator", "verified", RecoveryEvidence.checked(records[0], "fixture"))
        assert not rt.claim(uid(1))
        assert rows(rt, "recovery")[0]["actor"] == "operator"
        assert rows(rt, "outbox")[0]["envelope"] == envelope


def test_T19_reject_one_assignment(root):
    with run(root) as rt:
        admit(rt, 2, running=False)
        def result(req, raw):
            if json.loads(raw)["assignment_id"] == uid(1):
                return Response(req.request_id, req.scope, 422)
            return receipt(req, raw)
        rt.cloud.script["send"].extend([result, result])
        assert rt.dispatch() == 1
        assert not rt.claim(uid(1)) and rt.claim(uid(2))
        assert {row["subject"] for row in rows(rt, "recovery")} == {uid(1)}


def test_T21_same_binding_reauthentication(root):
    with run(root) as rt:
        admit(rt)
        before = {key: rows(rt, key) for key in ("identity", "inbox", "outbox", "assignment")}
    mock = MockCloudAdapter(SCOPE)
    mock.generation = 19
    with run(root, cloud=mock) as rt:
        assert before == {key: rows(rt, key) for key in before}
        mock.script["ack"].append(ack_ok)
        assert rt.ack() and mock.calls[-1][1].credential_generation == 19


@pytest.mark.parametrize("index", range(3))
def test_T22_wrong_binding(root, index):
    with run(root) as rt:
        admit(rt)
        saved = rows(rt, "outbox")
    scope = tuple(uid(999) if i == index else x for i, x in enumerate(SCOPE))
    other = MockCloudAdapter(scope)
    with pytest.raises(LedgerError, match="identity_mismatch"), run(root, scope=scope, cloud=other):
        pass
    assert not other.calls
    with run(root, cloud=other) as rt:
        assert not rt.dispatch() and not other.calls
        assert rows(rt, "outbox") == saved


@pytest.mark.parametrize("extra", [0, 1])
def test_T26_exact_raw_command_byte_limit(root, extra):
    body = canonical(command())
    padded = body[:-1] + " " * (8192 - len(body)) + "}" + ""
    if extra:
        padded = padded[:-1] + " }"
    with run(root) as rt:
        assert pull(rt, [padded], 1) is (not extra)
        assert len(rows(rt, "inbox")) == (0 if extra else 1)


@pytest.mark.parametrize("count", [50, 51])
def test_T27_page_count(root, count):
    with run(root) as rt:
        assert pull(rt, [command(i, i) for i in range(1, count + 1)], count) is (count == 50)
        assert rt.position()["applied"] == (50 if count == 50 else 0)
        assert len(rows(rt, "task")) == rt.position()["applied"]


@pytest.mark.parametrize("raw", [
    canonical(command())[:-1] + ',"type":"training_task.assigned"}',
    canonical({**command(), "unexpected": True}),
    canonical({**command(), "event_id": "ABCDEFAB-CDEF-4000-8000-000000000003"}),
])
def test_T28_strict_fields(root, raw):
    with run(root) as rt:
        assert not pull(rt, [raw], 1)
        assert not rows(rt, "inbox") and rt.position()["applied"] == 0
        assert rt.diagnostics()["recovery"]


@pytest.mark.parametrize("patch", [
    {"schema_version": True}, {"schema_version": 1.0}, {"schema_version": 2},
    {"type": "capture.recorded"}, {"task_version": MAX_INTEGER+1},
    {"occurred_at": "2026-12-01 04:00:00"}, {"payload": None},
    {"payload": {"work_kind": "capture_demo", "reason": None}},
])
def test_T29_type_range_time_and_null(root, patch):
    with run(root) as rt:
        assert not pull(rt, [{**command(), **patch}], 1)
        assert not rows(rt, "inbox") and rt.position()["applied"] == 0


def test_T30_prefix_retention(root):
    with run(root) as rt:
        assert not pull(rt, [command(), {**command(2, 2), "schema_version": 2}, command(3, 3)], 3)
        assert rt.position()["applied"] == 1 and rt.position()["round_through"] == 3
        assert len(rows(rt, "inbox")) == 1
    with run(root) as rt:
        assert not pull(rt, [command(2, 2), command(3, 3)], 3)
        assert not rt.accept(uid(1)) and len(rows(rt, "inbox")) == 1


def test_T31_round_recovery(root):
    child(root, child_preamble() + """
with run(root) as rt:
    pull(rt, [command()], 2)
    os._exit(87)
""")
    with run(root) as rt:
        assert not pull(rt, [command(2, 2)], 3)
        assert rt.cloud.calls[-1][2] == (1, 2)
        assert rt.position()["round_through"] == 2
        rt.clock.advance(rt.position()["empty_next"] - rt.clock.now())
        assert pull(rt, [command(2, 2)], 2)


def test_T32_ack_separate_from_command_and_phase(root):
    child(root, child_preamble() + """
with run(root) as rt:
    pull(rt, [command(), {**command(2,2), 'schema_version': 2}], 3)
    os._exit(87)
""")
    with run(root) as rt:
        rt.cloud.script["ack"].append(lambda req, through: Response(req.request_id, req.scope, 200, {"acked_through": 3}))
        assert not rt.ack()
        assert rows(rt, "command_ack")[0]["observed"] is None
        rt.clock.advance(2)
        rt.cloud.script["ack"].append(ack_ok)
        assert rt.ack()
        assert rows(rt, "command_ack")[0]["observed"] == 1
        assert rt.cloud.calls[-1][2] == (1,)
        assert len(rows(rt, "inbox")) == 1
        assert rows(rt, "assignment")[0]["phase"] == "pending_acceptance"
        assert not rt.accept(uid(1))


@pytest.mark.parametrize("same", [False, True], ids=["T-33", "T-34"])
def test_T33_T34_concurrent_connections(root, same):
    with run(root) as rt:
        admit(rt)
        rendezvous = Barrier(2)
        def produce(n):
            rendezvous.wait(timeout=3)
            return rt.capture(uid(1), {**PAYLOAD, "capture_id": uid(85 if same else n)})
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(produce, (51, 52)))
        assert (results[0] == results[1]) is same
        assert [r["sequence"] for r in rows(rt, "outbox")] == ([1, 2] if same else [1, 2, 3])
        assert len(rows(rt, "capture")) == (1 if same else 2)


@pytest.mark.parametrize("cancel_first", [True, False])
def test_T35_cancel_claim_order(root, cancel_first):
    with run(root) as rt:
        admit(rt, running=False)
        opened, proceed, contender_started = Event(), Event(), Event()

        def pause(_):
            if not opened.is_set():
                opened.set()
                assert proceed.wait(3)

        if cancel_first:
            rt.fault = lambda label: pause(label) if label == "command_before_commit" else None
        else:
            rt.db.fault = pause

        def contend(action, *args):
            contender_started.set()
            return action(*args)

        with ThreadPoolExecutor(2) as pool:
            if cancel_first:
                first = pool.submit(pull, rt, [command(2, cancel=True)], 2)
                assert opened.wait(3)
                second = pool.submit(contend, rt.claim, uid(1))
            else:
                first = pool.submit(rt.claim, uid(1))
                assert opened.wait(3)
                second = pool.submit(contend, pull, rt, [command(2, cancel=True)], 2)
            try:
                assert contender_started.wait(3)
                assert not second.done()
            finally:
                proceed.set()
            result, follower = first.result(), second.result()

        assert len(rows(rt, "outbox")) == 1
        if cancel_first:
            assert result and follower is None
        else:
            assert result and follower
            stop = rt.tick_worker(uid(1))
            assert stop.stopped and stop.run_id == result
            assert json.loads(rows(rt, "outbox")[1]["envelope"])["payload"] == {"outcome": "stopped_by_cancel"}
            assert not rt.tick_worker(uid(1))


def test_T44_tail_restart_replay_empty(root):
    clock = FakeClock()
    with run(root, clock=clock) as rt:
        assert not pull(rt, [command()], 3)
        first_round = rt.position()["round_id"]
        request = rt.cloud.calls[-1][1]
        assert not rt.receive_page(raw_page([command()], 3), 0, first_round, request)
        assert len(rows(rt, "inbox")) == 1
        for tail in (1, 3, 4, True, 2.0, MAX_INTEGER + 1):
            assert not pull(rt, [command(2, 2)], 3, tail)
            assert rt.position()["applied"] == 1
            clock.advance(rt.position()["empty_next"] - clock.now())
        assert not pull(rt, [command(3, 3)], 3, 3)
        clock.advance(rt.position()["empty_next"] - clock.now())
    with run(root, clock=clock) as rt:
        assert not pull(rt, [command(2, 2)], 3)
        assert rt.cloud.calls[-1][2] == (1, 3)
        for i in range(4):
            assert not pull(rt, [], 3)
            assert rt.position()["applied"] == 2 and rt.position()["round_through"] == 3
            if i < 3:
                clock.advance(rt.position()["empty_next"]-clock.now())
        assert any(r["reason"] == "command_page_no_progress" for r in rows(rt, "recovery"))
        rt.cloud.script["ack"].append(ack_ok)
        assert rt.ack() and rt.cloud.calls[-1][2] == (2,)


def projection(rev, version, status):
    return {"assignment_id": uid(1), "command_head": 2, "acked_through": 1, "projection_revision": rev,
            "task_version": version, "status": status, "next_edge_seq": 1}


def test_T45_revision_replay_and_restart(root):
    with run(root) as rt:
        admit(rt)
        rt.tick_worker(uid(1))
        rt.capture(uid(1), PAYLOAD)
        model = {key: rows(rt, key) for key in ("assignment", "outbox", "capture")}
        assert rows(rt, "task")[0]["cloud_projection_revision"] is None
        for invalid in (True, 0, 1.0, MAX_INTEGER + 1):
            with pytest.raises(ContractError):
                rt.apply_projection(uid(1), projection(invalid, 1, "assigned"))
            with pytest.raises(ContractError):
                rt.apply_projection(uid(1), projection(1, invalid, "assigned"))
        assert rt.apply_projection(uid(1), projection(1, 1, "assigned")) == "applied"
        assert rt.apply_projection(uid(1), projection(2, 1, "accepted")) == "applied"
        assert rt.apply_projection(uid(1), projection(3, 2, "cancelled")) == "applied"
        assert rows(rt, "task")[0]["cloud_task_version"] == 1
    with run(root) as rt:
        assert rt.apply_projection(uid(1), projection(2, 1, "accepted")) == "stale"
        assert rt.apply_projection(uid(1), {**projection(3, 2, "cancelled"), "next_edge_seq": 3}) == "duplicate"
        assert rt.apply_projection(uid(1), {**projection(3, 2, "cancelled"), "next_edge_seq": 999}) == "invalid"
        assert rt.apply_projection(uid(1), projection(3, 2, "accepted")) == "conflict"
        assert rt.apply_projection(uid(1), projection(4, 1, "assigned")) == "conflict"
        assert rows(rt, "task")[0]["cloud_projection_revision"] == 3
        assert model == {key: rows(rt, key) for key in model}
