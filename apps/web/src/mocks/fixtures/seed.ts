import type { AnalysisEvent, AnalysisRun, AnalysisTask, PublicationState, ReportData, Role, SessionStatus, TaskError, TaskState } from '@/api/types';
import type { MockDb } from './db';
import { DEMO_PASSWORD } from './demoAccounts';
import { buildVersionManifest, type ReportTemplate } from './reportFactory';
import { createReport } from './reportHelper';
import { DEMO_CLIP_URL, PROGRESS_PLAN } from './simulation';

/** 固定的演示 ID，刷新后不变 */
const uid = (kind: number, n: number) => `${String(kind).padStart(8, '0')}-0000-4000-8000-${String(n).padStart(12, '0')}`;
const TZ = 'Asia/Shanghai';
const LANES = 6;
const TENANT = uid(2, 1), SITE1 = uid(2, 101), SITE2 = uid(2, 102);

const STAFF: [n: number, email: string, name: string, role: Role][] = [
  [1, 'admin@zhiyong.demo', '沈岚', 'owner'], [2, 'hechuan@zhiyong.demo', '贺川', 'admin'],
  [3, 'coach@zhiyong.demo', '周予安', 'coach'], [4, 'coach2@zhiyong.demo', '陆明远', 'coach'],
];
const ATHLETES = ['林知夏', '周屿', '沈嘉禾', '何亦舟', '许漫', '唐一诺', '顾南星', '陆柏川', '苏晚晴', '陈沐阳', '江予安', '宋时雨', '韩牧野', '叶青禾', '程一帆', '谢安澜', '孟知行', '白露', '方屹', '罗小满'];
const LEVELS = ['提高班', '竞赛班', '基础班'];
const athleteId = (n: number) => uid(1, 10 + n);

interface Mark { state?: TaskState; steps?: number; error?: TaskError; pub?: PublicationState; template?: ReportTemplate; mock?: boolean; none?: boolean; rerun?: boolean; }
interface Plan { title: string; status: SessionStatus; site: string; hoursAgo: number; people: number[]; marks?: Record<number, Mark>; noCapture?: boolean; }
const upTo = (n: number) => Array.from({ length: n }, (_, i) => i + 1);
const ERR: Record<string, TaskError> = {
  input: { code: 'input_unavailable', message: '场馆主机未找到这段录像', retryable: true },
  gate: { code: 'quality_gate_blocked', message: '视频质量不足', retryable: false },
  engine: { code: 'engine_error', message: '分析程序出错', retryable: true },
};
const PLANS: Plan[] = [
  { title: '自由泳抱水专项', status: 'completed', site: SITE1, hoursAgo: 3, people: upTo(20), marks: {
    1: { pub: 'pending_review' }, 2: { state: 'running', steps: 4 }, 4: { state: 'running', steps: 2 }, 5: { state: 'failed', error: ERR.input },
    6: { state: 'queued' }, 8: { pub: 'pending_review' }, 9: { pub: 'pending_review' }, 12: { none: true }, 13: { none: true }, 15: { pub: 'pending_review' }, 16: { pub: 'withdrawn' },
  } },
  { title: '冲刺与出发', status: 'planned', site: SITE1, hoursAgo: -45, people: upTo(8), noCapture: true },
  { title: '有氧耐力', status: 'completed', site: SITE1, hoursAgo: 75, people: upTo(12), marks: { 3: { pub: 'pending_review' }, 7: { rerun: true }, 10: { state: 'cancelled' } } },
  { title: '打腿与身体位置', status: 'completed', site: SITE1, hoursAgo: 171, people: upTo(8), marks: { 1: { state: 'failed', error: ERR.gate }, 6: { pub: 'pending_review', template: 'blocked' }, 8: { pub: 'pending_review', mock: true } } },
  { title: '泳池换水，停课', status: 'cancelled', site: SITE1, hoursAgo: 243, people: [], noCapture: true },
  { title: '技术摸底', status: 'completed', site: SITE1, hoursAgo: 339, people: upTo(20) },
  { title: '早训分组课', status: 'recording', site: SITE2, hoursAgo: 0.4, people: [3, 7, 11, 14] },
  { title: '换气节奏', status: 'completed', site: SITE2, hoursAgo: 52, people: [2, 4, 6, 9, 14], marks: { 4: { state: 'failed', error: ERR.engine } } },
];

