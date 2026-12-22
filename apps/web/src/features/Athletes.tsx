import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useMemo, useState, type PointerEvent } from 'react';
import { Link, useParams } from 'react-router';
import { api, type AthleteProfile, type ReportData } from '@/api';
import { elbowGap, num, startOf, useArchive, useMembers, useWs, type Entry } from '@/app/data';
import { formatShortDate } from '@/lib/time';
import { Arrow, Cap, Dialog, Empty, Failed, Field, Loading, useRun } from '@/ui/bits';

const useAthletes = () => { const { tenant: t } = useWs(); return useQuery({ queryKey: ['athletes', t.id], queryFn: () => api.listAthletes(t.id) }); };
const rateOf = (e: Entry) => num(e.report, 'freestyle.cycle_rate');

export function Athletes() {
  const ws = useWs();
  const list = useAthletes(), archive = useArchive();
  const [level, setLevel] = useState<string | null>(null);
  const [find, setFind] = useState('');
  if (list.error) return <Failed error={list.error} retry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  const levels = [...new Set(list.data.map((a) => a.level).filter((x) => x != null))];
  const shown = list.data.filter((a) => (!level || a.level === level) && a.display_name.includes(find.trim()));
  return (
    <main className="page wide">
      <div className="title"><h1>{list.data.length} 名学员</h1><input type="search" className="find" placeholder="找学员" aria-label="找学员" value={find} onChange={(e) => setFind(e.target.value)} /></div>
      <div className="tally" role="group" aria-label="班级"><button type="button" aria-pressed={!level} onClick={() => setLevel(null)}>全部<b>{list.data.length}</b></button>{levels.map((l) => <button key={l} type="button" aria-pressed={level === l} onClick={() => setLevel(l)}>{l}<b>{list.data.filter((a) => a.level === l).length}</b></button>)}</div>
      {!shown.length && <Empty title="没有找到" />}
      <ul className="squad">{shown.map((a) => {
        const own = archive.data?.filter((e) => e.athleteId === a.user_id) ?? [], last = own[0];
        const rate = last && rateOf(last), gap = last && elbowGap(last.report);
        return (
          <li key={a.user_id}><Link to={ws.to(`athletes/${a.user_id}`)}>
            <Cap name={a.display_name} /><strong>{a.display_name}</strong><Spark v={own.map(rateOf).reverse()} />
            <span>{!archive.data ? '正在读取' : last ? [rate !== undefined && `划频 ${rate}`, gap !== undefined && `肘差 ${gap}°`].filter(Boolean).join('，') || '这次没有数值' : '还没有报告'}</span>
          </Link></li>
        );
      })}</ul>
    </main>
  );
}
function Spark({ v }: { v: (number | undefined)[] }) {
  const ok = v.filter((x) => x !== undefined);
  if (ok.length < 2) return <svg viewBox="0 0 80 28" className="spark" aria-hidden="true" />;
  const lo = Math.min(...ok), hi = Math.max(...ok, lo + 4), y = (x: number) => 24 - ((x - lo) / (hi - lo)) * 20;
  const pts = v.flatMap((x, i) => (x === undefined ? [] : [[4 + (i / (v.length - 1)) * 70, y(x)]]));
  const end = pts[pts.length - 1];
  return <svg viewBox="0 0 80 28" className="spark" aria-hidden="true"><polyline points={pts.map((p) => p.join()).join(' ')} /><circle cx={end[0]} cy={end[1]} r="3.5" /></svg>;
}

