import type {
  AnalysisEvent,
  AnalysisTask,
  AthleteProfile,
  Device,
  EdgeNode,
  MediaSyncRequest,
  ReportData,
  SessionParticipant,
  SessionTrainingTask,
  Site,
  Tenant,
  TrainingSession,
  User,
  VideoAsset,
  Role,
  TaskError,
} from '@/api/types';
import { createSeedDatabase } from './seed';
import type { ReportTemplate } from './reportFactory';

export interface MembershipRecord {
  tenant_id: string;
  user_id: string;
  role: Role;
}

export interface SimulationState {
  /** 已完成的事件推进步数 */
  progressStep: number;
  outcome: 'succeeded' | 'failed';
  error?: TaskError;
  runId?: string;
  runStartedAt?: string;
  /** 任务进入运行态前的排队 tick 计数（0 表示下一 tick 即开始） */
  queuedTicks: number;
  /** 仅用于“取消请求”确认：引擎看到 cancel_requested_at 后在下一 tick 取消 */
  cancelTicks: number;
  /** 成功时生成的报告模板 */
  template?: ReportTemplate;
}

export interface MockDb {
  users: User[];
  passwords: Map<string, string>;
  tenants: Array<Omit<Tenant, 'role'>>;
  memberships: MembershipRecord[];
  sites: Site[];
  siteAccess: Array<{ site_id: string; user_id: string }>;
  sessions: TrainingSession[];
  /** key = session_id */
  trainingTasks: Map<string, SessionTrainingTask>;
  edgeNodes: EdgeNode[];
  devices: Device[];
  videoAssets: VideoAsset[];
  assetPlayback: Map<string, string>;
  assetSession: Map<string, string>;
  mediaSyncRequests: MediaSyncRequest[];
  tasks: AnalysisTask[];
  /** key = analysis_task_id，按 sequence 升序 */
  events: Map<string, AnalysisEvent[]>;
  /** key = analysis_task_id */
  reports: Map<string, ReportData>;
  sim: Map<string, SimulationState>;
  athletes: AthleteProfile[];
  participants: SessionParticipant[];
  /** 幂等键缓存：`${scope}:${key}` → 结果 */
  idempotency: Map<string, unknown>;
  meta: {
    seededAt: number;
  };
}

let dbInstance: MockDb | null = null;

export function getDb(): MockDb {
  if (!dbInstance) {
    dbInstance = createSeedDatabase();
  }
  return dbInstance;
}

/** 仅测试使用：重置内存数据。 */
export function resetDb(): MockDb {
  dbInstance = createSeedDatabase();
  return dbInstance;
}
