import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api, type AddMemberRole, type Member, type Site } from '@/api';
import { useMembers, useWs } from '@/app/data';
import { ROLE_LABELS } from '@/lib/display';
import { formatRelative, TIMEZONE_OPTIONS } from '@/lib/time';
import { Cap, Dialog, Empty, Failed, Field, Loading, useRun } from '@/ui/bits';

const TABS = ['成员', '场馆', '设备'] as const;
const ROLES: AddMemberRole[] = ['admin', 'coach', 'athlete'];
export function Admin() {
  const ws = useWs();
  const [tab, set] = useState<(typeof TABS)[number]>('成员');
  if (!ws.admin) return <Empty title="不存在或无权访问" />;
  return (
    <main className="page">
      <div className="title"><h1>{ws.tenant.name}</h1></div>
      <div className="views" role="group" aria-label="管理什么">{TABS.map((t) => <button key={t} type="button" aria-pressed={t === tab} onClick={() => set(t)}>{t}</button>)}</div>
      {tab === '成员' ? <Members /> : tab === '场馆' ? <Sites /> : <Devices />}
    </main>
  );
}

function Members() {
  const { tenant: t } = useWs();
  const list = useMembers();
  const qc = useQueryClient();
  const { busy, run } = useRun();
  const [adding, setAdding] = useState(false);
  const [gone, setGone] = useState<Member | null>(null);
  const [v, set] = useState({ user_id: '', role: 'athlete' as AddMemberRole });
  const [find, setFind] = useState('');
  const fresh = () => Promise.all([['members'], ['athletes'], ['access']].map((queryKey) => qc.invalidateQueries({ queryKey })));
  if (list.error) return <Failed error={list.error} retry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  return (
    <>
      <div className="row"><input type="search" className="find" placeholder={`找人，共 ${list.data.length} 位`} aria-label="找成员" value={find} onChange={(e) => setFind(e.target.value)} /><button type="button" className="solid" onClick={() => setAdding(true)}>加成员</button></div>
      <ul className="table">{list.data.filter((m) => m.display_name.includes(find.trim())).map((m) => (
        <li key={m.user_id}><Cap name={m.display_name} /><b>{m.display_name}</b>
          {m.role === 'owner' ? <span>{ROLE_LABELS.owner}</span> : <><select aria-label={`${m.display_name}的身份`} value={m.role} disabled={busy !== null} onChange={(e) => void run(m.user_id, async () => { await api.updateMemberRole(t.id, m.user_id, { role: e.target.value as AddMemberRole }); await fresh(); }, '身份改好了')}>{ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}</select>
            <button type="button" className="quiet" onClick={() => setGone(m)}>移出</button></>}</li>
      ))}</ul>
      {adding && <Dialog title="加成员" onClose={() => setAdding(false)}>
        <form onSubmit={(e) => { e.preventDefault(); void run('add', async () => { await api.addMember(t.id, { ...v, user_id: v.user_id.trim() }); await fresh(); }, '加进来了').then((ok) => { if (ok) { setAdding(false); set({ user_id: '', role: 'athlete' }); } }); }}>
          <Field label="用户编号" hint="请对方先注册，编号显示在他的首页或账号里"><input required value={v.user_id} onChange={(e) => set({ ...v, user_id: e.target.value })} /></Field>
          <Field label="身份"><select value={v.role} onChange={(e) => set({ ...v, role: e.target.value as AddMemberRole })}>{ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}</select></Field>
          <button className="solid" disabled={busy !== null}>加进来</button>
        </form></Dialog>}
      {gone && <Dialog title={`把${gone.display_name}移出机构`} onClose={() => setGone(null)}><p>移出后，对方不能再打开这里的任何内容，以前的记录会留着。</p><button type="button" className="danger" disabled={busy !== null} onClick={() => void run('del', async () => { await api.removeMember(t.id, gone.user_id); await fresh(); }, '已移出').then((ok) => { if (ok) setGone(null); })}>移出</button></Dialog>}
    </>
  );
}

