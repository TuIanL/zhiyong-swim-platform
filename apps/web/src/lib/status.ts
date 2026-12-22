import type { SessionStatus, TaskState } from '@/api/types';

/**
 * 训练课状态机：
 * planned → recording | cancelled
 * recording → completed | cancelled
 * completed / cancelled 为终态
 */
export const SESSION_TRANSITIONS: Record<SessionStatus, readonly SessionStatus[]> = {
  planned: ['recording', 'cancelled'],
  recording: ['completed', 'cancelled'],
  completed: [],
  cancelled: [],
};

export function canTransitionSession(from: SessionStatus, to: SessionStatus): boolean {
  return SESSION_TRANSITIONS[from].includes(to);
}

export interface SessionActionAvailability {
  canStartRecording: boolean;
  canComplete: boolean;
  canCancel: boolean;
}

/** 页面按钮可用性只由这个函数决定，测试覆盖全部状态。 */
export function getSessionActions(status: SessionStatus): SessionActionAvailability {
  return {
    canStartRecording: canTransitionSession(status, 'recording'),
    canComplete: canTransitionSession(status, 'completed'),
    canCancel: canTransitionSession(status, 'cancelled'),
  };
}

export function isSessionTerminal(status: SessionStatus): boolean {
  return status === 'completed' || status === 'cancelled';
}

export const ACTIVE_TASK_STATES: readonly TaskState[] = ['accepted', 'queued', 'running'];
export const TERMINAL_TASK_STATES: readonly TaskState[] = ['succeeded', 'failed', 'cancelled'];

export function isTaskActive(state: TaskState): boolean {
  return ACTIVE_TASK_STATES.includes(state);
}

export function isTaskTerminal(state: TaskState): boolean {
  return TERMINAL_TASK_STATES.includes(state);
}

/**
 * 训练课在列表/工作台里的展示时间：优先实际开始时间，其次创建时间。
 */
export function sessionPrimaryTime(session: {
  started_at: string | null;
  created_at: string;
  status: SessionStatus;
}): string {
  if (session.status === 'planned' || session.status === 'cancelled') {
    return session.started_at ?? session.created_at;
  }
  return session.started_at ?? session.created_at;
}

/** 列表“按创建时间倒序”的稳定排序（Mock 排序与真实后端一致）。 */
export function sortSessionsByCreatedDesc<
  T extends { created_at: string; id: string },
>(sessions: readonly T[]): T[] {
  return [...sessions].sort((a, b) => {
    const diff = new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
    return diff !== 0 ? diff : a.id.localeCompare(b.id);
  });
}