export function createSeedDatabase(): MockDb {
  const now = Date.now();
  const ago = (hours: number) => new Date(now - hours * 3_600_000).toISOString();
  const db: MockDb = {
    users: [], passwords: new Map(), tenants: [{ id: TENANT, name: '演示游泳俱乐部', slug: 'demo' }], memberships: [],
    sites: [
      { id: SITE1, tenant_id: TENANT, name: '东区游泳馆', address: '演示路 1 号', timezone: TZ },
      { id: SITE2, tenant_id: TENANT, name: '西区训练馆', address: '演示路 2 号', timezone: TZ },
    ],
    siteAccess: [{ site_id: SITE1, user_id: uid(1, 3) }, { site_id: SITE2, user_id: uid(1, 3) }, { site_id: SITE2, user_id: uid(1, 4) }],
    sessions: [], trainingTasks: new Map(), edgeNodes: [], devices: [], videoAssets: [], assetPlayback: new Map(), assetSession: new Map(),
    mediaSyncRequests: [], tasks: [], events: new Map(), reports: new Map(), sim: new Map(), athletes: [], participants: [], idempotency: new Map(),
    meta: { seededAt: now },
  };
  const person = (id: string, email: string, display_name: string, role: Role) => {
    db.users.push({ id, email, display_name });
    db.passwords.set(id, DEMO_PASSWORD);
    db.memberships.push({ tenant_id: TENANT, user_id: id, role });
  };
  STAFF.forEach(([n, email, name, role]) => person(uid(1, n), email, name, role));
  ATHLETES.forEach((name, i) => {
    const id = athleteId(i + 1);
    person(id, i === 0 ? 'athlete@zhiyong.demo' : `athlete${i + 1}@zhiyong.demo`, name, 'athlete');
    db.athletes.push({ user_id: id, display_name: name, gender: null, birth_year: 2008 + (i % 5), level: LEVELS[i % 3], note: null, coach_user_ids: i % 7 === 6 ? [uid(1, 3), uid(1, 4)] : [uid(1, 3)] });
  });
  const node = (n: number, site_id: string, name: string, online: boolean, hours: number) =>
    db.edgeNodes.push({ id: uid(3, n), site_id, name, status: 'active', last_seen_at: ago(hours), online, software_version: '演示版本', health_status: online ? 'ok' : 'unknown' });
  node(1, SITE1, '东区主机', true, 0.004); node(2, SITE1, '东区备用主机', false, 31); node(3, SITE2, '西区主机', true, 0.006);
  for (const [site, count] of [[1, LANES], [3, 4]]) for (let i = 1; i <= count; i++) {
    db.devices.push({ id: uid(4, site * 10 + i), edge_node_id: uid(3, site), name: `${i} 道水上水下机位`, kind: 'camera', status: site === 1 && i === 6 ? 'disabled' : 'active' });
  }

  // 先放训练课和名单，再造任务与报告：报告数值取决于课的先后
  PLANS.forEach((p, i) => {
    const id = uid(5, i + 1), start = p.hoursAgo > 0 ? ago(p.hoursAgo) : null, end = p.hoursAgo > 0 ? ago(p.hoursAgo - 1.2) : null;
    db.sessions.push({
      id, tenant_id: TENANT, site_id: p.site, created_by_user_id: uid(1, 3), title: p.title, status: p.status,
      started_at: p.status === 'cancelled' ? null : start, completed_at: p.status === 'completed' ? end : null, cancelled_at: p.status === 'cancelled' ? start : null,
      created_at: p.hoursAgo > 0 ? ago(p.hoursAgo + 20) : ago(1), updated_at: ago(Math.max(p.hoursAgo - 1.2, 0)),
    });
    const edge = p.site === SITE1 ? 1 : 3, lanes = p.site === SITE1 ? LANES : 4;
    const captureOf = (n: number) => uid(51, (i + 1) * 100 + n);
    p.people.forEach((n, at) => db.participants.push({ session_id: id, athlete_user_id: athleteId(n), lane: (at % lanes) + 1, device_id: null, capture_id: p.noCapture ? null : captureOf(n) }));
    if (p.noCapture) return;
    const captures = p.people.map((n, at) => ({ capture_id: captureOf(n), device_id: uid(4, edge * 10 + (at % lanes) + 1), captured_at_utc: new Date(Date.parse(start ?? '') + (at + 1) * 150_000).toISOString() }));
    db.trainingTasks.set(id, { task_id: uid(61, i + 1), assignment_id: uid(62, i + 1), edge_node_id: uid(3, edge), status: p.status === 'recording' ? 'running' : 'completed', task_version: 1, projection_revision: 1, conflict_count: 0, captures });
    if (p.status !== 'completed') return;
    captures.forEach((c, at) => {
      if (p.marks?.[p.people[at]]?.error === ERR.input || at % 4 === 3) return; // 这些只留在场馆主机，需要调取原片
      const asset = uid(52, (i + 1) * 100 + at);
      db.videoAssets.push({
        id: asset, session_id: id, origin: 'edge', status: 'ready', failure_reason: null, source_edge_node_id: uid(3, edge), source_device_id: c.device_id, source_capture_id: c.capture_id,
        capture_started_at_utc: c.captured_at_utc, capture_ended_at_utc: new Date(Date.parse(c.captured_at_utc) + 72_000).toISOString(), media_type: 'video/mp4', size_bytes: 246_000_000, created_at: c.captured_at_utc, updated_at: c.captured_at_utc,
      });
      db.assetSession.set(asset, id); db.assetPlayback.set(asset, DEMO_CLIP_URL);
    });
  });

  PLANS.forEach((p, i) => {
    if (p.status !== 'completed') return;
    p.people.forEach((n) => {
      const m = p.marks?.[n] ?? {};
      if (m.none) return;
      const created = now - (p.hoursAgo - 1.3) * 3_600_000 + n * 1000;
      if (m.rerun) {
        seedTask(db, i + 1, n, created, { state: 'failed', error: ERR.engine }, 1);
        seedTask(db, i + 1, n, created + 600_000, { template: 'rerun_good' }, 2, uid(60, (i + 1) * 1000 + n * 10 + 1));
      } else seedTask(db, i + 1, n, created, m, 1);
    });
  });
  return db;
}

