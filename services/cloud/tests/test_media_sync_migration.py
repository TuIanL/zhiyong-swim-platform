"""0004 → 0005 的历史数据与降级守卫。"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import BigInteger, create_engine, inspect, text

from swimplatform.models import (
    AssetReadGrant, Device, EdgeNode, IdempotencyRecord, MediaObject, SessionReadGrant,
    Site, Tenant, TrainingSession, UploadSession, User, VideoAsset,
)
from test_media_migration_guards import alembic_config

TRANSFER = "20261114_0004"
SYNC = "20261211_0005"


def seed_transfer(conn):
    # Core 只插入 0004 已有字段，避免 ORM 查询尚不存在的采集列。
    def insert(model, **values):
        key = str(uuid4())
        conn.execute(model.__table__.insert().values(id=key, **values))
        return key

    now = datetime.now(UTC)
    owner = insert(User, email="owner@example.test", display_name="Owner", password_hash="x")
    reader = insert(User, email="reader@example.test", display_name="Reader", password_hash="x")
    tenant = insert(Tenant, name="T", slug="history")
    site = insert(Site, tenant_id=tenant, name="S")
    scope = dict(tenant_id=tenant, site_id=site)
    node = insert(EdgeNode, **scope, name="N", status="active", created_by_user_id=owner)
    device = insert(Device, **scope, edge_node_id=node, name="D")
    session = insert(TrainingSession, **scope, created_by_user_id=owner)
    parent = dict(**scope, session_id=session)
    asset = insert(VideoAsset, **parent, origin="edge", source_edge_node_id=node,
                   source_device_id=device, status="pending_upload", device_time_basis="unknown",
                   device_capture_started_at_raw="  legacy  ", video_timebase_kind="relative",
                   device_clock_source="unknown", size_bytes=4096, media_type="video/mp4")
    upload = insert(UploadSession, **parent, asset_id=asset, initiator_edge_node_id=node,
                    expected_size_bytes=4096, expected_sha256="a" * 64, media_type="video/mp4",
                    status="completed", expires_at=now + timedelta(days=1), created_at=now,
                    complete_requested_at=now, complete_manifest_hash="b" * 64, completed_at=now)
    obj = insert(MediaObject, **parent, asset_id=asset, upload_session_id=upload,
                 provider_profile="test", bucket="private", object_key="synthetic",
                 object_version="legacy-v1", phase="verified", generation=1,
                 observed_size_bytes=4096, observed_sha256="a" * 64,
                 observed_media_type="video/mp4", verified_at=now)
    conn.execute(VideoAsset.__table__.update().where(VideoAsset.id == asset).values(
        status="ready", received_at=now, storage_object_ref=obj, checksum_sha256="a" * 64,
        verified_size_bytes=4096, verified_media_type="video/mp4", verified_at=now,
    ))
    insert(SessionReadGrant, **parent, grantee_user_id=reader, granted_by_user_id=owner)
    insert(AssetReadGrant, **parent, asset_id=asset, grantee_user_id=reader, granted_by_user_id=owner)
    insert(IdempotencyRecord, **scope, actor_kind="edge_node", edge_node_id=node,
           operation="upload_intent.create", target_id=session, key_hash="c" * 64,
           request_hash="d" * 64, resource_kind="upload_session", resource_id=upload)


def history(conn):
    return {table: dict(conn.execute(text(f"SELECT * FROM {table}")).mappings().one())
            for table in ("video_assets", "upload_sessions", "media_objects", "session_read_grants",
                          "asset_read_grants", "idempotency_records")}


def verify_upgrade(url):
    config = alembic_config(url)
    command.upgrade(config, TRANSFER)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            seed_transfer(conn)
            before = history(conn)
            assert "source_capture_id" not in before["video_assets"]
        command.upgrade(config, SYNC)
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == SYNC
            assert conn.scalar(text("SELECT count(*) FROM media_sync_requests")) == 0
            after = history(conn)
            assert after["video_assets"].pop("source_capture_id") is None
            for table, row in before.items():
                assert after[table] == row, table
            if engine.dialect.name == "sqlite":
                assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        command.upgrade(config, "head")
        with engine.connect() as conn:
            revision = next(col for col in inspect(conn).get_columns("training_tasks")
                            if col["name"] == "projection_revision")
            assert isinstance(revision["type"], BigInteger)
            assert not revision["nullable"] and revision["default"] == "1"
            assert conn.scalar(text("SELECT count(*) FROM training_tasks")) == 0
            assert conn.scalar(text("SELECT count(*) FROM training_sessions")) > 0
            restored = history(conn)
            assert restored["video_assets"].pop("source_capture_id") is None
            assert restored == before
    finally:
        engine.dispose()


@pytest.mark.sqlite
def test_sqlite_sync_upgrade_preserves_verified_history(tmp_path):
    verify_upgrade(f"sqlite:///{tmp_path / 'sync-history.sqlite3'}")


@pytest.mark.postgresql
def test_postgresql_sync_upgrade_preserves_verified_history(pg_databases):
    verify_upgrade(pg_databases(migrate=False, grant=False).migration_url)


@pytest.mark.postgresql
@pytest.mark.parametrize("blocker", ["media_sync_requests", "video_assets.source_capture_id"])
def test_postgresql_sync_downgrade_refuses_history(pg_databases, blocker):
    url = pg_databases(grant=False).migration_url
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            seed_transfer(conn)
            if blocker == "media_sync_requests":
                conn.execute(text("""
                    INSERT INTO media_sync_requests
                    (id, tenant_id, site_id, session_id, target_edge_node_id, target_device_id,
                     capture_id, requested_by_user_id, purpose, status, created_at, expires_at)
                    SELECT :id, a.tenant_id, a.site_id, a.session_id, a.source_edge_node_id,
                           a.source_device_id, :capture, s.created_by_user_id, 'export', 'requested',
                           now(), now() + interval '1 day'
                    FROM video_assets a JOIN training_sessions s ON a.session_id = s.id
                """), {"id": str(uuid4()), "capture": str(uuid4())})
            else:
                conn.execute(text("UPDATE video_assets SET source_capture_id=:id"), {"id": str(uuid4())})
        with pytest.raises(RuntimeError, match="拒绝降级") as error:
            command.downgrade(alembic_config(url), TRANSFER)
        assert f"{blocker}=1" in str(error.value)
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "20261223_0008"
            assert conn.scalar(text("SELECT count(*) FROM media_sync_requests")) == int(blocker == "media_sync_requests")
            assert conn.scalar(text("SELECT count(source_capture_id) FROM video_assets")) == int(blocker != "media_sync_requests")
    finally:
        engine.dispose()
