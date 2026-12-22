/**
 * 样稿演示数据。对应登记项：WEB-M02/M03（任务与进度）、WEB-M04（报告）、WEB-M05（数值）、
 * WEB-M06/M07（学员与学员读取）、WEB-M09（角色切换）。真实接口就绪后整个文件删除。
 */
import type { Diagnostic, Metric, PublicationState, ReportData, TaskError, TaskState } from '../api/types';

export const MOCK_IDS = 'WEB-M02 至 M07、M09';
export const ME = 'a1'; // 学员端演示身份

export interface Lane {
  lane: number;
  athleteId: string;
  name: string;
  taskId: string;
  state: TaskState;
  fraction: number;
  error?: TaskError;
  report?: ReportData;
}
export interface PoolSession {
  id: string;
  title: string;
  day: string;
  time: string;
  daysAgo: number;
  lanes: Lane[];
}

const NAMES: Record<string, string> = { a1: '林知夏', a2: '周屿', a3: '沈嘉禾', a4: '何亦舟', a5: '许漫', a6: '唐一诺' };
const SITE = '东区游泳馆';

const ok = (metric_key: string, display_name: string, unit: string, unit_display: string, value: number): ReportData['metrics'][number] =>
  ({ metric_key, display_name, unit, unit_display, availability: 'available', value, evidence_refs: [] });
const no = (metric_key: string, display_name: string, unit: string, reason_code: string, reason_text: string): ReportData['metrics'][number] =>
  ({ metric_key, display_name, unit, unit_display: '', availability: 'unavailable', reason_code, reason_text, evidence_refs: [] } satisfies Metric & { display_name: string; unit_display: string; reason_text: string });

const diag = (key: string, severity: Diagnostic['severity'], confidence: number, review: Diagnostic['review_state'], title: string, text: string, ev: string[]): ReportData['diagnostics'][number] =>
  ({ diagnostic_key: key, rule_version: '1', severity, confidence, review_state: review, metric_refs: [], evidence_refs: ev, title, text });

export function makeReport(taskId: string, s: { id: string; title: string; day: string; time: string }, athleteId: string, state: PublicationState, v: { rate: number; le: number; re: number; lk: number }): ReportData {
  const manifest = {
    pipeline: { id: 'freestyle.basic', version: '1' }, models: [], pose_schema: 'coco17', metrics_schema_version: '1',
    diagnostics_rule_version: '1', report_schema_version: '1', engine_build: 'demo', provenance: { kind: 'mock' as const },
  };
  return {
    report_schema_version: '1', report_revision: 1, generated_at: '2026-12-22T12:40:00Z',
    binding: { analysis_task_id: taskId, analysis_run_id: `${taskId}-r1`, attempt: 1, input_id: `${taskId}-i`, input_revision: 1, profile_id: 'freestyle.basic', profile_version: 1, session_id: s.id, capture_id: `${taskId}-c`, result_digest: 'demo' },
    provenance: { kind: 'mock', placeholder_id: 'WEB-M05', label: '演示数据，非真实分析' },
    session_display: { title: s.title, site_name: SITE, site_timezone: 'Asia/Shanghai', started_at: `${s.day} ${s.time}`, athlete_display_name: NAMES[athleteId] },
    quality_gate: { status: 'degraded', checks: [], summary_text: '画面清楚，可以用来看动作。右膝有一段被水花挡住，没有给出数值。', checks_text: {} },
    metrics: [
      ok('freestyle.cycle_rate', '划频', '{cycle}.min-1', '次/分', v.rate),
      ok('freestyle.left_elbow_mean', '左肘平均角度', 'deg', '°', v.le),
      ok('freestyle.right_elbow_mean', '右肘平均角度', 'deg', '°', v.re),
      ok('freestyle.left_knee_mean', '左膝平均角度', 'deg', '°', v.lk),
      no('freestyle.right_knee_mean', '右膝平均角度', 'deg', 'occluded', '被水花挡住'),
      no('freestyle.speed', '游速', 'm.s-1', 'uncalibrated', '泳道还没标定'),
      no('freestyle.stroke_length', '划幅', 'm', 'uncalibrated', '泳道还没标定'),
    ],
    diagnostics: [
      diag('freestyle.left_elbow_low', 'major', 0.82, 'needs_review', '左臂抱水时，肘部掉下去了',
        `左肘平均 ${v.le}°，比右肘小 ${v.re - v.le}°。前臂没有立起来，抱到的水偏少。`, ['e1', 'e2']),
      diag('freestyle.entry_cross', 'minor', 0.74, 'auto_confirmed', '右手入水点偏向身体中线',
        '入水位置越过了肩膀的延长线，身体容易跟着左右摆。', ['e3']),
      diag('freestyle.visibility', 'info', 0.91, 'needs_review', '右膝有一段看不清',
        '打腿的水花挡住了右膝，这一项没有给出角度，请看原片确认。', ['e4']),
    ],
    evidence: [
      { evidence_id: 'e1', kind: 'time_range', media_ref_id: 'm', start_ms: 4200, end_ms: 6100 },
      { evidence_id: 'e2', kind: 'time_range', media_ref_id: 'm', start_ms: 15300, end_ms: 17400 },
      { evidence_id: 'e3', kind: 'time_range', media_ref_id: 'm', start_ms: 9000, end_ms: 10400 },
      { evidence_id: 'e4', kind: 'time_range', media_ref_id: 'm', start_ms: 19800, end_ms: 23600 },
    ],
    version_manifest: { ...manifest, display_summary: '自由泳侧面基础分析，第 1 版' },
    publication: { state },
  };
}

