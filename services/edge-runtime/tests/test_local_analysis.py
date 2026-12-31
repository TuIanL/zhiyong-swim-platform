import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest

from edge_runtime.db import BASELINE, HEAD, LedgerError, connect, upgrade
from edge_runtime.mock_analysis import MockAnalysisWorker
from edge_runtime.protocol import ContractError
from edge_runtime.runtime import RecoveryEvidence
from support import SCOPE, admit, child, child_preamble, command, initialize_runtime, pull, rows, run, uid


TASK = uid(200)
INPUT = uid(201)
ASSIGNMENT = uid(1)
CAPTURE = uid(1000)


def enqueue(rt, **overrides):
    request = {"analysis_task_id": TASK, "input_id": INPUT, "capture_id": CAPTURE, "input_revision": 3}
    return rt.analysis.enqueue(**(request | overrides))


def cancel(rt):
    return rt.analysis.cancel(TASK)


def attempt_dir(root, attempt):
    return root / "analysis-runs" / attempt["run_id"]


def test_old_ledger_requires_explicit_upgrade_and_preserves_dispatch(tmp_path):
    root = initialize_runtime(tmp_path / "baseline", target=BASELINE)
    with closing(connect(root / "db" / "edge-runtime.sqlite3")) as conn:
        conn.execute("INSERT INTO task(task_id,session_id,cloud_task_version) VALUES(?,?,1)", (uid(4001), uid(3001)))
        conn.execute("INSERT INTO assignment(assignment_id,task_id,phase) VALUES(?,?,'accepted')", (ASSIGNMENT, uid(4001)))
    with pytest.raises(LedgerError, match="schema_mismatch"), run(root, analysis_worker=MockAnalysisWorker()):
        pytest.fail("opening a baseline ledger must require explicit upgrade")

    upgrade(root, SCOPE)

    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        assert rows(rt, "alembic_version")[0]["version_num"] == HEAD
        assert rows(rt, "assignment")[0]["task_id"] == uid(4001)
        assert enqueue(rt) == TASK
        assert rt.analysis.get(TASK)["state"] == "queued"


def test_runtime_dispatches_analysis_without_any_recording_assignment(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        assert enqueue(rt) == enqueue(rt) == TASK
        with pytest.raises(ContractError, match="analysis_task_binding_conflict"):
            enqueue(rt, capture_id=uid(999))

        rt.work_once()
        mid = rt.analysis.get(TASK)["latest_run"]
        assert mid["position"] == 1 and mid["attempt"] == 1
        assert mid["run_id"] != mid["analysis_run_id"]
        rt.work_once()
        rt.work_once()

        done = rt.analysis.get(TASK)
        final = done["latest_run"]
        assert done["state"] == final["state"] == "succeeded"
        assert final["run_id"] == mid["run_id"] and final["analysis_run_id"] == mid["analysis_run_id"]
        recorded = json.loads(final["terminal"])["record"]
        assert recorded["result"]["input"] == {"input_id": INPUT, "input_revision": 3}
        assert recorded["result"]["version_manifest"]["provenance"] == {"kind": "mock"}
        assert json.loads(final["binding"])["capture_id"] == CAPTURE
        assert rows(rt, "assignment") == rows(rt, "outbox") == []


@pytest.mark.parametrize("phase", ["accepted", "running", "completed"])
def test_recording_phase_does_not_gate_analysis_or_change_its_binding(root, phase):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=phase != "accepted")
        if phase == "completed":
            assert rt.finish(ASSIGNMENT, rows(rt, "assignment")[0]["run_id"], "completed")
        enqueue(rt)
        rt.work_once()
        assert rt.analysis.get(TASK)["latest_run"]["position"] == 1
        recording = rows(rt, "assignment")[0]
        assert recording["phase"] == ("completed" if phase == "completed" else "running")
        assert json.loads(rt.analysis.get(TASK)["latest_run"]["binding"])["capture_id"] == CAPTURE


