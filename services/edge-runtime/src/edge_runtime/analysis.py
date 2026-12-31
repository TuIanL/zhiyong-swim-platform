from threading import Lock
from uuid import uuid4

from .analysis_evidence import publish_observation, read_observation
from .db import canonical, digest
from .mock_analysis import mock_worker_record
from .protocol import ContractError, integer, parse, uuid_value


def _task(conn, task_id):
    return conn.execute("SELECT * FROM analysis_task WHERE analysis_task_id=?", (task_id,)).fetchone()


def _latest_run(conn, task_id):
    return conn.execute("""SELECT * FROM analysis_run WHERE analysis_task_id=?
                           ORDER BY attempt DESC LIMIT 1""", (task_id,)).fetchone()


def _observation_status(observation, binding, position):
    if not isinstance(observation, dict) or not isinstance(observation.get("record"), dict):
        raise ContractError("analysis_observation_invalid")
    status = observation["record"].get("status")
    expected = {"stopped": 20, **({"checkpoint": 0} if position == 0 else {"failed": 2, "succeeded": 0})}
    if not isinstance(status, str) or status not in expected:
        raise ContractError("analysis_observation_invalid")
    checked = {"exit_code": expected[status], "record": mock_worker_record(binding, position, status)}
    if canonical(observation) != canonical(checked):
        raise ContractError("analysis_observation_invalid")
    return status


