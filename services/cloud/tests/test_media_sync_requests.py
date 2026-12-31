"""按需媒体同步请求：发起权限、24 小时截止、Edge 上传门槛、指纹锁定与复用（SQLite 与 PostgreSQL 共享）。"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from sqlalchemy import func, select

from swimplatform.models import MediaSyncRequest, UploadSession, VideoAsset
from test_media_edge_intent import (
    SHA,
    activate_node, admit_capture,
    build,
    edge_intent,
    make_device,
    make_session,
    sync_request,
)


def scope(client, seeded_account):
    org = build(client, seeded_account)
    node, token = activate_node(client, org["oh"], org["base"])
    device = make_device(client, org["oh"], org["base"], node["id"])
    session = make_session(client, org)
    return org, node, token, device, session


def requests_url(org, session):
    return org["base"] + f"/training-sessions/{session['id']}/media-sync-requests"


def body(node, device, **overrides):
    value = {"capture_id": str(uuid4()), "target_edge_node_id": node["id"],
             "target_device_id": device["id"], "purpose": "coach_review"}
    value.update(overrides)
    return value


def count(app, model):
    with app.state.sessions() as db:
        return db.scalar(select(func.count()).select_from(model))


def freeze(app, moment):
    app.state.clock = lambda: moment


def test_manager_creates_request_without_fingerprint_and_24h_deadline(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    moment = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
    freeze(app, moment)
    capture = admit_capture(client, org["base"], session["id"], node["id"], device["id"])
    created = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device, capture_id=capture))
    assert created.status_code == 201, created.text
    data = created.json()
    assert data["status"] == "requested" and data["terminal_at"] is None
    assert data["requested_by_user_id"] == org["owner"]["id"]
    assert data["expected_sha256"] is None and data["expected_size_bytes"] is None
    assert data["asset_id"] is None and data["upload_session_id"] is None
    assert datetime.fromisoformat(data["expires_at"]) - datetime.fromisoformat(data["created_at"]) == timedelta(hours=24)
    # 创建请求本身不建上传意图、不建资产。
    assert count(app, UploadSession) == 0 and count(app, VideoAsset) == 0

    # 请求方不能提交指纹、状态或截止时间。
    for extra in ({"expected_sha256": SHA}, {"expected_size_bytes": 10}, {"status": "fulfilled"},
                  {"expires_at": "2030-01-01T00:00:00Z"}):
        rejected = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device, **extra))
        assert rejected.status_code == 422, extra


def test_only_session_managers_can_request(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    # 会话创建教练具 S-manage。
    capture = admit_capture(client, org["base"], session["id"], node["id"], device["id"])
    coach = client.post(requests_url(org, session), headers=org["ch"], json=body(node, device, capture_id=capture))
    assert coach.status_code == 201, coach.text

    reader, rh = seeded_account("reader")
    client.post(f"/api/v1/tenants/{org['tenant']['id']}/members", headers=org["oh"],
                json={"user_id": reader["id"], "role": "coach"})
    client.post(org["base"] + "/members", headers=org["oh"], json={"user_id": reader["id"]})
    granted = client.put(org["base"] + f"/training-sessions/{session['id']}/read-grants/{reader['id']}",
                         headers=org["oh"], json={})
    assert granted.status_code == 204, granted.text
    denied = client.post(requests_url(org, session), headers=rh, json=body(node, device, capture_id=capture))
    assert denied.status_code == 403
    assert client.post(requests_url(org, session), json=body(node, device)).status_code == 401
    node_token = client.post(requests_url(org, session), headers={"Authorization": f"Bearer {token}"},
                             json=body(node, device))
    assert node_token.status_code == 401
    assert count(app, MediaSyncRequest) == 1


def test_request_rejects_invalid_purpose_and_foreign_target(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    assert client.post(requests_url(org, session), headers=org["oh"],
                       json=body(node, device, purpose="share_public")).status_code == 422
    other_node, _ = activate_node(client, org["oh"], org["base"], name="N2", key="node-key-2")
    other_device = make_device(client, org["oh"], org["base"], other_node["id"], name="CAM2", key="device-key-2")
    capture = admit_capture(client, org["base"], session["id"], node["id"], device["id"])
    mismatched = client.post(requests_url(org, session), headers=org["oh"],
                             json=body(node, other_device))
    assert mismatched.status_code == 404
    client.patch(org["base"] + f"/devices/{device['id']}", headers=org["oh"], json={"status": "disabled"})
    disabled = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device, capture_id=capture))
    assert disabled.status_code == 409
    client.patch(org["base"] + f"/training-sessions/{session['id']}", headers=org["oh"], json={"status": "cancelled"})
    assert count(app, MediaSyncRequest) == 0


def test_edge_intent_requires_matching_request(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "edge-gate-1"}
    base_body = {"device_id": device["id"], "expected_size_bytes": 4096, "expected_sha256": SHA,
                 "media_type": "video/mp4",
                 "capture_metadata": {"device_time_basis": "unknown", "video_timebase_kind": "relative",
                                      "device_clock_source": "unknown"}}
    url = f"/api/v1/edge/sessions/{session['id']}/upload-sessions"
    # 无请求的旧请求体被拒绝。
    assert client.post(url, headers=headers, json=base_body).status_code == 422
    # 不存在的请求。
    missing = client.post(url, headers=headers, json={**base_body, "media_sync_request_id": str(uuid4()),
                                                      "capture_id": request["capture_id"]})
    assert missing.status_code == 404
    # 采集标识不符。
    wrong_capture = client.post(url, headers=headers, json={**base_body, "media_sync_request_id": request["id"],
                                                            "capture_id": str(uuid4())})
    assert wrong_capture.status_code == 409 and wrong_capture.json()["detail"]["code"] == "sync_request_mismatch"
    # 同场馆其他节点不能使用该请求。
    other_node, other_token = activate_node(client, org["oh"], org["base"], name="N2", key="node-key-2")
    make_device(client, org["oh"], org["base"], other_node["id"], name="CAM2", key="device-key-2")
    other = edge_intent(client, other_token, session["id"], device["id"], key="edge-gate-2", sync=request)
    assert other.status_code == 404
    assert count(app, UploadSession) == 0 and count(app, VideoAsset) == 0

    created = edge_intent(client, token, session["id"], device["id"], key="edge-gate-3", sync=request)
    assert created.status_code == 201, created.text
    assert created.json()["asset"]["source_capture_id"] == request["capture_id"]


def test_first_intent_locks_fingerprint_and_replays_same_pair(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    first = edge_intent(client, token, session["id"], device["id"], key="edge-lock-1", sync=request)
    assert first.status_code == 201, first.text
    read = client.get(requests_url(org, session) + f"/{request['id']}", headers=org["oh"]).json()
    assert read["expected_sha256"] == SHA and read["expected_size_bytes"] == 4096
    assert read["upload_session_id"] == first.json()["upload_session"]["id"]

    conflict = edge_intent(client, token, session["id"], device["id"], key="edge-lock-1",
                           sync=request, expected_size_bytes=8192)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "idempotency_conflict"
    assert first.json()["asset"]["id"] not in conflict.text
    assert first.json()["upload_session"]["id"] not in conflict.text
    # 同参换键重放复用同一对记录。
    replay = edge_intent(client, token, session["id"], device["id"], key="edge-lock-2", sync=request)
    assert replay.status_code == 201, replay.text
    assert replay.json()["upload_session"]["id"] == first.json()["upload_session"]["id"]
    # 不同指纹被拒绝且不覆盖。
    other = edge_intent(client, token, session["id"], device["id"], key="edge-lock-3", sync=request,
                        expected_sha256="b" * 64)
    assert other.status_code == 409 and other.json()["detail"]["code"] == "sync_request_mismatch"
    resized = edge_intent(client, token, session["id"], device["id"], key="edge-lock-4", sync=request,
                          expected_size_bytes=8192)
    assert resized.status_code == 409
    after = client.get(requests_url(org, session) + f"/{request['id']}", headers=org["oh"]).json()
    assert after["asset_id"] == first.json()["asset"]["id"]
    assert after["upload_session_id"] == first.json()["upload_session"]["id"]
    assert after["expected_sha256"] == SHA and after["expected_size_bytes"] == 4096
    assert count(app, UploadSession) == 1


def test_expired_and_revoked_requests_are_terminal(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    moment = datetime(2026, 12, 11, 8, 0, tzinfo=UTC)
    freeze(app, moment)
    expiring = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    revoking = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])

    freeze(app, moment + timedelta(hours=1))
    revoked = client.post(requests_url(org, session) + f"/{revoking['id']}/revoke", headers=org["oh"])
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    first_terminal = revoked.json()["terminal_at"]
    freeze(app, moment + timedelta(hours=2))
    again = client.post(requests_url(org, session) + f"/{revoking['id']}/revoke", headers=org["oh"])
    assert again.json()["status"] == "revoked" and again.json()["terminal_at"] == first_terminal
    blocked = edge_intent(client, token, session["id"], device["id"], key="edge-revoked-1", sync=revoking)
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "sync_request_inactive"

    # 截止时刻本身即失效。
    freeze(app, moment + timedelta(hours=24))
    late = edge_intent(client, token, session["id"], device["id"], key="edge-expired-1", sync=expiring)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "sync_request_inactive"
    read = client.get(requests_url(org, session) + f"/{expiring['id']}", headers=org["oh"]).json()
    assert read["status"] == "expired"
    # 已过期不能再撤回为 revoked。
    still = client.post(requests_url(org, session) + f"/{expiring['id']}/revoke", headers=org["oh"])
    assert still.json()["status"] == "expired"
    assert count(app, UploadSession) == 0


def test_revoking_bound_request_fails_open_upload(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    created = edge_intent(client, token, session["id"], device["id"], key="edge-revoke-open-1", sync=request)
    assert created.status_code == 201, created.text
    revoked = client.post(requests_url(org, session) + f"/{request['id']}/revoke", headers=org["oh"])
    assert revoked.json()["status"] == "revoked"
    replay = edge_intent(client, token, session["id"], device["id"], key="edge-revoke-open-1", sync=request)
    assert replay.status_code == 409 and replay.json()["detail"]["code"] == "sync_request_inactive"
    assert created.json()["upload_session"]["id"] not in replay.text
    assert created.json()["asset"]["id"] not in replay.text
    upload = client.get(f"/api/v1/edge/upload-sessions/{created.json()['upload_session']['id']}",
                        headers={"Authorization": f"Bearer {token}"})
    assert upload.status_code == 200
    assert upload.json()["status"] == "failed"
    asset = client.get(org["base"] + f"/video-assets/{created.json()['asset']['id']}", headers=org["oh"]).json()
    assert asset["status"] == "failed"


def test_same_capture_allows_only_one_open_transfer(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    capture = str(uuid4())
    first = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"], capture_id=capture)
    second = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"],
                          capture_id=capture, purpose="analysis_rerun")
    opened = edge_intent(client, token, session["id"], device["id"], key="edge-capture-1", sync=first)
    assert opened.status_code == 201, opened.text
    parallel = edge_intent(client, token, session["id"], device["id"], key="edge-capture-2", sync=second)
    assert parallel.status_code == 409 and parallel.json()["detail"]["code"] == "capture_upload_in_progress"

    # ready 复用在隔离 RustFS 用例 test_sync_request_reuses_ready_edge_asset 中以真实 M3 提交验证。
    distinct = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    independent = edge_intent(client, token, session["id"], device["id"], key="edge-capture-3", sync=distinct)
    assert independent.status_code == 201
    assert independent.json()["asset"]["source_capture_id"] == distinct["capture_id"] != capture
    assert independent.json()["upload_session"]["expected_sha256"] == opened.json()["upload_session"]["expected_sha256"]
    for resource in ("asset", "upload_session"):
        assert independent.json()[resource]["id"] != opened.json()[resource]["id"]


def test_request_does_not_grant_media_read(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    created = edge_intent(client, token, session["id"], device["id"], key="edge-read-1", sync=request)
    assert created.status_code == 201, created.text
    outsider, xh = seeded_account("outsider")
    client.post(f"/api/v1/tenants/{org['tenant']['id']}/members", headers=org["oh"],
                json={"user_id": outsider["id"], "role": "coach"})
    client.post(org["base"] + "/members", headers=org["oh"], json={"user_id": outsider["id"]})
    asset_id = created.json()["asset"]["id"]
    assert client.get(org["base"] + f"/video-assets/{asset_id}", headers=xh).status_code == 404
    assert client.get(requests_url(org, session) + f"/{request['id']}", headers=xh).status_code == 404
    # 播放/下载签发的拒绝在隔离 RustFS 用例中验证（SQLite 环境未配置对象存储）。


@pytest.mark.sqlite
def test_downgrade_refuses_while_sync_requests_exist(client, app, seeded_account):
    from alembic import command
    from sqlalchemy import create_engine, inspect

    from test_media_migration_guards import alembic_config

    org, node, token, device, session = scope(client, seeded_account)
    # 旧版 0005 的请求没有 Inbox。单独构造迁移守卫实验，避免先触发 0007。
    url = str(app.state.engine.url)
    app.state.engine.dispose()
    command.downgrade(alembic_config(url), "20261211_0005")
    now = datetime.now(UTC)
    with app.state.sessions.begin() as db:
        db.add(MediaSyncRequest(tenant_id=org["tenant"]["id"], site_id=org["site"]["id"],
                                session_id=session["id"], requested_by_user_id=org["owner"]["id"],
                                created_at=now, expires_at=now + timedelta(hours=24),
                                status="requested", **body(node, device)))
    with pytest.raises(Exception) as failure:
        command.downgrade(alembic_config(url), "20261114_0004")
    assert "拒绝降级" in str(failure.value) and "media_sync_requests=1" in str(failure.value)
    engine = create_engine(url)
    try:
        assert "media_sync_requests" in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "20261211_0005"
    finally:
        engine.dispose()


def test_anonymous_asset_detail_is_rejected_without_media_fields(client, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    created = edge_intent(client, token, session["id"], device["id"], key="edge-anon-1")
    assert created.status_code == 201, created.text
    asset_url = org["base"] + f"/video-assets/{created.json()['asset']['id']}"
    for headers in ({}, {"Authorization": "Bearer not-a-real-token"}):
        response = client.get(asset_url, headers=headers)
        assert response.status_code == 401
        assert "source_capture_id" not in response.text and "checksum" not in response.text
        for kind in ("playback-url", "download-url"):
            assert client.post(f"{asset_url}/{kind}", headers=headers).status_code == 401


def test_media_storage_is_not_mounted_as_public_static_route(app):
    """卡片验收第 7 项：应用不挂载任何静态文件目录，媒体只能经授权签发的短时 URL 访问。"""
    from starlette.routing import Mount
    from starlette.staticfiles import StaticFiles

    def walk(routes):
        for route in routes:
            yield route
            if isinstance(route, Mount):
                yield from walk(getattr(route, "routes", []) or [])

    for route in walk(app.routes):
        assert not isinstance(getattr(route, "app", None), StaticFiles), getattr(route, "path", route)
        path = getattr(route, "path", "")
        assert not any(part in path for part in ("/media/", "/static", "/var/", "/objects/")), path


def test_failed_attempt_allows_new_request_for_same_capture(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    capture = str(uuid4())
    first = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"], capture_id=capture)
    opened = edge_intent(client, token, session["id"], device["id"], key="edge-retry-1", sync=first)
    assert opened.status_code == 201, opened.text
    assert client.post(requests_url(org, session) + f"/{first['id']}/revoke", headers=org["oh"]).status_code == 200
    second = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"], capture_id=capture)
    retried = edge_intent(client, token, session["id"], device["id"], key="edge-retry-2", sync=second)
    assert retried.status_code == 201, retried.text
    assert retried.json()["asset"]["id"] != opened.json()["asset"]["id"]
    # 旧绑定与终态保持不变。
    old = client.get(requests_url(org, session) + f"/{first['id']}", headers=org["oh"]).json()
    assert old["status"] == "revoked" and old["upload_session_id"] == opened.json()["upload_session"]["id"]


def test_cancelled_session_rejects_new_sync_intent(client, app, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    cancelled = client.patch(org["base"] + f"/training-sessions/{session['id']}", headers=org["oh"],
                             json={"status": "cancelled"})
    assert cancelled.status_code == 200, cancelled.text
    blocked = edge_intent(client, token, session["id"], device["id"], key="edge-cancelled-1", sync=request)
    assert blocked.status_code == 409
    assert count(app, UploadSession) == 0
    refused = client.post(requests_url(org, session), headers=org["oh"],
                          json=body(node, device, capture_id=request["capture_id"]))
    assert refused.status_code == 409


@pytest.mark.parametrize("field", ["expected_sha256", "expected_size_bytes"])
def test_resign_refuses_when_locked_fingerprint_drifts(client, app, seeded_account, field):
    """3.1：补签读取持久声明后，若与请求已锁定的指纹不符则拒绝，且不签发、不改上传状态。"""
    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    created = edge_intent(client, token, session["id"], device["id"], key=f"edge-drift-{field}", sync=request)
    assert created.status_code == 201, created.text
    upload_id = created.json()["upload_session"]["id"]
    with app.state.sessions() as db:
        stored = db.get(MediaSyncRequest, request["id"])
        if field == "expected_sha256":
            stored.expected_sha256 = "b" * 64
        else:
            stored.expected_size_bytes = stored.expected_size_bytes + 1
        db.commit()
    refused = client.post(f"/api/v1/edge/upload-sessions/{upload_id}/part-urls",
                          headers={"Authorization": f"Bearer {token}"}, json={"part_numbers": [1]})
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "sync_request_mismatch"
    with app.state.sessions() as db:
        assert db.get(UploadSession, upload_id).status == "uploading"
        assert db.get(MediaSyncRequest, request["id"]).status == "requested"


def test_cloud_openapi_snapshot(app):
    import json
    from swimplatform.config import ROOT

    assert app.openapi() == json.loads((ROOT / "docs/contracts/openapi.json").read_text())


def test_sync_persistence_constraints(client, app, seeded_account):
    from sqlalchemy import update
    from sqlalchemy.exc import IntegrityError
    from test_media_foundation import create_intent

    org, node, token, device, session = scope(client, seeded_account)
    other, _ = activate_node(client, org["oh"], org["base"], name="other", key="other-node")
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    target = update(MediaSyncRequest).where(MediaSyncRequest.id == request["id"])
    with app.state.sessions() as db:
        row = db.get(MediaSyncRequest, request["id"])
        assert (row.expected_sha256, row.expected_size_bytes, row.asset_id, row.upload_session_id) == (None,) * 4
        assert row.requested_by_user_id == org["owner"]["id"]
        start = row.created_at

    def rejects(name, statement=target, **changes):
        with app.state.sessions() as db, pytest.raises(IntegrityError) as caught:
            db.execute(statement.values(**changes))
        error = caught.value.orig
        if name == "requested_by_user_id":
            assert name in str(error)
        elif app.state.engine.dialect.name == "postgresql":
            assert error.diag.constraint_name == name
        elif name.startswith("fk_"):
            assert "FOREIGN KEY constraint failed" in str(error)
        elif name == "uq_media_sync_upload":
            assert "UNIQUE constraint failed: media_sync_requests.upload_session_id" in str(error)
        else:
            assert name in str(error)

    rejects("ck_media_sync_purpose", purpose="invalid")
    rejects("ck_media_sync_status", status="unknown", terminal_at=start)
    rejects("ck_media_sync_status", terminal_at=start)
    for status in ("expired", "revoked", "fulfilled"):
        rejects("ck_media_sync_status", status=status)
    rejects("ck_media_sync_status", status="fulfilled", terminal_at=start)
    rejects("ck_media_sync_times", expires_at=start)
    rejects("ck_media_sync_times", status="revoked", terminal_at=start - timedelta(seconds=1))
    rejects("requested_by_user_id", requested_by_user_id=None)
    rejects("fk_media_sync_requester", requested_by_user_id=str(uuid4()))
    # 父资源真实存在，但不属于请求所在场馆或机构。
    for tenant_id, slug in ((org["tenant"]["id"], "other-site"), (None, "other-tenant")):
        if not tenant_id:
            tenant_id = client.post("/api/v1/tenants", headers=org["oh"],
                                    json={"name": "Elsewhere", "slug": slug}).json()["id"]
        sites = f"/api/v1/tenants/{tenant_id}/sites"
        site_id = client.post(sites, headers=org["oh"], json={"name": "Elsewhere"}).json()["id"]
        base = f"{sites}/{site_id}"
        foreign = make_session(client, {"base": base, "ch": org["oh"]}, key=f"session-{slug}")
        foreign_node, _ = activate_node(client, org["oh"], base, key=f"node-{slug}")
        foreign_device = make_device(client, org["oh"], base, foreign_node["id"], key=f"device-{slug}")
        rejects("fk_media_sync_session", session_id=foreign["id"])
        rejects("fk_media_sync_device", target_edge_node_id=foreign_node["id"],
                target_device_id=foreign_device["id"])
    rejects("fk_media_sync_device", target_edge_node_id=other["id"])
    rejects("fk_media_sync_device", target_device_id=str(uuid4()))
    rejects("ck_media_sync_fingerprint", expected_sha256=SHA)
    rejects("ck_media_sync_fingerprint", expected_size_bytes=4096)
    rejects("ck_media_sync_fingerprint", expected_sha256=SHA, expected_size_bytes=4096)
    rejects("ck_media_sync_intent", intent_digest=SHA)

    sibling = make_session(client, org, key="second-session")
    manual = create_intent(client, org, sibling["id"]).json()
    manual_id = manual["asset"]["id"]
    rejects("ck_video_assets_capture_origin", update(VideoAsset).where(VideoAsset.id == manual_id),
            source_capture_id=request["capture_id"])
    rejects("fk_media_sync_asset", asset_id=manual_id, expected_sha256=SHA, expected_size_bytes=2048)
    pair = edge_intent(client, token, session["id"], device["id"], sync=request).json()
    for sha, size in ((None, 4096), (SHA, None), (SHA.upper(), 4096), (SHA[:-1], 4096), (SHA, 0)):
        rejects("ck_media_sync_fingerprint", expected_sha256=sha, expected_size_bytes=size)
    rejects("ck_media_sync_intent", intent_digest=None)
    rejects("ck_media_sync_intent", intent_digest="short")
    rejects("fk_media_sync_upload", upload_session_id=manual["upload_session"]["id"])
    second = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    rejects("uq_media_sync_upload", update(MediaSyncRequest).where(MediaSyncRequest.id == second["id"]),
            asset_id=pair["asset"]["id"], upload_session_id=pair["upload_session"]["id"],
            intent_digest=SHA, expected_sha256=SHA, expected_size_bytes=4096)


def test_first_sync_intent_rollback_and_retry(client, app, seeded_account, monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock
    from swimplatform import media
    from swimplatform.models import IdempotencyRecord, MediaJob, MediaObject

    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    app.state.settings = replace(app.state.settings, media_enabled=True)
    provider = app.state.storage_provider = Mock()
    before = count(app, IdempotencyRecord)
    original = media._add_intent_record

    def fail_after_flush(db, upload, key_digest, digest):
        original(db, upload, key_digest, digest)
        db.flush()
        row = db.get(MediaSyncRequest, request["id"], populate_existing=True)
        assert (row.asset_id, row.upload_session_id) == (upload.asset_id, upload.id)
        assert (row.expected_sha256, row.expected_size_bytes, row.intent_digest) == (SHA, 4096, digest)
        assert db.scalar(select(IdempotencyRecord.resource_id).where(
            IdempotencyRecord.resource_id == upload.id)) == upload.id
        raise RuntimeError("injected after sync flush")

    def submit():
        return edge_intent(client, token, session["id"], device["id"], key="atomic-sync", sync=request)

    with monkeypatch.context() as patch:
        patch.setattr(media, "_add_intent_record", fail_after_flush)
        with pytest.raises(RuntimeError, match="injected after sync flush"):
            submit()
    with app.state.sessions() as db:
        row = db.get(MediaSyncRequest, request["id"])
        assert row.status == "requested"
        assert (row.asset_id, row.upload_session_id, row.intent_digest,
                row.expected_sha256, row.expected_size_bytes) == (None,) * 5
    assert count(app, IdempotencyRecord) == before
    assert all(count(app, model) == 0 for model in (UploadSession, VideoAsset, MediaObject, MediaJob))
    assert not provider.mock_calls
    retry = submit()
    assert retry.status_code == 201
    pair = retry.json()
    assert submit().json() == pair
    with app.state.sessions() as db:
        row = db.get(MediaSyncRequest, request["id"])
        assert (row.asset_id, row.upload_session_id) == (pair["asset"]["id"], pair["upload_session"]["id"])
        assert (row.expected_sha256, row.expected_size_bytes) == (SHA, 4096)
        assert row.intent_digest == db.scalar(select(IdempotencyRecord.request_hash).where(
            IdempotencyRecord.resource_id == row.upload_session_id))
    assert count(app, IdempotencyRecord) == before + 1
    assert count(app, UploadSession) == count(app, VideoAsset) == 1
    assert not provider.mock_calls


@pytest.mark.parametrize("mixed", [False, True])
def test_distinct_keys_concurrently_pin_one_pair(client, app, seeded_account, mixed):
    from pg_support import run_concurrently

    org, node, token, device, session = scope(client, seeded_account)
    request = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    fingerprints = [(SHA, 4096), ("b" * 64, 8192) if mixed else (SHA, 4096)]

    def job(index):
        sha, size = fingerprints[index]
        return lambda c: edge_intent(c, token, session["id"], device["id"], key=f"race-key-{index}",
                                     sync=request, expected_sha256=sha, expected_size_bytes=size)

    results = run_concurrently(app, [job(0), job(1)])
    assert sorted(r.status_code for r in results) == ([201, 409] if mixed else [201, 201])
    with app.state.sessions() as db:
        row = db.get(MediaSyncRequest, request["id"])
        upload = db.scalars(select(UploadSession)).one()
        assert row.upload_session_id == upload.id
        assert row.asset_id == upload.asset_id == db.scalars(select(VideoAsset.id)).one()
        assert (row.expected_sha256, row.expected_size_bytes) == (upload.expected_sha256, upload.expected_size_bytes)
        for fingerprint, result in zip(fingerprints, results, strict=True):
            if result.status_code == 201:
                assert fingerprint == (row.expected_sha256, row.expected_size_bytes)
                assert result.json()["asset"]["id"] == row.asset_id
                assert result.json()["upload_session"]["id"] == row.upload_session_id
            else:
                assert result.json()["detail"]["code"] == "sync_request_mismatch"
                assert row.asset_id not in result.text and row.upload_session_id not in result.text


PENDING = "/api/v1/edge/media-sync-requests"


@pytest.fixture
def pending_scope(client, seeded_account):
    org, node, token, device, session = scope(
        client, lambda name: seeded_account(name, domain="example.com")
    )
    sync = sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    return org, node, token, device, session, sync


def pending(client, token, **params):
    result = client.get(PENDING, headers={"Authorization": f"Bearer {token}"}, params=params)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "private, no-store"
    return result.json()


def test_pending_edge_upload_lifecycle(client, app, pending_scope):
    import hashlib
    from dataclasses import replace
    from io import BytesIO
    from subprocess import CompletedProcess
    from unittest.mock import Mock, patch

    from swimplatform.media_transfer import process_media_job
    from swimplatform.storage import StorageProvider

    _, _, token, device, session, sync = pending_scope
    page = pending(client, token)
    item = {
        "media_sync_request_id": sync["id"], "session_id": session["id"],
        "capture_id": sync["capture_id"], "device_id": device["id"], "purpose": sync["purpose"],
        "created_at": sync["created_at"], "expires_at": sync["expires_at"], "upload_session_id": None,
    }
    assert page == {"items": [item], "has_more": False}
    found = page["items"][0]
    data = b"synthetic media"
    created = edge_intent(
        client, token, found["session_id"], found["device_id"],
        sync={"id": found["media_sync_request_id"], "capture_id": found["capture_id"]},
        expected_size_bytes=len(data), expected_sha256=hashlib.sha256(data).hexdigest(),
    )
    assert created.status_code == 201, created.text
    upload_id = created.json()["upload_session"]["id"]
    item["upload_session_id"] = upload_id
    assert pending(client, token) == {"items": [item], "has_more": False}

    # 模拟对象存储和 ffprobe，走真实的分片确认、完成作业和履约事务。
    provider = Mock(spec=StorageProvider, profile="s3", bucket="test-media")
    provider.list_multipart_uploads.return_value = {"uploads": [], "truncated": False}
    provider.create_multipart.return_value = "test-upload"
    provider.list_parts.return_value = {
        "parts": [{"PartNumber": 1, "ETag": "part-one", "Size": len(data)}], "truncated": False,
    }
    app.state.storage_provider = provider
    app.state.settings = replace(app.state.settings, media_enabled=True)
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/api/v1/edge/upload-sessions/{upload_id}"
    assert client.post(url + "/part-urls", headers=headers, json={"part_numbers": [1]}).status_code == 202
    assert process_media_job(app.state.sessions, provider, app.state.settings)
    provider.sign_part.return_value = "https://example.com/part"
    signed = client.post(url + "/part-urls", headers=headers, json={"part_numbers": [1]})
    assert signed.status_code == 200, signed.text
    confirmed = client.put(url + "/parts/1", headers=headers, json={"etag": "part-one", "size_bytes": len(data)})
    assert confirmed.status_code == 200, confirmed.text
    complete = client.post(url + "/complete", headers={**headers, "Idempotency-Key": "pending-complete"},
                           json={"parts": [{"part_number": 1, "etag": "part-one"}]})
    assert complete.status_code == 202, complete.text
    assert pending(client, token)["items"] == [item]
    provider.complete_multipart.return_value = {"version_id": "v1"}
    provider.head_object.side_effect = [
        None, {"version_id": "v1", "size": len(data), "metadata": provider.create_multipart.call_args.args[1]},
        {"version_id": "v1", "size": len(data)},
    ]
    provider.open_object.return_value = BytesIO(data)
    with patch("swimplatform.media_transfer.subprocess.run", side_effect=[
        CompletedProcess([], 0, b"ffprobe version 6.1.1"),
        CompletedProcess([], 0, b'{"format":{"format_name":"mp4"}}'),
    ]):
        assert process_media_job(app.state.sessions, provider, app.state.settings)
    with app.state.sessions() as db:
        assert db.get(UploadSession, upload_id).status == "completed"
        assert db.get(MediaSyncRequest, sync["id"]).status == "fulfilled"
    assert pending(client, token) == {"items": [], "has_more": False}


def test_pending_node_scope(client, pending_scope):
    org, node, token, _, _, _ = pending_scope
    headers = org["oh"]
    tenants = "/api/v1/tenants"
    other = client.post(tenants, headers=headers, json={"name": "B", "slug": "team-b"}).json()
    bases = [org["base"]]
    for tenant in (org["tenant"], other):
        sites = f"{tenants}/{tenant['id']}/sites"
        site = client.post(sites, headers=headers, json={"name": "S2"}).json()
        bases.append(f"{sites}/{site['id']}")
    for i, base in enumerate(bases):
        _, foreign = activate_node(client, headers, base, name="N2", key=f"foreign-node-{i}")
        assert pending(client, foreign) == {"items": [], "has_more": False}
    for key, value in (("tenant_id", org["tenant"]["id"]), ("site_id", org["site"]["id"]),
                       ("edge_node_id", node["id"])):
        assert client.get(PENDING, headers={"Authorization": f"Bearer {token}"}, params={key: value}).status_code == 422


def test_pending_credentials(client, app, pending_scope):
    from swimplatform.models import EdgeCredential, EdgeNode

    org, node, token, _, _, _ = pending_scope

    def denied(headers):
        result = client.get(PENDING, headers=headers)
        assert result.status_code == 401
        assert result.json()["detail"]["code"] == "edge_unauthorized"

    denied({})
    denied(org["oh"])
    denied({"Authorization": "Bearer invalid"})
    headers = {"Authorization": f"Bearer {token}"}
    with app.state.sessions() as db:
        credential = db.scalar(select(EdgeCredential).where(EdgeCredential.edge_node_id == node["id"]))
        current = db.get(EdgeNode, node["id"])
        current.status = "disabled"
        db.commit()
        denied(headers)
        current.status = "active"
        current.credential_generation += 1
        db.commit()
        denied(headers)
        current.credential_generation -= 1
        credential.revoked_at = credential.issued_at
        credential.revoked_by_user_id = org["owner"]["id"]
        db.commit()
        denied(headers)
        credential.revoked_at = credential.revoked_by_user_id = None
        deadline = credential.expires_at
        db.commit()
    assert pending(client, token)["items"]
    freeze(app, deadline.replace(tzinfo=UTC))
    denied(headers)


@pytest.mark.parametrize("state", ["revoked", "cancelled", "disabled", "failed", "aborted", "expired", "deadline"])
def test_pending_excludes_ineligible(client, app, pending_scope, state):
    org, _, token, device, session, sync = pending_scope
    if state == "revoked":
        url = requests_url(org, session) + f"/{sync['id']}/revoke"
        assert client.post(url, headers=org["oh"]).status_code == 200
    elif state in ("cancelled", "disabled"):
        path = f"/training-sessions/{session['id']}" if state == "cancelled" else f"/devices/{device['id']}"
        assert client.patch(org["base"] + path, headers=org["oh"], json={"status": state}).status_code == 200
    else:
        opened = edge_intent(client, token, session["id"], device["id"], sync=sync)
        assert opened.status_code == 201
        with app.state.sessions() as db:
            upload = db.get(UploadSession, opened.json()["upload_session"]["id"])
            if state == "deadline":
                upload.expires_at = upload.created_at + timedelta(minutes=1)
                freeze(app, upload.expires_at.replace(tzinfo=UTC))
            else:
                upload.status, upload.failure_reason = state, "upload_" + state
            db.commit()
    assert pending(client, token) == {"items": [], "has_more": False}


def test_pending_expiry_is_read_only(client, app, pending_scope):
    from swimplatform.models import Base

    _, _, token, _, _, sync = pending_scope

    def counts():
        with app.state.sessions() as db:
            return {t.name: db.scalar(select(func.count()).select_from(t)) for t in Base.metadata.tables.values()}

    before = counts()
    assert pending(client, token) == pending(client, token)
    freeze(app, datetime.fromisoformat(sync["expires_at"]))
    assert pending(client, token) == {"items": [], "has_more": False}
    assert counts() == before
    with app.state.sessions() as db:
        stored = db.get(MediaSyncRequest, sync["id"])
        assert stored.status == "requested" and stored.terminal_at is None


def test_pending_order_and_limit(client, app, pending_scope):
    org, node, token, device, session, sync = pending_scope
    # 同一时间的请求按 ID 升序，较早的一条优先于所有并列项。
    ids = [str(uuid4()) for _ in range(99)]
    created = datetime.fromisoformat(sync["created_at"]) + timedelta(seconds=1)
    with app.state.sessions() as db:
        for request_id in sorted(ids, reverse=True):
            db.add(MediaSyncRequest(
                id=request_id, tenant_id=org["tenant"]["id"], site_id=org["site"]["id"],
                session_id=session["id"], target_edge_node_id=node["id"], target_device_id=device["id"],
                requested_by_user_id=org["owner"]["id"], capture_id=str(uuid4()), purpose="export",
                status="requested", created_at=created, expires_at=created + timedelta(hours=24),
            ))
        db.commit()
    expected = [sync["id"], *sorted(ids)]
    for params, size in (({}, 50), ({"limit": 1}, 1), ({"limit": 100}, 100)):
        page = pending(client, token, **params)
        assert [row["media_sync_request_id"] for row in page["items"]] == expected[:size]
        assert page["has_more"] is (size < 100)
    for limit in (0, 101):
        assert client.get(PENDING, headers={"Authorization": f"Bearer {token}"}, params={"limit": limit}).status_code == 422
