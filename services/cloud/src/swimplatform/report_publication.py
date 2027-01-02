"""课锁串行化归属修改和复核，动作仅追加。"""

from uuid import UUID
from fastapi import Request
from sqlalchemy import select, func
from .analysis_tables import actions, reports, runs, tasks
from .analysis_tasks import binding, obj, check, reject, timestamp, EMPTY
from .api import Current, DB, commit
from .report_reads import lookup, render, router, PATH, REPORT

PUBLISH = obj(expected_version={"type": "integer", "minimum": 0})


def locked_reports(db, session_id, capture_id, task_id=None):
    # session_id 为全局主键，调用者已经锁定并核对机构、场馆。
    q = (
        select(reports)
        .select_from(tasks)
        .join(runs, runs.c.task_id == tasks.c.id)
        .join(reports, reports.c.run_id == runs.c.id)
        .where(tasks.c.session_id == session_id, tasks.c.capture_id == capture_id)
        .order_by(tasks.c.id, reports.c.run_id)
        .with_for_update(of=[tasks, reports])
    )
    if task_id:
        q = q.where(tasks.c.id == task_id)
    return db.execute(q).all()


def transition(request, db, user, tenant, site, tid, publish):
    row, session = lookup(request, db, user, tenant, site, tid, write=True)
    found = locked_reports(db, session.id, row["capture_id"], row["id"])
    if not found:
        reject(404, "result_not_available")
    report = found[0]
    if report.data["provenance"]["kind"] == "mock":
        reject(422, "mock_result_rejected")
    payload = check(PUBLISH if publish else EMPTY, request.state.payload)
    if publish and payload["expected_version"] != session.roster_version:
        reject(409, "state_conflict")
    if not publish and report.state == "pending_review":
        reject(409, "invalid_state_transition")
    state = "published" if publish else "withdrawn"
    if report.state != state:
        now = timestamp(request)
        values = (
            dict(
                reviewed_by=user.id,
                reviewed_at=now,
                withdrawn_by=None,
                withdrawn_at=None,
            )
            if publish
            else dict(withdrawn_by=user.id, withdrawn_at=now)
        )
        db.execute(
            reports.update()
            .where(reports.c.run_id == report.run_id)
            .values(state=state, **values)
        )
        last = db.scalar(
            select(func.max(actions.c.sequence)).filter_by(run_id=report.run_id)
        )
        db.execute(
            actions.insert().values(
                run_id=report.run_id,
                sequence=(last or 0) + 1,
                action="publish" if publish else "withdraw",
                actor_id=user.id,
                acted_at=now,
                roster_version=session.roster_version,
            )
        )
    response = render(db, user, row, session)
    commit(db)
    return response


@router.post(
    PATH + "/report/publish", **binding("publishAnalysisReport", PUBLISH, REPORT)
)
def publish(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
):
    return transition(request, db, user, tenant_id, site_id, analysis_task_id, True)


@router.post(
    PATH + "/report/withdraw", **binding("withdrawAnalysisReport", EMPTY, REPORT)
)
def withdraw(
    tenant_id: UUID,
    site_id: UUID,
    analysis_task_id: UUID,
    request: Request,
    db: DB,
    user: Current,
):
    return transition(request, db, user, tenant_id, site_id, analysis_task_id, False)
