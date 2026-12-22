import type { AnalysisRun, AnalysisTask, ReportData } from '@/api/types';
import type { MockDb } from './db';
import { buildReport, demoValues, type ReportTemplate } from './reportFactory';

export const templateForTask = (task: AnalysisTask, isRerun: boolean): ReportTemplate => (isRerun || task.rerun_of_task_id ? 'rerun_good' : 'normal');

/** 由任务派生报告（WEB-M04 / WEB-M05）。学员只认登记过的采集对应关系。 */
export function createReport(db: MockDb, task: AnalysisTask, run: AnalysisRun, template: ReportTemplate, generatedAt: string, publication: ReportData['publication'], provenance: ReportData['provenance'] = { kind: 'engine' }): ReportData | null {
  const session = db.sessions.find((s) => s.id === task.session_id);
  const site = db.sites.find((s) => s.id === session?.site_id);
  if (!session || !site) return null;
  const who = db.participants.find((p) => p.session_id === session.id && p.capture_id === task.capture_id)?.athlete_user_id;
  const athlete = db.athletes.findIndex((a) => a.user_id === who);
  const when = (s: { started_at: string | null; created_at: string }) => Date.parse(s.started_at ?? s.created_at);
  const later = db.sessions.filter((s) => s.site_id === site.id && s.status === 'completed' && when(s) > when(session)).length;
  const report = buildReport({
    task, run, session, site, template, generatedAt, publication, provenance,
    athleteName: db.athletes[athlete]?.display_name ?? null, values: demoValues(Math.max(athlete, 0), later),
  });
  db.reports.set(task.analysis_task_id, report);
  return report;
}
export const createPendingReport = (db: MockDb, task: AnalysisTask, run: AnalysisRun, template: ReportTemplate, generatedAt: string) =>
  createReport(db, task, run, template, generatedAt, { state: 'pending_review' });
