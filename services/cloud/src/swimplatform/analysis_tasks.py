"""分析任务的事务边界与独立 HTTP 绑定。"""

from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, HTTPException, Query
from jsonschema import Draft202012Validator, ValidationError, FormatChecker
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .analysis import router, EdgeAnalysisRoute, ERRORS, invalid
from .report_body import derive
from .analysis_contract import validate, PROFILES, SCHEMAS, REGISTRY
from .analysis_tables import (
    snapshots,
    tasks,
    runs,
    events,
    keys,
    results,
    receipts,
    audit,
    reports,
)
from .api import DB, Current, identity, site_access, membership, as_utc
from .edge_registry import lock_edge_identity, server_now
from .media import lock_session
from .media_access import can_manage_session, can_read_session
from .models import AnalysisMediaDescriptor, SyncInbox, TrainingSession
from .jcs import canonicalize, parse
from .task_control import Key

users = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/sites/{site_id}",
    route_class=EdgeAnalysisRoute,
    responses=ERRORS,
)
BASE = dict(contract="analysis-gateway", contract_version=1)
DEFAULT = dict(profile_id="freestyle.basic", profile_version=1)
PATH = "/tasks/{analysis_task_id}"
TERMINAL = {"failed", "cancelled", "succeeded"}


def ref(name, part=""):
    return {"$ref": SCHEMAS[name + ".schema.json"]["$id"] + part}


def obj(optional=(), **fields):
    return dict(
        type="object",
        properties=fields,
        required=[k for k in fields if k not in optional],
        additionalProperties=False,
    )


ID = ref("common", "#/$defs/id")
PROFILE = ref("common", "#/$defs/profile_ref")
ERROR = ref("common", "#/$defs/error")
CREATE = obj(
    ("rerun_of_task_id", "analysis_profile", "parameters"),
    capture_id=ID,
    rerun_of_task_id=ID,
    analysis_profile=PROFILE,
    parameters={"type": "object"},
)
CANCEL = obj(("reason",), reason=ref("common", "#/$defs/dto_text"))
FAIL = obj(error=ERROR)
EMPTY = obj()
BIND = dict(analysis_run_id=ID, attempt={"type": "integer"})
START = obj(
    **BIND,
    type={"const": "run_started"},
    version_manifest=ref("common", "#/$defs/version_manifest"),
)
PROGRESS = obj(
    **BIND, type={"const": "progress"}, progress=ref("event", "#/properties/progress")
)
EVENT = {
    "oneOf": [
        START,
        PROGRESS,
        obj(
            **BIND,
            type={"const": "run_finished"},
            state={"enum": ["cancelled", "succeeded"]},
        ),
        obj(
            **BIND,
            type={"const": "run_finished"},
            state={"const": "failed"},
            error=ERROR,
        ),
    ]
}
WRAP = dict(
    task=ref("task"),
    session_id=ID,
    capture_id=ID,
    cancel_requested_at={"type": ["string", "null"]},
)
ASSIGN = obj(
    **WRAP,
    snapshot=ref("input-snapshot"),
    analysis_profile=PROFILE,
    parameters={"type": "object"},
)
POLL = obj(
    assignments={"type": "array", "items": ASSIGN},
    cancellations={"type": "array", "items": obj(**WRAP)},
)


def binding(operation, body=None, response=None, edge=True):
    schema = response or (obj(**WRAP, event=ref("event")) if edge else obj(**WRAP))

    def content(s):
        return {"application/json": {"schema": s}}

    extra = (
        {}
        if body is None
        else {
            "requestBody": {
                "required": body not in (EMPTY, CANCEL),
                "content": content(body),
            }
        }
    )
    return dict(
        operation_id=operation,
        openapi_extra=extra,
        responses={
            200: {"description": "成功", "content": content(schema)},
            **({403: ERRORS[403]} if edge else {}),
        },
    )


