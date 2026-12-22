import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { api, newIdempotencyKey, type TrainingSession } from '@/api';
import { before, elbowGap, num, startOf, TONES, useArchive, useRoster, useSessions, useWs, type Row } from '@/app/data';
import { errorDescription, errorTitle } from '@/lib/display';
import { formatDateTime } from '@/lib/time';
import { Dialog, Empty, Failed, Field, Loading, useRun, useSay, type Tone } from '@/ui/bits';
import { People } from './People';
import { Pool, SCALE, type View } from './Pool';
import { Roster } from './Roster';

type Tab = View | 'list';
const TABS: { id: Tab; text: string }[] = [{ id: 'progress', text: '看进度' }, { id: 'elbow', text: '比左右肘差' }, { id: 'rate', text: '比划频' }, { id: 'list', text: '名单' }];
const WIDE_GAP = 12;
const count = (rows: Row[], ...t: Tone[]) => rows.filter((r) => t.includes(r.tone)).length;

function headline(s: TrainingSession, rows: Row[], tab: Tab) {
  if (s.status === 'cancelled') return '这节课取消了';
  if (s.status === 'planned') return rows.length ? '名单排好了，等着开录' : '先把学员排进泳道';
  if (s.status === 'recording') return `正在录像，已录 ${rows.filter((r) => r.capture).length} 段`;
  if (tab === 'elbow' || tab === 'rate') {
    const v = rows.map((r) => SCALE[tab].get(r.report)).filter((x) => x !== undefined);
    if (!v.length) return '还没有可以比较的数值';
    return tab === 'elbow' ? `${v.filter((x) => x >= WIDE_GAP).length} 个人左右肘差到了 ${WIDE_GAP}°` : `划频从 ${Math.min(...v)} 到 ${Math.max(...v)} 次/分`;
  }
  const todo = count(rows, 'todo'), bad = count(rows, 'bad'), ready = count(rows, 'ready'), busy = count(rows, 'busy', 'wait');
  if (todo) return `${todo} 份报告等你复核`;
  if (bad) return `${bad} 个人分析失败，要处理一下`;
  if (ready) return `${ready} 段录像可以开始分析`;
  if (busy) return `还有 ${busy} 个人没分析完`;
  return rows.length ? '这节课都处理完了' : '这节课没有学员';
}

/** 首页和训练课详情是同一页：首页默认打开最近一节录过的课 */
export function SessionPage() {
  const { sessionId } = useParams();
  const [params, setParams] = useSearchParams();
  const ws = useWs();
  const nav = useNavigate();
  const list = useSessions();
  const past = [...(list.data ?? [])].sort((a, b) => startOf(b).localeCompare(startOf(a)));
  const want = sessionId ?? params.get('s');
  const s = want ? past.find((x) => x.id === want) : past.find((x) => x.status === 'recording' || x.status === 'completed') ?? past[0];
  if (list.error) return <Failed error={list.error} retry={() => void list.refetch()} />;
  if (!list.data) return <Loading text="正在往泳池里放水" />;
  if (!s) return want ? <Empty title="不存在或无权访问" /> : <Empty title="还没有训练课"><p>先建一节课，排好学员，再派录像。</p><Link className="solid" to={ws.to('sessions')}>去新建</Link></Empty>;
  const shelf = past.filter((x) => x.status !== 'cancelled').slice(0, 4);
  return <Session key={s.id} s={s} shelf={sessionId ? [] : shelf} pick={(id) => (sessionId ? void nav(ws.to(`sessions/${id}`)) : setParams({ s: id }, { replace: true }))} />;
}

