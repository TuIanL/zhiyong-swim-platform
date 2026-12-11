"""PostgreSQL 专属：按需同步请求的并发指纹锁定与撤回/取消/过期和最终提交的先后（需专用可销毁实例）。"""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from swimplatform.media_transfer import _finalize_ready
from swimplatform.models import (
    EdgeCredential, MediaJob, MediaObject, MediaSyncRequest, UploadSession, VideoAsset,
)
from swimplatform.security import token_hash

from pg_support import run_concurrently
from test_media_edge_intent import (
    META, SHA, activate_node, build, make_device, make_session, sync_request,
)
from test_postgresql_media import SESSION_LOCK, ControlledRace, _pooled_app, run_ordered

pytestmark = pytest.mark.postgresql

OTHER_SHA = "b" * 64


def edge_scope(client, seeded_account, application):
    org = build(client, lambda name: seeded_account(name, application=application))
    node, token = activate_node(client, org["oh"], org["base"])
    device = make_device(client, org["oh"], org["base"], node["id"])
    session = make_session(client, org)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    return org, node, token, device, session, request


def intent_body(device, request, sha):
    return {
        "device_id": device["id"], "expected_size_bytes": 4096, "expected_sha256": sha,
        "media_type": "video/mp4", "capture_metadata": dict(META),
        "media_sync_request_id": request["id"], "capture_id": request["capture_id"],
    }


@pytest.mark.parametrize("mode", ["same_key_same_body", "distinct_keys_mixed_fingerprints"])
def test_concurrent_sync_intents_lock_one_fingerprint(pg_databases, seeded_account, mode):
    """2.4：同键同参重放与换键并发（同值/异值）最终只有一对 ID、一组已锁定指纹。"""
    database = pg_databases()
    application, engine = _pooled_app(database)
    try:
        with TestClient(application) as client:
            org, node, token, device, session, request = edge_scope(client, seeded_account, application)
        url = f"/api/v1/edge/sessions/{session['id']}/upload-sessions"

        def job_for(index):
            key = "sync-race-same" if mode == "same_key_same_body" else f"sync-race-{index}"
            sha = SHA if mode == "same_key_same_body" or index % 2 == 0 else OTHER_SHA

            def job(client):
                return client.post(
                    url, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key},
                    json=intent_body(device, request, sha),
                )
            return job

        results = run_concurrently(application, [job_for(index) for index in range(4)])
        assert all(r.status_code in {201, 409} for r in results), [r.text for r in results]
        created = [r for r in results if r.status_code == 201]
        assert created, [r.text for r in results]
        assert len({r.json()["upload_session"]["id"] for r in created}) == 1
        if mode == "same_key_same_body":
            assert len(created) == 4
        winner = created[0].json()["upload_session"]

        with application.state.sessions() as db:
            assert db.execute(text("SELECT count(*) FROM upload_sessions")).scalar_one() == 1
            assert db.execute(text("SELECT count(*) FROM video_assets")).scalar_one() == 1
            stored = db.get(MediaSyncRequest, request["id"])
            upload = db.get(UploadSession, winner["id"])
            assert stored.upload_session_id == upload.id
            assert (stored.expected_sha256, stored.expected_size_bytes) == (
                upload.expected_sha256, upload.expected_size_bytes,
            )
            assert stored.status == "requested"
    finally:
        engine.dispose()


def _completing_edge_upload(application, org, token, device, session, request, key):
    """准备一个已进入 completing、持有 Edge 受理身份的完成作业，供最终提交与竞争动作对撞。"""
    with TestClient(application) as client:
        created = client.post(
            f"/api/v1/edge/sessions/{session['id']}/upload-sessions",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key},
            json=intent_body(device, request, SHA),
        )
    assert created.status_code == 201, created.text
    upload_id = created.json()["upload_session"]["id"]
    asset_id = created.json()["asset"]["id"]
    now = datetime.now(UTC)
    with application.state.sessions() as db:
        credential = db.scalar(select(EdgeCredential).where(EdgeCredential.token_hash == token_hash(token)))
        upload = db.get(UploadSession, upload_id)
        upload.status = "completing"
        upload.complete_manifest_hash = "c" * 64
        upload.complete_requested_at = now
        obj = MediaObject(
            tenant_id=upload.tenant_id, site_id=upload.site_id, session_id=upload.session_id,
            asset_id=asset_id, upload_session_id=upload_id, provider_profile="s3",
            bucket="test-bucket", object_key=f"private/test/{upload_id}/g1",
            provider_upload_id="test-multipart", object_version="version-1",
            phase="assembled", generation=1, assembled_at=now, created_at=now, updated_at=now,
        )
        db.add(obj)
        db.flush()
        job = MediaJob(
            tenant_id=upload.tenant_id, site_id=upload.site_id, session_id=upload.session_id,
            asset_id=asset_id, object_id=obj.id, kind="complete", state="running",
            attempts=1, generation=1, lease_token=f"{key}-token",
            lease_until=now + timedelta(minutes=5), next_attempt_at=now,
            accepted_actor_kind="edge_node", accepted_edge_node_id=credential.edge_node_id,
            accepted_credential_id=credential.id, created_at=now, updated_at=now,
        )
        db.add(job)
        db.commit()
        snapshot = {"id": job.id, "object_id": obj.id, "upload_id": upload_id,
                    "token": job.lease_token, "generation": job.generation,
                    "tenant_id": upload.tenant_id, "site_id": upload.site_id}
        object_snapshot = {"id": obj.id, "key": obj.object_key, "upload_id": obj.provider_upload_id,
                           "version": obj.object_version, "generation": obj.generation}
    return upload_id, asset_id, snapshot, object_snapshot


