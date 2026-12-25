from alembic import op


revision = "edge_0004"
down_revision = "edge_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE analysis_task (
        analysis_task_id TEXT PRIMARY KEY NOT NULL,
        assignment_id TEXT NOT NULL REFERENCES assignment(assignment_id),
        input_id TEXT NOT NULL, input_revision INTEGER NOT NULL CHECK(input_revision > 0),
        state TEXT NOT NULL CHECK(state IN ('queued','running','held','succeeded','failed','cancelled')),
        hold_reason TEXT,
        CHECK((state='held') = (hold_reason IS NOT NULL)))""")
    op.execute("CREATE INDEX analysis_task_assignment ON analysis_task(assignment_id)")
    op.execute("""CREATE TABLE analysis_run (
        run_id TEXT PRIMARY KEY NOT NULL, analysis_run_id TEXT NOT NULL UNIQUE,
        analysis_task_id TEXT NOT NULL REFERENCES analysis_task(analysis_task_id),
        attempt INTEGER NOT NULL CHECK(attempt > 0),
        state TEXT NOT NULL CHECK(state IN ('running','succeeded','failed','cancelled')),
        position INTEGER NOT NULL DEFAULT 0 CHECK(position IN (0,1)),
        in_flight INTEGER NOT NULL DEFAULT 0 CHECK(in_flight IN (0,1)),
        binding TEXT NOT NULL, checkpoint_digest TEXT, terminal TEXT,
        UNIQUE(analysis_task_id,attempt),
        CHECK((position=0) = (checkpoint_digest IS NULL)),
        CHECK((state='running') = (terminal IS NULL)),
        CHECK(in_flight=0 OR state='running'))""")
    op.execute("""CREATE UNIQUE INDEX analysis_one_running_attempt ON analysis_run(analysis_task_id)
        WHERE state='running'""")
