import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import type { ReportData } from '@/api';
import { elbowGap, num, useLocalMedia, type Row } from '@/app/data';
import { PoolTop, type CapSpot } from '@/scene/PoolTop';
import type { Tone } from '@/ui/bits';
import { Swimmer } from '@/ui/Swimmer';

export const LANES = 6;
export type View = 'progress' | 'elbow' | 'rate';
export const SCALE = {
  elbow: { get: elbowGap, min: 0, max: 24, step: 6, unit: '°' },
  rate: { get: (r?: ReportData) => num(r, 'freestyle.cycle_rate'), min: 28, max: 56, step: 4, unit: '' },
} as const;
const pct = (v: number) => Math.max(0, Math.min(1, v));
const laneOf = (r: Row) => ((r.lane - 1) % LANES + LANES) % LANES;

/** 决定每个人停在哪里 */
function layout(rows: Row[], view: View, w: number, h: number, small: boolean): CapSpot[] {
  const slot = small ? 64 : Math.min(142, w / 6.4), lh = h / LANES;
  const lead = small ? 30 : 34, tail = small ? 36 : 104, dy = small ? -9 : 0;
  if (view === 'progress') {
    return Array.from({ length: LANES }, (_, i) => rows.filter((r) => laneOf(r) === i).sort((a, b) => b.fraction - a.fraction))
      .flatMap((lane, i) => lane.map((r, at) => {
        const from = lead + (lane.length - 1 - at) * slot, to = w - tail - at * slot;
        return { key: r.key, x: from + (to - from) * r.fraction, y: (i + 0.5) * lh + dy, wake: r.tone === 'busy' };
      }));
  }
  // 比数值时位置就是数值，只借泳道错开，避免互相遮住
  const c = SCALE[view], last = Array<number>(LANES).fill(-1e9);
  return rows.map((r) => ({ r, v: c.get(r.report) })).sort((a, b) => (a.v ?? -1) - (b.v ?? -1)).map(({ r, v }) => {
    if (v === undefined) return { key: r.key, x: -80, y: (laneOf(r) + 0.5) * lh, wake: false };
    const x = lead + pct((v - c.min) / (c.max - c.min)) * (w - lead - tail);
    const row = last.indexOf(Math.min(...last));
    last[row] = x;
    return { key: r.key, x, y: (row + 0.5) * lh + dy, wake: false };
  });
}

interface Props { rows: Row[]; view: View; only: Tone | null; open: (r: Row) => void; peek: (r: Row, close: () => void) => ReactNode; }
export function Pool({ rows, view, only, open, peek }: Props) {
  const [hot, setHot] = useState<string | null>(null);
  const [dive, setDive] = useState<CapSpot | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const media = useLocalMedia();
  const pool = useRef<HTMLDivElement>(null);
  const els = useRef(new Map<string, HTMLElement>());
  const timer = useRef(0), leave = useRef(0);
  const hold = () => clearTimeout(leave.current);
  const drop = () => { hold(); leave.current = window.setTimeout(() => setHot(null), 200); };
  useEffect(() => {
    const el = pool.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => { ro.disconnect(); clearTimeout(timer.current); clearTimeout(leave.current); };
  }, []);
  const small = size.w < 680;
  const spots = useMemo(() => (size.w ? layout(rows, view, size.w, size.h, small) : []), [rows, view, size, small]);
  const place = useCallback((key: string, x: number, y: number) => {
    const el = els.current.get(key);
    if (el) el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  }, []);
  const act = (r: Row) => {
    if (!r.report) return setHot(r.key);
    const spot = spots.find((c) => c.key === r.key);
    if (!spot || matchMedia('(prefers-reduced-motion: reduce)').matches) return open(r);
    setHot(null); setDive(spot);
    timer.current = window.setTimeout(() => open(r), 620);
  };
  const peeked = rows.find((r) => r.key === hot), spot = spots.find((c) => c.key === hot);

  return (
    <div className={`basin ${view}`}>
      <ol className="blocks" aria-hidden="true">{Array.from({ length: LANES }, (_, i) => <li key={i}>{i + 1}</li>)}</ol>
      <div className="axis" aria-hidden="true">
        {view === 'progress' ? <><span>等待</span><span>分析中</span><span>分析完成</span></> : <Ticks view={view} small={small} />}
      </div>
      <div className="water" ref={pool} onClick={(e) => { if (!(e.target as Element).closest('button')) setHot(null); }}>
        <div className={dive ? 'lens diving' : 'lens'} style={dive ? { transformOrigin: `${dive.x}px ${dive.y}px` } : undefined}>
          <PoolTop caps={spots} lanes={LANES} radius={small ? 9 : 12} place={place} />
        </div>
        <ul className={dive ? 'caps gone' : 'caps'}>
          {rows.map((r) => {
            const value = view === 'progress' ? undefined : SCALE[view].get(r.report);
            const away = view !== 'progress' && value === undefined;
            const v = view === 'progress' ? (r.tone === 'busy' ? `${Math.round(r.fraction * 100)}%` : '') : away ? '' : `${value}${SCALE[view].unit}`;
            const sprite = view === 'progress' && r.capture ? media[r.name]?.topview : undefined;
            return (
              <li key={r.key} ref={(e) => { if (e) els.current.set(r.key, e); else els.current.delete(r.key); }} className={away ? 'away' : only && only !== r.tone ? 'dim' : ''}>
                {sprite && size.h > 0 && <Swimmer sprite={sprite} scale={(size.h / LANES) * 1.22 / sprite.height} moving />}
                <button type="button" className={sprite ? 'real' : ''} tabIndex={away ? -1 : 0} onClick={() => act(r)}
                  onPointerEnter={(e) => { if (e.pointerType === 'mouse') { hold(); setHot(r.key); } }}
                  onPointerLeave={(e) => { if (e.pointerType === 'mouse') drop(); }} onBlur={drop}
                  onFocus={(e) => { if (e.currentTarget.matches(':focus-visible')) setHot(r.key); }}
                  aria-label={`${r.name}，${r.text}${v && `，${v}`}`}>
                  <span className={`dot ${r.tone}`} style={{ '--p': `${r.fraction * 360}deg` } as CSSProperties} />
                  <span className="name">{r.name}{v && <em>{v}</em>}</span>
                </button>
              </li>
            );
          })}
        </ul>
        {peeked && spot && !dive && (
          <aside className={spot.y > size.h / 2 ? 'peek up' : 'peek'} onPointerEnter={hold} onPointerLeave={drop}
            style={{ left: Math.max(12, Math.min(size.w - 312, spot.x - 60)), top: spot.y }}>{peek(peeked, () => setHot(null))}</aside>
        )}
      </div>
    </div>
  );
}

function Ticks({ view, small }: { view: Exclude<View, 'progress'>; small: boolean }) {
  const c = SCALE[view], lead = small ? 30 : 34, tail = small ? 36 : 104, step = small ? c.step * 2 : c.step;
  const all: number[] = [];
  for (let v: number = c.min; v <= c.max; v += step) all.push(v);
  return <>{all.map((v) => <span key={v} className="tick" style={{ left: `calc(${lead}px + (100% - ${lead + tail}px) * ${(v - c.min) / (c.max - c.min)})` }}>{v}{c.unit}</span>)}</>;
}