class SyncRace(ControlledRace):
    """撤回在同一事务内会再次锁父 Session（收口绑定上传）；同一 backend 的重入锁不算第二方。"""

    def _before(self, connection, cursor, statement, parameters, context, executemany):
        if self.armed and self.pids.get("first") == self._pid(connection):
            return
        super()._before(connection, cursor, statement, parameters, context, executemany)


class HeadOnlyProvider:
    def __init__(self, key):
        self.key = key

    def head_object(self, key, version_id):
        assert key == self.key and version_id == "version-1"
        return {"version_id": "version-1", "size": 4096}


def _finalize(application, snapshot, object_snapshot, now=None):
    return _finalize_ready(
        application.state.sessions, HeadOnlyProvider(object_snapshot["key"]), snapshot, object_snapshot,
        "version-1", size=4096, sha256=SHA, media_type="video/mp4", now=now or datetime.now(UTC),
    )


@pytest.mark.parametrize("action", ["revoke", "cancel"])
@pytest.mark.parametrize("first", ["finalize", "action"])
def test_sync_finalize_races_preserve_serial_terminal_state(
    pg_databases, seeded_account, pg_environment, record_property, action, first
):
    """3.2：撤回/Session 取消与最终提交在两个 backend 上按两种顺序对撞，先提交者的合法终态保留。"""
    database = pg_databases()
    application, engine = _pooled_app(database)
    race = SyncRace(application, SESSION_LOCK, pg_environment, database.name)
    try:
        with TestClient(application) as client:
            org, node, token, device, session, request = edge_scope(client, seeded_account, application)
        upload_id, asset_id, snapshot, object_snapshot = _completing_edge_upload(
            application, org, token, device, session, request, f"sync-finalize-{action}-{first}",
        )
        requests_url = org["base"] + f"/training-sessions/{session['id']}/media-sync-requests"

        def finalize(_client):
            return _finalize(application, snapshot, object_snapshot)

        def run_action(client):
            if action == "revoke":
                return client.post(requests_url + f"/{request['id']}/revoke", headers=org["oh"])
            return client.patch(
                org["base"] + f"/training-sessions/{session['id']}", headers=org["ch"],
                json={"status": "cancelled"},
            )

        if first == "finalize":
            results = run_ordered(race, finalize, run_action, record_property)
        else:
            results = run_ordered(race, run_action, finalize, record_property)
        assert race.lock_wait["wait_event_type"] == "Lock"

        with application.state.sessions() as db:
            stored_upload = db.get(UploadSession, upload_id)
            stored_asset = db.get(VideoAsset, asset_id)
            stored_sync = db.get(MediaSyncRequest, request["id"])
            pending = db.execute(text("SELECT count(*) FROM video_assets WHERE status = 'pending'")).scalar_one()
            assert pending == 0
            if first == "finalize":
                assert (stored_upload.status, stored_asset.status) == ("completed", "ready")
                assert stored_asset.storage_object_ref is not None
                assert stored_sync.status == "fulfilled" and stored_sync.asset_id == asset_id
                assert results["second"].status_code == 200
                if action == "revoke":
                    # 已履约请求的撤回是幂等空操作，不改写履约终态。
                    assert results["second"].json()["status"] == "fulfilled"
            else:
                assert results["first"].status_code == 200
                assert stored_asset.status == "failed" and stored_asset.storage_object_ref is None
                assert stored_sync.status != "fulfilled"
                if action == "revoke":
                    assert stored_sync.status == "revoked"
                    assert (stored_upload.status, stored_upload.failure_reason) == ("failed", "upload_failed")
                else:
                    assert (stored_upload.status, stored_upload.failure_reason) == ("failed", "session_cancelled")
    finally:
        race.close()
        engine.dispose()


@pytest.mark.parametrize("first", ["finalize", "deadline"])
def test_sync_deadline_and_finalize_order(pg_databases, seeded_account, first):
    """3.2：请求截止与最终提交的两种先后（顺序执行）；先履约的保持 fulfilled，先到期的不能再履约。"""
    database = pg_databases()
    application, engine = _pooled_app(database)
    try:
        with TestClient(application) as client:
            org, node, token, device, session, request = edge_scope(client, seeded_account, application)
        upload_id, asset_id, snapshot, object_snapshot = _completing_edge_upload(
            application, org, token, device, session, request, f"sync-deadline-{first}",
        )
        requests_url = org["base"] + f"/training-sessions/{session['id']}/media-sync-requests/{request['id']}"
        if first == "finalize":
            _finalize(application, snapshot, object_snapshot)
        with application.state.sessions() as db:
            stored = db.get(MediaSyncRequest, request["id"])
            # 把请求整体平移到过去，保持 expires_at > created_at 与 terminal_at >= created_at 约束。
            moved = datetime.now(UTC)
            stored.created_at, stored.expires_at = moved - timedelta(hours=25), moved - timedelta(hours=1)
            db.commit()
        if first == "deadline":
            _finalize(application, snapshot, object_snapshot)
        with TestClient(application) as client:
            read = client.get(requests_url, headers=org["oh"])
        assert read.status_code == 200, read.text
        with application.state.sessions() as db:
            stored_upload = db.get(UploadSession, upload_id)
            stored_asset = db.get(VideoAsset, asset_id)
            if first == "finalize":
                assert read.json()["status"] == "fulfilled"
                assert (stored_upload.status, stored_asset.status) == ("completed", "ready")
            else:
                assert read.json()["status"] == "expired"
                assert stored_upload.status in {"failed", "expired"}
                assert stored_asset.status == "failed"
    finally:
        engine.dispose()
