import json
from copy import copy, deepcopy
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, func
from sqlalchemy.exc import TimeoutError as PoolTimeout
from swimplatform.analysis_tasks import BASE, digest, read_events
from swimplatform.analysis_tables import (
    tasks,
    runs,
    events,
    results,
    receipts,
    audit,
    keys,
    snapshots,
)
from swimplatform.config import Settings
from test_analysis_descriptor import DOC, descriptor
from test_sync_inbox import flow, send
from test_postgresql_task_control import controlled
from test_postgresql_inbox import assigned
from test_task_control import auth
from test_media_edge_intent import activate_node

EDGE = "/api/v1/edge/analysis"
ERROR = dict(code="engine_error", message="执行中断", retryable=False)


def ok(r):
    assert r.is_success, r.text
    return r.json() if r.content else None


def denied(r, status, code):
    assert r.status_code == status, r.text
    assert r.json()["detail"]["code"] == code, r.text
    if status in (401, 403, 404) or code == "stale_run":
        assert "zhiyong.transition_reason" not in r.text
    return r.json()["detail"]


class Case:
    def __init__(self, client, org, token, a, c, register=True):
        self.org = org
        self.edge = auth(token)
        self.path, self.media = descriptor(c)
        self.body = dict(capture_id=c["payload"]["capture_id"])
        self.url = (
            org["base"] + "/training-sessions/" + c["session_id"] + "/analysis-tasks"
        )
        for item in (a, c):
            ok(send(client, token, item))
        if register:
            ok(self.put(client))

    def put(self, client, **changes):
        return client.put(self.path, headers=self.edge, json={**self.media, **changes})

    def create(self, client, key="create-01", headers=None, **extra):
        return client.post(
            self.url,
            headers={**(headers or self.org["oh"]), "Idempotency-Key": key},
            json={**self.body, **extra},
        )

    def prepare(self, client, key="create-01"):
        self.created = ok(self.create(client, key))
        task = self.created["task"]
        self.tid = task["analysis_task_id"]
        self.path_task = EDGE + "/tasks/" + self.tid
        self.cancel = self.org["base"] + "/analysis-tasks/" + self.tid + "/cancel"
        result = json.loads(
            (DOC / "examples/valid/result--freestyle.json").read_bytes()
        )
        result.update(analysis_task_id=self.tid, input=task["input"])
        self.run = dict(analysis_run_id=str(uuid4()), attempt=1)
        self.start = dict(
            self.run, type="run_started", version_manifest=result["version_manifest"]
        )
        self.data = dict(
            BASE,
            **self.run,
            **task["input"],
            analysis_task_id=self.tid,
            analysis_profile=result["analysis_profile"],
            result_digest=digest(result),
            result=result,
        )
        return self

    def post(self, client, kind, data, key="event-01", headers=None):
        return client.post(
            self.path_task + "/" + kind,
            json=data,
            headers={**(headers or self.edge), "Idempotency-Key": key},
        )

    def begin(self, client):
        return self.post(client, "events", self.start)

    def submit(self, client):
        return self.post(client, "result", self.data)

    def stop(self, client, state):
        end = dict(self.run, type="run_finished", state=state)
        if state == "failed":
            end["error"] = ERROR
        return self.post(client, "events", end, "finish-01")

    def request_cancel(self, client):
        return client.post(self.cancel, json={}, headers=self.org["oh"])


@pytest.fixture
def raw(client, flow):
    org, _, token, _, _, _, (a, c, _) = flow
    return Case(client, org, token, a, c, False)


@pytest.fixture
def case(client, raw):
    ok(raw.put(client))
    return raw.prepare(client)


def test_sha(client, raw):
    assert ok(raw.put(client, sha256="A" * 64))["sha256"] == "a" * 64
    assert raw.put(client).status_code == 200


def test_numbers(client, raw):
    row = ok(raw.put(client, size_bytes=123.0, frame_rate=dict(num=30.0, den=1.0)))
    assert all(type(n) == int for n in [row["size_bytes"], *row["frame_rate"].values()])
    assert raw.put(client).status_code == 200


def test_newlines(client, raw):
    for k in ("container", "video_codec"):
        denied(raw.put(client, **{k: "mp4\n"}), 422, "validation_failed")


