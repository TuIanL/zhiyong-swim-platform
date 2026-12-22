import { useRef } from 'react';
import type { Role } from '../main';
import { useStore } from '../lib/store';
import { ME } from '../mocks/demo';
import { SplitView, type Motion } from '../scene/SplitView';
import { Mark, RoleSwitch } from './Brand';
import { Arrow } from './CoachPool';

const ago = (d: number) => (d === 0 ? '今天' : `${d} 天前`);

export function AthleteLog({ open, swap }: { open: (task: string) => void; swap: (r: Role) => void }) {
  const { sessions } = useStore();
  const motion = useRef<Motion>({ phase: 0.3, playing: true, goal: null });
  const mine = sessions.flatMap((s) => {
    const l = s.lanes.find((x) => x.athleteId === ME);
    if (!l) return [];
    const report = l.report?.publication.state === 'published' ? l.report : undefined;
    return [{ s, name: l.name, report, rate: report?.metrics.find((m) => m.metric_key === 'freestyle.cycle_rate')?.value }];
  });
  const withRate = mine.filter((m) => m.rate !== undefined);
  const latest = withRate[0], first = withRate.at(-1);
  const diff = latest && first ? (latest.rate ?? 0) - (first.rate ?? 0) : 0;

  return (
    <main className="log">
      <section className="split short">
        <SplitView cap={mine[0]?.name[0] ?? ''} motion={motion} line={0.56} span={2.9} deep={0.6} />
        <div className="above">
          <div className="bar"><Mark /><RoleSwitch role="athlete" swap={swap} /></div>
          <h1>{mine[0]?.name}</h1>
        </div>
      </section>
      <section className="descent">
        {latest && (
          <div className="now">
            <p>最近一次划频</p>
            <strong>{latest.rate}</strong><em>次/分</em>
            {diff !== 0 && <p className="diff">比两周前{diff > 0 ? '快' : '慢'} {Math.abs(diff)} 次</p>}
          </div>
        )}
        <ol className="rope">
          {mine.map(({ s, report, rate }) => (
            <li key={s.id} className={report ? '' : 'none'}>
              <time>{ago(s.daysAgo)}</time>
              {report ? (
                <button type="button" onClick={() => open(report.binding.analysis_task_id)}>
                  <strong>{s.title}</strong><span>{s.day}，划频 {rate} 次/分</span>
                  <span className="tip">{report.diagnostics[0]?.title}</span>
                  <b>看报告<Arrow /></b>
                </button>
              ) : <div><strong>{s.title}</strong><span>{s.day}，暂无报告</span></div>}
            </li>
          ))}
        </ol>
        <p className="note">越往下，训练越早。设计样稿，数据为演示。</p>
      </section>
    </main>
  );
}
