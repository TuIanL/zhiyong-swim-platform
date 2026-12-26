"""机构学员、关系、课内名单和采集归属。"""

import sqlalchemy as sa
from alembic import op

revision = "20261226_0009"
down_revision = "20261223_0008"

TABLES = (
    "capture_ownership_history",
    "capture_ownerships",
    "session_participants",
    "coach_athlete_relations",
    "athlete_binding_history",
    "athlete_profiles",
)


def upgrade():
    op.create_index(
        "uq_inbox_ownership_source",
        "sync_inbox",
        ["tenant_id", "site_id", "session_id", "capture_id", "event_id"],
        unique=True,
    )
    op.create_table(
        "athlete_profiles",
        sa.Column("athlete_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("gender", sa.String(length=6), nullable=True),
        sa.Column("birth_year", sa.Integer(), nullable=True),
        sa.Column("level", sa.String(length=50), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("athlete_id"),
        sa.UniqueConstraint("tenant_id", "athlete_id", name="uq_athlete_scope"),
    )
    op.create_index(
        "uq_athlete_account",
        "athlete_profiles",
        ["tenant_id", "user_id"],
        unique=True,
        sqlite_where=sa.text("user_id IS NOT NULL"),
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )
    op.create_table(
        "athlete_binding_history",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("athlete_id", sa.String(length=36), nullable=False),
        sa.Column("old_user_id", sa.String(length=36), nullable=True),
        sa.Column("new_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["new_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["old_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "athlete_id"],
            ["athlete_profiles.tenant_id", "athlete_profiles.athlete_id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "coach_athlete_relations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("athlete_id", sa.String(length=36), nullable=False),
        sa.Column("coach_user_id", sa.String(length=36), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_by", sa.String(length=36), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_by", sa.String(length=36), nullable=True),
        sa.CheckConstraint("(ended_at IS NULL) = (ended_by IS NULL)"),
        sa.ForeignKeyConstraint(
            ["coach_user_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["ended_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "athlete_id"],
            ["athlete_profiles.tenant_id", "athlete_profiles.athlete_id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_current_coach_athlete",
        "coach_athlete_relations",
        ["tenant_id", "coach_user_id", "athlete_id"],
        unique=True,
        sqlite_where=sa.text("ended_at IS NULL"),
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "session_participants",
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("site_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("athlete_id", sa.String(length=36), nullable=False),
        sa.Column("lane", sa.Integer(), nullable=True),
        sa.CheckConstraint("lane BETWEEN 1 AND 99"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "athlete_id"],
            ["athlete_profiles.tenant_id", "athlete_profiles.athlete_id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id"],
            [
                "training_sessions.tenant_id",
                "training_sessions.site_id",
                "training_sessions.id",
            ],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "site_id", "session_id", "athlete_id"),
    )
    op.create_table(
        "capture_ownership_history",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("site_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("capture_id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("old_athlete_id", sa.String(length=36), nullable=True),
        sa.Column("new_athlete_id", sa.String(length=36), nullable=True),
        sa.Column("actor_id", sa.String(length=36), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("roster_version", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "new_athlete_id"],
            ["athlete_profiles.tenant_id", "athlete_profiles.athlete_id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "old_athlete_id"],
            ["athlete_profiles.tenant_id", "athlete_profiles.athlete_id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id", "capture_id", "event_id"],
            [
                "sync_inbox.tenant_id",
                "sync_inbox.site_id",
                "sync_inbox.session_id",
                "sync_inbox.capture_id",
                "sync_inbox.event_id",
            ],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "capture_ownerships",
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("site_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("capture_id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("athlete_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id", "athlete_id"],
            [
                "session_participants.tenant_id",
                "session_participants.site_id",
                "session_participants.session_id",
                "session_participants.athlete_id",
            ],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id", "capture_id", "event_id"],
            [
                "sync_inbox.tenant_id",
                "sync_inbox.site_id",
                "sync_inbox.session_id",
                "sync_inbox.capture_id",
                "sync_inbox.event_id",
            ],
        ),
        sa.PrimaryKeyConstraint("tenant_id", "site_id", "session_id", "capture_id"),
    )
    op.add_column(
        "training_sessions",
        sa.Column(
            "roster_version",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )


def downgrade():
    db = op.get_bind()
    counts = {
        name: db.scalar(sa.text(f"SELECT count(*) FROM {name}")) for name in TABLES
    }
    counts["training_sessions.roster_version"] = db.scalar(
        sa.text("SELECT count(*) FROM training_sessions WHERE roster_version <> 0")
    )
    if any(counts.values()):
        raise RuntimeError(
            "拒绝降级：" + ", ".join(f"{k}={v}" for k, v in counts.items())
        )
    for name in TABLES:
        op.drop_table(name)
    op.drop_index("uq_inbox_ownership_source", table_name="sync_inbox")
    op.drop_column("training_sessions", "roster_version")
