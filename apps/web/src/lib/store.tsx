import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import type { PublicationState } from '../api/types';
import { makeReport, seedSessions, valuesFor, type Lane, type PoolSession } from '../mocks/demo';

interface Store {
  sessions: PoolSession[];
  setPublication: (taskId: string, state: PublicationState) => void;
  rerun: (taskId: string) => void;
}
const Ctx = createContext<Store | null>(null);

const mapLanes = (all: PoolSession[], f: (l: Lane, s: PoolSession) => Lane) =>
  all.map((s) => ({ ...s, lanes: s.lanes.map((l) => f(l, s)) }));

export function StoreProvider({ children }: { children: ReactNode }) {
  const [sessions, set] = useState(seedSessions);

  // 演示用：推进分析进度（WEB-M03）
  useEffect(() => {
    const id = setInterval(() => set((all) => {
      if (!all.some((s) => s.lanes.some((l) => l.state === 'running' || l.state === 'queued'))) return all;
      return mapLanes(all, (l, s) => {
        const busy = s.lanes.filter((x) => x.state === 'running').length;
        if (l.state === 'queued') return busy < 2 ? { ...l, state: 'running', fraction: 0.01 } : l;
        if (l.state !== 'running') return l;
        const fraction = l.fraction + 0.006;
        return fraction < 1 ? { ...l, fraction }
          : { ...l, fraction: 1, state: 'succeeded', report: makeReport(l.taskId, s, l.athleteId, 'pending_review', valuesFor(Number(l.athleteId.slice(1)) - 1, s.k)) };
      });
    }), 500);
    return () => clearInterval(id);
  }, []);

  const value = useMemo<Store>(() => ({
    sessions,
    setPublication: (taskId, state) => set((all) => mapLanes(all, (l) =>
      l.taskId === taskId && l.report ? { ...l, report: { ...l.report, publication: { state } } } : l)),
    rerun: (taskId) => set((all) => mapLanes(all, (l) =>
      l.taskId === taskId ? { ...l, state: 'queued', fraction: 0, error: undefined } : l)),
  }), [sessions]);
  return <Ctx value={value}>{children}</Ctx>;
}
export const value = (l: Lane | undefined, key: string) => l?.report?.metrics.find((m) => m.metric_key === key && m.availability === 'available')?.value;
export const elbowGap = (l: Lane | undefined) => {
  const a = value(l, 'freestyle.left_elbow_mean'), b = value(l, 'freestyle.right_elbow_mean');
  return a === undefined || b === undefined ? undefined : Math.abs(a - b);
};
/** 同一学员上一次有报告的课；学员端只算已发布的 */
export function previous(all: PoolSession[], taskId: string, publishedOnly: boolean) {
  const at = all.findIndex((s) => s.lanes.some((l) => l.taskId === taskId));
  const who = all[at]?.lanes.find((l) => l.taskId === taskId)?.athleteId;
  return all.slice(at + 1).flatMap((s) => s.lanes).find((l) => l.athleteId === who && l.report && (!publishedOnly || l.report.publication.state === 'published'));
}
export function useStore() {
  const s = useContext(Ctx);
  if (!s) throw new Error('StoreProvider missing');
  return s;
}
