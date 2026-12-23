"""M4.3 上行协议与业务断言。所有投影和收据均由 HTTP 产生。"""
import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from swimplatform.config import ROOT
from swimplatform.models import (
    AssetReadGrant, AssignmentStream, MediaSyncRequest, SessionReadGrant, SyncInbox, TaskCommand,
    TrainingSession, TrainingTask, UploadSession, VideoAsset,
)
from swimplatform.sync_inbox import Recording
from test_media_edge_intent import activate_node, make_device, make_session
from test_media_foundation import create_intent
from test_media_migration_guards import alembic_config
from test_media_sync_requests import body, count, requests_url, scope
from test_task_control import SYNC, assign, auth, cancel, error, parent

EVENTS = SYNC + "/events"


def facts(org, node, device, session, task):
    common = dict(tenant_id=org["tenant"]["id"], site_id=org["site"]["id"], edge_node_id=node["id"],
                  session_id=session["id"], task_id=task["task_id"], assignment_id=task["assignment_id"],
                  schema_version=1, task_version=1, occurred_at="2026-12-18T00:00:00.120000Z")
    return [dict(common, type=kind, payload=payload, sequence=i, event_id=str(uuid4()))
            for i, (kind, payload) in enumerate([
                ("training_task.accepted", {}),
                ("capture.recorded", dict(device_id=device["id"], capture_id=str(uuid4()))),
                ("training_task.finished", dict(outcome="completed")),
            ], 1)]


def send(client, token, envelope):
    return client.post(EVENTS, json=envelope, headers=auth(token))


def view(client, token, task):
    result = client.get(SYNC + "/reconcile?assignment_id=" + task["assignment_id"], headers=auth(token))
    assert result.status_code == 200, result.text
    return result.json()


@pytest.fixture
def flow(client, seeded_account):
    org, node, token, device, session = scope(client, seeded_account)
    task = assign(client, org, node, session).json()
    return org, node, token, device, session, task, facts(org, node, device, session, task)


def test_contract_digest():
    text = (ROOT / "docs/contracts/cloud-edge-sync-v1.md").read_text()
    sample = json.loads(text.split("### 上行事件与收据")[1].split("```json")[1].split("```")[0])
    assert Recording.model_validate(sample).fingerprint() == "c9ea9ad0748029a9800042e55c008f615c4f06aa7d5fe79cf61851bfa01c1d9f"


def test_strict_bytes_and_whitelist(client, app, flow):
    _, _, token, _, _, task, (a, c, f) = flow
    raw = json.dumps(a).encode().ljust(8192)
    post = lambda data: client.post(EVENTS, content=data, headers=auth(token))
    error(post(raw + b" "), 413, "event_too_large")
    for bad in [b"\xff", b"null", b"[" * 1500, raw.rstrip().replace(b'{}', b'{"x":1,"x":1}'),
                raw.rstrip().replace(b'"sequence"', b'"seque\\u006ece":1,"sequence"')]:
        error(post(bad), 422, "validation_error")
    for field, values in {
        "schema_version": [True, 1.0, "1", 2], "sequence": [False, 0, -1, 2**53, "1", 1.0],
        "task_version": [True, 0, 1.0, 2**53], "type": ["training_task.assigned", "analysis_task.finished"],
        "event_id": ["x", None], "payload": [None, [], {"ready": True}], "unknown": [1],
        "occurred_at": ["2026-12-18", "2026-12-18T00:00:00+00:60", "2026-12-18T00:00:00.1234567Z"],
    }.items():
        for value in values:
            error(send(client, token, {**a, field: value}), 422, "validation_error")
    for key in ("result", "report", "ready", "analysis_task_id", "upload_token", "signed_url", "path"):
        for original in (a, c, f):
            error(send(client, token, dict(original, payload={**original["payload"], key: "x"})),
                  422, "validation_error")
    for extra in ({"device_observed_at_raw": "水" * 65}, {"device_observed_at_raw": None},
                  {"captured_at_utc": None}, {"device_id": 4}):
        error(send(client, token, dict(c, payload={**c["payload"], **extra})), 422, "validation_error")
    assert count(app, SyncInbox) == count(app, AssignmentStream) == 0
    assert view(client, token, task)["status"] == "assigned"
    assert post(raw).status_code == 200
    c["payload"].update(device_observed_at_raw=" 水/泳 " * 12, captured_at_utc="2026-12-18T08:00:00+08:00")
    encoded = json.dumps(c, ensure_ascii=False).encode().ljust(8192)
    error(post(encoded + b" "), 413, "event_too_large")
    receipt = post(encoded)
    assert receipt.status_code == 200
    c["payload"]["captured_at_utc"] = "2026-12-18T00:00:00Z"
    assert send(client, token, c).json() == receipt.json()
    c["payload"]["device_observed_at_raw"] = c["payload"]["device_observed_at_raw"].strip()
    error(send(client, token, c), 409, "event_conflict")


