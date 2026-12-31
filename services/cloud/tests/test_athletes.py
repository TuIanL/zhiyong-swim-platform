import logging
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import SEEDED_PASSWORD_HASH
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from swimplatform.models import (
    AthleteBindingHistory,
    AuthSession,
    CoachAthleteRelation,
    User,
)
from swimplatform.security import token_hash


class World:
    def __init__(self, app, client):
        self.app, self.client = app, client
        self.ids = {}
        self.headers = {"匿名": {}}
        self.add("管理员甲")
        self.tid = self.call(
            "POST", "/api/v1/tenants", 201, body={"name": "机构甲", "slug": "team-a"}
        )["id"]
        self.t = "/api/v1/tenants/" + self.tid
        self.site = self.call("POST", self.t + "/sites", 201, body={"name": "场馆甲"})[
            "id"
        ]
        self.s = self.t + "/sites/" + self.site
        self.a = self.t + "/athletes"
        self.add("教练甲", "coach")
        self.p = self.create("学员甲")

    def call(self, method, path, status=200, who="管理员甲", body=None):
        r = self.client.request(method, path, headers=self.headers[who], json=body)
        assert r.status_code == status, (method, path, who, r.status_code, r.text)
        return r.json() if r.content else None

    def create(self, name):
        return (
            self.a
            + "/"
            + self.call("POST", self.a, 201, body={"display_name": name})["athlete_id"]
        )

    def add(self, name, role=None, site=True):
        token = secrets.token_hex(32)
        self.headers[name] = {"Authorization": "Bearer " + token}
        with self.app.state.sessions() as db:
            u = User(
                email=f"{uuid4()}@example.com",
                display_name=name,
                password_hash=SEEDED_PASSWORD_HASH,
            )
            db.add(u)
            db.flush()
            self.ids[name] = u.id
            db.add(
                AuthSession(
                    token_hash=token_hash(token),
                    user_id=u.id,
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                )
            )
            db.commit()
        if role:
            self.join(name, role, site)
        return u.id

    def join(self, name, role, site=True):
        data = {"user_id": self.ids[name]}
        self.call("POST", self.t + "/members", 201, body=dict(data, role=role))
        if site:
            self.call("POST", self.s + "/members", 201, body=data)

    @property
    def link(self):
        return self.p + "/coaches/" + self.ids["教练甲"]

    @property
    def aid(self):
        return self.p.split("/")[-1]


@pytest.fixture
def world(app, client):
    return World(app, client)


def test_profiles(world, caplog):
    w = world
    w.add("管理员乙", "admin", False)
    coach = "教练甲"
    w.call("GET", w.t + "/members", 403, coach)
    assert w.call("GET", w.a, 200, coach) == {"items": [], "next_cursor": None}
    w.call("PUT", w.link, 204)
    w.call("PUT", w.link, 204, "管理员乙")
    expected = [{"user_id": w.ids[coach], "display_name": coach}]
    assert w.call("GET", w.p, 200, coach)["coaches"] == expected
    assert w.call("GET", w.a, 200, coach)["items"][0]["coaches"] == expected
    data = {"note": "测试备注" * 125, "level": "入门"}
    w.call("PATCH", w.p, 200, coach, data)
    w.call("PATCH", w.p, 403, coach, {"display_name": "学员乙", "level": "提高"})
    assert w.call("GET", w.p)["level"] == "入门"
    w.call(
        "PATCH",
        w.p,
        body={"display_name": "学员乙", "gender": "female", "birth_year": 2001},
    )
    for bad in [
        {"note": data["note"] + "尾"},
        {"display_name": "学员甲" * 40},
        {"display_name": "   "},
        {"birthday": "学员甲"},
        {"birth_year": 3000},
        {"gender": "测试备注"},
        {"level": "学员甲\0"},
    ]:
        error = w.call("PATCH", w.p, 422, body=bad)
        assert set(error["detail"]) == {"code", "message"}
        assert not any(
            v in str(error) + caplog.text for v in ("学员甲", "测试备注", "input")
        )
    second = w.create("学员丙")
    w.call("PUT", second + "/coaches/" + w.ids[coach], 204)
    w.create("学员丁")
    page = w.call("GET", w.a + "?limit=1", 200, coach)
    assert set(page) == {"items", "next_cursor"} and page["next_cursor"]
    assert page["items"][0]["athlete_id"] == second.split("/")[-1]
    path = w.a + "?cursor=" + page["next_cursor"]
    w.call("GET", path, 422)
    w.call("DELETE", w.link, 204, "管理员乙")
    w.call("DELETE", w.link, 204)
    assert w.call("GET", path, 200, coach)["items"] == []
    w.call("GET", w.p, 404, coach)
    with w.app.state.sessions() as db:
        link = db.scalars(
            select(CoachAthleteRelation).filter_by(athlete_id=w.aid)
        ).one()
        assert (link.started_by, link.ended_by) == (
            w.ids["管理员甲"],
            w.ids["管理员乙"],
        )
        assert link.started_at and link.ended_at
    site = w.call("GET", w.s + "/members", 200, "管理员乙")
    assert site == {
        "items": [dict(**expected[0], role="coach")],
        "next_cursor": None,
        "managers_have_implicit_access": True,
    }
    w.call("PUT", w.link, 204)
    w.call("PATCH", w.t + "/members/" + w.ids[coach], body={"role": "athlete"})
    w.call("GET", w.p, 404, coach)
    w.call("PATCH", w.t + "/members/" + w.ids[coach], body={"role": "coach"})
    w.call("GET", w.p, 404, coach)
    with w.app.state.sessions() as db:
        rows = db.scalars(
            select(CoachAthleteRelation).filter_by(athlete_id=w.aid)
        ).all()
        assert len(rows) == 2 and all(r.ended_at for r in rows)


