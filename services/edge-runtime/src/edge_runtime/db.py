import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from .paths import Layout

HEAD = "edge_0002"
LEGACY = "edge_0001"
TABLES = set("alembic_version identity cursor command_ack task assignment inbox outbox file_record capture hold recovery runtime".split())


class LedgerError(RuntimeError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def no_fault(_):
    pass


def connect(path, *, read_only=False):
    suffix = "?mode=ro" if read_only else "?mode=rw"
    conn = sqlite3.connect(Path(path).as_uri() + suffix, uri=True, isolation_level=None, timeout=0.06)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if not read_only:
        conn.execute("PRAGMA synchronous=FULL")
    return conn


def durable_file(path):
    with path.open("rb") as handle:
        os.fsync(handle.fileno())


def hash_file(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def manifest_write(layout, data):
    name = f".manifest-{uuid4()}"
    fd = layout.open_file("db", name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(canonical(data))
        handle.flush()
        os.fsync(handle.fileno())
    db_fd = layout.fds["db"]
    os.replace(name, "upgrade-manifest.json", src_dir_fd=db_fd, dst_dir_fd=db_fd)
    os.fsync(db_fd)


def check_sidecars(layout):
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            fd = layout.open_file("db", layout.db.name + suffix)
        except FileNotFoundError:
            if not suffix:
                raise
        else:
            os.close(fd)


def migrate(path, target, fault=no_fault):
    engine = create_engine("sqlite://", creator=lambda: connect(path), poolclass=NullPool)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            cfg = Config()
            cfg.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
            cfg.attributes["connection"] = conn
            cfg.attributes["fault"] = fault
            fault("migration_before_ddl")
            command.upgrade(cfg, target)
            fault("migration_after_ddl")
    finally:
        engine.dispose()


def revision(conn):
    rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    if len(rows) != 1:
        raise LedgerError("invalid_schema_revision")
    return rows[0][0]


def validate(conn, expected, scope):
    if revision(conn) != expected:
        raise LedgerError("schema_mismatch")
    rows = conn.execute("SELECT tenant_id,site_id,edge_node_id FROM identity").fetchall()
    if len(rows) != 1:
        raise LedgerError("missing_runtime_identity")
    if tuple(rows[0]) != scope:
        raise LedgerError("identity_mismatch")
    if [r[0] for r in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise LedgerError("sqlite_integrity_failure")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise LedgerError("sqlite_foreign_key_failure")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    required = {"inbox_assignment", "outbox_due", "recovery_open"}
    if expected == HEAD:
        required.update(("outbox_pending", "file_stage"))
    if not TABLES <= tables or not required <= indexes:
        raise LedgerError("schema_objects_missing")


def ledger_issues(conn):
    cursor = conn.execute("SELECT * FROM cursor WHERE singleton=1").fetchone()
    inbox = list(conn.execute("SELECT sequence,envelope,digest FROM inbox ORDER BY sequence"))
    if (cursor is None or [r[0] for r in inbox] != list(range(1, len(inbox) + 1))
            or cursor["applied"] != len(inbox) or any(digest(r[1]) != r[2] for r in inbox)
            or (cursor["round_through"] is None) != (cursor["round_id"] is None)
            or (cursor["round_through"] is not None and cursor["round_through"] < cursor["applied"])):
        yield "node", "", "command_ledger_gap"
    for a in conn.execute("SELECT * FROM assignment"):
        rows = list(conn.execute("SELECT sequence,envelope,digest FROM outbox WHERE assignment_id=? ORDER BY sequence",
                                 (a["assignment_id"],)))
        if ([r[0] for r in rows] != list(range(1, len(rows) + 1)) or a["next_sequence"] != len(rows) + 1
                or any(digest(r[1]) != r[2] for r in rows)):
            yield "assignment", a["assignment_id"], "outbox_ledger_gap"
        if a["phase"] == "running" and (a["run_id"] is None or a["checkpoint"] is None):
            yield "assignment", a["assignment_id"], "execution_checkpoint_missing"
    for row in conn.execute("""SELECT f.assignment_id FROM file_record f LEFT JOIN capture c ON c.file_id=f.file_id
                               WHERE (f.state='available' AND (c.file_id IS NULL OR c.assignment_id<>f.assignment_id
                               OR c.capture_id<>f.capture_id)) OR (f.state<>'available' AND c.file_id IS NOT NULL)"""):
        yield "assignment", row[0], "file_fact_relation"


def open_manifest(layout, scope):
    try:
        fd = layout.open_file("db", "upgrade-manifest.json")
    except FileNotFoundError:
        return
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        meta = json.load(stream)
    if meta["state"] == "activated":
        return
    with closing(connect(layout.db, read_only=True)) as conn:
        current = revision(conn)
        if current == meta["target"] and hash_file(layout.db) == meta["candidate_hash"]:
            validate(conn, HEAD, scope)
            if any(ledger_issues(conn)):
                raise LedgerError("upgrade_target_invalid")
        else:
            raise LedgerError("upgrade_recovery_required")
    manifest_write(layout, {**meta, "state": "activated"})


def initialize(root, scope, now, *, target=HEAD):
    with Layout(root, create=True) as layout:
        if layout.db.exists():
            check_sidecars(layout)
            with closing(connect(layout.db, read_only=True)) as conn:
                validate(conn, HEAD, scope)
            return
        name = f"init-{uuid4()}.sqlite3"
        fd = layout.open_file("db", name, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        candidate = layout.db.parent / name
        migrate(candidate, target)
        with closing(connect(candidate)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT INTO identity VALUES(1,?,?,?,?,?,?, 'bound')", (str(uuid4()), *scope, now, target))
            conn.execute("INSERT INTO cursor(singleton) VALUES(1)")
            conn.execute("INSERT INTO command_ack(singleton) VALUES(1)")
            conn.execute("INSERT INTO runtime VALUES(1,1)")
            conn.commit()
            validate(conn, target, scope)
        durable_file(candidate)
        # No competing initializer can reach here under the directory lock.
        layout.check()
        os.replace(name, layout.db.name, src_dir_fd=layout.fds["db"], dst_dir_fd=layout.fds["db"])
        for fd in reversed(list(layout.fds.values())):
            os.fsync(fd)


def upgrade(root, scope, *, fault=no_fault, retry_prepared=False):
    with Layout(root) as layout:
        check_sidecars(layout)
        try:
            open_manifest(layout, scope)
        except LedgerError:
            if not retry_prepared:
                raise
            fd = layout.open_file("db", "upgrade-manifest.json")
            with os.fdopen(fd, "r", encoding="utf-8") as stream:
                meta = json.load(stream)
            with closing(connect(layout.db, read_only=True)) as conn:
                if revision(conn) != meta["source"] or hash_file(layout.db) != meta["source_hash"]:
                    raise LedgerError("upgrade_recovery_required") from None
            archived = f"prepared-{uuid4()}.json"
            os.rename("upgrade-manifest.json", archived, src_dir_fd=layout.fds["db"], dst_dir_fd=layout.fds["db"])
            os.fsync(layout.fds["db"])
        with closing(connect(layout.db)) as src:
            old = revision(src)
            if old not in (LEGACY, HEAD):
                raise LedgerError("schema_mismatch")
            validate(src, old, scope)
            if any(ledger_issues(src)):
                raise LedgerError("upgrade_source_invalid")
            if old == HEAD:
                return
            if src.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise LedgerError("wal_checkpoint_busy")
            src.execute("PRAGMA journal_mode=DELETE")
            operation = str(uuid4())
            snap = layout.db.parent / f"snapshot-{operation}.sqlite3"
            candidate = layout.db.parent / f"candidate-{operation}.sqlite3"
            for copy in (snap, candidate):
                os.close(layout.open_file("db", copy.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                with closing(connect(copy)) as dest:
                    src.backup(dest)
                    validate(dest, old, scope)
                durable_file(copy)
        migrate(candidate, HEAD, fault)
        with closing(connect(candidate, read_only=True)) as conn:
            validate(conn, HEAD, scope)
            if any(ledger_issues(conn)):
                raise LedgerError("upgrade_candidate_invalid")
            fault("migration_validate")
        durable_file(candidate)
        os.fsync(layout.fds["db"])
        meta = {"operation": operation, "source": old, "target": HEAD, "snapshot": snap.name,
                "snapshot_hash": hash_file(snap), "candidate": candidate.name,
                "source_hash": hash_file(layout.db), "candidate_hash": hash_file(candidate), "state": "prepared"}
        manifest_write(layout, meta)
        fault("migration_pre_replace")
        layout.check()
        os.replace(candidate.name, layout.db.name, src_dir_fd=layout.fds["db"], dst_dir_fd=layout.fds["db"])
        os.fsync(layout.fds["db"])
        fault("migration_post_replace")
        open_manifest(layout, scope)


class Repository:
    def __init__(self, layout, fault=no_fault, on_io_failure=no_fault):
        self.layout = layout
        self.fault = fault
        self.on_io_failure = on_io_failure

    @contextmanager
    def read(self):
        self.layout.check()
        with closing(connect(self.layout.db, read_only=True)) as conn:
            yield conn

    def write(self, action):
        self.layout.check()
        for attempt in range(4):
            try:
                with closing(connect(self.layout.db)) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    result = action(conn)
                    self.fault("db_before_commit")
                    conn.commit()
                    return result
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 255
                if code in (sqlite3.SQLITE_FULL, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CORRUPT):
                    self.on_io_failure(code)
                if code != sqlite3.SQLITE_BUSY or attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
