"""当前课权限下的任务进度、结果和报告。"""

from datetime import datetime
from uuid import UUID
from fastapi import APIRouter, Request, Query, HTTPException
from sqlalchemy import select, and_, func, tuple_
from sqlalchemy.orm import aliased
from .analysis import EdgeAnalysisRoute, ERRORS
from .analysis_tasks import binding, obj, ref, WRAP, ID, wrap, discover, reject
from .analysis_tables import tasks, snapshots, events, results, runs, reports
from .api import DB, Current, as_utc, membership, site_access
from .athletes import visible, recheck
from .edge_registry import server_now
from .media import get_session, lock_session
from .media_access import (
    can_read_session,
    can_read_asset,
    can_manage_session,
    build_page,
    decode_cursor,
    _encode,
)
from .models import (
    TrainingSession,
    Site,
    CaptureOwnership,
    AthleteProfile,
    VideoAsset,
    User,
)


class PrivateRoute(EdgeAnalysisRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def private(request):
            response = await handler(request)
            response.headers["Cache-Control"] = "private, no-store"
            return response

        return private


router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/sites/{site_id}",
    route_class=PrivateRoute,
    responses=ERRORS,
)
PATH = "/analysis-tasks/{analysis_task_id}"
NULLABLE = {"type": ["string", "null"]}
REPORT = obj(
    roster_version={"type": "integer", "minimum": 0},
    subject={"anyOf": [obj(athlete_id=ID, display_name=NULLABLE), {"type": "null"}]},
    report=ref("cloud-report"),
)
PAGE = obj(items={"type": "array", "items": obj(**WRAP)}, next_cursor=NULLABLE)
EVENTS = obj(
    items={"type": "array", "items": ref("event")},
    next_after_sequence={"type": "integer", "minimum": 0},
)


def access(request, db, user, tenant, site, sid, write=False):
    try:
        if write:
            session = lock_session(db, tenant, site, sid)
            member = recheck(request, db, str(tenant), user.id)
        else:
            session = get_session(db, tenant, site, sid)
            member = membership(db, tenant, user.id)
        site_access(db, tenant, site, user)
    except HTTPException as exc:
        if exc.status_code == 404:
            reject(404, "not_found")
        raise
    now = server_now(request)
    if not session or not can_read_session(db, session, user, member, now):
        reject(404, "not_found")
    return session, user, member, now


def media_allowed(db, snapshot, context):
    session, user, member, now = context
    for media in snapshot["media"]:
        if media["media_ref_kind"] == "edge_local_file":
            continue
        if media["media_ref_kind"] != "cloud_video_asset":
            return False
        asset = db.scalar(
            select(VideoAsset).filter_by(
                tenant_id=session.tenant_id,
                site_id=session.site_id,
                session_id=session.id,
                id=media["media_ref_id"],
            )
        )
        if not asset or not can_read_asset(db, asset, session, user, member, now):
            return False
    return True


def task_query():
    return select(tasks, snapshots.c.data.label("snapshot")).join(
        snapshots, tasks.c.input_id == snapshots.c.id
    )


def lookup(request, db, user, tenant, site, tid, write=False):
    sid = discover(db, tenant, site, tid)
    context = access(request, db, user, tenant, site, sid, write)
    row = (
        db.execute(
            task_query().where(tasks.c.id == str(tid), tasks.c.session_id == sid)
        )
        .mappings()
        .one_or_none()
    )
    if not row or not media_allowed(db, row["snapshot"], context):
        reject(404, "not_found")
    if write and not can_manage_session(db, context[0], user, context[2]):
        reject(403, "forbidden")
    return row, context[0]


@router.get(
    "/training-sessions/{session_id}/analysis-tasks",
    **binding("listSessionAnalysisTasks", response=PAGE),
)
def listing(
    tenant_id: UUID,
    site_id: UUID,
    session_id: UUID,
    request: Request,
    db: DB,
    user: Current,
    capture_id: UUID | None = None,
    cursor: str | None = None,
    limit: int = Query(20, ge=1, le=100),
):
    context = access(request, db, user, tenant_id, site_id, session_id)
    filters = dict(
        session_id=str(session_id), capture_id=str(capture_id) if capture_id else None
    )
    scope = dict(
        kind="analysis", tenant_id=str(tenant_id), site_id=str(site_id), filters=filters
    )
    # 任务均使用 UTC Z。移除结尾 Z，使整秒在同秒小数之前。
    created = func.rtrim(tasks.c.data["created_at"].as_string(), "Z")
    q = task_query().where(tasks.c.session_id == str(session_id))
    if capture_id:
        q = q.where(tasks.c.capture_id == str(capture_id))
    if cursor is not None:
        try:
            dt, tid = decode_cursor(cursor, **scope)
            if dt.tzinfo is None or str(UUID(tid)) != tid:
                raise ValueError()
        except (AttributeError, TypeError, ValueError, OverflowError):
            reject(422, "invalid_cursor")
        q = q.where(
            tuple_(created, tasks.c.id) < (as_utc(dt).isoformat().split("+")[0], tid)
        )
    rows = []
    for row in db.execute(
        q.order_by(created.desc(), tasks.c.id.desc()).execution_options(
            yield_per=limit + 1
        )
    ).mappings():
        if media_allowed(db, row["snapshot"], context):
            rows.append(wrap(row))
            if len(rows) > limit:
                break
    return build_page(
        rows,
        limit,
        lambda item: _encode(
            **scope,
            created_at=datetime.fromisoformat(item["task"]["created_at"]),
            row_id=item["task"]["analysis_task_id"],
        ),
    )


