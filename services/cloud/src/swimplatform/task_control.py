"""M4 下行控制。Session 串行化业务，Node 串行化命令和 ACK。"""
import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import TimeoutError as PoolTimeout

from .api import Current, DB, as_utc, fail, site_access
from .edge_registry import (
    get_edge_identity_unlocked, idempotency_key_digest, lock_edge_identity, server_now,
)
from .media import P, lock_session
from .media_access import session_read_predicate
from .models import (
    AssignmentStream, AuthSession, CommandStream, ControlReceipt, EdgeNode, TaskCommand,
    SyncInbox, TenantMembership, TrainingSession, TrainingTask, User, uid,
)

MAX = 2**53 - 1
TASKS = P + "/training-tasks"
SYNC = "/edge/sync"
Key = Annotated[str, Header(alias="Idempotency-Key")]
Bearer = Annotated[str | None, Header(alias="Authorization")]
Cursor = Annotated[int, Query(ge=0, le=MAX)]


def invalid():
    fail(422, "validation_error", "请求参数不符合云边同步契约")


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        invalid()
    return result


class SyncRoute(APIRoute):
    """只对同步线路统一错误格式，不回显凭据或请求体。"""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validate(request):
            try:
                if request.method == "POST":
                    if self.path.endswith("/events"):
                        # 在 FastAPI 读取 Body 前限定实际字节，含 chunked 与空白。
                        raw = bytearray()
                        async for chunk in request.stream():
                            if len(raw) + len(chunk) > 8192:
                                fail(413, "event_too_large", "事件超过 8192 字节")
                            raw.extend(chunk)
                        request._body = bytes(raw)
                    try:
                        json.loads((await request.body()).decode("utf-8"), object_pairs_hook=unique_keys)
                    except (ValueError, RecursionError):
                        invalid()
                if len(request.headers.getlist("idempotency-key")) > 1:
                    invalid()
                allowed = {field.alias for field in self.dependant.query_params}
                for name in request.query_params:
                    if name not in allowed:
                        invalid()
                    if len(request.query_params.getlist(name)) != 1:
                        invalid()
                    if name in ("after", "through"):
                        value = request.query_params[name]
                        if not value.isascii() or not value.isdecimal():
                            invalid()
                return await handler(request)
            except (RequestValidationError, json.JSONDecodeError, UnicodeDecodeError):
                invalid()
            except PoolTimeout as exc:
                # 数据库连接池饱和时提供退避提示，不拦截数据库锁超时或死锁。
                if not request.url.path.startswith("/api/v1/edge/sync/"):
                    raise
                raise HTTPException(429, {"code": "rate_limited", "message": "请稍后重试"},
                                    headers={"Retry-After": "1"}) from exc
            except HTTPException as exc:
                if exc.status_code == 422:
                    invalid()
                if exc.status_code == 404:
                    fail(404, "not_found", "资源不存在或不可见")
                raise
        return validate


router = APIRouter(prefix="/api/v1", route_class=SyncRoute)


class Assign(BaseModel, extra="forbid"):
    session_id: UUID
    edge_node_id: UUID
    work_kind: Literal["capture_demo"]


class Cancel(BaseModel, extra="forbid"):
    expected_task_version: int = Field(strict=True, ge=1, le=MAX)


class Ack(BaseModel, extra="forbid"):
    through: int = Field(strict=True, ge=0, le=MAX)


class Receipt(BaseModel):
    task_id: UUID
    assignment_id: UUID
    task_version: int
    sequence: int
    status: str


class CancelReceipt(Receipt):
    cancelled_at: str
    reason: Literal["operator_cancelled", "session_cancelled"]


class AssignedPayload(BaseModel):
    work_kind: Literal["capture_demo"]


class CancelledPayload(BaseModel):
    reason: Literal["operator_cancelled", "session_cancelled"]


