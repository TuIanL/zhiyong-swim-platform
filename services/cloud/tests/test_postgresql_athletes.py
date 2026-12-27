"""两个独立业务 backend 竞争同一行，第三个 backend 确认实际锁等待。"""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from swimplatform.models import (
    AthleteBindingHistory,
    AthleteProfile,
    CaptureOwnership,
    CaptureOwnershipHistory,
    CoachAthleteRelation,
    SessionParticipant,
    TenantMembership,
    TrainingSession,
    User,
)
from test_athletes import World
from test_media_edge_intent import (
    activate_node,
    admit_capture,
    make_device,
    make_session,
)
from test_participation import assign, group
from test_postgresql_media import ControlledRace, _pooled_app, run_ordered

pytestmark = pytest.mark.postgresql


@pytest.mark.parametrize(
    "case",
    ["link", "roster", "capture", "remove_coach", "remove_athlete", "deactivate"],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_athlete_race(case, reverse, pg_databases, pg_environment, record_property):
    database = pg_databases()
    app, engine = _pooled_app(database)
    with TestClient(app) as client:
        w = World(app, client)
        w.add("管理员乙", "admin", False)
        athlete = w.add("学员甲", "athlete")
        coach = w.ids["教练甲"]
        b = w.create("学员乙").split("/")[-1]
        org = {"base": w.s, "ch": w.headers["教练甲"], "oh": w.headers["管理员甲"]}
        sid = make_session(client, org)["id"]
        lesson = w.s + "/training-sessions/" + sid
        roster = lesson + "/participants"
        if case == "capture":
            node, _ = activate_node(client, org["oh"], w.s)
            device = make_device(client, org["oh"], w.s, node["id"])
            cid = admit_capture(client, w.s, sid, node["id"], device["id"])
            path = lesson + "/captures/" + cid + "/athlete"
            w.call("PUT", roster, body=group(0, w.aid, b))
        if case == "deactivate":
            w.call("PUT", w.link, 204)
    owner = w.headers["管理员甲"]
    admin = w.headers["管理员乙"]
    lock = "tenant_memberships"

    def left(c):
        if case == "roster":
            return c.put(roster, headers=owner, json=group(0, w.aid))
        if case == "capture":
            return c.put(path, headers=owner, json=assign(1, w.aid))
        if case == "deactivate":
            return c.post(w.p + "/deactivate", headers=owner)
        if case.startswith("remove"):
            return c.delete(
                w.t + "/members/" + (coach if case == "remove_coach" else athlete),
                headers=owner,
            )
        return c.put(w.link, headers=owner)

    def right(c):
        if case == "roster":
            return c.put(roster, headers=admin, json=group(0, b))
        if case == "capture":
            return c.put(path, headers=admin, json=assign(1, b))
        if case == "deactivate":
            return c.put(roster, headers=org["ch"], json=group(0, w.aid))
        if case == "remove_athlete":
            return c.put(w.p + "/account", headers=admin, json={"user_id": athlete})
        return c.put(w.link, headers=admin)

    if case in ("roster", "capture"):
        lock = "training_sessions"
    if case == "deactivate":
        lock = "athlete_profiles"
    race = ControlledRace(
        app,
        lambda sql: f"from {lock}" in sql and "for update" in sql,
        pg_environment,
        database.name,
    )
    try:
        first, second = (right, left) if reverse else (left, right)
        res = run_ordered(race, first, second, record_property)
        assert race.lock_wait["wait_event_type"] == "Lock"
        codes = [res[k].status_code for k in ("first", "second")]
        with app.state.sessions() as db:
            p = db.get(AthleteProfile, w.aid)
            session = db.get(TrainingSession, sid)
            links = db.scalars(select(CoachAthleteRelation)).all()
            participants = set(db.scalars(select(SessionParticipant.athlete_id)))
            winner = b if reverse else w.aid
            if case == "link":
                assert codes == [204, 204] and len(links) == 1
                assert links[0].ended_at is None
                assert (
                    links[0].started_by == w.ids["管理员乙" if reverse else "管理员甲"]
                )
            elif case == "roster":
                assert codes == [200, 409]
                assert session.roster_version == 1 and participants == {winner}
            elif case == "capture":
                assert codes == [200, 409]
                assert session.roster_version == 2 and participants == {w.aid, b}
                current = db.scalars(select(CaptureOwnership)).one()
                change = db.scalars(select(CaptureOwnershipHistory)).one()
                assert current.capture_id == cid == change.capture_id
                assert current.athlete_id == winner == change.new_athlete_id
                assert change.old_athlete_id is None and change.roster_version == 2
            elif case == "deactivate":
                assert codes == ([200, 204] if reverse else [204, 404])
                assert not p.active and links[0].ended_at
                assert participants == ({w.aid} if reverse else set())
                assert session.roster_version == int(reverse)
            else:
                assert codes == ([204, 204] if reverse else [204, 404])
                target = coach if case == "remove_coach" else athlete
                assert db.get(TenantMembership, (w.tid, target)) is None
                if case == "remove_coach":
                    assert len(links) == int(reverse)
                    assert all(
                        r.ended_at and r.ended_by == w.ids["管理员甲"] for r in links
                    )
                else:
                    assert p.user_id is None
                    changes = db.scalars(select(AthleteBindingHistory)).all()
                    assert len(changes) == 2 * int(reverse)
                    assert {(r.old_user_id, r.new_user_id) for r in changes} == (
                        {(None, athlete), (athlete, None)} if reverse else set()
                    )
    finally:
        race.close()
        engine.dispose()


def test_media_identity_lock_before_coach_link(pg_databases, pg_environment, record_property):
    """模拟媒体校验先锁账号，再锁成员。建立关系不得持有成员锁等待账号。"""
    database = pg_databases()
    app, engine = _pooled_app(database)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as worker:
        w = World(app, client)
        actor = w.ids["管理员甲"]
        with app.state.sessions.begin() as media:
            media.connection().exec_driver_sql("SET LOCAL lock_timeout = '5s'")
            holder = media.connection().exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            assert media.scalar(select(User.id).where(User.id == actor).with_for_update()) == actor
            pending = worker.submit(client.put, w.link, headers=w.headers["管理员甲"])
            with pg_environment.admin(database.name) as monitor:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    blocked = monitor.execute(
                        "SELECT pid FROM pg_stat_activity WHERE datname = current_database() "
                        "AND wait_event_type = 'Lock' AND %s = ANY(pg_blocking_pids(pid))",
                        (holder,),
                    ).fetchone()
                    if blocked:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("未观察到建关系请求等待媒体校验的账号锁")
            assert blocked[0] != holder
            record_property("media_backend_pid", str(holder))
            record_property("blocked_link_backend_pid", str(blocked[0]))
            member = media.scalar(
                select(TenantMembership).filter_by(tenant_id=w.tid, user_id=actor).with_for_update()
            )
            assert member is not None
        assert pending.result(timeout=10).status_code == 204
        with app.state.sessions() as db:
            link = db.scalars(select(CoachAthleteRelation)).one()
            assert link.started_by == actor and link.ended_at is None
            assert link.athlete_id == w.aid and link.coach_user_id == w.ids["教练甲"]