class LocalAnalysis:
    def __init__(self, runtime, worker):
        self.runtime = runtime
        self.worker = worker
        self.gate = Lock()

    def enqueue(self, *, analysis_task_id, capture_id, input_id, input_revision):
        """Register the immutable capture and input references for local Mock analysis."""
        self.runtime._ready()
        task_id = uuid_value(analysis_task_id)
        request = (uuid_value(capture_id), uuid_value(input_id), integer(input_revision))

        def apply(conn):
            task = _task(conn, task_id)
            if task is not None:
                if request != (task["capture_id"], task["input_id"], task["input_revision"]):
                    raise ContractError("analysis_task_binding_conflict")
                return task_id
            conn.execute("""INSERT INTO analysis_task
                            (analysis_task_id,capture_id,input_id,input_revision,state)
                            VALUES(?,?,?,?,'queued')""", (task_id, *request))
            return task_id

        return self.runtime.db.write(apply)

    def cancel(self, analysis_task_id):
        """Record the local cancellation gate. The scheduler settles its evidence."""
        self.runtime._ready()
        task_id = uuid_value(analysis_task_id)
        return self.runtime.db.write(lambda conn: conn.execute("""UPDATE analysis_task SET cancel_requested=1
            WHERE analysis_task_id=? AND state IN ('queued','running','held','cancelled')""", (task_id,)).rowcount == 1)

    def get(self, analysis_task_id):
        self.runtime._ready()
        task_id = uuid_value(analysis_task_id)
        with self.runtime.db.read() as conn:
            conn.execute("BEGIN")
            task = _task(conn, task_id)
            if task is None:
                return None
            run = _latest_run(conn, task_id)
            return {**dict(task), "latest_run": dict(run) if run is not None else None}

    def retry(self, analysis_task_id, failed_analysis_run_id):
        self.runtime._ready()
        task_id = uuid_value(analysis_task_id)
        failed_id = uuid_value(failed_analysis_run_id)

        def apply(conn):
            task = _task(conn, task_id)
            run = _latest_run(conn, task_id)
            if (task is None or task["state"] != "failed" or run is None or run["state"] != "failed"
                    or run["analysis_run_id"] != failed_id):
                return False
            if task["cancel_requested"] or self._paused(conn):
                return False
            observation = parse(run["terminal"])
            binding = {**self._binding(task, run), "batch": run["batch"]}
            if _observation_status(observation, binding, run["position"]) != "failed":
                return False
            if not observation["record"]["error"]["retryable"]:
                return False
            conn.execute("UPDATE analysis_task SET state='queued' WHERE analysis_task_id=?", (task_id,))
            return True

        return self.runtime.db.write(apply)

    def _paused(self, conn):
        return (self.runtime._blocked(conn, "node", "")
                or conn.execute("SELECT 1 FROM hold WHERE released IS NULL").fetchone() is not None)

    def _binding(self, task, run):
        return {
            "scope": list(self.runtime.scope),
            **{name: task[name] for name in ("analysis_task_id", "capture_id", "input_id", "input_revision")},
            **{name: run[name] for name in ("run_id", "analysis_run_id", "attempt")},
        }

    def _hold(self, conn, task_id, reason):
        conn.execute("""UPDATE analysis_task SET state='held',hold_reason=?
                        WHERE analysis_task_id=? AND state IN ('queued','running')""", (reason, task_id))
        self.runtime._diagnose(conn, "node", f"analysis:{task_id}", reason)

    @staticmethod
    def _cancelled(conn, task_id, run, basis, observation=None):
        if run is not None:
            terminal = observation if observation is not None else {
                "basis": basis, "binding": parse(run["binding"]),
                "position": run["position"], "batch": run["batch"],
            }
            conn.execute("UPDATE analysis_run SET state='cancelled',terminal=?,in_flight=0 WHERE run_id=?",
                         (canonical(terminal), run["run_id"]))
        conn.execute("UPDATE analysis_task SET state='cancelled',cancel_basis=? WHERE analysis_task_id=?",
                     (basis, task_id))

    def _plan(self, conn):
        tasks = conn.execute("""SELECT * FROM analysis_task WHERE state IN ('running','queued')
                                ORDER BY state='queued',rowid""").fetchall()
        for task in tasks:
            task_id = task["analysis_task_id"]
            run = _latest_run(conn, task_id)
            if task["state"] == "running":
                if run is None or run["state"] != "running":
                    self._hold(conn, task_id, "analysis_run_unverified")
                    continue
                if task["cancel_requested"] and not run["in_flight"]:
                    self._cancelled(conn, task_id, run, "no_active_process")
                    continue
                if task["cancel_requested"] or not self._paused(conn):
                    return task, run
                continue
            if run is not None and run["state"] != "failed":
                self._hold(conn, task_id, "analysis_run_unverified")
                continue
            if task["cancel_requested"]:
                self._cancelled(conn, task_id, None, "not_started")
                continue
            if self._paused(conn):
                continue
            identity = {"run_id": str(uuid4()), "analysis_run_id": str(uuid4()),
                        "attempt": 1 if run is None else run["attempt"] + 1}
            binding = canonical(self._binding(task, identity))
            conn.execute("""INSERT INTO analysis_run(run_id,analysis_run_id,analysis_task_id,attempt,state,binding)
                            VALUES(?,?,?,?,'running',?)""",
                         (identity["run_id"], identity["analysis_run_id"], task_id, identity["attempt"], binding))
            conn.execute("UPDATE analysis_task SET state='running' WHERE analysis_task_id=?", (task_id,))
            return _task(conn, task_id), _latest_run(conn, task_id)
        return None

    def _reserve(self, conn, task, run):
        task_id = task["analysis_task_id"]
        if _task(conn, task_id)["cancel_requested"]:
            self._cancelled(conn, task_id, run, "no_active_process")
            return False
        if self._paused(conn):
            return False
        return conn.execute("""UPDATE analysis_run SET in_flight=1
                               WHERE run_id=? AND state='running' AND in_flight=0 AND batch=?""",
                            (run["run_id"], run["batch"])).rowcount == 1

    def _before_worker(self, conn, task_id, run):
        if _task(conn, task_id)["cancel_requested"]:
            self._cancelled(conn, task_id, run, "no_active_process")
            return False
        if self._paused(conn):
            conn.execute("UPDATE analysis_run SET in_flight=0 WHERE run_id=?", (run["run_id"],))
            return False
        return True

    def _should_stop(self, task_id):
        with self.runtime.db.read() as conn:
            conn.execute("BEGIN")
            return bool(_task(conn, task_id)["cancel_requested"] or self._paused(conn))

    def _settle(self, conn, task, run, observation, status):
        task_id = task["analysis_task_id"]
        current = _latest_run(conn, task_id)
        latest_task = _task(conn, task_id)
        if (latest_task["state"] != "running" or current["run_id"] != run["run_id"]
                or current["batch"] != run["batch"] or not current["in_flight"]):
            return None
        if latest_task["cancel_requested"]:
            if status != "stopped":
                self._hold(conn, task_id, "analysis_late_result" if status == "succeeded" else "analysis_stop_unproved")
                return "held"
            self._cancelled(conn, task_id, run, "worker_stopped", observation)
            status = "cancelled"
        elif status == "stopped":
            conn.execute("UPDATE analysis_run SET batch=batch+1,in_flight=0 WHERE run_id=?", (run["run_id"],))
            status = "paused"
        elif self._paused(conn):
            return "paused"
        elif status == "checkpoint":
            conn.execute("""UPDATE analysis_run SET position=?,checkpoint_digest=?,checkpoint_batch=batch,
                            batch=batch+1,in_flight=0 WHERE run_id=?""",
                         (observation["record"]["next_position"], digest(canonical(observation)), run["run_id"]))
        else:
            conn.execute("UPDATE analysis_run SET state=?,terminal=?,in_flight=0 WHERE run_id=?",
                         (status, canonical(observation), run["run_id"]))
            conn.execute("UPDATE analysis_task SET state=? WHERE analysis_task_id=?", (status, task_id))
        self.runtime.fault("analysis_before_settle_commit")
        return status

    def work_once(self):
        self.runtime._ready()
        if not self.gate.acquire(blocking=False):
            return None
        try:
            planned = self.runtime.db.write(self._plan)
            if planned is None:
                return None
            task, run = planned
            return self._advance(task, run)
        finally:
            self.gate.release()

    def _advance(self, task, run):
        binding = self._binding(task, run)
        task_id = task["analysis_task_id"]
        run_id, position, batch = run["run_id"], run["position"], run["batch"]
        layout = self.runtime.layout
        try:
            if canonical(binding) != run["binding"]:
                raise ContractError("analysis_binding_unverified")
            if position:
                checkpoint_batch = run["checkpoint_batch"]
                checkpoint = read_observation(layout, run_id, checkpoint_batch)
                if (_observation_status(checkpoint, {**binding, "batch": checkpoint_batch}, 0) != "checkpoint"
                        or digest(canonical(checkpoint)) != run["checkpoint_digest"]):
                    raise ContractError("analysis_checkpoint_unverified")
            batch_binding = {**binding, "batch": batch}
            if run["in_flight"]:
                observation = read_observation(layout, run_id, batch)
                status = _observation_status(observation, batch_binding, position)
            else:
                if not self.runtime.db.write(lambda conn: self._reserve(conn, task, run)):
                    return None
                if not self.runtime.db.write(lambda conn: self._before_worker(conn, task_id, run)):
                    return None
                observation = self.worker.run(parse(canonical(batch_binding)), position, lambda: self._should_stop(task_id))
                status = _observation_status(observation, batch_binding, position)
                publish_observation(layout, run_id, batch, observation)
        except (OSError, ValueError):
            self.runtime.db.write(lambda conn: self._hold(conn, task_id, "analysis_observation_unverified"))
            return "held"
        self.runtime.fault("analysis_after_evidence")
        return self.runtime.db.write(lambda conn: self._settle(conn, task, run, observation, status))