def test_pool(client, raw, app, monkeypatch):
    def exhausted():
        raise PoolTimeout()

    monkeypatch.setattr(app.state, "sessions", exhausted)
    r = raw.put(client)
    assert (
        denied(r, 429, "rate_limited")["retryable"] and r.headers["retry-after"] == "1"
    )


def counts(app):
    with app.state.sessions() as db:
        return [
            db.scalar(select(func.count()).select_from(table))
            for table in (
                snapshots,
                tasks,
                runs,
                events,
                keys,
                results,
                receipts,
                audit,
            )
        ]


def test_creation(client, raw, app):
    assert denied(raw.create(client), 422, "input_unavailable")["retryable"]
    assert not any(counts(app))
    ok(raw.put(client))
    denied(raw.create(client, input_id=str(uuid4())), 422, "validation_failed")
    denied(
        raw.create(
            client,
            analysis_profile=dict(profile_id="mock.synthetic", profile_version=1),
        ),
        422,
        "unknown_profile",
    )
    c = raw.prepare(client)
    assert c.created == ok(c.create(client))
    again = ok(c.create(client, "create-02", rerun_of_task_id=c.tid))
    assert again["task"]["input"] == c.created["task"]["input"]
    denied(c.create(client, rerun_of_task_id=c.tid), 409, "idempotency_conflict")
    assert (
        len(ok(client.get(EDGE + "/assignments", headers=c.edge))["assignments"]) == 2
    )


def test_success(client, case, app):
    c = case
    first = ok(c.begin(client))
    assert first == ok(c.begin(client))
    denied(c.stop(client, "succeeded"), 409, "invalid_state_transition")
    progress = dict(c.run, type="progress", progress=dict(stage="detect", fraction=0.5))
    denied(c.post(client, "events", progress), 409, "idempotency_conflict")
    ok(c.post(client, "events", progress, "progress-1"))
    receipt = ok(c.submit(client))
    before = counts(app)
    assert ok(c.submit(client)) == receipt
    end = ok(c.stop(client, "succeeded"))
    assert end["task"]["latest_run"]["finished_at"] == receipt["accepted_at"]
    assert ok(c.request_cancel(client))["task"]["state"] == "succeeded"
    with app.state.sessions() as db:
        history = read_events(db, c.tid)
        assert read_events(db, c.tid, 3) == history[3:]
        assert [e["sequence"] for e in history] == list(range(1, 8))
        assert [e["state"] for e in history if "state" in e] == [
            "accepted",
            "queued",
            "running",
            "succeeded",
        ]
        assert end["event"] == history[-2]
    for field in (
        "input_id",
        "input_revision",
        "analysis_run_id",
        "attempt",
        "version_manifest",
    ):
        b = deepcopy(c.data)
        if field == "version_manifest":
            b["result"][field]["engine_build"] = "freestyle-other"
        else:
            b[field] = 2 if field in ("input_revision", "attempt") else str(uuid4())
            if field.startswith("input"):
                b["result"]["input"][field] = b[field]
        b["result_digest"] = digest(b["result"])
        detail = denied(
            c.post(client, "result", b),
            409,
            "input_revision_mismatch" if field.startswith("input") else "stale_run",
        )
        assert detail["details"] == {"extensions": {"zhiyong.binding_mismatch": field}}
    c.data["result"]["extensions"] = {"zhiyong.test": {"value": 1}}
    c.data["result_digest"] = digest(c.data["result"])
    denied(c.submit(client), 409, "result_conflict")
    assert counts(app) == before


def test_rejections(client, case, app):
    c = case
    reject_start(client, c, app, "attempt_not_allowed", attempt=2)
    ok(c.begin(client))
    before = counts(app)
    b = deepcopy(c.data)
    b["result_digest"] = "0" * 64
    denied(c.post(client, "result", b), 422, "validation_failed")
    b["analysis_profile"] = b["result"]["analysis_profile"] = dict(
        profile_id="other.basic", profile_version=1
    )
    b["result_digest"] = digest(b["result"])
    denied(c.post(client, "result", b), 409, "profile_mismatch")
    b["input_revision"] = b["result"]["input"]["input_revision"] = 2
    b["result_digest"] = digest(b["result"])
    denied(c.post(client, "result", b), 409, "input_revision_mismatch")
    assert counts(app) == before
    ok(c.stop(client, "failed"))
    reject_start(client, c, app, "failed")
    denied(
        c.post(client, "result", dict(c.data, attempt=2)),
        409,
        "invalid_state_transition",
    )


