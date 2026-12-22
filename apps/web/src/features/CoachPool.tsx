import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { LANES, type Lane, type PoolSession } from '../mocks/demo';
import type { Role } from '../main';
import { elbowGap, previous, useStore, value } from '../lib/store';
import { PoolTop, type CapSpot } from '../scene/PoolTop';
import { Mark, RoleSwitch } from './Brand';

type Tone = 'todo' | 'busy' | 'wait' | 'bad' | 'done';
const TONES: { tone: Tone; text: string }[] = [
  { tone: 'todo', text: '待复核' }, { tone: 'bad', text: '失败' }, { tone: 'busy', text: '分析中' }, { tone: 'wait', text: '排队' }, { tone: 'done', text: '已发布' },
];
const toneOf = (l: Lane): Tone =>
  l.state === 'failed' ? 'bad' : l.state === 'running' ? 'busy' : !l.report ? 'wait' : l.report.publication.state === 'published' ? 'done' : 'todo';

type View = 'progress' | 'elbow' | 'rate';
const VIEWS: { id: View; text: string }[] = [{ id: 'progress', text: '看进度' }, { id: 'elbow', text: '比左右肘差' }, { id: 'rate', text: '比划频' }];
const SCALE = {
  elbow: { get: elbowGap, min: 0, max: 24, step: 6, unit: '°' },
  rate: { get: (l: Lane) => value(l, 'freestyle.cycle_rate'), min: 32, max: 52, step: 4, unit: '' },
} as const;
const WIDE_GAP = 12;

function headline(s: PoolSession, view: View) {
  if (view === 'progress') {
    const n = s.lanes.filter((l) => toneOf(l) === 'todo').length;
    const busy = s.lanes.filter((l) => ['busy', 'wait'].includes(toneOf(l))).length;
    return n ? `${n} 份报告等你复核` : busy ? `还有 ${busy} 个人没分析完` : '这节课都处理完了';
  }
  const v = s.lanes.map(SCALE[view].get).filter((x) => x !== undefined);
  if (!v.length) return '还没有可以比较的数值';
  return view === 'elbow' ? `${v.filter((x) => x >= WIDE_GAP).length} 个人左右肘差到了 ${WIDE_GAP}°` : `划频从 ${Math.min(...v)} 到 ${Math.max(...v)} 次/分`;
}

/** 决定每顶泳帽停在哪里 */
function layout(s: PoolSession, view: View, w: number, h: number, small: boolean): CapSpot[] {
  const slot = small ? 64 : Math.min(142, w / 6.4), lh = h / LANES;
  const lead = small ? 36 : 46, tail = small ? 36 : 100;
  const dy = small ? -9 : 0;
  if (view === 'progress') {
    return Array.from({ length: LANES }, (_, i) => s.lanes.filter((l) => l.lane === i + 1).sort((a, b) => b.fraction - a.fraction))
      .flatMap((row, i) => row.map((l, r) => {
        const from = lead + (row.length - 1 - r) * slot, to = w - tail - r * slot;
        return { key: l.taskId, x: from + (to - from) * l.fraction, y: (i + 0.5) * lh + dy, wake: l.state === 'running' };
      }));
  }
  // 比数值时位置就是数值，只借泳道错开，避免互相遮住
  const c = SCALE[view], last = Array<number>(LANES).fill(-1e9);
  return s.lanes.map((l) => ({ l, v: c.get(l) })).sort((a, b) => (a.v ?? -1) - (b.v ?? -1)).map(({ l, v }) => {
    if (v === undefined) return { key: l.taskId, x: -80, y: (l.lane - 0.5) * lh, wake: false };
    const x = lead + ((v - c.min) / (c.max - c.min)) * (w - lead - tail);
    const row = last.indexOf(Math.min(...last)); // 总用最空的一道
    last[row] = x;
    return { key: l.taskId, x, y: (row + 0.5) * lh + dy, wake: false };
  });
}

interface Props { sessionId: string; pick: (id: string) => void; open: (task: string) => void; swap: (r: Role) => void; }

