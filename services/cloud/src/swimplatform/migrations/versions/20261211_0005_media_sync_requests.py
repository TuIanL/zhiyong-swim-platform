"""Add scoped media sync requests and nullable Edge capture provenance."""

import sqlalchemy as sa
from alembic import op

revision = "20261211_0005"
down_revision = "20261114_0004"
branch_labels = None
depends_on = None


def upgrade():
    # A column-local check avoids rebuilding video_assets and its inbound references on SQLite.
    op.add_column("video_assets", sa.Column(
        "source_capture_id", sa.String(36),
        sa.CheckConstraint("source_capture_id IS NULL OR origin = 'edge'",
                           name="ck_video_assets_capture_origin"),
    ))
    op.create_index("ix_video_assets_sync_capture", "video_assets", [
        "tenant_id", "site_id", "session_id", "source_capture_id", "source_edge_node_id", "source_device_id",
    ])
    op.create_table(
        "media_sync_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("site_id", sa.String(36), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("target_edge_node_id", sa.String(36), nullable=False),
        sa.Column("target_device_id", sa.String(36), nullable=False),
        sa.Column("capture_id", sa.String(36), nullable=False),
        sa.Column("requested_by_user_id", sa.String(36), sa.ForeignKey(
            "users.id", ondelete="RESTRICT", name="fk_media_sync_requester"), nullable=False),
        sa.Column("purpose", sa.String(20), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("expected_sha256", sa.String(64)),
        sa.Column("expected_size_bytes", sa.BigInteger),
        sa.Column("asset_id", sa.String(36)),
        sa.Column("upload_session_id", sa.String(36)),
        sa.Column("intent_digest", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("terminal_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id"],
            ["training_sessions.tenant_id", "training_sessions.site_id", "training_sessions.id"],
            ondelete="RESTRICT", name="fk_media_sync_session",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "target_edge_node_id", "target_device_id"],
            ["devices.tenant_id", "devices.site_id", "devices.edge_node_id", "devices.id"],
            ondelete="RESTRICT", name="fk_media_sync_device",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id", "asset_id"],
            ["video_assets.tenant_id", "video_assets.site_id", "video_assets.session_id", "video_assets.id"],
            ondelete="RESTRICT", name="fk_media_sync_asset",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "site_id", "session_id", "asset_id", "upload_session_id"],
            ["upload_sessions.tenant_id", "upload_sessions.site_id", "upload_sessions.session_id",
             "upload_sessions.asset_id", "upload_sessions.id"],
            ondelete="RESTRICT", name="fk_media_sync_upload",
        ),
        sa.UniqueConstraint("upload_session_id", name="uq_media_sync_upload"),
        sa.CheckConstraint("purpose IN ('coach_review', 'analysis_rerun', 'export')", name="ck_media_sync_purpose"),
        sa.CheckConstraint(
            "status IN ('requested', 'fulfilled', 'expired', 'revoked') AND "
            "((status = 'requested') = (terminal_at IS NULL)) AND "
            "(status <> 'fulfilled' OR asset_id IS NOT NULL)", name="ck_media_sync_status",
        ),
        sa.CheckConstraint(
            "expires_at > created_at AND (terminal_at IS NULL OR terminal_at >= created_at)",
            name="ck_media_sync_times",
        ),
        sa.CheckConstraint(
            "(asset_id IS NULL AND expected_sha256 IS NULL AND expected_size_bytes IS NULL) OR "
            "(asset_id IS NOT NULL AND expected_sha256 IS NOT NULL AND length(expected_sha256) = 64 "
            "AND expected_sha256 = lower(expected_sha256) AND expected_size_bytes IS NOT NULL "
            "AND expected_size_bytes > 0)", name="ck_media_sync_fingerprint",
        ),
        sa.CheckConstraint(
            "(upload_session_id IS NULL AND intent_digest IS NULL) OR "
            "(upload_session_id IS NOT NULL AND asset_id IS NOT NULL AND intent_digest IS NOT NULL "
            "AND length(intent_digest) = 64)", name="ck_media_sync_intent",
        ),
    )
    op.create_index("ix_media_sync_capture", "media_sync_requests", [
        "tenant_id", "site_id", "session_id", "capture_id", "target_edge_node_id", "target_device_id",
    ])


def _guard_downgrade():
    """同步请求与采集来源是授权审计证据，存在时拒绝无损降级的假象。"""
    bind = op.get_bind()
    blocking = {}
    requests = bind.execute(sa.text("SELECT count(*) FROM media_sync_requests")).scalar_one()
    if requests:
        blocking["media_sync_requests"] = int(requests)
    sourced = bind.execute(sa.text(
        "SELECT count(*) FROM video_assets WHERE source_capture_id IS NOT NULL"
    )).scalar_one()
    if sourced:
        blocking["video_assets.source_capture_id"] = int(sourced)
    if blocking:
        detail = ", ".join(f"{key}={value}" for key, value in sorted(blocking.items()))
        raise RuntimeError(f"拒绝降级：仍有需保留的媒体同步请求或采集来源（{detail}）；先导出并处置")


def downgrade():
    _guard_downgrade()
    op.drop_table("media_sync_requests")
    op.drop_index("ix_video_assets_sync_capture", table_name="video_assets")
    op.drop_column("video_assets", "source_capture_id")
