"""课内名单和采集归属共享同一个乐观版本；不要求媒体已同步。"""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import and_, select

from .api import DB, Current, commit, fail, membership, site_access
from .athlete_lifecycle import lock_profiles
from .athletes import Closed, S, SafeRoute, conflict, errors, missing, recheck, visible
from .edge_registry import server_now
from .report_publication import locked_reports
from .media import get_session, lock_session
from .media_access import can_manage_session, can_read_session
from .models import (
    AthleteProfile,
    CaptureOwnership,
    CaptureOwnershipHistory,
    SessionParticipant,
    SyncInbox,
    TrainingSession,
)

router = APIRouter(prefix="/api/v1", route_class=SafeRoute, responses=errors())
C = S + "/training-sessions/{session_id}"
ROSTER = C + "/participants"


class Participant(Closed):
    athlete_id: UUID
    lane: int | None = Field(default=None, ge=1, le=99, strict=True)


class Entry(Participant):
    capture_ids: list[UUID]


class Roster(Closed):
    version: int
    items: list[Entry]


class Version(Closed):
    expected_version: int = Field(ge=0, strict=True)


class Replacement(Version):
    items: list[Participant]


class Assignment(Version):
    athlete_id: UUID | None


def scope(session):
    return {
        "tenant_id": session.tenant_id,
        "site_id": session.site_id,
        "session_id": session.id,
    }


def authorize(request, db, user, tenant, site, sid, version=None):
    if version is not None:
        session = lock_session(db, tenant, site, sid)
        if session is None:
            missing()
        member = recheck(request, db, str(tenant), user.id)
    else:
        session = get_session(db, tenant, site, sid)
        member = membership(db, tenant, user.id)
    site_access(db, tenant, site, user)
    if not can_read_session(db, session, user, member, server_now(request)):
        missing()
    if version is not None:
        if not can_manage_session(db, session, user, member):
            fail(403, "forbidden", "无训练课管理权限")
        if version != session.roster_version:
            conflict()
    return session


def roster(db, session):
    # 同一条 SQL 读取版本和各项，避免旧名单带上新版本后覆盖别人的修改。
    p, o = SessionParticipant, CaptureOwnership
    rows = db.execute(
        select(TrainingSession.roster_version, p.athlete_id, p.lane, o.capture_id)
        .select_from(TrainingSession)
        .outerjoin(p)
        .outerjoin(
            o,
            and_(
                p.tenant_id == o.tenant_id,
                p.site_id == o.site_id,
                p.session_id == o.session_id,
                p.athlete_id == o.athlete_id,
            ),
        )
        .where(TrainingSession.id == session.id)
        .order_by(p.athlete_id, o.capture_id)
    )
    items = {}
    for version, aid, lane, capture in rows:
        if aid is not None:
            item = items.setdefault(
                aid, {"athlete_id": aid, "lane": lane, "capture_ids": []}
            )
            if capture:
                item["capture_ids"].append(capture)
    return Roster(version=version, items=list(items.values()))


def require_eligible(db, session, user, ids):
    if not ids:
        return
    criterion = AthleteProfile.athlete_id.in_(ids)
    lock_profiles(db, session.tenant_id, criterion)
    query = visible(db, session.tenant_id, user.id).where(
        criterion, AthleteProfile.active
    )
    if set(db.scalars(query.with_only_columns(AthleteProfile.athlete_id))) != ids:
        missing()


def finish(db, session, changed):
    if changed:
        session.roster_version += 1
    result = roster(db, session)
    commit(db)
    return result


@router.get(ROSTER, operation_id="listSessionParticipants")
def read(
    tenant_id: UUID,
    site_id: UUID,
    session_id: UUID,
    request: Request,
    user: Current,
    db: DB,
) -> Roster:
    return roster(db, authorize(request, db, user, tenant_id, site_id, session_id))


@router.put(ROSTER, operation_id="setSessionParticipants", responses=errors(403, 409))
def replace(
    tenant_id: UUID,
    site_id: UUID,
    session_id: UUID,
    payload: Replacement,
    request: Request,
    user: Current,
    db: DB,
) -> Roster:
    session = authorize(
        request, db, user, tenant_id, site_id, session_id, payload.expected_version
    )
    desired = {str(item.athlete_id): item.lane for item in payload.items}
    if len(desired) != len(payload.items):
        fail(422, "validation_error", "参与名单重复")
    keys = scope(session)
    current = {
        p.athlete_id: p
        for p in db.scalars(select(SessionParticipant).filter_by(**keys))
    }
    changed = {
        aid
        for aid, lane in desired.items()
        if aid not in current or current[aid].lane != lane
    }
    removed = current.keys() - desired.keys()
    require_eligible(db, session, user, changed)
    if removed and db.scalar(
        select(CaptureOwnership.capture_id)
        .filter_by(**keys)
        .where(CaptureOwnership.athlete_id.in_(removed))
    ):
        conflict()
    for aid in removed:
        db.delete(current[aid])
    for aid in changed:
        if aid in current:
            current[aid].lane = desired[aid]
        else:
            db.add(SessionParticipant(**keys, athlete_id=aid, lane=desired[aid]))
    return finish(db, session, bool(changed or removed))


@router.put(
    C + "/captures/{capture_id}/athlete",
    operation_id="setCaptureAthlete",
    responses=errors(403, 409),
)
def assign(
    tenant_id: UUID,
    site_id: UUID,
    session_id: UUID,
    capture_id: UUID,
    payload: Assignment,
    request: Request,
    user: Current,
    db: DB,
) -> Roster:
    session = authorize(
        request, db, user, tenant_id, site_id, session_id, payload.expected_version
    )
    keys = scope(session)
    aid = str(payload.athlete_id) if payload.athlete_id else None
    if aid:
        require_eligible(db, session, user, {aid})
        if not db.scalar(select(SessionParticipant).filter_by(**keys, athlete_id=aid)):
            missing()
    source = dict(**keys, capture_id=str(capture_id))
    event = db.scalar(
        select(SyncInbox.event_id).filter_by(
            **source, kind="capture.recorded", disposition="applied"
        )
    )
    if not event:
        missing()
    owner = db.scalar(select(CaptureOwnership).filter_by(**source).with_for_update())
    old = owner.athlete_id if owner else None
    if old == aid:
        return finish(db, session, False)
    history = db.scalar(
        select(CaptureOwnershipHistory.id)
        .filter_by(**source)
        .limit(1)
        .with_for_update()
    )
    if owner or history:
        if any(
            r.state == "published"
            for r in locked_reports(db, session.id, str(capture_id))
        ):
            fail(409, "report_published", "请先撤回该录像的全部已发布报告")
    if owner is None:
        db.add(CaptureOwnership(**source, event_id=event, athlete_id=aid))
    elif aid is None:
        db.delete(owner)
    else:
        owner.athlete_id = aid
    db.add(
        CaptureOwnershipHistory(
            **source,
            event_id=event,
            old_athlete_id=old,
            new_athlete_id=aid,
            actor_id=user.id,
            changed_at=server_now(request),
            roster_version=session.roster_version + 1,
        )
    )
    return finish(db, session, True)
