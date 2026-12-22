import type {
  AccessUrl,
  AssignTrainingTaskInput,
  CreateMediaSyncRequestInput,
  Device,
  EdgeNode,
  MediaSyncRequest,
  Page,
  SessionStatus,
  SessionTrainingTask,
  TrainingSession,
  TrainingTaskReceipt,
  VideoAsset,
} from '@/api/types';
import { getDb, type MockDb } from '../fixtures/db';
import { SESSION_STATUS_LABELS } from '@/lib/display';
import { canTransitionSession } from '@/lib/status';
import { ensureEngine, fulfillDueMediaSyncRequests } from '../engine';
import { DEMO_CLIP_URL } from '../fixtures/simulation';
import {
  clone,
  conflict,
  COACH_ROLES,
  delay,
  notFound,
  nowIso,
  paginate,
  requireSite,
  runtimeId,
  unprocessable,
  type SiteContext,
} from './handlerUtils';

function findSession(db: MockDb, ctx: SiteContext, sessionId: string): TrainingSession {
  const session = db.sessions.find(
    (s) => s.id === sessionId && s.tenant_id === ctx.site.tenant_id && s.site_id === ctx.site.id,
  );
  if (!session) throw notFound();
  return session;
}

function findTrainingTaskByTaskId(
  db: MockDb,
  session: TrainingSession,
  taskId: string,
): { session: TrainingSession; task: SessionTrainingTask } | null {
  const task = db.trainingTasks.get(session.id);
  if (task && task.task_id === taskId) return { session, task };
  return null;
}

export async function listTrainingSessions(
  tenantId: string,
  siteId: string,
  params: { status?: SessionStatus; limit?: number; cursor?: string | null } = {},
): Promise<Page<TrainingSession>> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const list = db.sessions
    .filter((s) => s.site_id === ctx.site.id && s.tenant_id === tenantId)
    .filter((s) => (params.status ? s.status === params.status : true))
    .sort((a, b) => {
      const diff = Date.parse(b.created_at) - Date.parse(a.created_at);
      return diff !== 0 ? diff : a.id.localeCompare(b.id);
    });
  const page = paginate(list, params.limit ?? 10, params.cursor);
  return clone(page);
}

export async function createTrainingSession(
  tenantId: string,
  siteId: string,
  input: { title?: string },
): Promise<TrainingSession> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const now = nowIso();
  const title = input.title?.trim() ? input.title.trim() : null;
  const session: TrainingSession = {
    id: runtimeId(),
    tenant_id: tenantId,
    site_id: siteId,
    created_by_user_id: ctx.user.id,
    title,
    status: 'planned',
    started_at: null,
    completed_at: null,
    cancelled_at: null,
    created_at: now,
    updated_at: now,
  };
  db.sessions.push(session);
  return { ...session };
}

export async function getTrainingSession(
  tenantId: string,
  siteId: string,
  sessionId: string,
): Promise<TrainingSession> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  return { ...findSession(db, ctx, sessionId) };
}

export async function updateTrainingSession(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: { title?: string | null; status?: SessionStatus },
): Promise<TrainingSession> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = findSession(db, ctx, sessionId);
  const now = nowIso();

  if (input.title !== undefined) {
    const trimmed = input.title?.trim();
    session.title = trimmed ? trimmed : null;
  }

  if (input.status !== undefined && input.status !== session.status) {
    const target = input.status;
    if (!canTransitionSession(session.status, target)) {
      throw conflict(
        'state_conflict',
        `训练课当前为「${SESSION_STATUS_LABELS[session.status]}」，不能直接变更为「${SESSION_STATUS_LABELS[target] ?? target}」`,
      );
    }
    if (target === 'recording') {
      session.started_at = session.started_at ?? now;
      const task = db.trainingTasks.get(session.id);
      if (task) materializeCaptureMedia(db, session, task);
    }
    if (target === 'completed') {
      session.completed_at = now;
      const task = db.trainingTasks.get(session.id);
      if (task) {
        if (task.status === 'running' || task.status === 'assigned' || task.status === 'scheduled') {
          task.status = 'completed';
          task.terminal_at = now;
          task.projection_revision += 1;
        }
        // 录制完成：补齐采集时间与云端视频，保证后续分析有可用输入。
        materializeCaptureMedia(db, session, task);
      }
    }
    if (target === 'cancelled') {
      session.cancelled_at = now;
      const task = db.trainingTasks.get(session.id);
      if (task && ['scheduled', 'assigned', 'running'].includes(task.status)) {
        task.status = 'cancelled';
        task.terminal_at = now;
        task.task_version += 1;
        task.projection_revision += 1;
      }
    }
    session.status = target;
  }

  session.updated_at = now;
  return { ...session };
}