export function CoachPool({ sessionId, pick, open, swap }: Props) {
  const { sessions, rerun } = useStore();
  const s = sessions.find((x) => x.id === sessionId) ?? sessions[0];
  const [view, setView] = useState<View>('progress');
  const [only, setOnly] = useState<Tone | null>(null);
  const [peek, setPeek] = useState<string | null>(null);
  const [dive, setDive] = useState<CapSpot | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const pool = useRef<HTMLDivElement>(null);
  const els = useRef(new Map<string, HTMLElement>());
  const timer = useRef(0);
  const leave = useRef(0);
  const hold = () => clearTimeout(leave.current);
  const drop = () => { hold(); leave.current = window.setTimeout(() => setPeek(null), 200); };
  useEffect(() => {
    const el = pool.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => { ro.disconnect(); clearTimeout(timer.current); clearTimeout(leave.current); };
  }, []);
  const small = size.w < 680;
  const spots = useMemo(() => (size.w ? layout(s, view, size.w, size.h, small) : []), [s, view, size, small]);
  const place = useCallback((key: string, x: number, y: number) => {
    const el = els.current.get(key);
    if (el) el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  }, []);

  const act = (l: Lane) => {
    if (!l.report) return setPeek(l.taskId);
    const spot = spots.find((c) => c.key === l.taskId);
    if (!spot || matchMedia('(prefers-reduced-motion: reduce)').matches) return open(l.taskId);
    setPeek(null); setDive(spot);
    timer.current = window.setTimeout(() => open(l.taskId), 620);
  };
  const peeked = s.lanes.find((l) => l.taskId === peek);
  const spot = spots.find((c) => c.key === peek);
  const missing = view === 'progress' ? 0 : s.lanes.filter((l) => SCALE[view].get(l) === undefined).length;

  return (
    <main className="coach">
      <header className="deck">
        <div className="bar"><Mark /><span className="site">东区游泳馆</span><RoleSwitch role="coach" swap={swap} /></div>
        <div className="head">
          <h1>{headline(s, view)}</h1>
          <p>{s.title}，{s.lanes.length} 人{missing > 0 && `，${missing} 人还没有数值`}<span className="sep">，</span><br />{s.day} {s.time}</p>
        </div>
        <div className="tools">
          <div className="views" role="group" aria-label="泳池里按什么排">
            {VIEWS.map((v) => <button key={v.id} type="button" aria-pressed={v.id === view} onClick={() => { setView(v.id); setPeek(null); }}>{v.text}</button>)}
          </div>
          <div className="tally" role="group" aria-label="只看某种状态">
            {TONES.map(({ tone, text }) => {
              const n = s.lanes.filter((l) => toneOf(l) === tone).length;
              return n > 0 && <button key={tone} type="button" aria-pressed={only === tone} onClick={() => setOnly(only === tone ? null : tone)}><i className={tone} />{text}<b>{n}</b></button>;
            })}
          </div>
        </div>
      </header>

      <section className={`basin ${view}`} aria-label={`${s.title}，${s.lanes.length} 名学员`}>
        <ol className="blocks" aria-hidden="true">{Array.from({ length: LANES }, (_, i) => <li key={i}>{i + 1}</li>)}</ol>
        <div className="axis" aria-hidden="true">
          {view === 'progress' ? <><span>排队</span><span>分析中</span><span>分析完成</span></> : <Ticks view={view} small={small} />}
        </div>
        <div className="water" ref={pool} onClick={(e) => { if (!(e.target as Element).closest('button')) setPeek(null); }}>
          <div className={dive ? 'lens diving' : 'lens'} style={dive ? { transformOrigin: `${dive.x}px ${dive.y}px` } : undefined}>
            <PoolTop caps={spots} lanes={LANES} radius={small ? 20 : 27} place={place} />
          </div>
          <ul className={dive ? 'caps gone' : 'caps'}>
            {s.lanes.map((l) => {
              const tone = toneOf(l), off = view !== 'progress' && SCALE[view].get(l) === undefined;
              const v = view === 'progress' ? (tone === 'busy' ? `${Math.round(l.fraction * 100)}%` : '') : off ? '' : `${SCALE[view].get(l)}${SCALE[view].unit}`;
              return (
                <li key={l.taskId} ref={(e) => { if (e) els.current.set(l.taskId, e); else els.current.delete(l.taskId); }} className={off || (only && only !== tone) ? (off ? 'away' : 'dim') : ''}>
                  <button type="button" tabIndex={off ? -1 : 0} onClick={() => act(l)}
                    onPointerEnter={(e) => { if (e.pointerType === 'mouse') { hold(); setPeek(l.taskId); } }}
                    onPointerLeave={(e) => { if (e.pointerType === 'mouse') drop(); }}
                    onBlur={drop}
                    onFocus={(e) => { if (e.currentTarget.matches(':focus-visible')) setPeek(l.taskId); }}
                    aria-label={`${l.name}，${TONES.find((t) => t.tone === tone)?.text}${v && `，${v}`}`}>
                    <span className={`cap ${tone}`} style={{ '--p': `${l.fraction * 360}deg` } as CSSProperties}>{l.name[0]}</span>
                    <span className="name">{l.name}{v && <em>{v}</em>}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          {peeked && spot && !dive && (
            <aside className={spot.y > size.h / 2 ? 'peek up' : 'peek'} onPointerEnter={hold} onPointerLeave={drop}
              style={{ left: Math.max(12, Math.min(size.w - 312, spot.x - 60)), top: spot.y } as CSSProperties}>
              <Peek l={peeked} before={previous(sessions, peeked.taskId, false)} again={() => { rerun(peeked.taskId); setPeek(null); }} />
            </aside>
          )}
        </div>
      </section>

      <nav className="shelf" aria-label="训练课">
        {sessions.map((x) => (
          <button key={x.id} type="button" aria-pressed={x.id === s.id} onClick={() => { pick(x.id); setPeek(null); setOnly(null); }}>
            <span className="mini" aria-hidden="true">{x.lanes.map((l) => <i key={l.taskId} className={toneOf(l)} />)}</span>
            <strong>{x.title}</strong>
            <span>{x.day}，{x.lanes.length} 人</span>
          </button>
        ))}
      </nav>
      <p className="note">设计样稿：人名、进度和数值都是演示数据（Mock），不是真实分析。</p>
    </main>
  );
}

function Ticks({ view, small }: { view: Exclude<View, 'progress'>; small: boolean }) {
  const c = SCALE[view], lead = small ? 36 : 46, tail = small ? 36 : 100;
  const all: number[] = [];
  for (let v: number = c.min; v <= c.max; v += c.step) all.push(v);
  return <>{all.map((v) => <span key={v} className="tick" style={{ left: `calc(${lead}px + (100% - ${lead + tail}px) * ${(v - c.min) / (c.max - c.min)})` }}>{v}{c.unit}</span>)}</>;
}

/** 悬停就能看到的要点：一句结论、两个数、和上次比 */
function Peek({ l, before, again }: { l: Lane; before?: Lane; again: () => void }) {
  if (l.error) return <><strong>{l.error.message}</strong><button type="button" className="solid" onClick={again}>重新分析</button></>;
  if (!l.report) return <strong>{l.state === 'running' ? `正在分析，已完成 ${Math.round(l.fraction * 100)}%` : '排队中，前面的人分析完就开始'}</strong>;
  const rows: [string, number | undefined, number | undefined, string][] = [
    ['左右肘差', elbowGap(l), elbowGap(before), '°'],
    ['划频', value(l, 'freestyle.cycle_rate'), value(before, 'freestyle.cycle_rate'), ''],
  ];
  return (
    <>
      <strong>{l.report.diagnostics[0]?.title}</strong>
      <dl>{rows.map(([k, v, p, u]) => <div key={k}><dt>{k}</dt><dd>{v}{u}</dd>{p !== undefined && <dd className="was">上次 {p}{u}</dd>}</div>)}</dl>
    </>
  );
}
export const Arrow = () => <svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M2 8h11M8.5 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>;