export function AthletePage() {
  const { userId = '' } = useParams();
  const ws = useWs();
  const list = useAthletes(), archive = useArchive();
  const members = useMembers();
  const [edit, setEdit] = useState(false);
  const [now] = useState(() => new Date().getFullYear());
  const a = list.data?.find((x) => x.user_id === userId);
  const own = useMemo(() => archive.data?.filter((e) => e.athleteId === userId) ?? [], [archive.data, userId]);
  if (list.error) return <Failed error={list.error} />;
  if (!list.data) return <Loading />;
  if (!a) return <Empty title="不存在或无权访问" />;
  const time = [...own].reverse();
  const coaches = a.coach_user_ids.map((id) => members.data?.find((m) => m.user_id === id)?.display_name).filter(Boolean).join('、');
  return (
    <main className="page">
      <div className="title"><div><Link className="quiet" to={ws.to('athletes')}>全部学员</Link><h1>{a.display_name}</h1>
        <p>{[a.level, a.birth_year && `${now - a.birth_year} 岁`, a.gender && (a.gender === 'male' ? '男' : '女'), coaches && `教练 ${coaches}`].filter(Boolean).join('，')}</p>{a.note && <p className="memo">{a.note}</p>}</div>
        <button type="button" className="line" onClick={() => setEdit(true)}>改资料</button></div>
      {!archive.data ? <Loading text="正在翻以前的报告" /> : !own.length ? <Empty title="还没有报告" /> : <>
        <div className="two">
          <Trend title="划频" unit="次/分" entries={time} lines={[{ name: '划频', cls: 'w', get: (r) => num(r, 'freestyle.cycle_rate') }]} />
          <Trend title="左右肘平均角度" unit="°" entries={time} lines={[{ name: '右肘', cls: 'r', get: (r) => num(r, 'freestyle.right_elbow_mean') }, { name: '左肘', cls: 'l', get: (r) => num(r, 'freestyle.left_elbow_mean') }]} />
        </div>
        <h2>每一次</h2>
        <ul className="sheets">{own.map((e) => { const rate = rateOf(e), gap = elbowGap(e.report); return (
          <li key={e.taskId}><Link to={ws.to(`reports/${e.taskId}`)}><span className="who"><strong>{e.session.title || '未命名训练课'}</strong><span>{formatShortDate(startOf(e.session), ws.site.timezone)}</span></span><span className="say">{e.report.diagnostics[0]?.title}</span>
            <span className="n">{rate === undefined ? <small>没有数值</small> : <>{rate}<small>次/分</small></>}</span><span className="n">{gap !== undefined && <>{gap}°<small>肘差</small></>}</span><Arrow /></Link></li>); })}</ul>
      </>}
      {edit && <Profile a={a} close={() => setEdit(false)} />}
    </main>
  );
}

