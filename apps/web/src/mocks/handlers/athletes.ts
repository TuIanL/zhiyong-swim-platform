import { ApiError, type FieldErrors } from '@/api/client';
import type {
  AthleteProfile,
  ReportData,
  SessionParticipant,
  TrainingRecord,
} from '@/api/types';
import { getDb, type MockDb } from '../fixtures/db';
import {
  ADMIN_ROLES,
  captureIdForAthlete,
  clone,
  COACH_ROLES,
  currentUser,
  delay,
  findMembership,
  notFound,
  requireMembership,
  requireSite,
  unprocessable,
} from './handlerUtils';

function validationError(fields: FieldErrors): ApiError {
  return new ApiError(422, 'validation_error', '请检查填写内容', fields);
}

function visibleAthletes(db: MockDb, tenantId: string, userId: string, role: string): AthleteProfile[] {
  const all = db.athletes.filter((a) => {
    const membership = findMembership(db, tenantId, a.user_id);
    return membership?.role === 'athlete';
  });
  if (role === 'coach') {
    return all.filter((a) => a.coach_user_ids.includes(userId));
  }
  return all;
}

/** [MOCK:WEB-M06] GET /tenants/{tenant_id}/athletes */
export async function listAthletes(tenantId: string): Promise<AthleteProfile[]> {
  await delay();
  const db = getDb();
  const { user, membership } = requireMembership(db, tenantId, COACH_ROLES);
  return clone(visibleAthletes(db, tenantId, user.id, membership.role));
}

/** [MOCK:WEB-M06] GET /tenants/{tenant_id}/athletes/{user_id} */
export async function getAthlete(tenantId: string, userId: string): Promise<AthleteProfile> {
  await delay();
  const db = getDb();
  const { user, membership } = requireMembership(db, tenantId, COACH_ROLES);
  const athlete = db.athletes.find((a) => a.user_id === userId);
  if (!athlete) throw notFound();
  const targetMembership = findMembership(db, tenantId, userId);
  if (targetMembership?.role !== 'athlete') throw notFound();
  if (membership.role === 'coach' && !athlete.coach_user_ids.includes(user.id)) throw notFound();
  return clone(athlete);
}

/** [MOCK:WEB-M06] PATCH /tenants/{tenant_id}/athletes/{user_id} */
export async function updateAthlete(
  tenantId: string,
  userId: string,
  input: Partial<Pick<AthleteProfile, 'display_name' | 'gender' | 'birth_year' | 'level' | 'note'>>,
): Promise<AthleteProfile> {
  await delay();
  const db = getDb();
  const { user, membership } = requireMembership(db, tenantId, COACH_ROLES);
  const athlete = db.athletes.find((a) => a.user_id === userId);
  if (!athlete) throw notFound();
  if (membership.role === 'coach' && !athlete.coach_user_ids.includes(user.id)) throw notFound();
  const fields: FieldErrors = {};
  if (input.birth_year !== undefined && input.birth_year !== null) {
    if (!Number.isInteger(input.birth_year) || input.birth_year < 1900 || input.birth_year > 2100) {
      fields.birth_year = '出生年份格式不正确';
    }
  }
  if (Object.keys(fields).length > 0) throw validationError(fields);
  if (input.display_name !== undefined) athlete.display_name = input.display_name;
  if (input.gender !== undefined) athlete.gender = input.gender;
  if (input.birth_year !== undefined) athlete.birth_year = input.birth_year;
  if (input.level !== undefined) athlete.level = input.level;
  if (input.note !== undefined) athlete.note = input.note;
  return clone(athlete);
}

/** [MOCK:WEB-M06] PUT /tenants/{tenant_id}/athletes/{user_id}/coaches/{coach_user_id} */
export async function linkCoachAthlete(
  tenantId: string,
  userId: string,
  coachUserId: string,
): Promise<void> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const athlete = db.athletes.find((a) => a.user_id === userId);
  const coachMembership = findMembership(db, tenantId, coachUserId);
  if (!athlete || coachMembership?.role !== 'coach') throw notFound();
  if (!athlete.coach_user_ids.includes(coachUserId)) athlete.coach_user_ids.push(coachUserId);
}

/** [MOCK:WEB-M06] DELETE /tenants/{tenant_id}/athletes/{user_id}/coaches/{coach_user_id} */
export async function unlinkCoachAthlete(
  tenantId: string,
  userId: string,
  coachUserId: string,
): Promise<void> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const athlete = db.athletes.find((a) => a.user_id === userId);
  const coachMembership = findMembership(db, tenantId, coachUserId);
  if (!athlete || coachMembership?.role !== 'coach') throw notFound();
  athlete.coach_user_ids = athlete.coach_user_ids.filter((id) => id !== coachUserId);
}

