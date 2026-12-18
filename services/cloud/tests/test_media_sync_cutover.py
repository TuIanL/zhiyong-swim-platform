"""Q5 切换前无同步请求的 Edge 上传，只保留历史查询和中止。"""
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call

import pytest
from sqlalchemy import select

from swimplatform.edge_registry import idempotency_key_digest
from swimplatform.media_transfer import _claim_job, _finalize_ready, process_media_job
from swimplatform.models import (
    EdgeCredential, IdempotencyRecord, MediaJob, MediaObject, MediaSyncRequest,
    UploadSession, VideoAsset,
)
from test_media_edge_intent import META, SHA
from test_media_foundation import create_intent
from test_media_sync_requests import count, scope


@pytest.fixture
def legacy(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    app.state.settings = replace(app.state.settings, media_enabled=True)
    app.state.storage_provider = Mock(profile="test", bucket="private")
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "legacy-intent"}
    body = dict(device_id=device["id"], expected_size_bytes=4096, expected_sha256=SHA,
                media_type="video/mp4", capture_metadata=META)
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    parent = dict(tenant_id=org["tenant"]["id"], site_id=org["site"]["id"], session_id=session["id"])
    with app.state.sessions() as db:
        asset = VideoAsset(**parent, origin="edge", source_edge_node_id=node["id"],
                           source_device_id=device["id"], status="pending_upload",
                           size_bytes=4096, media_type="video/mp4", **META)
        db.add(asset)
        db.flush()
        upload = UploadSession(**parent, asset_id=asset.id, initiator_edge_node_id=node["id"],
                               expected_size_bytes=4096, expected_sha256=SHA, media_type="video/mp4",
                               expires_at=datetime.now(UTC) + timedelta(hours=1))
        db.add(upload)
        db.flush()
        db.add(IdempotencyRecord(
            tenant_id=upload.tenant_id, site_id=upload.site_id, actor_kind="edge_node",
            edge_node_id=node["id"], operation="upload_intent.create", target_id=session["id"],
            key_hash=idempotency_key_digest(headers["Idempotency-Key"]),
            request_hash=hashlib.sha256(encoded).hexdigest(), resource_kind="upload_session",
            resource_id=upload.id,
        ))
        db.commit()
        return headers, body, upload.id, asset.id, session["id"]


def stage_object(app, upload_id, stage):
    now = datetime.now(UTC)
    with app.state.sessions() as db:
        upload = db.get(UploadSession, upload_id)
        upload.part_size_bytes, upload.part_count = 16 * 1024 * 1024, 1
        parent = dict(tenant_id=upload.tenant_id, site_id=upload.site_id,
                      session_id=upload.session_id, asset_id=upload.asset_id)
        obj = MediaObject(**parent, upload_session_id=upload_id, provider_profile="test",
                          bucket="private", object_key="synthetic", generation=1, phase="uploading",
                          provider_upload_id="multipart")
        db.add(obj)
        db.flush()
        if stage == "initialize":
            obj.phase, obj.provider_upload_id = "preparing", None
            db.add(MediaJob(**parent, object_id=obj.id, kind="initialize", state="queued",
                            next_attempt_at=now))
        elif stage in ("complete", "finalize"):
            credential = db.scalars(select(EdgeCredential)).one()
            upload.status = "completing"
            upload.complete_manifest_hash, upload.complete_requested_at = SHA, now
            db.add(MediaJob(**parent, object_id=obj.id, kind="complete", state="queued",
                            accepted_actor_kind="edge_node", accepted_credential_id=credential.id,
                            accepted_edge_node_id=credential.edge_node_id, next_attempt_at=now))
            if stage == "finalize":
                obj.phase, obj.object_version, obj.assembled_at = "assembled", "v1", now
        db.commit()
        return dict(id=obj.id, key=obj.object_key, generation=obj.generation,
                    version=obj.object_version, upload_id=obj.provider_upload_id)


@pytest.mark.parametrize("prepared", [False, True])
def test_legacy_edge_upload_rejects_transfer_retains_read_abort(client, app, legacy, prepared):
    headers, body, upload_id, asset_id, session_id = legacy
    if prepared:
        stage_object(app, upload_id, "uploading")
    base = f"/api/v1/edge/upload-sessions/{upload_id}"
    for key in (headers["Idempotency-Key"], "legacy-fresh"):
        response = client.post(f"/api/v1/edge/sessions/{session_id}/upload-sessions",
                               headers={**headers, "Idempotency-Key": key}, json=body)
        assert response.status_code == 422
        assert upload_id not in response.text and asset_id not in response.text
    assert count(app, UploadSession) == count(app, VideoAsset) == 1
    assert count(app, MediaSyncRequest) == 0
    assert client.get(base, headers=headers).json()["status"] == "uploading"
    for method, path, payload in (
        ("POST", "/part-urls", {"part_numbers": [1]}),
        ("PUT", "/parts/1", {"etag": "etag", "size_bytes": 4096}),
        ("POST", "/complete", {"parts": [{"part_number": 1, "etag": "etag"}]}),
        ("GET", "/parts", None),
    ):
        denied = client.request(method, base + path, headers=headers, json=payload)
        assert denied.status_code == 409, path
        assert denied.json()["detail"]["code"] == "sync_request_required"
    assert not app.state.storage_provider.mock_calls
    assert count(app, MediaJob) == 0
    assert client.post(base + "/abort", headers=headers).status_code == 204
    assert client.get(base, headers=headers).json()["status"] == "aborted"
    assert client.get(base + "/parts", headers=headers).status_code == 200


@pytest.mark.parametrize("stage", ["initialize", "complete", "finalize"])
def test_legacy_edge_worker_fails_pair(app, legacy, stage):
    _, _, upload_id, asset_id, _ = legacy
    obj = stage_object(app, upload_id, stage)
    provider = app.state.storage_provider
    if stage == "finalize":
        now = datetime.now(UTC)
        snapshot = _claim_job(app.state.sessions, now)
        provider.head_object.return_value = {"version_id": "v1", "size": 4096}
        _finalize_ready(app.state.sessions, provider, snapshot, obj, "v1", size=4096,
                        sha256=SHA, media_type="video/mp4", now=now)
        assert provider.mock_calls == [call.head_object(obj["key"], "v1")]
    else:
        assert process_media_job(app.state.sessions, provider, app.state.settings)
        assert provider.mock_calls == ([call.check_capabilities()] if stage == "initialize" else [])
    with app.state.sessions() as db:
        upload = db.get(UploadSession, upload_id)
        asset = db.get(VideoAsset, asset_id)
        assert (upload.status, upload.failure_reason) == ("failed", "upload_failed")
        assert (asset.status, asset.failure_reason) == ("failed", "upload_failed")
        assert asset.storage_object_ref is None
        assert db.get(MediaObject, obj["id"]).phase == "delete_pending"
        assert db.scalars(select(MediaJob)).one().last_error_code == "upload_failed"


def test_edge_credential_cannot_use_user_upload(client, app, seeded_account):
    org, _, token, _, session = scope(client, seeded_account)
    result = create_intent(client, org, session["id"], headers={"Authorization": f"Bearer {token}"})
    assert result.status_code in (401, 403)
    assert count(app, UploadSession) == count(app, VideoAsset) == 0
