import type {
  AnalysisEvent,
  AnalysisRun,
  AnalysisTask,
  MediaSyncRequest,
  TaskError,
  TrainingSession,
} from '@/api/types';
import { buildVersionManifest } from './fixtures/reportFactory';
import { createPendingReport, templateForTask } from './fixtures/reportHelper';
import { getDb, type MockDb, type SimulationState } from './fixtures/db';
import {
  DEMO_CLIP_URL,
  ENGINE_TICK_MS,
  MEDIA_SYNC_FULFILL_MS,
  PROGRESS_PLAN,
} from './fixtures/simulation';
import { isTaskActive } from '@/lib/status';

type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never;
type EventPayload = DistributiveOmit<AnalysisEvent, 'sequence' | 'analysis_task_id' | 'occurred_at'>;

let timer: ReturnType<typeof setTimeout> | null = null;

function runtimeId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mock-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function appendEvent(
  db: MockDb,
  taskId: string,
  payload: EventPayload,
  occurredAt: string = new Date().toISOString(),
): void {
  const events = db.events.get(taskId) ?? [];
  const sequence = (events[events.length - 1]?.sequence ?? 0) + 1;
  const event = {
    ...payload,
    sequence,
    occurred_at: occurredAt,
    analysis_task_id: taskId,
  } as AnalysisEvent;
  events.push(event);
  db.events.set(taskId, events);
}

function manifestForRun(): AnalysisRun['version_manifest'] {
  return buildVersionManifest('engine');
}

function startRun(db: MockDb, task: AnalysisTask, sim: SimulationState, nowIso: string): void {
  const runId = sim.runId ?? runtimeId();
  sim.runId = runId;
  sim.runStartedAt = nowIso;
  appendEvent(db, task.analysis_task_id, { type: 'state_changed', state: 'running' }, nowIso);
  appendEvent(
    db,
    task.analysis_task_id,
    { type: 'run_started', analysis_run_id: runId, attempt: 1 },
    nowIso,
  );
  task.state = 'running';
  task.updated_at = nowIso;
  task.latest_run = {
    analysis_run_id: runId,
    attempt: 1,
    started_at: nowIso,
    version_manifest: manifestForRun(),
    state: 'running',
  };
}

function finishRun(db: MockDb, task: AnalysisTask, sim: SimulationState, nowIso: string): void {
  const succeeded = sim.outcome === 'succeeded';
  const finalState = succeeded ? 'succeeded' : 'failed';
  const error: TaskError | undefined = succeeded
    ? undefined
    : (sim.error ?? { code: 'engine_error', message: '分析程序运行异常', retryable: true });

  appendEvent(
    db,
    task.analysis_task_id,
    { type: 'run_finished', analysis_run_id: sim.runId ?? '', attempt: 1, state: finalState, error },
    nowIso,
  );
  appendEvent(
    db,
    task.analysis_task_id,
    { type: 'state_changed', state: succeeded ? 'succeeded' : 'failed' },
    nowIso,
  );

  const previousRun = task.latest_run;
  const run: AnalysisRun = {
    analysis_run_id: previousRun?.analysis_run_id ?? sim.runId ?? runtimeId(),
    attempt: previousRun?.attempt ?? 1,
    started_at: previousRun?.started_at ?? sim.runStartedAt ?? nowIso,
    finished_at: nowIso,
    version_manifest: previousRun?.version_manifest ?? manifestForRun(),
    state: succeeded ? 'succeeded' : 'failed',
    ...(error ? { error } : {}),
  };
  task.state = succeeded ? 'succeeded' : 'failed';
  task.updated_at = nowIso;
  task.latest_run = run;
  if (error) {
    task.error = error;
  } else {
    delete task.error;
  }

  if (succeeded) {
    const template = sim.template ?? templateForTask(task, Boolean(task.rerun_of_task_id));
    createPendingReport(db, task, run, template, nowIso);
  }
}

function finishCancelled(db: MockDb, task: AnalysisTask, sim: SimulationState, nowIso: string): void {
  // 合同约定：取消时先 run_finished(cancelled) 再 state_changed(cancelled)。
  // 如果任务还在 accepted/queued，先补上 running / run_started，保持事件序列完整。
  if (task.state === 'accepted') {
    appendEvent(db, task.analysis_task_id, { type: 'state_changed', state: 'queued' }, nowIso);
    task.state = 'queued';
  }
  if (task.state === 'queued') {
    startRun(db, task, sim, nowIso);
  }
  const error: TaskError = { code: 'cancelled', message: '任务已取消' };
  appendEvent(
    db,
    task.analysis_task_id,
    {
      type: 'run_finished',
      analysis_run_id: sim.runId ?? '',
      attempt: 1,
      state: 'cancelled',
      error,
    },
    nowIso,
  );
  appendEvent(db, task.analysis_task_id, { type: 'state_changed', state: 'cancelled' }, nowIso);

  const previousRun = task.latest_run;
  const run: AnalysisRun = {
    analysis_run_id: previousRun?.analysis_run_id ?? sim.runId ?? runtimeId(),
    attempt: previousRun?.attempt ?? 1,
    started_at: previousRun?.started_at ?? sim.runStartedAt ?? nowIso,
    finished_at: nowIso,
    version_manifest: previousRun?.version_manifest ?? manifestForRun(),
    state: 'cancelled',
    error,
  };
  task.state = 'cancelled';
  task.updated_at = nowIso;
  task.error = error;
  task.latest_run = run;
  db.reports.delete(task.analysis_task_id);
}

