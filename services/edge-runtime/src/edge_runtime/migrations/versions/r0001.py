from alembic import op

revision = "edge_0001"
down_revision = None
branch_labels = None
depends_on = None

DDL = (
    """CREATE TABLE identity (
       singleton INTEGER PRIMARY KEY CHECK(singleton=1),
       runtime_instance_id TEXT NOT NULL UNIQUE, tenant_id TEXT NOT NULL,
       site_id TEXT NOT NULL, edge_node_id TEXT NOT NULL, initialized_at TEXT NOT NULL,
       schema_version TEXT NOT NULL, identity_state TEXT NOT NULL CHECK(identity_state='bound'))""",
    """CREATE TRIGGER immutable_identity_update BEFORE UPDATE ON identity
       BEGIN SELECT RAISE(ABORT, 'immutable_identity'); END""",
    """CREATE TRIGGER immutable_identity_delete BEFORE DELETE ON identity
       BEGIN SELECT RAISE(ABORT, 'immutable_identity'); END""",
    """CREATE TABLE cursor (
       singleton INTEGER PRIMARY KEY CHECK(singleton=1),
       applied INTEGER NOT NULL DEFAULT 0 CHECK(applied >= 0),
       round_through INTEGER CHECK(round_through >= applied),
       round_id TEXT, caught_up INTEGER NOT NULL DEFAULT 0,
       empty_count INTEGER NOT NULL DEFAULT 0, empty_since REAL, empty_next REAL)""",
    """CREATE TABLE command_ack (
       singleton INTEGER PRIMARY KEY CHECK(singleton=1),
       attempted INTEGER, observed INTEGER, at REAL)""",
    """CREATE TABLE task (
       task_id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE,
       cloud_task_version INTEGER NOT NULL CHECK(cloud_task_version IN (1,2)),
       cloud_task_status TEXT CHECK(cloud_task_status IN ('assigned','accepted','completed','failed','cancelled')),
       cloud_projection_revision INTEGER CHECK(cloud_projection_revision >= 1),
       projection_task_version INTEGER CHECK(projection_task_version >= 1))""",
    """CREATE TABLE assignment (
       assignment_id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE REFERENCES task,
       phase TEXT NOT NULL DEFAULT 'pending_acceptance'
         CHECK(phase IN ('pending_acceptance','accepted','running','completed','failed','stopped_by_cancel')),
       cancelled INTEGER NOT NULL DEFAULT 0 CHECK(cancelled IN (0,1)),
       run_id TEXT UNIQUE, checkpoint INTEGER CHECK(checkpoint >= 0),
       next_sequence INTEGER NOT NULL DEFAULT 1 CHECK(next_sequence >= 1))""",
    """CREATE TABLE inbox (
       event_id TEXT PRIMARY KEY, sequence INTEGER NOT NULL UNIQUE CHECK(sequence >= 1),
       assignment_id TEXT NOT NULL REFERENCES assignment, envelope TEXT NOT NULL, digest TEXT NOT NULL)""",
    "CREATE INDEX inbox_assignment ON inbox(assignment_id, sequence)",
    """CREATE TABLE outbox (
       event_id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL REFERENCES assignment,
       sequence INTEGER NOT NULL CHECK(sequence >= 1), kind TEXT NOT NULL,
       envelope TEXT NOT NULL, digest TEXT NOT NULL, created REAL NOT NULL,
       receipt TEXT, failures INTEGER NOT NULL DEFAULT 0, first_attempt REAL,
       next_attempt REAL NOT NULL DEFAULT 0, not_before REAL NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
       UNIQUE(assignment_id, sequence))""",
    """CREATE TRIGGER immutable_envelope BEFORE UPDATE OF event_id, assignment_id, sequence, kind, envelope, digest ON outbox
       BEGIN SELECT RAISE(ABORT, 'immutable_envelope'); END""",
    "CREATE INDEX outbox_due ON outbox(next_attempt) WHERE receipt IS NULL",
    """CREATE TABLE file_record (
       file_id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL REFERENCES assignment,
       capture_id TEXT NOT NULL, payload TEXT NOT NULL, occurred_at TEXT NOT NULL,
       task_version INTEGER NOT NULL CHECK(task_version IN (1,2)),
       expected_size INTEGER NOT NULL CHECK(expected_size >= 0), expected_hash TEXT NOT NULL,
       state TEXT NOT NULL CHECK(state IN ('staging_intent','staged_verified','published','available')),
       published_at TEXT, verified_metadata TEXT, UNIQUE(assignment_id, capture_id))""",
    """CREATE TABLE capture (
       assignment_id TEXT NOT NULL REFERENCES assignment, capture_id TEXT NOT NULL,
       event_id TEXT NOT NULL UNIQUE REFERENCES outbox, payload TEXT NOT NULL,
       file_id TEXT UNIQUE REFERENCES file_record, PRIMARY KEY(assignment_id,capture_id))""",
    """CREATE TABLE hold (
       hold_id TEXT PRIMARY KEY, reason TEXT NOT NULL, source TEXT NOT NULL,
       opened REAL NOT NULL, released REAL, actor TEXT, justification TEXT)""",
    """CREATE TABLE recovery (
       recovery_id INTEGER PRIMARY KEY, scope TEXT NOT NULL CHECK(scope IN ('node','assignment')),
       subject TEXT NOT NULL, reason TEXT NOT NULL, opened REAL NOT NULL,
       resolved REAL, actor TEXT, justification TEXT)""",
    "CREATE UNIQUE INDEX recovery_open ON recovery(scope,subject,reason) WHERE resolved IS NULL",
    "CREATE TABLE runtime (singleton INTEGER PRIMARY KEY CHECK(singleton=1), clean INTEGER NOT NULL CHECK(clean IN (0,1)))",
)


def upgrade():
    for statement in DDL:
        op.execute(statement)