def test_cancel_and_failure(client, case):
    c = case
    ok(c.request_cancel(client))
    assert ok(client.get(EDGE + "/assignments", headers=c.edge))["cancellations"][0][
        "cancel_requested_at"
    ]
    assert ok(c.post(client, "cancel-ack", {}))["task"]["state"] == "cancelled"
    c.tid = ok(c.create(client, "create-02"))["task"]["analysis_task_id"]
    c.path_task = EDGE + "/tasks/" + c.tid
    assert (
        ok(
            c.post(
                client, "failures", dict(error=dict(ERROR, code="input_unavailable"))
            )
        )["task"]["state"]
        == "failed"
    )


def test_matrix(client, case, app):
    c = case
    other = auth(
        activate_node(client, c.org["oh"], c.org["base"], name="N2", key="other-node")[
            1
        ]
    )
    before = counts(app)
    for op in ("events", "result", "failures", "cancel-ack"):
        for headers in ({}, c.org["oh"], auth("invalid")):
            denied(
                client.post(c.path_task + "/" + op, headers=headers, content=b"{"),
                401,
                "edge_unauthorized",
            )
        assert counts(app) == before
        body = {
            "events": c.start,
            "result": c.data,
            "failures": dict(error=dict(ERROR, code="input_unavailable")),
            "cancel-ack": {},
        }[op]
        denied(
            c.post(client, op, body, headers=auth("invalid")), 401, "edge_unauthorized"
        )
        assert counts(app) == before
        denied(c.post(client, op, body, headers=other), 403, "executor_mismatch")
        assert counts(app) == before
        denied(
            client.post(
                EDGE + "/tasks/" + str(uuid4()) + "/" + op,
                headers={**c.edge, "Idempotency-Key": "missing-1"},
                json=body,
            ),
            404,
            "not_found",
        )
        assert counts(app) == before


def test_rollback(client, case, app):
    c = case
    ok(c.begin(client))
    before = counts(app)
    for table, n in [
        ("analysis_results", 1),
        ("analysis_receipts", 1),
        ("analysis_audit", 1),
        ("analysis_runs", 1),
        ("analysis_events", 1),
        ("analysis_events", 2),
        ("analysis_tasks", 1),
    ]:

        def fault(conn, cursor, sql, *args):
            nonlocal n
            if sql.lower().startswith(("insert into " + table, "update " + table)):
                n -= 1
                if not n:
                    raise RuntimeError("中断")

        event.listen(app.state.engine, "after_cursor_execute", fault)
        try:
            with pytest.raises(RuntimeError, match="中断"):
                c.submit(client)
        finally:
            event.remove(app.state.engine, "after_cursor_execute", fault)
        assert counts(app) == before
    ok(c.submit(client))


def test_roles(client, case, seeded_account):
    c = case
    org = c.org
    reader, rh = seeded_account("reader")
    ok(
        client.post(
            "/api/v1/tenants/" + org["tenant"]["id"] + "/members",
            headers=org["oh"],
            json=dict(user_id=reader["id"], role="coach"),
        )
    )
    ok(
        client.post(
            org["base"] + "/members", headers=org["oh"], json=dict(user_id=reader["id"])
        )
    )
    denied(c.create(client, headers=rh), 404, "not_found")
    ok(
        client.put(
            c.url.removesuffix("/analysis-tasks") + "/read-grants/" + reader["id"],
            headers=org["oh"],
            json={},
        )
    )
    denied(c.create(client, headers=rh), 403, "forbidden")
    denied(client.post(c.cancel, headers=rh, json={}), 403, "forbidden")
    ok(c.create(client, headers=org["ch"]))