def reject(status, code, field=None, *, transition_reason=None):
    detail = dict(
        code=code,
        message="分析请求未通过校验或当前状态不允许该操作",
        retryable=code == "input_unavailable",
    )
    if field:
        detail["details"] = {"extensions": {"zhiyong.binding_mismatch": field}}
    if transition_reason:
        detail["details"] = {
            "extensions": {"zhiyong.transition_reason": transition_reason}
        }
    raise HTTPException(status, detail)


def check(schema, data):
    try:
        Draft202012Validator(
            schema, registry=REGISTRY, format_checker=FormatChecker()
        ).validate(data)
    except (ValidationError, RecursionError):
        invalid()
    return data


def safe_message(value):
    if value and any(
        token in value.lower()
        for token in (
            "\x00",
            "bearer ",
            "swim_edge_",
            "password=",
            "token=",
            "authorization:",
        )
    ):
        invalid()


def entry(profile):
    return next(
        (p for p in PROFILES["profiles"] if all(p[k] == profile[k] for k in DEFAULT)),
        None,
    )


def timestamp(request):
    return server_now(request).isoformat().replace("+00:00", "Z")


def digest(value):
    return sha256(canonicalize(value)).hexdigest()


def replay(db, scope, key, data):
    check(SCHEMAS["submit-request.schema.json"]["properties"]["idempotency_key"], key)
    ident = digest([*scope, key])
    fingerprint = digest(data)
    old = db.execute(select(keys).filter_by(id=ident)).first()
    if old and old.digest != fingerprint:
        reject(409, "idempotency_conflict")
    return old, dict(id=ident, digest=fingerprint)


def read_events(db, task_id, after_sequence=0):
    return list(
        db.scalars(
            select(events.c.data)
            .where(events.c.task_id == task_id, events.c.sequence > after_sequence)
            .order_by(events.c.sequence)
        )
    )


def prior_event(db, t, kind):
    return db.scalar(
        select(events.c.data)
        .where(events.c.task_id == t["id"], events.c.data["type"].as_string() == kind)
        .order_by(events.c.sequence.desc())
        .limit(1)
    )


def emit(db, t, now, kind, **fields):
    t["sequence"] += 1
    event = dict(
        BASE,
        analysis_task_id=t["id"],
        sequence=t["sequence"],
        occurred_at=now,
        type=kind,
        **fields,
    )
    validate("event", event)
    db.execute(
        events.insert().values(task_id=t["id"], sequence=t["sequence"], data=event)
    )
    return event


def change(db, t, now, state):
    t["state"] = state
    t["data"].update(state=state, updated_at=now)
    return emit(db, t, now, "state_changed", state=state)


def wrap(t):
    return dict(
        task=t["data"],
        session_id=t["session_id"],
        capture_id=t["capture_id"],
        cancel_requested_at=t["cancel_at"],
    )


def save(db, t, event=None, record=None):
    validate("task", t["data"])
    db.execute(tasks.update().where(tasks.c.id == t["id"]).values(**t))
    response = wrap(t)
    if event:
        response["event"] = event
    if record:
        db.execute(keys.insert().values(**record, task_id=t["id"], data=response))
    db.commit()
    return response


def authorize(db, request, user, tenant, site, sid):
    session = lock_session(db, tenant, site, sid)
    db.expire_all()
    current = identity(request, db, request.state.credentials)
    site_access(db, tenant, site, current)
    member = membership(db, tenant, current.id)
    if not session or not can_read_session(
        db, session, current, member, server_now(request)
    ):
        reject(404, "not_found")
    if not can_manage_session(db, session, current, member):
        reject(403, "forbidden")
    return session


