"""D3/D4 共享 HTTP 验收。所有任务均从正式控制入口创建。"""
from datetime import timedelta
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from swimplatform.models import CommandStream, ControlReceipt, TaskCommand, TrainingTask
from test_media_edge_intent import activate_node, build, make_session
from test_media_migration_guards import alembic_config
from test_media_sync_requests import count, scope

SYNC = "/api/v1/edge/sync"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def assign(client, org, node, session, key="assign-01", headers=None, **extra):
    body = dict(session_id=session["id"], edge_node_id=node["id"], work_kind="capture_demo")
    return client.post(org["base"] + "/training-tasks", json={**body, **extra},
                       headers={**(org["oh"] if headers is None else headers), "Idempotency-Key": key})


def cancel(client, org, task, version=1, key="cancel-01", headers=None):
    return client.post(org["base"] + f"/training-tasks/{task['task_id']}/cancel",
                       headers={**(org["oh"] if headers is None else headers), "Idempotency-Key": key},
                       json={"expected_task_version": version})


def parent(client, org, session, status="cancelled"):
    return client.patch(org["base"] + "/training-sessions/" + session["id"],
                        headers=org["ch"], json={"status": status})


def error(response, status, code):
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def test_control_replay_cancel_and_receipts(client, app, seeded_account):
    org, node, token, _, session = scope(client, seeded_account)
    assert parent(client, org, session, "recording").status_code == 200
    created = assign(client, org, node, session)
    assert created.status_code == 201
    task = created.json()
    assert task["sequence"] == task["task_version"] == 1 and task["status"] == "assigned"
    error(assign(client, org, node, session, "second-key"), 409, "task_exists")
    error(assign(client, org, node, make_session(client, org, "session-b")), 409, "idempotency_conflict")
    other, _ = activate_node(client, org["oh"], org["base"], name="N2", key="node-key-b")
    error(assign(client, org, other, session), 409, "idempotency_conflict")
    error(cancel(client, org, task, 3), 409, "version_conflict")
    first = cancel(client, org, task, key="assign-01")
    assert first.status_code == 200
    result = first.json()
    assert result["task_version"] == result["sequence"] == 2
    assert result["reason"] == "operator_cancelled"
    error(cancel(client, org, task, 2, "assign-01"), 409, "idempotency_conflict")
    for key, version in (("assign-01", 1), ("second-key", 1), ("third-key", 2)):
        assert cancel(client, org, task, version, key).json() == result
    assert parent(client, org, session).status_code == 200
    assert assign(client, org, node, session).json() == task
    error(assign(client, org, node, session, "new-key-1"), 409, "task_exists")
    assert count(app, TrainingTask) == 1 and count(app, TaskCommand) == 2
    assert count(app, ControlReceipt) == 4


def test_scoped_control_and_credential_boundaries(client, app, seeded_account):
    org = build(client, seeded_account, extra_site=True)
    node, token = activate_node(client, org["oh"], org["base"])
    other, other_token = activate_node(client, org["oh"], org["base_b"], key="site-b-key")
    session = make_session(client, org)
    error(assign(client, org, other, session), 404, "not_found")
    task = assign(client, org, node, session).json()
    for role in ("admin", "coach", "athlete"):
        user, headers = seeded_account("other-" + role)
        url = f"/api/v1/tenants/{org['tenant']['id']}/members"
        assert client.post(url, headers=org["oh"], json={"user_id": user["id"], "role": role}).is_success
        if role == "admin":
            error(assign(client, org, node, session, headers=headers), 409, "task_exists")
            assert assign(client, org, node, make_session(client, org, "session-2"), headers=headers).is_success
            assert client.patch(url + "/" + user["id"], headers=org["oh"], json={"role": "coach"}).is_success
        error(assign(client, org, node, session, headers=headers), 404, "not_found")
        assert client.post(org["base"] + "/members", headers=org["oh"], json={"user_id": user["id"]}).is_success
        if role == "coach":
            assert client.put(org["base"] + f"/training-sessions/{session['id']}/read-grants/{user['id']}",
                              headers=org["oh"], json={}).is_success
        error(assign(client, org, node, session, headers=headers), 403, "forbidden")
        error(cancel(client, org, task, headers=headers), 403, "forbidden")
    for headers in ({}, auth(token)):
        assert assign(client, org, node, session, headers=headers).status_code == 401
        assert cancel(client, org, task, headers=headers).status_code == 401
    url = SYNC + "/reconcile?assignment_id=" + task["assignment_id"]
    error(client.get(url, headers=auth(other_token)), 404, "not_found")
    error(client.get(url, headers=org["oh"]), 401, "edge_unauthorized")
    assert client.get(SYNC + "/commands?after=0", headers=auth(other_token)).json()["commands"] == []
    assert count(app, TaskCommand) == 2