function Sites() {
  const ws = useWs();
  const [edit, setEdit] = useState<Site | 'new' | null>(null);
  return (
    <>
      <div className="row"><button type="button" className="solid" onClick={() => setEdit('new')}>加场馆</button></div>
      {ws.sites.map((s) => <section key={s.id} className="site-card"><div className="title"><div><h2>{s.name}</h2><p>{s.address || '还没填地址'}</p></div><button type="button" className="line" onClick={() => setEdit(s)}>改场馆</button></div><Access site={s} /></section>)}
      {edit && <SiteForm site={edit === 'new' ? null : edit} close={() => setEdit(null)} />}
    </>
  );
}
function Access({ site }: { site: Site }) {
  const { tenant: t } = useWs();
  const qc = useQueryClient();
  const members = useMembers();
  const { busy, run } = useRun();
  const allowed = useQuery({ queryKey: ['access', site.id], queryFn: () => api.listSiteMembers(t.id, site.id) });
  if (!allowed.data) return <Loading />;
  const has = (id: string) => allowed.data.some((m) => m.user_id === id);
  return <div className="chips"><span>能进这个馆的教练</span>{members.data?.filter((m) => m.role === 'coach').map((m) => (
    <button key={m.user_id} type="button" aria-pressed={has(m.user_id)} disabled={busy !== null} onClick={() => void run(m.user_id, async () => { await (has(m.user_id) ? api.revokeSiteAccess : api.grantSiteAccess)(t.id, site.id, m.user_id); await qc.invalidateQueries({ queryKey: ['access', site.id] }); }, has(m.user_id) ? '已收回' : '已授权')}>{m.display_name}</button>
  ))}</div>;
}
function SiteForm({ site, close }: { site: Site | null; close: () => void }) {
  const { tenant: t } = useWs();
  const qc = useQueryClient();
  const { busy, run } = useRun();
  const [v, set] = useState({ name: site?.name ?? '', address: site?.address ?? '', timezone: site?.timezone ?? 'Asia/Shanghai' });
  return (
    <Dialog title={site ? '改场馆' : '加场馆'} onClose={close}>
      <form onSubmit={(e) => { e.preventDefault(); void run('s', async () => { await (site ? api.updateSite(t.id, site.id, v) : api.createSite(t.id, v)); await Promise.all([qc.invalidateQueries({ queryKey: ['sites'] }), qc.invalidateQueries({ queryKey: ['all-sites'] })]); }, '存好了').then((ok) => { if (ok) close(); }); }}>
        <Field label="名称"><input required value={v.name} onChange={(e) => set({ ...v, name: e.target.value })} /></Field>
        <Field label="地址"><input value={v.address} onChange={(e) => set({ ...v, address: e.target.value })} /></Field>
        <Field label="时区"><select value={v.timezone} onChange={(e) => set({ ...v, timezone: e.target.value })}>{TIMEZONE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></Field>
        <button className="solid" disabled={busy !== null}>保存</button>
      </form>
    </Dialog>
  );
}

function Devices() {
  const { tenant: t, site: s } = useWs();
  const nodes = useQuery({ queryKey: ['edges', s.id], queryFn: () => api.listEdgeNodes(t.id, s.id), refetchInterval: 30_000 });
  const cams = useQuery({ queryKey: ['devices', s.id], queryFn: () => api.listDevices(t.id, s.id) });
  const error = nodes.error ?? cams.error;
  if (error) return <Failed error={error} retry={() => { void nodes.refetch(); void cams.refetch(); }} />;
  if (!nodes.data || !cams.data) return <Loading />;
  if (!nodes.data.length) return <Empty title={`${s.name}还没有接入主机`} />;
  return <>{nodes.data.map((n) => (
    <section key={n.id} className="site-card"><div className="title"><div><h2>{n.name}</h2><p>{n.online ? '在线' : '离线'}，{n.last_seen_at ? `${formatRelative(n.last_seen_at)}报过平安` : '从没连上过'}{n.software_version && `，${n.software_version}`}</p></div><span className={`tag ${n.online ? 'ok' : 'bad'}`}>{n.online ? '在线' : '离线'}</span></div>
      <ul className="cams">{cams.data.filter((c) => c.edge_node_id === n.id).map((c) => <li key={c.id} className={c.status}><b>{c.name}</b><span>{c.status === 'active' ? '可以录' : '停用'}</span></li>)}</ul></section>
  ))}</>;
}
