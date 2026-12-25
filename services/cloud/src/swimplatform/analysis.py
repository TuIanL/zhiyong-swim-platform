"""Edge 独立分析绑定。请求体只在凭据预检通过后读取。"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPBearer
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import TimeoutError as PoolTimeout
from starlette.concurrency import run_in_threadpool

from .analysis_contract import SCHEMAS
from .api import DB, as_utc, fail, identity, bearer
from .edge_registry import get_edge_identity_unlocked, lock_edge_identity, server_now
from .jcs import parse
from .media import lock_session
from .models import AnalysisMediaDescriptor, SyncInbox


class ErrorDetails(BaseModel):
    extensions: dict


class AnalysisError(BaseModel):
    code: str
    message: str
    retryable: bool
    details: ErrorDetails | None = None


class AnalysisEnvelope(BaseModel):
    detail: AnalysisError


def authenticate(request):
    headers = request.headers.getlist("authorization")
    with request.app.state.sessions() as db:
        node, credential = get_edge_identity_unlocked(
            db, headers[0] if len(headers) == 1 else None, server_now(request)
        )
        return node.tenant_id, node.site_id, node.id, credential.id


def authenticate_user(request, credentials):
    with request.app.state.sessions() as db:
        identity(request, db, credentials)


def invalid():
    fail(422, "validation_failed", "分析请求不符合契约")


class EdgeAnalysisRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def checked(request):
            try:
                if self.path.startswith("/api/v1/edge/"):
                    request.state.edge = await run_in_threadpool(authenticate, request)
                else:
                    request.state.credentials = await bearer(request)
                    await run_in_threadpool(
                        authenticate_user, request, request.state.credentials
                    )
                if len(request.headers.getlist("idempotency-key")) > 1:
                    invalid()
                if request.method != "GET":
                    limit = (
                        1024**2
                        if self.operation_id == "submitEdgeAnalysisResult"
                        else 65536
                    )
                    raw = bytearray()
                    async for chunk in request.stream():
                        if len(raw) + len(chunk) > limit:
                            invalid()
                        raw.extend(chunk)
                    try:
                        request.state.payload = (
                            parse(raw or b"{}")
                            if self.operation_id != "submitEdgeAnalysisResult"
                            else bytes(raw)
                        )
                    except (ValueError, RecursionError):
                        invalid()
                return await handler(request)
            except PoolTimeout:
                return JSONResponse(
                    {
                        "detail": dict(
                            code="rate_limited", message="请稍后重试", retryable=True
                        )
                    },
                    429,
                    headers={"Retry-After": "1"},
                )
            except RequestValidationError:
                return JSONResponse(
                    {
                        "detail": dict(
                            code="validation_failed",
                            message="分析请求不符合契约",
                            retryable=False,
                        )
                    },
                    422,
                )
            except HTTPException as exc:
                return JSONResponse(
                    {"detail": {"retryable": False, **exc.detail}}, exc.status_code
                )

        return checked


ERRORS = {n: {"model": AnalysisEnvelope} for n in (401, 403, 404, 409, 422)}
ERRORS[429] = {
    "model": AnalysisEnvelope,
    "headers": {"Retry-After": {"schema": {"type": "integer"}}},
}
router = APIRouter(
    prefix="/api/v1/edge/analysis",
    route_class=EdgeAnalysisRoute,
    dependencies=[Depends(HTTPBearer(scheme_name="EdgeCredential", auto_error=False))],
    responses={k: v for k, v in ERRORS.items() if k != 403},
)

# 从契约提取登记字段，内联通用类型，避免 OpenAPI 引用外部文件。
MEDIA = SCHEMAS["input-snapshot.schema.json"]["properties"]["media"]["items"]
COMMON = SCHEMAS["common.schema.json"]["$defs"]
FIELDS = {
    key: MEDIA["properties"][key]
    for key in MEDIA["required"]
    if key not in {"media_ref_kind", "role", "media_ref_id"}
}
FIELDS.update(sha256=COMMON["sha256"], session_id=COMMON["id"], device_id=COMMON["id"])
DESCRIPTOR = dict(
    type="object", properties=FIELDS, required=list(FIELDS), additionalProperties=False
)
VALIDATOR = Draft202012Validator(DESCRIPTOR, format_checker=FormatChecker(["uuid"]))
REGISTERED = dict(
    DESCRIPTOR,
    properties={**FIELDS, "capture_id": COMMON["id"]},
    required=[*FIELDS, "capture_id"],
)


@router.put(
    "/captures/{capture_id}/media-descriptor",
    operation_id="registerEdgeCaptureMediaDescriptor",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": DESCRIPTOR}},
        }
    },
    responses={
        n: {
            "description": label,
            "content": {"application/json": {"schema": REGISTERED}},
        }
        for n, label in [(201, "首次登记"), (200, "原登记重放")]
    },
)
def register(capture_id: UUID, request: Request, db: DB):
    data = request.state.payload
    try:
        VALIDATOR.validate(data)
        if any(data[k].endswith("\n") for k in ("container", "video_codec")):
            invalid()
        data["sha256"] = data["sha256"].lower()
        for obj, fields in [
            (data, ("size_bytes", "duration_ms", "width", "height")),
            (data["frame_rate"], ("num", "den")),
        ]:
            for field in fields:
                if obj[field] >= 2**53:
                    invalid()
                obj[field] = int(obj[field])
        for key in ("session_id", "device_id"):
            data[key] = str(UUID(data[key]))
    except (ValidationError, ValueError):
        invalid()

    tenant, site, node, credential = request.state.edge
    session = lock_session(db, tenant, site, data["session_id"])
    _, cred = lock_edge_identity(db, node, credential, server_now(request))
    if as_utc(cred.expires_at) <= server_now(request):
        fail(401, "edge_unauthorized", "节点凭据到期")
    scope = dict(
        tenant_id=tenant,
        site_id=site,
        edge_node_id=node,
        session_id=data["session_id"],
        capture_id=str(capture_id),
    )
    fact = db.scalar(
        select(SyncInbox).filter_by(
            **scope,
            device_id=data["device_id"],
            kind="capture.recorded",
            disposition="applied",
        )
    )
    if not session or not fact:
        fail(404, "not_found", "采集不可用")
    previous = db.scalar(select(AnalysisMediaDescriptor).filter_by(**scope))
    if previous:
        if previous.descriptor != data:
            fail(409, "idempotency_conflict", "媒体描述已登记")
        return JSONResponse(dict(previous.descriptor, capture_id=str(capture_id)))
    db.add(AnalysisMediaDescriptor(**scope, event_id=fact.event_id, descriptor=data))
    db.commit()
    return JSONResponse(dict(data, capture_id=str(capture_id)), 201)
