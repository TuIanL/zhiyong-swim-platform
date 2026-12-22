import { NotImplementedError, request } from '../client';
import type {
  AnalysisTask,
  CreateAnalysisTaskInput,
  EventPage,
  Page,
  ReportData,
} from '../types';

function prefix(tenantId: string, siteId: string): string {
  return `/tenants/${tenantId}/sites/${siteId}`;
}

/** [MOCK:WEB-M02] 云端分析任务 Change 尚未实施（PR 1），真实实现先抛错。 */
export function createAnalysisTask(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: CreateAnalysisTaskInput,
  idempotencyKey: string,
): Promise<AnalysisTask> {
  void tenantId;
  void siteId;
  void sessionId;
  void input;
  void idempotencyKey;
  throw new NotImplementedError('createAnalysisTask', 'WEB-M02');
}

/** [MOCK:WEB-M02] 真实实现先抛错。 */
export function listSessionAnalysisTasks(
  tenantId: string,
  siteId: string,
  sessionId: string,
  params: { capture_id?: string; cursor?: string | null; limit?: number } = {},
): Promise<Page<AnalysisTask>> {
  const search = new URLSearchParams();
  if (params.capture_id) search.set('capture_id', params.capture_id);
  if (params.cursor) search.set('cursor', params.cursor);
  if (params.limit) search.set('limit', String(params.limit));
  const qs = search.toString();
  throw new NotImplementedError(
    `GET ${prefix(tenantId, siteId)}/training-sessions/${sessionId}/analysis-tasks${qs ? `?${qs}` : ''}`,
    'WEB-M02',
  );
}

/** [MOCK:WEB-M02] 真实实现先抛错。 */
export function getAnalysisTask(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<AnalysisTask> {
  void tenantId;
  void siteId;
  void taskId;
  throw new NotImplementedError('getAnalysisTask', 'WEB-M02');
}

/** [MOCK:WEB-M03] 事件流真实实现先抛错（将来走真实轮询）。 */
export function listAnalysisTaskEvents(
  tenantId: string,
  siteId: string,
  taskId: string,
  afterSequence = 0,
): Promise<EventPage> {
  const search = new URLSearchParams();
  if (afterSequence > 0) search.set('after_sequence', String(afterSequence));
  const qs = search.toString();
  throw new NotImplementedError(
    `GET ${prefix(tenantId, siteId)}/analysis-tasks/${taskId}/events${qs ? `?${qs}` : ''}`,
    'WEB-M03',
  );
}

/** [MOCK:WEB-M02] 真实实现先抛错。 */
export function requestAnalysisTaskCancellation(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<AnalysisTask> {
  void tenantId;
  void siteId;
  void taskId;
  throw new NotImplementedError('requestAnalysisTaskCancellation', 'WEB-M02');
}

/** [MOCK:WEB-M02] 网页一般不直接调用，真实实现先抛错。 */
export function getAnalysisResult(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  void tenantId;
  void siteId;
  void taskId;
  throw new NotImplementedError('getAnalysisResult', 'WEB-M02');
}

// 保留 request 引用，避免将来接入真实接口时忘记导入（当前均为 Mock 占位）。
void request;
