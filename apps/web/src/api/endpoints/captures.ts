import { NotImplementedError } from '../client';
import type { SessionTrainingTask } from '../types';

/**
 * [MOCK:WEB-M01] 后端采集投影接口还在合并中，真实实现先抛错。
 * 真实路径：GET /tenants/{tenant_id}/sites/{site_id}/training-sessions/{session_id}/training-task
 */
export function getSessionTrainingTask(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<SessionTrainingTask> {
  throw new NotImplementedError(
    `GET /tenants/${tenantId}/sites/${siteId}/training-sessions/${sessionId}/training-task`,
    'WEB-M01',
  );
}