/** [MOCK:WEB-M06] GET P/training-sessions/{session_id}/participants */
export async function listSessionParticipants(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<SessionParticipant[]> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.site_id === ctx.site.id && s.tenant_id === tenantId,
  );
  if (!session) throw notFound();
  return clone(
    db.participants
      .filter((p) => p.session_id === session.id)
      .sort((a, b) => (a.lane ?? 99) - (b.lane ?? 99) || a.athlete_user_id.localeCompare(b.athlete_user_id)),
  );
}

/** [MOCK:WEB-M06] PUT P/training-sessions/{session_id}/participants */
export async function setSessionParticipants(
  tenantId: string,
  siteId: string,
  sessionId: string,
  participants: SessionParticipant[],
): Promise<SessionParticipant[]> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.site_id === ctx.site.id && s.tenant_id === tenantId,
  );
  if (!session) throw notFound();

  const seen = new Set<string>();
  const clean: SessionParticipant[] = [];
  for (const p of participants) {
    const membership = findMembership(db, tenantId, p.athlete_user_id);
    if (!membership || membership.role !== 'athlete') {
      throw unprocessable('invalid_participant', '参与学员必须是本机构的学员成员');
    }
    if (p.capture_id && participants.some((q) => q !== p && q.capture_id === p.capture_id)) {
      throw unprocessable('capture_conflict', '一段录像只能对应一名学员');
    }
    if (seen.has(p.athlete_user_id)) continue;
    seen.add(p.athlete_user_id);
    if (p.lane !== null && p.lane !== undefined) {
      if (!Number.isInteger(p.lane) || p.lane < 1 || p.lane > 99) {
        throw unprocessable('invalid_lane', '泳道号需为 1–99 的整数');
      }
    }
    clean.push({
      session_id: session.id,
      athlete_user_id: p.athlete_user_id,
      lane: p.lane ?? null,
      device_id: p.device_id ?? null,
      capture_id: p.capture_id ?? null,
    });
  }
  db.participants = db.participants.filter((p) => p.session_id !== session.id);
  db.participants.push(...clean);
  return clone(
    clean.sort((a, b) => (a.lane ?? 99) - (b.lane ?? 99) || a.athlete_user_id.localeCompare(b.athlete_user_id)),
  );
}

/** [MOCK:WEB-M07] GET /me/training-records（只包含已发布报告） */
export async function listMyTrainingRecords(): Promise<TrainingRecord[]> {
  await delay();
  const db = getDb();
  const user = currentUser();
  const athleteMemberships = db.memberships.filter(
    (m) => m.user_id === user.id && m.role === 'athlete',
  );
  if (athleteMemberships.length === 0) throw notFound();

  const records: TrainingRecord[] = [];
  for (const membership of athleteMemberships) {
    const completedSessions = db.sessions.filter((s) => {
      if (s.tenant_id !== membership.tenant_id || s.status !== 'completed') return false;
      return db.participants.some(
        (p) => p.session_id === s.id && p.athlete_user_id === user.id,
      );
    });
    for (const session of completedSessions) {
      const site = db.sites.find((s) => s.id === session.site_id);
      if (!site) continue;
      const captureId = captureIdForAthlete(db, session.id, user.id);
      const reports: TrainingRecord['reports'] = [];
      if (captureId) {
        const publishedTasks = db.tasks
          .filter(
            (t) =>
              t.session_id === session.id &&
              t.capture_id === captureId &&
              t.state === 'succeeded',
          )
          .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
        for (const task of publishedTasks) {
          const report = db.reports.get(task.analysis_task_id);
          if (report && report.publication.state === 'published') {
            reports.push({
              analysis_task_id: task.analysis_task_id,
              capture_id: captureId,
              generated_at: report.generated_at,
              publication_state: 'published',
            });
          }
        }
      }
      records.push({
        session: clone(session),
        site: clone(site),
        reports,
      });
    }
  }
  records.sort((a, b) => {
    const ta = Date.parse(a.session.started_at ?? a.session.completed_at ?? a.session.created_at);
    const tb = Date.parse(b.session.started_at ?? b.session.completed_at ?? b.session.created_at);
    return tb - ta;
  });
  return records;
}

/** [MOCK:WEB-M07] GET /me/reports/{analysis_task_id}（只有 published 且属于当前学员） */
export async function getMyReport(analysisTaskId: string): Promise<ReportData> {
  await delay();
  const db = getDb();
  const user = currentUser();
  const athleteMemberships = db.memberships.filter(
    (m) => m.user_id === user.id && m.role === 'athlete',
  );
  if (athleteMemberships.length === 0) throw notFound();

  const task = db.tasks.find((t) => t.analysis_task_id === analysisTaskId);
  if (!task) throw notFound();
  const report = db.reports.get(analysisTaskId);
  if (!report || report.publication.state !== 'published') throw notFound();
  const session = db.sessions.find((s) => s.id === task.session_id);
  if (!session) throw notFound();
  if (!athleteMemberships.some((m) => m.tenant_id === session.tenant_id)) throw notFound();
  const captureId = captureIdForAthlete(db, session.id, user.id);
  if (!captureId || captureId !== task.capture_id) throw notFound();
  return clone(report);
}
