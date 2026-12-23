"""分析任务的不可变采集媒体描述。"""
from alembic import op
import sqlalchemy as sa

revision = "20261223_0008"
down_revision = "20261220_0007"


def upgrade():
    scope = ("tenant_id", "site_id", "edge_node_id", "session_id", "capture_id")
    op.create_table(
        "analysis_media_descriptors",
        sa.Column("event_id", sa.String(36), sa.ForeignKey("sync_inbox.event_id"), primary_key=True),
        *(sa.Column(name, sa.String(36), nullable=False) for name in scope),
        sa.Column("descriptor", sa.JSON(), nullable=False),
        sa.UniqueConstraint(*scope, name="uq_analysis_media_scope"),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM analysis_media_descriptors LIMIT 1")):
        raise RuntimeError("拒绝降级：analysis_media_descriptors 包含登记历史")
    op.drop_table("analysis_media_descriptors")
