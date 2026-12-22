import { useEffect, useRef, useState } from 'react';
import type { Lane, PoolSession } from '../mocks/demo';
import type { Role } from '../main';
import { useStore } from '../lib/store';
import { PoolTop } from '../scene/PoolTop';
import { Mark, RoleSwitch } from './Brand';

type Tone = 'todo' | 'done' | 'busy' | 'bad';
function status(l: Lane): { tone: Tone; text: string } {
  if (l.state === 'failed') return { tone: 'bad', text: '分析失败' };
  if (l.state === 'queued' || l.state === 'accepted') return { tone: 'busy', text: '排队中' };
  if (l.state === 'running') return { tone: 'busy', text: `${Math.round(l.fraction * 100)}%` };
  if (l.report?.publication.state === 'published') return { tone: 'done', text: '已发布' };
  if (l.report?.publication.state === 'withdrawn') return { tone: 'todo', text: '已撤回' };
  return { tone: 'todo', text: '等你复核' };
}
const headline = (s: PoolSession) => {
  const n = s.lanes.filter((l) => status(l).tone === 'todo').length;
  const busy = s.lanes.filter((l) => status(l).tone === 'busy').length;
  if (n) return `${n} 份报告等你复核`;
  return busy ? `还有 ${busy} 个人在分析` : '这节课都处理完了';
};

interface Props { sessionId: string; pick: (id: string) => void; open: (task: string) => void; swap: (r: Role) => void; }

export function CoachPool({ sessionId, pick, open, swap }: Props) {
  const { sessions, rerun } = useStore();
  const s = sessions.find((x) => x.id === sessionId) ?? sessions[0];
  const [hot, setHot] = useState<number | null>(null);
  const [dive, setDive] = useState<{ x: number; y: number } | null>(null);
  const [small, setSmall] = useState(() => innerWidth < 760);
  const pool = useRef<HTMLDivElement>(null);
  const timer = useRef(0);
  useEffect(() => {
    const f = () => setSmall(innerWidth < 760);
    addEventListener('resize', f);
    return () => { removeEventListener('resize', f); clearTimeout(timer.current); };
  }, []);

  const enter = (l: Lane, i: number) => {
    const el = pool.current;
    if (!el || matchMedia('(prefers-reduced-motion: reduce)').matches) return open(l.taskId);
    setDive({ x: el.clientWidth - (small ? 90 : 270), y: ((i + 0.5) / s.lanes.length) * el.clientHeight });
    timer.current = window.setTimeout(() => open(l.taskId), 620);
  };

  return (
    <main className="coach">
      <header className="deck">
        <div className="bar"><Mark /><span className="site">东区游泳馆</span><RoleSwitch role="coach" swap={swap} /></div>
        <div className="head">
          <h1>{headline(s)}</h1>
          <p>{s.title}<span className="sep">，</span><br />{s.day} {s.time}</p>
        </div>
      </header>

      <section className="basin" style={{ '--n': s.lanes.length } as React.CSSProperties} aria-label="泳道">
        <ol className="blocks" aria-hidden="true">{s.lanes.map((l) => <li key={l.lane}>{l.lane}</li>)}</ol>
        <div className="water" ref={pool}>
          <div className={dive ? 'lens diving' : 'lens'} style={dive ? { transformOrigin: `${dive.x}px ${dive.y}px` } : undefined}>
            <PoolTop
              padL={small ? 118 : 330}
              padR={small ? 172 : 240}
              lanes={s.lanes.map((l, i) => ({ key: l.taskId, x: l.fraction, swimming: l.state === 'running', present: true, hot: hot === i }))}
            />
          </div>
          <ol className={dive ? 'lanes gone' : 'lanes'}>
            {s.lanes.map((l, i) => {
              const st = status(l);
              const inner = (
                <>
                  <span className="who">{l.name}</span>
                  <span className="end">
                    {l.error && <span className="why">{l.error.message}</span>}
                    <span className={`tag ${st.tone}`}>{st.text}{l.report && <Arrow />}</span>
                  </span>
                </>
              );
              return (
                <li key={l.taskId} onPointerEnter={() => setHot(i)} onPointerLeave={() => setHot(null)}>
                  {l.report
                    ? <button type="button" onClick={() => enter(l, i)} aria-label={`第 ${l.lane} 道 ${l.name}，${st.text}，打开报告`}>{inner}</button>
                    : <div>{inner}{l.state === 'failed' && <button type="button" className="again" onClick={() => rerun(l.taskId)}>重新分析</button>}</div>}
                </li>
              );
            })}
          </ol>
        </div>
      </section>

      <nav className="shelf" aria-label="训练课">
        {sessions.map((x) => (
          <button key={x.id} type="button" aria-pressed={x.id === s.id} onClick={() => pick(x.id)}>
            <span className="mini" aria-hidden="true">
              {x.lanes.map((l) => <i key={l.lane} className={status(l).tone} style={{ '--p': `${Math.max(l.fraction, 0.06) * 100}%` } as React.CSSProperties} />)}
            </span>
            <strong>{x.title}</strong>
            <span>{x.day}</span>
          </button>
        ))}
      </nav>
      <p className="note">设计样稿：人名、进度和数值都是演示数据，不是真实分析。</p>
    </main>
  );
}
export const Arrow = () => <svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M2 8h11M8.5 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>;
