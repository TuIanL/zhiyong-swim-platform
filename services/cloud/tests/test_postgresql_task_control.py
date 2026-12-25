"""PG17 L1–L3。屏障在持有父锁后暂停，由独立监控连接确认真实阻塞。"""
import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from swimplatform.models import (
    CommandStream, ControlReceipt, MediaSyncRequest, TaskCommand, TrainingSession,
    TrainingTask, UploadSession, VideoAsset,
)
from test_media_migration_guards import alembic_config
from test_media_sync_requests import body, count, requests_url
from test_postgresql_media import SESSION_LOCK, _pooled_app, run_ordered
from test_postgresql_media_sync import (
    SHA, SyncRace, _completing_edge_upload, _finalize, edge_scope, intent_body,
)
from test_task_control import assign, auth, cancel, parent

pytestmark = pytest.mark.postgresql


@pytest.fixture
def controlled(pg_databases, seeded_account, pg_environment, record_property, request):
    database = pg_databases()
    app, engine = _pooled_app(database)
    @event.listens_for(engine, "begin")
    def bound_transaction(conn):
        conn.exec_driver_sql("SET LOCAL lock_timeout = '12s'")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '18s'")

    race = SyncRace(app, SESSION_LOCK, pg_environment, database.name)

    def ordered(left, right, reverse, *, node_lock=False, during_wait=None):
        if node_lock:
            race.predicate = lambda sql: "from edge_nodes" in sql and "for update" in sql
        if during_wait:
            observe = race.observe_database_lock_wait

            def observed(timeout_seconds):
                observe(timeout_seconds)
                during_wait()

            race.observe_database_lock_wait = observed
        jobs = (right, left) if reverse else (left, right)
        results = run_ordered(race, *jobs, record_property)
        race.armed = False
        assert race.lock_wait["wait_event_type"] == "Lock"
        pair = results["first"], results["second"]
        return pair[::-1] if reverse else pair

    try:
        with TestClient(app) as client:
            if request.node.get_closest_marker("with_media"):
                org, node, token, device, session, sync = edge_scope(client, seeded_account, app)
            else:
                from test_media_sync_requests import scope
                org, node, token, device, session = scope(client, lambda name: seeded_account(name, application=app))
                sync = None
        yield app, ordered, org, node, token, device, session, sync, database
    finally:
        race.close()
        engine.dispose()


@pytest.mark.parametrize("action", ["same", "different", "parent"])
@pytest.mark.parametrize("reverse", [False, True])
def test_l2_assignment(controlled, action, reverse):
    app, ordered, org, node, _, _, session, _, _ = controlled

    def create(client):
        return assign(client, org, node, session)

    def competing(client):
        if action == "parent":
            return parent(client, org, session)
        return assign(client, org, node, session, "assign-01" if action == "same" else "assign-02")

    left, right = ordered(create, competing, reverse)
    if action == "same":
        assert left.status_code == right.status_code == 201 and left.json() == right.json()
    elif action == "different":
        assert (left.status_code, right.status_code) == ((409, 201) if reverse else (201, 409))
        assert (left if reverse else right).json()["detail"]["code"] == "task_exists"
    else:
        assert right.status_code == 200 and left.status_code == (409 if reverse else 201)
    size = (0 if reverse else 2) if action == "parent" else 1
    assert count(app, TrainingTask) == count(app, ControlReceipt) == int(size > 0)
    with app.state.sessions() as db:
        assert db.scalars(select(TaskCommand.sequence).order_by(TaskCommand.sequence)).all() == list(range(1, size + 1))
        stream = db.get(CommandStream, node["id"])
        assert (stream.head if stream else 0) == size


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("target", ["parent", "task"])
@pytest.mark.parametrize("action", ["request", "revoke", "intent", "replay", "read", "abort", "finalize"])
@pytest.mark.with_media
def test_l1_l3_same_session(controlled, target, action, reverse):
    app, ordered, org, node, token, device, session, request, _ = controlled
    url = f"/api/v1/edge/sessions/{session['id']}/upload-sessions"
    headers = auth(token)
    requests = requests_url(org, session)

    def intent(client):
        return client.post(url, headers={**headers, "Idempotency-Key": "race-intent"},
                           json=intent_body(device, request, SHA))

    with TestClient(app) as client:
        task = assign(client, org, node, session, key="media-" + session["id"]).json()
        if action in ("replay", "read", "abort", "revoke"):
            upload = intent(client).json()["upload_session"]
            resource = "/api/v1/edge/upload-sessions/" + upload["id"]
    if action == "finalize":
        _, _, snapshot, obj = _completing_edge_upload(app, org, token, device, session, request, "race-complete")

    def control(client):
        return parent(client, org, session) if target == "parent" else cancel(client, org, task)

    def media(client):
        if action == "request":
            return client.post(requests, headers=org["oh"], json=body(node, device, capture_id=request["capture_id"]))
        if action == "revoke":
            return client.post(requests + "/" + request["id"] + "/revoke", headers=org["oh"])
        if action in ("intent", "replay"):
            return intent(client)
        if action == "read":
            return client.get(resource, headers=headers)
        if action == "abort":
            return client.post(resource + "/abort", headers=headers)
        return _finalize(app, snapshot, obj)

    result, response = ordered(control, media, reverse)
    assert result.status_code == 200
    closed = target == "parent" and not reverse
    expected = {"request": 409 if closed else 201, "intent": 409 if closed else 201,
                "read": 200, "replay": 201, "abort": 204, "revoke": 200}
    if action != "finalize":
        assert response.status_code == expected[action]
    with app.state.sessions() as db:
        assert db.get(TrainingTask, task["task_id"]).status == "cancelled"
        assert db.get(TrainingSession, session["id"]).status == ("cancelled" if target == "parent" else "planned")
        assert db.get(CommandStream, node["id"]).head == 2
        assert db.get(TaskCommand, (node["id"], 2)).envelope["payload"]["reason"] == (
            "session_cancelled" if target == "parent" else "operator_cancelled")
        sync = db.get(MediaSyncRequest, request["id"])
        if action == "request":
            assert count(app, MediaSyncRequest) == (1 if closed else 2)
        if action == "revoke":
            assert sync.status == "revoked"
        if action == "request" or (action == "intent" and closed):
            assert not sync.upload_session_id and count(app, VideoAsset) == 0
            return
        pair = db.get(UploadSession, sync.upload_session_id), db.get(VideoAsset, sync.asset_id)
        states = tuple(row.status for row in pair)
        if action == "finalize" and not closed:
            assert states == ("completed", "ready") and sync.status == "fulfilled"
        elif action == "abort" and not closed:
            assert states == ("aborted", "failed")
        elif target == "parent" or action == "revoke":
            assert states == ("failed", "failed")
        else:
            assert states == ("uploading", "pending_upload") and sync.status == "requested"


