from alembic import op


revision = "edge_0004"
down_revision = "edge_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE analysis_task (
        analysis_task_id TEXT PRIMARY KEY NOT NULL,
        capture_id TEXT NOT NULL,
        input_id TEXT NOT NULL, input_revision INTEGER NOT NULL CHECK(input_revision > 0),
        state TEXT NOT NULL CHECK(state IN ('queued','running','held','succeeded','failed','cancelled')),
        hold_reason TEXT,
        cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
        cancel_basis TEXT CHECK(cancel_basis IN ('not_started','no_active_process','worker_stopped')),
        CHECK((state='held') = (hold_reason IS NOT NULL)),
        CHECK((state='cancelled') = (cancel_basis IS NOT NULL)),
        CHECK(cancel_basis IS NULL OR cancel_requested=1))""")
    op.execute("""CREATE TABLE analysis_run (
        run_id TEXT PRIMARY KEY NOT NULL, analysis_run_id TEXT NOT NULL UNIQUE,
        analysis_task_id TEXT NOT NULL REFERENCES analysis_task(analysis_task_id),
        attempt INTEGER NOT NULL CHECK(attempt > 0),
        state TEXT NOT NULL CHECK(state IN ('running','succeeded','failed','cancelled')),
        position INTEGER NOT NULL DEFAULT 0 CHECK(position >= 0),
        batch INTEGER NOT NULL DEFAULT 0 CHECK(batch >= 0),
        in_flight INTEGER NOT NULL DEFAULT 0 CHECK(in_flight IN (0,1)),
        binding TEXT NOT NULL, checkpoint_digest TEXT, checkpoint_batch INTEGER, terminal TEXT,
        UNIQUE(analysis_task_id,attempt),
        CHECK((position=0) = (checkpoint_digest IS NULL)),
        CHECK((checkpoint_digest IS NULL) = (checkpoint_batch IS NULL)),
        CHECK(checkpoint_batch IS NULL OR checkpoint_batch BETWEEN 0 AND batch-1),
        CHECK((state='running') = (terminal IS NULL)),
        CHECK(in_flight=0 OR state='running'))""")
    op.execute("""CREATE UNIQUE INDEX analysis_one_running_attempt ON analysis_run(analysis_task_id)
        WHERE state='running'""")
