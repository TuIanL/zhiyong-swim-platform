"""按需媒体同步请求：发起权限、24 小时截止、Edge 上传门槛、指纹锁定与复用（SQLite 与 PostgreSQL 共享）。"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from sqlalchemy import func, select

from swimplatform.models import MediaSyncRequest, UploadSession, VideoAsset
from test_media_edge_intent import (
    SHA,
    activate_node,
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
    created = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device))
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
    coach = client.post(requests_url(org, session), headers=org["ch"], json=body(node, device))
    assert coach.status_code == 201, coach.text

    reader, rh = seeded_account("reader")
    client.post(f"/api/v1/tenants/{org['tenant']['id']}/members", headers=org["oh"],
                json={"user_id": reader["id"], "role": "coach"})
    client.post(org["base"] + "/members", headers=org["oh"], json={"user_id": reader["id"]})
    granted = client.put(org["base"] + f"/training-sessions/{session['id']}/read-grants/{reader['id']}",
                         headers=org["oh"], json={})
    assert granted.status_code == 204, granted.text
    denied = client.post(requests_url(org, session), headers=rh, json=body(node, device))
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
    mismatched = client.post(requests_url(org, session), headers=org["oh"],
                             json=body(node, other_device))
    assert mismatched.status_code == 404
    client.patch(org["base"] + f"/devices/{device['id']}", headers=org["oh"], json={"status": "disabled"})
    disabled = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device))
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
    assert edge_intent(client, token, session["id"], device["id"], key="edge-capture-3",
                       sync=distinct).status_code == 201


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
    sync_request(client, org["oh"], org["base"], session["id"], node["id"], device["id"])
    url = str(app.state.engine.url)
    app.state.engine.dispose()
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
    refused = client.post(requests_url(org, session), headers=org["oh"], json=body(node, device))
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
