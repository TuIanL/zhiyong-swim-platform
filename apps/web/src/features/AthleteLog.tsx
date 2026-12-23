import { useQueries, useQuery } from '@tanstack/react-query';
import { useRef } from 'react';
import { Link } from 'react-router';
import { api } from '@/api';
import { Account } from '@/app/App';
import { useAuth } from '@/app/auth';
import { num, startOf } from '@/app/data';
import { formatDateTime, formatRelative } from '@/lib/time';
import { SplitView, type Motion } from '@/scene/SplitView';
import { Arrow, Empty, Failed, Loading, Mark } from '@/ui/bits';

export const useMyRecords = () => useQuery({ queryKey: ['me', 'records'], queryFn: () => api.listMyTrainingRecords() });
export const myReport = (id: string) => ({ queryKey: ['me', 'report', id], queryFn: () => api.getMyReport(id) });

export function AthleteLog() {
  const name = useAuth().session?.user.display_name ?? '';
  const motion = useRef<Motion>({ phase: 0.3, playing: true, goal: null });
  const records = useMyRecords();
  const reports = useQueries({ queries: (records.data ?? []).map((r) => ({ ...myReport(r.reports[0]?.analysis_task_id ?? ''), enabled: r.reports.length > 0 })) });
  const rate = (i: number) => num(reports[i]?.data, 'freestyle.cycle_rate');
  const known = (records.data ?? []).map((r, i) => ({ r, rate: rate(i) })).filter((x) => x.rate !== undefined);
  const latest = known[0], first = known.at(-1);
  const diff = latest && first ? (latest.rate ?? 0) - (first.rate ?? 0) : 0;
  return (
    <main className="log">
      <section className="split short">
        <SplitView cap={name[0] ?? ''} motion={motion} line={0.56} span={2.9} deep={0.6} />
        <div className="above"><div className="bar"><Mark /><Account role="学员" /></div><h1>{name}</h1></div>
      </section>
      <section className="descent">
        {records.error ? <Failed error={records.error} retry={() => void records.refetch()} /> : !records.data ? <Loading text="正在翻你的训练记录" /> : !records.data.length ? <Empty title="上完第一节课，这里就会有记录" /> : <>
          <div className="now">{latest && <><p>最近一次划频</p><strong>{latest.rate}</strong><em>次/分</em>{diff !== 0 && first && <p className="diff">比{formatRelative(startOf(first.r.session)).replace('前', '前那次')}{diff > 0 ? '快' : '慢'} {Math.abs(diff)} 次</p>}</>}</div>
          <ol className="rope">{records.data.map((r, i) => {
            const id = r.reports[0]?.analysis_task_id, when = formatDateTime(startOf(r.session), r.site.timezone, 'M月D日 dddd');
            return (
              <li key={r.session.id} className={id ? '' : 'none'}><time>{formatRelative(startOf(r.session))}</time>
                {id ? <Link to={`/a/reports/${id}`}><strong>{r.session.title || '训练课'}</strong><span>{when}，{r.site.name}{rate(i) !== undefined && `，划频 ${rate(i)} 次/分`}</span><span className="tip">{reports[i]?.data?.diagnostics[0]?.title}</span><b>看报告<Arrow /></b></Link>
                  : <div><strong>{r.session.title || '训练课'}</strong><span>{when}，教练还没有发布报告</span></div>}</li>
            );
          })}</ol>
          <p className="note">越往下，训练越早。现在是演示数据（WEB-M07）。</p>
        </>}
      </section>
    </main>
  );
}
