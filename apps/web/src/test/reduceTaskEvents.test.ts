import { describe, expect, it } from 'vitest';
import type { AnalysisEvent, AnalysisTask, TaskError } from '@/api/types';
import {
  initialTaskLiveState,
  reduceTaskEvents,
  type TaskLiveState,
} from '@/lib/reduceTaskEvents';

const TASK: Pick<AnalysisTask, 'state' | 'latest_run' | 'error'> = {
  state: 'accepted',
  latest_run: undefined,
  error: undefined,
};

function event(
  payload: { sequence: number; type: string; [key: string]: unknown },
  occurredAt: string,
): AnalysisEvent {
  return {
    analysis_task_id: 'task-1',
    occurred_at: occurredAt,
    ...payload,
  } as unknown as AnalysisEvent;
}

const T0 = '2027-01-10T02:00:00.000Z';

describe('reduceTaskEvents', () => {
  it('按事件顺序还原成功任务的最终状态', () => {
    const events: AnalysisEvent[] = [
      event({ sequence: 1, type: 'state_changed', state: 'accepted' }, T0),
      event({ sequence: 2, type: 'state_changed', state: 'queued' }, '2027-01-10T02:00:01.000Z'),
      event({ sequence: 3, type: 'state_changed', state: 'running' }, '2027-01-10T02:00:02.000Z'),
      event({ sequence: 4, type: 'run_started', analysis_run_id: 'run-1', attempt: 1 }, '2027-01-10T02:00:02.500Z'),
      event(
        { sequence: 5, type: 'progress', progress: { stage: 'preprocess', fraction: 0.2 } },
        '2027-01-10T02:00:03.000Z',
      ),
      event(
        { sequence: 6, type: 'progress', progress: { stage: 'pose', fraction: 0.55 } },
        '2027-01-10T02:00:04.000Z',
      ),
      event(
        { sequence: 7, type: 'run_finished', analysis_run_id: 'run-1', attempt: 1, state: 'succeeded' },
        '2027-01-10T02:00:05.000Z',
      ),
      event({ sequence: 8, type: 'state_changed', state: 'succeeded' }, '2027-01-10T02:00:05.100Z'),
    ];

    const initial = initialTaskLiveState(TASK);
    expect(initial).toEqual({
      state: 'accepted',
      latestRun: null,
      progress: null,
      error: null,
      lastSequence: 0,
    });

    const midway = reduceTaskEvents(initial, events.slice(0, 6));
    expect(midway.state).toBe('running');
    expect(midway.latestRun).toMatchObject({
      analysis_run_id: 'run-1',
      attempt: 1,
      state: 'running',
      started_at: '2027-01-10T02:00:02.500Z',
    });
    expect(midway.progress).toEqual({ stage: 'pose', fraction: 0.55 });
    expect(midway.lastSequence).toBe(6);

    const done = reduceTaskEvents(midway, events.slice(6));
    expect(done.state).toBe('succeeded');
    expect(done.latestRun).toMatchObject({
      analysis_run_id: 'run-1',
      attempt: 1,
      state: 'succeeded',
      finished_at: '2027-01-10T02:00:05.000Z',
      started_at: '2027-01-10T02:00:02.500Z',
    });
    expect(done.progress).toEqual({ stage: 'done', fraction: 1 });
    expect(done.error).toBeNull();
    expect(done.lastSequence).toBe(8);
  });

  it('失败时保留错误与最后一次进度，且后续 state_changed(failed) 不清空错误', () => {
    const error: TaskError = { code: 'quality_gate_blocked', message: 'blocked', retryable: true };
    const events: AnalysisEvent[] = [
      event({ sequence: 1, type: 'state_changed', state: 'accepted' }, T0),
      event({ sequence: 2, type: 'state_changed', state: 'queued' }, T0),
      event({ sequence: 3, type: 'state_changed', state: 'running' }, T0),
      event({ sequence: 4, type: 'run_started', analysis_run_id: 'run-2', attempt: 1 }, T0),
      event(
        { sequence: 5, type: 'progress', progress: { stage: 'pose', fraction: 0.34 } },
        '2027-01-10T02:00:03.000Z',
      ),
      event(
        { sequence: 6, type: 'run_finished', analysis_run_id: 'run-2', attempt: 1, state: 'failed', error },
        '2027-01-10T02:00:04.000Z',
      ),
      event({ sequence: 7, type: 'state_changed', state: 'failed' }, '2027-01-10T02:00:04.100Z'),
    ];
    const done = reduceTaskEvents(initialTaskLiveState(TASK), events);
    expect(done.state).toBe('failed');
    expect(done.error).toEqual(error);
    expect(done.latestRun).toMatchObject({ state: 'failed', error, finished_at: '2027-01-10T02:00:04.000Z' });
    expect(done.progress).toEqual({ stage: 'pose', fraction: 0.34 });
  });

  it('取消时先 run_finished(cancelled) 再 state_changed(cancelled)', () => {
    const cancelledError: TaskError = { code: 'cancelled', message: '任务已取消' };
    const events: AnalysisEvent[] = [
      event({ sequence: 1, type: 'state_changed', state: 'queued' }, T0),
      event({ sequence: 2, type: 'state_changed', state: 'running' }, T0),
      event({ sequence: 3, type: 'run_started', analysis_run_id: 'run-3', attempt: 1 }, T0),
      event(
        { sequence: 4, type: 'progress', progress: { stage: 'pose', fraction: 0.2 } },
        '2027-01-10T02:00:02.000Z',
      ),
      event(
        { sequence: 5, type: 'run_finished', analysis_run_id: 'run-3', attempt: 1, state: 'cancelled', error: cancelledError },
        '2027-01-10T02:00:03.000Z',
      ),
      event({ sequence: 6, type: 'state_changed', state: 'cancelled' }, '2027-01-10T02:00:03.100Z'),
    ];
    const done = reduceTaskEvents(initialTaskLiveState(TASK), events);
    expect(done.state).toBe('cancelled');
    expect(done.latestRun).toMatchObject({ state: 'cancelled', error: cancelledError });
    expect(done.error).toEqual(cancelledError);
  });

  it('幂等：重复重放或旧事件不会改变已到达的终态', () => {
    const events: AnalysisEvent[] = [
      event({ sequence: 1, type: 'state_changed', state: 'running' }, T0),
      event({ sequence: 2, type: 'run_started', analysis_run_id: 'run-4', attempt: 1 }, T0),
      event({ sequence: 3, type: 'run_finished', analysis_run_id: 'run-4', attempt: 1, state: 'succeeded' }, T0),
      event({ sequence: 4, type: 'state_changed', state: 'succeeded' }, T0),
    ];
    const done = reduceTaskEvents(initialTaskLiveState(TASK), events);
    const replayed = reduceTaskEvents(done, events);
    expect(replayed).toEqual(done);
    const stale = reduceTaskEvents(done, [
      event({ sequence: 2, type: 'progress', progress: { stage: 'pose', fraction: 0.1 } }, T0),
    ]);
    expect(stale).toEqual(done);
  });

  it('新的 run_started 会清空上一轮错误与进度', () => {
    const prev: TaskLiveState = {
      state: 'failed',
      latestRun: {
        analysis_run_id: 'run-old',
        attempt: 1,
        state: 'failed',
        error: { code: 'engine_error', message: 'boom' },
      },
      progress: { stage: 'metrics', fraction: 0.8 },
      error: { code: 'engine_error', message: 'boom' },
      lastSequence: 4,
    };
    const next = reduceTaskEvents(prev, [
      event({ sequence: 5, type: 'state_changed', state: 'running' }, T0),
      event({ sequence: 6, type: 'run_started', analysis_run_id: 'run-new', attempt: 2 }, T0),
    ]);
    expect(next.latestRun).toEqual({
      analysis_run_id: 'run-new',
      attempt: 2,
      started_at: T0,
      state: 'running',
    });
    expect(next.error).toBeNull();
    expect(next.progress).toBeNull();
  });
});
