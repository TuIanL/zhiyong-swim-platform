"""PG17 上行真实阻塞、身份撤销和终态串行化。"""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import event

from swimplatform.models import AssignmentStream, CommandStream, SyncInbox, TaskCommand, TrainingSession, TrainingTask
from test_media_migration_guards import alembic_config
from test_media_sync_requests import count
from test_postgresql_task_control import controlled
from test_sync_inbox import facts, send, view
from test_task_control import assign, cancel, error, parent

pytestmark = pytest.mark.postgresql


@pytest.fixture
def assigned(controlled):
    app, _, org, node, token, device, session, _, _ = controlled
    with TestClient(app) as client:
        task = assign(client, org, node, session).json()
    return task, facts(org, node, device, session, task)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("mode", ["duplicate", "identity", "position", "gap", "rollback"])
def test_r3_r4(controlled, assigned, mode, reverse, record_property):
    app, ordered, _, _, token, *_ = controlled
    task, (a, c, f) = assigned
    with TestClient(app) as client:
        assert send(client, token, a).is_success
    other = dict(c, occurred_at="2026-12-18T00:00:00.12Z")
    if mode == "identity":
        other["occurred_at"] = "2026-12-18T01:00:00Z"
    if mode == "position":
        other["event_id"] = str(uuid4())
    if mode == "gap":
        other = f

    if mode == "rollback":
        other = dict(c, event_id=str(uuid4()))

    def fault(conn, cursor, statement, parameters, *args):
        if statement.lower().startswith("insert into sync_inbox") and other["event_id"] in str(parameters):
            raise RuntimeError("模拟提交前中断")

    def competing(client):
        if mode == "rollback" and reverse:
            with pytest.raises(RuntimeError, match="模拟提交前中断"):
                send(client, token, other)
            return None
        return send(client, token, other)

    # 不在并发执行 SQL 时更改引擎监听列表。
    if mode == "rollback":
        event.listen(app.state.engine, "after_cursor_execute", fault)
    try:
        left, right = ordered(lambda client: send(client, token, c), competing, reverse)
    finally:
        if mode == "rollback":
            event.remove(app.state.engine, "after_cursor_execute", fault)
    winner = left
    if mode == "duplicate":
        assert left.json() == right.json()
    elif mode in ("identity", "position"):
        winner, loser = (right, left) if reverse else (left, right)
        error(loser, 409, "event_conflict")
    elif mode == "gap":
        if reverse:
            error(right, 409, "sequence_gap")
            assert right.json()["detail"]["expected_sequence"] == 2
            with TestClient(app) as client:
                assert view(client, token, task)["next_edge_seq"] == 3
                right = send(client, token, f)
        assert right.json()["disposition"] == "applied"
    elif not reverse:
        error(right, 409, "event_conflict")
    assert winner.json()["disposition"] == "applied"
    with TestClient(app) as client:
        # 新连接按原信封补取具体收据。
        assert send(client, token, other if reverse and mode in ("identity", "position") else c).json() == winner.json()
        snapshot = view(client, token, task)
    n = 3 if mode == "gap" else 2
    assert count(app, SyncInbox) == n and snapshot["next_edge_seq"] == n + 1
    assert snapshot["projection_revision"] == n and snapshot["command_head"] == 1
    with app.state.sessions() as db:
        assert len(db.scalars(SyncInbox.captures(task["assignment_id"])).all()) == 1
    record_property("inbox_rows", n)
    record_property("next_edge_seq", n+1)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("via_parent", [False, True])
