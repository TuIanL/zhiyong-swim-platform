from uuid import uuid4

import pytest
from sqlalchemy import select
from swimplatform.models import CaptureOwnershipHistory, SyncInbox, VideoAsset
from test_athletes import World
from test_media_authorization import make_asset
from test_media_edge_intent import (
    activate_node,
    admit_capture,
    make_device,
    make_session,
)
from test_sync_inbox import facts, send


@pytest.fixture
def lesson(app, client):
    w = World(app, client)
    org = {
        "base": w.s,
        "ch": w.headers["教练甲"],
        "oh": w.headers["管理员甲"],
        "tenant": {"id": w.tid},
        "site": {"id": w.site},
    }
    node, token = activate_node(w.client, org["oh"], w.s)
    device = make_device(w.client, org["oh"], w.s, node["id"])
    session = make_session(w.client, org)
    w.sid = session["id"]
    w.c = w.s + "/training-sessions/" + w.sid
    w.roster = w.c + "/participants"
    w.org = org
    w.capture = lambda: admit_capture(w.client, w.s, w.sid, node["id"], device["id"])
    w.assignment = lambda cid: w.c + "/captures/" + cid + "/athlete"
    w.edge = (node, token, device, session)
    return w


def group(version, *aids):
    return {"expected_version": version, "items": [{"athlete_id": aid} for aid in aids]}


def assign(version, aid):
    return {"expected_version": version, "athlete_id": aid}


def test_roster_and_captures(lesson):
    w = lesson
    assert w.call("GET", w.roster) == {"version": 0, "items": []}
    assert "roster_version" not in w.call("GET", w.c)
    w.call("PATCH", w.c, 422, body={"roster_version": 1})
    w.call("PUT", w.roster, 422, body=group(0, w.aid, w.aid))
    for lane in [0, 100, True]:
        w.call(
            "PUT",
            w.roster,
            422,
            body={
                "expected_version": 0,
                "items": [{"athlete_id": w.aid, "lane": lane}],
            },
        )
    b = w.create("学员乙").split("/")[-1]
    for ids in [(w.aid, b), (b, w.aid)]:
        data = w.call("PUT", w.roster, body=group(int(ids[0] == b), *ids))
        assert data["version"] == 1
        assert data["items"] == [
            {"athlete_id": i, "lane": None, "capture_ids": []} for i in sorted(ids)
        ]
    w.call("PUT", w.roster, 409, body=group(0))
    x, y = w.capture(), w.capture()
    w.call("PUT", w.assignment(str(uuid4())), 404, body=assign(1, b))
    w.call("PUT", w.assignment(x), 422, body=dict(assign(1, b), session_id=w.sid))
    for v, cid in [(1, x), (2, y), (3, y)]:
        data = w.call("PUT", w.assignment(cid), body=assign(v, w.aid))
    assert data["version"] == 3
    assert next(i for i in data["items"] if i["athlete_id"] == w.aid)[
        "capture_ids"
    ] == sorted([x, y])
    w.call("PUT", w.roster, 409, body=group(3, b))
    w.call("PUT", w.assignment(x), 409, body=assign(1, b))
    w.call("PUT", w.assignment(x), body=assign(3, b))
    w.call("PUT", w.assignment(x), body=assign(4, None))
    w.call("PUT", w.assignment(x), body=assign(5, None))
    w.call("PUT", w.roster, body=group(5, w.aid))
    w.call("PUT", w.assignment(x), 404, body=assign(6, b))
    with w.app.state.sessions() as db:
        assert not db.scalar(select(VideoAsset))
        history = db.scalars(
            select(CaptureOwnershipHistory).order_by(
                CaptureOwnershipHistory.roster_version
            )
        ).all()
        assert [
            (h.old_athlete_id, h.new_athlete_id, h.roster_version) for h in history
        ] == [(None, w.aid, 2), (None, w.aid, 3), (w.aid, b, 4), (b, None, 5)]
        assert all(
            h.actor_id == w.ids["管理员甲"]
            and h.changed_at
            and db.get(SyncInbox, h.event_id).capture_id == h.capture_id
            for h in history
        )
    w.call("POST", w.p + "/deactivate", 204)
    assert w.call("PUT", w.roster, 200, "教练甲", group(6, w.aid))["version"] == 6
    assert w.call("GET", w.roster)["items"][0]["capture_ids"] == [y]
    w.call("PUT", w.assignment(x), 404, body=assign(6, w.aid))
    w.call("PUT", w.assignment(y), body=assign(6, None))
    w.call("PUT", w.roster, body=group(7))
    w.call("PUT", w.roster, 404, body=group(8, w.aid))