def test_validation_states_and_replay_after_disable(client, seeded_account):
    org, node, token, _, session = scope(client, seeded_account)
    for extra in ({"work_kind": "analysis"}, {"status": "accepted"}):
        error(assign(client, org, node, session, **extra), 422, "validation_error")
    error(assign(client, org, node, session, "short"), 422, "validation_error")
    error(client.post(org["base"] + "/training-tasks", headers=org["oh"], json={
        "session_id": session["id"], "edge_node_id": node["id"], "work_kind": "capture_demo",
    }), 422, "validation_error")
    for status in ("completed", "cancelled"):
        closed = make_session(client, org, "session-" + status)
        if status == "completed":
            parent(client, org, closed, "recording")
        assert parent(client, org, closed, status).is_success
        error(assign(client, org, node, closed), 409, "state_conflict")
    task = assign(client, org, node, session).json()
    assert client.patch(org["base"] + "/edge-nodes/" + node["id"], headers=org["oh"],
                        json={"status": "disabled"}).is_success
    assert assign(client, org, node, session).json() == task
    error(assign(client, org, node, make_session(client, org, "session-b"), "other-key"), 409, "state_conflict")
    assert cancel(client, org, task).status_code == 200
    error(client.get(SYNC + "/reconcile", headers=auth(token)), 401, "edge_unauthorized")


def test_paged_commands_and_monotone_ack(client, app, seeded_account):
    org, node, token, _, session = scope(client, seeded_account)
    headers = auth(token)
    first = assign(client, org, node, session).json()
    for i in range(25):
        current = make_session(client, org, f"session-{i}")
        task = assign(client, org, node, current, f"assign-n-{i}").json()
        assert cancel(client, org, task, key=f"cancel-n-{i}").is_success
    page = client.get(SYNC + "/commands?after=0", headers=headers).json()
    assert page["through"] == 51 and page["next_after"] == 50
    assert [c["sequence"] for c in page["commands"]] == list(range(1, 51))
    assert page["commands"][0]["payload"] == {"work_kind": "capture_demo"}
    assert page["commands"][2]["payload"] == {"reason": "operator_cancelled"}
    later = make_session(client, org, "later-key")
    assign(client, org, node, later, "later-key")
    tail = client.get(SYNC + "/commands?after=50&through=51", headers=headers).json()
    assert [c["sequence"] for c in tail["commands"]] == [51]
    for n in (51, 51, 3):
        assert client.post(SYNC + "/command-acks", headers=headers, json={"through": n}).json() == {"acked_through": 51}
    for value in (True, 1.0, "1", -1, 2**53):
        error(client.post(SYNC + "/command-acks", headers=headers, json={"through": value}), 422, "validation_error")
    error(client.post(SYNC + "/command-acks", headers=headers, json={"through": 53}), 409, "sequence_gap")
    error(client.get(SYNC + "/commands?after=53", headers=headers), 409, "recovery_required")
    error(client.get(SYNC + "/commands?after=0&through=53", headers=headers), 409, "sequence_gap")
    url = SYNC + "/reconcile?assignment_id=" + first["assignment_id"]
    now = app.state.clock()
    for seconds in (0, 15, 30):
        app.state.clock = lambda: now + timedelta(seconds=seconds)
        assert client.get(url, headers=headers).json() == dict(
            command_head=52, acked_through=51, assignment_id=first["assignment_id"],
            status="assigned", next_edge_seq=1, projection_revision=1, task_version=1)
    assert parent(client, org, session).is_success
    assert parent(client, org, session).is_success
    assert cancel(client, org, first).json()["reason"] == "session_cancelled"
    assert client.get(url, headers=headers).json()["task_version"] == 2
    assert client.get(SYNC + "/reconcile", headers=headers).json() == {"command_head": 53, "acked_through": 51}