interface Line { name: string; cls: string; get: (r: ReportData) => number | undefined; }
const W = 560, H = 230, PAD = { l: 40, r: 88, t: 16, b: 30 };
/** 缺数值的那次断开不连，也不当成 0 */
function Trend({ title, unit, entries, lines }: { title: string; unit: string; entries: Entry[]; lines: Line[] }) {
  const { site } = useWs();
  const [hot, setHot] = useState<number | null>(null);
  const data = lines.map((l) => entries.map((e) => l.get(e.report)));
  const flat = data.flat().filter((x) => x !== undefined);
  if (!flat.length) return <figure className="trend"><figcaption>{title}</figcaption><p>还没有数值</p></figure>;
  const step = Math.max(2, Math.ceil((Math.max(...flat) - Math.min(...flat) + 2) / 3)), lo = Math.floor((Math.min(...flat) - 1) / step) * step, hi = Math.ceil((Math.max(...flat) + 1) / step) * step;
  const x = (i: number) => (entries.length === 1 ? (PAD.l + W - PAD.r) / 2 : PAD.l + (i / (entries.length - 1)) * (W - PAD.l - PAD.r));
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
  const path = (v: (number | undefined)[]) => v.map((q, i) => (q === undefined ? '' : `${v[i - 1] === undefined ? 'M' : 'L'}${x(i)} ${y(q)}`)).join('');
  const near = (e: PointerEvent<SVGSVGElement>) => { const b = e.currentTarget.getBoundingClientRect(), px = ((e.clientX - b.left) / b.width) * W; setHot(entries.reduce((m, _, i) => (Math.abs(x(i) - px) < Math.abs(x(m) - px) ? i : m), 0)); };
  return (
    <figure className="trend">
      <figcaption>{title}<small>{unit}</small></figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}：${entries.map((e, i) => `${formatShortDate(startOf(e.session), site.timezone)} ${data.map((d, n) => `${lines[n].name} ${d[i] ?? '没有数值'}`).join('、')}`).join('；')}`} onPointerMove={near} onPointerLeave={() => setHot(null)}>
        {Array.from({ length: Math.round((hi - lo) / step) + 1 }, (_, i) => lo + i * step).map((v) => <g key={v}><line className="grid" x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} /><text x={PAD.l - 8} y={y(v) + 5} textAnchor="end">{v}</text></g>)}
        {entries.map((e, i) => (entries.length < 7 || i % 2 === 0) && <text key={e.taskId} x={x(i)} y={H - 6} textAnchor="middle">{formatShortDate(startOf(e.session), site.timezone)}</text>)}
        {hot !== null && <line className="cross" x1={x(hot)} x2={x(hot)} y1={PAD.t} y2={H - PAD.b} />}
        {data.map((d, n) => { const end = d.findLastIndex((v) => v !== undefined); return <g key={lines[n].name} className={lines[n].cls}><path d={path(d)} />{d.map((v, i) => v !== undefined && <circle key={i} cx={x(i)} cy={y(v)} r={i === hot ? 7 : 5} />)}{end >= 0 && <text className="end" x={x(end) + 12} y={y(d[end] ?? lo) + 5}>{lines.length > 1 && lines[n].name.slice(0, 1)} {d[end]}</text>}</g>; })}
      </svg>
      <p className="read" aria-live="off">{hot === null ? '指着图看每一次的数值' : `${formatShortDate(startOf(entries[hot].session), site.timezone)} ${entries[hot].session.title ?? ''}：${data.map((d, n) => (d[hot] === undefined ? `${lines[n].name}没有数值` : `${lines[n].name} ${d[hot]}${unit}`)).join('，')}`}</p>
    </figure>
  );
}

function Profile({ a, close }: { a: AthleteProfile; close: () => void }) {
  const ws = useWs();
  const qc = useQueryClient();
  const members = useMembers();
  const [v, set] = useState({ display_name: a.display_name, level: a.level ?? '', birth: a.birth_year ? String(a.birth_year) : '', gender: a.gender ?? '', note: a.note ?? '' });
  const [coaches, setCoaches] = useState(a.coach_user_ids);
  const { busy, run } = useRun();
  const save = () => run('save', async () => {
    await api.updateAthlete(ws.tenant.id, a.user_id, { display_name: v.display_name.trim(), level: v.level.trim() || null, birth_year: v.birth ? Number(v.birth) : null, gender: v.gender === 'male' || v.gender === 'female' ? v.gender : null, note: v.note.trim() || null });
    for (const id of coaches.filter((x) => !a.coach_user_ids.includes(x))) await api.linkCoachAthlete(ws.tenant.id, a.user_id, id);
    for (const id of a.coach_user_ids.filter((x) => !coaches.includes(x))) await api.unlinkCoachAthlete(ws.tenant.id, a.user_id, id);
    await qc.invalidateQueries({ queryKey: ['athletes'] });
  }, '资料存好了').then((ok) => { if (ok) close(); });
  return (
    <Dialog title="改资料" onClose={close}>
      <form onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <Field label="姓名"><input required maxLength={40} value={v.display_name} onChange={(e) => set({ ...v, display_name: e.target.value })} /></Field>
        <div className="pair"><Field label="班级"><input value={v.level} onChange={(e) => set({ ...v, level: e.target.value })} /></Field>
          <Field label="出生年份"><input inputMode="numeric" pattern="[0-9]{4}" value={v.birth} onChange={(e) => set({ ...v, birth: e.target.value })} /></Field>
          <Field label="性别"><select value={v.gender} onChange={(e) => set({ ...v, gender: e.target.value })}><option value="">不填</option><option value="female">女</option><option value="male">男</option></select></Field></div>
        <Field label="备注"><textarea rows={3} value={v.note} onChange={(e) => set({ ...v, note: e.target.value })} /></Field>
        {ws.admin && <fieldset><legend>谁来带</legend><div className="chips">{members.data?.filter((m) => m.role === 'coach').map((m) => <button key={m.user_id} type="button" aria-pressed={coaches.includes(m.user_id)} onClick={() => setCoaches((c) => (c.includes(m.user_id) ? c.filter((x) => x !== m.user_id) : [...c, m.user_id]))}>{m.display_name}</button>)}</div></fieldset>}
        <button className="solid" disabled={busy !== null}>保存</button>
      </form>
    </Dialog>
  );
}
