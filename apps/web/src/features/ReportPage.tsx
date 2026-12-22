import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { api, type ReportData, type VideoAsset } from '@/api';
import { NotFound } from '@/app/App';
import { before, elbowGap, num, useArchive, useLocalMedia, useWs } from '@/app/data';
import { formatDateTime } from '@/lib/time';
import { J, PHASES, phaseIndex } from '@/scene/rig';
import { SplitView, type Motion, type Project } from '@/scene/SplitView';
import { Arrow, Dialog, Loading, useRun } from '@/ui/bits';
import { myReport, useMyRecords } from './AthleteLog';
import { Elbows } from './Elbows';
import { PrintReport } from './PrintReport';
import { usePlayback } from './Video';

/** 诊断对应的动作时刻与身体部位（前端演示映射，WEB-M05） */
const SPOT: Record<string, { joint: number; phase: number; left?: boolean }> = {
  'freestyle.left_elbow_low': { joint: J.elL, phase: 0.82, left: true },
  'freestyle.kick_wide': { joint: J.anR, phase: 0.3 },
  'freestyle.entry_cross': { joint: J.haR, phase: 0.02 },
  'freestyle.visibility': { joint: J.knR, phase: 0.4 },
  'freestyle.continuous_occlusion': { joint: J.head, phase: 0.6 },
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

const embedded = import.meta.env.VITE_ROUTER === 'memory';

/** 教练看报告：复核、发布、撤回，接着看下一位 */
export function CoachReport() {
  const { taskId = '' } = useParams();
  const ws = useWs(), T = ws.tenant.id, S = ws.site.id;
  const nav = useNavigate();
  const qc = useQueryClient();
  const { busy, run } = useRun();
  const q = useQuery({ queryKey: ['reports', 'one', taskId], queryFn: () => api.getAnalysisReport(T, S, taskId) });
  const archive = useArchive();
  const me = archive.data?.find((e) => e.taskId === taskId);
  const sid = q.data?.binding.session_id;
  const assets = useQuery({ queryKey: ['assets', sid], enabled: Boolean(sid), queryFn: async (): Promise<VideoAsset[]> => (await api.listSessionVideoAssets(T, S, sid ?? '', { limit: 50 })).items });
  const film = usePlayback(assets.data?.find((a) => a.source_capture_id === q.data?.binding.capture_id && a.status === 'ready'));
  if (q.error) return <NotFound />;
  if (!q.data) return <Loading text="正在打开报告" />;
  const next = archive.data?.find((e) => e.session.id === sid && e.taskId !== taskId && e.report.publication.state === 'pending_review');
  const set = (pub: boolean) => void run('pub', async () => {
    qc.setQueryData(['reports', 'one', taskId], await (pub ? api.publishAnalysisReport : api.withdrawAnalysisReport)(T, S, taskId));
    await qc.invalidateQueries({ queryKey: ['reports'] });
  }, pub ? '学员现在能看到了' : '已撤回，学员看不到了');
  return <Report key={taskId} report={q.data} was={before(archive.data, me?.athleteId ?? null, me?.session)} film={film.data?.src ?? undefined}
    back={{ text: '回到这节课', go: () => void nav(ws.to(sid ? `sessions/${sid}` : '')) }}
    coach={{ busy: busy !== null, set, next: next && { name: next.name, go: () => void nav(ws.to(`reports/${next.taskId}`)) } }} />;
}

/** 学员看报告：只能打开自己的、已经发布的 */
export function AthleteReport() {
  const { taskId = '' } = useParams();
  const nav = useNavigate();
  const q = useQuery(myReport(taskId));
  const records = useMyRecords();
  const at = records.data?.findIndex((r) => r.reports.some((x) => x.analysis_task_id === taskId)) ?? -1;
  const prev = at < 0 ? undefined : records.data?.slice(at + 1).find((r) => r.reports.length)?.reports[0].analysis_task_id;
  const was = useQuery({ ...myReport(prev ?? ''), enabled: Boolean(prev) });
  if (q.error) return <NotFound />;
  if (!q.data) return <Loading text="正在打开报告" />;
  return <Report key={taskId} report={q.data} was={was.data} back={{ text: '回到日志', go: () => void nav('/a') }} />;
}

interface ReportProps {
  report: ReportData; was?: ReportData; film?: string; back: { text: string; go: () => void };
  coach?: { busy: boolean; set: (publish: boolean) => void; next?: { name: string; go: () => void } };
}
function Report({ report: r, was, film, back, coach }: ReportProps) {
  const name = r.session_display.athlete_display_name ?? '未认领录像';
  const side = useLocalMedia()[name]?.side;
  const [printing, setPrinting] = useState(false);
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
  const [own, setOwn] = useState<string | null>(null);
  const [broken, setBroken] = useState<string | null>(null);
  useEffect(() => () => { if (own) URL.revokeObjectURL(own); }, [own]);
  const src = own ?? film ?? side?.src, clip = src && src !== broken ? src : null;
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
  const total = Math.max(10_000, ...r.evidence.map((e) => e.end_ms ?? 0));
  const wasRate = num(was, 'freestyle.cycle_rate');
  const le = num(r, 'freestyle.left_elbow_mean'), re = num(r, 'freestyle.right_elbow_mean');
  const mock = r.provenance.kind === 'mock', blocked = r.quality_gate.status === 'blocked';
  const publish = () => (todo ? document.querySelector('.below')?.scrollIntoView({ behavior: 'smooth' }) : coach?.set(true));

  return (
    <><main className="report">
      <section className={clip ? 'split filmed' : 'split'} ref={hero}>
        <SplitView cap={name[0]} motion={motion} line={narrow ? 0.46 : 0.44} span={narrow ? 2.75 : 3.5} onFrame={onFrame} />
        {clip && <video ref={video} src={clip} autoPlay muted loop playsInline onError={() => setBroken(clip)}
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
          <button type="button" className="back" onClick={back.go}><svg viewBox="0 0 16 16" width="18" height="18" aria-hidden="true"><path d="M14 8H3M7.5 3l-5 5 5 5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>{back.text}</button>
          <div className="act">
            <span className={`tag ${state === 'published' ? 'done' : 'todo'}`}>{STATE[state]}</span>
            <button type="button" className="line" onClick={() => (embedded ? setPrinting(true) : print())}>导出 PDF</button>
            {coach && state === 'published' && <button type="button" className="line" disabled={coach.busy} onClick={() => coach.set(false)}>撤回</button>}
            {coach && state === 'published' && coach.next && <button type="button" className="solid" onClick={coach.next.go}>下一位：{coach.next.name}</button>}
            {coach && state !== 'published' && <button type="button" className="solid" disabled={coach.busy || mock} onClick={publish}>{mock ? '占位报告，不能发布' : todo ? `先看完 ${todo} 条再发布` : state === 'withdrawn' ? '重新发布' : '发布给学员'}</button>}
          </div>
          <h1>{name}</h1>
          <p>{r.session_display.title || '未命名训练课'}<span className="sep">，</span><br />{formatDateTime(r.session_display.started_at, r.session_display.site_timezone, 'M月D日 dddd HH:mm')}</p>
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
          <label className="load">{own ? '换一段录像' : '放一段录像试试'}
            <input type="file" accept="video/*" onChange={(e) => { const f = e.target.files?.[0]; if (f) { setOwn(URL.createObjectURL(f)); setPlaying(true); setFocus(null); focusRef.current = null; } }} />
          </label>
          <span className="hint">{own ? '只在你的设备上播放，不会上传，也没有做识别' : clip && !film ? '本人录像，骨架是识别拟合。报告里的数值仍是演示' : clip ? '本人原片' : '还没有这段录像，先用动作示意代替（WEB-M05）'}</span>
        </div>
      </section>

      <section className="below">
        {blocked && <div className="warn"><strong>这次的结果不能当作训练结论</strong><p>{r.quality_gate.summary_text}</p></div>}
        {mock && <div className="warn"><strong>{r.provenance.label}</strong><p>这份报告只用来占位，不能发布给学员。</p></div>}
        <h2>{coach ? `先看这${['', '一', '两', '三'][r.diagnostics.length] ?? '几'}处` : '下次训练，先改第一条'}</h2>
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
                {coach && state !== 'published' && d.review_state === 'needs_review' && (
                  <button type="button" className="check" aria-pressed={seen.has(d.diagnostic_key)} onClick={() => setSeen((s) => { const n = new Set(s); if (!n.delete(d.diagnostic_key)) n.add(d.diagnostic_key); return n; })}>
                    {seen.has(d.diagnostic_key) ? '已看过' : '标记看过'}
                  </button>)}
              </div>
            </li>
          ))}
        </ol>

        <div className="nums">
          <div className="big"><span>划频</span>{rate?.availability === 'available' ? <><strong>{rate.value}</strong><em>{rate.unit_display}</em></> : <p>{rate?.reason_text ?? '没有数值'}</p>}{wasRate !== undefined && <p>上次 {wasRate}</p>}</div>
          {le !== undefined && re !== undefined ? <Elbows l={le} r={re} was={elbowGap(was)} /> : <p>左右肘这次没有数值</p>}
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
          <p>{r.version_manifest.display_summary}。数值是演示数据，不是真实分析（WEB-M05）。</p>
          {coach && state !== 'published' && <button type="button" className="solid light" disabled={coach.busy || mock || todo > 0} onClick={() => coach.set(true)}>{mock ? '占位报告，不能发布' : todo ? `还有 ${todo} 条没看` : '发布给学员'}<Arrow /></button>}
        </div>
      </section>
    </main>
    <PrintReport r={r} was={was} />
    {printing && <Dialog title="在线样稿里不能打印" onClose={() => setPrinting(false)}><p>样稿放在受限的页面里，浏览器不让它打开打印。在自己的网址上运行时，点这里就会按 A4 版式导出 PDF。</p></Dialog>}</>
  );
}