@users.post(
    "/training-sessions/{session_id}/analysis-tasks",
    **binding("createAnalysisTask", CREATE, edge=False),
)
def create(
    tenant_id: UUID,
    site_id: UUID,
    session_id: UUID,
    request: Request,
    user: Current,
    db: DB,
    key: Key,
):
    session = authorize(db, request, user, tenant_id, site_id, session_id)
    data = check(CREATE, request.state.payload)
    profile = data.get("analysis_profile", DEFAULT)
    p = entry(profile)
    if not p or (
        p["provenance_kind"] == "mock"
        and not request.app.state.settings.analysis_mock_enabled
    ):
        reject(422, "unknown_profile")
    profile = {"profile_id": p["profile_id"], "profile_version": p["profile_version"]}
    params = check(
        p["parameters_schema"],
        data.get(
            "parameters",
            {"stroke": "freestyle", "view": "side"} if profile == DEFAULT else {},
        ),
    )
    capture = str(UUID(data["capture_id"]))
    rerun = str(UUID(data["rerun_of_task_id"])) if "rerun_of_task_id" in data else None
    old, record = replay(
        db, [user.id, session.id], key, [capture, rerun, profile, params]
    )
    if old:
        return old.data
    if rerun and not db.scalar(
        select(tasks.c.id).filter_by(
            id=rerun, session_id=session.id, capture_id=capture
        )
    ):
        reject(404, "not_found")
    fact = db.scalar(
        select(SyncInbox).filter_by(
            tenant_id=session.tenant_id,
            site_id=session.site_id,
            session_id=session.id,
            capture_id=capture,
            kind="capture.recorded",
            disposition="applied",
        )
    )
    if not fact:
        reject(404, "not_found")
    desc = db.get(AnalysisMediaDescriptor, fact.event_id)
    if not desc:
        reject(422, "input_unavailable")
    now = timestamp(request)
    snapshot = db.scalar(select(snapshots.c.data).filter_by(event_id=fact.event_id))
    if not snapshot:
        source = {
            k: getattr(fact, k)
            for k in (
                "tenant_id",
                "site_id",
                "session_id",
                "edge_node_id",
                "device_id",
                "capture_id",
            )
        }
        media = {k: v for k, v in desc.descriptor.items() if k not in source}
        media.update(
            media_ref_id=capture, media_ref_kind="edge_local_file", role="stitched_side"
        )
        snapshot = dict(
            BASE,
            input_id=str(uuid4()),
            input_revision=1,
            created_at=now,
            source=dict(source, kind="venue_capture"),
            media=[media],
            media_alignment=dict(status="single_media"),
        )
        validate("input-snapshot", snapshot)
        db.execute(
            snapshots.insert().values(
                id=snapshot["input_id"], event_id=fact.event_id, data=snapshot
            )
        )
    task = dict(
        BASE,
        analysis_task_id=str(uuid4()),
        analysis_profile=profile,
        input=dict(input_id=snapshot["input_id"], input_revision=1),
        created_at=now,
        updated_at=now,
        state="accepted",
    )
    if rerun:
        task["rerun_of_task_id"] = rerun
    t = dict(
        id=task["analysis_task_id"],
        session_id=session.id,
        node_id=fact.edge_node_id,
        capture_id=capture,
        input_id=snapshot["input_id"],
        creator=user.id,
        parameters=params,
        state="accepted",
        sequence=0,
        cancel_at=None,
        data=task,
    )
    db.execute(tasks.insert().values(**t))
    change(db, t, now, "accepted")
    change(db, t, now, "queued")
    return save(db, t, record=record)


def discover(db, tenant, site, tid):
    sid = db.scalar(
        select(tasks.c.session_id)
        .join(TrainingSession, TrainingSession.id == tasks.c.session_id)
        .where(
            tasks.c.id == str(tid),
            TrainingSession.tenant_id == str(tenant),
            TrainingSession.site_id == str(site),
        )
    )
    if not sid:
        reject(404, "not_found")
    return sid


def locked(db, tid):
    return dict(
        db.execute(select(tasks).filter_by(id=str(tid)).with_for_update())
        .mappings()
        .one()
    )


