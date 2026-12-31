import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from .paths import Layout, publish_noreplace

HEAD = "edge_0004"
BASELINE = "edge_0003"
PREVIOUS = "edge_0002"
LEGACY = "edge_0001"
REVISIONS = (LEGACY, PREVIOUS, BASELINE, HEAD)
UPGRADE_PAIRS = {(source, target) for index, source in enumerate(REVISIONS) for target in REVISIONS[index + 1:]}



class LedgerError(RuntimeError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def no_fault(_):
    pass


def connect(path, *, read_only=False, immutable=False):
    suffix = "?mode=ro" if read_only else "?mode=rw"
    if immutable:
        suffix += "&immutable=1"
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


def migrate_connection(conn, target, fault):
    conn.exec_driver_sql("BEGIN IMMEDIATE")
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    cfg.attributes["connection"] = conn
    cfg.attributes["fault"] = fault
    fault("migration_before_ddl")
    command.upgrade(cfg, target)
    fault("migration_after_ddl")


def migrate(path, target, fault=no_fault):
    engine = create_engine("sqlite://", creator=lambda: connect(path), poolclass=NullPool)
    try:
        with engine.begin() as conn:
            migrate_connection(conn, target, fault)
    finally:
        engine.dispose()


SCHEMA_SQL = """SELECT type,name,tbl_name,sql FROM sqlite_master
                WHERE substr(name,1,7) <> 'sqlite_' ORDER BY type,name"""


@lru_cache(maxsize=len(REVISIONS))
def expected_schema(target):
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            migrate_connection(conn, target, no_fault)
            return tuple(tuple(r) for r in conn.exec_driver_sql(SCHEMA_SQL))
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
    if tuple(tuple(r) for r in conn.execute(SCHEMA_SQL)) != expected_schema(expected):
        raise LedgerError("schema_structure_mismatch")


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
    for row in conn.execute("""SELECT c.assignment_id FROM capture c JOIN outbox o ON o.event_id=c.event_id
                             WHERE o.assignment_id<>c.assignment_id OR o.kind<>'capture.recorded'"""):
        yield "assignment", row[0], "capture_event_relation"
    for row in conn.execute("""SELECT f.assignment_id FROM file_record f LEFT JOIN capture c ON c.file_id=f.file_id
                               WHERE (f.state='available' AND (c.file_id IS NULL OR c.assignment_id<>f.assignment_id
                               OR c.capture_id<>f.capture_id)) OR (f.state<>'available' AND c.file_id IS NOT NULL)
                               OR (f.state<>'available' AND EXISTS(SELECT 1 FROM capture x
                                   WHERE x.assignment_id=f.assignment_id AND x.capture_id=f.capture_id))"""):
        yield "assignment", row[0], "file_fact_relation"


def read_manifest(layout):
    try:
        fd = layout.open_file("db", "upgrade-manifest.json")
    except FileNotFoundError:
        return None
    try:
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            meta = json.load(stream)
        operation = meta["operation"]
        if (str(UUID(operation)) != operation or (meta["source"], meta["target"]) not in UPGRADE_PAIRS
                or meta["state"] not in ("prepared", "activated")
                or meta["snapshot"] != f"snapshot-{operation}.sqlite3"
                or meta["candidate"] != f"candidate-{operation}.sqlite3"
                or any(not re.fullmatch(r"[a-f0-9]{64}", meta[k])
                       for k in ("snapshot_hash", "source_hash", "candidate_hash"))):
            raise ValueError("invalid_upgrade_manifest")
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise LedgerError("upgrade_manifest_invalid") from exc
    return meta


def checked_hash(layout, name):
    with os.fdopen(layout.open_file("db", name), "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def runtime_identity(conn):
    rows = conn.execute("SELECT runtime_instance_id,tenant_id,site_id,edge_node_id FROM identity").fetchall()
    if len(rows) != 1:
        raise LedgerError("identity_mismatch")
    return tuple(rows[0])


def upgrade_snapshot_identity(layout, meta, scope):
    try:
        with os.fdopen(layout.open_file("db", meta["snapshot"]), "rb") as snapshot:
            pinned = os.fstat(snapshot.fileno())
            if hashlib.file_digest(snapshot, "sha256").hexdigest() != meta["snapshot_hash"]:
                raise LedgerError("upgrade_identity_unproven")
            with closing(connect(layout.db.parent / meta["snapshot"], read_only=True, immutable=True)) as conn:
                identity = runtime_identity(conn)
                if revision(conn) != meta["source"] or identity[1:] != scope:
                    raise LedgerError("upgrade_identity_unproven")
            with os.fdopen(layout.open_file("db", meta["snapshot"]), "rb") as live:
                current = os.fstat(live.fileno())
                if (not os.path.samestat(pinned, current)
                        or (pinned.st_size, pinned.st_mtime_ns, pinned.st_ctime_ns) !=
                           (current.st_size, current.st_mtime_ns, current.st_ctime_ns)):
                    raise LedgerError("upgrade_identity_unproven")
            return identity
    except (OSError, sqlite3.Error) as exc:
        raise LedgerError("upgrade_identity_unproven") from exc


def open_manifest(layout, scope):
    meta = read_manifest(layout)
    if meta is None:
        with closing(connect(layout.db, read_only=True)) as conn:
            current = revision(conn)
            if current not in REVISIONS:
                raise LedgerError("schema_mismatch")
            if runtime_identity(conn)[1:] != scope:
                raise LedgerError("identity_mismatch")
            initialized = conn.execute("SELECT schema_version FROM identity").fetchone()[0]
            if initialized != current:
                raise LedgerError("upgrade_manifest_missing")
        return
    if meta["state"] == "activated":
        with closing(connect(layout.db, read_only=True)) as conn:
            current = revision(conn)
            if current not in REVISIONS:
                raise LedgerError("schema_mismatch")
            if current != meta["target"]:
                raise LedgerError("upgrade_manifest_inconsistent")
            if runtime_identity(conn) != upgrade_snapshot_identity(layout, meta, scope):
                raise LedgerError("upgrade_identity_mismatch")
        return
    with closing(connect(layout.db, read_only=True)) as conn:
        current = revision(conn)
        if current != meta["target"] or checked_hash(layout, layout.db.name) != meta["candidate_hash"]:
            raise LedgerError("upgrade_recovery_required")
        if runtime_identity(conn) != upgrade_snapshot_identity(layout, meta, scope):
            raise LedgerError("upgrade_identity_mismatch")
        validate(conn, meta["target"], scope)
        if any(ledger_issues(conn)):
            raise LedgerError("upgrade_target_invalid")
    manifest_write(layout, {**meta, "state": "activated"})


def initialize(root, scope, now, *, target=HEAD, binding_registry=None):
    def authorize():
        if binding_registry is None:
            raise LedgerError("new_binding_proof_required")
        binding_registry.consume(scope)

    with Layout(root, create=True, authorize_create=authorize) as layout:
        if layout.db.exists():
            check_sidecars(layout)
            with closing(connect(layout.db, read_only=True)) as conn:
                validate(conn, HEAD, scope)
            open_manifest(layout, scope)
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
        publish_noreplace(layout.fds["db"], name, layout.fds["db"], layout.db.name)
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
            meta = read_manifest(layout)
            if meta is None or meta["state"] != "prepared":
                raise
            with closing(connect(layout.db, read_only=True)) as conn:
                validate(conn, meta["source"], scope)
                if (checked_hash(layout, layout.db.name) != meta["source_hash"]
                        or checked_hash(layout, meta["snapshot"]) != meta["snapshot_hash"]):
                    raise LedgerError("upgrade_recovery_required") from None
            archived = f"prepared-{uuid4()}.json"
            os.rename("upgrade-manifest.json", archived, src_dir_fd=layout.fds["db"], dst_dir_fd=layout.fds["db"])
            os.fsync(layout.fds["db"])
        with closing(connect(layout.db)) as src:
            old = revision(src)
            if old not in REVISIONS:
                raise LedgerError("schema_mismatch")
            validate(src, old, scope)
            if any(ledger_issues(src)):
                raise LedgerError("upgrade_source_invalid")
            if old == HEAD:
                return
            identity = runtime_identity(src)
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
        fault("migration_candidate_pre_validate")
        with closing(connect(candidate, read_only=True)) as conn:
            validate(conn, HEAD, scope)
            if runtime_identity(conn) != identity or any(ledger_issues(conn)):
                raise LedgerError("upgrade_candidate_invalid")
            fault("migration_validate")
        durable_file(candidate)
        os.fsync(layout.fds["db"])
        meta = {"operation": operation, "source": old, "target": HEAD, "snapshot": snap.name,
                "snapshot_hash": hash_file(snap), "candidate": candidate.name,
                "source_hash": hash_file(layout.db), "candidate_hash": hash_file(candidate), "state": "prepared"}
        manifest_write(layout, meta)
        fault("migration_pre_replace")
        if (read_manifest(layout) != meta or checked_hash(layout, candidate.name) != meta["candidate_hash"]
                or checked_hash(layout, layout.db.name) != meta["source_hash"]
                or checked_hash(layout, snap.name) != meta["snapshot_hash"]):
            raise LedgerError("upgrade_recovery_required")
        layout.check()
        os.replace(candidate.name, layout.db.name, src_dir_fd=layout.fds["db"], dst_dir_fd=layout.fds["db"])
        os.fsync(layout.fds["db"])
        fault("migration_post_replace")
        open_manifest(layout, scope)


class Repository:
    def __init__(self, layout, scope, fault=no_fault, on_io_failure=no_fault):
        self.layout = layout
        self.fault = fault
        self.on_io_failure = on_io_failure
        self.invalid = False
        self.fd = layout.open_file("db", layout.db.name)
        layout.stack.callback(os.close, self.fd)
        with closing(connect(layout.db, read_only=True)) as conn:
            self.identity = runtime_identity(conn)
            if self.identity[1:] != scope:
                raise LedgerError("identity_mismatch")
            self.assert_live(conn)

    def assert_live(self, conn=None):
        if self.invalid:
            raise LedgerError("active_ledger_invalid")
        try:
            fd = self.layout.open_file("db", self.layout.db.name)
            try:
                pinned = os.fstat(self.fd)
                live = os.fstat(fd)
                if (pinned.st_dev, pinned.st_ino) != (live.st_dev, live.st_ino):
                    raise LedgerError("active_database_replaced")
                if conn is not None and runtime_identity(conn) != self.identity:
                    raise LedgerError("identity_mismatch")
            finally:
                os.close(fd)
        except (LedgerError, OSError, sqlite3.Error, ValueError) as exc:
            self.invalid = True
            self.on_io_failure("active_ledger_invalid")
            raise LedgerError("active_ledger_invalid") from exc

    @contextmanager
    def connection(self, *, read_only=False):
        self.assert_live()
        try:
            conn = connect(self.layout.db, read_only=read_only)
        except sqlite3.Error:
            self.assert_live()
            raise
        with closing(conn):
            self.assert_live(conn)
            yield conn

    @contextmanager
    def read(self):
        with self.connection(read_only=True) as conn:
            yield conn
            self.assert_live(conn)

    def write(self, action):
        for attempt in range(4):
            try:
                with self.connection() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    self.assert_live(conn)
                    result = action(conn)
                    self.fault("db_before_commit")
                    self.assert_live(conn)
                    conn.commit()
                    self.assert_live(conn)
                    return result
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 255
                if code in (sqlite3.SQLITE_FULL, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CORRUPT):
                    self.on_io_failure(code)
                if code != sqlite3.SQLITE_BUSY or attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
