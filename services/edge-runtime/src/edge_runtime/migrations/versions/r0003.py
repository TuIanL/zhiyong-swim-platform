from alembic import op

revision = "edge_0003"
down_revision = "edge_0002"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE worker_stop (
        assignment_id TEXT PRIMARY KEY REFERENCES assignment(assignment_id),
        run_id TEXT NOT NULL,
        position INTEGER NOT NULL CHECK(position >= 0),
        reason TEXT NOT NULL CHECK(reason IN ('hold','cancel')),
        proved INTEGER NOT NULL DEFAULT 0 CHECK(proved IN (0,1)))""")
    op.execute("""CREATE TABLE recovery_attempt (
        attempt_id INTEGER PRIMARY KEY,
        recovery_id INTEGER NOT NULL REFERENCES recovery(recovery_id),
        actor TEXT NOT NULL, justification TEXT NOT NULL, attempted_at REAL NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('timeout','unverified','resolved','invariants_failed')))""")
    op.execute("""CREATE TABLE sync_stream (
        stream TEXT PRIMARY KEY, first_attempt REAL NOT NULL, attempts INTEGER NOT NULL CHECK(attempts > 0),
        due REAL NOT NULL, paused INTEGER NOT NULL CHECK(paused IN (0,1)), not_before REAL NOT NULL)""")
    op.execute("""CREATE TABLE sync_node (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), command_head INTEGER NOT NULL CHECK(command_head >= 0),
        acked_through INTEGER NOT NULL CHECK(acked_through BETWEEN 0 AND command_head))""")
    op.execute("""CREATE TABLE replay (
        assignment_id TEXT PRIMARY KEY REFERENCES assignment(assignment_id),
        next_seq INTEGER NOT NULL CHECK(next_seq > 0))""")
    op.execute("""CREATE TABLE sync_auth (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        generation INTEGER, rejected_generation INTEGER,
        detached INTEGER NOT NULL DEFAULT 0 CHECK(detached IN (0,1)),
        reauth_required INTEGER NOT NULL DEFAULT 0 CHECK(reauth_required IN (0,1)))""")
    op.execute("""INSERT INTO sync_stream(stream,first_attempt,attempts,due,paused,not_before)
        SELECT 'send:' || assignment_id, coalesce(first_attempt,created), max(1,failures),
               next_attempt, paused, not_before FROM outbox o
        WHERE receipt IS NULL AND (failures>0 OR paused=1 OR not_before>0)
              AND sequence=(SELECT min(sequence) FROM outbox p WHERE p.assignment_id=o.assignment_id AND p.receipt IS NULL)""")
    op.execute("""INSERT INTO sync_stream(stream,first_attempt,attempts,due,paused,not_before)
        SELECT 'commands',coalesce(empty_since,empty_next),max(1,empty_count),empty_next,
               CASE WHEN empty_count>=4 OR empty_since IS NULL THEN 1 ELSE 0 END,empty_next
        FROM cursor WHERE empty_next IS NOT NULL""")
    op.execute("""INSERT OR IGNORE INTO recovery(scope,subject,reason,opened)
        SELECT 'node','ack','legacy_command_ack_watermark_invalid',coalesce(at,0)
        FROM command_ack WHERE observed > (SELECT applied FROM cursor) OR observed < 0""")
    op.execute("""UPDATE command_ack SET observed=NULL WHERE observed > (SELECT applied FROM cursor) OR observed < 0""")
