import { request } from '../client';
import type {
  AccessUrl,
  AssignTrainingTaskInput,
  CreateMediaSyncRequestInput,
  Device,
  EdgeNode,
  MediaSyncRequest,
  Page,
  SessionStatus,
  Site,
  TrainingSession,
  TrainingTaskReceipt,
  VideoAsset,
} from '../types';

function prefix(tenantId: string, siteId: string): string {
  return `/tenants/${tenantId}/sites/${siteId}`;
}

function withQuery(path: string, params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `${path}?${qs}` : path;
}

export interface ListSessionsParams {
  status?: SessionStatus;
  limit?: number;
  cursor?: string | null;
}

export function listTrainingSessions(
  tenantId: string,
  siteId: string,
  params: ListSessionsParams = {},
): Promise<Page<TrainingSession>> {
  return request<Page<TrainingSession>>(
    withQuery(`${prefix(tenantId, siteId)}/training-sessions`, {
      status: params.status,
      limit: params.limit,
      cursor: params.cursor,
    }),
  );
}

export function createTrainingSession(
  tenantId: string,
  siteId: string,
  input: { title?: string },
): Promise<TrainingSession> {
  return request<TrainingSession>(`${prefix(tenantId, siteId)}/training-sessions`, {
    method: 'POST',
    body: input,
  });
}

export function getTrainingSession(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<TrainingSession> {
  return request<TrainingSession>(`${prefix(tenantId, siteId)}/training-sessions/${sessionId}`);
}

export function updateTrainingSession(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: { title?: string | null; status?: SessionStatus },
): Promise<TrainingSession> {
  return request<TrainingSession>(`${prefix(tenantId, siteId)}/training-sessions/${sessionId}`, {
    method: 'PATCH',
    body: input,
  });
}

export function listSessionVideoAssets(
  tenantId: string,
  siteId: string,
  sessionId: string,
  params: { limit?: number; cursor?: string | null } = {},
): Promise<Page<VideoAsset>> {
  return request<Page<VideoAsset>>(
    withQuery(`${prefix(tenantId, siteId)}/training-sessions/${sessionId}/video-assets`, {
      limit: params.limit,
      cursor: params.cursor,
    }),
  );
}

export function getVideoAsset(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<VideoAsset> {
  return request<VideoAsset>(`${prefix(tenantId, siteId)}/video-assets/${assetId}`);
}

export function getPlaybackUrl(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<AccessUrl> {
  return request<AccessUrl>(`${prefix(tenantId, siteId)}/video-assets/${assetId}/playback-url`, {
    method: 'POST',
  });
}

export function getDownloadUrl(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<AccessUrl> {
  return request<AccessUrl>(`${prefix(tenantId, siteId)}/video-assets/${assetId}/download-url`, {
    method: 'POST',
  });
}

export function listEdgeNodes(tenantId: string, siteId: string): Promise<EdgeNode[]> {
  return request<EdgeNode[]>(`${prefix(tenantId, siteId)}/edge-nodes`);
}

export function listDevices(tenantId: string, siteId: string): Promise<Device[]> {
  return request<Device[]>(`${prefix(tenantId, siteId)}/devices`);
}

export function assignTrainingTask(
  tenantId: string,
  siteId: string,
  input: AssignTrainingTaskInput,
  idempotencyKey: string,
): Promise<TrainingTaskReceipt> {
  return request<TrainingTaskReceipt>(`${prefix(tenantId, siteId)}/training-tasks`, {
    method: 'POST',
    body: input,
    idempotencyKey,
  });
}

export function cancelTrainingTask(
  tenantId: string,
  siteId: string,
  taskId: string,
  input: { expected_task_version: number },
  idempotencyKey: string,
): Promise<TrainingTaskReceipt> {
  return request<TrainingTaskReceipt>(`${prefix(tenantId, siteId)}/training-tasks/${taskId}/cancel`, {
    method: 'POST',
    body: input,
    idempotencyKey,
  });
}

export function createMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: CreateMediaSyncRequestInput,
): Promise<MediaSyncRequest> {
  return request<MediaSyncRequest>(
    `${prefix(tenantId, siteId)}/training-sessions/${sessionId}/media-sync-requests`,
    { method: 'POST', body: input },
  );
}

export function getMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  requestId: string,
): Promise<MediaSyncRequest> {
  return request<MediaSyncRequest>(
    `${prefix(tenantId, siteId)}/training-sessions/${sessionId}/media-sync-requests/${requestId}`,
  );
}

export function revokeMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  requestId: string,
): Promise<MediaSyncRequest> {
  return request<MediaSyncRequest>(
    `${prefix(tenantId, siteId)}/training-sessions/${sessionId}/media-sync-requests/${requestId}/revoke`,
    { method: 'POST' },
  );
}

export type { Site };
