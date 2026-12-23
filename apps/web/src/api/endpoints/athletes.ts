import { NotImplementedError, request } from '../client';
import type { AthleteProfile, ReportData, SessionParticipant, TrainingRecord } from '../types';

/**
 * [MOCK:WEB-M06] 后端完全没有“学员档案 / 教练—学员关系 / 训练课参与学员”能力。
 * 以下路径均为前端暂定路径，真实实现先抛错。
 */

/** [MOCK:WEB-M06] 暂定路径：GET /tenants/{tenant_id}/athletes */
export function listAthletes(tenantId: string): Promise<AthleteProfile[]> {
  throw new NotImplementedError(`GET /tenants/${tenantId}/athletes`, 'WEB-M06');
}

/** [MOCK:WEB-M06] 暂定路径：GET /tenants/{tenant_id}/athletes/{user_id} */
export function getAthlete(tenantId: string, userId: string): Promise<AthleteProfile> {
  throw new NotImplementedError(`GET /tenants/${tenantId}/athletes/${userId}`, 'WEB-M06');
}

/** [MOCK:WEB-M06] 暂定路径：PATCH /tenants/{tenant_id}/athletes/{user_id} */
export function updateAthlete(
  tenantId: string,
  userId: string,
  input: Partial<
    Pick<AthleteProfile, 'display_name' | 'gender' | 'birth_year' | 'level' | 'note'>
  >,
): Promise<AthleteProfile> {
  void input;
  throw new NotImplementedError(`PATCH /tenants/${tenantId}/athletes/${userId}`, 'WEB-M06');
}

/** [MOCK:WEB-M06] 暂定路径：PUT /tenants/{tenant_id}/athletes/{user_id}/coaches/{coach_user_id} */
export function linkCoachAthlete(
  tenantId: string,
  userId: string,
  coachUserId: string,
): Promise<void> {
  throw new NotImplementedError(
    `PUT /tenants/${tenantId}/athletes/${userId}/coaches/${coachUserId}`,
    'WEB-M06',
  );
}

/** [MOCK:WEB-M06] 暂定路径：DELETE /tenants/{tenant_id}/athletes/{user_id}/coaches/{coach_user_id} */
export function unlinkCoachAthlete(
  tenantId: string,
  userId: string,
  coachUserId: string,
): Promise<void> {
  throw new NotImplementedError(
    `DELETE /tenants/${tenantId}/athletes/${userId}/coaches/${coachUserId}`,
    'WEB-M06',
  );
}

/** [MOCK:WEB-M06] 暂定路径：GET P/training-sessions/{session_id}/participants */
export function listSessionParticipants(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<SessionParticipant[]> {
  throw new NotImplementedError(
    `GET /tenants/${tenantId}/sites/${siteId}/training-sessions/${sessionId}/participants`,
    'WEB-M06',
  );
}

/** [MOCK:WEB-M06] 暂定路径：PUT P/training-sessions/{session_id}/participants */
export function setSessionParticipants(
  tenantId: string,
  siteId: string,
  sessionId: string,
  participants: SessionParticipant[],
): Promise<SessionParticipant[]> {
  void participants;
  throw new NotImplementedError(
    `PUT /tenants/${tenantId}/sites/${siteId}/training-sessions/${sessionId}/participants`,
    'WEB-M06',
  );
}

/** [MOCK:WEB-M07] 后端尚未允许学员读取；暂定路径：GET /me/training-records */
export function listMyTrainingRecords(): Promise<TrainingRecord[]> {
  throw new NotImplementedError('GET /me/training-records', 'WEB-M07');
}

/** [MOCK:WEB-M07] 暂定路径：GET /me/reports/{analysis_task_id}（只有 published） */
export function getMyReport(analysisTaskId: string): Promise<ReportData> {
  throw new NotImplementedError(`GET /me/reports/${analysisTaskId}`, 'WEB-M07');
}

// 保留 request 引用，便于后续替换真实实现。
void request;
