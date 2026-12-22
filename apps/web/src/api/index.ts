/**
 * API 统一出口。
 * 页面只允许从 '@/api' 导入，不得直接 import mocks。
 * 数据模式由 VITE_DATA_MODE 决定：
 *  - mock（默认）：所有接口走前端内存 Mock，无需后端
 *  - hybrid：REAL 接口请求真实后端；MOCK 接口仍走前端 Mock
 */
import * as authEndpoints from './endpoints/auth';
import * as sessionEndpoints from './endpoints/sessions';
import * as captureEndpoints from './endpoints/captures';
import * as analysisEndpoints from './endpoints/analysis';
import * as reportEndpoints from './endpoints/reports';
import * as athleteEndpoints from './endpoints/athletes';

import * as authMock from '@/mocks/handlers/auth';
import * as sessionMock from '@/mocks/handlers/sessions';
import * as captureMock from '@/mocks/handlers/captures';
import * as analysisMock from '@/mocks/handlers/analysis';
import * as reportMock from '@/mocks/handlers/reports';
import * as athleteMock from '@/mocks/handlers/athletes';
import { MOCK_REGISTRY, type MockId } from '@/mocks/registry';

const realApi = {
  ...authEndpoints,
  ...sessionEndpoints,
  ...captureEndpoints,
  ...analysisEndpoints,
  ...reportEndpoints,
  ...athleteEndpoints,
};

export type ApiSurface = typeof realApi;
export type ApiOperation = keyof ApiSurface;

// 编译期保证 mock 实现与真实 endpoint 的函数签名、返回类型完全一致。
const mockApi: ApiSurface = {
  ...authMock,
  ...sessionMock,
  ...captureMock,
  ...analysisMock,
  ...reportMock,
  ...athleteMock,
};

export type DataMode = 'mock' | 'hybrid';

export function getDataMode(): DataMode {
  const raw = (import.meta.env.VITE_DATA_MODE as string | undefined)?.toLowerCase();
  return raw === 'hybrid' ? 'hybrid' : 'mock';
}

export const DATA_MODE: DataMode = getDataMode();

/** 操作 → Mock 登记项。未列出的操作在 hybrid 模式下走真实后端。 */
export const MOCK_OPERATION_IDS: Partial<Record<ApiOperation, MockId>> = {
  getSessionTrainingTask: 'WEB-M01',
  createAnalysisTask: 'WEB-M02',
  listSessionAnalysisTasks: 'WEB-M02',
  getAnalysisTask: 'WEB-M02',
  requestAnalysisTaskCancellation: 'WEB-M02',
  getAnalysisResult: 'WEB-M02',
  listAnalysisTaskEvents: 'WEB-M03',
  getAnalysisReport: 'WEB-M04',
  publishAnalysisReport: 'WEB-M04',
  withdrawAnalysisReport: 'WEB-M04',
  listAthletes: 'WEB-M06',
  getAthlete: 'WEB-M06',
  updateAthlete: 'WEB-M06',
  linkCoachAthlete: 'WEB-M06',
  unlinkCoachAthlete: 'WEB-M06',
  listSessionParticipants: 'WEB-M06',
  setSessionParticipants: 'WEB-M06',
  listMyTrainingRecords: 'WEB-M07',
  getMyReport: 'WEB-M07',
  listSiteMembers: 'WEB-M10',
};

/** 当前模式下的实现集合。 */
function buildApi(): ApiSurface {
  if (DATA_MODE === 'mock') return mockApi;
  const resolved: Record<string, unknown> = {};
  for (const key of Object.keys(realApi) as ApiOperation[]) {
    resolved[key] = MOCK_OPERATION_IDS[key] ? mockApi[key] : realApi[key];
  }
  return resolved as unknown as ApiSurface;
}

export const api: ApiSurface = buildApi();

/** 某操作在当前构建里是否由 Mock 承接（页面横幅 / 角标用）。 */
export function isMockOperation(operation: ApiOperation): boolean {
  return Boolean(MOCK_OPERATION_IDS[operation]);
}

/** 把一组操作映射成去重、按登记表顺序排列的 Mock ID。 */
export function mockIdsForOperations(operations: readonly ApiOperation[]): MockId[] {
  const ids = new Set<MockId>();
  for (const op of operations) {
    const id = MOCK_OPERATION_IDS[op];
    if (id) ids.add(id);
  }
  return MOCK_REGISTRY.filter((item) => ids.has(item.id)).map((item) => item.id);
}

export { DEMO_ACCOUNTS, DEMO_PASSWORD, type DemoAccount } from '@/mocks/fixtures/demoAccounts';
export { DEMO_CLIP_URL } from '@/mocks/fixtures/simulation';
export { ApiError, isApiError, errorMessage, newIdempotencyKey, readStoredSession, writeStoredSession, UNAUTHORIZED_EVENT } from './client';
export type { MockId } from '@/mocks/registry';
export { MOCK_REGISTRY } from '@/mocks/registry';
export type * from './types';
