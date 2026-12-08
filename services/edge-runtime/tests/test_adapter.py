from edge_runtime.adapters import DelayedReply, FakeClock, FakeNetwork, MockCloudAdapter, Response

from support import PAYLOAD, SCOPE, ack_ok, admit, raw_page, receipt, rows, run, uid


def test_isolated_profile_timeouts_retry_after_cooldown_and_backlog(root):
    clock = FakeClock()
    cloud = MockCloudAdapter(SCOPE, advance=clock.advance)
    with run(root, clock=clock, cloud=cloud) as rt:
        admit(rt)
        saved = rows(rt, "outbox")[0]["envelope"]
        start = clock.now()
        cloud.script["send"].append(DelayedReply(3, 4, receipt))
        assert not rt.dispatch() and clock.now() - start == 2
        clock.advance(2)
        start = clock.now()
        cloud.script["send"].append(DelayedReply(1, 7, receipt))
        assert not rt.dispatch() and clock.now() - start == 5
        assert rows(rt, "outbox")[0]["envelope"] == saved
        clock.advance(4)
        cloud.script["send"].append(lambda req, _: Response(req.request_id, req.scope, 429, retry_after=90))
        assert not rt.dispatch()
        pending = rows(rt, "outbox")[0]
        assert pending["paused"] and pending["next_attempt"] - clock.now() == 90
        clock.advance(89)
        assert not rt.dispatch()
        clock.advance(1)
        cloud.script["send"].append(TimeoutError())
        assert not rt.dispatch()
        assert rows(rt, "outbox")[0]["next_attempt"] - clock.now() >= 60
        clock.advance(300)
        assert rt.diagnostics()["backlog_alerts"] == 1
        assert rows(rt, "outbox")[0]["envelope"] == saved


def test_reconnect_orders_commands_before_dispatch_and_coalesces_poll(root):
    network = FakeNetwork()
    cloud = MockCloudAdapter(SCOPE, network)
    with run(root, cloud=cloud) as rt:
        admit(rt)
        cloud.calls.clear()
        network.online = False
        rt.sync_once()
        assert not cloud.calls
        network.online = True
        cloud.script["commands"].append((200, raw_page([], 1, after=1)))
        cloud.script["ack"].append(ack_ok)
        cloud.script["send"].append(receipt)
        rt.sync_once()
        assert [name for name, *_ in cloud.calls] == ["commands", "ack", "send", "reconcile", "reconcile"]
        rt.sync_once()
        assert len(cloud.calls) == 5
        rt.clock.advance(15)
        cloud.script["commands"].append((200, raw_page([], 1, after=1)))
        rt.sync_once()
        assert [name for name, *_ in cloud.calls[-3:]] == ["commands", "reconcile", "reconcile"]


def test_m4_4_media_boundary_receipt_keeps_local_file(root):
    with run(root) as rt:
        admit(rt)
        ident = rt.files.stage(uid(1), PAYLOAD, b"synthetic-only")
        rt.files.publish(ident)
        rt.cloud.script["send"].extend([receipt, receipt])
        assert rt.dispatch() == 1
        assert rt.dispatch() == 1
        assert set(rt.cloud.script) == {"commands", "ack", "send", "reconcile"}
        assert rows(rt, "file_record")[0]["state"] == "available"
        with rt.files.reference(ident) as handle:
            assert handle.read() == b"synthetic-only"
