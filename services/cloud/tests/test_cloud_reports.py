"""使用合成任务和独立数据库覆盖教练报告。"""

from uuid import uuid4
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from swimplatform.analysis_contract import validate
from swimplatform.analysis_tasks import digest
from swimplatform.analysis_tables import reports, actions, snapshots
from swimplatform.jcs import canonicalize
from swimplatform.models import (
    CaptureOwnership,
    CaptureOwnershipHistory,
    TrainingSession,
)
from swimplatform.report_body import derive
from test_analysis_tasks import (
    Case,
    case,
    raw,
    flow,
    controlled,
    assigned,
    ok,
    denied,
    task_snapshot,
    EDGE,
)
from test_participation import group, assign
from test_media_foundation import create_intent


def routes(c):
    path = c.cancel.removesuffix("/cancel")
    return [
        c.url,
        path,
        path + "/events",
        path + "/result",
        path + "/report",
        path + "/report/publish",
        path + "/report/withdraw",
    ]


def calls(client, c, headers, replace=None):
    for i, url in enumerate(routes(c)):
        if replace:
            url = url.replace(*replace)
        response = client.request(
            "GET" if i < 5 else "POST",
            url,
            headers=headers,
            json={"expected_version": 0} if i == 5 else None,
        )
        assert response.headers["cache-control"] == "private, no-store"
        yield response


def complete(client, c):
    ok(c.begin(client))
    return ok(c.submit(client))


def test_coach_chain(client, case, app):
    c = case
    h = c.org["ch"]
    listing, path, events, result, report, pub, withdraw = routes(c)
    assert ok(c.create(client)) == c.created
    assert (
        ok(client.get(EDGE + "/assignments", headers=c.edge))["assignments"][0]["task"]
        == c.created["task"]
    )
    assert ok(c.begin(client)) == ok(c.begin(client))
    ok(
        c.post(
            client,
            "events",
            dict(c.run, type="progress", progress=dict(stage="detect", fraction=0.5)),
            "progress-1",
        )
    )
    assert ok(client.get(path, headers=h))["task"]["state"] == "running"
    for r in list(calls(client, c, h))[3:]:
        denied(r, 404, "result_not_available")
    receipt = ok(c.submit(client))
    assert receipt == ok(c.submit(client))
    denied(client.post(withdraw, headers=h), 409, "invalid_state_transition")
    denied(client.post(pub, headers=h), 422, "validation_failed")
    responses = [ok(r) for r in calls(client, c, h)]
    page, detail, history, result_data, initial, published, withdrawn = responses
    assert page == dict(items=[detail], next_cursor=None)
    assert result_data == c.data["result"]
    assert initial["subject"] is None
    assert initial["report"]["generated_at"] == receipt["accepted_at"]
    states = ["pending_review", "published", "withdrawn"]
    for doc, state in zip(responses[4:], states):
        validate("cloud-report", doc["report"])
        assert doc["report"]["publication"]["state"] == state
        assert canonicalize({**doc["report"], "publication": None}) == canonicalize(
            {**initial["report"], "publication": None}
        )
    assert ok(client.post(withdraw, headers=h)) == withdrawn
    body = {"expected_version": 0}
    again = ok(client.post(pub, headers=h, json=body))
    assert again == ok(client.post(pub, headers=h, json=body))
    assert again["report"]["publication"]["withdrawn_at"] is None
    denied(
        client.post(pub, headers=h, json={"expected_version": 1}), 409, "state_conflict"
    )
    seq = 0
    seen = []
    while True:
        chunk = ok(
            client.get(events, headers=h, params=dict(after_sequence=seq, limit=2))
        )
        if not chunk["items"]:
            assert seq == chunk["next_after_sequence"]
            break
        seen += chunk["items"]
        seq = chunk["next_after_sequence"]
    assert seen == history["items"]
    assert [e["sequence"] for e in seen] == list(range(1, seq + 1))
    assert [e["state"] for e in seen if e["type"] == "state_changed"] == [
        "accepted",
        "queued",
        "running",
        detail["task"]["state"],
    ]
    assert detail["task"]["state"] == "succeeded"
    with app.state.sessions() as db:
        records = db.execute(select(actions).order_by(actions.c.sequence)).all()
        assert [r.action for r in records] == ["publish", "withdraw", "publish"]
        for r, doc, field in zip(
            records,
            [published, withdrawn, again],
            ["reviewed", "withdrawn", "reviewed"],
        ):
            assert r.actor_id == c.org["coach"]["id"] and r.roster_version == 0
            assert r.acted_at == doc["report"]["publication"][field + "_at"]
            assert doc["report"]["publication"][field + "_by_display_name"] == "coach"
        assert db.scalar(select(reports.c.data)) == derive(
            result_data, receipt, result_data["input"], detail
        )
    assert ok(c.submit(client)) == receipt
    assert ok(client.get(report, headers=h)) == again


