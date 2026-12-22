import { NotImplementedError, request } from '../client';
import type {
  AddMemberRole,
  AuthSession,
  CreateSiteInput,
  LoginInput,
  Member,
  RegisterInput,
  Site,
  Tenant,
  UpdateSiteInput,
  User,
} from '../types';

const T = '/tenants';

export function register(input: RegisterInput): Promise<User> {
  return request<User>('/auth/register', { method: 'POST', body: input });
}

export function login(input: LoginInput): Promise<AuthSession> {
  return request<AuthSession>('/auth/login', { method: 'POST', body: input });
}

export function getMe(): Promise<User> {
  return request<User>('/me');
}

export function logout(): Promise<void> {
  return request<void>('/auth/logout', { method: 'POST' });
}

export function listTenants(): Promise<Tenant[]> {
  return request<Tenant[]>(T);
}

export function getTenant(tenantId: string): Promise<Tenant> {
  return request<Tenant>(`${T}/${tenantId}`);
}

export function listMembers(tenantId: string): Promise<Member[]> {
  return request<Member[]>(`${T}/${tenantId}/members`);
}

export function addMember(
  tenantId: string,
  input: { user_id: string; role: AddMemberRole },
): Promise<Member> {
  return request<Member>(`${T}/${tenantId}/members`, { method: 'POST', body: input });
}

export function updateMemberRole(
  tenantId: string,
  userId: string,
  input: { role: AddMemberRole },
): Promise<Member> {
  return request<Member>(`${T}/${tenantId}/members/${userId}`, { method: 'PATCH', body: input });
}

export function removeMember(tenantId: string, userId: string): Promise<void> {
  return request<void>(`${T}/${tenantId}/members/${userId}`, { method: 'DELETE' });
}

export function listSites(tenantId: string): Promise<Site[]> {
  return request<Site[]>(`${T}/${tenantId}/sites`);
}

export function createSite(tenantId: string, input: CreateSiteInput): Promise<Site> {
  return request<Site>(`${T}/${tenantId}/sites`, { method: 'POST', body: input });
}

export function getSite(tenantId: string, siteId: string): Promise<Site> {
  return request<Site>(`${T}/${tenantId}/sites/${siteId}`);
}

export function updateSite(tenantId: string, siteId: string, input: UpdateSiteInput): Promise<Site> {
  return request<Site>(`${T}/${tenantId}/sites/${siteId}`, { method: 'PATCH', body: input });
}

export function grantSiteAccess(tenantId: string, siteId: string, userId: string): Promise<void> {
  return request<void>(`${T}/${tenantId}/sites/${siteId}/members`, {
    method: 'POST',
    body: { user_id: userId },
  });
}

export function revokeSiteAccess(tenantId: string, siteId: string, userId: string): Promise<void> {
  return request<void>(`${T}/${tenantId}/sites/${siteId}/members/${userId}`, { method: 'DELETE' });
}

/** [MOCK:WEB-M10] 后端暂无“列出场馆已授权人员”接口；路径为前端暂定，真实实现先抛错。 */
export function listSiteMembers(tenantId: string, siteId: string): Promise<Member[]> {
  throw new NotImplementedError(`GET ${T}/${tenantId}/sites/${siteId}/members`, 'WEB-M10');
}
