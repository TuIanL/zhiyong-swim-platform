"""成员生命周期与档案写入共享的锁顺序和历史记录。"""

from sqlalchemy import select, update

from .models import (
    AthleteBindingHistory,
    AthleteProfile,
    CoachAthleteRelation,
    TenantMembership,
    User,
)


def lock_members(db, tenant_id, user_ids):
    """课内写先锁课，再按账号（共享）→ 成员 → 档案 → 归属及历史加锁。

    PostgreSQL 先按 ID 锁住相关账号，避免持有成员锁时因外键检查
    等待媒体校验已锁定的账号。非课内写跳过课锁。
    """
    query = (
        select(TenantMembership)
        .where(
            TenantMembership.tenant_id == tenant_id,
            TenantMembership.user_id.in_(user_ids),
        )
        .order_by(TenantMembership.user_id)
    )
    if db.bind.dialect.name == "sqlite":
        db.execute(
            update(TenantMembership)
            .where(
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.user_id.in_(user_ids),
            )
            .values(role=TenantMembership.role)
        )
    else:
        db.scalars(
            select(User.id)
            .where(User.id.in_(user_ids))
            .order_by(User.id)
            .with_for_update(read=True, key_share=True)
        ).all()
        db.scalars(query.with_for_update()).all()
    db.expire_all()


def lock_profiles(db, tenant_id, criterion):
    return db.scalars(
        select(AthleteProfile)
        .where(AthleteProfile.tenant_id == tenant_id, criterion)
        .order_by(AthleteProfile.athlete_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def bind_account(db, profile, user_id, actor, now):
    if profile.user_id == user_id:
        return
    db.add(
        AthleteBindingHistory(
            tenant_id=profile.tenant_id,
            athlete_id=profile.athlete_id,
            old_user_id=profile.user_id,
            new_user_id=user_id,
            actor_id=actor,
            changed_at=now,
        )
    )
    profile.user_id = user_id


def active_links(tenant_id):
    return select(CoachAthleteRelation).filter_by(tenant_id=tenant_id, ended_at=None)


def end_links(db, links, actor, now):
    for link in db.scalars(links):
        link.ended_by, link.ended_at = actor, now


def detach_member(db, member, actor, request):
    """在删除成员或改变角色前结束授权。历史仅引用稳定的账号和档案。"""
    from .edge_registry import server_now

    now = server_now(request)
    tenant_id, target = member.tenant_id, member.user_id
    if member.role == "coach":
        links = active_links(tenant_id).filter_by(coach_user_id=target)
        lock_profiles(
            db,
            tenant_id,
            AthleteProfile.athlete_id.in_(
                links.with_only_columns(CoachAthleteRelation.athlete_id)
            ),
        )
        end_links(db, links, actor, now)
    elif member.role == "athlete":
        for profile in lock_profiles(db, tenant_id, AthleteProfile.user_id == target):
            bind_account(db, profile, None, actor, now)
    db.flush()