@users.post(
    "/analysis-tasks/{analysis_task_id}/cancel",
    **binding("requestAnalysisTaskCancellation", CANCEL, edge=False),
)
def cancel(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    user: Current,
    db: DB,
):
    site_access(db, tenant_id, site_id, user)
    sid = discover(db, tenant_id, site_id, analysis_task_id)
    authorize(db, request, user, tenant_id, site_id, sid)
    t = locked(db, analysis_task_id)
    reason = check(CANCEL, request.state.payload).get("reason")
    safe_message(reason)
    if t["state"] in TERMINAL or t["cancel_at"]:
        return wrap(t)
    t.update(cancel_at=timestamp(request), reason=reason)
    return save(db, t)


def recheck(db, request):
    _, _, node, cred = request.state.edge
    _, credential = lock_edge_identity(db, node, cred, server_now(request))
    if as_utc(credential.expires_at) <= server_now(request):
        reject(401, "edge_unauthorized")
    return node


def edge_task(db, request, tid):
    tenant, site, node, _ = request.state.edge
    sid = discover(db, tenant, site, tid)
    lock_session(db, tenant, site, sid)
    t = locked(db, tid)
    run = db.scalar(select(runs.c.data).filter_by(task_id=t["id"]).with_for_update())
    recheck(db, request)
    if node != t["node_id"]:
        reject(403, "executor_mismatch")
    return t, run


@router.get("/assignments", **binding("pollEdgeAnalysisAssignments", response=POLL))
def poll(request: Request, db: DB, limit: int = Query(50, ge=1, le=100)):
    node = recheck(db, request)
    query = select(tasks).filter_by(node_id=node).order_by(tasks.c.id).limit(limit)
    queued = db.execute(
        query.where(tasks.c.state == "queued", tasks.c.cancel_at.is_(None))
    ).mappings()
    pending = db.execute(
        query.where(
            tasks.c.state.in_(["queued", "running"]), tasks.c.cancel_at.is_not(None)
        )
    ).mappings()
    return dict(
        assignments=[
            dict(
                wrap(t),
                snapshot=db.scalar(
                    select(snapshots.c.data).filter_by(id=t["input_id"])
                ),
                analysis_profile=t["data"]["analysis_profile"],
                parameters=t["parameters"],
            )
            for t in queued
        ],
        cancellations=[wrap(t) for t in pending],
    )


def manifest_ok(m, p):
    return m["provenance"]["kind"] == p["provenance_kind"] and m[
        "engine_build"
    ].startswith(p["engine_build_prefix"])


def start_rejection_reason(t, attempt):
    if t["state"] in ("failed", "cancelled"):
        return t["state"]
    if t["state"] == "queued" and t["cancel_at"] is not None:
        return "cancel_pending"
    if attempt != 1:
        return "attempt_not_allowed"


def transition_error(reason=None):
    reject(409, "invalid_state_transition", transition_reason=reason)


def finish(db, t, run, now, state, error=None):
    run.update(state=state, finished_at=now)
    if error:
        run["error"] = t["data"]["error"] = error
    t["data"]["latest_run"] = run
    db.execute(runs.update().where(runs.c.task_id == t["id"]).values(data=run))
    event = emit(
        db,
        t,
        now,
        "run_finished",
        payload=dict(analysis_run_id=run["analysis_run_id"], attempt=1, state=state),
    )
    change(db, t, now, state)
    return event