@pytest.mark.parametrize("table", ["task_commands", "control_receipts"])
def test_commit_failure_is_atomic(client, app, seeded_account, table):
    org, node, _, _, session = scope(client, seeded_account)

    def interrupt(conn, cursor, statement, *args):
        if statement.lower().startswith("insert into " + table):
            raise RuntimeError("中断控制事务")

    event.listen(app.state.engine, "before_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="中断控制事务"):
            assign(client, org, node, session)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", interrupt)
    assert all(count(app, model) == 0 for model in (TrainingTask, CommandStream, TaskCommand, ControlReceipt))
    assert assign(client, org, node, session).json()["sequence"] == 1


def test_task_constraints(client, app, seeded_account):
    org, node, _, _, session = scope(client, seeded_account)
    task = assign(client, org, node, session).json()
    other = make_session(client, org, "other-session")
    with app.state.sessions() as db:
        for sid, site, assignment in (
            (session["id"], org["site"]["id"], str(uuid4())),
            (other["id"], str(uuid4()), str(uuid4())),
            (other["id"], org["site"]["id"], task["assignment_id"]),
        ):
            with pytest.raises(IntegrityError):
                db.add(TrainingTask(session_id=sid, tenant_id=org["tenant"]["id"], site_id=site,
                                    edge_node_id=node["id"], assignment_id=assignment))
                db.flush()
            db.rollback()


@pytest.mark.sqlite
def test_preserve_sessions_and_refuse_history_loss(client, app, seeded_account):
    org, node, _, _, session = scope(client, seeded_account)
    config = alembic_config(str(app.state.engine.url))
    command.downgrade(config, "20261211_0005")
    command.upgrade(config, "head")
    assert count(app, TrainingTask) == 0
    assert assign(client, org, node, session).status_code == 201
    with pytest.raises(RuntimeError, match="拒绝降级"):
        command.downgrade(config, "20261211_0005")
    assert count(app, TaskCommand) == 1


def test_control_state_rules_without_upstream_projection():
    """T7/T8。此处验证纯状态规则，上行 API 覆盖见 test_sync_inbox。"""
    from fastapi import HTTPException
    from swimplatform.task_control import check_cancel

    for status in ("accepted", "assigned"):
        check_cancel(status, 1)
        with pytest.raises(HTTPException) as bad:
            check_cancel(status, 2)
        assert bad.value.detail["code"] == "version_conflict"
    for status in ("completed", "failed"):
        with pytest.raises(HTTPException) as bad:
            check_cancel(status, 1)
        assert bad.value.status_code == 409 and bad.value.detail["code"] == "state_conflict"


def test_replay_authority_and_wire_errors(client, app, seeded_account):
    org, node, token, _, session = scope(client, seeded_account)
    url = org["base"] + "/training-tasks"
    member, admin = seeded_account("administrator")
    members = f"/api/v1/tenants/{org['tenant']['id']}/members"
    assert client.post(members, headers=org["oh"], json={"user_id": member["id"], "role": "admin"}).is_success
    result = assign(client, org, node, session, headers=admin)
    assert result.status_code == 201
    headers = {**admin, "Idempotency-Key": "assign-01"}
    body = {"work_kind": "capture_demo", "edge_node_id": node["id"].upper(), "session_id": session["id"]}
    assert client.post(url, json=body, headers=headers).json() == result.json()
    assert client.delete(members + "/" + member["id"], headers=org["oh"]).is_success
    error(client.post(url, json=body, headers=headers), 404, "not_found")
    error(client.post(SYNC + "/command-acks", headers=auth(token),
                      content='{"through":0,"through":1}'), 422, "validation_error")
    for query in ("after=1.0", "after=0&after=1", "after=0&page_size=100", "after=1&through=0"):
        error(client.get(SYNC + "/commands?" + query, headers=auth(token)), 422, "validation_error")
    assert client.get(SYNC + "/reconcile", headers=auth(token)).json()["acked_through"] == 0
    now = app.state.clock()
    app.state.clock = lambda: now + timedelta(days=35)
    for path in ("/commands?after=0", "/reconcile"):
        error(client.get(SYNC + path, headers=auth(token)), 401, "edge_unauthorized")
    error(client.post(SYNC + "/command-acks", headers=auth(token), json={"through": 1}), 401, "edge_unauthorized")
    with app.state.sessions() as db:
        assert db.get(CommandStream, node["id"]).acked == 0


@pytest.mark.sqlite
def test_busy_delivery_has_retry_hint(client, app, seeded_account):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    org, node, token, _, session = scope(client, seeded_account)
    assign(client, org, node, session)
    pool = create_engine(app.state.engine.url, pool_size=1, max_overflow=0, pool_timeout=0.05,
                         connect_args={"check_same_thread": False})
    original = app.state.sessions
    try:
        app.state.sessions = sessionmaker(pool, expire_on_commit=False)
        with pool.connect():
            busy = client.post(SYNC + "/command-acks", headers=auth(token), json={"through": 1})
            assert busy.status_code == 429 and int(busy.headers["retry-after"]) > 0
        assert client.get(SYNC + "/reconcile", headers=auth(token)).json()["acked_through"] == 0
    finally:
        app.state.sessions = original
        pool.dispose()


def test_parent_cancel_failure_rolls_back_task_and_media(client, app, seeded_account):
    from test_media_edge_intent import edge_intent
    from swimplatform.models import TrainingSession, UploadSession, VideoAsset

    org, node, token, device, session = scope(client, seeded_account)
    task = assign(client, org, node, session).json()
    upload = edge_intent(client, token, session["id"], device["id"]).json()

    def interrupt(conn, cursor, statement, *args):
        if statement.lower().startswith("insert into task_commands"):
            raise RuntimeError("中断父取消")

    event.listen(app.state.engine, "before_cursor_execute", interrupt)
    try:
        with pytest.raises(RuntimeError, match="中断父取消"):
            parent(client, org, session)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", interrupt)
    with app.state.sessions() as db:
        assert db.get(TrainingSession, session["id"]).status == "planned"
        assert db.get(TrainingTask, task["task_id"]).status == "accepted"
        assert db.get(TrainingTask, task["task_id"]).projection_revision == 2
        assert db.get(UploadSession, upload["upload_session"]["id"]).status == "uploading"
        assert db.get(VideoAsset, upload["asset"]["id"]).status == "pending_upload"
        assert db.get(CommandStream, node["id"]).head == 1
    assert parent(client, org, session).status_code == 200
    assert cancel(client, org, task).json()["sequence"] == 2


@pytest.mark.parametrize("via_parent", [False, True], ids=["operator", "session"])
def test_reconcile_projection_revision(client, seeded_account, via_parent):
    org, node, token, _, session = scope(client, seeded_account)
    task = assign(client, org, node, session).json()
    url = SYNC + "/reconcile?assignment_id=" + task["assignment_id"]
    headers = auth(token)

    def check(expected, previous=None):
        response = client.get(url, headers=headers)
        assert response.status_code == 200
        view = response.json()
        assert view["next_edge_seq"] == 1
        state = view["status"], view["task_version"]
        revision = view["projection_revision"]
        assert (*state, revision) == expected
        if previous:
            # Edge apply_projection：不接受修订号或命令版本回退，同修订号的状态须一致。
            assert revision >= previous["projection_revision"]
            assert view["task_version"] >= previous["task_version"]
            if revision == previous["projection_revision"]:
                assert state == (previous["status"], previous["task_version"])
        return view

    assigned = ("assigned", 1, 1)
    cancelled = ("cancelled", 2, 2)
    before = check(assigned)
    assert assign(client, org, node, session).json() == task
    assert client.get(SYNC + "/commands?after=0", headers=headers).is_success
    assert client.post(SYNC + "/command-acks", headers=headers, json={"through": 1}).is_success
    before = check(assigned, before)
    if via_parent:
        assert parent(client, org, session).is_success
    else:
        assert cancel(client, org, task).is_success
    after = check(cancelled, before)
    if via_parent:
        assert parent(client, org, session).is_success
        after = check(cancelled, after)
    for key, version in (("cancel-01", 1), ("retry-v1", 1), ("retry-v2", 2)):
        assert cancel(client, org, task, version, key).is_success
        after = check(cancelled, after)
    assert client.get(SYNC + "/commands?after=1", headers=headers).is_success
    assert client.post(SYNC + "/command-acks", headers=headers, json={"through": 2}).is_success
    check(cancelled, after)


def test_projection_revision_constraints(client, app, seeded_account):
    org, node, _, _, session = scope(client, seeded_account)
    task_id = assign(client, org, node, session).json()["task_id"]
    with app.state.sessions() as db:
        for value in (0, 2**53, None):
            with pytest.raises(IntegrityError):
                db.get(TrainingTask, task_id).projection_revision = value
                db.flush()
            db.rollback()
        assert db.get(TrainingTask, task_id).projection_revision == 1