def test_fact_scope_and_conflict(lesson):
    w = lesson
    node, token, device, session = w.edge
    cid = w.capture()
    task = w.call("GET", w.c + "/training-task")
    w.call("PATCH", w.s + "/devices/" + device["id"], body={"status": "disabled"})
    c = facts(w.org, node, device, session, task)[1]
    c["sequence"] = 3
    assert send(w.client, token, c).json()["disposition"] == "conflict_recorded"
    w.call("PUT", w.roster, body=group(0, w.aid))
    w.call("PUT", w.assignment(c["payload"]["capture_id"]), 404, body=assign(1, w.aid))
    another = make_session(w.client, w.org, key="second-session")["id"]
    w.call("PUT", w.roster.replace(w.sid, another), body=group(0, w.aid))
    w.call("PUT", w.assignment(cid).replace(w.sid, another), 404, body=assign(1, w.aid))
    assert w.call("GET", w.roster)["version"] == 1


def test_grants(lesson):
    w = lesson
    cid = w.capture()
    asset = make_asset(w.client, w.org, w.sid)
    for label, path, expected in [
        ("教练乙", w.c, [200, 403, 403]),
        ("教练丙", w.s + "/video-assets/" + asset["id"], [404] * 3),
        ("教练丁", None, [404] * 3),
    ]:
        uid = w.add(label, "coach", bool(path))
        if path:
            w.call("PUT", path + "/read-grants/" + uid, 204, body={})
        w.call("PUT", w.p + "/coaches/" + uid, 204)
        w.call("GET", w.roster, expected[0], label)
        w.call("PUT", w.roster, expected[1], label, group(0, w.aid))
        w.call("PUT", w.assignment(cid), expected[2], label, assign(0, w.aid))
    w.call("PUT", w.link, 204)
    w.call("PUT", w.roster, 200, "教练甲", group(0, w.aid))
    w.call("DELETE", w.link, 204)
    w.call("GET", w.c, 200, "教练甲")
    w.call("GET", w.s + "/video-assets/" + asset["id"], 200, "教练甲")
    w.call("GET", w.p, 404, "教练甲")
    assert w.call("PUT", w.roster, 200, "教练甲", group(1, w.aid))["version"] == 1
    w.call("PUT", w.assignment(cid), 404, "教练甲", assign(1, w.aid))