function Session({ s, shelf, pick }: { s: TrainingSession; shelf: TrainingSession[]; pick: (id: string) => void }) {
  const ws = useWs();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((t) => t.id === params.get('v'))?.id ?? 'progress';
  const [only, setOnly] = useState<Tone | null>(null);
  const [open, setOpen] = useState<'people' | 'record' | 'edit' | null>(params.get('new') ? 'people' : null);
  const { busy, run } = useRun();
  const say = useSay();
  const { rows, ready, training, people, error } = useRoster(s);
  const archive = useArchive();
  const T = ws.tenant.id, S = ws.site.id;
  const refresh = () => Promise.all([['sessions'], ['training', s.id], ['people', s.id], ['assets', s.id], ['tasks', s.id]].map((queryKey) => qc.invalidateQueries({ queryKey })));
  const patch = (status: 'completed' | 'cancelled', done: string) => run(status, async () => { await api.updateTrainingSession(T, S, s.id, { status }); await refresh(); }, done);
  const analyse = (r: Row) => r.capture && run(r.key, async () => {
    await api.createAnalysisTask(T, S, s.id, { capture_id: r.capture?.capture_id ?? '', ...(r.tone === 'bad' && r.task ? { rerun_of_task_id: r.task.analysis_task_id } : {}) }, newIdempotencyKey());
    await refresh();
  }, `${r.name}已经排上队`);
  const can = rows.filter((r) => r.tone === 'ready' && r.asset), away = count(rows, 'ready') - can.length;
  const startAll = () => run('all', async () => {
    const out = await Promise.allSettled(can.map((r) => api.createAnalysisTask(T, S, s.id, { capture_id: r.capture?.capture_id ?? '' }, newIdempotencyKey())));
    await refresh();
    const failed = out.filter((x) => x.status === 'rejected').length;
    say(failed ? `${out.length - failed} 段排上队，${failed} 段没成功，可以再点一次` : `${out.length} 段都排上队了`, failed > 0);
  });
  const first = rows.find((r) => r.tone === 'todo');
  const go = (r: Row) => { if (r.report) void nav(ws.to(`reports/${r.report.binding.analysis_task_id}`)); };
  const set = (v: Tab) => setParams((p) => { p.set('v', v); p.delete('new'); return p; }, { replace: true });
  const missing = tab === 'elbow' || tab === 'rate' ? rows.filter((r) => SCALE[tab].get(r.report) === undefined).length : 0;
  const sent = Boolean(training && ['assigned', 'running'].includes(training.status));

  return (
    <main className="coach">
      <header className="deck">
        <div className="head">
          <h1>{ready ? headline(s, rows, tab) : '正在读取这节课'}</h1>
          <div className="what">
            <p>{s.title || '未命名训练课'}，{rows.length} 人{missing > 0 && `，${missing} 人还没有数值`}<span className="sep">，</span><br />{formatDateTime(startOf(s), ws.site.timezone, s.status === 'planned' ? '[建于] M月D日 HH:mm' : 'M月D日 dddd HH:mm')}</p>
            <div className="next">
              {s.status === 'planned' && <><button type="button" className="line" onClick={() => setOpen('people')}>排学员</button>{rows.length > 0 && <button type="button" className="solid" onClick={() => setOpen('record')}>开始录像</button>}</>}
              {s.status === 'recording' && <button type="button" className="solid" disabled={busy !== null} onClick={() => void patch('completed', '录完了，可以开始分析')}>录完了</button>}
              {s.status === 'completed' && (can.length ? <button type="button" className={first ? 'line' : 'solid'} disabled={busy !== null} onClick={() => void startAll()}>{busy === 'all' ? '正在排队' : `开始分析 ${can.length} 段`}</button> : null)}
              {s.status === 'completed' && first && <button type="button" className="solid" onClick={() => go(first)}>从{first.name}开始复核</button>}
              <button type="button" className="line more" aria-label="更多操作" onClick={() => setOpen('edit')}>•••</button>
            </div>
          </div>
        </div>
        <div className="tools">
          <div className="views" role="group" aria-label="怎么看这节课">{TABS.map((v) => <button key={v.id} type="button" aria-pressed={v.id === tab} onClick={() => set(v.id)}>{v.text}</button>)}</div>
          <div className="tally" role="group" aria-label="只看某种状态">
            {TONES.map(({ tone, text }) => { const n = count(rows, tone); return n > 0 && <button key={tone} type="button" aria-pressed={only === tone} onClick={() => setOnly(only === tone ? null : tone)}><i className={tone} />{text}<b>{n}</b></button>; })}
          </div>
        </div>
        {tab !== 'list' && away > 0 && <p className="note">另有 {away} 段录像还在场馆主机里，要先在名单里调取原片。</p>}
      </header>

      {error ? <Failed error={error} retry={() => void refresh()} /> : tab === 'list'
        ? <Roster session={s} rows={only ? rows.filter((r) => r.tone === only) : rows} people={people ?? []} analyse={(r) => void analyse(r)} busy={busy} refresh={refresh} />
        : <Pool rows={rows} view={tab} only={only} open={go} peek={(r, close) => <Peek r={r} was={before(archive.data, r.athleteId, s)} again={() => { void analyse(r); close(); }} />} />}

      {shelf.length > 1 && (
        <nav className="shelf" aria-label="最近的训练课">
          {shelf.map((x) => <Spine key={x.id} s={x} on={x.id === s.id} pick={() => pick(x.id)} dots={x.id === s.id ? rows.map((r) => r.tone) : undefined} />)}
        </nav>
      )}
      {open === 'people' && <People session={s} current={people ?? []} close={() => { setOpen(null); if (params.get('new')) set(tab); }} />}
      {open === 'record' && <Record session={s} count={rows.length} sent={sent} close={() => setOpen(null)} refresh={refresh} />}
      {open === 'edit' && <Edit s={s} busy={busy !== null} close={() => setOpen(null)} people={() => setOpen('people')} refresh={refresh} cancel={() => void patch('cancelled', '这节课已取消').then((ok) => { if (ok) setOpen(null); })} />}
    </main>
  );
}

/** 底部的课：小圆点就是每个人的状态 */
function Spine({ s, on, pick, dots }: { s: TrainingSession; on: boolean; pick: () => void; dots?: Tone[] }) {
  const ws = useWs();
  const own = useRoster(dots ? undefined : s);
  const tones = dots ?? own.rows.map((r) => r.tone);
  return (
    <button type="button" aria-pressed={on} onClick={pick}>
      <span className="mini" aria-hidden="true">{tones.map((t, i) => <i key={i} className={t} />)}</span>
      <strong>{s.title || '未命名训练课'}</strong>
      <span>{s.status === 'planned' ? '还没开始' : formatDateTime(startOf(s), ws.site.timezone, 'M月D日 ddd')}，{tones.length} 人</span>
    </button>
  );
}