function advanceTask(db: MockDb, task: AnalysisTask, nowIso: string): void {
  let sim = db.sim.get(task.analysis_task_id);
  if (!sim) {
    sim = { progressStep: 0, outcome: 'succeeded', queuedTicks: 0, cancelTicks: 0 };
    db.sim.set(task.analysis_task_id, sim);
  }

  if (task.cancel_requested_at) {
    sim.cancelTicks += 1;
    finishCancelled(db, task, sim, nowIso);
    return;
  }

  if (task.state === 'accepted') {
    appendEvent(db, task.analysis_task_id, { type: 'state_changed', state: 'queued' }, nowIso);
    task.state = 'queued';
    task.updated_at = nowIso;
    return;
  }

  if (task.state === 'queued') {
    if (sim.queuedTicks > 0) {
      sim.queuedTicks -= 1;
      return;
    }
    startRun(db, task, sim, nowIso);
    return;
  }

  if (task.state === 'running') {
    if (sim.progressStep < PROGRESS_PLAN.length) {
      const step = PROGRESS_PLAN[sim.progressStep];
      appendEvent(
        db,
        task.analysis_task_id,
        { type: 'progress', progress: { stage: step.stage, fraction: step.fraction } },
        nowIso,
      );
      sim.progressStep += 1;
      task.updated_at = nowIso;
      return;
    }
    finishRun(db, task, sim, nowIso);
  }
}

function hasWork(db: MockDb): boolean {
  if (db.tasks.some((t) => isTaskActive(t.state))) return true;
  for (const training of db.trainingTasks.values()) {
    if (training.status === 'assigned') return true;
  }
  if (db.mediaSyncRequests.some((r) => r.status === 'requested')) return true;
  return false;
}

function tick(): void {
  timer = null;
  const db = getDb();
  const nowIso = new Date().toISOString();
  for (const task of [...db.tasks]) {
    if (isTaskActive(task.state)) advanceTask(db, task, nowIso);
  }
  for (const training of db.trainingTasks.values()) {
    if (training.status === 'assigned') training.status = 'running';
  }
  fulfillDueMediaSyncRequests(db);
  if (hasWork(db) && typeof window !== 'undefined') {
    timer = setTimeout(tick, ENGINE_TICK_MS);
  }
}

/** 幂等启动：有活跃任务或待调取原片时，每 1.2 秒推进一次。 */
export function ensureEngine(): void {
  if (typeof window === 'undefined') return;
  if (timer !== null) return;
  const db = getDb();
  if (!hasWork(db)) return;
  timer = setTimeout(tick, ENGINE_TICK_MS);
}

/**
 * 原片调取：created 后约 4.5 秒自动 fulfilled（下一次 5 秒轮询即可拿到结果）。
 * 若已有云端 ready 资产则直接复用；否则生成一条来源为 edge 的新资产。
 */
export function fulfillDueMediaSyncRequests(db: MockDb): void {
  const now = Date.now();
  const nowIso = new Date(now).toISOString();
  for (const request of db.mediaSyncRequests) {
    if (request.status !== 'requested') continue;
    if (Date.parse(request.expires_at) <= now) {
      request.status = 'expired';
      request.terminal_at = nowIso;
      continue;
    }
    if (now - Date.parse(request.created_at) < MEDIA_SYNC_FULFILL_MS) continue;
    let assetId = db.videoAssets.find(
      (a) =>
        a.session_id === request.session_id &&
        a.source_capture_id === request.capture_id &&
        a.status === 'ready',
    )?.id;
    if (!assetId) {
      const session = db.sessions.find((s) => s.id === request.session_id);
      const training = db.trainingTasks.get(request.session_id);
      const capture = training?.captures.find((c) => c.capture_id === request.capture_id);
      if (!session) {
        request.status = 'expired';
        request.terminal_at = nowIso;
        continue;
      }
      assetId = runtimeId();
      const capturedAt = capture?.captured_at_utc ?? null;
      db.videoAssets.push({
        id: assetId,
        session_id: request.session_id,
        origin: 'edge',
        status: 'ready',
        failure_reason: null,
        source_edge_node_id: request.target_edge_node_id,
        source_device_id: request.target_device_id,
        source_capture_id: request.capture_id,
        capture_started_at_utc: capturedAt,
        capture_ended_at_utc: capturedAt
          ? new Date(Date.parse(capturedAt) + 72_000).toISOString()
          : null,
        media_type: 'video/mp4',
        size_bytes: 246_000_000,
        created_at: nowIso,
        updated_at: nowIso,
      });
      db.assetSession.set(assetId, request.session_id);
      db.assetPlayback.set(assetId, DEMO_CLIP_URL);
    }
    request.asset_id = assetId;
    request.status = 'fulfilled';
    request.terminal_at = nowIso;
  }
}

/** 给 handler 用：按当前用户角色检查训练课是否可访问。 */
export function findSessionOrThrow(
  db: MockDb,
  tenantId: string,
  siteId: string,
  sessionId: string,
): TrainingSession {
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.tenant_id === tenantId && s.site_id === siteId,
  );
  if (!session) throw new Error('SESSION_NOT_FOUND');
  return session;
}

/** 供测试/调试：立刻推进一个 tick（不依赖定时器）。 */
export function runEngineTickNow(): void {
  if (timer !== null) {
    clearTimeout(timer);
    timer = null;
  }
  tick();
}

export type { MediaSyncRequest };
