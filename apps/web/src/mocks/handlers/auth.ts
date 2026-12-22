import { ApiError, type FieldErrors } from '@/api/client';
import type {
  AddMemberRole,
  AuthSession,
  CreateSiteInput,
  LoginInput,
  Member,
  RegisterInput,
  Role,
  Site,
  Tenant,
  UpdateSiteInput,
  User,
} from '@/api/types';
import { getDb } from '../fixtures/db';
import {
  ADMIN_ROLES,
  conflict,
  currentUser,
  delay,
  findMembership,
  notFound,
  requireMembership,
  runtimeId,
  unprocessable,
} from './handlerUtils';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const ADDABLE_ROLES: readonly AddMemberRole[] = ['admin', 'coach', 'athlete'];

function validationError(fields: FieldErrors): ApiError {
  return new ApiError(422, 'validation_error', '请检查填写内容', fields);
}

export async function register(input: RegisterInput): Promise<User> {
  await delay();
  const db = getDb();
  const fields: FieldErrors = {};
  const email = input.email.trim().toLowerCase();
  const displayName = input.display_name.trim();
  if (!EMAIL_RE.test(email)) fields.email = '请输入有效的邮箱地址';
  if (input.password.length < 12 || input.password.length > 128) {
    fields.password = '密码长度需为 12–128 位，可包含空格';
  }
  if (!displayName) fields.display_name = '请输入姓名';
  if (displayName.length > 40) fields.display_name = '姓名不能超过 40 个字符';
  if (Object.keys(fields).length > 0) throw validationError(fields);
  if (db.users.some((u) => u.email.toLowerCase() === email)) {
    throw conflict('email_taken', '该邮箱已注册，请直接登录');
  }
  const user: User = { id: runtimeId(), email, display_name: displayName };
  db.users.push(user);
  db.passwords.set(user.id, input.password);
  return { ...user };
}

export async function login(input: LoginInput): Promise<AuthSession> {
  await delay();
  const db = getDb();
  const email = input.email.trim().toLowerCase();
  const user = db.users.find((u) => u.email.toLowerCase() === email);
  if (!user || db.passwords.get(user.id) !== input.password) {
    throw new ApiError(401, 'invalid_credentials', '邮箱或密码不正确');
  }
  const expiresAt = new Date(Date.now() + 8 * 60 * 60 * 1000).toISOString();
  return {
    access_token: `mock.${user.id}.${Date.now().toString(36)}`,
    token_type: 'bearer',
    expires_at: expiresAt,
    user: { ...user },
  };
}

export async function getMe(): Promise<User> {
  await delay();
  return { ...currentUser() };
}

export async function logout(): Promise<void> {
  await delay();
}

export async function listTenants(): Promise<Tenant[]> {
  await delay();
  const db = getDb();
  const user = currentUser();
  return db.memberships
    .filter((m) => m.user_id === user.id)
    .map((m) => {
      const tenant = db.tenants.find((t) => t.id === m.tenant_id);
      return tenant ? { ...tenant, role: m.role } : null;
    })
    .filter((t): t is Tenant => t !== null);
}

export async function getTenant(tenantId: string): Promise<Tenant> {
  await delay();
  const db = getDb();
  const { membership } = requireMembership(db, tenantId);
  const tenant = db.tenants.find((t) => t.id === tenantId);
  if (!tenant) throw notFound();
  return { ...tenant, role: membership.role };
}

export async function listMembers(tenantId: string): Promise<Member[]> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId);
  const order: Record<Role, number> = { owner: 0, admin: 1, coach: 2, athlete: 3 };
  return db.memberships
    .filter((m) => m.tenant_id === tenantId)
    .map((m) => {
      const user = db.users.find((u) => u.id === m.user_id);
      return user
        ? { user_id: user.id, display_name: user.display_name, role: m.role }
        : null;
    })
    .filter((m): m is Member => m !== null)
    .sort((a, b) => order[a.role] - order[b.role] || a.display_name.localeCompare(b.display_name, 'zh-CN'));
}

export async function addMember(
  tenantId: string,
  input: { user_id: string; role: AddMemberRole },
): Promise<Member> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const userId = input.user_id.trim();
  const fields: FieldErrors = {};
  if (!userId) fields.user_id = '请粘贴对方的用户 ID';
  if (!ADDABLE_ROLES.includes(input.role)) fields.role = '请选择有效的角色';
  if (Object.keys(fields).length > 0) throw validationError(fields);

  const user = db.users.find((u) => u.id === userId);
  if (!user) {
    throw unprocessable('user_not_found', '未找到该用户 ID，请确认对方已在本平台注册');
  }
  if (findMembership(db, tenantId, userId)) {
    throw conflict('already_member', '该用户已是本机构成员');
  }
  db.memberships.push({ tenant_id: tenantId, user_id: userId, role: input.role });
  if (input.role !== 'coach') {
    db.siteAccess = db.siteAccess.filter((a) => a.user_id !== userId);
  }
  ensureAthleteProfile(db, user, input.role);
  return { user_id: user.id, display_name: user.display_name, role: input.role };
}

/** 学员角色在档案表中占一条记录（教练是否可见由 coach_user_ids 决定）。 */
function ensureAthleteProfile(db: ReturnType<typeof getDb>, user: User, role: AddMemberRole): void {
  if (role !== 'athlete') return;
  if (db.athletes.some((a) => a.user_id === user.id)) return;
  db.athletes.push({
    user_id: user.id,
    display_name: user.display_name,
    gender: null,
    birth_year: null,
    level: null,
    note: null,
    coach_user_ids: [],
  });
}

