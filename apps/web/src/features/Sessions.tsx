import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { api, type SessionStatus, type TrainingSession } from '@/api';
import { startOf, TONES, useRoster, useSessions, useWs } from '@/app/data';
import { formatDateTime } from '@/lib/time';
import { Dialog, Empty, Failed, Field, Loading, useRun } from '@/ui/bits';

const FILTERS: { id: SessionStatus | null; text: string }[] = [{ id: null, text: '全部' }, { id: 'planned', text: '还没上' }, { id: 'recording', text: '正在录' }, { id: 'completed', text: '录完的' }, { id: 'cancelled', text: '取消的' }];

/** 每节课是一条泳道，水里的光点就是每个人的状态 */
export function Sessions() {
  const list = useSessions();
  const [only, setOnly] = useState<SessionStatus | null>(null);
  const [adding, setAdding] = useState(false);
  if (list.error) return <Failed error={list.error} retry={() => void list.refetch()} />;
  if (!list.data) return <Loading />;
  const rank = (s: TrainingSession) => (s.status === 'recording' ? '2' : s.status === 'planned' ? '1' : '0') + startOf(s);
  const shown = list.data.filter((s) => !only || s.status === only).sort((a, b) => rank(b).localeCompare(rank(a)));
  return (
    <main className="page wide">
      <div className="title"><h1>训练课</h1><button type="button" className="solid" onClick={() => setAdding(true)}>新建一节</button></div>
      <div className="tally" role="group" aria-label="只看某种课">{FILTERS.map((f) => { const n = list.data.filter((s) => !f.id || s.status === f.id).length; return n > 0 && <button key={f.text} type="button" aria-pressed={only === f.id} onClick={() => setOnly(f.id)}>{f.text}<b>{n}</b></button>; })}</div>
      {shown.length ? <ol className="strips">{shown.map((s) => <Strip key={s.id} s={s} />)}</ol> : <Empty title="还没有训练课" />}
      {adding && <Create close={() => setAdding(false)} />}
    </main>
  );
}

function Strip({ s }: { s: TrainingSession }) {
  const ws = useWs();
  const { rows, ready } = useRoster(s.status === 'cancelled' ? undefined : s);
  const at = (f: string) => formatDateTime(startOf(s), ws.site.timezone, f);
  const said = s.status === 'cancelled' ? '已取消' : s.status === 'planned' ? (rows.length ? '等着开录' : '还没排学员') : s.status === 'recording' ? '正在录像'
    : TONES.filter((t) => t.tone !== 'done').map((t) => [rows.filter((r) => r.tone === t.tone).length, t.text] as const).filter(([n]) => n).slice(0, 3).map(([n, t]) => `${n} 人${t}`).join('，') || '都处理完了';
  return (
    <li><Link to={ws.to(`sessions/${s.id}`)} className={`strip ${s.status}`}>
      <span className="date">{s.status === 'planned' ? <b>待上</b> : <><b>{at('D')}</b>{at('M月')}</>}</span>
      <span className="swim">
        <strong>{s.title || '未命名训练课'}</strong><span>{ready || s.status === 'cancelled' ? said : '正在读取'}</span>
        <span className="mini" aria-hidden="true">{rows.map((r) => <i key={r.key} className={r.tone} />)}</span>
      </span>
    </Link></li>
  );
}

function Create({ close }: { close: () => void }) {
  const ws = useWs();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [title, setTitle] = useState('');
  const { busy, run } = useRun();
  return (
    <Dialog title="新建训练课" onClose={close}>
      <form onSubmit={(e) => { e.preventDefault(); void run('new', async () => {
        const s = await api.createTrainingSession(ws.tenant.id, ws.site.id, title.trim() ? { title: title.trim() } : {});
        await qc.invalidateQueries({ queryKey: ['sessions'] });
        await nav(ws.to(`sessions/${s.id}?new=1`));
      }); }}>
        <Field label="课程名称" hint="可以先空着，之后再改"><input value={title} maxLength={60} placeholder="例如：自由泳抱水专项" onChange={(e) => setTitle(e.target.value)} /></Field>
        <button className="solid" disabled={busy !== null}>{busy ? '正在新建' : '下一步，排学员'}</button>
      </form>
    </Dialog>
  );
}