class CommandEnvelope(BaseModel):
    event_id: UUID
    type: Literal["training_task.assigned", "training_task.cancelled"]
    schema_version: Literal[1]
    tenant_id: UUID
    site_id: UUID
    edge_node_id: UUID
    session_id: UUID
    task_id: UUID
    assignment_id: UUID
    task_version: Literal[1, 2]
    sequence: int
    occurred_at: str
    payload: AssignedPayload | CancelledPayload


class CommandPage(BaseModel):
    commands: list[CommandEnvelope]
    through: int
    next_after: int


class Watermark(BaseModel):
    acked_through: int


class NodeView(Watermark):
    command_head: int


class AssignmentView(NodeView):
    assignment_id: UUID
    next_edge_seq: int
    task_version: int
    projection_revision: int
    status: str


def required(db, query):
    row = db.scalar(query.execution_options(populate_existing=True))
    if not row:
        fail(404, "not_found", "资源不存在或不可见")
    return row


def task_for(db, session):
    return db.scalar(select(TrainingTask).filter_by(
        tenant_id=session.tenant_id, site_id=session.site_id, session_id=session.id,
    ).with_for_update().execution_options(populate_existing=True))


def lock_node(db, session, node_id):
    return required(db, select(EdgeNode).filter_by(
        tenant_id=session.tenant_id, site_id=session.site_id, id=node_id,
    ).with_for_update())


def append_command(db, task, now, reason=None):
    # 调用方已锁定 Node，即使流不存在也能安全初始化。
    stream = db.get(CommandStream, task.edge_node_id, with_for_update=True)
    if stream is None:
        stream = CommandStream(node_id=task.edge_node_id, head=0)
        db.add(stream)
    stream.head += 1
    db.flush()
    event = dict(
        event_id=uid(), type="training_task." + task.status, schema_version=1,
        tenant_id=task.tenant_id, site_id=task.site_id, edge_node_id=task.edge_node_id,
        session_id=task.session_id, task_id=task.id, assignment_id=task.assignment_id,
        task_version=task.task_version, sequence=stream.head,
        occurred_at=as_utc(now).isoformat().replace("+00:00", "Z"),
        payload={"reason": reason} if reason else {"work_kind": "capture_demo"},
    )
    db.add(TaskCommand(node_id=task.edge_node_id, sequence=stream.head, task_id=task.id,
                       version=task.task_version, event_id=event["event_id"], envelope=event))
    return event


def change_task_status(task: TrainingTask, status: str) -> None:
    """调用方持有任务锁。v1 命令版本由状态派生，一次状态转换只推进一次投影。"""
    if task.status != status:
        task.status = status
        task.projection_revision += 1


def cancel_for_session(db, session, now):
    task = task_for(db, session)
    if task and task.status in ("assigned", "accepted"):
        lock_node(db, session, task.edge_node_id)
        change_task_status(task, "cancelled")
        append_command(db, task, now, "session_cancelled")


def check_cancel(status, version):
    if status in ("completed", "failed"):
        fail(409, "state_conflict", "任务已经终结")
    if version != 1 and not (status == "cancelled" and version == 2):
        fail(409, "version_conflict", "任务版本不匹配")


def cancel_task(db, task, version, now):
    check_cancel(task.status, version)
    if task.status == "cancelled":
        return required(db, select(TaskCommand).filter_by(task_id=task.id, version=2)).envelope
    change_task_status(task, "cancelled")
    return append_command(db, task, now, "operator_cancelled")


