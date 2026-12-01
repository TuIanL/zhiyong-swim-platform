import math
import random
import sqlite3
from contextlib import ExitStack, closing
from uuid import uuid4

from .adapters import DeterministicWorker, IsolatedTiming, Request, SystemClock, stamp
from .db import HEAD, LedgerError, Repository, canonical, check_sidecars, connect, digest, ledger_issues, no_fault, open_manifest, validate
from .files import FileStore
from .paths import Layout
from .protocol import (ACCEPTED, ASSIGNED, CAPTURED, FINISHED, SCOPE_FIELDS, ContractError,
                       capture_payload, command_envelope, fingerprinted, integer, page, parse, uuid_value)

TERMINALS = ("completed", "failed", "stopped_by_cancel")
CLOUD_STATES = ("assigned", "accepted", "completed", "failed", "cancelled")


class Runtime:
    def __init__(self, root, scope, cloud, *, clock=None, worker=None, rng=None, fault=no_fault):
        self.root = root
        self.scope = tuple(uuid_value(value) for value in scope)
        if len(self.scope) != 3:
            raise ValueError("invalid_binding")
        self.cloud = cloud
        self.clock = clock if clock is not None else SystemClock()
        self.worker = worker if worker is not None else DeterministicWorker()
        self.rng = rng if rng is not None else random.Random()
        self.fault = fault
        self.timing = IsolatedTiming()
        self.state = "uninitialized"
        self.stack = ExitStack()
        self.next_reconcile = 0
        self.next_poll = 0
        self.rejected_binding = None
        self.synced_binding = None
        self.caught_up_binding = None

    def __enter__(self):
        try:
            self.layout = self.stack.enter_context(Layout(self.root))
            check_sidecars(self.layout)
            open_manifest(self.layout, self.scope)
            self.db = Repository(self.layout, self.fault, self._io_failure)
            with self.db.read() as conn:
                validate(conn, HEAD, self.scope)
                clean = bool(conn.execute("SELECT clean FROM runtime").fetchone()[0])
                issues = list(ledger_issues(conn))
            self.state = "recovering"
            with closing(connect(self.layout.db)) as conn:
                if conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                    raise LedgerError("wal_unavailable")
            def begin(conn):
                conn.execute("UPDATE runtime SET clean=0")
                for scope, subject, reason in issues:
                    self._diagnose(conn, scope, subject, reason)
            self.db.write(begin)
            self.files = FileStore(self)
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
            if kind is None and self.state == "ready":
                self.db.write(lambda conn: conn.execute("UPDATE runtime SET clean=1"))
        finally:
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

    def _ready(self):
        if self.state != "ready":
            raise LedgerError("runtime_not_ready")
        try:
            self.layout.check()
        except (ValueError, OSError):
            self.state = "not_ready"
            raise LedgerError("storage_unavailable") from None

    def _request(self):
        self._ready()
        binding = self.cloud.binding()
        if binding is None or tuple(binding[0]) != self.scope or binding == self.rejected_binding:
            self.synced_binding = None
            self.caught_up_binding = None
            return None
        return Request(str(uuid4()), self.scope, binding[1], self.timing.connect, self.timing.request)

    def _matches(self, request, response):
        return (response.request_id == request.request_id and tuple(response.scope) == request.scope
                and self.cloud.binding() == (request.scope, request.credential_generation))

    def position(self):
        with self.db.read() as conn:
            return dict(conn.execute("SELECT * FROM cursor WHERE singleton=1").fetchone())

    def pull(self):
        request = self._request()
        if request is None:
            return False
        pos = self.position()
        with self.db.read() as conn:
            if self._blocked(conn, "node", ""):
                return False
        self.caught_up_binding = None
        now = self.clock.now()
        if pos["empty_next"] is not None and now < pos["empty_next"]:
            return False
        try:
            response = self.cloud.commands(request, pos["applied"], pos["round_through"])
        except TimeoutError:
            self._pull_backoff()
            return False
        if not self._matches(request, response):
            return False
        if response.status == 401:
            self.rejected_binding = (request.scope, request.credential_generation)
            self.synced_binding = None
            return False
        if response.status == 429 or response.status >= 500:
            self._pull_backoff(retry_after=self._retry_after(response))
            return False
        if response.status != 200:
            self.diagnose("node", "", "command_fetch_rejected")
            return False
        complete = self.receive_page(response.body, pos["applied"], pos["round_id"], request)
        if complete:
            self.caught_up_binding = self.cloud.binding()
        return complete

    def _pull_backoff(self, *, gap=False, retry_after=None):
        def update(conn):
            cursor = conn.execute("SELECT * FROM cursor").fetchone()
            now = self.clock.now()
            first = cursor["empty_since"] if cursor["empty_since"] is not None else now
            failures = cursor["empty_count"] + 1
            exhausted = failures >= self.timing.attempts or now - first >= self.timing.budget
            if gap and exhausted:
                self._diagnose(conn, "node", "", "command_page_no_progress")
            delay = self.timing.delay(failures, self.rng, retry_after)
            conn.execute("UPDATE cursor SET empty_count=?,empty_since=?,empty_next=?",
                         (0 if exhausted and not gap else failures,
                          None if exhausted and not gap else first,
                          now + (max(self.timing.cooldown, delay) if exhausted else min(delay, self.timing.budget) if retry_after is None else delay)))
        self.db.write(update)

    def receive_page(self, raw, after, round_id, request):
        """Apply only a response already associated with this authenticated request."""
        self._ready()
        if request.scope != self.scope or self.cloud.binding() != (request.scope, request.credential_generation):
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
            self._pull_backoff(gap=True)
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
        target = self.position()["applied"]
        self.db.write(lambda conn: conn.execute("UPDATE command_ack SET attempted=?,at=?", (target, self.clock.now())))
        try:
            response = self.cloud.ack(request, target)
        except TimeoutError:
            return False
        if self._matches(request, response) and response.status == 401:
            self.rejected_binding = (request.scope, request.credential_generation)
            self.synced_binding = self.caught_up_binding = None
        if not self._matches(request, response) or response.status != 200:
            return False
        try:
            if not isinstance(response.body, dict) or response.body.keys() != {"acked_through"}:
                return False
            observed = integer(response.body["acked_through"], 0)
        except ContractError:
            return False
        self.db.write(lambda conn: conn.execute("UPDATE command_ack SET observed=?", (observed,)))
        return True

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
                                  "sequence": seq, "occurred_at": occurred or stamp(self.clock), "payload": payload})
        if conn.execute("UPDATE assignment SET next_sequence=? WHERE assignment_id=? AND next_sequence=?",
                        (seq + 1, a["assignment_id"], seq)).rowcount != 1:
            raise LedgerError("sequence_conflict")
        conn.execute("""INSERT INTO outbox(event_id,assignment_id,sequence,kind,envelope,digest,created)
                        VALUES(?,?,?,?,?,?,?)""", (event, a["assignment_id"], seq, kind, envelope, digest(envelope), self.clock.now()))
        return event, seq

    def _execution_allowed(self, conn, a):
        return (not a["cancelled"] and not conn.execute("SELECT 1 FROM hold WHERE released IS NULL").fetchone()
                and not self._blocked(conn, "assignment", a["assignment_id"]))

    def accept(self, assignment_id):
        request = self._request()
        if request is None or self.caught_up_binding != (request.scope, request.credential_generation):
            return False
        def apply(conn):
            assignment = self._assignment(conn, assignment_id)
            if not assignment or assignment["phase"] != "pending_acceptance":
                return False
            row = conn.execute("SELECT * FROM cursor").fetchone()
            if (not row["caught_up"] or row["round_id"] is not None or self._blocked(conn, "node", "")
                    or not self._execution_allowed(conn, assignment)):
                return False
            conn.execute("UPDATE assignment SET phase='accepted' WHERE assignment_id=?", (assignment_id,))
            return self._event(conn, assignment, ACCEPTED, {})
        return self.db.write(apply)

    def claim(self, assignment_id):
        self._ready()
        def apply(conn):
            a = self._assignment(conn, assignment_id)
            if not a or a["phase"] != "accepted" or not self._execution_allowed(conn, a):
                return None
            run_id = str(uuid4())
            conn.execute("UPDATE assignment SET phase='running',run_id=?,checkpoint=0 WHERE assignment_id=?",
                         (run_id, assignment_id))
            return run_id
        return self.db.write(apply)

    def tick_worker(self, assignment_id):
        self._ready()
        with self.db.read() as conn:
            a = self._assignment(conn, assignment_id)
            if not a or a["phase"] != "running" or self._blocked(conn, "assignment", assignment_id):
                return None
            safety = bool(conn.execute("SELECT 1 FROM hold WHERE released IS NULL").fetchone())
        result = self.worker.step(a["run_id"], a["checkpoint"], stop=bool(a["cancelled"] or safety))
        def commit(conn):
            latest = self._assignment(conn, assignment_id)
            if (latest["phase"] != "running" or latest["run_id"] != result.run_id
                    or latest["checkpoint"] != a["checkpoint"] or self._blocked(conn, "assignment", assignment_id)):
                return None
            if type(result.position) is not int or result.position < a["checkpoint"]:
                self._diagnose(conn, "assignment", assignment_id, "execution_checkpoint_invalid")
                return None
            conn.execute("UPDATE assignment SET checkpoint=? WHERE assignment_id=?", (result.position, assignment_id))
            if a["cancelled"] and latest["cancelled"] and result.stopped:
                conn.execute("UPDATE assignment SET phase='stopped_by_cancel' WHERE assignment_id=?", (assignment_id,))
                self._event(conn, latest, FINISHED, {"outcome": "stopped_by_cancel"})
            return result
        return self.db.write(commit)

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
        return self.db.write(apply)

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

    def resolve(self, recovery_id, actor, justification, check):
        if not actor or not justification:
            return False
        start = self.clock.now()
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM recovery WHERE recovery_id=? AND resolved IS NULL", (recovery_id,)).fetchone()
        if not row or not check(dict(row)) or self.clock.now() - start >= self.timing.operator_budget:
            return False
        def apply(conn):
            if any(issue[:2] == (row["scope"], row["subject"]) for issue in ledger_issues(conn)):
                return False
            if self.clock.now() - start >= self.timing.operator_budget:
                return False
            updated = conn.execute("""UPDATE recovery SET resolved=?,actor=?,justification=?
                WHERE recovery_id=? AND resolved IS NULL""", (self.clock.now(), actor, justification, recovery_id)).rowcount == 1
            if updated and row["scope"] == "assignment" and not self._blocked(conn, row["scope"], row["subject"]):
                conn.execute("""UPDATE outbox SET failures=0,first_attempt=NULL,paused=0,next_attempt=max(not_before,?)
                    WHERE assignment_id=? AND receipt IS NULL""", (self.clock.now(), row["subject"]))
            return updated
        return self.db.write(apply)

    def apply_projection(self, assignment_id, body):
        self._ready()
        if not isinstance(body, dict) or body.keys() != {
            "command_head", "acked_through", "assignment_id", "task_version", "projection_revision", "status", "next_edge_seq"
        } or body["assignment_id"] != assignment_id or body["status"] not in CLOUD_STATES:
            raise ContractError("reconcile_fields")
        uuid_value(assignment_id)
        revision = integer(body["projection_revision"])
        task_version = integer(body["task_version"])
        integer(body["command_head"], 0)
        integer(body["acked_through"], 0)
        integer(body["next_edge_seq"])
        status = body["status"]
        def apply(conn):
            a = self._assignment(conn, assignment_id)
            if a is None:
                raise ContractError("reconcile_scope")
            old = a["cloud_projection_revision"]
            if old is not None and revision < old:
                return "stale"
            if old == revision and (status, task_version) == (a["cloud_task_status"], a["projection_task_version"]):
                return "duplicate"
            if old == revision or task_version < max(a["cloud_task_version"], a["projection_task_version"] or 0):
                self._diagnose(conn, "assignment", assignment_id, "cloud_projection_conflict")
                return "conflict"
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

    def _attempt_failed(self, row, *, started, retry_after=None, permanent=None):
        def update(conn):
            if permanent:
                self._diagnose(conn, "assignment", row["assignment_id"], permanent)
                return
            now = self.clock.now()
            first = row["first_attempt"] if row["first_attempt"] is not None else started
            failures = row["failures"] if row["paused"] else row["failures"] + 1
            wait = self.timing.delay(failures, self.rng, retry_after)
            exhausted = row["paused"] or failures >= self.timing.attempts or now - first + wait > self.timing.budget
            if exhausted:
                wait = max(wait, self.timing.cooldown)
            conn.execute("""UPDATE outbox SET failures=?,first_attempt=?,next_attempt=?,paused=?,not_before=?
                WHERE event_id=? AND receipt IS NULL""", (failures, first, now + wait, int(exhausted), now + (retry_after or 0), row["event_id"]))
        self.db.write(update)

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
            if current["receipt"] is not None:
                return current["receipt"] == value
            conn.execute("UPDATE outbox SET receipt=? WHERE event_id=?", (value, row["event_id"]))
            return True
        return self.db.write(acknowledge)

    def dispatch(self):
        request = self._request()
        if request is None:
            return 0
        with self.db.read() as conn:
            pending = list(conn.execute("""SELECT o.* FROM outbox o WHERE o.receipt IS NULL AND o.next_attempt<=?
                AND NOT EXISTS(SELECT 1 FROM recovery r WHERE r.scope='assignment' AND r.subject=o.assignment_id AND r.resolved IS NULL)
                AND NOT EXISTS(SELECT 1 FROM outbox prev WHERE prev.assignment_id=o.assignment_id AND prev.receipt IS NULL
                               AND prev.sequence<o.sequence) ORDER BY o.created,o.event_id""", (self.clock.now(),)))
        count = 0
        for row in pending:
            request = self._request()
            if request is None:
                break
            started = self.clock.now()
            try:
                response = self.cloud.send(request, row["envelope"])
            except TimeoutError:
                self._attempt_failed(row, started=started)
                continue
            if not self._matches(request, response):
                self._attempt_failed(row, started=started)
                continue
            if response.status == 401:
                self.rejected_binding = (request.scope, request.credential_generation)
                self.synced_binding = None
                break
            if self._receipt(row, request, response):
                count += 1
            elif response.status in (404, 409, 422):
                self._attempt_failed(row, started=started, permanent="outbox_rejected")
            else:
                self._attempt_failed(row, started=started, retry_after=self._retry_after(response))
        return count

    def reconcile(self):
        request = self._request()
        if request is None:
            return
        with self.db.read() as conn:
            ids = [row[0] for row in conn.execute("SELECT assignment_id FROM assignment")]
        for ident in ids:
            request = self._request()
            if request is None:
                break
            try:
                result = self.cloud.reconcile(request, ident)
            except TimeoutError:
                continue
            if self._matches(request, result) and result.status == 200:
                try:
                    applied = self.apply_projection(ident, result.body)
                except ContractError:
                    self.diagnose("assignment", ident, "reconcile_invalid")
                    continue
                if applied in ("applied", "duplicate"):
                    # A valid reconcile may reopen a spent retry budget, but never
                    # verifies an event or overrides a server Retry-After deadline.
                    self.db.write(lambda conn: conn.execute("""UPDATE outbox SET failures=0,first_attempt=NULL,paused=0,next_attempt=max(not_before,?)
                        WHERE assignment_id=? AND receipt IS NULL AND paused=1""", (self.clock.now(), ident)))
        self.next_reconcile = self.clock.now() + self.timing.reconcile

    def work_once(self):
        """Resume admitted runs and claim accepted work using persisted gates."""
        self._ready()
        with self.db.read() as conn:
            work = list(conn.execute("SELECT assignment_id,phase FROM assignment WHERE phase IN ('accepted','running')"))
        for ident, phase in work:
            if phase == "running" or self.claim(ident):
                self.tick_worker(ident)

    def _ack_due(self):
        with self.db.read() as conn:
            record = conn.execute("SELECT observed,at FROM command_ack").fetchone()
            applied = conn.execute("SELECT applied FROM cursor").fetchone()[0]
        return ((record["observed"] is None or record["observed"] < applied)
                and (record["at"] is None or self.clock.now() - record["at"] >= self.timing.initial))

    def sync_once(self):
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
            self.reconcile()

    def diagnostics(self):
        data = {"state": self.state, "ready": self.state == "ready", "sync": "paused", "holds": 0,
                "pending": 0, "oldest_pending_seconds": 0, "backlog_alerts": 0, "recovery": []}
        if self.state not in ("ready", "recovery_required"):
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
                if (self.state == "ready" and binding is not None and tuple(binding[0]) == self.scope
                        and binding != self.rejected_binding and not self._blocked(conn, "node", "")):
                    data["sync"] = "available"
        except (ValueError, OSError, sqlite3.Error):
            self.state = "not_ready"
            data.update(state=self.state, ready=False)
        return data