type Seed = [athlete: string, state: TaskState, fraction: number, pub?: PublicationState];
function session(id: string, title: string, day: string, time: string, daysAgo: number, k: number, seeds: Seed[]): PoolSession {
  const s = { id, title, day, time };
  return {
    ...s, daysAgo,
    lanes: seeds.map(([a, state, fraction, pub], i) => ({
      lane: i + 1, athleteId: a, name: NAMES[a], taskId: `${id}-${a}`, state, fraction,
      error: state === 'failed' ? { code: 'input_unavailable', message: '主机上没找到这段录像' } : undefined,
      report: state === 'succeeded' ? makeReport(`${id}-${a}`, s, a, pub ?? 'pending_review', valuesFor(i, k)) : undefined,
    })),
  };
}
export const valuesFor = (i: number, k: number) => ({ rate: 42 - k * 2 + ((i * 3) % 7), le: 104 - k * 3 + ((i * 5) % 11), re: 121 - k + ((i * 4) % 9), lk: 152 + ((i * 3) % 8) });

export const seedSessions = (): PoolSession[] => [
  session('s4', '自由泳抱水专项', '12 月 22 日 周二', '19:00', 0, 0, [
    ['a1', 'succeeded', 1], ['a2', 'running', 0.58], ['a3', 'succeeded', 1, 'published'],
    ['a4', 'running', 0.27], ['a5', 'failed', 0.12], ['a6', 'queued', 0],
  ]),
  session('s3', '有氧耐力', '12 月 19 日 周六', '09:30', 3, 1, [
    ['a1', 'succeeded', 1, 'published'], ['a2', 'succeeded', 1, 'published'], ['a3', 'succeeded', 1], ['a5', 'succeeded', 1, 'published'],
  ]),
  session('s2', '打腿与身体位置', '12 月 15 日 周二', '19:00', 7, 2, [
    ['a1', 'failed', 0.3], ['a2', 'succeeded', 1, 'published'], ['a3', 'succeeded', 1, 'published'], ['a4', 'succeeded', 1, 'published'], ['a6', 'succeeded', 1, 'published'],
  ]),
  session('s1', '技术摸底', '12 月 8 日 周二', '19:00', 14, 3, [
    ['a1', 'succeeded', 1, 'published'], ['a2', 'succeeded', 1, 'published'], ['a3', 'succeeded', 1, 'published'],
    ['a4', 'succeeded', 1, 'published'], ['a5', 'succeeded', 1, 'published'], ['a6', 'succeeded', 1, 'published'],
  ]),
];
