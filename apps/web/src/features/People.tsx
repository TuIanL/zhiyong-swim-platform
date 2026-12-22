import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api, type SessionParticipant, type TrainingSession } from '@/api';
import { useWs } from '@/app/data';
import { Dialog, Failed, Loading, useRun } from '@/ui/bits';
import { LANES } from './Pool';

/** 点名字就排进人最少的泳道；在泳道里再点一下，换到下一道 */
export function People({ session, current, close }: { session: TrainingSession; current: SessionParticipant[]; close: () => void }) {
  const { tenant: t, site } = useWs();
  const qc = useQueryClient();
  const athletes = useQuery({ queryKey: ['athletes', t.id], queryFn: () => api.listAthletes(t.id) });
  const [list, set] = useState(current);
  const { busy, run } = useRun();
  const lanes = Array.from({ length: LANES }, (_, i) => list.filter((p) => (p.lane ?? 1) === i + 1));
  const names = new Map(athletes.data?.map((a) => [a.user_id, a.display_name]));
  const toggle = (id: string) => set((l) => {
    if (l.some((p) => p.athlete_user_id === id)) return l.filter((p) => p.athlete_user_id !== id);
    const n = Array.from({ length: LANES }, (_, i) => l.filter((p) => p.lane === i + 1).length);
    return [...l, { session_id: session.id, athlete_user_id: id, lane: n.indexOf(Math.min(...n)) + 1 }];
  });
  const save = () => run('save', async () => {
    await api.setSessionParticipants(t.id, site.id, session.id, list);
    await qc.invalidateQueries({ queryKey: ['people', session.id] });
  }, '名单存好了').then((ok) => { if (ok) close(); });
  return (
    <Dialog title={`排学员，已选 ${list.length} 人`} onClose={close}>
      {athletes.error ? <Failed error={athletes.error} /> : !athletes.data ? <Loading /> : (
        <>
          <div className="chips">
            {athletes.data.map((a) => { const on = list.find((p) => p.athlete_user_id === a.user_id); return <button key={a.user_id} type="button" aria-pressed={Boolean(on)} disabled={Boolean(on?.capture_id)} title={on?.capture_id ? '已经有录像，不能移出' : undefined} onClick={() => toggle(a.user_id)}>{a.display_name}</button>; })}
          </div>
          <div className="lanes" role="group" aria-label="泳道，点名字换到下一道">
            {lanes.map((l, i) => <div key={i}><b>{i + 1}</b>{l.map((p) => <button key={p.athlete_user_id} type="button" onClick={() => set((all) => all.map((q) => (q === p ? { ...q, lane: (i + 1) % LANES + 1 } : q)))}>{names.get(p.athlete_user_id) ?? '其他学员'}</button>)}</div>)}
          </div>
          <div className="row"><button type="button" className="solid" disabled={busy !== null} onClick={() => void save()}>保存名单</button><span>在泳道里点名字，会换到下一道。</span></div>
        </>
      )}
    </Dialog>
  );
}
