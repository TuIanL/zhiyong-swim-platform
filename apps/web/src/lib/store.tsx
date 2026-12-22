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
          : { ...l, fraction: 1, state: 'succeeded', report: makeReport(l.taskId, s, l.athleteId, 'pending_review', valuesFor(l.lane - 1, 0)) };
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
export function useStore() {
  const s = useContext(Ctx);
  if (!s) throw new Error('StoreProvider missing');
  return s;
}