@router.post(PATH + "/events", **binding("appendEdgeAnalysisEvent", EVENT))
def append(analysis_task_id: UUID, request: Request, db: DB, key: Key):
    t, run = edge_task(db, request, analysis_task_id)
    data = check(EVENT, request.state.payload)
    safe_message(data.get("error", {}).get("message"))
    kind = data["type"]
    state = data.get("state")
    rid = data["analysis_run_id"]
    if kind == "run_started" and (data["attempt"] != 1 or t["state"] == "failed"):
        transition_error(start_rejection_reason(t, data["attempt"]))
    old, record = replay(db, [t["id"], "event"], key, data)
    if old:
        return dict(wrap(t), event=old.data["event"])
    now = timestamp(request)
    if kind == "run_started":
        m = data["version_manifest"]
        if not manifest_ok(m, entry(t["data"]["analysis_profile"])):
            invalid()
        if run and rid != run["analysis_run_id"]:
            reject(409, "stale_run")
        if run and run["version_manifest"] != m:
            reject(409, "stale_run")
        if run:
            return dict(wrap(t), event=prior_event(db, t, "run_started"))
        if t["state"] != "queued" or t["cancel_at"]:
            transition_error(start_rejection_reason(t, data["attempt"]))
        run = dict(
            analysis_run_id=rid,
            attempt=1,
            state="running",
            started_at=now,
            version_manifest=m,
        )
        try:
            db.execute(runs.insert().values(id=rid, task_id=t["id"], data=run))
        except IntegrityError as exc:
            if getattr(
                exc.orig, "sqlstate", None
            ) == "23505" or "UNIQUE constraint failed" in str(exc.orig):
                reject(409, "stale_run")
            raise
        t["data"]["latest_run"] = run
        change(db, t, now, "running")
        event = emit(db, t, now, kind, payload=dict(analysis_run_id=rid, attempt=1))
    else:
        if not run or rid != run["analysis_run_id"] or data["attempt"] != 1:
            reject(409, "stale_run")
        if state and state == t["state"]:
            if run.get("error") != data.get("error"):
                reject(409, "stale_run")
            return dict(wrap(t), event=prior_event(db, t, "run_finished"))
        if (
            t["state"] != "running"
            or state == "succeeded"
            or (state == "cancelled" and not t["cancel_at"])
        ):
            transition_error()
        if kind == "progress":
            event = emit(db, t, now, kind, progress=data["progress"])
        else:
            event = finish(db, t, run, now, state, data.get("error"))
    return save(db, t, event, record)


def before_run(db, request, tid, state, error=None):
    t, run = edge_task(db, request, tid)
    if run:
        transition_error()
    if t["state"] == state and t["data"].get("error") == error:
        return dict(wrap(t), event=prior_event(db, t, "state_changed"))
    if t["state"] != "queued" or (state == "cancelled" and not t["cancel_at"]):
        transition_error()
    if error:
        t["data"]["error"] = error
    return save(db, t, change(db, t, timestamp(request), state))


@router.post(PATH + "/cancel-ack", **binding("confirmEdgeAnalysisCancellation", EMPTY))
def ack(analysis_task_id: UUID, request: Request, db: DB):
    check(EMPTY, request.state.payload)
    return before_run(db, request, analysis_task_id, "cancelled")


@router.post(PATH + "/failures", **binding("reportEdgeAnalysisTaskFailure", FAIL))
def failure(analysis_task_id: UUID, request: Request, db: DB):
    error = check(FAIL, request.state.payload)["error"]
    safe_message(error["message"])
    if error["code"] != "input_unavailable":
        invalid()
    return before_run(db, request, analysis_task_id, "failed", error)


UNITS = {
    "freestyle.cycle_rate": "{cycle}.min-1",
    "freestyle.left_elbow_mean": "deg",
    "freestyle.right_elbow_mean": "deg",
    "freestyle.left_knee_mean": "deg",
    "freestyle.right_knee_mean": "deg",
    "freestyle.speed": "m.s-1",
    "freestyle.stroke_length": "m",
}


