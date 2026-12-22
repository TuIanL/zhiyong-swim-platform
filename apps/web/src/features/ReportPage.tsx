import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReportData } from '../api/types';
import type { Role } from '../main';
import { elbowGap, previous, useStore, value } from '../lib/store';
import { J, PHASES, phaseIndex } from '../scene/rig';
import { SplitView, type Motion, type Project } from '../scene/SplitView';
import { ME, type Lane } from '../mocks/demo';

/** 诊断对应的动作时刻与身体部位（前端演示映射，WEB-M05） */
const SPOT: Record<string, { joint: number; phase: number; left?: boolean }> = {
  'freestyle.left_elbow_low': { joint: J.elL, phase: 0.82, left: true },
  'freestyle.kick_wide': { joint: J.anR, phase: 0.3 },
  'freestyle.entry_cross': { joint: J.haR, phase: 0.02 },
  'freestyle.visibility': { joint: J.knR, phase: 0.4 },
};
/** 指标标签：固定在画面上，只有引线跟着关节走 */
const PINS = [
  { key: 'freestyle.left_elbow_mean', joint: J.elL, x: 0.8, y: 0.77 },
  { key: 'freestyle.right_elbow_mean', joint: J.elR, x: 0.56, y: 0.77 },
  { key: 'freestyle.left_knee_mean', joint: J.knL, x: 0.31, y: 0.77 },
  { key: 'freestyle.right_knee_mean', joint: J.knR, x: 0.07, y: 0.77 },
];
const SEV = { info: '留意', minor: '小问题', major: '重点改', critical: '马上改' } as const;
const STATE = { pending_review: '待复核', published: '已发布', withdrawn: '已撤回' } as const;
const clock = (ms = 0) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}`;

export function ReportPage({ taskId, role, back, open }: { taskId: string; role: Role; back: () => void; open: (task: string) => void }) {
  const { sessions } = useStore();
  const lane = sessions.flatMap((s) => s.lanes).find((l) => l.taskId === taskId);
  // 学员只能看自己的、已发布的报告；其余一律按不存在处理
  const allowed = role === 'coach' || (lane?.athleteId === ME && lane.report?.publication.state === 'published');
  if (!lane?.report || !allowed) {
    return <main className="missing"><h1>不存在或无权访问</h1><button type="button" className="solid" onClick={back}>返回</button></main>;
  }
  const next = role === 'coach'
    ? sessions.find((s) => s.lanes.includes(lane))?.lanes.find((l) => l !== lane && l.report && l.report.publication.state !== 'published') : undefined;
  return <Report report={lane.report} role={role} back={back} open={open} next={next} before={previous(sessions, taskId, role === 'athlete')} />;
}

interface ReportProps { report: ReportData; role: Role; back: () => void; open: (task: string) => void; next?: Lane; before?: Lane; }
function Report({ report: r, role, back, open, next, before }: ReportProps) {
  const { setPublication } = useStore();
  const motion = useRef<Motion>({ phase: 0.1, playing: true, goal: null });
  const [playing, setPlaying] = useState(true);
  const [stage, setStage] = useState(0);
  const [focus, setFocus] = useState<string | null>(null);
  const [seen, setSeen] = useState<Set<string>>(new Set());
  const hero = useRef<HTMLElement>(null);
  const lines = useRef<(SVGLineElement | null)[]>([]);
  const dots = useRef<(SVGCircleElement | null)[]>([]);
  const ring = useRef<SVGCircleElement>(null);
  const [narrow] = useState(() => innerWidth < 760);
  const range = useRef<HTMLInputElement>(null);
  const reel = useRef<HTMLInputElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const [clip, setClip] = useState<string | null>(null);
  useEffect(() => () => { if (clip) URL.revokeObjectURL(clip); }, [clip]);
  const focusRef = useRef<string | null>(null);

  const metric = useMemo(() => new Map(r.metrics.map((m) => [m.metric_key, m])), [r]);
  const todo = r.diagnostics.filter((d) => d.review_state === 'needs_review' && !seen.has(d.diagnostic_key)).length;
  const state = r.publication.state;

  const onFrame = useCallback((project: Project, phase: number, w: number, h: number) => {
    PINS.forEach((p, i) => {
      const [x, y] = project(p.joint);
      const l = lines.current[i], c = dots.current[i];
      l?.setAttribute('x1', String(x)); l?.setAttribute('y1', String(y));
      l?.setAttribute('x2', String(p.x * w + 1)); l?.setAttribute('y2', String(p.y * h));
      c?.setAttribute('cx', String(x)); c?.setAttribute('cy', String(y));
    });
    const spot = focusRef.current ? SPOT[focusRef.current] : undefined;
    if (ring.current) {
      ring.current.style.opacity = spot ? '1' : '0';
      if (spot) { const [x, y] = project(spot.joint); ring.current.setAttribute('cx', String(x)); ring.current.setAttribute('cy', String(y)); }
    }
    const own = (phase + (spot?.left ? 0.5 : 0)) % 1; // 进度条跟着正在看的那只手臂
    if (range.current) range.current.value = String(own);
    range.current?.style.setProperty('--at', `${own * 100}%`);
    setStage(phaseIndex(own));
  }, []);

  const play = (on: boolean) => {
    if (video.current) { if (on) void video.current.play().catch(() => setPlaying(false)); else video.current.pause(); } motion.current.playing = on; if (on) { motion.current.goal = null; focusRef.current = null; setFocus(null); } setPlaying(on); };
  const show = (key: string, ms?: number) => {
    const at = (ms ?? r.evidence.find((e) => e.evidence_id === r.diagnostics.find((d) => d.diagnostic_key === key)?.evidence_refs[0])?.start_ms ?? 0) / 1000;
    if (video.current && at < video.current.duration) video.current.currentTime = at;
    play(false); setFocus(key); focusRef.current = key;
    motion.current.goal = SPOT[key]?.phase ?? null;
    hero.current?.scrollIntoView({ behavior: 'smooth' });
  };
  const rate = metric.get('freestyle.cycle_rate');
  const active = r.diagnostics.find((d) => d.diagnostic_key === focus);
  const left = focus !== null && SPOT[focus]?.left === true;
  const total = 26000;
  const was = value(before, 'freestyle.cycle_rate');

  return (
    <main className="report">
      <section className={clip ? 'split filmed' : 'split'} ref={hero}>
        <SplitView cap={r.session_display.athlete_display_name?.[0] ?? ''} motion={motion} line={narrow ? 0.46 : 0.44} span={narrow ? 2.75 : 3.5} onFrame={onFrame} />
        {clip && <video ref={video} src={clip} autoPlay muted loop playsInline onError={() => setClip(null)}
          onTimeUpdate={(e) => { const v = e.currentTarget; const el = reel.current; if (el && v.duration) { el.value = String(v.currentTime / v.duration); el.style.setProperty('--at', `${(v.currentTime / v.duration) * 100}%`); } }} />}
        <svg className="wires" aria-hidden="true">
          {PINS.map((p, i) => (
            <g key={p.key} className={metric.get(p.key)?.availability === 'available' ? '' : 'off'}>
              <line ref={(e) => { lines.current[i] = e; }} /><circle r="5" ref={(e) => { dots.current[i] = e; }} />
            </g>
          ))}
          <circle className="ring" r="34" ref={ring} />
        </svg>

        <div className="above">
          <button type="button" className="back" onClick={back}><svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true"><path d="M14 8H3M7.5 3l-5 5 5 5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>{role === 'coach' ? '回到泳池' : '回到日志'}</button>
          <div className="act">
            <span className={`tag ${state === 'published' ? 'done' : 'todo'}`}>{STATE[state]}</span>
            {role === 'coach' && state === 'published' && next && <button type="button" className="solid" onClick={() => open(next.taskId)}>下一位：{next.name}</button>}
            {role === 'coach' && (state === 'published'
              ? <button type="button" className="line" onClick={() => setPublication(r.binding.analysis_task_id, 'withdrawn')}>撤回</button>
              : <button type="button" className="solid" onClick={() => todo ? document.querySelector('.below')?.scrollIntoView({ behavior: 'smooth' }) : setPublication(r.binding.analysis_task_id, 'published')}>{todo ? `先看完 ${todo} 条再发布` : '发布给学员'}</button>)}
          </div>
          <h1>{r.session_display.athlete_display_name}</h1>
          <p>{r.session_display.title}<span className="sep">，</span><br />{r.session_display.started_at}</p>
        </div>

        <dl className="pins">
          {PINS.map((p) => {
            const m = metric.get(p.key);
            return m && (
              <div key={p.key} style={{ left: `${p.x * 100}%`, top: `${p.y * 100}%` }} className={m.availability === 'available' ? '' : 'off'}>
                <dt>{m.display_name}</dt><dd>{m.availability === 'available' ? <>{m.value}<small>{m.unit_display}</small></> : m.reason_text}</dd>
              </div>
            );
          })}
        </dl>

        {active && <p className="caption" role="status"><b>{active.title}</b>{active.text}</p>}
        <div className="scrub">
          <button type="button" className="play" onClick={() => play(!playing)} aria-label={playing ? '暂停' : '播放'}>
            <svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true">{playing ? <path d="M5 3h3.5v14H5zM11.5 3H15v14h-3.5z" fill="currentColor" /> : <path d="M5 2.5v15l12-7.5z" fill="currentColor" />}</svg>
          </button>
          {!clip && <span className="side">{left ? '左臂' : '右臂'}</span>}
          {clip ? <div className="track"><input ref={reel} type="range" min="0" max="1" step="0.001" defaultValue="0" aria-label="录像进度" onChange={(e) => { const v = video.current; if (v?.duration) v.currentTime = Number(e.target.value) * v.duration; }} /></div> : <div className="track">
            <div className="names" aria-hidden="true">{PHASES.map((p, i) => <span key={p.name} className={i === stage ? 'on' : ''} style={{ left: `${p.from * 100}%` }}>{p.name}</span>)}</div>
            <input ref={range} type="range" min="0" max="0.999" step="0.001" defaultValue="0.1" aria-label={`${left ? '左' : '右'}臂划水阶段`}
              onChange={(e) => { motion.current.playing = false; setPlaying(false); motion.current.goal = null; motion.current.phase = (Number(e.target.value) + (left ? 0.5 : 0)) % 1; }} />
          </div>}
          <label className="load">{clip ? '换一段录像' : '放一段录像试试'}
            <input type="file" accept="video/*" onChange={(e) => { const f = e.target.files?.[0]; if (f) { setClip(URL.createObjectURL(f)); setPlaying(true); setFocus(null); focusRef.current = null; } }} />
          </label>
          <span className="hint">{clip ? '录像只在你的设备上播放，不会上传，也没有做识别' : '正式版这里播放本人录像。现在是骨架示意（Mock）'}</span>
        </div>
      </section>

      <section className="below">
        <h2>{role === 'coach' ? '先看这三处' : '下次训练，先改第一条'}</h2>
        <ol className="finds">
          {r.diagnostics.map((d) => (
            <li key={d.diagnostic_key} className={d.severity}>
              <span className="sev">{SEV[d.severity]}</span>
              <div>
                <h3>{d.title}</h3>
                <p>{d.text}</p>
              </div>
              <div className="do">
                <button type="button" className="line light" onClick={() => show(d.diagnostic_key)}>看这个动作</button>
                {role === 'coach' && state !== 'published' && d.review_state === 'needs_review' && (
                  <button type="button" className="check" aria-pressed={seen.has(d.diagnostic_key)} onClick={() => setSeen((s) => { const n = new Set(s); if (!n.delete(d.diagnostic_key)) n.add(d.diagnostic_key); return n; })}>
                    {seen.has(d.diagnostic_key) ? '已看过' : '标记看过'}
                  </button>)}
              </div>
            </li>
          ))}
        </ol>

        <div className="nums">
          <div className="big"><span>划频</span><strong>{rate?.value}</strong><em>{rate?.unit_display}</em>{was !== undefined && <p>上次 {was}</p>}</div>
          <Elbows l={metric.get('freestyle.left_elbow_mean')?.value ?? 0} r={metric.get('freestyle.right_elbow_mean')?.value ?? 0} was={elbowGap(before)} />
          <ul>
            {r.metrics.filter((m) => /knee|speed|length/.test(m.metric_key)).map((m) => (
              <li key={m.metric_key} className={m.availability === 'available' ? '' : 'off'}><span>{m.display_name}</span><b>{m.availability === 'available' ? `${m.value}${m.unit_display}` : m.reason_text}</b></li>
            ))}
          </ul>
        </div>

        <div className="tape">
          <h2>录像里的位置</h2>
          <div className="reel">
            {r.diagnostics.flatMap((d) => d.evidence_refs.map((id) => {
              const e = r.evidence.find((x) => x.evidence_id === id);
              if (!e) return null;
              return <button key={id} type="button" className={d.severity} style={{ left: `${((e.start_ms ?? 0) / total) * 100}%`, width: `${(((e.end_ms ?? 0) - (e.start_ms ?? 0)) / total) * 100}%` }} onClick={() => show(d.diagnostic_key, e.start_ms)} aria-label={`${clock(e.start_ms)} ${d.title}`}><span>{clock(e.start_ms)}</span></button>;
            }))}
          </div>
          <p>{r.quality_gate.summary_text}</p>
          <p>{r.version_manifest.display_summary}。演示数据，非真实分析（{r.provenance.placeholder_id}）。</p>
        </div>
      </section>
    </main>
  );
}

/** 左右肘对照：两段前臂从同一上臂张开，角度按数值画 */
function Elbows({ l, r, was }: { l: number; r: number; was?: number }) {
  const arm = (deg: number, flip: number) => {
    const a = (deg * Math.PI) / 180;
    const ex = 150 + flip * 62, ey = 62;
    const ux = flip, uy = 0;
    const fx = ux * Math.cos(a), fy = Math.sin(a) + uy;
    return { up: `M${ex + ux * 78} ${ey}L${ex} ${ey}L${ex + fx * 92} ${ey + fy * 92}`, arc: `M${ex + ux * 30} ${ey}A30 30 0 0 ${flip > 0 ? 1 : 0} ${ex + fx * 30} ${ey + fy * 30}` };
  };
  const L = arm(l, -1), R = arm(r, 1);
  return (
    <figure className="elbows">
      <figcaption>左右肘差 {Math.abs(r - l)}°{was !== undefined && `，上次 ${was}°`}</figcaption>
      <svg viewBox="0 0 300 168" role="img" aria-label={`左肘 ${l} 度，右肘 ${r} 度`}>
        <path d={L.up} className="limb l" /><path d={L.arc} className="arc" /><path d={R.up} className="limb r" /><path d={R.arc} className="arc" />
        <text x="38" y="36">左 {l}°</text><text x="262" y="36" textAnchor="end">右 {r}°</text>
      </svg>
    </figure>
  );
}
