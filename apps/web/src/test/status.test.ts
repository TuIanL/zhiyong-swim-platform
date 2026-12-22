import { describe, expect, it } from 'vitest';
import type { SessionStatus, TaskState } from '@/api/types';
import {
  canTransitionSession,
  getSessionActions,
  isTaskActive,
  isTaskTerminal,
  sortSessionsByCreatedDesc,
} from '@/lib/status';

describe('训练课状态机与按钮可用性', () => {
  it('严格按 planned→recording|cancelled；recording→completed|cancelled', () => {
    expect(canTransitionSession('planned', 'recording')).toBe(true);
    expect(canTransitionSession('planned', 'cancelled')).toBe(true);
    expect(canTransitionSession('planned', 'completed')).toBe(false);
    expect(canTransitionSession('planned', 'planned')).toBe(false);

    expect(canTransitionSession('recording', 'completed')).toBe(true);
    expect(canTransitionSession('recording', 'cancelled')).toBe(true);
    expect(canTransitionSession('recording', 'planned')).toBe(false);
    expect(canTransitionSession('recording', 'recording')).toBe(false);

    for (const terminal of ['completed', 'cancelled'] as SessionStatus[]) {
      for (const target of ['planned', 'recording', 'completed', 'cancelled'] as SessionStatus[]) {
        expect(canTransitionSession(terminal, target)).toBe(false);
      }
    }
  });

  it('每个状态可用按钮组合正确', () => {
    expect(getSessionActions('planned')).toEqual({
      canStartRecording: true,
      canComplete: false,
      canCancel: true,
    });
    expect(getSessionActions('recording')).toEqual({
      canStartRecording: false,
      canComplete: true,
      canCancel: true,
    });
    expect(getSessionActions('completed')).toEqual({
      canStartRecording: false,
      canComplete: false,
      canCancel: false,
    });
    expect(getSessionActions('cancelled')).toEqual({
      canStartRecording: false,
      canComplete: false,
      canCancel: false,
    });
  });

  it('分析任务状态分为活跃与终态', () => {
    const active: TaskState[] = ['accepted', 'queued', 'running'];
    const terminal: TaskState[] = ['succeeded', 'failed', 'cancelled'];
    for (const state of active) {
      expect(isTaskActive(state)).toBe(true);
      expect(isTaskTerminal(state)).toBe(false);
    }
    for (const state of terminal) {
      expect(isTaskActive(state)).toBe(false);
      expect(isTaskTerminal(state)).toBe(true);
    }
  });

  it('训练课按创建时间倒序排序且结果稳定', () => {
    const sorted = sortSessionsByCreatedDesc([
      { id: 'a', created_at: '2027-01-01T00:00:00.000Z' },
      { id: 'c', created_at: '2027-01-03T00:00:00.000Z' },
      { id: 'b', created_at: '2027-01-02T00:00:00.000Z' },
      { id: 'd', created_at: '2027-01-03T00:00:00.000Z' },
    ]);
    expect(sorted.map((s) => s.id)).toEqual(['c', 'd', 'b', 'a']);
  });
});