def test_step_four(case, client, app):
    from swimplatform.analysis_tasks import verify_submission
    from types import SimpleNamespace
    from fastapi import HTTPException

    with pytest.raises(ValueError):
        Settings(
            database_url="sqlite://",
            media_environment="production",
            analysis_mock_enabled=True,
        )
    c = case
    ok(c.begin(client))
    b = json.loads((DOC / "examples/valid/result-submission--mock.json").read_bytes())
    b["analysis_task_id"] = b["result"]["analysis_task_id"] = c.tid
    b["result_digest"] = digest(b["result"])
    denied(c.post(client, "result", b), 422, "mock_result_rejected")

    def verify(data, code):
        request = SimpleNamespace(
            app=app, state=SimpleNamespace(payload=json.dumps(data).encode())
        )
        with pytest.raises(HTTPException) as err:
            verify_submission(request, c.tid, "personal_upload")
        assert err.value.detail["code"] == code

    verify(c.data, "source_not_ingestible")
    verify(b, "mock_result_rejected")
    b["result_digest"] = "0" * 64
    verify(b, "validation_failed")
    del b["result"]["version_manifest"]
    verify(b, "validation_failed")
    denied(
        client.post(
            c.path_task + "/result", headers=c.edge, content=b" " * (1024**2 + 1)
        ),
        422,
        "validation_failed",
    )


@pytest.mark.postgresql
@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "mode", ["create", "start", "duplicate", "cancelled", "failed", "revoke"]
)
def test_pg_races(controlled, assigned, mode, reverse):
    app, ordered, org, node, token, *_ = controlled
    with TestClient(app) as client:
        c = Case(client, org, token, *assigned[1][:2])
        if mode == "create":
            left = right = c.create
        else:
            c.prepare(client)
            if mode == "start":
                left = right = c.begin
            else:
                ok(c.begin(client))
                left = c.submit
                if mode == "duplicate":
                    right = c.submit
                elif mode == "revoke":
                    path = org["base"] + "/edge-nodes/" + node["id"] + "/credentials"
                    cred = ok(client.get(path, headers=org["oh"]))[0]
                    right = lambda cl: cl.delete(
                        path + "/" + cred["id"], headers=org["oh"]
                    )
                else:
                    if mode == "cancelled":
                        ok(c.request_cancel(client))
                    right = lambda cl: c.stop(cl, mode)
    x, y = ordered(left, right, reverse, node_lock=mode == "revoke")
    if mode in ("create", "start", "duplicate"):
        assert ok(x) == ok(y)
    elif mode == "revoke":
        assert y.is_success
        assert x.status_code == (401 if reverse else 200)
    else:
        winner, loser = (y, x) if reverse else (x, y)
        ok(winner)
        denied(loser, 409, "invalid_state_transition")
    rows = counts(app)
    assert rows[1] == 1 and rows[2] == int(mode != "create")
    assert (
        rows[-3:]
        == [
            int(
                mode == "duplicate" or (mode not in ("start", "create") and not reverse)
            )
        ]
        * 3
    )


@pytest.mark.postgresql
def test_pg_locks(case, client, app):
    locks = []

    def capture(conn, cursor, sql, *args):
        sql = " ".join(sql.lower().split())
        if "for update" in sql:
            locks.append(sql.split(" from ")[1].split()[0])

    event.listen(app.state.engine, "before_cursor_execute", capture)
    try:
        for fn in (case.begin, case.submit, case.submit):
            locks.clear()
            ok(fn(client))
            assert locks == [
                "training_sessions",
                "analysis_tasks",
                "analysis_runs",
                "edge_nodes",
                "edge_credentials",
            ]
    finally:
        event.remove(app.state.engine, "before_cursor_execute", capture)


def test_edge_boundaries(client, case, flow):
    c = case
    org, node, token, *_ = flow
    sites = "/api/v1/tenants/" + org["tenant"]["id"] + "/sites"
    foreign = ok(client.post(sites, headers=org["oh"], json={"name": "other"}))
    remote = auth(
        activate_node(client, org["oh"], sites + "/" + foreign["id"], key="other-site")[
            1
        ]
    )
    assert ok(client.get(EDGE + "/assignments", headers=remote)) == {
        "assignments": [],
        "cancellations": [],
    }
    denied(c.post(client, "result", {}, headers=remote), 404, "not_found")
    denied(c.post(client, "events", c.start, headers=remote), 404, "not_found")
    denied(
        client.post(c.cancel, headers=org["oh"], json={"reason": "Bearer secret"}),
        422,
        "validation_failed",
    )
    path = org["base"] + "/edge-nodes/" + node["id"] + "/credentials"
    cred = ok(client.get(path, headers=org["oh"]))[0]
    ok(client.delete(path + "/" + cred["id"], headers=org["oh"]))
    for headers in (org["oh"], c.edge, {}):
        denied(
            client.get(EDGE + "/assignments", headers=headers), 401, "edge_unauthorized"
        )
    denied(c.submit(client), 401, "edge_unauthorized")