def test_derivation(client, case, app, monkeypatch):
    ok(case.begin(client))
    before = task_snapshot(app, case)

    def fault(*args):
        raise RuntimeError("派生中断")

    with monkeypatch.context() as patch:
        patch.setattr("swimplatform.analysis_tasks.derive", fault)
        with pytest.raises(RuntimeError, match="派生中断"):
            case.submit(client)
    assert before == task_snapshot(app, case)
    result = case.data["result"]
    result["evidence"] += [
        dict(result["evidence"][0], evidence_id=str(uuid4()))
        for _ in range(211 - len(result["evidence"]))
    ]
    result["quality_gate"].update(status="degraded")
    case.data["result_digest"] = digest(result)
    receipt = ok(case.submit(client))
    doc = ok(client.get(routes(case)[4], headers=case.org["oh"]))["report"]
    assert len(doc["evidence"]) == 211 and doc["evidence"] == result["evidence"]
    assert doc["quality_gate"]["status"] == "degraded"
    assert doc["diagnostics"][0]["review_state"] == "needs_review"
    assert any(m.get("reason_text") for m in doc["metrics"])

    def calculate(r):
        return derive(r, receipt, r["input"], case.created)

    assert canonicalize(calculate(result)) == canonicalize(calculate(deepcopy(result)))
    x = deepcopy(result)
    x["diagnostics"][0]["diagnostic_key"] = "future.key"
    x["metrics"] = [
        dict(
            metric_key="future.key",
            availability="unavailable",
            reason_code="later",
            evidence_refs=[],
        )
    ]
    new = calculate(x)
    assert new["metrics"][0]["reason_text"] == "暂不可用（代码 later）"
    assert (
        new["metrics"][0]["display_name"] == "future.key"
        and new["metrics"][0]["unit_display"] is None
    )
    assert new["diagnostics"][0]["title"] == "未登记诊断（future.key）"
    assert "sufficient" in new["quality_gate"]["checks"][0]["text"]


def test_authorization(client, case, app, seeded_account, monkeypatch):
    c = case
    complete(client, c)
    org = c.org
    tenant = org["base"].split("/sites/")[0]
    h = org["oh"]

    def actor(name, role=None):
        u, headers = seeded_account(name, domain="example.com")
        if role:
            ok(
                client.post(
                    tenant + "/members",
                    headers=h,
                    json=dict(user_id=u["id"], role=role),
                )
            )
            if role != "admin":
                ok(
                    client.post(
                        org["base"] + "/members", headers=h, json=dict(user_id=u["id"])
                    )
                )
        return u["id"], headers

    def matrix(headers, status, replace=None):
        for i, r in enumerate(calls(client, c, headers, replace)):
            assert r.status_code == (
                status if isinstance(status, int) else status[i >= 5]
            ), r.text
            if r.status_code == 404:
                denied(r, 404, "not_found")
                assert c.tid not in r.text and "report" not in r.text

    matrix({}, 401)
    matrix(actor("访客")[1], 404)
    matrix(actor("学员甲", "athlete")[1], 404)
    matrix(org["ch"], 200)
    matrix(h, 200)
    matrix(actor("管理员甲", "admin")[1], 200)
    for field in ("tenant", "site"):
        matrix(h, 404, (org[field]["id"], str(uuid4())))
    uid, rh = actor("教练乙", "coach")
    matrix(rh, 404)
    sid = c.created["session_id"]
    grant = c.url.removesuffix("/analysis-tasks") + "/read-grants/" + uid
    asset = ok(create_intent(client, org, sid))["asset"]["id"]
    ok(
        client.put(
            org["base"] + "/video-assets/" + asset + "/read-grants/" + uid,
            headers=h,
            json={},
        )
    )
    matrix(rh, 404)
    ok(client.put(grant, headers=h, json={}))
    matrix(rh, [200, 403])

    def reference(ident):
        with app.state.sessions() as db:
            x = db.scalar(select(snapshots.c.data))
            x["media"][0].update(media_ref_kind="cloud_video_asset", media_ref_id=ident)
            db.execute(snapshots.update().values(data=x))
            db.commit()

    reference(str(uuid4()))
    hidden = list(calls(client, c, h))
    assert ok(hidden[0]) == {"items": [], "next_cursor": None}
    for response in hidden[1:]:
        denied(response, 404, "not_found")
    reference(asset)
    matrix(rh, [200, 403])
    # 当前 A-read 继承 S-read。单独模拟媒体谓词收紧，验证不能绕过这次检查。
    with monkeypatch.context() as patch:
        patch.setattr("swimplatform.report_reads.can_read_asset", lambda *args: False)
        filtered = list(calls(client, c, rh))
        assert ok(filtered[0]) == {"items": [], "next_cursor": None}
        for r in filtered[1:]:
            denied(r, 404, "not_found")
    ok(client.delete(org["base"] + "/members/" + uid, headers=h))
    matrix(rh, 404)
    ok(client.post(org["base"] + "/members", headers=h, json=dict(user_id=uid)))
    ok(client.delete(grant, headers=h))
    matrix(rh, 404)


