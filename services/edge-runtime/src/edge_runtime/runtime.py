import json
import math
import random
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass, replace
from threading import Lock, RLock
from uuid import uuid4

from .adapters import DeterministicWorker, IsolatedTiming, Request, SystemClock, stamp
from .analysis import LocalAnalysis
from .db import HEAD, LedgerError, Repository, canonical, check_sidecars, digest, ledger_issues, no_fault, open_manifest, validate
from .files import FileStore, stored_file_capture
from .paths import Layout
from .protocol import (ACCEPTED, ASSIGNED, CAPTURED, FINISHED, SCOPE_FIELDS, ContractError,
                       capture_payload, command_envelope, fingerprinted, integer, page, parse, utc_value, uuid_value)

TERMINALS = ("completed", "failed", "stopped_by_cancel")
CLOUD_STATES = ("assigned", "accepted", "completed", "failed", "cancelled")


@dataclass(frozen=True)
class RecoveryEvidence:
    record: tuple[int, str, str, str, float]
    reference: str
    delay: float = 0  # Deterministic isolated fixture for a slow review.

    @staticmethod
    def record_key(row):
        return (row["recovery_id"], row["scope"], row["subject"], row["reason"], row["opened"])

    @classmethod
    def checked(cls, row, reference, *, delay=0):
        return cls(cls.record_key(row), reference, delay)


# The checker receives an attestation and a diagnostic key over stdin. It has
# no callback, data-root argument, writable handle, or inherited ledger lock.
EVIDENCE_CHECK = """
import json, sys, time
evidence, record, reference, delay = json.load(sys.stdin)
time.sleep(delay)
raise SystemExit(0 if evidence == record and reference.strip() else 1)
"""