def test_pg_history_guard(controlled):
    app, _, org, node, _, _, session, _, database = controlled
    config = alembic_config(database.migration_url)
    with TestClient(app) as client:
        assert assign(client, org, node, session).status_code == 201
    with pytest.raises(RuntimeError, match="拒绝降级"):
        command.downgrade(config, "20261211_0005")
    assert count(app, TaskCommand) == 1


@pytest.mark.with_media
def test_pg_replay_lock_order(controlled):
    app, _, org, node, token, device, session, request, _ = controlled
    locks = []

    def observe(conn, cursor, statement, *args):
        sql = statement.lower().split()
        if "update" in sql and "from" in sql and "for" in sql:
            locks.append(sql[sql.index("from") + 1])

    with TestClient(app) as client:
        url = f"/api/v1/edge/sessions/{session['id']}/upload-sessions"
        headers = {**auth(token), "Idempotency-Key": "replay-check"}
        data = intent_body(device, request, SHA)
        assert client.post(url, headers=headers, json=data).status_code == 201
        event.listen(app.state.engine, "before_cursor_execute", observe)
        try:
            assert client.post(url, headers=headers, json=data).status_code == 201
        finally:
            event.remove(app.state.engine, "before_cursor_execute", observe)
    expected = ["training_sessions", "media_sync_requests", "upload_sessions", "video_assets",
                "media_objects", "edge_nodes", "edge_credentials", "devices"]
    assert list(dict.fromkeys(locks)) == expected


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("action", ["replay", "read", "abort"])
@pytest.mark.with_media
def test_l1_edge_and_worker(controlled, action, reverse):
    app, ordered, org, node, token, device, session, request, _ = controlled
    with TestClient(app) as client:
        task = assign(client, org, node, session, key="media-" + session["id"]).json()
    upload_id, asset_id, snapshot, obj = _completing_edge_upload(
        app, org, token, device, session, request, "edge-versus-worker")
    path = "/api/v1/edge/upload-sessions/" + upload_id

    def edge(client):
        if action == "replay":
            return client.post(f"/api/v1/edge/sessions/{session['id']}/upload-sessions",
                               headers={**auth(token), "Idempotency-Key": "edge-versus-worker"},
                               json=intent_body(device, request, SHA))
        if action == "read":
            return client.get(path, headers=auth(token))
        return client.post(path + "/abort", headers=auth(token))

    response, _ = ordered(edge, lambda _: _finalize(app, snapshot, obj), reverse)
    assert response.status_code == {"read": 200, "abort": 204, "replay": 201}[action]
    with app.state.sessions() as db:
        assert db.get(TrainingTask, task["task_id"]).status == "accepted"
        pair = db.get(UploadSession, upload_id).status, db.get(VideoAsset, asset_id).status
        if action == "abort" and not reverse:
            assert pair == ("aborted", "failed")
        else:
            assert pair == ("completed", "ready")
            assert db.get(MediaSyncRequest, request["id"]).status == "fulfilled"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("action", ["same", "different", "parent"])
def test_concurrent_cancellations(controlled, action, reverse):
    app, ordered, org, node, _, _, session, _, _ = controlled
    with TestClient(app) as client:
        task = assign(client, org, node, session).json()

    def operator(client):
        return cancel(client, org, task)

    def competing(client):
        if action == "parent":
            return parent(client, org, session)
        return cancel(client, org, task, key="cancel-01" if action == "same" else "cancel-02")

    left, right = ordered(operator, competing, reverse)
    assert left.status_code == right.status_code == 200
    receipt = left.json()
    reason = "session_cancelled" if action == "parent" and reverse else "operator_cancelled"
    assert receipt["reason"] == reason
    assert receipt["sequence"] == receipt["task_version"] == 2
    if action != "parent":
        assert receipt == right.json()
    else:
        assert right.json()["status"] == "cancelled"
    with app.state.sessions() as db:
        stored = db.get(TrainingTask, task["task_id"])
        assert (stored.status, stored.task_version, stored.projection_revision) == ("cancelled", 2, 2)
        assert db.get(CommandStream, node["id"]).head == 2
        commands = db.scalars(select(TaskCommand).where(
            TaskCommand.node_id == node["id"]).order_by(TaskCommand.sequence)).all()
        assert [(row.sequence, row.version) for row in commands] == [(1, 1), (2, 2)]
        event_body = commands[1].envelope
        assert event_body["type"] == "training_task.cancelled"
        assert event_body["payload"]["reason"] == reason
        assert event_body["occurred_at"] == receipt["cancelled_at"]