def participants(client, c):
    tenant = c.org["base"].split("/sites/")[0]
    h = c.org["oh"]
    ids = [
        ok(client.post(tenant + "/athletes", headers=h, json=dict(display_name=name)))[
            "athlete_id"
        ]
        for name in ("学员甲", "学员乙")
    ]
    lesson = c.url.removesuffix("/analysis-tasks")
    ok(client.put(lesson + "/participants", headers=h, json=group(0, *ids)))
    return lesson + "/captures/" + c.body["capture_id"] + "/athlete", *ids


def test_interlock(client, case, app):
    c = case
    complete(client, c)
    h = c.org["oh"]
    url, a, b = participants(client, c)

    def set_owner(version, aid):
        return client.put(url, headers=h, json=assign(version, aid))

    first = routes(c)[4]
    c.prepare(client, "second-01")
    complete(client, c)
    second = routes(c)[4]
    for path in (first, second):
        ok(client.post(path + "/publish", headers=h, json=dict(expected_version=1)))
    ok(set_owner(1, a))
    assert ok(set_owner(2, a))["version"] == 2
    assert ok(client.get(first, headers=h))["subject"] == dict(
        athlete_id=a, display_name="学员甲"
    )
    assert ok(client.get(first, headers=c.org["ch"]))["subject"] == dict(
        athlete_id=a, display_name=None
    )
    for path in (first, second):
        for value in (b, None):
            denied(set_owner(2, value), 409, "report_published")
        ok(client.post(path + "/withdraw", headers=h))
    ok(set_owner(2, b))
    ok(set_owner(3, None))
    ok(client.post(first + "/publish", headers=h, json=dict(expected_version=4)))
    denied(set_owner(4, a), 409, "report_published")
    with app.state.sessions() as db:
        assert len(list(db.scalars(select(CaptureOwnershipHistory)))) == 3
        assert db.scalar(select(CaptureOwnership)) is None
        assert db.scalar(select(TrainingSession.roster_version)) == 4


@pytest.mark.postgresql
@pytest.mark.parametrize("mode", ["first", "change", "withdraw"])
@pytest.mark.parametrize("reverse", [False, True])
def test_report_race(controlled, assigned, mode, reverse):
    app, ordered, org, _, token, *_ = controlled
    h = org["oh"]
    with TestClient(app) as client:
        c = Case(client, org, token, *assigned[1][:2]).prepare(client)
        complete(client, c)
        url, a, b = participants(client, c)
        if mode == "change":
            ok(client.put(url, headers=h, json=assign(1, a)))
        version = 2 if mode == "change" else 1
        pub, withdraw = routes(c)[5:]

    def left(cl):
        return cl.post(pub, headers=h, json=dict(expected_version=version))

    def right(cl):
        if mode == "withdraw":
            return cl.post(withdraw, headers=h)
        return cl.put(url, headers=h, json=assign(version, b))

    x, y = ordered(left, right, reverse)
    if mode != "withdraw" and reverse:
        denied(x, 409, "state_conflict")
    else:
        ok(x)
    if mode == "change" and not reverse:
        denied(y, 409, "report_published")
    elif mode == "withdraw" and reverse:
        denied(y, 409, "invalid_state_transition")
    else:
        ok(y)
    with app.state.sessions() as db:
        expected = (
            "pending_review"
            if x.status_code == 409
            else "withdrawn"
            if mode == "withdraw" and not reverse
            else "published"
        )
        assert db.scalar(select(reports.c.state)) == expected
        assert db.scalar(select(CaptureOwnership.athlete_id)) == (
            None if mode == "withdraw" else a if y.status_code == 409 else b
        )
        assert db.scalar(select(TrainingSession.roster_version)) == version + int(
            mode != "withdraw" and y.is_success
        )
        assert (
            len(db.execute(select(actions)).all())
            == {"pending_review": 0, "published": 1, "withdrawn": 2}[expected]
        )