/** 悬停就能看到的要点：一句结论、两个数、和上次比 */
function Peek({ r, was, again }: { r: Row; was?: Row['report']; again: () => void }) {
  if (r.tone === 'bad') return <><strong>{errorTitle(r.task?.error?.code ?? '', r.task?.error?.message)}</strong><p>{errorDescription(r.task?.error?.code ?? '')}</p><button type="button" className="solid" onClick={again}>重新分析</button></>;
  if (r.tone === 'ready') return <><strong>{r.asset ? '录像已经在云端，可以分析' : '录像还在场馆主机里'}</strong>{r.asset ? <button type="button" className="solid" onClick={again}>开始分析</button> : <p>去名单里调取原片，再开始分析。</p>}</>;
  if (!r.report) return <strong>{r.tone === 'busy' ? `正在分析，已完成 ${Math.round(r.fraction * 100)}%` : r.tone === 'wait' ? '排队中，前面的人分析完就开始' : r.text}</strong>;
  const rows: [string, number | undefined, number | undefined, string][] = [['左右肘差', elbowGap(r.report), elbowGap(was), '°'], ['划频', num(r.report, 'freestyle.cycle_rate'), num(was, 'freestyle.cycle_rate'), '']];
  return (
    <>
      <strong>{r.report.diagnostics[0]?.title}</strong>
      {rows.some((x) => x[1] !== undefined) && <dl>{rows.map(([k, v, p, u]) => <div key={k}><dt>{k}</dt><dd>{v === undefined ? '没有' : `${v}${u}`}</dd>{p !== undefined && <dd className="was">上次 {p}{u}</dd>}</div>)}</dl>}
    </>
  );
}

function Record({ session, count: n, sent, close, refresh }: { session: TrainingSession; count: number; sent: boolean; close: () => void; refresh: () => Promise<unknown> }) {
  const { tenant: t, site } = useWs();
  const nodes = useQuery({ queryKey: ['edges', site.id], queryFn: () => api.listEdgeNodes(t.id, site.id) });
  const usable = nodes.data?.filter((x) => x.online && x.status === 'active') ?? [];
  const [pick, setPick] = useState('');
  const node = pick || usable[0]?.id;
  const { busy, run } = useRun();
  const [key] = useState(newIdempotencyKey);
  const go = () => run('go', async () => {
    if (!sent) await api.assignTrainingTask(t.id, site.id, { session_id: session.id, edge_node_id: node, work_kind: 'capture_demo' }, key);
    await api.updateTrainingSession(t.id, site.id, session.id, { status: 'recording' });
    await refresh();
  }, '开始录了').then((ok) => { if (ok) close(); });
  return (
    <Dialog title="派给哪台主机去录" onClose={close}>
      {!nodes.data ? <Loading /> : <ul className="choose">{nodes.data.map((x) => (
        <li key={x.id}><label className={x.online ? '' : 'off'}><input type="radio" name="node" disabled={!x.online || x.status !== 'active'} checked={node === x.id} onChange={() => setPick(x.id)} /><b>{x.name}</b><span>{x.online ? '在线' : '离线，不能选'}</span></label></li>
      ))}</ul>}
      <p>{n} 名学员，每人录一段。</p>
      <button type="button" className="solid" disabled={!node || busy !== null} onClick={() => void go()}>{busy ? '正在派发' : '派发并开始录像'}</button>
    </Dialog>
  );
}

function Edit({ s, busy, close, people, cancel, refresh }: { s: TrainingSession; busy: boolean; close: () => void; people: () => void; cancel: () => void; refresh: () => Promise<unknown> }) {
  const { tenant: t, site } = useWs();
  const [title, setTitle] = useState(s.title ?? '');
  const [sure, setSure] = useState(false);
  const { busy: saving, run } = useRun();
  const over = s.status === 'completed' || s.status === 'cancelled';
  return (
    <Dialog title="这节课" onClose={close}>
      <form onSubmit={(e) => { e.preventDefault(); void run('title', async () => { await api.updateTrainingSession(t.id, site.id, s.id, { title }); await refresh(); }, '名称改好了').then((ok) => { if (ok) close(); }); }}>
        <Field label="课程名称"><input value={title} maxLength={60} onChange={(e) => setTitle(e.target.value)} /></Field>
        <button className="solid" disabled={saving !== null}>保存名称</button>
      </form>
      {s.status !== 'cancelled' && <button type="button" className="line" onClick={people}>调整学员和泳道</button>}
      {!over && (sure
        ? <div className="sure"><p>取消后不能恢复，正在录的也会停。</p><button type="button" className="danger" disabled={busy} onClick={cancel}>确定取消这节课</button><button type="button" className="line" onClick={() => setSure(false)}>先不取消</button></div>
        : <button type="button" className="line" onClick={() => setSure(true)}>取消这节课</button>)}
    </Dialog>
  );
}