/**
 * Mock 的 Edge 模拟：开始录制后补齐采集时间，并为每条采集生成一条 ready 的云端视频资产；
 * 这样新建训练课 → 录制 → 完成 → 开始分析的演示流程可以完整跑通。
 */
function materializeCaptureMedia(
  db: MockDb,
  session: TrainingSession,
  task: SessionTrainingTask,
): void {
  const now = nowIso();
  const node = db.edgeNodes.find((n) => n.id === task.edge_node_id);
  task.captures.forEach((capture, index) => {
    if (!capture.captured_at_utc) {
      const capturedMs = Date.now() + index * 1000;
      capture.captured_at_utc = new Date(capturedMs).toISOString();
      capture.device_observed_at_raw = new Date(capturedMs).toISOString().slice(0, 19).replace('T', ' ');
    }
    const hasReady = db.videoAssets.some(
      (asset) =>
        asset.session_id === session.id &&
        asset.source_capture_id === capture.capture_id &&
        asset.status === 'ready',
    );
    if (hasReady) return;
    const assetId = runtimeId();
    const capturedAt = capture.captured_at_utc as string;
    const asset: VideoAsset = {
      id: assetId,
      session_id: session.id,
      origin: 'edge',
      status: 'ready',
      failure_reason: null,
      source_edge_node_id: task.edge_node_id,
      source_device_id: capture.device_id,
      source_capture_id: capture.capture_id,
      capture_started_at_utc: capturedAt,
      capture_ended_at_utc: new Date(Date.parse(capturedAt) + 72_000).toISOString(),
      media_type: 'video/mp4',
      size_bytes: 246_000_000,
      created_at: now,
      updated_at: now,
    };
    db.videoAssets.push(asset);
    db.assetSession.set(assetId, session.id);
    db.assetPlayback.set(assetId, DEMO_CLIP_URL);
  });
  if (node) session.updated_at = now;
}

export async function listSessionVideoAssets(
  tenantId: string,
  siteId: string,
  sessionId: string,
  params: { limit?: number; cursor?: string | null } = {},
): Promise<Page<VideoAsset>> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = findSession(db, ctx, sessionId);
  const assets = db.videoAssets
    .filter((a) => a.session_id === session.id)
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
  return clone(paginate(assets, params.limit ?? 50, params.cursor));
}

function findAssetForSite(db: MockDb, ctx: SiteContext, assetId: string): VideoAsset {
  const asset = db.videoAssets.find((a) => a.id === assetId);
  if (!asset) throw notFound();
  const session = db.sessions.find((s) => s.id === asset.session_id);
  if (!session || session.site_id !== ctx.site.id || session.tenant_id !== ctx.site.tenant_id) {
    throw notFound();
  }
  return asset;
}

export async function getVideoAsset(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<VideoAsset> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  return clone(findAssetForSite(db, ctx, assetId));
}

function buildAccessUrl(db: MockDb, asset: VideoAsset): AccessUrl {
  if (asset.status === 'pending_upload') {
    throw conflict('asset_not_ready', '视频尚未上传完成，请稍后再试');
  }
  if (asset.status === 'failed') {
    throw conflict('asset_failed', '视频上传失败，可在采集卡片上重新调取原片');
  }
  return {
    asset_id: asset.id,
    url: db.assetPlayback.get(asset.id) ?? DEMO_CLIP_URL,
    expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
    required_headers: {},
  };
}

export async function getPlaybackUrl(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<AccessUrl> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  return buildAccessUrl(db, findAssetForSite(db, ctx, assetId));
}