def test_account_and_reactivation(world):
    w = world
    a = w.add("学员甲", "athlete")
    b = w.add("学员乙", "athlete")
    other = w.create("学员乙")

    def bind(uid, path=w.p, status=204):
        w.call("PUT", path + "/account", status, body={"user_id": uid})

    bind(a)
    bind(a)
    bind(b, other)
    bind(b, status=409)
    bind(w.ids["教练甲"], status=404)
    assert w.call("GET", w.p)["user_id"] == a
    bind(None, other)
    bind(b)
    w.call("PUT", w.link, 204)
    w.call("POST", w.p + "/activate", 403, "教练甲")
    for action in ("deactivate", "activate"):
        for _ in range(2):
            w.call("POST", w.p + "/" + action, 204)
        profile = w.call("GET", w.p)
        assert profile["active"] == (action == "activate")
        assert profile["user_id"] is None and profile["coaches"] == []
        assert profile["athlete_id"] == w.aid
        if action == "deactivate":
            w.call("PATCH", w.p, 409, body={"level": "入门"})
            bind(a, status=409)
            w.call("PUT", w.link, 409)
            bind(None)
    bind(a)
    w.call("DELETE", w.t + "/members/" + a, 204)
    w.join("学员甲", "athlete")
    assert w.call("GET", w.p)["user_id"] is None
    with w.app.state.sessions() as db:
        rows = db.scalars(
            select(AthleteBindingHistory)
            .filter_by(athlete_id=w.aid)
            .order_by(AthleteBindingHistory.changed_at)
        ).all()
        assert [(r.old_user_id, r.new_user_id) for r in rows] == [
            (None, a),
            (a, b),
            (b, None),
            (None, a),
            (a, None),
        ]
        assert all(r.actor_id == w.ids["管理员甲"] and r.changed_at for r in rows)
        assert (
            db.scalars(select(CoachAthleteRelation)).one().ended_by == w.ids["管理员甲"]
        )


def test_rejoin_and_scope(world):
    w = world
    uid = w.add("学员甲", "athlete")
    w.call("PATCH", w.p, 422, body={"display_name": None})
    w.call("PATCH", w.p, 422, body={})
    w.call("PUT", w.p + "/account", 204, body={"user_id": uid})
    w.call("PATCH", w.t + "/members/" + uid, body={"role": "coach"})
    w.call("PATCH", w.t + "/members/" + uid, body={"role": "athlete"})
    assert w.call("GET", w.p)["user_id"] is None
    w.call("PUT", w.link, 204)
    w.call("DELETE", w.t + "/members/" + w.ids["教练甲"], 204)
    w.join("教练甲", "coach")
    w.call("GET", w.p, 404, "教练甲")
    assert w.call("GET", w.p)["coaches"] == []
    first = w.call("GET", w.s + "/members?limit=1")
    second = w.call("GET", w.s + "/members?cursor=" + first["next_cursor"])
    assert {item["user_id"] for item in first["items"] + second["items"]} == {
        uid,
        w.ids["教练甲"],
    }
    assert second["next_cursor"] is None
    other = w.add("学员乙")
    w.call("PUT", w.p + "/account", 404, body={"user_id": other})
    w.call("PUT", w.p + "/coaches/" + other, 404)
    with w.app.state.sessions() as db:
        assert (
            db.scalars(select(CoachAthleteRelation)).one().ended_by == w.ids["管理员甲"]
        )
        changes = db.scalars(select(AthleteBindingHistory)).all()
        assert len(changes) == 2 and any(row.new_user_id is None for row in changes)


def test_pr1_contract(app):
    doc = app.openapi()
    assert not any(
        path.startswith(("/api/v1/me/training-records", "/api/v1/me/reports"))
        for path in doc["paths"]
    )
    endpoints = [op for item in doc["paths"].values() for op in item.values()]
    ids = [op["operationId"] for op in endpoints]
    expected = {
        "listAthletes",
        "createAthlete",
        "getAthlete",
        "updateAthlete",
        "deactivateAthlete",
        "activateAthlete",
        "setAthleteAccount",
        "linkCoachAthlete",
        "unlinkCoachAthlete",
        "listSiteMembers",
        "listSessionParticipants",
        "setSessionParticipants",
        "setCaptureAthlete",
    }
    for name in expected:
        assert ids.count(name) == 1
        op = endpoints[ids.index(name)]
        assert op["security"] == [{"HTTPBearer": []}]
        assert {"401", "404", "422"} <= op["responses"].keys()
        for code, response in op["responses"].items():
            if code == "204":
                assert "content" not in response
            else:
                schema = response["content"]["application/json"]["schema"]
                if code.startswith("4"):
                    assert schema == {"$ref": "#/components/schemas/AthleteError"}


def test_profile_insert_error_hides_parameters(world, caplog):
    engine = world.app.state.engine
    payload = {"display_name": "学员乙", "note": "虚构的训练备注"}

    def interrupt(cursor, statement, parameters, context):
        if statement.startswith("INSERT INTO athlete_profiles "):
            raise engine.dialect.dbapi.OperationalError("模拟连接中断")

    event.listen(engine, "do_execute", interrupt)
    try:
        with pytest.raises(OperationalError) as caught:
            try:
                world.client.post(world.a, headers=world.headers["管理员甲"], json=payload)
            except OperationalError:
                logging.getLogger(__name__).exception("写入档案失败")
                raise
    finally:
        event.remove(engine, "do_execute", interrupt)

    assert isinstance(caught.value.orig, engine.dialect.dbapi.OperationalError)
    assert "模拟连接中断" in caplog.text
    for value in payload.values():
        assert value in str(caught.value.params)
        assert value not in str(caught.value)
        assert value not in caplog.text
