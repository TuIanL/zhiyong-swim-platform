"""只读加载仓库 Edge 消费者。使用真实 Cloud 路由和隔离账本，不启动外部服务。"""
from dataclasses import replace
from uuid import uuid4

import pytest

from swimplatform.config import ROOT
from test_media_edge_intent import make_session
from test_sync_inbox import flow, view
from test_task_control import SYNC, assign, auth, cancel, parent


class HTTPBinding:
    def __init__(self, client, token, scope, generation):
        self.client = client
        self.headers = auth(token)
        self.local = (scope, generation)

    def binding(self):
        return self.local

    def response(self, request, result, *, raw=False):
        from edge_runtime.adapters import Response
        assert (request.scope, request.credential_generation) == self.binding()
        return Response(request.request_id, request.scope, result.status_code,
                        result.content if raw else result.json())

    def commands(self, request, after, through):
        params = {"after": after}
        if through is not None:
            params["through"] = through
        return self.response(request, self.client.get(SYNC + "/commands", params=params, headers=self.headers), raw=True)

    def ack(self, request, through):
        return self.response(request, self.client.post(SYNC + "/command-acks", json={"through": through},
                                                       headers=self.headers))

    def send(self, request, envelope):
        return self.response(request, self.client.post(SYNC + "/events", content=envelope,
                                                       headers={**self.headers, "Content-Type": "application/json"}))

    def reconcile(self, request, assignment_id):
        params = {"assignment_id": assignment_id} if assignment_id else {}
        return self.response(request, self.client.get(SYNC + "/reconcile", params=params, headers=self.headers))


@pytest.fixture
def runtime(client, flow, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "services/edge-runtime/src"))
    from edge_runtime.binding import IsolatedBindingRegistry
    from edge_runtime.db import initialize
    from edge_runtime.runtime import Runtime

    org, node, token, *_ = flow
    scope = (org["tenant"]["id"], org["site"]["id"], node["id"])
    key = client.get(org["base"] + "/edge-nodes/" + node["id"] + "/credentials", headers=org["oh"]).json()[0]
    binding = HTTPBinding(client, token, scope, key["generation"])
    registry = IsolatedBindingRegistry(tmp_path / "binding.sqlite3")
    registry.register_fixture(scope)
    root = tmp_path / "edge"
    initialize(root, scope, "2026-12-18T00:00:00Z", binding_registry=registry)
    with Runtime(root, scope, binding) as rt:
        yield rt


@pytest.mark.parametrize("via_parent", [False, True])
def test_projection_and_same_round_cancel(runtime, client, flow, via_parent):
    from edge_runtime.protocol import command_envelope, page

    org, node, token, _, session, task, _ = flow
    aid = task["assignment_id"]
    rt = runtime
    assert rt.pull()
    assert rt.apply_projection(aid, view(client, token, task)) == "applied"
    assert rt.accept(aid)
    pending = assign(client, org, node, make_session(client, org, "pending-session"), "pending-key").json()
    assert cancel(client, org, pending, key="pending-cancel").is_success
    assert (parent(client, org, session) if via_parent else cancel(client, org, task)).is_success
    response = rt.cloud.commands(rt._request(), 1, 4)
    through, commands = page(response.body, 1, 4)
    assert through == 4
    assert [command_envelope(c, rt.scope)["task_version"] for c in commands] == [1, 2, 2]
    assert rt.pull() and rt.ack()
    assert not rt.accept(pending["assignment_id"])
    assert not rt.claim(pending["assignment_id"]) and not rt.claim(aid)
    assert rt.dispatch() == 1
    current = view(client, token, task)
    assert (current["acked_through"], current["next_edge_seq"], current["status"]) == (4, 2, "cancelled")
    assert rt.apply_projection(aid, current) == "applied"
    assert rt.apply_projection(aid, current) == "duplicate"
    assert rt.diagnostics()["pending"] == 0


def test_s1_receipts_and_reconnect(runtime, client, flow):
    org, node, token, device, _, task, _ = flow
    rt = runtime
    aid = task["assignment_id"]
    rt.sync_once()
    assert rt.accept(aid)
    assert view(client, token, task)["status"] == "assigned"
    with rt.db.read() as conn:
        row = rt._dispatch_candidate(conn, aid)
    req = rt._request()
    response = rt.cloud.send(req, row["envelope"])
    assert response.status == 200
    rt.reconcile()
    for field, bad in (("event_id", str(uuid4())), ("assignment_id", str(uuid4())),
                       ("sequence", 2), ("sequence", True), ("disposition", "ok")):
        assert not rt._receipt(row, req, replace(response, body={**response.body, field: bad}))
    assert not rt._receipt(row, req, replace(response, request_id=str(uuid4())))
    for i in range(3):
        changed = list(rt.scope)
        changed[i] = str(uuid4())
        assert not rt._receipt(row, req, replace(response, scope=tuple(changed)))
        original = rt.cloud.local
        rt.cloud.local = (tuple(changed), req.credential_generation)
        assert not rt._receipt(row, req, response)
        rt.cloud.local = original
    assert rt.diagnostics()["pending"] == 1
    assert rt.dispatch() == 1 and rt._receipt(row, req, response)
    run = rt.claim(aid)
    assert run and rt.capture(aid, dict(device_id=device["id"], capture_id=str(uuid4())))
    assert rt.finish(aid, run, "completed")
    assert rt.dispatch() == rt.dispatch() == 1
    rt.reconcile()
    assert rt.apply_projection(aid, view(client, token, task)) == "duplicate"
    assert rt.diagnostics()["pending"] == 0 and not rt.diagnostics()["recovery"]


def test_permanent_rejection_is_local(runtime, client, flow):
    org, node, token, _, _, task, _ = flow
    other = assign(client, org, node, make_session(client, org, "other-session"), "other-key").json()
    rt = runtime
    assert rt.pull()
    for t in (task, other):
        assert rt.accept(t["assignment_id"])
    assert rt.dispatch() == 2
    aid = task["assignment_id"]
    assert rt.claim(aid)
    # 本地来源不在当前节点，真实 Cloud 拒绝。另一条分配仍可完成。
    assert rt.capture(aid, dict(device_id=str(uuid4()), capture_id=str(uuid4())))
    second = other["assignment_id"]
    assert rt.finish(second, rt.claim(second), "completed")
    assert rt.dispatch() == 1
    assert rt.dispatch() == 0
    assert rt.diagnostics()["pending"] == 1 and rt.diagnostics()["recovery"][0]["subject"] == aid
    assert view(client, token, other)["status"] == "completed"
    assert view(client, token, task)["next_edge_seq"] == 2
