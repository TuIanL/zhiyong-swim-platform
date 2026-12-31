import json
import os
import random
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from edge_runtime.adapters import FakeClock, MockCloudAdapter, Response
from edge_runtime.binding import IsolatedBindingRegistry
from edge_runtime.db import canonical, initialize, no_fault
from edge_runtime.protocol import ASSIGNED, CANCELLED, SCOPE_FIELDS
from edge_runtime.runtime import Runtime


def uid(number):
    return str(UUID(int=number))


SCOPE = tuple(uid(i) for i in range(101, 104))
NOW = "2026-12-01T04:00:00Z"
PAYLOAD = {"capture_id": uid(1000), "device_id": uid(1001)}


def command(sequence=1, ident=1, *, cancel=False):
    return {"type": CANCELLED if cancel else ASSIGNED, "schema_version": 1,
            **dict(zip(SCOPE_FIELDS, SCOPE)), "sequence": sequence, "event_id": uid(2000 + sequence),
            "session_id": uid(3000 + ident), "task_id": uid(4000 + ident), "assignment_id": uid(ident),
            "task_version": 2 if cancel else 1, "occurred_at": NOW,
            "payload": {"reason": "operator_cancelled"} if cancel else {"work_kind": "capture_demo"}}


def raw_page(entries, through, tail=None, *, after=0):
    raw = [canonical(c) if isinstance(c, dict) else c for c in entries]
    return ('{"commands":[' + ",".join(raw) + '],"through":' + json.dumps(through)
            + ',"next_after":' + json.dumps(after + len(raw) if tail is None else tail) + '}').encode()


def pull(rt, entries, through, tail=None, *, after=None):
    at = rt.position()["applied"] if after is None else after
    rt.cloud.script["commands"].append((200, raw_page(entries, through, tail, after=at)))
    return rt.pull()


def ack_ok(req, through):
    return Response(req.request_id, req.scope, 200, {"acked_through": through})


def receipt(req, envelope, **patch):
    body = json.loads(envelope)
    data = {k: body[k] for k in ("event_id", "assignment_id", "sequence")}
    data["disposition"] = "applied"
    data.update(patch)
    return Response(req.request_id, req.scope, 200, data)


def rows(rt, table, order="rowid"):
    with rt.db.read() as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order}")]


def run(root, *, cloud=None, clock=None, fault=no_fault, scope=SCOPE, worker=None, analysis_worker=None):
    return Runtime(root, scope, cloud or MockCloudAdapter(scope), clock=clock or FakeClock(),
                   rng=random.Random(42), fault=fault, worker=worker, analysis_worker=analysis_worker)


def initialize_runtime(root, **kwargs):
    registry = IsolatedBindingRegistry(root.with_name(root.name + "-binding.sqlite3"))
    registry.register_fixture(SCOPE)
    initialize(root, SCOPE, NOW, binding_registry=registry, **kwargs)
    return root


def admit(rt, count=1, *, running=True):
    assert pull(rt, [command(i, i) for i in range(1, count + 1)], count)
    for i in range(1, count + 1):
        assert rt.accept(uid(i))
        if running:
            assert rt.claim(uid(i))


def fail_at(expected, error=None):
    def fault(stage):
        if stage == expected:
            if error is not None:
                raise error
            os._exit(87)
    return fault


def child(root, script, *, expected=87):
    complete = subprocess.run([sys.executable, "-c", script, str(root)], cwd=Path(__file__).parent,
                              capture_output=True, timeout=15, text=True)
    assert complete.returncode == expected, (complete.stdout, complete.stderr, complete.returncode)
    return complete


def child_preamble():
    return "import sys\nfrom pathlib import Path\nfrom support import *\nroot=Path(sys.argv[1])\n"


def cli_env(root, scope=SCOPE):
    return dict(os.environ, EDGE_PROFILE="isolated", EDGE_DATA_DIR=str(root),
                EDGE_TENANT_ID=scope[0], EDGE_SITE_ID=scope[1], EDGE_NODE_ID=scope[2])


@contextmanager
def service_process(root, scope=SCOPE, *, arguments=(), extra_env=None, entrypoint=("-m", "edge_runtime.cli")):
    env = {**cli_env(root, scope), **(extra_env or {})}
    server = subprocess.Popen([sys.executable, *entrypoint, "serve", "--port", "0", *arguments],
                              env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        line = server.stdout.readline()
        assert line, server.stderr.read()
        details = json.loads(line)
        assert details["host"] == "127.0.0.1"
        yield server, details["port"]
    finally:
        if server.poll() is None:
            server.terminate()
        server.communicate(timeout=6)