@pytest.mark.parametrize("cancel_analysis", [False, True])
def test_recording_and_analysis_cancellation_are_independent(root, cancel_analysis):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt)
        enqueue(rt)
        rt.work_once()
        if cancel_analysis:
            assert cancel(rt)
        else:
            assert pull(rt, [command(2, cancel=True)], 2)
        rt.work_once()
        analysis = rt.analysis.get(TASK)
        recording = rows(rt, "assignment")[0]
        assert analysis["state"] == ("cancelled" if cancel_analysis else "succeeded")
        assert recording["phase"] == ("running" if cancel_analysis else "stopped_by_cancel")


class WaitingWorker(MockAnalysisWorker):
    def __init__(self, *, delay=0, wrong_exit=False):
        super().__init__(delay=delay)
        self.started = Event()
        self.release = Event()
        self.wrong_exit = wrong_exit

    def run(self, *args):
        self.started.set()
        assert self.release.wait(10)
        observation = super().run(*args)
        if self.wrong_exit:
            observation["exit_code"] = 0
        return observation


def test_concurrent_dispatch_only_reserves_one_attempt_for_the_task(root):
    worker = WaitingWorker()
    with run(root, analysis_worker=worker) as rt, ThreadPoolExecutor(max_workers=2) as pool:
        admit(rt, running=False)
        enqueue(rt)
        first = pool.submit(rt.analysis.work_once)
        try:
            assert worker.started.wait(10)
            assert pool.submit(rt.analysis.work_once).result(timeout=10) is None
            assert rt.claim(ASSIGNMENT)
            assert len(rows(rt, "analysis_run")) == 1
            assert rt.analysis.get(TASK)["latest_run"]["in_flight"] == 1
        finally:
            worker.release.set()
        assert first.result(timeout=20) == "checkpoint"


def test_restart_resumes_verified_checkpoint_with_the_same_binding(root):
    child(root, child_preamble() + f"""
from edge_runtime.mock_analysis import MockAnalysisWorker
with run(root, analysis_worker=MockAnalysisWorker()) as rt:
    admit(rt, running=False)
    rt.analysis.enqueue(analysis_task_id={TASK!r}, input_id={INPUT!r}, capture_id={CAPTURE!r}, input_revision=3)
    assert rt.analysis.work_once() == 'checkpoint'
    os._exit(87)
""")
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        before = rt.analysis.get(TASK)["latest_run"]
        assert before["position"] == 1
        assert rt.analysis.work_once() == "succeeded"
        after = rt.analysis.get(TASK)["latest_run"]
        for key in ("run_id", "analysis_run_id", "attempt", "binding"):
            assert before[key] == after[key]


