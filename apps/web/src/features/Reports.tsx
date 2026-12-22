import { useState } from 'react';
import { Link } from 'react-router';
import type { PublicationState } from '@/api';
import { elbowGap, num, startOf, useArchive, useWs } from '@/app/data';
import { formatShortDate } from '@/lib/time';
import { Arrow, Cap, Empty, Failed, Loading } from '@/ui/bits';

const TABS: [PublicationState, string][] = [['pending_review', '待复核'], ['published', '已发布'], ['withdrawn', '已撤回']];
export function Reports() {
  const ws = useWs();
  const all = useArchive();
  const [pick, setTab] = useState<PublicationState | null>(null);
  const [find, setFind] = useState('');
  const [more, setMore] = useState(24);
  if (all.error) return <Failed error={all.error} retry={() => void all.refetch()} />;
  if (!all.data) return <Loading text="正在翻报告" />;
  const of = (t: PublicationState) => all.data.filter((e) => e.report.publication.state === t);
  const tab = pick ?? (of('pending_review').length ? 'pending_review' : 'published');
  const shown = of(tab).filter((e) => !find.trim() || e.name.includes(find.trim()) || e.session.title?.includes(find.trim()));
  return (
    <main className="page">
      <div className="title"><h1>{of('pending_review').length ? `${of('pending_review').length} 份报告等你复核` : '报告都复核完了'}</h1>
        <input type="search" className="find" placeholder="找学员或课程" aria-label="找学员或课程" value={find} onChange={(e) => setFind(e.target.value)} /></div>
      <div className="tally" role="group" aria-label="报告状态">{TABS.map(([t, text]) => <button key={t} type="button" aria-pressed={tab === t} onClick={() => { setTab(t); setMore(24); }}>{text}<b>{of(t).length}</b></button>)}</div>
      {!shown.length && <Empty title={find ? '没有找到' : '这里没有报告'} />}
      <ul className="sheets">{shown.slice(0, more).map((e) => {
        const gap = elbowGap(e.report), rate = num(e.report, 'freestyle.cycle_rate');
        return (
          <li key={e.taskId}><Link to={ws.to(`reports/${e.taskId}`)}>
            <Cap name={e.name} tone={tab === 'published' ? 'done' : tab === 'withdrawn' ? 'wait' : 'todo'} />
            <span className="who"><strong>{e.name}</strong><span>{e.session.title || '未命名训练课'}，{formatShortDate(startOf(e.session), ws.site.timezone)}</span></span>
            <span className="say">{e.report.diagnostics[0]?.title}</span>
            <span className="n">{rate === undefined ? <small>没有数值</small> : <>{rate}<small>次/分</small></>}</span>
            <span className="n">{gap === undefined ? '' : <>{gap}°<small>肘差</small></>}</span><Arrow />
          </Link></li>
        );
      })}</ul>
      {shown.length > more && <button type="button" className="line mid" onClick={() => setMore(more + 24)}>再看 {Math.min(24, shown.length - more)} 份</button>}
    </main>
  );
}