def control(db, request, user, tenant, site, key, payload, target=None):
    site_access(db, tenant, site, user)
    scope = dict(tenant_id=str(tenant), site_id=str(site))
    actor = dict(**scope, user_id=user.id)
    membership = db.get(TenantMembership, (str(tenant), user.id))
    if not membership or membership.role not in ("owner", "admin"):
        fail(403, "forbidden", "当前角色无任务控制权限")
    key_hash = idempotency_key_digest(key)
    if target:
        session_id = required(db, select(TrainingTask.session_id).filter_by(**scope, id=str(target)))
    else:
        session_id = payload.session_id
    session = lock_session(db, tenant, site, session_id)
    if not session:
        fail(404, "not_found", "训练会话不存在")
    task = task_for(db, session)
    if target and (not task or task.id != str(target)):
        fail(404, "not_found", "任务不存在")
    node = lock_node(db, session, task.edge_node_id if target else str(payload.edge_node_id))

    # 同一操作者可能跨 Session/Node 并发使用同一键。锁后重查角色，串行判读收据。
    member = required(db, select(TenantMembership).filter_by(
        tenant_id=str(tenant), user_id=user.id,
    ).with_for_update())
    if member.role not in ("owner", "admin"):
        fail(403, "forbidden", "当前角色无任务控制权限")
    valid = db.scalar(select(AuthSession.user_id).join(User).where(
        AuthSession.token_hash == request.state.session_hash, AuthSession.user_id == user.id,
        AuthSession.expires_at > datetime.now(UTC), User.is_active.is_(True),
    ))
    if not valid:
        fail(401, "unauthorized", "登录已失效")
    identity = dict(**actor, operation="cancel" if target else "assign", key_digest=key_hash)
    data = [str(target), payload.model_dump(mode="json")]
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    existing = db.get(ControlReceipt, identity)
    if existing:
        if existing.request_digest != digest:
            fail(409, "idempotency_conflict", "同一幂等键已用于其他参数")
        return existing.result

    if target:
        event = cancel_task(db, task, payload.expected_task_version, server_now(request))
    else:
        if task:
            fail(409, "task_exists", "会话已有任务")
        if session.status not in ("planned", "recording") or node.status != "active":
            fail(409, "state_conflict", "会话或节点不允许分配")
        task = TrainingTask(**scope, session_id=session.id, edge_node_id=node.id)
        db.add(task)
        db.flush()
        event = append_command(db, task, server_now(request))
    result = dict(task_id=task.id, assignment_id=task.assignment_id, status=task.status,
                  task_version=task.task_version, sequence=event["sequence"])
    if target:
        result.update(cancelled_at=event["occurred_at"], reason=event["payload"]["reason"])
    db.add(ControlReceipt(**identity, session_id=session.id, request_digest=digest, result=result))
    db.commit()
    return result


@router.post(TASKS, status_code=201, response_model=Receipt)
def assign(tenant_id: UUID, site_id: UUID, payload: Assign, request: Request, user: Current, db: DB, key: Key):
    return control(db, request, user, tenant_id, site_id, key, payload)


@router.post(TASKS + "/{task_id}/cancel", response_model=CancelReceipt)
def cancel(tenant_id: UUID, site_id: UUID, task_id: UUID, payload: Cancel,
           request: Request, user: Current, db: DB, key: Key):
    return control(db, request, user, tenant_id, site_id, key, payload, task_id)


def delivery(db, request, authorization):
    node, cred = get_edge_identity_unlocked(db, authorization, server_now(request))
    node, cred = lock_edge_identity(db, node.id, cred.id, server_now(request))
    if as_utc(cred.expires_at) <= server_now(request):
        fail(401, "edge_unauthorized", "节点凭据到期")
    return node, db.get(CommandStream, node.id)


def check_head(through, head):
    if through > head:
        fail(409, "sequence_gap", "确认位置超过节点命令头")


@router.get(SYNC + "/commands", response_model=CommandPage)
def commands(request: Request, db: DB, after: Cursor,
             through: int | None = Query(None, ge=0, le=MAX), authorization: Bearer = None):
    node, stream = delivery(db, request, authorization)
    head = stream.head if stream else 0
    end = head if through is None else through
    check_head(end, head)
    if after > head:
        fail(409, "recovery_required", "本地游标超出历史")
    if after > end:
        invalid()
    tail = min(end, after + 50)
    events = db.scalars(select(TaskCommand.envelope).where(
        TaskCommand.node_id == node.id, TaskCommand.sequence.between(after + 1, tail),
    ).order_by(TaskCommand.sequence)).all()
    if len(events) != tail - after:
        fail(409, "recovery_required", "命令历史不连续")
    return CommandPage(commands=events, through=end, next_after=tail)


