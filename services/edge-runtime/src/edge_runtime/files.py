import hashlib
import os
import sqlite3
import time
from uuid import uuid4

from .adapters import stamp
from .db import LedgerError, canonical
from .paths import publish_noreplace
from .protocol import capture_payload, parse, uuid_value


class FileIntegrityError(LedgerError):
    pass


def stored_file_capture(raw):
    """Decode local file intent metadata separately from the capture contract."""
    value = parse(raw)
    if "recording_run_id" in value:
        segment = value.get("recording_segment_id")
        return (capture_payload(value["capture"]), uuid_value(value["recording_run_id"]),
                value.get("recording_denied", False), uuid_value(segment) if segment is not None else None)
    return value, None, False, None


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

    @staticmethod
    def _digest(fd, size=None):
        with os.fdopen(os.dup(fd), "rb", buffering=0) as handle:
            if size is None:
                return hashlib.file_digest(handle, "sha256").hexdigest()
            digest = hashlib.sha256()
            while size:
                chunk = handle.read(min(size, 64 * 1024))
                if not chunk:
                    raise FileIntegrityError("file_size_mismatch")
                digest.update(chunk)
                size -= len(chunk)
            return digest.hexdigest()

    def _verify(self, directory, name, row, full, *, stats=None, max_bytes=None):
        fd = self.layout.open_file(directory, name)
        try:
            metadata = self._metadata(fd)
            if max_bytes is not None:
                actual_size = os.fstat(fd).st_size
                if actual_size > max_bytes:
                    raise FileIntegrityError("file_size_limit")
                if actual_size != row["expected_size"]:
                    raise FileIntegrityError("file_size_mismatch")
            hashed = full or metadata != row["verified_metadata"]
            if hashed:
                start = time.perf_counter()
                actual = self._digest(fd, row["expected_size"] if max_bytes is not None else None)
                if stats is not None:
                    stats["hashed"] += 1
                    stats["hash_seconds"] += time.perf_counter() - start
                if self._metadata(fd) != metadata:
                    raise FileIntegrityError("file_changed")
                if actual != row["expected_hash"]:
                    raise FileIntegrityError("file_digest_mismatch")
            if os.fstat(fd).st_size != row["expected_size"]:
                raise FileIntegrityError("file_size_mismatch")
            return metadata, hashed
        finally:
            os.close(fd)

    def _checkpoint(self, file_id, old, new, *, metadata, published=None):
        def apply(conn):
            cursor = conn.execute("""UPDATE file_record SET state=?,verified_metadata=?,published_at=coalesce(?,published_at)
                WHERE file_id=? AND state=?""", (new, metadata, published, file_id, old))
            if cursor.rowcount != 1:
                raise LedgerError("file_stage_conflict")
        self.db.write(apply)

    def stage(self, assignment_id, payload, content, *, recording_run_id=None, recording_segment_id=None):
        self.runtime._ready()
        payload = capture_payload(payload)
        if not isinstance(content, bytes):
            raise TypeError("content_must_be_bytes")
        def write(handle):
            pivot = len(content) // 2
            handle.write(content[:pivot])
            handle.flush()
            self.fault("file_during_write")
            handle.write(content[pivot:])

        return self._stage(
            assignment_id, payload, len(content), hashlib.sha256(content).hexdigest(), write,
            recording_run_id=recording_run_id, recording_segment_id=recording_segment_id,
        )

    def stage_stream(self, assignment_id, payload, source, *, size, sha256, run_id):
        """Stage a verified local source using the same publication ledger as recording."""
        self.runtime._ready()
        payload = capture_payload(payload)
        def write(handle):
            remaining = size
            while remaining:
                chunk = source.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise FileIntegrityError("import_source_changed")
                handle.write(chunk)
                if remaining == size:
                    handle.flush()
                    self.fault("file_during_write")
                remaining -= len(chunk)
            if source.read(1):
                raise FileIntegrityError("import_source_changed")

        return self._stage(assignment_id, payload, size, sha256, write,
                           recording_run_id=run_id, strict_conflict=True)

    def _stage(self, assignment_id, payload, size, expected, write, *,
               recording_run_id=None, recording_segment_id=None, strict_conflict=False):
        file_id = str(uuid4())
        intent_payload = payload
        if recording_run_id is not None:
            recording_run_id = uuid_value(recording_run_id)
            intent_payload = {"capture": payload, "recording_run_id": recording_run_id}
        if recording_segment_id is not None:
            if recording_run_id is None:
                raise LedgerError("recording_run_required")
            recording_segment_id = uuid_value(recording_segment_id)
            intent_payload["recording_segment_id"] = recording_segment_id
        serialized = canonical(intent_payload)
        def intent(conn):
            previous = conn.execute("SELECT * FROM file_record WHERE assignment_id=? AND capture_id=?",
                                    (assignment_id, payload["capture_id"])).fetchone()
            if previous:
                previous_payload, previous_run, denied, previous_segment = stored_file_capture(previous["payload"])
                if ((previous_payload, previous_run, previous_segment) != (payload, recording_run_id, recording_segment_id)
                        or previous["expected_hash"] != expected or previous["expected_size"] != size):
                    if recording_segment_id is not None:
                        raise LedgerError("recording_segment_conflict")
                    if strict_conflict:
                        raise LedgerError("import_capture_conflict")
                    self.runtime._diagnose(conn, "assignment", assignment_id, "capture_conflict")
                    return None
                return None if denied else (previous["file_id"], False)
            if conn.execute("SELECT 1 FROM capture WHERE assignment_id=? AND capture_id=?",
                            (assignment_id, payload["capture_id"])).fetchone():
                if strict_conflict:
                    raise LedgerError("import_capture_conflict")
                self.runtime._diagnose(conn, "assignment", assignment_id, "capture_conflict")
                return None
            a = self.runtime._assignment(conn, assignment_id)
            if recording_run_id is not None:
                if not self.runtime._recording_allowed(conn, a, recording_run_id):
                    return None
            elif not a or a["phase"] != "running" or not self.runtime._execution_allowed(conn, a):
                return None
            conn.execute("""INSERT INTO file_record(file_id,assignment_id,capture_id,payload,occurred_at,
                         task_version,expected_size,expected_hash,state) VALUES(?,?,?,?,?,?,?,?,'staging_intent')""",
                         (file_id, assignment_id, payload["capture_id"], serialized, stamp(self.runtime.clock),
                          a["cloud_task_version"], size, expected))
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
                write(handle)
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
            payload, recording_run_id, denied, _ = stored_file_capture(current["payload"])
            if denied:
                return None
            if recording_run_id is not None and current["state"] != "available":
                assignment = self.runtime._assignment(conn, current["assignment_id"])
                if not self.runtime._recording_allowed(conn, assignment, recording_run_id):
                    intent = {**parse(current["payload"]), "recording_denied": True}
                    conn.execute("UPDATE file_record SET payload=? WHERE file_id=?", (canonical(intent), current["file_id"]))
                    return None
            fact = self.runtime._capture(conn, current["assignment_id"], payload,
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

    def reference(self, file_id, *, max_bytes=None, report_integrity=False):
        self.runtime._ready()
        row = self._row(file_id)
        if not row or row["state"] != "available":
            return None
        with self.db.read() as conn:
            if self.runtime._blocked(conn, "assignment", row["assignment_id"]):
                return None
        try:
            if max_bytes is not None and row["expected_size"] > max_bytes:
                raise FileIntegrityError("file_size_limit")
            name = self._name(file_id)
            meta, _ = self._verify("objects", name, row, False, max_bytes=max_bytes)
            if meta != row["verified_metadata"]:
                raise FileIntegrityError("file_metadata_changed")
            fd = self.layout.open_file("objects", name)
            try:
                if self._metadata(fd) != meta:
                    raise FileIntegrityError("file_metadata_changed")
                return os.fdopen(fd, "rb")
            except BaseException:
                os.close(fd)
                raise
        except (OSError, LedgerError) as error:
            self._problem(row["assignment_id"], "file_unavailable")
            if report_integrity and isinstance(error, FileIntegrityError):
                raise
            return None

    def replay_recording(self, assignment_id, capture_id, segment_id, evidence):
        self.runtime._ready()
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM file_record WHERE assignment_id=? AND capture_id=?",
                               (assignment_id, capture_id)).fetchone()
        if row is None or stored_file_capture(row["payload"])[3] != segment_id:
            raise LedgerError("recording_segment_unknown")
        if row["expected_hash"] != evidence["sha256"] or row["expected_size"] != evidence["bytes"]:
            raise LedgerError("recording_segment_conflict")
        result = self.publish(row["file_id"])
        if result is None:
            raise LedgerError("recording_publish_refused")
        return row["file_id"], result

    def _file_exists(self, directory, name):
        try:
            os.stat(name, dir_fd=self.layout.fds[directory], follow_symlinks=False)
        except FileNotFoundError:
            return False
        return True

    def _audit_duplicate_objects(self, name, row, stats):
        assignment = row["assignment_id"]
        self._problem(assignment, "file_publish_collision")
        if row["state"] == "staging_intent":
            self._problem(assignment, "file_unverified")
        for directory, label in (("staging", "staging"), ("objects", "final")):
            try:
                meta, _ = self._verify(directory, name, row, True, stats=stats)
                if row["verified_metadata"] is not None and meta != row["verified_metadata"]:
                    raise FileIntegrityError("file_metadata_changed")
            except (OSError, LedgerError, ValueError) as exc:
                self._problem(assignment, f"{label}_{self._scan_reason(exc)}")

    @staticmethod
    def _scan_reason(exc):
        if isinstance(exc, LedgerError):
            return str(exc)
        if isinstance(exc, FileNotFoundError):
            return "file_missing"
        return "file_path_unavailable"

    def scan(self, clean, *, exhaustive=False, recover=None):
        if recover is None:
            recover = not exhaustive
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
                state = row["state"]
                staged = self._file_exists("staging", name)
                if staged and self._file_exists("objects", name):
                    known["staging"].add(name)
                    known["objects"].add(name)
                    self._audit_duplicate_objects(name, row, stats)
                    blocked.add(row["assignment_id"])
                    continue
                if state == "available":
                    full = exhaustive or not clean or row["assignment_id"] in blocked
                    meta, hashed = self._verify("objects", name, row, full, stats=stats)
                    if meta != row["verified_metadata"]:
                        raise FileIntegrityError("file_metadata_changed")
                    if not hashed:
                        stats["metadata_seconds"] += time.perf_counter() - started
                        stats["metadata"] += 1
                    continue
                directory = "objects" if state == "published" else "staging"
                if state == "staged_verified" and not staged:
                    directory = "objects"
                try:
                    meta, _ = self._verify(directory, name, row, True, stats=stats)
                    if state != "staging_intent" and meta != row["verified_metadata"]:
                        raise FileIntegrityError("file_metadata_changed")
                finally:
                    if state == "staging_intent":
                        self._problem(row["assignment_id"], "file_unverified")
                if recover and state != "staging_intent" and row["assignment_id"] not in blocked:
                    if state == "staged_verified":
                        self._publish(row, recovering=True)
                        row = self._row(row["file_id"])
                    self._available(row)
                    stats["recovery_seconds"] += time.perf_counter() - started
            except (OSError, LedgerError, ValueError) as exc:
                self._problem(row["assignment_id"], self._scan_reason(exc))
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
