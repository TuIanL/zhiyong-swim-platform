"""D2–D4 上行。只在父会话与 Registry 身份均锁定后查询历史。"""
import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, StrictInt, field_validator
from pydantic.json_schema import SkipJsonSchema
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .api import DB, as_utc, fail
from .edge_registry import get_edge_identity_unlocked, lock_edge_identity, server_now
from .media import lock_session
from .models import AssignmentStream, Device, SyncInbox, TaskCommand
from .task_control import MAX, SYNC, Bearer, SyncRoute, change_task_status, invalid, required, task_for

router = APIRouter(prefix="/api/v1", route_class=SyncRoute)
ACCEPTED = "training_task.accepted"
CAPTURE = "capture.recorded"
FINISHED = "training_task.finished"


def canonical_utc(value: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value):
        raise ValueError("时间需要显式时区")
    try:
        instant = datetime.fromisoformat(value).astimezone(UTC).replace(tzinfo=None)
    except OverflowError as exc:
        raise ValueError("时间越界") from exc
    result = instant.isoformat()
    return (result.rstrip("0") if instant.microsecond else result) + "Z"


Timestamp = Annotated[str, AfterValidator(canonical_utc)]


class Empty(BaseModel, extra="forbid"):
    pass


class Capture(Empty):
    capture_id: UUID
    device_id: UUID
    captured_at_utc: Timestamp | SkipJsonSchema[None] = Field(default_factory=lambda: None)
    device_observed_at_raw: Annotated[str, Field(max_length=64)] | SkipJsonSchema[None] = Field(default_factory=lambda: None)

    @field_validator("captured_at_utc", "device_observed_at_raw")
    @classmethod
    def omitted_or_string(cls, value):
        if value is None:
            raise ValueError("未知时间须省略")
        value.encode("utf-8")
        return value


class Finish(Empty):
    outcome: Literal["completed", "failed", "stopped_by_cancel"]