export async function getDownloadUrl(
  tenantId: string,
  siteId: string,
  assetId: string,
): Promise<AccessUrl> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  return buildAccessUrl(db, findAssetForSite(db, ctx, assetId));
}

export async function listEdgeNodes(tenantId: string, siteId: string): Promise<EdgeNode[]> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  return clone(db.edgeNodes.filter((n) => n.site_id === ctx.site.id));
}

export async function listDevices(tenantId: string, siteId: string): Promise<Device[]> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const nodeIds = new Set(db.edgeNodes.filter((n) => n.site_id === ctx.site.id).map((n) => n.id));
  return clone(db.devices.filter((d) => nodeIds.has(d.edge_node_id)));
}

export async function assignTrainingTask(
  tenantId: string,
  siteId: string,
  input: AssignTrainingTaskInput,
  idempotencyKey: string,
): Promise<TrainingTaskReceipt> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  if (!idempotencyKey) throw unprocessable('idempotency_key_required', '缺少 Idempotency-Key');
  const cacheKey = `assign:${tenantId}:${siteId}:${idempotencyKey}`;
  const cached = db.idempotency.get(cacheKey);
  if (cached) return clone(cached as TrainingTaskReceipt);

  const session = findSession(db, ctx, input.session_id);
  if (session.status !== 'planned' && session.status !== 'recording') {
    throw conflict(
      'state_conflict',
      `训练课当前为「${SESSION_STATUS_LABELS[session.status]}」，无法派发录像任务`,
    );
  }
  if (input.work_kind !== 'capture_demo') {
    throw unprocessable('unsupported_work_kind', '仅支持 capture_demo 录像任务');
  }
  const node = db.edgeNodes.find((n) => n.id === input.edge_node_id && n.site_id === ctx.site.id);
  if (!node || node.status !== 'active' || !node.online) {
    throw unprocessable('edge_unavailable', '所选场馆主机当前离线或不可用，请选择在线的场馆主机');
  }

  let task = db.trainingTasks.get(session.id);
  if (task && ['assigned', 'running'].includes(task.status)) {
    throw conflict('recording_already_active', '该训练课已有进行中的录像任务');
  }
  if (task && ['completed', 'cancelled'].includes(task.status)) {
    throw conflict('state_conflict', '该训练课的录像任务已结束，无法重新派发');
  }

  if (!task) {
    // 演示约定：每名参与学员录一段，并登记好对应关系；没有学员时只录一段
    const devices = db.devices.filter((d) => d.edge_node_id === node.id && d.status === 'active');
    const people = db.participants.filter((p) => p.session_id === session.id);
    const captures = devices.length === 0 ? [] : (people.length ? people : [null]).map((p, i) => {
      const capture = { capture_id: runtimeId(), device_id: devices[((p?.lane ?? i + 1) - 1) % devices.length].id };
      if (p) p.capture_id = capture.capture_id;
      return capture;
    });
    task = {
      task_id: runtimeId(),
      assignment_id: runtimeId(),
      edge_node_id: node.id,
      status: 'assigned',
      task_version: 1,
      projection_revision: 1,
      conflict_count: 0,
      captures,
    };
    db.trainingTasks.set(session.id, task);
  } else {
    task.edge_node_id = node.id;
    task.status = 'assigned';
    task.task_version += 1;
    task.projection_revision += 1;
    delete task.terminal_at;
  }

  // 录制开始：为尚无时间的采集写入拍摄时间，并准备云端视频（Mock 模拟 Edge 回传）。
  materializeCaptureMedia(db, session, task);
  session.updated_at = nowIso();
  const receipt: TrainingTaskReceipt = {
    task_id: task.task_id,
    assignment_id: task.assignment_id,
    task_version: task.task_version,
    sequence: task.projection_revision,
    status: task.status,
  };
  db.idempotency.set(cacheKey, receipt);
  ensureEngine();
  return { ...receipt };
}

