import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api, type MediaSyncRequest, type SessionParticipant, type TrainingSession } from '@/api';
import { elbowGap, num, useMembers, useWs, type Row } from '@/app/data';
import { errorTitle } from '@/lib/display';
import { formatTime } from '@/lib/time';
import { Cap, Empty, useRun } from '@/ui/bits';
import { VideoDialog } from './Video';

interface Props { session: TrainingSession; rows: Row[]; people: SessionParticipant[]; analyse: (r: Row) => void; busy: string | null; refresh: () => Promise<unknown>; }
/** 一人一行：录像、分析、结果和下一步都在这一行 */
export function Roster({ session, rows, people, analyse, busy, refresh }: Props) {
  const ws = useWs();
  const [play, setPlay] = useState<Row | null>(null);
  const { busy: stopping, run } = useRun();
  if (!rows.length) return <Empty title="这里还没有人" />;
  const cancel = (r: Row) => void run(r.key, async () => { await api.requestAnalysisTaskCancellation(ws.tenant.id, ws.site.id, r.task?.analysis_task_id ?? ''); await refresh(); }, '已经请求取消');
  return (
    <ul className="roster">
      {rows.map((r) => {
        const gap = elbowGap(r.report), rate = num(r.report, 'freestyle.cycle_rate'), id = r.task?.analysis_task_id;
        return (
          <li key={r.key}>
            <Cap name={r.athleteId ? r.name : '?'} tone={r.tone} fraction={r.fraction} />
            <div className="who">{r.athleteId ? <Link to={ws.to(`athletes/${r.athleteId}`)}>{r.name}</Link> : <Claim row={r} session={session} people={people} />}<span>{r.lane} 道{r.capture?.captured_at_utc && `，${formatTime(r.capture.captured_at_utc, ws.site.timezone)} 录`}</span></div>
            <div className="film">{!r.capture ? <span>没有录像</span> : r.asset ? <button type="button" className="quiet" onClick={() => setPlay(r)}>看录像</button> : <Fetch row={r} session={session} refresh={refresh} />}</div>
            <div className="res">
              <b className={r.tone}>{r.text}{r.tone === 'busy' && ` ${Math.round(r.fraction * 100)}%`}</b>
              <span>{r.tone === 'bad' ? errorTitle(r.task?.error?.code ?? '', r.task?.error?.message) : r.report ? [rate !== undefined && `划频 ${rate}`, gap !== undefined && `左右肘差 ${gap}°`].filter(Boolean).join('，') || r.report.diagnostics[0]?.title : ''}</span>
            </div>
            <div className="go">
              {id && <Link className="quiet" to={ws.to(`tasks/${id}`)}>分析经过</Link>}
              {r.report && <Link className={r.tone === 'todo' ? 'solid' : 'line'} to={ws.to(`reports/${id}`)}>{r.tone === 'todo' ? '复核' : '看报告'}</Link>}
              {r.tone === 'bad' && <button type="button" className="solid" disabled={busy !== null} onClick={() => analyse(r)}>重新分析</button>}
              {r.tone === 'ready' && r.asset && <button type="button" className="solid" disabled={busy !== null} onClick={() => analyse(r)}>开始分析</button>}
              {(r.tone === 'busy' || r.tone === 'wait') && <button type="button" className="line" disabled={stopping !== null || Boolean(r.task?.cancel_requested_at)} onClick={() => cancel(r)}>取消</button>}
            </div>
          </li>
        );
      })}
      {play?.asset && <VideoDialog asset={play.asset} name={play.name} close={() => setPlay(null)} />}
    </ul>
  );
}

/** 调取原片：从场馆主机按需传到云端 */
function Fetch({ row, session, refresh }: { row: Row; session: TrainingSession; refresh: () => Promise<unknown> }) {
  const { tenant: t, site } = useWs();
  const qc = useQueryClient();
  const { busy, run } = useRun();
  const key = ['sync', row.capture?.capture_id];
  const req = useQuery<MediaSyncRequest | null>({
    queryKey: key, staleTime: Infinity,
    queryFn: async () => { const old = qc.getQueryData<MediaSyncRequest | null>(key); return old ? api.getMediaSyncRequest(t.id, site.id, session.id, old.id) : null; },
    refetchInterval: (q) => (q.state.data?.status === 'requested' ? 2000 : false),
  });
  const state = req.data?.status;
  useEffect(() => { if (state === 'fulfilled') void refresh(); }, [state]); // eslint-disable-line react-hooks/exhaustive-deps
  const nodes = useQuery({ queryKey: ['devices', site.id], queryFn: () => api.listDevices(t.id, site.id) });
  const ask = () => run('ask', async () => {
    const c = row.capture, node = nodes.data?.find((d) => d.id === c?.device_id)?.edge_node_id;
    if (!c || !node) throw new Error('找不到这段录像所在的主机');
    qc.setQueryData(key, await api.createMediaSyncRequest(t.id, site.id, session.id, { capture_id: c.capture_id, target_edge_node_id: node, target_device_id: c.device_id, purpose: 'coach_review' }));
  });
  if (session.status !== 'completed') return <span>录完后上传</span>;
  if (state === 'requested') return <button type="button" className="quiet" disabled={busy !== null} onClick={() => void run('stop', async () => { qc.setQueryData(key, await api.revokeMediaSyncRequest(t.id, site.id, session.id, req.data?.id ?? '')); }, '不调取了')}>正在传，点此停止</button>;
  return <button type="button" className="quiet" disabled={busy !== null || !nodes.data} onClick={() => void ask()}>调取原片</button>;
}

/** 没有对上人的录像，由教练指认 */
function Claim({ row, session, people }: { row: Row; session: TrainingSession; people: SessionParticipant[] }) {
  const { tenant: t, site } = useWs();
  const qc = useQueryClient();
  const members = useMembers();
  const { busy, run } = useRun();
  const free = members.data?.filter((m) => m.role === 'athlete' && !people.some((p) => p.athlete_user_id === m.user_id && p.capture_id)) ?? [];
  const set = (id: string) => run('claim', async () => {
    const rest = people.filter((p) => p.athlete_user_id !== id), old = people.find((p) => p.athlete_user_id === id);
    await api.setSessionParticipants(t.id, site.id, session.id, [...rest, { session_id: session.id, athlete_user_id: id, lane: old?.lane ?? row.lane, capture_id: row.capture?.capture_id }]);
    await qc.invalidateQueries({ queryKey: ['people', session.id] });
  }, '对上了');
  return <select aria-label="这段录像是谁" value="" disabled={busy !== null} onChange={(e) => void set(e.target.value)}><option value="" disabled>这段是谁？</option>{free.map((m) => <option key={m.user_id} value={m.user_id}>{m.display_name}</option>)}</select>;
}