def test_order_replay_scope_and_cause(client, app, flow):
    org, node, token, device, session, task, (a, c, f) = flow
    error(client.post(EVENTS, headers=org["oh"], json=a), 401, "edge_unauthorized")
    for key in ("tenant_id", "site_id", "edge_node_id", "session_id", "task_id", "assignment_id"):
        error(send(client, token, {**a, key: str(uuid4())}), 404, "not_found")
    for item in (c, f):
        error(send(client, token, dict(item, sequence=1)), 422, "validation_error")
    error(send(client, token, dict(a, task_version=2)), 422, "validation_error")
    first = send(client, token, a).json()
    assert first == dict(event_id=a["event_id"], assignment_id=a["assignment_id"], sequence=1, disposition="applied")
    replay = dict(reversed(list(a.items())))
    replay.update(event_id=a["event_id"].upper(), occurred_at="2026-12-18T08:00:00.12+08:00")
    assert send(client, token, replay).json() == first
    for change in (dict(sequence=4), dict(event_id=str(uuid4())), dict(occurred_at="2026-12-19T00:00:00Z")):
        error(send(client, token, {**a, **change}), 409, "event_conflict")
    gap = send(client, token, f)
    error(gap, 409, "sequence_gap")
    assert gap.json()["detail"]["expected_sequence"] == 2
    error(send(client, token, dict(a, event_id=str(uuid4()), sequence=2)), 422, "validation_error")
    for v in (1, 2):
        error(send(client, token, dict(f, sequence=2, task_version=v, payload=dict(outcome="stopped_by_cancel"))),
              422, "validation_error")
    other = make_session(client, org, "another-session")
    other_task = assign(client, org, node, other, "another-task").json()
    b, cap, _ = facts(org, node, device, other, other_task)
    error(send(client, token, dict(cap, sequence=1)), 422, "validation_error")
    error(send(client, token, dict(b, event_id=a["event_id"])), 409, "event_conflict")
    assert send(client, token, b).status_code == 200
    assert send(client, token, c).json()["disposition"] == "applied"
    error(send(client, token, dict(c, event_id=str(uuid4()), sequence=3)), 422, "validation_error")
    assert view(client, token, task)["next_edge_seq"] == 3
    assert send(client, token, f).json()["disposition"] == "applied"
    error(send(client, token, dict(f, event_id=str(uuid4()), sequence=4)), 422, "validation_error")
    assert view(client, token, task) == dict(command_head=2, acked_through=0, assignment_id=a["assignment_id"],
                                             next_edge_seq=4, task_version=1, projection_revision=3, status="completed")
    with app.state.sessions() as db:
        assert db.get(TrainingSession, session["id"]).status == "planned"
        assert len(db.scalars(SyncInbox.captures(a["assignment_id"])).all()) == 1
    assert all(count(app, m) == 0 for m in (MediaSyncRequest, UploadSession, VideoAsset, AssetReadGrant, SessionReadGrant))