function seedTask(db: MockDb, session: number, n: number, created: number, m: Mark, attemptNo: number, rerunOf: string | null = null): void {
  const no = session * 1000 + n * 10 + attemptNo, id = uid(60, no), runId = uid(70, no), capture = uid(51, session * 100 + n);
  const state = m.state ?? 'succeeded';
  const iso = (s: number) => new Date(created + s * 1000).toISOString();
  const events: AnalysisEvent[] = [];
  type Payload = AnalysisEvent extends infer E ? E extends AnalysisEvent ? Omit<E, 'sequence' | 'occurred_at' | 'analysis_task_id'> : never : never;
  const push = (s: number, e: Payload) => events.push({ ...e, sequence: events.length + 1, occurred_at: iso(s), analysis_task_id: id } as AnalysisEvent);
  const task: AnalysisTask = {
    contract: 'analysis-gateway', contract_version: 1, analysis_task_id: id, input: { input_id: capture, input_revision: 1 }, analysis_profile: { profile_id: 'freestyle.basic', profile_version: 1 },
    created_at: iso(0), updated_at: iso(1), state, session_id: uid(5, session), capture_id: capture, rerun_of_task_id: rerunOf, cancel_requested_at: null,
  };
  db.tasks.push(task); db.events.set(id, events);
  push(0, { type: 'state_changed', state: 'accepted' }); push(1, { type: 'state_changed', state: 'queued' });
  const sim = { progressStep: 0, outcome: 'succeeded' as const, queuedTicks: 14, cancelTicks: 0, template: m.template ?? ('normal' as const) };
  if (state === 'queued') { db.sim.set(id, sim); return; }
  push(4, { type: 'state_changed', state: 'running' }); push(4, { type: 'run_started', analysis_run_id: runId, attempt: 1 });
  const run: AnalysisRun = { analysis_run_id: runId, attempt: 1, started_at: iso(4), version_manifest: buildVersionManifest('engine'), state: 'running' };
  task.latest_run = run;
  const steps = m.steps ?? (state === 'succeeded' ? PROGRESS_PLAN.length : 2);
  PROGRESS_PLAN.slice(0, steps).forEach((x, i) => push(20 + i * 22, { type: 'progress', progress: { ...x } }));
  if (state === 'running') { db.sim.set(id, { ...sim, progressStep: steps, runId, runStartedAt: iso(4), queuedTicks: 0 }); return; }
  const end = 30 + steps * 22;
  const error = state === 'cancelled' ? { code: 'cancelled', message: '任务已取消' } : m.error;
  if (state !== 'succeeded' && state !== 'failed' && state !== 'cancelled') return;
  push(end, { type: 'run_finished', analysis_run_id: runId, attempt: 1, state, ...(error ? { error } : {}) }); push(end, { type: 'state_changed', state });
  Object.assign(run, { state, finished_at: iso(end), ...(error ? { error } : {}) });
  task.updated_at = iso(end);
  if (error) { task.error = error; return; }
  const pub = m.pub ?? 'published';
  const publication: ReportData['publication'] = pub === 'pending_review' ? { state: pub }
    : { state: pub, reviewed_by_display_name: '周予安', reviewed_at: iso(end + 900), withdrawn_at: pub === 'withdrawn' ? iso(end + 1800) : null };
  createReport(db, task, run, m.template ?? 'normal', iso(end), publication, m.mock ? { kind: 'mock', placeholder_id: 'WEB-M05', label: '占位报告，非真实分析' } : { kind: 'engine' });
}