@router.get(PATH, **binding("getAnalysisTask", response=obj(**WRAP)))
def detail(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
):
    return wrap(lookup(request, db, user, tenant_id, site_id, analysis_task_id)[0])


@router.get(PATH + "/events", **binding("listAnalysisTaskEvents", response=EVENTS))
def history(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
    after_sequence: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    row, _ = lookup(request, db, user, tenant_id, site_id, analysis_task_id)
    items = (
        list(
            db.scalars(
                select(events.c.data)
                .where(
                    events.c.task_id == row["id"],
                    events.c.sequence > min(after_sequence, row["sequence"]),
                )
                .order_by(events.c.sequence)
                .limit(limit)
            )
        )
        if after_sequence < row["sequence"]
        else []
    )
    return dict(
        items=items,
        next_after_sequence=items[-1]["sequence"] if items else after_sequence,
    )


@router.get(PATH + "/result", **binding("getAnalysisResult", response=ref("result")))
def result(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
):
    row, _ = lookup(request, db, user, tenant_id, site_id, analysis_task_id)
    data = db.scalar(
        select(results.c.data).join(runs).where(runs.c.task_id == row["id"])
    )
    if not data:
        reject(404, "result_not_available")
    return data


def render(db, user, row, session):
    # 同一 SQL 快照读取版本、归属、档案显示名和生命周期。
    s, o = TrainingSession, CaptureOwnership
    reviewer, withdrawer = aliased(User), aliased(User)
    profiles = (
        visible(db, session.tenant_id, user.id)
        .with_only_columns(AthleteProfile.athlete_id, AthleteProfile.display_name)
        .subquery()
    )
    q = (
        select(
            reports.c.data,
            reports.c.state,
            reports.c.reviewed_at,
            reports.c.withdrawn_at,
            reviewer.display_name.label("reviewer"),
            withdrawer.display_name.label("withdrawer"),
            s.roster_version,
            s.title,
            s.started_at,
            Site.name,
            Site.timezone,
            o.athlete_id,
            profiles.c.display_name,
        )
        .select_from(reports)
        .join(runs, runs.c.id == reports.c.run_id)
        .join(tasks, tasks.c.id == runs.c.task_id)
        .join(s, s.id == tasks.c.session_id)
        .join(Site, Site.id == s.site_id)
        .outerjoin(
            o,
            and_(
                o.session_id == s.id,
                o.site_id == s.site_id,
                o.tenant_id == s.tenant_id,
                o.capture_id == tasks.c.capture_id,
            ),
        )
        .outerjoin(profiles, profiles.c.athlete_id == o.athlete_id)
        .outerjoin(reviewer, reviewer.id == reports.c.reviewed_by)
        .outerjoin(withdrawer, withdrawer.id == reports.c.withdrawn_by)
        .where(tasks.c.id == row["id"], s.id == session.id)
    )
    r = db.execute(q).one_or_none()
    if not r:
        reject(404, "result_not_available")
    subject = (
        dict(athlete_id=r.athlete_id, display_name=r.display_name)
        if r.athlete_id
        else None
    )
    display = dict(
        title=r.title,
        site_name=r.name,
        site_timezone=r.timezone,
        started_at=as_utc(r.started_at).isoformat() if r.started_at else None,
    )
    publication = dict(
        state=r.state,
        reviewed_by_display_name=r.reviewer,
        reviewed_at=r.reviewed_at,
        withdrawn_by_display_name=r.withdrawer,
        withdrawn_at=r.withdrawn_at,
    )
    return dict(
        roster_version=r.roster_version,
        subject=subject,
        report=dict(r.data, session_display=display, publication=publication),
    )


@router.get(PATH + "/report", **binding("getAnalysisReport", response=REPORT))
def report(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
):
    return render(
        db, user, *lookup(request, db, user, tenant_id, site_id, analysis_task_id)
    )
