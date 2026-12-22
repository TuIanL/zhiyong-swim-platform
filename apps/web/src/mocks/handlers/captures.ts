import type { SessionTrainingTask } from '@/api/types';
import { getDb } from '../fixtures/db';
import { clone, COACH_ROLES, delay, notFound, requireSite } from './handlerUtils';

/** [MOCK:WEB-M01] GET .../training-sessions/{session_id}/training-task */
export async function getSessionTrainingTask(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<SessionTrainingTask> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.site_id === ctx.site.id && s.tenant_id === tenantId,
  );
  if (!session) throw notFound();
  const task = db.trainingTasks.get(session.id);
  if (!task) throw notFound();
  return clone(task);
}
