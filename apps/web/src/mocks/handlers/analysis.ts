import { ApiError, type FieldErrors } from '@/api/client';
import type {
  AnalysisEvent,
  AnalysisTask,
  EventPage,
  Page,
  ReportData,
} from '@/api/types';
import { getDb, type MockDb } from '../fixtures/db';
import { templateForTask } from '../fixtures/reportHelper';
import { ensureEngine } from '../engine';
import { isTaskActive } from '@/lib/status';
import {
  clone,
  COACH_ROLES,
  conflict,
  delay,
  notFound,
  nowIso,
  paginate,
  requireSite,
  runtimeId,
  unprocessable,
  type SiteContext,
} from './handlerUtils';

export interface CreateAnalysisInput {
  capture_id: string;
  rerun_of_task_id?: string;
}

function findTask(db: MockDb, ctx: SiteContext, taskId: string): AnalysisTask {
  const task = db.tasks.find((t) => t.analysis_task_id === taskId);
  if (!task) throw notFound();
  const session = db.sessions.find((s) => s.id === task.session_id);
  if (!session || session.site_id !== ctx.site.id || session.tenant_id !== ctx.site.tenant_id) {
    throw notFound();
  }
  return task;
}

function validationError(fields: FieldErrors): ApiError {
  return new ApiError(422, 'validation_error', '请检查填写内容', fields);
}

export async function createAnalysisTask(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: CreateAnalysisInput,
  idempotencyKey: string,
): Promise<AnalysisTask> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  if (!idempotencyKey.trim()) {
    throw unprocessable('idempotency_key_required', '缺少 Idempotency-Key，无法创建分析任务');
  }
  const cacheKey = `analysis-create:${tenantId}:${siteId}:${idempotencyKey}`;
  const cached = db.idempotency.get(cacheKey);
  if (cached) return clone(cached as AnalysisTask);

  const session = db.sessions.find(
    (s) => s.id === sessionId && s.site_id === ctx.site.id && s.tenant_id === tenantId,
  );
  if (!session) throw notFound();

  const fields: FieldErrors = {};
  if (!input.capture_id) fields.capture_id = '缺少采集 ID';
  if (Object.keys(fields).length > 0) throw validationError(fields);

  if (session.status !== 'completed') {
    throw conflict('state_conflict', '训练课完成后才能开始分析');
  }
  const training = db.trainingTasks.get(session.id);
  const capture = training?.captures.find((c) => c.capture_id === input.capture_id);
  if (!training || !capture) throw notFound();

  let rerunTarget: AnalysisTask | null = null;
  if (input.rerun_of_task_id) {
    rerunTarget = db.tasks.find((t) => t.analysis_task_id === input.rerun_of_task_id) ?? null;
    if (!rerunTarget || rerunTarget.session_id !== session.id) throw notFound();
    if (isTaskActive(rerunTarget.state)) {
      throw conflict('rerun_target_active', '被重跑的任务尚未结束，请等待其完成后再重新分析');
    }
  }

  const captureTasks = db.tasks.filter(
    (t) => t.session_id === session.id && t.capture_id === input.capture_id,
  );
  if (!rerunTarget) {
    const active = captureTasks.find((t) => isTaskActive(t.state));
    if (active) {
      throw conflict('analysis_in_progress', '该采集已有进行中的分析任务，请等待其完成');
    }
    const succeeded = captureTasks.find((t) => t.state === 'succeeded');
    if (succeeded) {
      throw conflict('already_analyzed', '该采集已有分析结果，可直接查看报告');
    }
    const readyAsset = db.videoAssets.find(
      (a) =>
        a.session_id === session.id &&
        a.source_capture_id === input.capture_id &&
        a.status === 'ready',
    );
    if (!readyAsset) {
      throw unprocessable(
        'input_unavailable',
        '场馆主机尚未上报这段录像，请稍后再试',
      );
    }
  }

  const now = nowIso();
  const queuedAt = new Date(Date.now() + 1).toISOString();
  const taskId = runtimeId();
  const task: AnalysisTask = {
    contract: 'analysis-gateway',
    contract_version: 1,
    analysis_task_id: taskId,
    input: {
      input_id: input.capture_id,
      input_revision: (rerunTarget?.input.input_revision ?? captureTasks.length) + 1,
    },
    analysis_profile: { profile_id: 'freestyle.basic', profile_version: 1 },
    created_at: now,
    updated_at: now,
    state: 'queued',
    session_id: session.id,
    capture_id: input.capture_id,
    rerun_of_task_id: input.rerun_of_task_id ?? null,
    cancel_requested_at: null,
  };

  const events: AnalysisEvent[] = [
    {
      sequence: 1,
      occurred_at: now,
      analysis_task_id: taskId,
      type: 'state_changed',
      state: 'accepted',
    },
    {
      sequence: 2,
      occurred_at: queuedAt,
      analysis_task_id: taskId,
      type: 'state_changed',
      state: 'queued',
    },
  ];

  db.tasks.push(task);
  db.events.set(taskId, events);
  db.sim.set(taskId, {
    progressStep: 0,
    outcome: 'succeeded',
    queuedTicks: 0,
    cancelTicks: 0,
    template: rerunTarget ? 'rerun_good' : templateForTask(task, false),
  });
  db.idempotency.set(cacheKey, clone(task));
  ensureEngine();
  return clone(task);
}