@pytest.mark.parametrize("position", [1, 2, 3])
def test_abort_before_commit(client, app, flow, position):
    _, _, token, _, _, task, items = flow
    for item in items[:position-1]:
        assert send(client, token, item).status_code == 200
    before = view(client, token, task)

    def interrupt(conn, cursor, statement, *args):
        if statement.lower().startswith("insert into sync_inbox"):
            assert count(app, SyncInbox) == position-1
            raise RuntimeError("提交前中断")

    event.listen(app.state.engine, "after_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="提交前中断"):
            send(client, token, items[position-1])
    finally:
        event.remove(app.state.engine, "after_cursor_execute", interrupt)
    assert view(client, token, task) == before
    assert count(app, SyncInbox) == position-1
    assert send(client, token, items[position-1]).status_code == 200


@pytest.mark.parametrize("status", ["accepted", "completed", "failed"])
def test_t6_t8(client, app, flow, status):
    org, node, token, _, session, task, (a, _, f) = flow
    assert send(client, token, a).status_code == 200
    if status != "accepted":
        assert send(client, token, dict(f, sequence=2, payload={"outcome": status})).status_code == 200
    assert view(client, token, task)["status"] == status
    error(assign(client, org, node, session, "another-key"), 409, "task_exists")
    if status == "accepted":
        error(cancel(client, org, task, 3), 409, "version_conflict")
        result = cancel(client, org, task).json()
        assert result["reason"] == "operator_cancelled"
        error(cancel(client, org, task, 2), 409, "idempotency_conflict")
        for v in (1, 2):
            assert cancel(client, org, task, v, f"another-key-{v}").json() == result
    else:
        error(cancel(client, org, task), 409, "state_conflict")
    assert parent(client, org, session).is_success
    state = view(client, token, task)
    assert state["status"] == ("cancelled" if status == "accepted" else status)
    assert state["projection_revision"] == 3
    assert count(app, TrainingTask) == 1 and count(app, TaskCommand) == 1 + (status == "accepted")


@pytest.mark.parametrize("via_parent", [False, True])
@pytest.mark.parametrize("outcome,ack", [("completed", False), ("failed", False),
                                           ("stopped_by_cancel", False), ("stopped_by_cancel", True)])
def test_w1(client, app, flow, via_parent, outcome, ack):
    org, _, token, _, session, task, items = flow
    f = items[-1]
    f.update(payload=dict(outcome=outcome), task_version=2 if outcome == "stopped_by_cancel" else 1)
    assert (parent(client, org, session) if via_parent else cancel(client, org, task)).is_success
    commands = client.get(SYNC + "/commands?after=0", headers=auth(token)).json()["commands"]
    assert [c["type"] for c in commands] == ["training_task.assigned", "training_task.cancelled"]
    if ack:
        assert client.post(SYNC + "/command-acks", headers=auth(token), json={"through": 2}).is_success
    assert view(client, token, task)["next_edge_seq"] == 1
    error(send(client, token, items[1]), 409, "sequence_gap")
    for item in items:
        if item is f:
            for change in (dict(task_version=1, payload={"outcome": "stopped_by_cancel"}),
                           dict(task_version=3), dict(task_version=2, payload={"outcome": "completed"})):
                error(send(client, token, {**f, **change}), 422, "validation_error")
        result = send(client, token, item).json()
        assert result == dict(event_id=item["event_id"], assignment_id=task["assignment_id"],
                              sequence=item["sequence"], disposition="conflict_recorded", code="task_cancelled")
        assert send(client, token, item).json() == result
        assert view(client, token, task)["next_edge_seq"] == item["sequence"] + 1
        error(send(client, token, dict(item, event_id=str(uuid4()))), 409, "event_conflict")
        error(send(client, token, dict(item, occurred_at="2026-12-19T00:00:00Z")), 409, "event_conflict")
    error(send(client, token, dict(f, sequence=4, task_version=2, event_id=str(uuid4()),
                                   payload={"outcome": "stopped_by_cancel"})), 422, "validation_error")
    assert count(app, SyncInbox) == 3 and count(app, UploadSession) == count(app, VideoAsset) == 0
    with app.state.sessions() as db:
        row = db.get(SyncInbox, f["event_id"])
        assert row.outcome == outcome
        assert row.cancel_event_id == (commands[1]["event_id"] if outcome == "stopped_by_cancel" else None)
        assert not db.scalar(SyncInbox.captures(task["assignment_id"]))
    state = view(client, token, task)
    assert (state["status"], state["projection_revision"], state["next_edge_seq"]) == ("cancelled", 2, 4)


@pytest.mark.parametrize("cancelled", [False, True])
def test_w3_audit_and_q1(client, app, flow, cancelled):
    org, node, token, device, session, task, (a, c, _) = flow
    if cancelled:
        assert cancel(client, org, task).is_success
    assert send(client, token, a).is_success
    path = org["base"] + "/devices/" + device["id"]
    assert client.patch(path, headers=org["oh"], json={"status": "disabled"}).is_success
    reasons = (["task_cancelled"] if cancelled else []) + ["device_disabled"]
    receipt = send(client, token, c).json()
    assert receipt == dict(event_id=c["event_id"], assignment_id=a["assignment_id"], sequence=2,
                           disposition="conflict_recorded", code=reasons[0])
    with app.state.sessions() as db:
        row = db.get(SyncInbox, c["event_id"])
        assert row.conflict_reasons == reasons
        stamp = row.received_at
    assert send(client, token, c).json() == receipt
    assert client.patch(path, headers=org["oh"], json={"status": "active"}).is_success
    assert send(client, token, c).json() == receipt
    error(send(client, token, dict(c, sequence=3, event_id=str(uuid4()))), 422, "validation_error")
    assert view(client, token, task)["next_edge_seq"] == 3
    with app.state.sessions() as db:
        row = db.get(SyncInbox, c["event_id"])
        assert (row.conflict_reasons, row.received_at) == (reasons, stamp)
        assert not db.scalar(SyncInbox.captures(task["assignment_id"]))
    url = requests_url(org, session)
    error(client.post(url, headers=org["oh"], json=body(node, device, capture_id=c["payload"]["capture_id"])),
          404, "capture_not_found")
    summary = client.get(url.replace("media-sync-requests", "training-task"), headers=org["oh"]).json()
    assert summary["captures"] == [] and summary["conflict_count"] == len(reasons)
    assert ("terminal_at" in summary) == cancelled
    assert count(app, SyncInbox) == 2
    assert count(app, VideoAsset) == count(app, UploadSession) == count(app, MediaSyncRequest) == 0


def test_capture_six_bindings_and_operator_cancel(client, app, flow):
    org, node, token, device, session, task, (a, c, _) = flow
    url = requests_url(org, session)
    data = body(node, device, capture_id=c["payload"]["capture_id"])
    error(client.post(url, headers=org["oh"], json=data), 404, "capture_not_found")
    for item in (a, c):
        assert send(client, token, item).is_success
    other, _ = activate_node(client, org["oh"], org["base"], name="N2", key="other-node")
    d = make_device(client, org["oh"], org["base"], node["id"], name="D2", key="other-device")
    other_session = make_session(client, org, "other-session")
    for old, new in ((org["tenant"]["id"], str(uuid4())), (org["site"]["id"], str(uuid4())),
                     (session["id"], other_session["id"])):
        error(client.post(url.replace(old, new), headers=org["oh"], json=data), 404, "capture_not_found")
    for change in (dict(target_edge_node_id=other["id"]), dict(target_device_id=d["id"]),
                   dict(capture_id=str(uuid4()))):
        error(client.post(url, headers=org["oh"], json={**data, **change}), 404, "capture_not_found")
    foreign = make_device(client, org["oh"], org["base"], other["id"], key="foreign-device")
    error(send(client, token, dict(c, payload={**c["payload"], "device_id": foreign["id"]})), 404, "not_found")
    assert count(app, MediaSyncRequest) == 0
    assert cancel(client, org, task).is_success
    late = dict(c, sequence=3, event_id=str(uuid4()), payload=dict(device_id=device["id"], capture_id=str(uuid4())))
    assert send(client, token, late).json()["code"] == "task_cancelled"
    error(client.post(url, headers=org["oh"], json=dict(data, capture_id=late["payload"]["capture_id"])),
          404, "capture_not_found")
    for purpose in ("coach_review", "analysis_rerun", "export"):
        result = client.post(url, headers=org["oh"], json=dict(data, purpose=purpose))
        assert result.status_code == 201 and result.json()["expected_sha256"] is None
    assert count(app, VideoAsset) == count(app, UploadSession) == 0


def test_s_read_and_projection(client, flow, seeded_account):
    org, node, token, device, session, task, (a, c, f) = flow
    path = org["base"] + "/training-sessions/" + session["id"]
    url = path + "/training-task"
    members = "/api/v1/tenants/" + org["tenant"]["id"] + "/members"
    admin, ah = seeded_account("admin")
    reader, rh = seeded_account("reader")
    for user, role in ((admin, "admin"), (reader, "coach")):
        assert client.post(members, headers=org["oh"], json=dict(user_id=user["id"], role=role)).is_success
    assert client.post(org["base"] + "/members", headers=org["oh"], json=dict(user_id=reader["id"])).is_success
    assert client.get(url, headers=rh).status_code == 404
    assert client.get(url, headers=auth(token)).status_code == 401
    assert client.get(url.replace(org["site"]["id"], str(uuid4())), headers=ah).status_code == 404
    asset = create_intent(client, org, session["id"]).json()["asset"]
    grant = "/read-grants/" + reader["id"]
    assert client.put(org["base"] + "/video-assets/" + asset["id"] + grant, headers=ah, json={}).is_success
    assert client.get(url, headers=rh).status_code == 404
    assert client.put(path + grant, headers=ah, json={}).is_success
    c["payload"].update(captured_at_utc="2026-12-18T00:00:00Z", device_observed_at_raw="  水/下  ")
    for item, state, revision in ((None, "assigned", 1), (a, "accepted", 2), (c, "accepted", 2), (f, "completed", 3)):
        if item:
            assert send(client, token, item).is_success
        expected = dict(task_id=task["task_id"], assignment_id=task["assignment_id"], edge_node_id=node["id"],
                        status=state, task_version=1, projection_revision=revision, conflict_count=0,
                        captures=[c["payload"]] if item in (c, f) else [])
        for headers in (org["oh"], ah, org["ch"], rh):
            result = client.get(url, headers=headers).json()
            if state == "completed":
                assert datetime.fromisoformat(result.pop("terminal_at")).tzinfo
            assert result == expected
    assert client.post(requests_url(org, session), headers=rh,
                       json=body(node, device, capture_id=c["payload"]["capture_id"])).status_code == 403
    assert client.delete(path + grant, headers=ah).is_success
    assert client.get(url, headers=rh).status_code == 404
    assert client.put(path + grant, headers=ah, json={}).is_success
    assert client.delete(org["base"] + "/members/" + reader["id"], headers=ah).is_success
    assert client.get(url, headers=rh).status_code == 404


@pytest.mark.parametrize("action", ["expiry", "disable", "revoke"])
def test_c1_c4(client, app, flow, action):
    org, node, token, _, _, task, (a, c, _) = flow
    other, foreign = activate_node(client, org["oh"], org["base"], name="N2", key="other-node")
    assert send(client, token, a).is_success
    path = org["base"] + "/edge-nodes/" + node["id"]
    credentials = path + "/credentials"
    key = client.get(credentials, headers=org["oh"]).json()[0]
    if action == "expiry":
        deadline = datetime.fromisoformat(key["expires_at"])
        app.state.clock = lambda: deadline - timedelta(microseconds=1)
        assert send(client, token, a).is_success
        app.state.clock = lambda: deadline
    elif action == "disable":
        assert client.patch(path, headers=org["oh"], json=dict(status="disabled")).is_success
    else:
        assert client.delete(credentials + "/" + key["id"], headers=org["oh"]).is_success
    for item in (a, c):
        error(send(client, token, item), 401, "edge_unauthorized")
        error(send(client, foreign, item), 404, "not_found")
    for endpoint in ("/commands?after=0", "/reconcile"):
        error(client.get(SYNC + endpoint, headers=auth(token)), 401, "edge_unauthorized")
    error(client.post(SYNC + "/command-acks", headers=auth(token), json={"through": 1}), 401, "edge_unauthorized")
    fresh = client.post(credentials, headers={**org["oh"], "Idempotency-Key": "renew-credential"}, json={}).json()["token"]
    if action == "disable":
        error(send(client, fresh, a), 401, "edge_unauthorized")
        assert client.patch(path, headers=org["oh"], json=dict(status="active")).is_success
    assert view(client, fresh, task)["next_edge_seq"] == 2
    assert send(client, fresh, a).json()["disposition"] == "applied"
    assert send(client, fresh, c).is_success
    error(send(client, token, a), 401, "edge_unauthorized")
    assert count(app, SyncInbox) == 2


def test_inbox_constraints(client, app, flow):
    _, _, token, _, _, _, (a, c, f) = flow
    for item in (a, c, f):
        assert send(client, token, item).is_success
    with app.state.sessions() as db:
        for item, change in ((a, {}), (a, {"sequence": 4}), (f, {"sequence": 4}),
                             (c, {"sequence": 4}), (c, dict(sequence=4, capture_id=str(uuid4()), site_id=str(uuid4())))):
            original = db.get(SyncInbox, item["event_id"])
            values = {col.name: getattr(original, col.name) for col in SyncInbox.__table__.columns}
            with pytest.raises(IntegrityError):
                db.execute(SyncInbox.__table__.insert().values({**values, "event_id": str(uuid4()), **change}))
            db.rollback()
    assert count(app, SyncInbox) == 3


@pytest.mark.sqlite
def test_guard_0007(client, app, flow):
    assert send(client, flow[2], flow[-1][0]).is_success
    with pytest.raises(RuntimeError, match="sync_inbox"):
        command.downgrade(alembic_config(str(app.state.engine.url)), "20261218_0006")
    assert count(app, SyncInbox) == 1


def test_interrupted_commit_discards_connection(client, app, flow):
    _, _, token, _, _, task, (a, _, _) = flow

    def interrupt(conn):
        raise RuntimeError("连接提交中断")

    event.listen(app.state.engine, "commit", interrupt)
    try:
        with pytest.raises(RuntimeError, match="连接提交中断"):
            send(client, token, a)
    finally:
        event.remove(app.state.engine, "commit", interrupt)
    assert count(app, SyncInbox) == count(app, AssignmentStream) == 0
    assert view(client, token, task)["status"] == "assigned"
    assert send(client, token, a).is_success
