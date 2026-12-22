import { ApiError, readStoredSession } from '@/api/client';
import type { Member, Page, Role, Site, User } from '@/api/types';
import type { MembershipRecord, MockDb } from '../fixtures/db';

const MIN_DELAY = 60;
const MAX_DELAY = 220;

/** 模拟网络延迟。 */
export function delay(): Promise<void> {
  const ms = MIN_DELAY + Math.floor(Math.random() * (MAX_DELAY - MIN_DELAY + 1));
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function nowIso(): string {
  return new Date().toISOString();
}

export function runtimeId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mock-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function notFound(): ApiError {
  return new ApiError(404, 'not_found', '不存在或无权访问');
}

export function conflict(code: string, message: string): ApiError {
  return new ApiError(409, code, message);
}

export function unprocessable(code: string, message: string): ApiError {
  return new ApiError(422, code, message);
}

export function unauthorized(): ApiError {
  return new ApiError(401, 'unauthorized', '登录已过期，请重新登录');
}

/** 从客户端会话（sessionStorage）中取当前用户；Mock 与真实登录共用。 */
export function currentUser(): User {
  const session = readStoredSession();
  if (!session) throw unauthorized();
  if (Date.parse(session.expires_at) <= Date.now()) throw unauthorized();
  return session.user;
}

export function findMembership(
  db: MockDb,
  tenantId: string,
  userId: string,
): MembershipRecord | undefined {
  return db.memberships.find((m) => m.tenant_id === tenantId && m.user_id === userId);
}

export function requireMembership(
  db: MockDb,
  tenantId: string,
  roles?: readonly Role[],
): { user: User; membership: MembershipRecord } {
  const user = currentUser();
  const membership = findMembership(db, tenantId, user.id);
  if (!membership) throw notFound();
  if (roles && !roles.includes(membership.role)) throw notFound();
  return { user, membership };
}

export const COACH_ROLES: readonly Role[] = ['owner', 'admin', 'coach'];
export const ADMIN_ROLES: readonly Role[] = ['owner', 'admin'];

export interface SiteContext {
  user: User;
  membership: MembershipRecord;
  site: Site;
}

/**
 * 校验租户成员身份 + 场馆存在 + 场馆访问权限。
 * 教练必须被授予该场馆权限；owner/admin 天然可访问；athlete 默认不可访问教练端接口。
 */
export function requireSite(
  db: MockDb,
  tenantId: string,
  siteId: string,
  roles: readonly Role[] = COACH_ROLES,
  options: { allowAthlete?: boolean } = {},
): SiteContext {
  const user = currentUser();
  const membership = findMembership(db, tenantId, user.id);
  if (!membership) throw notFound();
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  if (membership.role === 'athlete') {
    if (!options.allowAthlete) throw notFound();
  } else {
    if (!roles.includes(membership.role)) throw notFound();
    if (membership.role === 'coach') {
      const granted = db.siteAccess.some((a) => a.site_id === siteId && a.user_id === user.id);
      if (!granted) throw notFound();
    }
  }
  return { user, membership, site };
}

export function memberOf(db: MockDb, tenantId: string, user: User): Member {
  const membership = findMembership(db, tenantId, user.id);
  if (!membership) throw notFound();
  return { user_id: user.id, display_name: user.display_name, role: membership.role };
}

export function decodeCursor(cursor?: string | null): number {
  if (!cursor) return 0;
  const n = Number.parseInt(cursor, 10);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

export function paginate<T>(
  items: readonly T[],
  limit: number | undefined,
  cursor?: string | null,
): Page<T> {
  const safeLimit = Math.min(Math.max(limit ?? 10, 1), 100);
  const start = Math.min(decodeCursor(cursor), items.length);
  const slice = items.slice(start, start + safeLimit);
  const next = start + slice.length;
  return {
    items: slice,
    next_cursor: next < items.length ? String(next) : null,
  };
}

export function clone<T>(value: T): T {
  return structuredClone(value);
}

/** 学员在某节训练课中对应的采集。只认明确登记的对应关系，绝不按顺序猜，避免看到别人的报告。 */
export function captureIdForAthlete(db: MockDb, sessionId: string, athleteUserId: string): string | null {
  return db.participants.find((p) => p.session_id === sessionId && p.athlete_user_id === athleteUserId)?.capture_id ?? null;
}
