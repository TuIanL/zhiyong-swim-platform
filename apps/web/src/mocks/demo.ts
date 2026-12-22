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
  /** 课次序号，只用于生成演示数值 */
  k: number;
  lanes: Lane[];
}

const NAMES: Record<string, string> = Object.fromEntries(
  ['林知夏', '周屿', '沈嘉禾', '何亦舟', '许漫', '唐一诺', '顾南星', '陆柏川', '苏晚晴', '陈沐阳', '江予安', '宋时雨', '韩牧野', '叶青禾', '程一帆', '谢安澜', '孟知行', '白露', '方屹', '罗小满']
    .map((n, i) => [`a${i + 1}`, n]));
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
      v.re - v.le >= 12
        ? diag('freestyle.left_elbow_low', 'major', 0.82, 'needs_review', '左臂抱水时，肘部掉下去了',
          `左肘平均 ${v.le}°，比右肘小 ${v.re - v.le}°。前臂没有立起来，抱到的水偏少。`, ['e1', 'e2'])
        : diag('freestyle.kick_wide', 'major', 0.78, 'needs_review', '打腿幅度偏大，腿在往下沉',
          `两臂比较对称，左右肘只差 ${Math.abs(v.re - v.le)}°。先把打腿收小，让脚跟贴近水面。`, ['e1', 'e2']),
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

type Seed = [state: TaskState, fraction: number, pub?: PublicationState];
export const LANES = 6;
/** 演示数值：由学员序号和课次推出，保证每次打开都一样 */
export const valuesFor = (i: number, k: number) => ({
  rate: 38 + ((i * 7 + 4) % 13) - k * 2, le: 104 + ((i * 11) % 17) - k * 2, re: 121 + ((i * 5) % 7) - k, lk: 146 + ((i * 3) % 14),
});

function session(id: string, title: string, day: string, time: string, daysAgo: number, k: number, count: number, special: Record<number, Seed>): PoolSession {
  const s = { id, title, day, time };
  return {
    ...s, daysAgo, k,
    lanes: Array.from({ length: count }, (_, i): Lane => {
      const a = `a${i + 1}`, taskId = `${id}-${a}`;
      const [state, fraction, pub] = special[i + 1] ?? ['succeeded', 1, 'published'];
      return {
        lane: (i % LANES) + 1, athleteId: a, name: NAMES[a], taskId, state, fraction,
        error: state === 'failed' ? { code: 'input_unavailable', message: '主机上没找到这段录像' } : undefined,
        report: state === 'succeeded' ? makeReport(taskId, s, a, pub ?? 'pending_review', valuesFor(i, k)) : undefined,
      };
    }),
  };
}

export const seedSessions = (): PoolSession[] => [
  session('s4', '自由泳抱水专项', '12 月 22 日 周二', '19:00', 0, 0, 20, {
    1: ['succeeded', 1], 2: ['running', 0.58], 4: ['running', 0.3], 5: ['failed', 0], 6: ['queued', 0], 8: ['succeeded', 1],
    9: ['succeeded', 1], 12: ['queued', 0], 13: ['queued', 0], 15: ['succeeded', 1], 16: ['succeeded', 1],
  }),
  session('s3', '有氧耐力', '12 月 19 日 周六', '09:30', 3, 1, 12, { 3: ['succeeded', 1], 7: ['succeeded', 1] }),
  session('s2', '打腿与身体位置', '12 月 15 日 周二', '19:00', 7, 2, 8, { 1: ['failed', 0] }),
  session('s1', '技术摸底', '12 月 8 日 周二', '19:00', 14, 3, 20, {}),
];