def semantics(result):
    if result["quality_gate"]["status"] == "blocked":
        invalid()
    for evidence in result["evidence"]:
        if (
            evidence["kind"] == "time_range"
            and evidence["end_ms"] < evidence["start_ms"]
        ):
            invalid()
    p = entry(result["analysis_profile"])
    if not p:
        return
    if not manifest_ok(result["version_manifest"], p):
        invalid()
    for diagnostic in result["diagnostics"]:
        if (
            diagnostic["confidence"] < p["diagnostic_review_threshold"]
            and diagnostic["review_state"] != "needs_review"
        ):
            invalid()
    metrics = result["metrics"]
    if any(m["metric_key"] not in p["metric_keys"] for m in metrics):
        invalid()
    if result["analysis_profile"] == DEFAULT:
        if (
            len(metrics) != len(UNITS)
            or {m["metric_key"]: m["unit"] for m in metrics} != UNITS
        ):
            invalid()
        for m in metrics:
            if m["metric_key"] in ("freestyle.speed", "freestyle.stroke_length") and (
                m["availability"] != "unavailable"
                or m.get("reason_code") != "uncalibrated"
            ):
                invalid()


def verify_submission(request, tid, source):
    try:
        data = parse(request.state.payload)
        validate("result-submission", data)
        result = data["result"]
        validate("result", result)
        if (
            data["analysis_task_id"] != tid
            or result["analysis_task_id"] != tid
            or data["analysis_profile"] != result["analysis_profile"]
        ):
            invalid()
        if any(data[k] != result["input"][k] for k in ("input_id", "input_revision")):
            invalid()
        semantics(result)
        if digest(result) != data["result_digest"]:
            invalid()
    except (ValidationError, ValueError, RecursionError):
        invalid()
    if (
        result["version_manifest"]["provenance"]["kind"] == "mock"
        or data["analysis_profile"]["profile_id"] == "mock.synthetic"
    ) and not request.app.state.settings.analysis_mock_enabled:
        reject(422, "mock_result_rejected")
    if source == "personal_upload":
        reject(422, "source_not_ingestible")
    return data


@router.post(
    PATH + "/result",
    **binding(
        "submitEdgeAnalysisResult", ref("result-submission"), ref("result-receipt")
    ),
)
def submit(analysis_task_id: UUID, request: Request, db: DB):
    t, run = edge_task(db, request, analysis_task_id)
    snapshot = db.scalar(select(snapshots.c.data).filter_by(id=t["input_id"]))
    data = verify_submission(request, t["id"], snapshot["source"]["kind"])
    for k in ("input_id", "input_revision"):
        if data[k] != snapshot[k]:
            reject(409, "input_revision_mismatch", k)
    if data["analysis_profile"] != t["data"]["analysis_profile"]:
        reject(409, "profile_mismatch")
    result = data["result"]

    def verify_run():
        for k in ("analysis_run_id", "attempt", "version_manifest"):
            if not run or run[k] != (result[k] if k == "version_manifest" else data[k]):
                reject(409, "stale_run", k)

    receipt = (
        db.scalar(select(receipts.c.data).filter_by(run_id=run["analysis_run_id"]))
        if run
        else None
    )
    if receipt:
        verify_run()
        if receipt["result_digest"] != data["result_digest"]:
            reject(409, "result_conflict")
        return receipt
    if t["state"] in ("cancelled", "failed"):
        transition_error()
    verify_run()
    if run["state"] != "running" or t["state"] != "running":
        reject(409, "stale_run")
    now = timestamp(request)
    rid = run["analysis_run_id"]
    receipt = dict(
        BASE,
        analysis_task_id=t["id"],
        analysis_run_id=rid,
        attempt=1,
        result_digest=data["result_digest"],
        review_state="pending_review",
        accepted_at=now,
        provenance_kind=result["version_manifest"]["provenance"]["kind"],
    )
    validate("result-receipt", receipt)
    for table, value in [
        (results, result),
        (receipts, receipt),
        (
            audit,
            dict(
                receipt,
                edge_node_id=t["node_id"],
                credential_id=request.state.edge[3],
                input_id=t["input_id"],
                session_id=t["session_id"],
            ),
        ),
    ]:
        db.execute(table.insert().values(run_id=rid, data=value))
    body = derive(result, receipt, snapshot, t)
    db.execute(reports.insert().values(run_id=rid, data=body))
    finish(db, t, run, now, "succeeded")
    save(db, t)
    return receipt