def test_missing_checkpoint_holds_without_replacing_the_run(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "checkpoint"
        initial = rt.analysis.get(TASK)["latest_run"]
    (attempt_dir(root, initial) / "step-0.json").unlink()

    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        assert rt.analysis.work_once() == "held"
        held = rt.analysis.get(TASK)
        assert held["state"] == "held" and held["latest_run"]["run_id"] == initial["run_id"]
        assert not rt.analysis.retry(TASK, initial["analysis_run_id"])


def test_worker_cannot_rebind_the_runtime_observation(root):
    class RebindingWorker(MockAnalysisWorker):
        def run(self, binding, *args):
            binding["input_id"] = uid(999)
            return super().run(binding, *args)

    with run(root, analysis_worker=RebindingWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "held"
        task = rt.analysis.get(TASK)
        assert task["input_id"] == INPUT and task["latest_run"]["terminal"] is None
        assert json.loads(task["latest_run"]["binding"])["input_id"] == INPUT
        assert not attempt_dir(root, task["latest_run"]).exists()


def test_durable_result_replayed_after_terminal_transaction_rolls_back(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "checkpoint"

    def fail_before_commit(stage):
        if stage == "analysis_before_settle_commit":
            raise RuntimeError("interrupted result transaction")

    with run(root, analysis_worker=MockAnalysisWorker(), fault=fail_before_commit) as rt:
        with pytest.raises(RuntimeError, match="interrupted result transaction"):
            rt.analysis.work_once()
        pending = rt.analysis.get(TASK)
        assert pending["state"] == "running" and pending["latest_run"]["terminal"] is None
        evidence = attempt_dir(root, pending["latest_run"]) / "step-1.json"
        original = evidence.read_bytes()

    with run(root, analysis_worker=MockAnalysisWorker(fail=True)) as rt:
        assert rt.analysis.work_once() == "succeeded"
        assert rt.analysis.work_once() is None
        assert rt.analysis.get(TASK)["latest_run"]["terminal"].encode() == original


def test_in_flight_reservation_without_observation_holds_after_restart(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)

    class InterruptedWorker(MockAnalysisWorker):
        def run(self, *_):
            raise RuntimeError("interrupted before observation")

    with run(root, analysis_worker=InterruptedWorker()) as rt:
        with pytest.raises(RuntimeError, match="interrupted before observation"):
            rt.analysis.work_once()
        assert rt.analysis.get(TASK)["latest_run"]["in_flight"] == 1
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        assert cancel(rt)
        assert rt.analysis.work_once() == "held"
        assert len(rows(rt, "analysis_run")) == 1
        task = rt.analysis.get(TASK)
        assert task["state"] == "held" and task["latest_run"]["terminal"] is None
        diagnostics = rt.diagnostics()["recovery"]
        assert [(item["scope"], item["subject"], item["reason"]) for item in diagnostics] == [
            ("node", f"analysis:{TASK}", "analysis_observation_unverified")
        ]
        record = rows(rt, "recovery")[0]
        assert not rt.resolve(record["recovery_id"], "operator", "inspect", RecoveryEvidence.checked(record, "note"))
        assert rt.diagnostics()["recovery"] == diagnostics


def test_explicit_retry_after_failure_gets_a_new_pair_and_directory(root):
    worker = MockAnalysisWorker(fail=True)
    with run(root, analysis_worker=worker) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "checkpoint"
        assert rt.analysis.work_once() == "failed"
        failed = rt.analysis.get(TASK)["latest_run"]
        error = json.loads(failed["terminal"])["record"]["error"]
        assert error == {"code": "engine_error", "message": "Synthetic analysis failed", "retryable": True}
        assert rt.analysis.work_once() is None
        assert not rt.analysis.retry(TASK, uid(202))
        assert rt.analysis.retry(TASK, failed["analysis_run_id"])
        assert not rt.analysis.retry(TASK, failed["analysis_run_id"])

        worker.fail = False
        assert rt.analysis.work_once() == "checkpoint"
        assert rt.analysis.work_once() == "succeeded"
        retried = rt.analysis.get(TASK)["latest_run"]
        assert retried["attempt"] == 2 and retried["run_id"] != failed["run_id"]
        assert retried["analysis_run_id"] != failed["analysis_run_id"]
        assert not rt.analysis.retry(TASK, failed["analysis_run_id"])
        assert (attempt_dir(root, failed) / "step-1.json").is_file()
        assert (attempt_dir(root, retried) / "step-1.json").is_file()


def test_success_committed_before_cancel_remains_terminal(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "checkpoint"
        assert rt.analysis.work_once() == "succeeded"
        before = rt.analysis.get(TASK)
        cancel(rt)
        assert rt.analysis.work_once() is None
        assert rt.analysis.get(TASK) == before


def test_cancel_committed_before_success_keeps_the_late_result_file(root):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        admit(rt, running=False)
        enqueue(rt)
        assert rt.analysis.work_once() == "checkpoint"

        def cancel_before_settle(stage):
            if stage == "analysis_after_evidence":
                cancel(rt)

        rt.fault = cancel_before_settle
        assert rt.analysis.work_once() == "held"
        held = rt.analysis.get(TASK)
        attempt = held["latest_run"]
        assert held["hold_reason"] == "analysis_late_result" and attempt["terminal"] is None
        evidence = json.loads((attempt_dir(root, attempt) / "step-1.json").read_bytes())
        assert evidence["record"]["status"] == "succeeded"


@pytest.mark.parametrize("wrong_exit", [False, True])
def test_running_cancel_requires_real_exit_20_and_matching_stopped_record(root, wrong_exit):
    worker = WaitingWorker(delay=1, wrong_exit=wrong_exit)
    with run(root, analysis_worker=worker) as rt, ThreadPoolExecutor(max_workers=1) as pool:
        admit(rt, running=False)
        enqueue(rt)
        first = pool.submit(rt.analysis.work_once)
        try:
            assert worker.started.wait(10)
            cancel(rt)
        finally:
            worker.release.set()
        assert first.result(timeout=20) == ("held" if wrong_exit else "cancelled")
        attempt = rt.analysis.get(TASK)["latest_run"]
        if wrong_exit:
            assert attempt["terminal"] is None
        else:
            proof = json.loads(attempt["terminal"])
            assert proof["exit_code"] == 20 and proof["record"]["status"] == "stopped"
            assert proof["record"]["binding"]["analysis_run_id"] == attempt["analysis_run_id"]


@pytest.mark.parametrize("started", [False, True])
def test_idle_cancel_records_why_no_worker_proof_is_needed(root, started):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        enqueue(rt)
        if started:
            assert rt.analysis.work_once() == "checkpoint"
        assert cancel(rt)
        assert rt.analysis.work_once() is None
        done = rt.analysis.get(TASK)
        assert done["state"] == "cancelled"
        assert done["cancel_basis"] == ("no_active_process" if started else "not_started")
        if started:
            proof = json.loads(done["latest_run"]["terminal"])
            assert proof["basis"] == "no_active_process" and "exit_code" not in proof
        else:
            assert done["latest_run"] is None
        assert cancel(rt)
        assert rt.analysis.work_once() is None and rt.analysis.get(TASK) == done
        assert rt.diagnostics()["recovery"] == []


@pytest.mark.parametrize("position", [0, 1])
def test_hold_after_observation_replays_the_same_file_after_release(root, position):
    with run(root, analysis_worker=MockAnalysisWorker()) as rt:
        enqueue(rt)
        if position:
            assert rt.analysis.work_once() == "checkpoint"
        holds = []

        def pause_once(stage):
            if stage == "analysis_after_evidence" and not holds:
                holds.append(rt.hold("trusted_local_stop", "fixture"))

        rt.fault = pause_once
        assert rt.analysis.work_once() == "paused"
        run_before = rt.analysis.get(TASK)["latest_run"]
        artifact = attempt_dir(root, run_before) / f"step-{run_before['batch']}.json"
        original = artifact.read_bytes()
        assert run_before["in_flight"] and run_before["position"] == position
        assert rt.analysis.work_once() is None
        assert rt.analysis.get(TASK)["state"] == "running"

    with run(root, analysis_worker=MockAnalysisWorker(fail=True)) as rt:
        assert rt.release_hold(holds[0], "operator", "fixture released", verified=True)
        assert rt.analysis.work_once() == ("succeeded" if position else "checkpoint")
        after = rt.analysis.get(TASK)["latest_run"]
        assert after["run_id"] == run_before["run_id"] and after["attempt"] == 1
        assert artifact.read_bytes() == original
        assert rt.diagnostics()["recovery"] == []


def test_hold_stops_real_mock_child_and_same_attempt_resumes_at_checkpoint(root):
    worker = WaitingWorker(delay=1)
    with run(root, analysis_worker=worker) as rt, ThreadPoolExecutor(max_workers=1) as pool:
        enqueue(rt)
        worker.release.set()
        assert rt.analysis.work_once() == "checkpoint"
        worker.started.clear()
        worker.release.clear()
        dispatch = pool.submit(rt.analysis.work_once)
        try:
            assert worker.started.wait(10)
            hold = rt.hold("trusted_local_stop", "fixture")
        finally:
            worker.release.set()
        assert dispatch.result(timeout=20) == "paused"
        paused = rt.analysis.get(TASK)["latest_run"]
        stopped = attempt_dir(root, paused) / "step-1.json"
        evidence = json.loads(stopped.read_bytes())
        assert evidence["exit_code"] == 20 and evidence["record"]["status"] == "stopped"
        assert paused["position"] == 1 and paused["batch"] == 2 and not paused["in_flight"]
        assert rt.analysis.work_once() is None
        assert rt.release_hold(hold, "operator", "fixture released", verified=True)
        assert rt.analysis.work_once() == "succeeded"
        final = rt.analysis.get(TASK)["latest_run"]
        assert final["run_id"] == paused["run_id"] and final["analysis_run_id"] == paused["analysis_run_id"]
        assert final["attempt"] == 1 and stopped.is_file()
        assert (attempt_dir(root, final) / "step-2.json").is_file()