def test_run_identity(client, case):
    c = case
    ok(c.begin(client))
    other = ok(c.create(client, "second-key"))
    tid = other["task"]["analysis_task_id"]
    wrong = dict(
        c.run, type="progress", progress=dict(stage="detect", fraction=0.5), attempt=2
    )
    denied(c.post(client, "events", wrong, "different-key"), 409, "stale_run")
    denied(
        c.post(client, "events", dict(c.start, sequence=3)), 422, "validation_failed"
    )
    denied(
        c.post(
            client,
            "events",
            dict(
                c.run,
                type="run_finished",
                state="failed",
                error=dict(ERROR, message="/secret/file"),
            ),
        ),
        422,
        "validation_failed",
    )
    denied(
        c.post(client, "failures", dict(error=dict(ERROR, code="input_unavailable"))),
        409,
        "invalid_state_transition",
    )
    c.path_task = EDGE + "/tasks/" + tid
    denied(c.begin(client), 409, "stale_run")


def test_bad_result(client, case, app):
    c = case
    ok(c.begin(client))
    before = counts(app)
    for changes in (
        dict(quality_gate=dict(c.data["result"]["quality_gate"], status="blocked")),
        dict(analysis_task_id=str(uuid4())),
        dict(input=dict(c.data["result"]["input"], input_revision=2)),
        dict(metrics=[]),
        dict(version_manifest={}),
    ):
        result = {**c.data["result"], **changes}
        denied(
            c.post(
                client,
                "result",
                dict(c.data, result=result, result_digest=digest(result)),
            ),
            422,
            "validation_failed",
        )
    assert counts(app) == before