export async function updateMemberRole(
  tenantId: string,
  userId: string,
  input: { role: AddMemberRole },
): Promise<Member> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const target = db.memberships.find((m) => m.tenant_id === tenantId && m.user_id === userId);
  if (!target) throw notFound();
  if (target.role === 'owner') {
    throw conflict('owner_immutable', '机构所有者角色不可修改');
  }
  if (!ADDABLE_ROLES.includes(input.role)) {
    throw validationError({ role: '只能设置为管理员、教练或学员' });
  }
  target.role = input.role;
  if (input.role !== 'coach') {
    db.siteAccess = db.siteAccess.filter((a) => a.user_id !== userId);
  }
  const user = db.users.find((u) => u.id === userId);
  if (!user) throw notFound();
  ensureAthleteProfile(db, user, target.role);
  return { user_id: user.id, display_name: user.display_name, role: target.role };
}

export async function removeMember(tenantId: string, userId: string): Promise<void> {
  await delay();
  const db = getDb();
  const { user } = requireMembership(db, tenantId, ADMIN_ROLES);
  const target = db.memberships.find((m) => m.tenant_id === tenantId && m.user_id === userId);
  if (!target) throw notFound();
  if (target.role === 'owner') {
    throw conflict('owner_immutable', '机构所有者不可被移除');
  }
  if (target.user_id === user.id) {
    throw conflict('cannot_remove_self', '不能移除当前登录的账号');
  }
  db.memberships = db.memberships.filter((m) => !(m.tenant_id === tenantId && m.user_id === userId));
  db.siteAccess = db.siteAccess.filter((a) => a.user_id !== userId);
  db.participants = db.participants.filter(
    (p) => !(p.athlete_user_id === userId && db.sessions.some((s) => s.id === p.session_id && s.tenant_id === tenantId)),
  );
  db.athletes = db.athletes.filter((a) => a.user_id !== userId);
}

export async function listSites(tenantId: string): Promise<Site[]> {
  await delay();
  const db = getDb();
  const { membership } = requireMembership(db, tenantId);
  const all = db.sites.filter((s) => s.tenant_id === tenantId);
  if (membership.role === 'coach') {
    const granted = new Set(
      db.siteAccess.filter((a) => a.user_id === membership.user_id).map((a) => a.site_id),
    );
    return all.filter((s) => granted.has(s.id)).map((s) => ({ ...s }));
  }
  return all.map((s) => ({ ...s }));
}

export async function createSite(tenantId: string, input: CreateSiteInput): Promise<Site> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const name = input.name.trim();
  if (!name) throw validationError({ name: '请输入场馆名称' });
  const site: Site = {
    id: runtimeId(),
    tenant_id: tenantId,
    name,
    address: input.address?.trim() ?? '',
    timezone: input.timezone?.trim() || 'Asia/Shanghai',
  };
  db.sites.push(site);
  return { ...site };
}

export async function getSite(tenantId: string, siteId: string): Promise<Site> {
  await delay();
  const db = getDb();
  const { site } = requireSiteForAnyMember(db, tenantId, siteId);
  return { ...site };
}

function requireSiteForAnyMember(
  db: ReturnType<typeof getDb>,
  tenantId: string,
  siteId: string,
): { membership: ReturnType<typeof findMembership>; site: Site } {
  const { membership } = requireMembership(db, tenantId);
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  if (membership?.role === 'coach') {
    const granted = db.siteAccess.some((a) => a.site_id === siteId && a.user_id === membership.user_id);
    if (!granted) throw notFound();
  }
  return { membership, site };
}

export async function updateSite(
  tenantId: string,
  siteId: string,
  input: UpdateSiteInput,
): Promise<Site> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  if (input.name !== undefined) {
    const name = input.name.trim();
    if (!name) throw validationError({ name: '请输入场馆名称' });
    site.name = name;
  }
  if (input.address !== undefined) site.address = input.address.trim();
  if (input.timezone !== undefined) site.timezone = input.timezone.trim() || 'Asia/Shanghai';
  return { ...site };
}

export async function grantSiteAccess(
  tenantId: string,
  siteId: string,
  userId: string,
): Promise<void> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  const target = db.memberships.find((m) => m.tenant_id === tenantId && m.user_id === userId);
  if (!target) throw notFound();
  if (target.role === 'owner') throw conflict('owner_has_access', '机构所有者默认拥有全部场馆权限');
  if (!db.siteAccess.some((a) => a.site_id === siteId && a.user_id === userId)) {
    db.siteAccess.push({ site_id: siteId, user_id: userId });
  }
}

export async function revokeSiteAccess(
  tenantId: string,
  siteId: string,
  userId: string,
): Promise<void> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  db.siteAccess = db.siteAccess.filter((a) => !(a.site_id === siteId && a.user_id === userId));
}

/** [MOCK:WEB-M10] 返回该场馆已授权的成员（由 siteAccess 投影）。 */
export async function listSiteMembers(tenantId: string, siteId: string): Promise<Member[]> {
  await delay();
  const db = getDb();
  requireMembership(db, tenantId, ADMIN_ROLES);
  const site = db.sites.find((s) => s.id === siteId && s.tenant_id === tenantId);
  if (!site) throw notFound();
  const granted = new Set(
    db.siteAccess.filter((a) => a.site_id === siteId).map((a) => a.user_id),
  );
  return db.memberships
    .filter((m) => m.tenant_id === tenantId && granted.has(m.user_id))
    .map((m) => {
      const user = db.users.find((u) => u.id === m.user_id);
      return user ? { user_id: user.id, display_name: user.display_name, role: m.role } : null;
    })
    .filter((m): m is Member => m !== null)
    .sort((a, b) => a.display_name.localeCompare(b.display_name, 'zh-CN'));
}
