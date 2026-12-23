import type { ReportData } from '@/api';
import { elbowGap, num } from '@/app/data';
import { gateCheckName, PUBLICATION_LABELS, readMetric } from '@/lib/display';
import { formatDateTime, formatMs } from '@/lib/time';
import { Mark } from '@/ui/bits';
import { Elbows } from './Elbows';

const GATE = { passed: '清楚', degraded: '基本清楚', blocked: '不够清楚' } as const;
const SEV = { info: '留意', minor: '小问题', major: '重点改', critical: '马上改' } as const;
/** 只在打印时出现的 A4 版式 */
export function PrintReport({ r, was }: { r: ReportData; was?: ReportData }) {
  const s = r.session_display, le = num(r, 'freestyle.left_elbow_mean'), re = num(r, 'freestyle.right_elbow_mean');
  const when = (iso?: string | null) => formatDateTime(iso, s.site_timezone);
  return (
    <article className="paper" aria-hidden="true">
      <div className="stamp">演示数据<br />非真实分析</div>
      <header><Mark /><span>自由泳技术报告</span></header>
      <h1>{s.athlete_display_name ?? '未认领录像'}</h1>
      <p className="meta">{s.title || '未命名训练课'}，{s.site_name}，{when(s.started_at)}</p>
      <section className="gate"><b>画面质量：{GATE[r.quality_gate.status]}</b><p>{r.quality_gate.summary_text}</p></section>
      <section><h2>要改的地方</h2><ol>{r.diagnostics.map((d) => <li key={d.diagnostic_key}><b>{SEV[d.severity]}</b><div><h3>{d.title}</h3><p>{d.text}</p>
        <small>录像位置 {d.evidence_refs.map((id) => r.evidence.find((e) => e.evidence_id === id)).filter((e) => e !== undefined).map((e) => `${formatMs(e.start_ms)} 到 ${formatMs(e.end_ms)}`).join('，')}</small></div></li>)}</ol></section>
      <section className="cols">
        <div><h2>指标</h2><table><thead><tr><th>项目</th><th>这次</th><th>上次</th></tr></thead><tbody>{r.metrics.map((m) => { const v = readMetric(m), p = num(was, m.metric_key); return <tr key={m.metric_key}><td>{m.display_name}</td><td>{v.available ? `${m.value} ${m.unit_display}` : v.unavailableText}</td><td>{p === undefined ? '没有' : `${p} ${m.unit_display}`}</td></tr>; })}</tbody></table></div>
        <div>{le !== undefined && re !== undefined && <Elbows l={le} r={re} was={elbowGap(was)} />}
          <ul>{r.quality_gate.checks.map((c) => <li key={c.check_key}>{gateCheckName(c.check_key)}：{r.quality_gate.checks_text[c.check_key]}</li>)}</ul></div>
      </section>
      <footer>
        <p>{PUBLICATION_LABELS[r.publication.state]}{r.publication.reviewed_by_display_name && `，由${r.publication.reviewed_by_display_name}复核于 ${when(r.publication.reviewed_at)}`}。报告生成于 {when(r.generated_at)}。</p>
        <p>{r.version_manifest.display_summary}；流程 {r.version_manifest.pipeline.id} {r.version_manifest.pipeline.version}；报告编号 {r.binding.analysis_task_id}</p>
      </footer>
    </article>
  );
}
