"""调用方已持有课锁。按任务、报告主键排序，避免跨报告反向等待。"""

from sqlalchemy import select
from .analysis_tables import reports, runs, tasks


def locked_reports(db, session_id, capture_id, task_id=None):
    # session_id 为全局主键，调用者已经锁定并核对机构、场馆。
    q = (
        select(
            reports.c.run_id,
            reports.c.state,
            reports.c.data["provenance"]["kind"].as_string().label("kind"),
        )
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
