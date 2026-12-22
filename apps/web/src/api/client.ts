import type { ApiErrorBody, AuthSession } from './types';

/** 会话存放在 sessionStorage（不是 localStorage），关闭标签页即失效。 */
export const AUTH_STORAGE_KEY = 'zl.auth.session';
export const UNAUTHORIZED_EVENT = 'zl:unauthorized';
const REQUEST_TIMEOUT_MS = 20_000;

export interface FieldErrors {
  [field: string]: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fieldErrors?: FieldErrors;

  constructor(status: number, code: string, message: string, fieldErrors?: FieldErrors) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.fieldErrors = fieldErrors;
  }
}

/** 真实接口尚未实现时的占位错误（只会在错误模式下被调用到）。 */
export class NotImplementedError extends Error {
  readonly code = 'not_implemented';
  constructor(operation: string, mockId: string) {
    super(`${operation} 暂无真实后端实现，应由 Mock（${mockId}）承接`);
    this.name = 'NotImplementedError';
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function errorMessage(error: unknown, fallback = '操作失败，请稍后重试'): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/* ------------------------------ 会话存储 ------------------------------ */

function storageAvailable(): boolean {
  try {
    return typeof window !== 'undefined' && Boolean(window.sessionStorage);
  } catch {
    return false;
  }
}

/** 有些嵌入环境不允许用 sessionStorage，这时只放在内存里 */
let memorySession: AuthSession | null = null;

export function readStoredSession(): AuthSession | null {
  if (!storageAvailable()) return memorySession;
  try {
    const raw = window.sessionStorage.getItem(AUTH_STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (
      typeof parsed === 'object' &&
      parsed !== null &&
      'access_token' in parsed &&
      'expires_at' in parsed &&
      'user' in parsed
    ) {
      return parsed as AuthSession;
    }
    return null;
  } catch {
    return null;
  }
}

export function writeStoredSession(session: AuthSession | null): void {
  memorySession = session;
  if (!storageAvailable()) return;
  if (!session) {
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
    return;
  }
  try {
    window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session));
  } catch {
    // 存不下时退回内存
  }
}

export function getAccessToken(): string | null {
  const session = readStoredSession();
  if (!session) return null;
  if (new Date(session.expires_at).getTime() <= Date.now() && !session.access_token.startsWith('mock.')) {
    return null;
  }
  return session.access_token;
}

/* ------------------------------ 请求封装 ------------------------------ */

export function getApiBaseUrl(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';
  return raw.replace(/\/+$/, '');
}

export function buildApiUrl(path: string): string {
  return `${getApiBaseUrl()}/api/v1${path.startsWith('/') ? path : `/${path}`}`;
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function mapValidationErrors(body: unknown): { message: string; fieldErrors: FieldErrors } {
  const fieldErrors: FieldErrors = {};
  if (
    typeof body === 'object' &&
    body !== null &&
    'detail' in body &&
    Array.isArray((body as { detail: unknown }).detail)
  ) {
    const detail = (body as ApiErrorBody).detail;
    if (Array.isArray(detail)) {
      for (const item of detail) {
        const loc = item.loc.filter((part) => part !== 'body' && part !== 'query' && part !== 'path');
        const key = loc.length > 0 ? loc.map(String).join('.') : '_form';
        if (!(key in fieldErrors)) fieldErrors[key] = item.msg || '填写内容有误';
      }
    }
  }
  return { message: '请检查填写内容后重试', fieldErrors };
}

async function parseError(response: Response): Promise<ApiError> {
  const status = response.status;
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // 非 JSON 响应体：按状态码给通用提示
  }

  if (status === 401) {
    const detail = extractStringDetail(body);
    return new ApiError(
      401,
      detail?.code ?? 'unauthorized',
      detail?.message ?? '登录已过期，请重新登录',
    );
  }
  if (status === 404) {
    return new ApiError(404, 'not_found', '不存在或无权访问');
  }
  if (status === 422) {
    const { message, fieldErrors } = mapValidationErrors(body);
    return new ApiError(422, 'validation_error', message, fieldErrors);
  }
  if (status === 409) {
    const detail = extractStringDetail(body);
    return new ApiError(
      409,
      detail?.code ?? 'conflict',
      detail?.message ?? '当前状态不允许此操作，请刷新后重试',
    );
  }
  const detail = extractStringDetail(body);
  if (detail) {
    return new ApiError(status, detail.code, detail.message || `请求失败（${status}）`);
  }
  return new ApiError(status, `http_${status}`, `请求失败（${status}），请稍后重试`);
}

function extractStringDetail(body: unknown): { code: string; message: string } | null {
  if (typeof body !== 'object' || body === null || !('detail' in body)) return null;
  const detail = (body as { detail: unknown }).detail;
  if (
    typeof detail === 'object' &&
    detail !== null &&
    'message' in detail &&
    typeof (detail as { message: unknown }).message === 'string'
  ) {
    const code =
      'code' in detail && typeof (detail as { code: unknown }).code === 'string'
        ? (detail as { code: string }).code
        : 'error';
    return { code, message: (detail as { message: string }).message };
  }
  return null;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  idempotencyKey?: string;
  timeoutMs?: number;
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, idempotencyKey, timeoutMs = REQUEST_TIMEOUT_MS } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = getAccessToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey;

  let response: Response;
  try {
    response = await fetch(buildApiUrl(path), {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch {
    clearTimeout(timer);
    if (timedOut) {
      throw new ApiError(0, 'timeout', '请求超时，请检查网络后重试');
    }
    throw new ApiError(0, 'network_error', '网络连接失败，请检查网络后重试');
  }
  clearTimeout(timer);

  if (!response.ok) {
    const error = await parseError(response);
    if (response.status === 401 && token && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    }
    throw error;
  }

  if (response.status === 204) {
    return undefined as T;
  }
  const text = await response.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}