class Envelope(Empty):
    event_id: UUID
    schema_version: StrictInt = Field(ge=1, le=1)
    tenant_id: UUID
    site_id: UUID
    edge_node_id: UUID
    session_id: UUID
    task_id: UUID
    assignment_id: UUID
    task_version: StrictInt = Field(ge=1, le=MAX)
    sequence: StrictInt = Field(ge=1, le=MAX)
    occurred_at: Timestamp

    def fingerprint(self):
        raw = json.dumps(self.model_dump(mode="json", exclude_none=True), sort_keys=True,
                         ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()


class Acceptance(Envelope):
    type: Literal["training_task.accepted"]
    payload: Empty


class Recording(Envelope):
    type: Literal["capture.recorded"]
    payload: Capture


class Completion(Envelope):
    type: Literal["training_task.finished"]
    payload: Finish


class EventReceipt(BaseModel):
    event_id: UUID
    assignment_id: UUID
    sequence: int
    disposition: Literal["applied", "conflict_recorded"]
    code: Literal["task_cancelled", "device_disabled"] | None = None


def receipt(row):
    return EventReceipt(event_id=row.event_id, assignment_id=row.assignment_id, sequence=row.sequence,
                        disposition=row.disposition, code=next(iter(row.conflict_reasons), None))


def collision():
    fail(409, "event_conflict", "上行事件身份或位置冲突")


def fresh_time(request, credential):
    now = server_now(request)
    if as_utc(credential.expires_at) <= now:
        fail(401, "edge_unauthorized", "节点凭据到期")
    return now


def check_cause(db, task, event, data):
    history = select(SyncInbox.event_id).filter_by(assignment_id=task.assignment_id)
    if event.type == ACCEPTED:
        if event.sequence != 1:
            invalid()
    elif not db.scalar(history.filter_by(kind=ACCEPTED)):
        invalid()
    if event.type == CAPTURE and db.scalar(history.filter_by(capture_id=data["capture_id"])):
        invalid()
    if event.type == FINISHED and db.scalar(history.filter_by(kind=FINISHED)):
        invalid()
    if data.get("outcome") == "stopped_by_cancel":
        command = db.scalar(select(TaskCommand).filter_by(task_id=task.id, node_id=task.edge_node_id, version=2))
        if not command or task.status != "cancelled" or event.task_version != 2:
            invalid()
        data["cancel_event_id"] = command.event_id
    elif event.task_version != 1:
        invalid()


@router.post(SYNC + "/events", response_model=EventReceipt, response_model_exclude_none=True,
             responses={413: {"description": "event_too_large"}, 409: {"description": "event_conflict / sequence_gap"}})
def consume(request: Request, db: DB, event: Annotated[Acceptance | Recording | Completion, Body(discriminator="type")],
            authorization: Bearer = None):
    node, credential = get_edge_identity_unlocked(db, authorization, server_now(request))
    scope = dict(tenant_id=node.tenant_id, site_id=node.site_id, edge_node_id=node.id)
    if any(str(getattr(event, key)) != value for key, value in scope.items()):
        fail(404, "not_found", "节点不匹配")
    session = lock_session(db, node.tenant_id, node.site_id, event.session_id)
    task = task_for(db, session) if session else None
    if not task or (task.id, task.assignment_id, task.edge_node_id) != (
        str(event.task_id), str(event.assignment_id), node.id
    ):
        fail(404, "not_found", "分配不匹配")
    node, credential = lock_edge_identity(db, node.id, credential.id, server_now(request))
    if (node.tenant_id, node.site_id) != (task.tenant_id, task.site_id):
        fail(404, "not_found", "节点归属不匹配")
    fresh_time(request, credential)
    data = event.payload.model_dump(mode="json", exclude_none=True)
    device = None
    if event.type == CAPTURE:
        device = required(db, select(Device).filter_by(**scope, id=data["device_id"]).with_for_update())

    stream = db.get(AssignmentStream, task.assignment_id, with_for_update=True)
    fresh_time(request, credential)
    event_id = str(event.event_id)
    digest = event.fingerprint()
    previous = db.get(SyncInbox, event_id)
    if previous:
        if previous.fingerprint != digest:
            collision()
        fresh_time(request, credential)
        return receipt(previous)
    expected = stream.next_edge_seq if stream else 1
    if event.sequence < expected:
        collision()
    if event.sequence > expected:
        raise HTTPException(409, {"code": "sequence_gap", "message": "上行序号存在缺口",
                                  "expected_sequence": expected})
    if expected == MAX:
        fail(409, "recovery_required", "分配流序号已耗尽")
    check_cause(db, task, event, data)
    reasons = []
    if task.status == "cancelled":
        reasons.append("task_cancelled")
    if device and device.status == "disabled":
        reasons.append("device_disabled")
    if not reasons and event.type != CAPTURE:
        change_task_status(task, "accepted" if event.type == ACCEPTED else data["outcome"])
    if not stream:
        stream = AssignmentStream(assignment_id=task.assignment_id)
        db.add(stream)
    stream.next_edge_seq = expected + 1
    db.flush()
    row = SyncInbox(**scope, **data, session_id=session.id, task_id=task.id, assignment_id=task.assignment_id,
                    event_id=event_id, sequence=expected, task_version=event.task_version, kind=event.type,
                    fingerprint=digest, received_at=fresh_time(request, credential),
                    disposition="conflict_recorded" if reasons else "applied", conflict_reasons=reasons)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # 不同节点可并发争用全局事件 ID。只解释已证实的身份冲突，不重试。
        db.rollback()
        if db.get(SyncInbox, event_id):
            collision()
        raise
    fresh_time(request, credential)
    try:
        db.commit()
    except Exception:
        # 提交阶段连接状态不确定，禁止连接池复用尚未回滚的事务。由发送方补取收据。
        db.invalidate()
        raise
    return receipt(row)
