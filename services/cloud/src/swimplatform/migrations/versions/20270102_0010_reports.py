"""接纳时生成的报告和发布流水，历史结果不回填。"""

from alembic import op
import sqlalchemy as sa

revision = "20270102_0010"
down_revision = "20261226_0009"


def key(name, parent, primary=False):
    return sa.Column(
        name, sa.String(36), sa.ForeignKey(parent), primary_key=primary, nullable=False
    )


def upgrade():

    op.create_table(
        "analysis_reports",
        key("run_id", "analysis_results.run_id", primary=True),
        sa.Column("data", sa.JSON, nullable=False),
        sa.Column(
            "state", sa.String(16), nullable=False, server_default="pending_review"
        ),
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
    op.create_table(
        "analysis_report_actions",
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


def downgrade():
    count = op.get_bind().scalar(sa.text("SELECT count(*) FROM analysis_reports"))
    if count:
        raise RuntimeError(f"拒绝降级 analysis_reports={count}")
    op.drop_table("analysis_report_actions")
    op.drop_table("analysis_reports")