class Runtime:
    def __init__(self, root, scope, cloud, *, clock=None, worker=None, analysis_worker=None, rng=None, fault=no_fault,
                 recover_files=True):
        self.root = root
        self.scope = tuple(uuid_value(value) for value in scope)
        if len(self.scope) != 3:
            raise ValueError("invalid_binding")
        self.cloud = cloud
        self.clock = clock if clock is not None else SystemClock()
        self.worker = worker if worker is not None else DeterministicWorker()
        self.analysis = LocalAnalysis(self, analysis_worker) if analysis_worker is not None else None
        self.rng = rng if rng is not None else random.Random()
        self.fault = fault
        self.timing = IsolatedTiming()
        self.state = "uninitialized"
        self.stack = ExitStack()
        self.next_reconcile = 0
        self.next_poll = 0
        self.generation_floor = None
        self.rejected_generation = None
        self.synced_binding = None
        self.caught_up_binding = None
        self.recover_files = recover_files
        self.active_workers = {}
        self.worker_gate = RLock()
        self.auth_gate = RLock()
        self.sync_gate = Lock()

    def __enter__(self):
        try:
            self.layout = self.stack.enter_context(Layout(self.root))
            check_sidecars(self.layout)
            open_manifest(self.layout, self.scope)
            self.db = Repository(self.layout, self.scope, self.fault, self._io_failure)
            with self.db.read() as conn:
                validate(conn, HEAD, self.scope)
                auth = conn.execute("SELECT generation,rejected_generation FROM sync_auth").fetchone()
                if auth is not None:
                    self.generation_floor, self.rejected_generation = auth
                clean = bool(conn.execute("SELECT clean FROM runtime").fetchone()[0])
                issues = list(ledger_issues(conn))
            self.state = "recovering"
            with self.db.connection() as conn:
                if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise LedgerError("wal_unavailable")
            def begin(conn):
                if self.recover_files:
                    conn.execute("UPDATE runtime SET clean=0")
                for scope, subject, reason in issues:
                    self._diagnose(conn, scope, subject, reason)
            self.db.write(begin)
            self.files = FileStore(self)
            if self.recover_files:
                self.files.scan(clean)
            if self._open("node", "", "command_ledger_gap"):
                self.state = "recovery_required"
            else:
                self.state = "ready"
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, kind, *_):
        try:
            if kind is None and self.state == "ready" and self.recover_files:
                self.db.write(lambda conn: conn.execute("UPDATE runtime SET clean=1"))
        finally:
            if self.db.invalid:
                self._stop_detached_workers()
            self.stack.close()

    def _diagnose(self, conn, scope, subject, reason):
        conn.execute("INSERT OR IGNORE INTO recovery(scope,subject,reason,opened) VALUES(?,?,?,?)",
                     (scope, subject, reason, self.clock.now()))

    def diagnose(self, scope, subject, reason):
        self.db.write(lambda conn: self._diagnose(conn, scope, subject, reason))

    @staticmethod
    def _blocked(conn, scope, subject):
        return conn.execute("SELECT 1 FROM recovery WHERE scope=? AND subject=? AND resolved IS NULL",
                            (scope, subject)).fetchone() is not None

    def _open(self, scope, subject, reason):
        with self.db.read() as conn:
            return conn.execute("SELECT 1 FROM recovery WHERE scope=? AND subject=? AND reason=? AND resolved IS NULL",
                                (scope, subject, reason)).fetchone() is not None

    def _io_failure(self, _):
        self.state = "not_ready"

    def _stop_detached_workers(self):
        with self.worker_gate:
            active, self.active_workers = self.active_workers, {}
            for run_id, position in active.values():
                try:
                    self.worker.step(run_id, position, stop=True)
                except Exception:
                    # A detached worker result cannot prove a ledger fact.
                    continue

    def _ready(self):
        try:
            if self.state != "ready":
                raise LedgerError("runtime_not_ready")
            self.db.assert_live()
        except LedgerError:
            if self.db.invalid:
                self._stop_detached_workers()
            raise

    def _binding_allowed(self, binding):
        if binding is None or tuple(binding[0]) != self.scope:
            return False
        # Credential generations are monotonic within the isolated node binding.
        generation = binding[1]
        return ((self.generation_floor is None or generation >= self.generation_floor)
                and (self.rejected_generation is None or generation > self.rejected_generation))

    def _request(self, timeout=None):
        self._ready()
        with self.auth_gate:
            binding = self.cloud.binding()
            if not self._binding_allowed(binding):
                if self.synced_binding is not None or self.caught_up_binding is not None:
                    self.db.write(lambda conn: conn.execute("UPDATE sync_auth SET detached=1"))
                self.synced_binding = self.caught_up_binding = None
                return None
            limit = self.timing.request if timeout is None else min(timeout, self.timing.request)
            return Request(str(uuid4()), self.scope, binding[1], min(limit, self.timing.connect), limit)

    def _matches(self, request, response):
        binding = (request.scope, request.credential_generation)
        with self.auth_gate:
            return (response.request_id == request.request_id and isinstance(response.scope, (tuple, list))
                    and tuple(response.scope) == request.scope
                    and self.cloud.binding() == binding and self._binding_allowed(binding))

    def _authenticated(self, request, response):
        self.db.assert_live()
        with self.auth_gate:
            if not self._matches(request, response):
                return False
            if response.status == 401:
                self.rejected_generation = request.credential_generation
                self.synced_binding = self.caught_up_binding = None
                self.db.write(lambda conn: conn.execute("""INSERT INTO sync_auth VALUES(1,?,?,1,1)
                    ON CONFLICT(singleton) DO UPDATE SET
                    rejected_generation=max(coalesce(sync_auth.rejected_generation,excluded.rejected_generation),
                                            excluded.rejected_generation),
                    detached=1,reauth_required=1""",
                    (request.credential_generation, request.credential_generation)))
                return False
            return True

    def _call(self, request, method, *args):
        with self.db.read():
            pass
        binding = (request.scope, request.credential_generation)
        with self.auth_gate:
            if self.cloud.binding() != binding or not self._binding_allowed(binding):
                raise TimeoutError("credential_changed")
        start, wall = self.clock.now(), time.monotonic()
        self.db.assert_live()
        response = method(request, *args)
        if max(self.clock.now() - start, time.monotonic() - wall) >= request.total_timeout:
            raise TimeoutError("response_deadline")
        return response

    def position(self):
        with self.db.read() as conn:
            return dict(conn.execute("SELECT * FROM cursor WHERE singleton=1").fetchone())

    def _reserve_stream(self, conn, stream):
        now = self.clock.now()
        row = conn.execute("SELECT * FROM sync_stream WHERE stream=?", (stream,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO sync_stream VALUES(?,?,1,?,0,0)",
                         (stream, now, now + self.timing.request))
            return self.timing.request
        if now < row["first_attempt"] or now < row["due"] or now < row["not_before"]:
            return None
        if row["first_attempt"] == 0:
            conn.execute("UPDATE sync_stream SET first_attempt=?,attempts=1,paused=0,due=? WHERE stream=?",
                         (now, now + self.timing.request, stream))
            return self.timing.request
        if row["paused"]:
            # Mark the next probe before I/O so another process or restart cannot
            # repeat the probe immediately after an uncertain outcome.
            conn.execute("UPDATE sync_stream SET due=? WHERE stream=?", (now + self.timing.cooldown, stream))
            return self.timing.request
        remaining = row["first_attempt"] + self.timing.budget - now
        if remaining <= 0 or row["attempts"] >= self.timing.attempts:
            due = max(row["not_before"], row["first_attempt"] + self.timing.budget + self.timing.cooldown)
            conn.execute("UPDATE sync_stream SET paused=1,due=? WHERE stream=?", (due, stream))
            if now < due:
                return None
            conn.execute("UPDATE sync_stream SET due=? WHERE stream=?", (now + self.timing.cooldown, stream))
            return self.timing.request
        timeout = min(remaining, self.timing.request)
        conn.execute("UPDATE sync_stream SET attempts=attempts+1,due=? WHERE stream=?", (now + timeout, stream))
        return timeout

    @staticmethod
    def _reset_stream(conn, stream):
        row = conn.execute("SELECT not_before FROM sync_stream WHERE stream=?", (stream,)).fetchone()
        conn.execute("DELETE FROM sync_stream WHERE stream=?", (stream,))
        # A server wait survives valid resynchronization and operator recovery.
        if row and row[0]:
            conn.execute("INSERT INTO sync_stream VALUES(?,0,1,?,1,?)", (stream, row[0], row[0]))

    def _stream_failed(self, stream, *, retry_after=None, gap=False, event=None):
        def update(conn):
            row = conn.execute("SELECT * FROM sync_stream WHERE stream=?", (stream,)).fetchone()
            if row is None:
                return
            now = self.clock.now()
            wait = self.timing.delay(row["attempts"], self.rng, retry_after)
            not_before = max(row["not_before"], now + retry_after if retry_after is not None else 0)
            exhausted = (row["paused"] or row["attempts"] >= self.timing.attempts
                         or now + wait >= row["first_attempt"] + self.timing.budget)
            if exhausted:
                wait = max(wait, self.timing.cooldown)
                if gap:
                    self._diagnose(conn, "node", "", "command_page_no_progress")
            due = max(now + wait, not_before)
            conn.execute("UPDATE sync_stream SET due=?,paused=?,not_before=? WHERE stream=?",
                         (due, int(exhausted), not_before, stream))
            if stream == "commands":
                conn.execute("UPDATE cursor SET empty_next=?", (due,))
            if event:
                conn.execute("""UPDATE outbox SET failures=?,first_attempt=?,next_attempt=?,paused=?,not_before=?
                             WHERE event_id=? AND receipt IS NULL""",
                             (row["attempts"], row["first_attempt"], due, int(exhausted), not_before, event))
        self.db.write(update)

    def _conflict(self, response, assignment_id=None, sequence=None):
        body = response.body
        detail = body.get("detail") if isinstance(body, dict) and set(body) == {"detail"} else None
        code = detail.get("code") if isinstance(detail, dict) and isinstance(detail.get("message"), str) else None
        scope, subject = ("assignment", assignment_id) if assignment_id else ("node", "")
        if code in ("event_conflict", "recovery_required") and set(detail) != {"code", "message"}:
            code = None
        if code == "sequence_gap" and set(detail) <= {"code", "message", "expected_sequence"}:
            if assignment_id is None and "expected_sequence" not in detail:
                self.next_poll = 0
                self.caught_up_binding = None
                return "gap"
            if assignment_id is not None:
                try:
                    expected = integer(detail.get("expected_sequence"))
                except ContractError:
                    expected = None
                if expected is not None and (sequence is None or expected < sequence):
                    def replay(conn):
                        if not conn.execute("SELECT 1 FROM outbox WHERE assignment_id=? AND sequence=?",
                                            (assignment_id, expected)).fetchone():
                            return False
                        conn.execute("""INSERT INTO replay VALUES(?,?) ON CONFLICT(assignment_id)
                                        DO UPDATE SET next_seq=excluded.next_seq""", (assignment_id, expected))
                        return True
                    if self.db.write(replay):
                        return "gap"
                code = "sequence_gap_unrecoverable"
        reason = code if code in {"event_conflict", "recovery_required", "sequence_gap_unrecoverable"} else "invalid_conflict_response"
        self.diagnose(scope, subject, reason)
        return "blocked"

    def _response_conflict(self, request, response, assignment_id=None, sequence=None):
        with self.auth_gate:
            if not self._matches(request, response):
                return None
            return self._conflict(response, assignment_id, sequence)

    def pull(self):
        request = self._request()
        if request is None:
            return False
        def reserve(conn):
            if self._blocked(conn, "node", ""):
                return None
            pos = conn.execute("SELECT * FROM cursor").fetchone()
            timeout = self._reserve_stream(conn, "commands")
            return (pos, timeout) if timeout is not None else None
        reserved = self.db.write(reserve)
        if reserved is None:
            return False
        pos, timeout = reserved
        self.caught_up_binding = None
        request = replace(request, total_timeout=timeout, connect_timeout=min(timeout, request.connect_timeout))
        try:
            response = self._call(request, self.cloud.commands, pos["applied"], pos["round_through"])
        except TimeoutError:
            self._stream_failed("commands")
            return False
        if not self._authenticated(request, response):
            self._stream_failed("commands")
            return False
        if response.status == 429 or response.status >= 500:
            self._stream_failed("commands", retry_after=self._retry_after(response))
            return False
        if response.status == 409:
            if self._response_conflict(request, response) == "gap":
                self._stream_failed("commands")
            return False
        if response.status != 200:
            self.diagnose("node", "", "command_fetch_rejected")
            return False
        with self.auth_gate:
            if not self._matches(request, response):
                return False
            complete = self.receive_page(response.body, pos["applied"], pos["round_id"], request)
        current = self.position()
        if complete or current["applied"] > pos["applied"]:
            self.db.write(lambda conn: conn.execute("DELETE FROM sync_stream WHERE stream='commands'"))
        elif current["round_id"] is not None and current["empty_count"] > pos["empty_count"]:
            self._stream_failed("commands", gap=True)
        else:
            # Structurally rejected pages cannot keep the scheduler hot.
            self._stream_failed("commands")
        with self.auth_gate:
            if complete and self._matches(request, response):
                self.caught_up_binding = (request.scope, request.credential_generation)
        return complete

    def receive_page(self, raw, after, round_id, request):
        """Apply only a response already associated with this authenticated request."""
        self._ready()
        binding = (request.scope, request.credential_generation)
        if self.cloud.binding() != binding or not self._binding_allowed(binding):
            return False
        pos = self.position()
        if pos["round_id"] != round_id or after > pos["applied"]:
            return False
        try:
            through, commands = page(raw, after, pos["round_through"])
        except ContractError as exc:
            self.diagnose("node", "page", str(exc))
            return False
        if round_id is None:
            if after != pos["applied"]:
                return False
            round_id = str(uuid4())
            def begin(conn):
                if self._blocked(conn, "node", ""):
                    return False
                return conn.execute("""UPDATE cursor SET round_through=?, round_id=?, caught_up=0
                    WHERE round_id IS NULL AND applied=?""", (through, round_id, after)).rowcount == 1
            if not self.db.write(begin):
                return False
        for raw_command in commands:
            try:
                cmd = command_envelope(raw_command, self.scope)
                self._apply_command(cmd, round_id)
            except (ContractError, sqlite3.IntegrityError) as exc:
                self.diagnose("node", "", str(exc) if isinstance(exc, ContractError) else "command_ledger_conflict")
                return False
        def finish(conn):
            if self._blocked(conn, "node", ""):
                return False
            row = conn.execute("SELECT applied,round_id FROM cursor").fetchone()
            if row["round_id"] != round_id:
                return False
            if row["applied"] == through:
                conn.execute("""UPDATE cursor SET round_through=NULL, round_id=NULL, caught_up=1,
                                empty_count=0,empty_since=NULL,empty_next=NULL""")
            elif row["applied"] > pos["applied"]:
                conn.execute("UPDATE cursor SET empty_count=0,empty_since=NULL,empty_next=NULL")
            return row["applied"] == through
        complete = self.db.write(finish)
        if not commands and not complete:
            self.db.write(lambda conn: conn.execute("UPDATE cursor SET empty_count=empty_count+1"))
        return complete

    def _apply_command(self, cmd, round_id):
        envelope = fingerprinted(cmd)
        cmd_hash = digest(envelope)
        def apply(conn):
            pos = conn.execute("SELECT * FROM cursor").fetchone()
            if pos["round_id"] != round_id or self._blocked(conn, "node", ""):
                raise ContractError("command_round_changed")
            matches = list(conn.execute("SELECT * FROM inbox WHERE event_id=? OR sequence=?",
                                        (cmd["event_id"], cmd["sequence"])))
            if matches:
                if len(matches) == 1 and matches[0]["envelope"] == envelope:
                    return
                raise ContractError("command_conflict")
            if cmd["sequence"] != pos["applied"] + 1 or cmd["sequence"] > pos["round_through"]:
                raise ContractError("command_gap")
            if cmd["type"] == ASSIGNED:
                conn.execute("INSERT INTO task(task_id,session_id,cloud_task_version) VALUES(?,?,1)",
                             (cmd["task_id"], cmd["session_id"]))
                conn.execute("INSERT INTO assignment(assignment_id,task_id) VALUES(?,?)",
                             (cmd["assignment_id"], cmd["task_id"]))
            else:
                task = self._assignment(conn, cmd["assignment_id"])
                if (task is None or task["task_id"] != cmd["task_id"] or task["session_id"] != cmd["session_id"]
                        or task["cloud_task_version"] != 1):
                    raise ContractError("cancel_scope_or_version")
                conn.execute("UPDATE assignment SET cancelled=1 WHERE assignment_id=?", (cmd["assignment_id"],))
                conn.execute("UPDATE task SET cloud_task_version=2 WHERE task_id=?", (cmd["task_id"],))
            conn.execute("INSERT INTO inbox VALUES(?,?,?,?,?)",
                         (cmd["event_id"], cmd["sequence"], cmd["assignment_id"], envelope, cmd_hash))
            if conn.execute("UPDATE cursor SET applied=? WHERE applied=?",
                            (cmd["sequence"], pos["applied"])).rowcount != 1:
                raise ContractError("command_gap")
            self.fault("command_before_commit")
        self.db.write(apply)
        self.fault("command_after_commit")

    def ack(self):
        request = self._request()
        if request is None:
            return False
        def reserve(conn):
            target = conn.execute("SELECT applied FROM cursor").fetchone()[0]
            stream = f"ack:{target}"
            timeout = self._reserve_stream(conn, stream)
            if timeout is None:
                return None
            conn.execute("UPDATE command_ack SET attempted=?,at=?", (target, self.clock.now()))
            return target, stream, timeout
        reserved = self.db.write(reserve)
        if reserved is None:
            return False
        target, stream, timeout = reserved
        request = replace(request, total_timeout=timeout, connect_timeout=min(timeout, request.connect_timeout))
        try:
            response = self._call(request, self.cloud.ack, target)
        except TimeoutError:
            self._stream_failed(stream)
            return False
        if not self._authenticated(request, response):
            self._stream_failed(stream)
            return False
        if response.status == 409:
            if self._response_conflict(request, response) == "gap":
                self._stream_failed(stream)
            return False
        if response.status != 200:
            self._stream_failed(stream, retry_after=self._retry_after(response))
            return False
        try:
            if not isinstance(response.body, dict) or response.body.keys() != {"acked_through"}:
                raise ContractError("invalid_ack_fields")
            observed = integer(response.body["acked_through"], 0)
        except ContractError:
            with self.auth_gate:
                if self._matches(request, response):
                    self._stream_failed(stream)
            return False

        def acknowledge(conn):
            applied = conn.execute("SELECT applied FROM cursor").fetchone()[0]
            previous = conn.execute("SELECT observed FROM command_ack").fetchone()[0]
            if not target <= observed <= applied:
                self._diagnose(conn, "node", "ack", "command_ack_watermark_invalid")
                return False
            if previous is None or observed >= previous:
                conn.execute("UPDATE command_ack SET observed=?", (observed,))
            conn.execute("DELETE FROM sync_stream WHERE stream=?", (stream,))
            return True  # An otherwise valid delayed response is a no-op.

        with self.auth_gate:
            if not self._matches(request, response):
                return False
            if self.db.write(acknowledge):
                return True
            self._stream_failed(stream)
            return False

    @staticmethod
    def _assignment(conn, assignment_id):
        return conn.execute("""SELECT a.*, t.session_id,t.cloud_task_version,t.cloud_task_status,
                             t.cloud_projection_revision,t.projection_task_version
                             FROM assignment a JOIN task t ON a.task_id=t.task_id WHERE a.assignment_id=?""",
                            (assignment_id,)).fetchone()

    def _event(self, conn, a, kind, payload, *, occurred=None, version=None):
        seq = integer(a["next_sequence"])
        event = str(uuid4())
        envelope = fingerprinted({"event_id": event, "type": kind, "schema_version": 1,
                                  **dict(zip(SCOPE_FIELDS, self.scope)), "session_id": a["session_id"],
                                  "task_id": a["task_id"], "assignment_id": a["assignment_id"],
                                  "task_version": a["cloud_task_version"] if version is None else version,
                                  "sequence": seq, "occurred_at": utc_value(occurred or stamp(self.clock)), "payload": payload})
        if conn.execute("UPDATE assignment SET next_sequence=? WHERE assignment_id=? AND next_sequence=?",
                        (seq + 1, a["assignment_id"], seq)).rowcount != 1:
            raise LedgerError("sequence_conflict")
        conn.execute("""INSERT INTO outbox(event_id,assignment_id,sequence,kind,envelope,digest,created)
                        VALUES(?,?,?,?,?,?,?)""", (event, a["assignment_id"], seq, kind, envelope, digest(envelope), self.clock.now()))
        return event, seq

    def _execution_allowed(self, conn, a):
        return (not a["cancelled"] and not conn.execute("SELECT 1 FROM hold WHERE released IS NULL").fetchone()
                and not self._blocked(conn, "assignment", a["assignment_id"]))

    def recording_allowed(self, assignment_id, run_id):
        self._ready()
        with self.db.read() as conn:
            conn.execute("BEGIN")
            return self._recording_allowed(conn, self._assignment(conn, assignment_id), run_id)

    def _recording_allowed(self, conn, assignment, run_id):
        return bool(assignment and run_id and assignment["run_id"] == run_id
                    and assignment["phase"] == "running" and self._execution_allowed(conn, assignment)
                    and not conn.execute("SELECT 1 FROM worker_stop WHERE assignment_id=?",
                                         (assignment["assignment_id"],)).fetchone())

    @staticmethod
    def _reauth_pending(conn):
        row = conn.execute("SELECT reauth_required FROM sync_auth").fetchone()
        return row is not None and bool(row[0])

    def accept(self, assignment_id):
        request = self._request()
        if request is None or self.caught_up_binding != (request.scope, request.credential_generation):
            return False
        def apply(conn):
            assignment = self._assignment(conn, assignment_id)
            if (not assignment or assignment["phase"] != "pending_acceptance"
                    or self.caught_up_binding != (request.scope, request.credential_generation)
                    or self.cloud.binding() != self.caught_up_binding
                    or not self._binding_allowed(self.caught_up_binding) or self._reauth_pending(conn)):
                return False
            row = conn.execute("SELECT * FROM cursor").fetchone()
            head = conn.execute("SELECT command_head FROM sync_node").fetchone()
            if (not row["caught_up"] or (head and row["applied"] < head[0])
                    or row["round_id"] is not None or self._blocked(conn, "node", "")
                    or not self._execution_allowed(conn, assignment)):
                return False
            conn.execute("UPDATE assignment SET phase='accepted' WHERE assignment_id=?", (assignment_id,))
            return self._event(conn, assignment, ACCEPTED, {})
        with self.auth_gate:
            return self.db.write(apply)

    def claim(self, assignment_id):
        self._ready()
        def apply(conn):
            a = self._assignment(conn, assignment_id)
            if not a or a["phase"] != "accepted" or not self._execution_allowed(conn, a):
                return None
            if conn.execute("SELECT 1 FROM analysis_task WHERE assignment_id=?", (assignment_id,)).fetchone():
                return None
            run_id = str(uuid4())
            conn.execute("UPDATE assignment SET phase='running',run_id=?,checkpoint=0 WHERE assignment_id=?",
                         (run_id, assignment_id))
            return run_id
        return self.db.write(apply)

    def tick_worker(self, assignment_id):
        with self.worker_gate:
            self._ready()

            def authorize(conn):
                a = self._assignment(conn, assignment_id)
                if not a or a["phase"] != "running":
                    return None
                stop = conn.execute("SELECT * FROM worker_stop WHERE assignment_id=?", (assignment_id,)).fetchone()
                safety = conn.execute("SELECT 1 FROM hold WHERE released IS NULL").fetchone()
                if (a["cancelled"] or safety) and stop is None:
                    conn.execute("INSERT INTO worker_stop VALUES(?,?,?,?,0)",
                                 (assignment_id, a["run_id"], a["checkpoint"], "cancel" if a["cancelled"] else "hold"))
                    stop = conn.execute("SELECT * FROM worker_stop WHERE assignment_id=?", (assignment_id,)).fetchone()
                if stop is not None and not stop["proved"] and a["cancelled"] and stop["reason"] == "hold":
                    conn.execute("UPDATE worker_stop SET reason='cancel' WHERE assignment_id=?", (assignment_id,))
                    stop = conn.execute("SELECT * FROM worker_stop WHERE assignment_id=?", (assignment_id,)).fetchone()
                if stop is not None and stop["proved"]:
                    if a["cancelled"] and stop["reason"] == "cancel":
                        return None
                    if a["cancelled"] or safety:
                        return None
                    if not self._execution_allowed(conn, a):
                        return None
                    conn.execute("DELETE FROM worker_stop WHERE assignment_id=?", (assignment_id,))
                    stop = None
                if stop is None and not self._execution_allowed(conn, a):
                    return None
                return a, stop

            decision = self.db.write(authorize)
            if decision is None:
                return None
            a, stop = decision
            position = stop["position"] if stop else a["checkpoint"]
            self.active_workers[assignment_id] = (a["run_id"], position)
            self.db.assert_live()
            try:
                result = self.worker.step(a["run_id"], position, stop=stop is not None)
            except Exception:
                self.diagnose("assignment", assignment_id, "worker_stop_failed" if stop else "worker_step_failed")
                return None
            if stop:
                self.fault("worker_stop_before_proof_commit")

            def commit(conn):
                latest = self._assignment(conn, assignment_id)
                if (latest["phase"] != "running" or latest["run_id"] != a["run_id"]
                        or latest["checkpoint"] != a["checkpoint"]):
                    return None
                if (result.run_id != a["run_id"] or type(result.position) is not int
                        or result.position < position or (stop and result.stopped is not True)
                        or (not stop and result.stopped)):
                    self._diagnose(conn, "assignment", assignment_id,
                                   "worker_stop_proof_invalid" if stop else "execution_checkpoint_invalid")
                    return None
                if not stop and not self._execution_allowed(conn, latest):
                    return None
                conn.execute("UPDATE assignment SET checkpoint=? WHERE assignment_id=?", (result.position, assignment_id))
                if stop:
                    conn.execute("UPDATE worker_stop SET proved=1 WHERE assignment_id=? AND run_id=?",
                                 (assignment_id, a["run_id"]))
                    if stop["reason"] == "cancel" and latest["cancelled"]:
                        conn.execute("UPDATE assignment SET phase='stopped_by_cancel' WHERE assignment_id=?", (assignment_id,))
                        self._event(conn, latest, FINISHED, {"outcome": "stopped_by_cancel"})
                return result

            committed = self.db.write(commit)
            if committed is not None:
                if stop:
                    self.active_workers.pop(assignment_id, None)
                else:
                    self.active_workers[assignment_id] = (a["run_id"], result.position)
            return committed

    def finish(self, assignment_id, run_id, outcome):
        self._ready()
        if outcome not in ("completed", "failed"):
            raise ContractError("terminal_outcome")
        def apply(conn):
            a = self._assignment(conn, assignment_id)
            if not a or a["run_id"] != run_id:
                return None
            if a["phase"] == outcome:
                row = conn.execute("SELECT event_id,sequence FROM outbox WHERE assignment_id=? AND kind=?",
                                   (assignment_id, FINISHED)).fetchone()
                return tuple(row)
            if a["phase"] != "running" or not self._execution_allowed(conn, a):
                return None
            conn.execute("UPDATE assignment SET phase=? WHERE assignment_id=?", (outcome, assignment_id))
            return self._event(conn, a, FINISHED, {"outcome": outcome})
        with self.worker_gate:
            result = self.db.write(apply)
            if result:
                self.active_workers.pop(assignment_id, None)
            return result

    def _capture(self, conn, assignment_id, payload, *, file_id=None, occurred=None, version=None):
        capture_id = payload["capture_id"]
        serialized = canonical(payload)
        identical = conn.execute("""SELECT c.*, o.sequence FROM capture c JOIN outbox o ON c.event_id=o.event_id
            WHERE c.assignment_id=? AND c.capture_id=?""", (assignment_id, capture_id)).fetchone()
        if identical:
            if identical["payload"] == serialized and identical["file_id"] == file_id:
                return identical["event_id"], identical["sequence"]
            self._diagnose(conn, "assignment", assignment_id, "capture_conflict")
            return None
        reservation = conn.execute("SELECT file_id,payload,state FROM file_record WHERE assignment_id=? AND capture_id=?",
                                   (assignment_id, capture_id)).fetchone()
        if ((reservation is not None and reservation["file_id"] != file_id) or
                (file_id is not None and (reservation is None or stored_file_capture(reservation["payload"])[0] != payload
                 or reservation["state"] != "published"))):
            self._diagnose(conn, "assignment", assignment_id, "capture_conflict")
            return None
        a = self._assignment(conn, assignment_id)
        if not a or a["run_id"] is None or self._blocked(conn, "assignment", assignment_id):
            return None
        if file_id is None and (a["phase"] != "running" or not self._execution_allowed(conn, a)):
            return None
        event, seq = self._event(conn, a, CAPTURED, payload, occurred=occurred, version=version)
        conn.execute("INSERT INTO capture VALUES(?,?,?,?,?)", (assignment_id, capture_id, event, serialized, file_id))
        return event, seq

    def capture(self, assignment_id, payload):
        self._ready()
        checked = capture_payload(payload)
        return self.db.write(lambda conn: self._capture(conn, assignment_id, checked))

    def hold(self, reason, verified_reference):
        self._ready()
        if reason not in ("verified_node_disabled", "trusted_local_stop") or not verified_reference:
            raise ValueError("unverified_hold")
        ident = str(uuid4())
        self.db.write(lambda conn: conn.execute("INSERT INTO hold(hold_id,reason,source,opened) VALUES(?,?,?,?)",
                                                (ident, reason, verified_reference, self.clock.now())))
        return ident

    def release_hold(self, hold_id, actor, justification, *, verified):
        self._ready()
        if not verified or not actor or not justification:
            return False
        return self.db.write(lambda conn: conn.execute("""UPDATE hold SET released=?,actor=?,justification=?
            WHERE hold_id=? AND released IS NULL""", (self.clock.now(), actor, justification, hold_id)).rowcount == 1)

    def resolve(self, recovery_id, actor, justification, evidence):
        self._ready()
        if (not actor or not justification or type(evidence) is not RecoveryEvidence
                or type(evidence.reference) is not str or not evidence.reference.strip()
                or type(evidence.delay) not in (int, float)
                or not math.isfinite(evidence.delay) or evidence.delay < 0):
            return False
        deadline = time.monotonic() + self.timing.operator_budget
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM recovery WHERE recovery_id=? AND resolved IS NULL", (recovery_id,)).fetchone()
        if row is None:
            return False

        outcome = "unverified"
        try:
            process = subprocess.run(
                [sys.executable, "-I", "-S", "-c", EVIDENCE_CHECK], close_fds=True, text=True,
                input=json.dumps([evidence.record, RecoveryEvidence.record_key(row), evidence.reference, evidence.delay]),
                timeout=max(0, deadline - time.monotonic()))
            verified = process.returncode == 0
        except subprocess.TimeoutExpired:
            outcome, verified = "timeout", False

        def apply(conn):
            current = conn.execute("SELECT * FROM recovery WHERE recovery_id=? AND resolved IS NULL",
                                   (recovery_id,)).fetchone()
            result = outcome
            if time.monotonic() >= deadline:
                result = "timeout"
            elif verified and current == row:
                if any(issue[:2] == (row["scope"], row["subject"]) for issue in ledger_issues(conn)):
                    result = "invariants_failed"
                else:
                    result = "resolved" if time.monotonic() < deadline else "timeout"
            if result == "resolved":
                conn.execute("UPDATE recovery SET resolved=?,actor=?,justification=? WHERE recovery_id=?",
                             (self.clock.now(), actor, justification, recovery_id))
                if not self._blocked(conn, row["scope"], row["subject"]):
                    if row["scope"] == "assignment":
                        self._reset_stream(conn, "send:" + row["subject"])
                    elif row["subject"] == "":
                        self._reset_stream(conn, "commands")
            conn.execute("""INSERT INTO recovery_attempt(recovery_id,actor,justification,attempted_at,outcome)
                            VALUES(?,?,?,?,?)""", (recovery_id, actor, justification, self.clock.now(), result))
            return result == "resolved"

        return self.db.write(apply)

    @staticmethod
    def _reconcile_progress(conn):
        local = conn.execute("SELECT applied FROM cursor").fetchone()[0]
        previous = conn.execute("SELECT command_head,acked_through FROM sync_node").fetchone()
        confirmed = conn.execute("SELECT observed FROM command_ack").fetchone()[0]
        return local, previous, confirmed

    @staticmethod
    def _watermark_floor(progress):
        local, previous, confirmed = progress
        return max(local, previous[0] if previous else 0), max(confirmed or 0, previous[1] if previous else 0)

    def _node_watermarks(self, conn, head, acknowledged, requested_floor):
        progress = self._reconcile_progress(conn)
        local, previous, _ = progress
        if acknowledged > head or acknowledged > local:
            self._diagnose(conn, "node", "", "reconcile_command_watermark_invalid")
            return "invalid"
        current_head, current_ack = self._watermark_floor(progress)
        if requested_floor is not None:
            # An observation made in flight can predate newer local progress.
            issued_head, issued_ack = requested_floor
            if head >= issued_head and acknowledged >= issued_ack:
                return "stale" if head < current_head or acknowledged < current_ack else "valid"
        elif previous and head < previous[0] and acknowledged <= previous[1]:
            return "stale"
        elif head >= current_head and acknowledged >= current_ack:
            return "valid"
        self._diagnose(conn, "node", "", "reconcile_command_watermark_regressed")
        return "invalid"

    def _apply_watermarks(self, conn, head, acknowledged):
        conn.execute("""INSERT INTO sync_node VALUES(1,?,?) ON CONFLICT(singleton)
                         DO UPDATE SET command_head=excluded.command_head,acked_through=excluded.acked_through""",
                     (head, acknowledged))
        if conn.execute("SELECT applied FROM cursor").fetchone()[0] < head:
            conn.execute("UPDATE cursor SET caught_up=0")
            self.next_poll = 0

    def apply_projection(self, assignment_id, body, *, reconnect=False, requested_floor=None):
        self._ready()
        fields = {"command_head", "acked_through"}
        if assignment_id is not None:
            fields |= {"assignment_id", "task_version", "projection_revision", "status", "next_edge_seq"}
        if not isinstance(body, dict) or body.keys() != fields:
            raise ContractError("reconcile_fields")
        head = integer(body["command_head"], 0)
        acknowledged = integer(body["acked_through"], 0)
        if assignment_id is not None:
            if body["assignment_id"] != uuid_value(assignment_id) or body["status"] not in CLOUD_STATES:
                raise ContractError("reconcile_fields")
            revision = integer(body["projection_revision"])
            task_version = integer(body["task_version"])
            expected = integer(body["next_edge_seq"])
            status = body["status"]

        def apply(conn):
            state = self._node_watermarks(conn, head, acknowledged, requested_floor)
            if state != "valid":
                return state
            if assignment_id is None:
                self._apply_watermarks(conn, head, acknowledged)
                if reconnect:
                    self._reset_stream(conn, "commands")
                return "applied"
            a = self._assignment(conn, assignment_id)
            if a is None:
                raise ContractError("reconcile_scope")
            if (expected > a["next_sequence"] or (expected < a["next_sequence"]
                    and not conn.execute("SELECT 1 FROM outbox WHERE assignment_id=? AND sequence=?",
                                         (assignment_id, expected)).fetchone())):
                self._diagnose(conn, "assignment", assignment_id, "reconcile_event_watermark_invalid")
                return "invalid"
            old = a["cloud_projection_revision"]
            if old is not None and revision < old:
                return "stale"
            if old == revision and (status, task_version) != (a["cloud_task_status"], a["projection_task_version"]):
                self._diagnose(conn, "assignment", assignment_id, "cloud_projection_conflict")
                return "conflict"
            if old != revision and task_version < max(a["cloud_task_version"], a["projection_task_version"] or 0):
                self._diagnose(conn, "assignment", assignment_id, "cloud_projection_conflict")
                return "conflict"
            self._apply_watermarks(conn, head, acknowledged)
            pending = conn.execute("SELECT min(sequence) FROM outbox WHERE assignment_id=? AND receipt IS NULL",
                                   (assignment_id,)).fetchone()[0]
            if expected < (pending if pending is not None else a["next_sequence"]):
                conn.execute("""INSERT INTO replay VALUES(?,?) ON CONFLICT(assignment_id)
                                DO UPDATE SET next_seq=min(next_seq,excluded.next_seq)""", (assignment_id, expected))
            if reconnect:
                self._reset_stream(conn, "send:" + assignment_id)
                conn.execute("""UPDATE outbox SET failures=0,first_attempt=NULL,paused=0,next_attempt=max(not_before,?)
                    WHERE assignment_id=? AND receipt IS NULL""", (self.clock.now(), assignment_id))
            if old == revision:
                return "duplicate"
            conn.execute("""UPDATE task SET cloud_task_status=?,cloud_projection_revision=?,projection_task_version=?
                WHERE task_id=?""", (status, revision, task_version, a["task_id"]))
            return "applied"
        return self.db.write(apply)

    @staticmethod
    def _retry_after(response):
        value = response.retry_after
        if type(value) in (float, int) and math.isfinite(value) and value >= 0:
            return value
        return None

    def _receipt(self, row, request, response):
        if not self._matches(request, response) or response.status != 200:
            return False
        body = response.body
        if not isinstance(body, dict) or body.keys() not in (
            {"event_id", "assignment_id", "sequence", "disposition"},
            {"event_id", "assignment_id", "sequence", "disposition", "code"},
        ):
            return False
        if (type(body["sequence"]) is not int or body["sequence"] != row["sequence"]
                or body["event_id"] != row["event_id"] or body["assignment_id"] != row["assignment_id"]
                or body["disposition"] not in ("applied", "conflict_recorded")
                or ("code" in body and (not isinstance(body["code"], str) or len(body["code"]) > 64))):
            return False
        def acknowledge(conn):
            current = conn.execute("SELECT envelope,receipt FROM outbox WHERE event_id=?", (row["event_id"],)).fetchone()
            if not current or current["envelope"] != row["envelope"]:
                return False
            value = canonical(body)
            if current["receipt"] is not None and current["receipt"] != value:
                self._diagnose(conn, "assignment", row["assignment_id"], "outbox_receipt_conflict")
                return False
            if current["receipt"] is None:
                conn.execute("UPDATE outbox SET receipt=? WHERE event_id=?", (value, row["event_id"]))
            replay = conn.execute("SELECT next_seq FROM replay WHERE assignment_id=?", (row["assignment_id"],)).fetchone()
            if replay and replay[0] == row["sequence"]:
                next_row = conn.execute("SELECT receipt FROM outbox WHERE assignment_id=? AND sequence=?",
                                        (row["assignment_id"], row["sequence"] + 1)).fetchone()
                if next_row and next_row[0] is not None:
                    conn.execute("UPDATE replay SET next_seq=next_seq+1 WHERE assignment_id=?", (row["assignment_id"],))
                else:
                    conn.execute("DELETE FROM replay WHERE assignment_id=?", (row["assignment_id"],))
            conn.execute("DELETE FROM sync_stream WHERE stream=?", ("send:" + row["assignment_id"],))
            return True
        with self.auth_gate:
            return self._matches(request, response) and self.db.write(acknowledge)

    def _dispatch_candidate(self, conn, assignment_id):
        return conn.execute("""SELECT o.* FROM outbox o LEFT JOIN replay r USING(assignment_id)
            WHERE o.assignment_id=? AND (o.receipt IS NULL OR o.sequence=r.next_seq)
            ORDER BY o.sequence LIMIT 1""", (assignment_id,)).fetchone()

    def dispatch(self):
        if self._request() is None:
            return 0
        with self.db.read() as conn:
            candidates = [r[0] for r in conn.execute("""SELECT assignment_id FROM outbox
                  WHERE receipt IS NULL UNION SELECT assignment_id FROM replay ORDER BY assignment_id""")]
        count = 0
        for ident in candidates:
            request = self._request()
            if request is None:
                break
            stream = "send:" + ident
            self.fault("dispatch_before_authorization")

            def authorize(conn):
                if (self._reauth_pending(conn) or self._blocked(conn, "node", "")
                        or self._blocked(conn, "assignment", ident)):
                    return None
                row = self._dispatch_candidate(conn, ident)
                if row is None:
                    return None
                try:
                    envelope = parse(row["envelope"])
                except ContractError:
                    envelope = None
                if (not isinstance(envelope, dict) or digest(row["envelope"]) != row["digest"]
                        or tuple(envelope.get(key) for key in SCOPE_FIELDS) != request.scope
                        or envelope.get("assignment_id") != ident or envelope.get("event_id") != row["event_id"]
                        or envelope.get("sequence") != row["sequence"]):
                    self._diagnose(conn, "assignment", ident, "outbox_scope_invalid")
                    return None
                timeout = self._reserve_stream(conn, stream)
                return (row, timeout) if timeout is not None else None

            # Commit is the authorization point. I/O and receipts are outside
            # this transaction; a later block cannot revoke an in-flight request.
            authorized = self.db.write(authorize)
            if authorized is None:
                continue
            row, timeout = authorized
            request = replace(request, total_timeout=timeout, connect_timeout=min(timeout, request.connect_timeout))
            try:
                response = self._call(request, self.cloud.send, row["envelope"])
            except TimeoutError:
                self._stream_failed(stream, event=row["event_id"])
                continue
            if not self._authenticated(request, response):
                self._stream_failed(stream, event=row["event_id"])
                if self._request() is None:
                    break
                continue
            if self._receipt(row, request, response):
                count += 1
            elif response.status == 409:
                if self._response_conflict(request, response, ident, row["sequence"]) == "gap":
                    self._stream_failed(stream, event=row["event_id"])
            elif response.status in (404, 422):
                self.diagnose("assignment", ident, "outbox_rejected")
            else:
                self._stream_failed(stream, retry_after=self._retry_after(response), event=row["event_id"])
        return count

    @staticmethod
    def _reconnect_observed(conn, generation):
        row = conn.execute("SELECT * FROM sync_auth").fetchone()
        verified_reconnect = row is not None and (row["detached"] or row["generation"] != generation)
        conn.execute("""INSERT INTO sync_auth(singleton,generation) VALUES(1,?)
            ON CONFLICT(singleton) DO UPDATE SET
            generation=max(coalesce(sync_auth.generation,excluded.generation),excluded.generation),detached=0""",
                     (generation,))
        return verified_reconnect

    def reconcile(self, *, reconnect=False):
        if self._request() is None:
            return
        with self.db.read() as conn:
            ids = [row[0] for row in conn.execute("SELECT assignment_id FROM assignment")]
        for ident in [None, *ids]:
            request = self._request()
            if request is None:
                break
            stream = "reconcile:" + (ident or "node")

            def reserve(conn):
                timeout = self._reserve_stream(conn, stream)
                return timeout, self._watermark_floor(self._reconcile_progress(conn))

            timeout, requested_floor = self.db.write(reserve)
            if timeout is None:
                continue
            request = replace(request, total_timeout=timeout, connect_timeout=min(timeout, request.connect_timeout))
            try:
                result = self._call(request, self.cloud.reconcile, ident)
            except TimeoutError:
                self._stream_failed(stream)
                continue
            if not self._authenticated(request, result):
                self._stream_failed(stream)
                continue
            if result.status == 409:
                if self._response_conflict(request, result, ident) == "gap":
                    self._stream_failed(stream)
                continue
            if result.status != 200:
                self._stream_failed(stream, retry_after=self._retry_after(result))
                continue
            try:
                with self.auth_gate:
                    if not self._matches(request, result):
                        continue
                    outcome = self.apply_projection(ident, result.body, reconnect=reconnect,
                                                    requested_floor=requested_floor)
                    if outcome in ("applied", "duplicate"):
                        def verified(conn):
                            conn.execute("DELETE FROM sync_stream WHERE stream=?", (stream,))
                            if ident is None:
                                conn.execute("""INSERT INTO sync_auth(singleton,generation) VALUES(1,?)
                                    ON CONFLICT(singleton) DO UPDATE SET generation=excluded.generation,
                                    reauth_required=0""", (request.credential_generation,))
                        self.db.write(verified)
                        if ident is None:
                            self.generation_floor = request.credential_generation
                    else:
                        self._stream_failed(stream)
                    if ident is None and outcome == "invalid":
                        break
            except ContractError:
                self._stream_failed(stream)
                self.diagnose("assignment" if ident else "node", ident or "reconcile", "reconcile_invalid")
        self.next_reconcile = self.clock.now() + self.timing.reconcile

    def work_once(self):
        """Resume admitted runs and claim accepted work using persisted gates."""
        self._ready()
        with self.db.read() as conn:
            work = list(conn.execute("""SELECT a.assignment_id,a.phase FROM assignment a
                                        WHERE a.phase IN ('accepted','running') AND NOT EXISTS (
                                          SELECT 1 FROM analysis_task t WHERE t.assignment_id=a.assignment_id)"""))
        for ident, phase in work:
            if phase == "running" or self.claim(ident):
                self.tick_worker(ident)
        if self.analysis is not None:
            self.analysis.work_once()

    def _ack_due(self):
        with self.db.read() as conn:
            record = conn.execute("SELECT observed,at FROM command_ack").fetchone()
            applied = conn.execute("SELECT applied FROM cursor").fetchone()[0]
        return ((record["observed"] is None or record["observed"] < applied)
                and (record["at"] is None or self.clock.now() - record["at"] >= self.timing.initial))

    def sync_once(self):
        if not self.sync_gate.acquire(blocking=False):
            return
        try:
            request = self._request()
            if request is None:
                return
            binding = (request.scope, request.credential_generation)
            reconnected = self.synced_binding != binding
            if reconnected or self.clock.now() >= self.next_poll or self.position()["round_id"] is not None:
                if not self.pull():
                    return
                self.synced_binding = binding
                self.next_poll = self.clock.now() + self.timing.reconcile
            if reconnected or self._ack_due():
                self.ack()
            self.dispatch()
            if reconnected or self.clock.now() >= self.next_reconcile:
                with self.auth_gate:
                    if self.cloud.binding() != binding or not self._binding_allowed(binding):
                        return
                    reconnect = reconnected and self.db.write(lambda conn: self._reconnect_observed(conn, binding[1]))
                    if reconnected:
                        self.generation_floor = binding[1]
                self.reconcile(reconnect=reconnect)
        finally:
            self.sync_gate.release()

    def diagnostics(self):
        data = {"state": self.state, "ready": self.state == "ready", "sync": "paused", "holds": 0,
                "pending": 0, "oldest_pending_seconds": 0, "backlog_alerts": 0, "recovery": []}
        if self.state not in ("ready", "recovery_required"):
            if self.db.invalid:
                self._stop_detached_workers()
                data["reason"] = "active_ledger_invalid"
            return data
        try:
            with self.db.read() as conn:
                counts = list(conn.execute("""SELECT assignment_id, count(*) AS total,min(created) AS oldest,
                    min(sequence) AS head_sequence FROM outbox WHERE receipt IS NULL GROUP BY assignment_id"""))
                now = self.clock.now()
                data.update({
                    "holds": conn.execute("SELECT count(*) FROM hold WHERE released IS NULL").fetchone()[0],
                    "pending": sum(r["total"] for r in counts),
                    "oldest_pending_seconds": max((max(0, now - r["oldest"]) for r in counts), default=0),
                    "backlog_alerts": sum(r["total"] >= self.timing.backlog or now - r["oldest"] >= self.timing.backlog_age
                                          for r in counts),
                    "pending_flows": [{"assignment_id": r["assignment_id"], "head_sequence": r["head_sequence"]}
                                      for r in counts],
                    "recovery": [dict(r) for r in conn.execute("""SELECT recovery_id,scope,subject,reason
                                 FROM recovery WHERE resolved IS NULL ORDER BY recovery_id""")],
                })
                binding = self.cloud.binding()
                if (self.state == "ready" and self._binding_allowed(binding)
                        and not self._blocked(conn, "node", "")):
                    data["sync"] = "available"
        except (LedgerError, ValueError, OSError, sqlite3.Error):
            self.state = "not_ready"
            if self.db.invalid:
                self._stop_detached_workers()
            return {"state": self.state, "ready": False, "sync": "paused",
                    "reason": "active_ledger_invalid" if self.db.invalid else "storage_unavailable",
                    "pending": 0, "recovery": []}
        return data
