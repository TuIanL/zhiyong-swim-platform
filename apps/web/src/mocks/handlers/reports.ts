import { ApiError } from '@/api/client';
import type { AnalysisTask, ReportData } from '@/api/types';
import { getDb, type MockDb } from '../fixtures/db';
import {
  clone,
  COACH_ROLES,
  conflict,
  delay,
  notFound,
  nowIso,
  requireSite,
  type SiteContext,
} from './handlerUtils';

function findTask(ctx: SiteContext, db: MockDb, taskId: string): AnalysisTask {
  const task = db.tasks.find((t) => t.analysis_task_id === taskId);
  if (!task) throw notFound();
  const session = db.sessions.find((s) => s.id === task.session_id);
  if (!session || session.site_id !== ctx.site.id || session.tenant_id !== ctx.site.tenant_id) {
    throw notFound();
  }
  return task;
}

function reportNotAvailable(): ApiError {
  return new ApiError(404, 'result_not_available', '报告尚未生成，请等待分析任务成功完成');
}

/** [MOCK:WEB-M04 / WEB-M05] GET .../analysis-tasks/{task_id}/report */
export async function getAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(ctx, db, taskId);
  if (task.state !== 'succeeded') throw reportNotAvailable();
  const report = db.reports.get(task.analysis_task_id);
  if (!report) throw reportNotAvailable();
  return clone(report);
}

/** [MOCK:WEB-M04] POST .../analysis-tasks/{task_id}/report/publish */
export async function publishAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(ctx, db, taskId);
  if (task.state !== 'succeeded') throw reportNotAvailable();
  const report = db.reports.get(task.analysis_task_id);
  if (!report) throw reportNotAvailable();
  if (report.provenance.kind === 'mock') {
    throw conflict(
      'mock_report_not_publishable',
      '演示占位报告（provenance.kind = mock）不能发布，请等待真实分析结果替换',
    );
  }
  if (report.publication.state === 'published') {
    throw conflict('already_published', '报告已发布，无需重复操作');
  }
  report.publication = {
    state: 'published',
    reviewed_by_display_name: ctx.user.display_name,
    reviewed_at: nowIso(),
    withdrawn_at: null,
  };
  return clone(report);
}

/** [MOCK:WEB-M04] POST .../analysis-tasks/{task_id}/report/withdraw */
export async function withdrawAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(ctx, db, taskId);
  if (task.state !== 'succeeded') throw reportNotAvailable();
  const report = db.reports.get(task.analysis_task_id);
  if (!report) throw reportNotAvailable();
  if (report.publication.state !== 'published') {
    throw conflict('not_published', '只有已发布的报告可以撤回');
  }
  report.publication = {
    ...report.publication,
    state: 'withdrawn',
    withdrawn_at: nowIso(),
  };
  return clone(report);
}