def test_r6_l3(controlled, assigned, reverse, via_parent, record_property):
    app, ordered, org, node, token, _, session, *_ = controlled
    task, (a, c, f) = assigned
    with TestClient(app) as client:
        for item in (a, c):
            assert send(client, token, item).is_success

    def stop(client):
        return parent(client, org, session) if via_parent else cancel(client, org, task)

    result, stopped = ordered(lambda client: send(client, token, f), stop, reverse)
    if not reverse and not via_parent:
        error(stopped, 409, "state_conflict")
    else:
        assert stopped.status_code == 200
    assert result.json()["disposition"] == ("conflict_recorded" if reverse else "applied")
    with app.state.sessions() as db:
        stored = db.get(TrainingTask, task["task_id"])
        assert (stored.status, stored.projection_revision, stored.task_version) == (
            "cancelled" if reverse else "completed", 3, 1 + reverse)
        assert db.get(TrainingSession, session["id"]).status == ("cancelled" if via_parent else "planned")
        assert db.get(CommandStream, node["id"]).head == count(app, TaskCommand) == 1 + reverse
        last = db.get(SyncInbox, f["event_id"])
        assert last.outcome == "completed" and last.conflict_reasons == (["task_cancelled"] if reverse else [])
        assert db.get(AssignmentStream, task["assignment_id"]).next_edge_seq == 4
        assert count(app, SyncInbox) == 3
    record_property("inbox_rows", 3)
    record_property("next_edge_seq", 4)
    record_property("command_head", 1 + reverse)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("replay", [False, True])
@pytest.mark.parametrize("action", ["disable", "revoke", "expiry"])
def test_l4(controlled, assigned, action, replay, reverse, record_property):
    app, ordered, org, node, token, *_ = controlled
    task, (a, c, _) = assigned
    path = org["base"] + "/edge-nodes/" + node["id"]
    with TestClient(app) as client:
        credential = client.get(path + "/credentials", headers=org["oh"]).json()[0]
        assert send(client, token, a).is_success
        if replay:
            assert send(client, token, c).is_success

    deadline = datetime.fromisoformat(credential["expires_at"])
    if action == "expiry":
        app.state.clock = lambda: deadline - timedelta(microseconds=1)

    def expire():
        app.state.clock = lambda: deadline

    def registry(client):
        if action == "revoke":
            return client.delete(path + "/credentials/" + credential["id"], headers=org["oh"])
        patch = {"status": "disabled"} if action == "disable" else {"name": "UTC barrier"}
        result = client.patch(path, headers=org["oh"], json=patch)
        if action == "expiry" and not reverse:
            expire()
        return result

    response, change = ordered(lambda client: send(client, token, c), registry, reverse, node_lock=True,
                               during_wait=expire if reverse and action == "expiry" else None)
    assert change.is_success, change.text
    if reverse:
        error(response, 401, "edge_unauthorized")
        assert "event_id" not in response.text
    else:
        assert response.json()["disposition"] == "applied"
    with TestClient(app) as client:
        error(send(client, token, c), 401, "edge_unauthorized")
    n = 2 if replay or not reverse else 1
    assert count(app, SyncInbox) == n
    with app.state.sessions() as db:
        assert db.get(AssignmentStream, task["assignment_id"]).next_edge_seq == n + 1
        assert bool(db.get(SyncInbox, c["event_id"])) == (n == 2)
        assert db.get(TrainingTask, task["task_id"]).projection_revision == 2
    record_property("inbox_rows", n)
    record_property("next_edge_seq", n+1)


@pytest.mark.parametrize("replay", [False, True])
def test_pg_events_lock_order(controlled, assigned, replay):
    app, _, _, _, token, *_ = controlled
    _, (a, c, _) = assigned
    locks = []

    def observe(conn, cursor, statement, *args):
        parts = statement.lower().split()
        if "for" in parts and "update" in parts and "from" in parts:
            locks.append(parts[parts.index("from")+1])

    with TestClient(app) as client:
        assert send(client, token, a).is_success
        if replay:
            assert send(client, token, c).is_success
        event.listen(app.state.engine, "before_cursor_execute", observe)
        try:
            assert send(client, token, c).is_success
        finally:
            event.remove(app.state.engine, "before_cursor_execute", observe)
    assert locks == ["training_sessions", "training_tasks", "edge_nodes", "edge_credentials",
                     "devices", "assignment_streams"]


def test_pg_0007_history(controlled, assigned):
    app, _, _, _, token, _, _, _, database = controlled
    with TestClient(app) as client:
        assert send(client, token, assigned[1][0]).is_success
    with pytest.raises(RuntimeError, match="sync_inbox"):
        command.downgrade(alembic_config(database.migration_url), "20261218_0006")
    assert count(app, SyncInbox) == 1
