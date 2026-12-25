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
