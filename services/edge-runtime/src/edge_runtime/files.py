import hashlib
import os
import sqlite3
import time
from uuid import uuid4

from .adapters import stamp
from .db import LedgerError, canonical
from .paths import publish_noreplace
from .protocol import capture_payload, parse, uuid_value


class FileStore:
    def __init__(self, runtime):
        self.runtime = runtime
        self.db = runtime.db
        self.layout = runtime.layout
        self.fault = runtime.fault

    def _row(self, file_id):
        with self.db.read() as conn:
            return conn.execute("SELECT * FROM file_record WHERE file_id=?", (file_id,)).fetchone()

    @staticmethod
    def _name(file_id):
        return uuid_value(file_id) + ".media"

    @staticmethod
    def _metadata(fd):
        s = os.fstat(fd)
        return canonical([s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino, s.st_mode & 0o777])

    def _verify(self, directory, name, row, full):
        fd = self.layout.open_file(directory, name)
        try:
            metadata = self._metadata(fd)
            if os.fstat(fd).st_size != row["expected_size"]:
                raise LedgerError("file_size_mismatch")
            if full or metadata != row["verified_metadata"]:
                with os.fdopen(os.dup(fd), "rb") as handle:
                    if hashlib.file_digest(handle, "sha256").hexdigest() != row["expected_hash"]:
                        raise LedgerError("file_digest_mismatch")
                if self._metadata(fd) != metadata:
                    raise LedgerError("file_changed")
                return metadata, True
            return metadata, False
        finally:
            os.close(fd)

    def _checkpoint(self, file_id, old, new, *, metadata, published=None):
        def apply(conn):
            cursor = conn.execute("""UPDATE file_record SET state=?,verified_metadata=?,published_at=coalesce(?,published_at)
                WHERE file_id=? AND state=?""", (new, metadata, published, file_id, old))
            if cursor.rowcount != 1:
                raise LedgerError("file_stage_conflict")
        self.db.write(apply)

    def stage(self, assignment_id, payload, content):
        self.runtime._ready()
        payload = capture_payload(payload)
        if not isinstance(content, bytes):
            raise TypeError("content_must_be_bytes")
        file_id = str(uuid4())
        expected = hashlib.sha256(content).hexdigest()
        serialized = canonical(payload)
        def intent(conn):
            a = self.runtime._assignment(conn, assignment_id)
            if not a or a["phase"] != "running" or not self.runtime._execution_allowed(conn, a):
                return None
            previous = conn.execute("SELECT * FROM file_record WHERE assignment_id=? AND capture_id=?",
                                    (assignment_id, payload["capture_id"])).fetchone()
            if previous:
                if previous["payload"] != serialized or previous["expected_hash"] != expected:
                    self.runtime._diagnose(conn, "assignment", assignment_id, "capture_conflict")
                    return None
                return previous["file_id"], False
            if conn.execute("SELECT 1 FROM capture WHERE assignment_id=? AND capture_id=?",
                            (assignment_id, payload["capture_id"])).fetchone():
                self.runtime._diagnose(conn, "assignment", assignment_id, "capture_conflict")
                return None
            conn.execute("""INSERT INTO file_record(file_id,assignment_id,capture_id,payload,occurred_at,
                         task_version,expected_size,expected_hash,state) VALUES(?,?,?,?,?,?,?,?,'staging_intent')""",
                         (file_id, assignment_id, payload["capture_id"], serialized, stamp(self.runtime.clock),
                          a["cloud_task_version"], len(content), expected))
            return file_id, True
        try:
            result = self.db.write(intent)
        except sqlite3.Error:
            self.runtime.state = "not_ready"
            raise
        if not result:
            return None
        file_id, created = result
        if not created:
            return file_id
        name = self._name(file_id)
        try:
            fd = self.layout.open_file("staging", name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            with os.fdopen(fd, "wb") as handle:
                pivot = len(content) // 2
                handle.write(content[:pivot])
                handle.flush()
                self.fault("file_during_write")
                handle.write(content[pivot:])
                handle.flush()
                self.fault("stage_fsync")
                os.fsync(handle.fileno())
            os.fsync(self.layout.fds["staging"])
            meta, _ = self._verify("staging", name, self._row(file_id), True)
            self._checkpoint(file_id, "staging_intent", "staged_verified", metadata=meta)
        except (OSError, LedgerError, sqlite3.Error):
            self._problem(assignment_id, "file_staging_failed")
            raise
        return file_id

    def _problem(self, assignment_id, reason):
        try:
            self.runtime.diagnose("assignment", assignment_id, reason)
        except (OSError, sqlite3.Error, ValueError):
            self.runtime.state = "not_ready"
            raise

    def _publish(self, row, *, recovering):
        file_id = row["file_id"]
        name = self._name(file_id)
        self.layout.check()
        staging_fd, final_fd = (self.layout.fds[k] for k in ("staging", "objects"))
        already_renamed = False
        if recovering:
            try:
                self._verify("objects", name, row, True)
            except FileNotFoundError:
                pass
            else:
                # A matching hash alone is not evidence of a successful rename.
                # A surviving staging entry means the target could be a collision.
                try:
                    os.stat(name, dir_fd=staging_fd, follow_symlinks=False)
                except FileNotFoundError:
                    final = self.layout.open_file("objects", name)
                    try:
                        if self._metadata(final) != row["verified_metadata"]:
                            raise LedgerError("file_publish_identity_mismatch")
                    finally:
                        os.close(final)
                    already_renamed = True
                else:
                    raise LedgerError("file_publish_collision")
        if not already_renamed:
            meta, _ = self._verify("staging", name, row, True)
            if meta != row["verified_metadata"]:
                raise LedgerError("file_stage_identity_mismatch")
            self.fault("file_pre_rename")
            publish_noreplace(staging_fd, name, final_fd, name)
        fd = self.layout.open_file("objects", name)
        try:
            if self._metadata(fd) != row["verified_metadata"]:
                raise LedgerError("file_publish_identity_mismatch")
            self.fault("file_final_fsync")
            os.fsync(fd)
            self.fault("file_staging_dir_fsync")
            os.fsync(staging_fd)
            self.fault("file_objects_dir_fsync")
            os.fsync(final_fd)
            self.fault("file_pre_published")
            self._checkpoint(file_id, "staged_verified", "published", metadata=self._metadata(fd),
                             published=stamp(self.runtime.clock))
        finally:
            os.close(fd)
        self.fault("file_after_published")

    def _available(self, row):
        name = self._name(row["file_id"])
        meta, _ = self._verify("objects", name, row, True)
        if meta != row["verified_metadata"]:
            raise LedgerError("file_publish_identity_mismatch")
        def commit(conn):
            current = conn.execute("SELECT * FROM file_record WHERE file_id=?", (row["file_id"],)).fetchone()
            fact = self.runtime._capture(conn, current["assignment_id"], parse(current["payload"]),
                                         file_id=current["file_id"], occurred=current["occurred_at"],
                                         version=current["task_version"])
            if not fact:
                return None
            if current["state"] == "published":
                conn.execute("UPDATE file_record SET state='available' WHERE file_id=?", (row["file_id"],))
                self.fault("file_pre_available")
            return fact
        result = self.db.write(commit)
        if result:
            self.fault("file_after_available")
        return result

    def publish(self, file_id):
        self.runtime._ready()
        row = self._row(file_id)
        if row is None or row["state"] == "staging_intent":
            return None
        try:
            if row["state"] == "staged_verified":
                self._publish(row, recovering=False)
                row = self._row(file_id)
            return self._available(row)
        except (OSError, LedgerError, sqlite3.Error) as exc:
            if isinstance(exc, sqlite3.Error):
                self.runtime.state = "not_ready"
            self._problem(row["assignment_id"], "file_publish_failed")
            raise

    def reference(self, file_id):
        self.runtime._ready()
        row = self._row(file_id)
        if not row or row["state"] != "available":
            return None
        with self.db.read() as conn:
            if self.runtime._blocked(conn, "assignment", row["assignment_id"]):
                return None
        try:
            name = self._name(file_id)
            meta, _ = self._verify("objects", name, row, False)
            if meta != row["verified_metadata"]:
                raise LedgerError("file_metadata_changed")
            fd = self.layout.open_file("objects", name)
            if self._metadata(fd) != meta:
                os.close(fd)
                raise LedgerError("file_metadata_changed")
            return os.fdopen(fd, "rb")
        except (OSError, LedgerError):
            self._problem(row["assignment_id"], "file_unavailable")
            return None

    def scan(self, clean, *, exhaustive=False):
        begin = time.perf_counter()
        with self.db.read() as conn:
            rows = list(conn.execute("SELECT * FROM file_record"))
            blocked = {x[0] for x in conn.execute("SELECT subject FROM recovery WHERE resolved IS NULL AND scope='assignment'")}
        stats = {"files": len(rows), "bytes": sum(row["expected_size"] for row in rows),
                 "hashed": 0, "metadata": 0, "orphans": 0, "db_seconds": time.perf_counter()-begin,
                 "hash_seconds": 0.0, "metadata_seconds": 0.0, "recovery_seconds": 0.0}
        known = {"staging": set(), "objects": set()}
        for row in rows:
            name = self._name(row["file_id"])
            if row["state"] in ("staging_intent", "staged_verified"):
                known["staging"].add(name)
            if row["state"] != "staging_intent":
                known["objects"].add(name)
            started = time.perf_counter()
            try:
                if row["state"] == "staging_intent":
                    self._problem(row["assignment_id"], "file_unverified")
                elif row["state"] == "available":
                    meta, hashed = self._verify("objects", name, row, exhaustive or not clean or row["assignment_id"] in blocked)
                    if meta != row["verified_metadata"]:
                        raise LedgerError("file_metadata_changed")
                    kind = "hash" if hashed else "metadata"
                    stats[kind + "_seconds"] += time.perf_counter() - started
                    stats["hashed" if hashed else "metadata"] += 1
                else:
                    # A previously diagnosed file requires explicit operator review.
                    if row["assignment_id"] not in blocked:
                        if row["state"] == "staged_verified":
                            self._publish(row, recovering=True)
                            row = self._row(row["file_id"])
                        self._available(row)
                    stats["recovery_seconds"] += time.perf_counter() - started
            except (OSError, LedgerError, ValueError):
                self._problem(row["assignment_id"], "file_recovery_required")
        for directory, allowed in known.items():
            for name in set(os.listdir(self.layout.fds[directory])) - allowed:
                # Keep all bytes in place and store only a stable, opaque locator.
                locator = hashlib.sha256(os.fsencode(directory + "/" + name)).hexdigest()[:16]
                self.runtime.diagnose("node", locator, "orphan_file")
                stats["orphans"] += 1
        stats["scan_seconds"] = time.perf_counter() - begin
        self.stats = stats
        return stats