def test_explicit_mock(client, raw, app, monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr(
        app.state, "settings", replace(app.state.settings, analysis_mock_enabled=True)
    )
    ok(raw.put(client))
    b = json.loads((DOC / "examples/valid/result-submission--mock.json").read_bytes())
    task = ok(
        raw.create(client, analysis_profile=b["analysis_profile"], parameters={})
    )["task"]
    raw.path_task = EDGE + "/tasks/" + task["analysis_task_id"]
    b.update(task["input"], analysis_task_id=task["analysis_task_id"], attempt=1)
    b["result"].update(input=task["input"], analysis_task_id=task["analysis_task_id"])
    b["result_digest"] = digest(b["result"])
    ok(
        raw.post(
            client,
            "events",
            dict(
                type="run_started",
                attempt=1,
                analysis_run_id=b["analysis_run_id"],
                version_manifest=b["result"]["version_manifest"],
            ),
        )
    )
    assert ok(raw.post(client, "result", b))["provenance_kind"] == "mock"
    from swimplatform.analysis_tables import actions

    path = raw.org["base"] + "/analysis-tasks/" + task["analysis_task_id"] + "/report"
    h = raw.org["oh"]
    doc = ok(client.get(path, headers=h))
    assert doc["report"]["provenance"] == dict(
        kind="mock", placeholder_id="AG-M01", label="Mock / 非真实分析"
    )
    for suffix in ("/publish", "/withdraw"):
        denied(
            client.post(
                path + suffix,
                headers=h,
                json={"expected_version": 0} if suffix == "/publish" else None,
            ),
            422,
            "mock_result_rejected",
        )
    assert ok(client.get(path, headers=h)) == doc
    with app.state.sessions() as db:
        assert not db.execute(select(actions)).first()


def task_snapshot(app, case):
    with app.state.sessions() as db:
        task = db.execute(select(tasks).filter_by(id=case.tid)).one()
        history = read_events(db, case.tid)
    return task, history, counts(app)


@pytest.mark.parametrize("scope", ["nonmember", "no_site", "no_session_read"])
def test_cancel_hides_task(client, case, app, seeded_account, scope):
    actor, headers = seeded_account("outsider")
    org = case.org
    if scope != "nonmember":
        ok(
            client.post(
                "/api/v1/tenants/" + org["tenant"]["id"] + "/members",
                headers=org["oh"],
                json=dict(user_id=actor["id"], role="coach"),
            )
        )
    if scope == "no_session_read":
        ok(
            client.post(
                org["base"] + "/members",
                headers=org["oh"],
                json=dict(user_id=actor["id"]),
            )
        )
    before = task_snapshot(app, case)
    real = client.post(case.cancel, headers=headers, json={})
    missing = client.post(
        case.cancel.replace(case.tid, str(uuid4())), headers=headers, json={}
    )
    assert real.status_code == missing.status_code == 404
    assert real.content == missing.content
    assert task_snapshot(app, case) == before


def test_cancel_rejects_nul(client, case, app):
    before = task_snapshot(app, case)
    response = client.post(
        case.cancel, headers=case.org["oh"], json={"reason": "a\x00b"}
    )
    denied(response, 422, "validation_failed")
    assert task_snapshot(app, case) == before


def test_edge_error_rejects_nul(client, case, app):
    ok(case.begin(client))
    before = task_snapshot(app, case)
    body = dict(
        case.run,
        type="run_finished",
        state="failed",
        error=dict(ERROR, message="a\x00b"),
    )
    denied(case.post(client, "events", body, "end-with-nul"), 422, "validation_failed")
    assert task_snapshot(app, case) == before


def test_create_normalizes_profile_and_ids(client, raw, app):
    ok(raw.put(client))
    capture = raw.body["capture_id"]
    profile = dict(profile_id="freestyle.basic", profile_version=1.0)
    first = ok(raw.create(client, capture_id=capture.upper(), analysis_profile=profile))
    assert first["capture_id"] == capture
    assert type(first["task"]["analysis_profile"]["profile_version"]) is int
    profile["profile_version"] = 1
    assert ok(raw.create(client, analysis_profile=profile)) == first
    tid = first["task"]["analysis_task_id"]
    rerun = ok(raw.create(client, "second-key", rerun_of_task_id=tid.upper()))
    assert rerun["task"]["rerun_of_task_id"] == tid
    assert ok(raw.create(client, "second-key", rerun_of_task_id=tid)) == rerun
    with app.state.sessions() as db:
        saved = db.scalar(select(tasks.c.data).filter_by(id=tid))
        assert type(saved["analysis_profile"]["profile_version"]) is int


def test_pending_cancel_blocks_start_until_ack(client, case, app):
    pending = ok(case.request_cancel(client))
    assert pending["cancel_requested_at"] and pending["task"]["state"] == "queued"
    reject_start(client, case, app, "cancel_pending")
    ack = case.post(client, "cancel-ack", {})
    assert ack.status_code == 200
    assert ack.json()["task"]["state"] == "cancelled"
    with app.state.sessions() as db:
        assert (
            db.scalar(
                select(func.count()).select_from(runs).filter_by(task_id=case.tid)
            )
            == 0
        )
        assert [e["state"] for e in read_events(db, case.tid)] == [
            "accepted",
            "queued",
            "cancelled",
        ]


def assert_transition(response, reason=None):
    detail = denied(response, 409, "invalid_state_transition")
    expected = dict(
        code="invalid_state_transition",
        message="分析请求未通过校验或当前状态不允许该操作",
        retryable=False,
    )
    if reason:
        expected["details"] = {"extensions": {"zhiyong.transition_reason": reason}}
    assert detail == expected


def reject_start(client, case, app, reason, attempt=1):
    before = task_snapshot(app, case)
    response = case.post(client, "events", dict(case.start, attempt=attempt))
    assert_transition(response, reason)
    assert task_snapshot(app, case) == before


def fail_before_start(client, case):
    ok(case.post(client, "failures", dict(error=dict(ERROR, code="input_unavailable"))))


@pytest.mark.parametrize(
    "state,reason",
    [
        ("failed_before", "failed"),
        ("failed_after", "failed"),
        ("cancelled", "cancelled"),
        ("cancel_pending", "cancel_pending"),
        ("queued", "attempt_not_allowed"),
        ("running", "attempt_not_allowed"),
        ("succeeded", "attempt_not_allowed"),
    ],
)
def test_start_rejection_priority(client, case, app, state, reason):
    if state == "failed_before":
        fail_before_start(client, case)
    elif state in ("failed_after", "running", "succeeded"):
        ok(case.begin(client))
        if state == "failed_after":
            ok(case.stop(client, "failed"))
        elif state == "succeeded":
            ok(case.submit(client))
    elif state in ("cancelled", "cancel_pending"):
        ok(case.request_cancel(client))
        if state == "cancelled":
            ok(case.post(client, "cancel-ack", {}))
    if reason != "attempt_not_allowed":
        reject_start(client, case, app, reason)
    reject_start(client, case, app, reason, attempt=2)


def test_start_cancel_beyond_poll_limit(client, case, app):
    cases = [
        case,
        copy(case).prepare(client, "create-02"),
        copy(case).prepare(client, "create-03"),
    ]
    for item in cases:
        ok(item.request_cancel(client))
    pending = ok(client.get(EDGE + "/assignments?limit=1", headers=case.edge))[
        "cancellations"
    ]
    assert len(pending) == 1
    listed = pending[0]["task"]["analysis_task_id"]
    assert listed in {item.tid for item in cases}
    for item in cases:
        if item.tid != listed:
            reject_start(client, item, app, "cancel_pending")
            assert item.post(client, "cancel-ack", {}).status_code == 200


@pytest.mark.parametrize("terminal", ["cancelled", "failed"])
def test_rejected_start_key_rechecked(client, case, app, terminal):
    ok(case.request_cancel(client))
    reject_start(client, case, app, "cancel_pending")
    if terminal == "failed":
        fail_before_start(client, case)
    else:
        ack = case.post(client, "cancel-ack", {})
        assert ack.status_code == 200
        before = task_snapshot(app, case)
        replay = case.post(client, "cancel-ack", {})
        assert replay.status_code == 200 and replay.json() == ack.json()
        assert task_snapshot(app, case) == before
    reject_start(client, case, app, terminal)
    if terminal == "failed":
        before = task_snapshot(app, case)
        assert_transition(case.post(client, "cancel-ack", {}))
        assert task_snapshot(app, case) == before


@pytest.mark.parametrize("state", ["running", "cancelled", "succeeded"])
def test_started_replay_current_state(client, case, app, state):
    original = ok(case.begin(client))["event"]
    requested = ok(case.request_cancel(client))["cancel_requested_at"]
    assert requested
    if state == "cancelled":
        ok(case.stop(client, state))
    elif state == "succeeded":
        ok(case.submit(client))
    before = task_snapshot(app, case)
    replay = case.begin(client)
    assert replay.status_code == 200
    body = replay.json()
    assert body["event"] == original
    assert body["task"]["state"] == state
    assert body["cancel_requested_at"] == requested
    assert task_snapshot(app, case) == before
    assert_transition(case.post(client, "cancel-ack", {}))
    assert task_snapshot(app, case) == before


def test_transition_reason_only_on_start(client, case, app):
    ok(case.begin(client))
    before = task_snapshot(app, case)
    stale = dict(case.start, analysis_run_id=str(uuid4()))
    denied(case.post(client, "events", stale, "stale-01"), 409, "stale_run")
    assert task_snapshot(app, case) == before
    ok(case.stop(client, "failed"))
    before = task_snapshot(app, case)
    for op, body in [
        (
            "events",
            dict(
                case.run, type="progress", progress=dict(stage="detect", fraction=0.5)
            ),
        ),
        ("events", dict(case.run, type="run_finished", state="cancelled")),
        ("failures", dict(error=dict(ERROR, code="input_unavailable"))),
        ("cancel-ack", {}),
        ("result", case.data),
    ]:
        assert_transition(case.post(client, op, body, "denied-01"))
        assert task_snapshot(app, case) == before


@pytest.mark.postgresql
@pytest.mark.parametrize("cancel_first", [True, False])
def test_pg_start_cancel_order(controlled, assigned, cancel_first):
    app, ordered, org, _, token, *_ = controlled
    with TestClient(app) as client:
        case = Case(client, org, token, *assigned[1][:2]).prepare(client)
    before = counts(app)
    started, cancelled = ordered(case.begin, case.request_cancel, cancel_first)
    requested = ok(cancelled)["cancel_requested_at"]
    task, _, after = task_snapshot(app, case)
    assert requested and task.cancel_at == requested
    if cancel_first:
        assert_transition(started, "cancel_pending")
        assert task.state == "queued" and after == before and after[2] == 0
    else:
        assert started.status_code == 200
        assert task.state == "running" and after[2] == 1