export async function listSessionAnalysisTasks(
  tenantId: string,
  siteId: string,
  sessionId: string,
  params: { capture_id?: string; cursor?: string | null; limit?: number } = {},
): Promise<Page<AnalysisTask>> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.site_id === ctx.site.id && s.tenant_id === tenantId,
  );
  if (!session) throw notFound();
  const list = db.tasks
    .filter((t) => t.session_id === session.id)
    .filter((t) => (params.capture_id ? t.capture_id === params.capture_id : true))
    .sort((a, b) => {
      const diff = Date.parse(b.created_at) - Date.parse(a.created_at);
      return diff !== 0 ? diff : a.analysis_task_id.localeCompare(b.analysis_task_id);
    });
  // 任务列表是教练查看进度的入口：按需启动/续跑事件引擎（无活跃任务时为空操作）。
  ensureEngine();
  return clone(paginate(list, params.limit ?? 20, params.cursor));
}

export async function getAnalysisTask(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<AnalysisTask> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(db, ctx, taskId);
  // 任务状态是事件流的投影：若事件已推进到终态但缓存字段滞后，按事件修正。
  const events = db.events.get(task.analysis_task_id) ?? [];
  const lastState = [...events].reverse().find((e) => e.type === 'state_changed');
  if (lastState && lastState.type === 'state_changed' && lastState.state !== task.state) {
    task.state = lastState.state;
  }
  ensureEngine();
  return clone(task);
}

export async function listAnalysisTaskEvents(
  tenantId: string,
  siteId: string,
  taskId: string,
  afterSequence = 0,
): Promise<EventPage> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(db, ctx, taskId);
  const after = Number.isFinite(afterSequence) ? Math.max(0, Math.floor(afterSequence)) : 0;
  const events = db.events.get(task.analysis_task_id) ?? [];
  const items = events.filter((e) => e.sequence > after);
  ensureEngine();
  return clone({
    items,
    next_after_sequence: items.length > 0 ? items[items.length - 1].sequence : after,
  });
}

export async function requestAnalysisTaskCancellation(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<AnalysisTask> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(db, ctx, taskId);
  if (task.state === 'succeeded' || task.state === 'failed' || task.state === 'cancelled') {
    throw conflict('task_terminal', '任务已结束，无法取消');
  }
  if (!task.cancel_requested_at) {
    task.cancel_requested_at = nowIso();
    task.updated_at = task.cancel_requested_at;
  }
  ensureEngine();
  return clone(task);
}

export async function getAnalysisResult(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const task = findTask(db, ctx, taskId);
  if (task.state !== 'succeeded') {
    throw new ApiError(404, 'result_not_available', '分析结果尚未生成');
  }
  const report = db.reports.get(task.analysis_task_id);
  if (!report) throw new ApiError(404, 'result_not_available', '分析结果尚未生成');
  return clone(report);
}
