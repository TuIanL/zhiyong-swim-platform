/**
 * 智泳云枢前端 API 类型。
 * 5.1 为后端已有真实契约；5.2 为后端已定稿尚未实现（Mock，WEB-Mxx）的类型。
 * 时间一律 ISO 8601（UTC），ID 一律 UUID 字符串。
 */

/* ------------------------------------------------------------------ */
/* 通用                                                                */
/* ------------------------------------------------------------------ */

export type Role = 'owner' | 'admin' | 'coach' | 'athlete';

export interface User {
  id: string;
  email: string;
  display_name: string;
}

export interface AuthSession {
  access_token: string;
  token_type: 'bearer';
  expires_at: string;
  user: User;
}

export interface Tenant {
  id: string;
  name: string;
  slug: string;
  /** 当前用户在该机构中的角色 */
  role: Role;
}

export interface Member {
  user_id: string;
  display_name: string;
  role: Role;
}

export interface Site {
  id: string;
  tenant_id: string;
  name: string;
  address: string;
  timezone: string;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

/* ------------------------------------------------------------------ */
/* 训练课与视频                                                         */
/* ------------------------------------------------------------------ */

export type SessionStatus = 'planned' | 'recording' | 'completed' | 'cancelled';

/**
 * 状态机：
 * planned → recording | cancelled
 * recording → completed | cancelled
 * completed / cancelled 为终态
 */
export interface TrainingSession {
  id: string;
  tenant_id: string;
  site_id: string;
  created_by_user_id: string;
  title: string | null;
  status: SessionStatus;
  started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  created_at: string;
  updated_at: string;
}

export type AssetStatus = 'pending_upload' | 'ready' | 'failed';

export interface VideoAsset {
  id: string;
  session_id: string;
  origin: 'edge' | 'manual' | 'derived';
  status: AssetStatus;
  failure_reason: string | null;
  source_edge_node_id: string | null;
  source_device_id: string | null;
  source_capture_id: string | null;
  capture_started_at_utc: string | null;
  capture_ended_at_utc: string | null;
  media_type: string | null;
  size_bytes: number | null;
  created_at: string;
  updated_at: string;
}

export interface AccessUrl {
  asset_id: string;
  url: string;
  expires_at: string;
  required_headers: Record<string, string>;
}

export interface EdgeNode {
  id: string;
  site_id: string;
  name: string;
  status: 'pending' | 'active' | 'disabled';
  last_seen_at: string | null;
  online: boolean;
  software_version: string | null;
  health_status: 'ok' | 'degraded' | 'unknown' | null;
}

export interface Device {
  id: string;
  edge_node_id: string;
  name: string;
  kind: 'camera';
  status: 'active' | 'disabled';
}

/** 录像任务回执（把训练课派给 Edge 主机去录） */
export interface TrainingTaskReceipt {
  task_id: string;
  assignment_id: string;
  task_version: number;
  sequence: number;
  status: string;
}

/** 按需调取原片 */
export interface MediaSyncRequest {
  id: string;
  session_id: string;
  capture_id: string;
  target_edge_node_id: string;
  target_device_id: string;
  purpose: 'coach_review' | 'analysis_rerun' | 'export';
  status: 'requested' | 'fulfilled' | 'expired' | 'revoked';
  asset_id: string | null;
  created_at: string;
  expires_at: string;
  terminal_at: string | null;
}

/** 业务错误：4xx/5xx body 为 {"detail":{"code":"...","message":"..."}} */
export interface ApiErrorBody {
  detail:
    | { code: string; message: string }
    | Array<{ loc: (string | number)[]; msg: string; type: string }>;
}

/* ------------------------------------------------------------------ */
/* 5.2 后端已定稿、尚未实现（Mock，类型按此对齐）                       */
/* ------------------------------------------------------------------ */

/** 一次录像产生的一条采集记录（WEB-M01） */
export interface Capture {
  capture_id: string;
  device_id: string;
  captured_at_utc?: string;
  device_observed_at_raw?: string;
}

/** GET .../training-sessions/{id}/training-task（WEB-M01） */
export interface SessionTrainingTask {
  task_id: string;
  assignment_id: string;
  edge_node_id: string;
  status: string;
  task_version: number;
  projection_revision: number;
  terminal_at?: string;
  conflict_count: number;
  captures: Capture[];
}

/* ---------------------------- 分析任务 ---------------------------- */

export type TaskState = 'accepted' | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type ProvenanceKind = 'engine' | 'mock';

export interface VersionManifest {
  pipeline: { id: string; version: string };
  models: { name: string; version: string; sha256: string }[];
  pose_schema: string | null;
  metrics_schema_version: string;
  diagnostics_rule_version: string;
  report_schema_version: string;
  engine_build: string;
  provenance: { kind: ProvenanceKind };
}

export interface TaskError {
  code: string;
  message: string;
  retryable?: boolean;
}

export interface AnalysisRun {
  analysis_run_id: string;
  attempt: number;
  started_at: string;
  finished_at?: string;
  version_manifest: VersionManifest;
  state: 'running' | 'succeeded' | 'failed' | 'cancelled';
  error?: TaskError;
}

export interface AnalysisTask {
  contract: 'analysis-gateway';
  contract_version: 1;
  analysis_task_id: string;
  input: { input_id: string; input_revision: number };
  analysis_profile: { profile_id: string; profile_version: number };
  created_at: string;
  updated_at: string;
  state: TaskState;
  latest_run?: AnalysisRun;
  error?: TaskError;
  /** Cloud 附加来源摘要（Mock 时按此造数据） */
  session_id: string;
  capture_id: string;
  rerun_of_task_id?: string | null;
  cancel_requested_at?: string | null;
}

export type AnalysisEvent =
  | {
      sequence: number;
      occurred_at: string;
      analysis_task_id: string;
      type: 'state_changed';
      state: TaskState;
    }
  | {
      sequence: number;
      occurred_at: string;
      analysis_task_id: string;
      type: 'progress';
      progress: { stage: string; fraction: number };
    }
  | {
      sequence: number;
      occurred_at: string;
      analysis_task_id: string;
      type: 'run_started';
      analysis_run_id: string;
      attempt: number;
    }
  | {
      sequence: number;
      occurred_at: string;
      analysis_task_id: string;
      type: 'run_finished';
      analysis_run_id: string;
      attempt: number;
      state: 'succeeded' | 'failed' | 'cancelled';
      error?: TaskError;
    };

export interface EventPage {
  items: AnalysisEvent[];
  next_after_sequence: number;
}

/* ------------------------- 分析结果与报告 ------------------------- */

export type Availability = 'available' | 'unavailable' | 'blocked';

export interface Metric {
  metric_key: string;
  unit: string;
  availability: Availability;
  value?: number;
  reason_code?: string;
  evidence_refs: string[];
}

export type GateStatus = 'passed' | 'degraded' | 'blocked';

export interface QualityGate {
  status: GateStatus;
  checks: { check_key: string; status: GateStatus; detail_code: string }[];
}

export type Severity = 'info' | 'minor' | 'major' | 'critical';

export interface Diagnostic {
  diagnostic_key: string;
  rule_version: string;
  severity: Severity;
  confidence: number;
  review_state: 'auto_confirmed' | 'needs_review';
  metric_refs: string[];
  evidence_refs: string[];
}

export interface Evidence {
  evidence_id: string;
  kind: 'frame' | 'time_range' | 'artifact';
  media_ref_id: string;
  start_ms?: number;
  end_ms?: number;
  frame_index?: number;
}

export type PublicationState = 'pending_review' | 'published' | 'withdrawn';

export interface ReportData {
  report_schema_version: string;
  report_revision: number;
  /** 首次派生时间，固定不变 */
  generated_at: string;
  binding: {
    analysis_task_id: string;
    analysis_run_id: string;
    attempt: number;
    input_id: string;
    input_revision: number;
    profile_id: string;
    profile_version: number;
    session_id: string;
    capture_id: string;
    result_digest: string;
  };
  /** kind=mock 时必有 placeholder_id 和 label */
  provenance: { kind: ProvenanceKind; placeholder_id?: string; label?: string };
  session_display: {
    title: string | null;
    site_name: string;
    site_timezone: string;
    started_at: string | null;
    athlete_display_name?: string | null;
  };
  quality_gate: QualityGate & { summary_text: string; checks_text: Record<string, string> };
  metrics: (Metric & { display_name: string; unit_display: string; reason_text?: string })[];
  diagnostics: (Diagnostic & { title: string; text: string })[];
  evidence: Evidence[];
  version_manifest: VersionManifest & { display_summary: string };
  publication: {
    state: PublicationState;
    reviewed_by_display_name?: string | null;
    reviewed_at?: string | null;
    withdrawn_at?: string | null;
  };
}

/* ------------------------- 学员与教练关系 ------------------------- */

export interface AthleteProfile {
  user_id: string;
  display_name: string;
  gender?: 'male' | 'female' | null;
  birth_year?: number | null;
  level?: string | null;
  note?: string | null;
  coach_user_ids: string[];
}

export interface SessionParticipant {
  session_id: string;
  athlete_user_id: string;
  lane?: number | null;
  device_id?: string | null;
  /** 这位学员对应哪条采集（前端暂定字段，需后端在关系接口里提供） */
  capture_id?: string | null;
}

/** 学员端“我的训练记录”（WEB-M07） */
export interface TrainingRecord {
  session: TrainingSession;
  site: Site;
  reports: {
    analysis_task_id: string;
    capture_id: string;
    generated_at: string;
    publication_state: 'published';
  }[];
}

/* ------------------------------------------------------------------ */
/* 请求体（前端按第 6 节整理的入参类型）                                 */
/* ------------------------------------------------------------------ */

export interface RegisterInput {
  email: string;
  password: string;
  display_name: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface CreateSiteInput {
  name: string;
  address?: string;
  timezone?: string;
}

export interface UpdateSiteInput {
  name?: string;
  address?: string;
  timezone?: string;
}

export interface AssignTrainingTaskInput {
  session_id: string;
  edge_node_id: string;
  work_kind: 'capture_demo';
}

export interface CreateMediaSyncRequestInput {
  capture_id: string;
  target_edge_node_id: string;
  target_device_id: string;
  purpose: 'coach_review';
}

export interface CreateAnalysisTaskInput {
  capture_id: string;
  rerun_of_task_id?: string;
}

export type AddMemberRole = 'admin' | 'coach' | 'athlete';
