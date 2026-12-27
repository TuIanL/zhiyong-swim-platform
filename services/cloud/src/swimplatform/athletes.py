"""机构档案与显式场馆成员。只按当前关系投影教练可见档案。"""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import and_, or_, select

from .api import DB, Current, commit, fail, identity, manager, membership, site_access
from .athlete_lifecycle import (
    active_links,
    bind_account,
    end_links,
    lock_members,
    lock_profiles,
)
from .edge_registry import server_now
from .media_access import (
    _encode,
    build_page,
    decode_cursor,
    is_coach,
    is_manager,
    page_limit,
)
from .models import (
    AthleteProfile,
    CoachAthleteRelation,
    SiteMembership,
    TenantMembership,
    User,
)
from .schemas import MemberRead


class SafeRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def sanitized(request: Request):
            try:
                return await handle(request)
            except RequestValidationError:
                # 默认 422 含 input、字段路径和异常上下文，不能原样返回。
                fail(422, "validation_error", "请求格式无效")

        return sanitized


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorDetail(Closed):
    code: str
    message: str


class AthleteError(Closed):
    detail: ErrorDetail


def errors(*extra):
    return {code: {"model": AthleteError} for code in (401, 404, 422, *extra)}


router = APIRouter(prefix="/api/v1", route_class=SafeRoute, responses=errors())
T = "/tenants/{tenant_id}"
A = T + "/athletes"
P = A + "/{athlete_id}"
S = T + "/sites/{site_id}"
LINK = P + "/coaches/{coach_user_id}"


def missing():
    fail(404, "not_found", "资源不存在或不可见")


def conflict():
    fail(409, "state_conflict", "资源状态或版本冲突")


Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class ProfileFields(Closed):
    gender: Literal["male", "female"] | None = None
    birth_year: int | None = Field(default=None, strict=True, ge=1900)
    level: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("birth_year")
    @classmethod
    def year(cls, v):
        if v is not None and v > datetime.now(UTC).year:
            raise ValueError("年份无效")
        return v

    @field_validator("*")
    @classmethod
    def clean(cls, v):
        if isinstance(v, str):
            if "\x00" in v:
                raise ValueError("文本无效")
            v.encode("utf-8")
        return v


class CreateProfile(ProfileFields):
    display_name: Name


class EditProfile(ProfileFields):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})
    # 允许省略，显式 null 不能清除必填的显示名。
    display_name: Name = Field(default_factory=lambda: None)


class Account(Closed):
    user_id: UUID | None


class Coach(Closed):
    user_id: UUID
    display_name: str


class Profile(CreateProfile):
    athlete_id: UUID
    user_id: UUID | None
    active: bool
    coaches: list[Coach]


class Profiles(Closed):
    items: list[Profile]
    next_cursor: str | None


class ExplicitMembers(Closed):
    items: list[MemberRead]
    next_cursor: str | None
    managers_have_implicit_access: Literal[True]


def recheck(request, db, tenant, user_id, *targets):
    lock_members(db, tenant, [user_id, *targets])
    user = identity(request, db, request.state.credentials)
    return membership(db, tenant, user.id)


def visible(db, tenant, actor):
    member = membership(db, tenant, actor)
    query = select(AthleteProfile).filter_by(tenant_id=tenant)
    if is_manager(member):
        return query
    if not is_coach(member):
        missing()
    links = active_links(tenant).filter_by(coach_user_id=actor)
    return query.where(
        AthleteProfile.active,
        AthleteProfile.athlete_id.in_(
            links.with_only_columns(CoachAthleteRelation.athlete_id)
        ),
    )


def profile_views(db, tenant, rows):
    coaches = {p.athlete_id: [] for p in rows}
    if coaches:
        r = CoachAthleteRelation
        query = (
            select(r.athlete_id, User.id, User.display_name)
            .join(User, User.id == r.coach_user_id)
            .join(
                TenantMembership,
                and_(
                    TenantMembership.tenant_id == r.tenant_id,
                    TenantMembership.user_id == r.coach_user_id,
                ),
            )
            .where(
                r.tenant_id == tenant,
                r.athlete_id.in_(coaches),
                r.ended_at.is_(None),
                TenantMembership.role == "coach",
                User.is_active,
            )
            .order_by(User.id)
        )
        for aid, uid, name in db.execute(query):
            coaches[aid].append(Coach(user_id=uid, display_name=name))
    return [
        Profile(
            **{
                key: getattr(row, key)
                for key in Profile.model_fields
                if key != "coaches"
            },
            coaches=coaches[row.athlete_id],
        )
        for row in rows
    ]


