import type {
  AnalysisEvent,
  AnalysisRun,
  AnalysisTask,
  TaskError,
  TaskState,
} from '@/api/types';
import { isTaskTerminal } from '@/lib/status';

/** 运行快照：来自事件流的事件不携带 version_manifest，因此只保留运行的关键字段。 */
export interface TaskRunSnapshot {
  analysis_run_id: string;
  attempt: number;
  started_at?: string;
  finished_at?: string;
  state: 'running' | 'succeeded' | 'failed' | 'cancelled';
  error?: TaskError;
}

export interface TaskProgress {
  stage: string;
  fraction: number;
}

export interface TaskLiveState {
  state: TaskState;
  latestRun: TaskRunSnapshot | null;
  progress: TaskProgress | null;
  error: TaskError | null;
  /** 已处理的最大事件 sequence（水位） */
  lastSequence: number;
}

export function runSnapshotFromRun(run: AnalysisRun | undefined): TaskRunSnapshot | null {
  if (!run) return null;
  return {
    analysis_run_id: run.analysis_run_id,
    attempt: run.attempt,
    started_at: run.started_at,
    ...(run.finished_at ? { finished_at: run.finished_at } : {}),
    state: run.state,
    ...(run.error ? { error: run.error } : {}),
  };
}

/** 用任务详情初始化 reducer 状态（之后完全由事件流推进）。 */
export function initialTaskLiveState(
  task: Pick<AnalysisTask, 'state' | 'latest_run' | 'error'>,
): TaskLiveState {
  return {
    state: task.state,
    latestRun: runSnapshotFromRun(task.latest_run),
    progress: null,
    error: task.error ?? null,
    lastSequence: 0,
  };
}

/**
 * 纯函数：把增量事件折叠进任务状态。
 *
 * 事件规则（后端契约）：
 * - sequence 从 1 开始连续无缺口
 * - 开始时先 state_changed(running) 再 run_started
 * - 成功时先 run_finished(succeeded) 再 state_changed(succeeded)
 * - 失败/取消时先 run_finished(failed|cancelled) 再 state_changed(failed|cancelled)
 *
 * 幂等：sequence <= prev.lastSequence 的事件会被忽略，可安全重放。
 */
export function reduceTaskEvents(
  prev: TaskLiveState,
  events: readonly AnalysisEvent[],
): TaskLiveState {
  let next: TaskLiveState = { ...prev };
  for (const event of events) {
    if (event.sequence <= next.lastSequence) continue;
    next = { ...next, lastSequence: event.sequence };

    switch (event.type) {
      case 'state_changed': {
        const state = event.state;
        next = {
          ...next,
          state,
          error: state === 'succeeded' ? null : next.error,
        };
        break;
      }
      case 'progress': {
        next = {
          ...next,
          progress: { stage: event.progress.stage, fraction: event.progress.fraction },
        };
        break;
      }
      case 'run_started': {
        next = {
          ...next,
          latestRun: {
            analysis_run_id: event.analysis_run_id,
            attempt: event.attempt,
            started_at: event.occurred_at,
            state: 'running',
          },
          progress: null,
          error: null,
        };
        break;
      }
      case 'run_finished': {
        const previousRun = next.latestRun;
        const run: TaskRunSnapshot = {
          analysis_run_id: event.analysis_run_id,
          attempt: event.attempt,
          ...(previousRun?.analysis_run_id === event.analysis_run_id && previousRun.started_at
            ? { started_at: previousRun.started_at }
            : {}),
          finished_at: event.occurred_at,
          state: event.state,
          ...(event.error ? { error: event.error } : {}),
        };
        next = {
          ...next,
          latestRun: run,
          error: event.error ?? null,
          progress:
            event.state === 'succeeded'
              ? { stage: 'done', fraction: 1 }
              : next.progress,
        };
        break;
      }
    }
  }
  return next;
}

/** 当前是否已经到达终态（succeeded / failed / cancelled）。 */
export function isLiveTerminal(live: TaskLiveState | null | undefined): boolean {
  return !live || isTaskTerminal(live.state);
}
