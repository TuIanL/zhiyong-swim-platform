"""分析写模型。契约文档按原 JSON 保存，锁和查询使用关系键。"""

import sqlalchemy as sa
from .models import Base

metadata = Base.metadata


def key(name, parent=None, primary=False, unique=False):
    refs = [sa.ForeignKey(parent)] if parent else []
    return sa.Column(
        name, sa.String(36), *refs, primary_key=primary, unique=unique, nullable=False
    )


def document():
    return sa.Column("data", sa.JSON, nullable=False)


snapshots = sa.Table(
    "analysis_inputs",
    metadata,
    key("id", primary=True),
    key("event_id", "analysis_media_descriptors.event_id", unique=True),
    document(),
)
tasks = sa.Table(
    "analysis_tasks",
    metadata,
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
    sa.Index("ix_analysis_poll", "node_id", "state"),
)
runs = sa.Table(
    "analysis_runs",
    metadata,
    key("id", primary=True),
    key("task_id", "analysis_tasks.id", unique=True),
    document(),
)
events = sa.Table(
    "analysis_events",
    metadata,
    key("task_id", "analysis_tasks.id", primary=True),
    sa.Column("sequence", sa.Integer, primary_key=True),
    document(),
)
keys = sa.Table(
    "analysis_keys",
    metadata,
    sa.Column("id", sa.String(64), primary_key=True),
    key("task_id", "analysis_tasks.id"),
    sa.Column("digest", sa.String(64), nullable=False),
    document(),
)
results = sa.Table(
    "analysis_results",
    metadata,
    key("run_id", "analysis_runs.id", primary=True),
    document(),
)
receipts = sa.Table(
    "analysis_receipts",
    metadata,
    key("run_id", "analysis_results.run_id", primary=True),
    document(),
)
audit = sa.Table(
    "analysis_audit",
    metadata,
    key("run_id", "analysis_receipts.run_id", primary=True),
    document(),
)

reports = sa.Table(
    "analysis_reports",
    metadata,
    key("run_id", "analysis_results.run_id", primary=True),
    document(),
    sa.Column("state", sa.String(16), nullable=False, server_default="pending_review"),
    sa.Column("reviewed_by", sa.String(36), sa.ForeignKey("users.id")),
    sa.Column("reviewed_at", sa.String(40)),
    sa.Column("withdrawn_by", sa.String(36), sa.ForeignKey("users.id")),
    sa.Column("withdrawn_at", sa.String(40)),
    sa.CheckConstraint(
        "(state='pending_review' AND reviewed_by IS NULL AND reviewed_at IS NULL AND withdrawn_by IS NULL AND withdrawn_at IS NULL) OR "
        "(state='published' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL AND withdrawn_by IS NULL AND withdrawn_at IS NULL) OR "
        "(state='withdrawn' AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL AND withdrawn_by IS NOT NULL AND withdrawn_at IS NOT NULL)",
        name="ck_report_review",
    ),
)
actions = sa.Table(
    "analysis_report_actions",
    metadata,
    key("run_id", "analysis_reports.run_id", primary=True),
    sa.Column("sequence", sa.Integer, primary_key=True),
    sa.Column("action", sa.String(10), nullable=False),
    key("actor_id", "users.id"),
    sa.Column("acted_at", sa.String(40), nullable=False),
    sa.Column("roster_version", sa.BigInteger, nullable=False),
    sa.CheckConstraint(
        "action IN ('publish','withdraw') AND sequence>0 AND roster_version>=0",
        name="ck_report_action",
    ),
)