def page(db, query, kind, tenant, site, actor, limit, cursor, created, ident, keys):
    size = page_limit(limit)
    filters = {"actor": actor}
    if cursor:
        try:
            at, last = decode_cursor(
                cursor, kind=kind, tenant_id=tenant, site_id=site, filters=filters
            )
            UUID(last)
            if at.tzinfo:
                at = at.astimezone(UTC)
        except (AttributeError, TypeError, ValueError, OverflowError):
            fail(422, "invalid_cursor", "游标无效")
        query = query.where(or_(created < at, and_(created == at, ident < last)))
    rows = db.execute(
        query.order_by(created.desc(), ident.desc()).limit(size + 1)
    ).all()
    return build_page(
        rows, size, lambda row: _encode(kind, tenant, site, filters, *keys(row))
    )


@router.get(A, operation_id="listAthletes")
def list_athletes(
    tenant_id: UUID,
    user: Current,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> Profiles:
    tid = str(tenant_id)
    result = page(
        db,
        visible(db, tid, user.id),
        "athletes",
        tid,
        "",
        user.id,
        limit,
        cursor,
        AthleteProfile.created_at,
        AthleteProfile.athlete_id,
        lambda row: (row[0].created_at, row[0].athlete_id),
    )
    return Profiles(
        items=profile_views(db, tid, [row[0] for row in result["items"]]),
        next_cursor=result["next_cursor"],
    )


@router.get(S + "/members", operation_id="listSiteMembers", responses=errors(403))
def list_site_members(
    tenant_id: UUID,
    site_id: UUID,
    user: Current,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> ExplicitMembers:
    site_access(db, tenant_id, site_id, user)
    manager(db, tenant_id, user.id)
    tid, sid = str(tenant_id), str(site_id)
    query = (
        select(User, TenantMembership.role)
        .join(TenantMembership, User.id == TenantMembership.user_id)
        .join(
            SiteMembership,
            and_(
                SiteMembership.tenant_id == TenantMembership.tenant_id,
                SiteMembership.user_id == User.id,
            ),
        )
        .where(SiteMembership.tenant_id == tid, SiteMembership.site_id == sid)
    )
    result = page(
        db,
        query,
        "site_members",
        tid,
        sid,
        user.id,
        limit,
        cursor,
        User.created_at,
        User.id,
        lambda row: (row[0].created_at, row[0].id),
    )
    return ExplicitMembers(
        managers_have_implicit_access=True,
        items=[
            MemberRead(user_id=u.id, display_name=u.display_name, role=role)
            for u, role in result["items"]
        ],
        next_cursor=result["next_cursor"],
    )


@router.post(A, status_code=201, operation_id="createAthlete", responses=errors(403))
def create(
    tenant_id: UUID, payload: CreateProfile, request: Request, user: Current, db: DB
) -> Profile:
    tid = str(tenant_id)
    if recheck(request, db, tid, user.id).role == "athlete":
        missing()
    manager(db, tid, user.id)
    p = AthleteProfile(
        tenant_id=tid, created_at=server_now(request), **payload.model_dump()
    )
    db.add(p)
    commit(db)
    return profile_views(db, tid, [p])[0]


@router.get(P, operation_id="getAthlete")
def detail(tenant_id: UUID, athlete_id: UUID, user: Current, db: DB) -> Profile:
    tid = str(tenant_id)
    p = db.scalar(visible(db, tid, user.id).filter_by(athlete_id=str(athlete_id)))
    if p is None:
        missing()
    return profile_views(db, tid, [p])[0]


def editable(request, db, tenant, aid, user, *targets, management=True):
    tid = str(tenant)
    member = recheck(request, db, tid, user.id, *targets)
    lock_profiles(db, tid, AthleteProfile.athlete_id == str(aid))
    p = db.scalar(visible(db, tid, user.id).filter_by(athlete_id=str(aid)))
    if not p:
        missing()
    if management:
        manager(db, tid, user.id)
    return p, member


@router.patch(P, operation_id="updateAthlete", responses=errors(403, 409))
def edit(
    tenant_id: UUID,
    athlete_id: UUID,
    payload: EditProfile,
    request: Request,
    user: Current,
    db: DB,
) -> Profile:
    p, member = editable(request, db, tenant_id, athlete_id, user, management=False)
    if not p.active:
        conflict()
    fields = payload.model_dump(exclude_unset=True)
    if is_coach(member) and fields.keys() - {"level", "note"}:
        fail(403, "forbidden", "无字段修改权限")
    if not fields:
        fail(422, "validation_error", "档案字段无效")
    for key, value in fields.items():
        setattr(p, key, value)
    view = profile_views(db, p.tenant_id, [p])[0]
    commit(db)
    return view


@router.post(
    P + "/deactivate",
    status_code=204,
    operation_id="deactivateAthlete",
    responses=errors(403),
)
def deactivate(
    tenant_id: UUID, athlete_id: UUID, request: Request, user: Current, db: DB
):
    p, _ = editable(request, db, tenant_id, athlete_id, user)
    if p.active:
        now = server_now(request)
        bind_account(db, p, None, user.id, now)
        end_links(
            db,
            active_links(p.tenant_id).filter_by(athlete_id=p.athlete_id),
            user.id,
            now,
        )
        p.active = False
    commit(db)
    return Response(status_code=204)


@router.post(
    P + "/activate",
    status_code=204,
    operation_id="activateAthlete",
    responses=errors(403),
)
def activate(
    tenant_id: UUID, athlete_id: UUID, request: Request, user: Current, db: DB
):
    p, _ = editable(request, db, tenant_id, athlete_id, user)
    p.active = True
    commit(db)
    return Response(status_code=204)


def require_target(db, tid, uid, role):
    target = membership(db, tid, uid)
    if target.role != role or not db.get(User, uid).is_active:
        missing()


@router.put(
    P + "/account",
    status_code=204,
    operation_id="setAthleteAccount",
    responses=errors(403, 409),
)
def account(
    tenant_id: UUID,
    athlete_id: UUID,
    payload: Account,
    request: Request,
    user: Current,
    db: DB,
):
    uid = str(payload.user_id) if payload.user_id else None
    p, _ = editable(request, db, tenant_id, athlete_id, user, *([uid] if uid else []))
    if uid:
        if not p.active:
            conflict()
        require_target(db, p.tenant_id, uid, "athlete")
    bind_account(db, p, uid, user.id, server_now(request))
    commit(db)
    return Response(status_code=204)


@router.put(
    LINK, status_code=204, operation_id="linkCoachAthlete", responses=errors(403, 409)
)
def link(
    tenant_id: UUID,
    athlete_id: UUID,
    coach_user_id: UUID,
    request: Request,
    user: Current,
    db: DB,
):
    uid = str(coach_user_id)
    p, _ = editable(request, db, tenant_id, athlete_id, user, uid)
    if not p.active:
        conflict()
    require_target(db, p.tenant_id, uid, "coach")
    if not db.scalar(
        active_links(p.tenant_id).filter_by(athlete_id=p.athlete_id, coach_user_id=uid)
    ):
        db.add(
            CoachAthleteRelation(
                tenant_id=p.tenant_id,
                athlete_id=p.athlete_id,
                coach_user_id=uid,
                started_at=server_now(request),
                started_by=user.id,
            )
        )
    commit(db)
    return Response(status_code=204)


@router.delete(
    LINK, status_code=204, operation_id="unlinkCoachAthlete", responses=errors(403)
)
def unlink(
    tenant_id: UUID,
    athlete_id: UUID,
    coach_user_id: UUID,
    request: Request,
    user: Current,
    db: DB,
):
    uid = str(coach_user_id)
    p, _ = editable(request, db, tenant_id, athlete_id, user, uid)
    end_links(
        db,
        active_links(p.tenant_id).filter_by(athlete_id=p.athlete_id, coach_user_id=uid),
        user.id,
        server_now(request),
    )
    commit(db)
    return Response(status_code=204)