def test_pagination_and_failure(app, client, raw, monkeypatch):
    from datetime import UTC, datetime
    from test_analysis_tasks import fail_before_start

    monkeypatch.setattr(
        app.state, "clock", lambda: datetime(2026, 12, 28, tzinfo=UTC), raising=False
    )
    ok(raw.put(client))
    c = raw.prepare(client)
    h = c.org["oh"]
    fail_before_start(client, c)
    assert ok(client.get(routes(c)[1], headers=h))["task"]["state"] == "failed"
    for response in list(calls(client, c, h))[3:]:
        denied(response, 404, "result_not_available")
    ids = [c.tid] + [
        ok(c.create(client, "create-%02d" % i))["task"]["analysis_task_id"]
        for i in range(2, 5)
    ]
    params = dict(limit=1, **c.body)
    seen = []
    while True:
        page = ok(client.get(c.url, headers=h, params=params))
        seen.append(page["items"][0]["task"]["analysis_task_id"])
        if not page["next_cursor"]:
            break
        params["cursor"] = page["next_cursor"]
        denied(
            client.get(c.url, headers=h, params=dict(params, capture_id=str(uuid4()))),
            422,
            "invalid_cursor",
        )
    assert seen == sorted(ids, reverse=True)
    for url, query in [
        (c.url, "limit=101"),
        (c.url, "limit=0"),
        (routes(c)[2], "after_sequence=-1"),
        (routes(c)[2], "limit=501"),
    ]:
        assert client.get(url + "?" + query, headers=h).status_code == 422


def test_report_migration(request, app, case, client, monkeypatch):
    from alembic import command
    from alembic.operations import Operations
    from sqlalchemy import inspect, text
    from test_media_migration_guards import alembic_config

    engine = app.state.engine
    url = str(engine.url)
    if engine.dialect.name == "postgresql":
        env = request.getfixturevalue("pg_environment")
        url = env.url(
            user=env.migration_user,
            password=env.migration_password,
            database=engine.url.database,
        )
    cfg = alembic_config(url)
    previous = "20261226_0009"
    complete(client, case)
    with pytest.raises(RuntimeError, match="analysis_reports=1"):
        command.downgrade(cfg, previous)
    assert inspect(engine).has_table("analysis_report_actions")
    # 构造旧版已接纳的结果，保留接纳、审计和事件行。
    with engine.begin() as conn:
        conn.execute(reports.delete())
    command.downgrade(cfg, previous)
    original = Operations.create_table

    def interrupt(self, name, *args, **kwargs):
        if name == "analysis_report_actions":
            raise RuntimeError("中断")
        return original(self, name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Operations, "create_table", interrupt)
        with pytest.raises(RuntimeError, match="中断"):
            command.upgrade(cfg, "head")
    assert not inspect(engine).has_table("analysis_reports")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == previous
    command.upgrade(cfg, "head")
    command.downgrade(cfg, previous)
    command.upgrade(cfg, "head")
    if engine.dialect.name == "postgresql":
        from sqlalchemy import create_engine

        migration = create_engine(url)
        with migration.begin() as conn:
            conn.execute(
                text(
                    "GRANT SELECT ON analysis_reports TO "
                    + conn.dialect.identifier_preparer.quote(env.app_user)
                )
            )
        migration.dispose()
    assert (
        ok(client.get(routes(case)[3], headers=case.org["oh"])) == case.data["result"]
    )
    ok(case.submit(client))
    denied(
        client.get(routes(case)[4], headers=case.org["oh"]), 404, "result_not_available"
    )


def test_gets_are_read_only(client, case, app):
    from sqlalchemy import event

    complete(client, case)

    def forbid_writes(conn, cursor, sql, *args):
        assert sql.strip().split()[0].upper() not in {"INSERT", "UPDATE", "DELETE"}

    event.listen(app.state.engine, "before_cursor_execute", forbid_writes)
    try:
        for path in routes(case)[:5]:
            ok(client.get(path, headers=case.org["ch"]))
    finally:
        event.remove(app.state.engine, "before_cursor_execute", forbid_writes)
