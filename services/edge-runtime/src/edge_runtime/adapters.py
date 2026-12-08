import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float: ...


class SystemClock:
    def now(self):
        return time.time()


class FakeClock:
    def __init__(self, now=1_800_000_000.0):
        self.value = now

    def now(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def stamp(clock):
    return datetime.fromtimestamp(clock.now(), timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Request:
    request_id: str
    scope: tuple[str, str, str]
    credential_generation: int
    connect_timeout: float
    total_timeout: float


@dataclass(frozen=True)
class Response:
    request_id: str
    scope: tuple[str, str, str]
    status: int
    body: object = None
    retry_after: float | None = None


class CloudAdapter(Protocol):
    def binding(self) -> tuple[tuple[str, str, str], int] | None: ...
    def commands(self, request: Request, after: int, through: int | None) -> Response: ...
    def ack(self, request: Request, through: int) -> Response: ...
    def send(self, request: Request, envelope: str) -> Response: ...
    def reconcile(self, request: Request, assignment_id: str) -> Response: ...


class Network(Protocol):
    def reachable(self) -> bool: ...


class FakeNetwork:
    def __init__(self, online=True):
        self.online = online

    def reachable(self):
        return self.online


@dataclass(frozen=True)
class DelayedReply:
    connection: float
    total: float
    response: object


class MockCloudAdapter:
    def __init__(self, scope, network=None, *, advance=None):
        self.scope = scope
        self.generation = 0
        self.authenticated = True
        self.network = network if network is not None else FakeNetwork()
        self.script = {method: deque() for method in ("commands", "ack", "send", "reconcile")}
        self.calls = []
        self.advance = advance if advance is not None else lambda _: None

    def binding(self):
        if self.authenticated and self.network.reachable():
            return self.scope, self.generation
        return None

    def _call(self, method, request, *args):
        if not self.network.reachable():
            raise TimeoutError("offline")
        self.calls.append((method, request, args))
        if self.binding() != (request.scope, request.credential_generation):
            return Response(request.request_id, request.scope, 401)
        if not self.script[method]:
            raise TimeoutError("no_mock_response")
        outcome = self.script[method].popleft()
        if isinstance(outcome, DelayedReply):
            if outcome.connection > request.connect_timeout:
                self.advance(request.connect_timeout)
                raise TimeoutError("connection_timeout")
            if outcome.total > request.total_timeout:
                self.advance(request.total_timeout)
                raise TimeoutError("request_timeout")
            self.advance(outcome.total)
            outcome = outcome.response
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return outcome(request, *args)
        status, body = outcome
        return Response(request.request_id, request.scope, status, body)

    def commands(self, request, after, through):
        return self._call("commands", request, after, through)

    def ack(self, request, through):
        return self._call("ack", request, through)

    def send(self, request, envelope):
        return self._call("send", request, envelope)

    def reconcile(self, request, assignment_id):
        return self._call("reconcile", request, assignment_id)


@dataclass(frozen=True)
class WorkerCheckpoint:
    run_id: str
    position: int
    stopped: bool = False


class Worker(Protocol):
    def step(self, run_id: str, position: int, *, stop: bool) -> WorkerCheckpoint: ...


class DeterministicWorker:
    def step(self, run_id, position, *, stop):
        return WorkerCheckpoint(run_id, position if stop else position + 1, stop)


@dataclass(frozen=True)
class IsolatedTiming:
    connect: float = 2
    request: float = 5
    initial: float = 1
    cap: float = 30
    jitter: float = 0.2
    attempts: int = 4
    budget: float = 30
    cooldown: float = 60
    backlog: int = 100
    backlog_age: float = 300
    reconcile: float = 15
    operator_budget: float = 300

    def delay(self, failures, rng, retry_after=None):
        base = min(self.cap, self.initial * 2 ** min(failures - 1, 20))
        return max(retry_after or 0, min(self.cap, base * rng.uniform(1 - self.jitter, 1 + self.jitter)))