# 每个身份使用独立库，顺序与 tasks.md 相同。前六项管理写在独立目标上执行。
HIDDEN = [404] * 13
ATHLETE = [404] * 12 + [403]
MANAGER = [200, 201, 200, 200, 204, 204, 204, 204, 204, 200, 200, 200, 200]
UNRELATED = [200, 403, 404, 404, 404, 404, 404, 404, 404, 200, 404, 404, 403]


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("anonymous", [401] * 13),
        ("outsider", HIDDEN),
        ("other_tenant", HIDDEN),
        ("self", ATHLETE),
        ("classmate", ATHLETE),
        ("absent", ATHLETE),
        ("linked", [200, 403, 200, 200, 403, 404, 403, 403, 403, 200, 200, 200, 403]),
        ("unlinked", UNRELATED),
        ("ended", UNRELATED),
        ("demoted", ATHLETE),
        ("admin", MANAGER),
        ("owner", MANAGER),
        ("wrong_site", MANAGER[:9] + [404] * 4),
    ],
)
def test_matrix(lesson, case, expected):
    w = lesson
    who = "管理员甲"
    if case == "anonymous":
        who = "匿名"
    if case in ("outsider", "other_tenant", "admin"):
        who = "管理员乙"
        w.add(who, "admin" if case == "admin" else None, False)
        if case == "other_tenant":
            w.call(
                "POST",
                "/api/v1/tenants",
                201,
                who,
                {"name": "机构乙", "slug": "tenant-b"},
            )
    if case in ("self", "classmate", "absent"):
        who = "学员甲" if case == "self" else "学员乙"
        uid = w.add(who, "athlete")
        mine = w.p if case == "self" else w.create(who)
        w.call("PUT", mine + "/account", 204, body={"user_id": uid})
        if case != "absent":
            w.call(
                "PUT",
                w.roster,
                body=group(0, w.aid, mine.split("/")[-1])
                if case == "classmate"
                else group(0, w.aid),
            )
    if case in ("linked", "unlinked", "ended", "demoted"):
        who = "教练甲"
        if case != "unlinked":
            w.call("PUT", w.link, 204)
        if case == "ended":
            w.call("DELETE", w.link, 204)
        if case == "demoted":
            w.call("PATCH", w.t + "/members/" + w.ids[who], body={"role": "athlete"})
    cid = w.capture()
    target = w.create("学员丙")
    if case == "linked":
        w.call("PUT", target + "/coaches/" + w.ids[who], 204)
    stopped = w.create("学员丁")
    w.call("POST", stopped + "/deactivate", 204)
    if case == "wrong_site":
        other = w.call(
            "POST", "/api/v1/tenants", 201, body={"name": "机构乙", "slug": "tenant-b"}
        )["id"]
        wrong = w.call(
            "POST", f"/api/v1/tenants/{other}/sites", 201, body={"name": "场馆乙"}
        )["id"]
        w.s = w.s.replace(w.site, wrong)
        w.c = w.c.replace(w.site, wrong)
        w.roster = w.c + "/participants"
    account = w.add("学员戊", "athlete", False)

    def check(index, method, path, body=None):
        return w.call(method, path, expected[index], who, body)

    page = check(0, "GET", w.a)
    if expected[0] == 200:
        assert (w.aid in [p["athlete_id"] for p in page["items"]]) == (
            case in ("linked", "owner", "admin", "wrong_site")
        )
    check(1, "POST", w.a, {"display_name": "学员己"})
    check(2, "GET", w.p)
    check(3, "PATCH", w.p, {"level": "入门"})
    check(4, "POST", target + "/deactivate")
    check(5, "POST", stopped + "/activate")
    check(6, "PUT", w.p + "/account", {"user_id": account})
    check(7, "PUT", w.link)
    check(8, "DELETE", w.link)
    check(9, "GET", w.roster)
    check(10, "PUT", w.roster, group(0, w.aid))
    if case in ("ended", "unlinked"):
        w.call("PUT", w.roster, body=group(0, w.aid))
    check(11, "PUT", w.assignment(cid), assign(1, w.aid))
    check(12, "GET", w.s + "/members")
    if case in ("self", "classmate", "absent", "demoted"):
        assert w.call("GET", w.s + "/training-sessions", 200, who) == {
            "items": [],
            "next_cursor": None,
        }
        w.call("GET", w.c, 404, who)
        w.call("DELETE", w.s + "/members/" + w.ids[who], 204)
        w.call("GET", w.s + "/training-sessions", 404, who)


def test_constraints_and_scope(lesson):
    from sqlalchemy.exc import IntegrityError
    from swimplatform.models import CaptureOwnership, SessionParticipant

    w = lesson
    cid = w.capture()
    other = w.call(
        "POST", "/api/v1/tenants", 201, body={"name": "机构乙", "slug": "tenant-b"}
    )["id"]
    foreign = w.call(
        "POST",
        f"/api/v1/tenants/{other}/athletes",
        201,
        body={"display_name": "学员乙"},
    )["athlete_id"]
    w.call("PUT", w.roster, 404, body=group(0, foreign))
    w.call(
        "PUT",
        w.roster,
        body={"expected_version": 0, "items": [{"athlete_id": w.aid, "lane": 1}]},
    )
    w.call("PUT", w.assignment(cid), body=assign(1, w.aid))
    sid = make_session(w.client, w.org, key="other-session")["id"]
    w.call("PUT", w.roster.replace(w.sid, sid), body=group(0, w.aid))
    with w.app.state.sessions() as db:
        event_id = db.scalar(select(SyncInbox.event_id).filter_by(capture_id=cid))
        for row in (
            SessionParticipant(
                tenant_id=w.tid, site_id=w.site, session_id=w.sid, athlete_id=foreign
            ),
            CaptureOwnership(
                tenant_id=w.tid,
                site_id=w.site,
                session_id=sid,
                athlete_id=w.aid,
                capture_id=cid,
                event_id=event_id,
            ),
            CaptureOwnership(
                tenant_id=w.tid,
                site_id=w.site,
                session_id=w.sid,
                athlete_id=w.aid,
                capture_id=cid,
                event_id=event_id,
            ),
        ):
            db.add(row)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    w.call("POST", w.p + "/deactivate", 204)
    w.call("POST", w.p + "/activate", 204)
    assert w.call("GET", w.roster) == {
        "version": 2,
        "items": [{"athlete_id": w.aid, "lane": 1, "capture_ids": [cid]}],
    }
