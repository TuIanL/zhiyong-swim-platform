"""分析任务的不可变采集媒体描述。"""

from alembic import op
import sqlalchemy as sa

revision = "20261223_0008"
down_revision = "20261220_0007"


def upgrade():
    scope = ("tenant_id", "site_id", "edge_node_id", "session_id", "capture_id")
    op.create_table(
        "analysis_media_descriptors",
        sa.Column(
            "event_id",
            sa.String(36),
            sa.ForeignKey("sync_inbox.event_id"),
            primary_key=True,
        ),
        *(sa.Column(name, sa.String(36), nullable=False) for name in scope),
        sa.Column("descriptor", sa.JSON(), nullable=False),
        sa.UniqueConstraint(*scope, name="uq_analysis_media_scope"),
    )

    op.create_table(
        "analysis_inputs",
        key("id", primary=True),
        key("event_id", "analysis_media_descriptors.event_id", unique=True),
        document(),
    )
    op.create_table(
        "analysis_tasks",
        key("id", primary=True),
        key("session_id", "training_sessions.id"),
        key("node_id", "edge_nodes.id"),
        key("capture_id"),
        key("input_id", "analysis_inputs.id"),
        key("creator", "users.id"),
        sa.Column("parameters", sa.JSON, nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("cancel_at", sa.String(40)),
        sa.Column("reason", sa.Text),
        document(),
    )
    op.create_table(
        "analysis_runs",
        key("id", primary=True),
        key("task_id", "analysis_tasks.id", unique=True),
        document(),
    )
    op.create_table(
        "analysis_events",
        key("task_id", "analysis_tasks.id", primary=True),
        sa.Column("sequence", sa.Integer, primary_key=True),
        document(),
    )
    op.create_table(
        "analysis_keys",
        sa.Column("id", sa.String(64), primary_key=True),
        key("task_id", "analysis_tasks.id"),
        sa.Column("digest", sa.String(64), nullable=False),
        document(),
    )
    op.create_table(
        "analysis_results", key("run_id", "analysis_runs.id", primary=True), document()
    )
    op.create_table(
        "analysis_receipts",
        key("run_id", "analysis_results.run_id", primary=True),
        document(),
    )
    op.create_table(
        "analysis_audit",
        key("run_id", "analysis_receipts.run_id", primary=True),
        document(),
    )

    op.create_index("ix_analysis_poll", "analysis_tasks", ["node_id", "state"])


def key(name, parent=None, primary=False, unique=False):
    refs = [sa.ForeignKey(parent)] if parent else []
    return sa.Column(
        name, sa.String(36), *refs, primary_key=primary, unique=unique, nullable=False
    )


def document():
    return sa.Column("data", sa.JSON, nullable=False)


def downgrade():
    tables = [
        "analysis_audit",
        "analysis_receipts",
        "analysis_results",
        "analysis_keys",
        "analysis_events",
        "analysis_runs",
        "analysis_tasks",
        "analysis_inputs",
    ]
    for table in tables:
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(f"拒绝降级：{table} 包含分析历史")
    if op.get_bind().scalar(
        sa.text("SELECT 1 FROM analysis_media_descriptors LIMIT 1")
    ):
        raise RuntimeError("拒绝降级：analysis_media_descriptors 包含登记历史")
    for table in tables:
        op.drop_table(table)
    op.drop_table("analysis_media_descriptors")
