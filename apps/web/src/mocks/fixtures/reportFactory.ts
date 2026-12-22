import type { AnalysisRun, AnalysisTask, ReportData, Site, TrainingSession, VersionManifest } from '@/api/types';

/** normal：右膝被挡、泳道未标定；rerun_good：重跑后全部看清；blocked：画面不够好，不给数值 */
export type ReportTemplate = 'normal' | 'rerun_good' | 'blocked';

export function buildVersionManifest(kind: 'engine' | 'mock' = 'engine'): VersionManifest {
  return {
    pipeline: { id: 'freestyle.basic', version: '1.0.0' },
    models: [{ name: 'demo-pose', version: '0', sha256: 'de300000de300000de300000de300000de300000de300000de300000de300000' }],
    pose_schema: 'coco17.body.v1', metrics_schema_version: 'freestyle.metrics.v1', diagnostics_rule_version: 'demo',
    report_schema_version: 'report.v1', engine_build: 'demo-build', provenance: { kind },
  };
}

export interface DemoValues { rate: number; le: number; re: number; lk: number; rk: number; }
/** 演示数值（WEB-M05）：由学员序号和课次推出，每次打开都一样。k 越大，课越早。 */
export const demoValues = (athlete: number, k: number): DemoValues => ({
  rate: 38 + ((athlete * 7 + 4) % 13) - k * 2, le: 104 + ((athlete * 11) % 17) - k * 2, re: 121 + ((athlete * 5) % 7) - k,
  lk: 146 + ((athlete * 3) % 14), rk: 149 + ((athlete * 5) % 11),
});

interface BuildInput {
  task: AnalysisTask; run: AnalysisRun; session: TrainingSession; site: Site; template: ReportTemplate;
  athleteName: string | null; generatedAt: string; values: DemoValues;
  publication: ReportData['publication']; provenance: ReportData['provenance'];
}
type M = ReportData['metrics'][number];
type D = ReportData['diagnostics'][number];

export function buildReport({ task, run, session, site, template, athleteName, generatedAt, values: v, publication, provenance }: BuildInput): ReportData {
  const blocked = template === 'blocked', good = template === 'rerun_good';
  const metric = (metric_key: string, display_name: string, unit: string, unit_display: string, value: number, reason?: [string, string]): M => {
    const base = { metric_key, display_name, unit, unit_display, evidence_refs: [] };
    if (blocked) return { ...base, availability: 'blocked', reason_code: 'low_confidence', reason_text: '画面不够清楚' };
    return reason ? { ...base, availability: 'unavailable', reason_code: reason[0], reason_text: reason[1] } : { ...base, availability: 'available', value };
  };
  const diag = (diagnostic_key: string, severity: D['severity'], confidence: number, review_state: D['review_state'], title: string, text: string, metric_refs: string[], evidence_refs: string[]): D =>
    ({ diagnostic_key, rule_version: 'demo', severity, confidence, review_state, metric_refs, evidence_refs, title, text });
  const gap = Math.abs(v.re - v.le);
  const uncal: [string, string] = ['uncalibrated', '泳道还没标定'];
  const range = (evidence_id: string, start_ms: number, end_ms: number) => ({ evidence_id, kind: 'time_range' as const, media_ref_id: task.capture_id, start_ms, end_ms });

  const diagnostics: D[] = blocked
    ? [diag('freestyle.continuous_occlusion', 'critical', 0.95, 'needs_review', '人被水花挡住太久，这次看不准', '超过四成的画面看不清关键部位，所以没有给出数值。建议换个角度或擦净镜头后重录。', [], ['e1'])]
    : [
      v.re - v.le >= 12
        ? diag('freestyle.left_elbow_low', 'major', 0.82, 'needs_review', '左臂抱水时，肘部掉下去了', `左肘平均 ${v.le}°，比右肘小 ${gap}°。前臂没有立起来，抱到的水偏少。`, ['freestyle.left_elbow_mean', 'freestyle.right_elbow_mean'], ['e1', 'e2'])
        : diag('freestyle.kick_wide', 'major', 0.78, 'needs_review', '打腿幅度偏大，腿在往下沉', `两臂比较对称，左右肘只差 ${gap}°。先把打腿收小，让脚跟贴近水面。`, ['freestyle.left_knee_mean'], ['e1', 'e2']),
      diag('freestyle.entry_cross', 'minor', 0.74, 'auto_confirmed', '右手入水点偏向身体中线', '入水位置越过了肩膀的延长线，身体容易跟着左右摆。', [], ['e3']),
      ...(good ? [] : [diag('freestyle.visibility', 'info', 0.91, 'needs_review', '右膝有一段看不清', '打腿的水花挡住了右膝，这一项没有给出角度，请看原片确认。', ['freestyle.right_knee_mean'], ['e4'])]),
    ];
  const gate = blocked ? 'blocked' : good ? 'passed' : 'degraded';
  return {
    report_schema_version: 'report.v1', report_revision: 1, generated_at: generatedAt,
    binding: {
      analysis_task_id: task.analysis_task_id, analysis_run_id: run.analysis_run_id, attempt: run.attempt,
      input_id: task.input.input_id, input_revision: task.input.input_revision, profile_id: 'freestyle.basic', profile_version: 1,
      session_id: session.id, capture_id: task.capture_id, result_digest: 'demo',
    },
    provenance,
    session_display: { title: session.title, site_name: site.name, site_timezone: site.timezone, started_at: session.started_at, athlete_display_name: athleteName },
    quality_gate: {
      status: gate,
      checks: [
        { check_key: 'visibility', status: gate, detail_code: blocked ? 'low_visibility' : good ? 'ok' : 'partial_occlusion' },
        { check_key: 'calibration', status: 'degraded', detail_code: 'uncalibrated' },
      ],
      summary_text: blocked ? '画面看不清的时间太长，这次的结果不能当作训练结论。' : good ? '画面清楚，可以用来看动作。' : '画面清楚，可以用来看动作。右膝有一段被水花挡住，没有给出数值。',
      checks_text: {
        visibility: blocked ? '人被挡住的时间太长' : good ? '全身都看得清' : '右膝有一段被水花挡住',
        calibration: '泳道还没标定，算不了游速和划幅',
      },
    },
    metrics: [
      metric('freestyle.cycle_rate', '划频', '{cycle}.min-1', '次/分', v.rate),
      metric('freestyle.left_elbow_mean', '左肘平均角度', 'deg', '°', v.le),
      metric('freestyle.right_elbow_mean', '右肘平均角度', 'deg', '°', v.re),
      metric('freestyle.left_knee_mean', '左膝平均角度', 'deg', '°', v.lk),
      metric('freestyle.right_knee_mean', '右膝平均角度', 'deg', '°', v.rk, good ? undefined : ['occluded', '被水花挡住']),
      metric('freestyle.speed', '游速', 'm.s-1', 'm/s', 0, uncal),
      metric('freestyle.stroke_length', '划幅', 'm', 'm', 0, uncal),
    ],
    diagnostics,
    evidence: [range('e1', 1200, 3100), range('e2', 6300, 8000), range('e3', 4000, 5200), range('e4', 8400, 9600)],
    version_manifest: { ...run.version_manifest, display_summary: '自由泳侧面基础分析，第 1 版' },
    publication,
  };
}