export async function cancelTrainingTask(
  tenantId: string,
  siteId: string,
  taskId: string,
  input: { expected_task_version: number },
  idempotencyKey: string,
): Promise<TrainingTaskReceipt> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  if (!idempotencyKey) throw unprocessable('idempotency_key_required', '缺少 Idempotency-Key');
  const cacheKey = `cancel-training:${tenantId}:${siteId}:${idempotencyKey}`;
  const cached = db.idempotency.get(cacheKey);
  if (cached) return clone(cached as TrainingTaskReceipt);

  const session = db.sessions.find(
    (s) =>
      s.tenant_id === tenantId &&
      s.site_id === ctx.site.id &&
      db.trainingTasks.get(s.id)?.task_id === taskId,
  );
  if (!session) throw notFound();
  const found = findTrainingTaskByTaskId(db, session, taskId);
  if (!found) throw notFound();
  const task = found.task;
  if (task.task_version !== input.expected_task_version) {
    throw conflict('task_version_conflict', '录像任务版本已变化，请刷新后重试');
  }
  if (!['scheduled', 'assigned', 'running'].includes(task.status)) {
    throw conflict('state_conflict', '录像任务已结束，无法取消');
  }
  const now = nowIso();
  task.status = 'cancelled';
  task.terminal_at = now;
  task.task_version += 1;
  task.projection_revision += 1;
  session.updated_at = now;

  const receipt: TrainingTaskReceipt = {
    task_id: task.task_id,
    assignment_id: task.assignment_id,
    task_version: task.task_version,
    sequence: task.projection_revision,
    status: task.status,
  };
  db.idempotency.set(cacheKey, receipt);
  return { ...receipt };
}

export async function createMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  input: CreateMediaSyncRequestInput,
): Promise<MediaSyncRequest> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = findSession(db, ctx, sessionId);
  const training = db.trainingTasks.get(session.id);
  if (!training) throw conflict('no_training_task', '尚未派发录像任务，无法调取原片');
  const capture = training.captures.find((c) => c.capture_id === input.capture_id);
  if (!capture) throw notFound();
  if (input.purpose !== 'coach_review') {
    throw unprocessable('unsupported_purpose', '当前仅支持 coach_review 用途');
  }
  const node = db.edgeNodes.find((n) => n.id === input.target_edge_node_id && n.site_id === ctx.site.id);
  if (!node) throw notFound();
  const device = db.devices.find((d) => d.id === input.target_device_id);
  if (!device) throw notFound();

  // 已有进行中的请求时直接复用，避免重复派发到 Edge。
  const existing = db.mediaSyncRequests.find(
    (r) => r.session_id === session.id && r.capture_id === input.capture_id && r.status === 'requested',
  );
  if (existing) return { ...existing };

  const now = Date.now();
  const request: MediaSyncRequest = {
    id: runtimeId(),
    session_id: session.id,
    capture_id: input.capture_id,
    target_edge_node_id: node.id,
    target_device_id: device.id,
    purpose: 'coach_review',
    status: 'requested',
    asset_id: null,
    created_at: new Date(now).toISOString(),
    expires_at: new Date(now + 30 * 60 * 1000).toISOString(),
    terminal_at: null,
  };
  db.mediaSyncRequests.push(request);
  ensureEngine();
  return { ...request };
}

function findSyncRequest(db: MockDb, sessionId: string, requestId: string): MediaSyncRequest {
  const request = db.mediaSyncRequests.find((r) => r.id === requestId && r.session_id === sessionId);
  if (!request) throw notFound();
  return request;
}

export async function getMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  requestId: string,
): Promise<MediaSyncRequest> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = findSession(db, ctx, sessionId);
  fulfillDueMediaSyncRequests(db);
  return { ...findSyncRequest(db, session.id, requestId) };
}

export async function revokeMediaSyncRequest(
  tenantId: string,
  siteId: string,
  sessionId: string,
  requestId: string,
): Promise<MediaSyncRequest> {
  await delay();
  const db = getDb();
  const ctx = requireSite(db, tenantId, siteId, COACH_ROLES);
  const session = findSession(db, ctx, sessionId);
  const request = findSyncRequest(db, session.id, requestId);
  if (request.status === 'revoked') return { ...request };
  if (request.status !== 'requested') {
    throw conflict('request_terminal', '调取请求已结束，无法撤销');
  }
  request.status = 'revoked';
  request.terminal_at = nowIso();
  return { ...request };
}