@router.post(SYNC + "/command-acks", response_model=Watermark)
def acknowledge(request: Request, db: DB, payload: Ack, authorization: Bearer = None):
    _, stream = delivery(db, request, authorization)
    check_head(payload.through, stream.head if stream else 0)
    if stream and payload.through > stream.acked:
        stream.acked = payload.through
        db.commit()
    return Watermark(acked_through=stream.acked if stream else 0)


@router.get(SYNC + "/reconcile", response_model=AssignmentView | NodeView)
def reconcile(request: Request, db: DB, assignment_id: UUID | None = None, authorization: Bearer = None):
    node, stream = delivery(db, request, authorization)
    view = dict(command_head=stream.head if stream else 0, acked_through=stream.acked if stream else 0)
    if not assignment_id:
        return NodeView(**view)
    task = required(db, select(TrainingTask).filter_by(
        tenant_id=node.tenant_id, site_id=node.site_id, edge_node_id=node.id, assignment_id=str(assignment_id),
    ))
    position = db.get(AssignmentStream, task.assignment_id)
    return AssignmentView(**view, assignment_id=assignment_id, next_edge_seq=position.next_edge_seq if position else 1,
                          projection_revision=task.projection_revision,
                          task_version=task.task_version, status=task.status)


class CaptureView(BaseModel):
    capture_id: UUID
    device_id: UUID
    captured_at_utc: str | None = None
    device_observed_at_raw: str | None = None


class SessionTaskView(BaseModel):
    task_id: UUID
    assignment_id: UUID
    edge_node_id: UUID
    status: str
    task_version: int
    projection_revision: int
    terminal_at: datetime | None = None
    conflict_count: int
    captures: list[CaptureView]


@router.get(P + "/training-sessions/{session_id}/training-task", response_model=SessionTaskView,
            response_model_exclude_none=True)
def session_task(tenant_id: UUID, site_id: UUID, session_id: UUID, request: Request, user: Current, db: DB):
    site_access(db, tenant_id, site_id, user)
    member = db.get(TenantMembership, (str(tenant_id), user.id))
    readable = session_read_predicate(user, member, server_now(request))
    # 单条无锁查询取得一致快照，冲突只计数，终态取云端提交事实的时间。
    task = TrainingTask
    inbox = SyncInbox
    conflicts = select(func.count()).select_from(inbox).where(
        inbox.assignment_id == task.assignment_id, inbox.disposition == "conflict_recorded",
    ).correlate(task).scalar_subquery()
    finished = select(inbox.received_at).where(
        inbox.assignment_id == task.assignment_id, inbox.kind == "training_task.finished",
        inbox.disposition == "applied",
    ).correlate(task).scalar_subquery()
    rows = db.execute(select(task, conflicts, finished, TaskCommand.envelope,
                             inbox.capture_id, inbox.device_id, inbox.captured_at_utc, inbox.device_observed_at_raw)
                      .join(TrainingSession, TrainingSession.id == task.session_id)
                      .outerjoin(TaskCommand, (TaskCommand.task_id == task.id) & (TaskCommand.version == 2))
                      .outerjoin(inbox, (inbox.assignment_id == task.assignment_id)
                                 & (inbox.kind == "capture.recorded") & (inbox.disposition == "applied"))
                      .where(readable, task.tenant_id == str(tenant_id), task.site_id == str(site_id),
                             task.session_id == str(session_id)).order_by(inbox.sequence)).all()
    if not rows:
        fail(404, "not_found", "尚无任务")
    current, total, end, command = rows[0][:4]
    return SessionTaskView(task_id=current.id, assignment_id=current.assignment_id,
                           edge_node_id=current.edge_node_id, status=current.status,
                           task_version=current.task_version, projection_revision=current.projection_revision,
                           terminal_at=command["occurred_at"] if command else as_utc(end), conflict_count=total,
                           captures=[CaptureView(capture_id=row.capture_id, device_id=row.device_id,
                                                 captured_at_utc=row.captured_at_utc,
                                                 device_observed_at_raw=row.device_observed_at_raw)
                                     for row in rows if row.capture_id])
