import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { createContext, useContext, useEffect, useMemo } from 'react';
import { api, isApiError, type AnalysisTask, type Capture, type Page, type ReportData, type Role, type SessionTrainingTask, type Site, type Tenant, type TrainingSession, type VideoAsset } from '@/api';
import { initialTaskLiveState, reduceTaskEvents, type TaskLiveState } from '@/lib/reduceTaskEvents';
import { isTaskActive } from '@/lib/status';
import type { Tone } from '@/ui/bits';

export interface Workspace { tenant: Tenant; site: Site; sites: Site[]; role: Role; admin: boolean; to: (path: string) => string; }
export const WorkspaceCtx = createContext<Workspace | null>(null);
export function useWs() {
  const w = useContext(WorkspaceCtx);
  if (!w) throw new Error('Workspace missing');
  return w;
}

export async function all<T>(page: (cursor: string | null) => Promise<Page<T>>): Promise<T[]> {
  const out: T[] = [];
  let cursor: string | null = null;
  do { const p: Page<T> = await page(cursor); out.push(...p.items); cursor = p.next_cursor; } while (cursor);
  return out;
}
const orNull = <T,>(p: Promise<T>) => p.catch((e: unknown) => { if (isApiError(e) && e.status === 404) return null; throw e; });

export const startOf = (s: TrainingSession) => s.started_at ?? s.cancelled_at ?? s.created_at;
export function useSessions() {
  const { tenant: t, site: s } = useWs();
  return useQuery({ queryKey: ['sessions', s.id], queryFn: () => all((cursor) => api.listTrainingSessions(t.id, s.id, { limit: 50, cursor })) });
}
export function useMembers() {
  const { tenant: t } = useWs();
  return useQuery({ queryKey: ['members', t.id], queryFn: () => api.listMembers(t.id), staleTime: 60_000 });
}

/** 名单上的一行：一名学员，或一段还没认领的录像 */
export interface Row {
  key: string; athleteId: string | null; name: string; lane: number;
  capture?: Capture; asset?: VideoAsset; task?: AnalysisTask; live?: TaskLiveState; report?: ReportData;
  tone: Tone; text: string; fraction: number;
}
export const TONES: { tone: Tone; text: string }[] = [
  { tone: 'todo', text: '待复核' }, { tone: 'bad', text: '失败' }, { tone: 'ready', text: '可分析' }, { tone: 'busy', text: '分析中' },
  { tone: 'wait', text: '排队' }, { tone: 'done', text: '已发布' }, { tone: 'none', text: '没有录像' },
];

function judge(row: Pick<Row, 'capture' | 'task' | 'live' | 'report'>, session: TrainingSession): Pick<Row, 'tone' | 'text' | 'fraction'> {
  const { task, live, report } = row;
  if (!row.capture) return { tone: 'none', text: session.status === 'planned' ? '等待上课' : '没有录像', fraction: 0 };
  if (!task || (live?.state ?? task.state) === 'cancelled') return session.status === 'completed' ? { tone: 'ready', text: '可分析', fraction: 0 } : { tone: 'none', text: '录像中', fraction: 0 };
  const state = live?.state ?? task.state;
  if (state === 'failed') return { tone: 'bad', text: '失败', fraction: 0 };
  if (state === 'succeeded') return report?.publication.state === 'published' ? { tone: 'done', text: '已发布', fraction: 1 } : { tone: 'todo', text: report?.publication.state === 'withdrawn' ? '已撤回' : '待复核', fraction: 1 };
  if (task.cancel_requested_at) return { tone: 'busy', text: '取消中', fraction: live?.progress?.fraction ?? 0 };
  if (state === 'running') return { tone: 'busy', text: '分析中', fraction: Math.max(live?.progress?.fraction ?? 0, 0.03) };
  return { tone: 'wait', text: '排队', fraction: 0 };
}

/** 任务进度：只按水位增量拉事件，到终态就停 */
function useLive(tasks: AnalysisTask[]) {
  const { tenant: t, site: s } = useWs();
  const qc = useQueryClient();
  const active = tasks.filter((x) => isTaskActive(x.state));
  const results = useQueries({
    queries: active.map((task) => ({
      queryKey: ['live', task.analysis_task_id],
      queryFn: async () => {
        const prev = qc.getQueryData<TaskLiveState>(['live', task.analysis_task_id]) ?? initialTaskLiveState(task);
        return reduceTaskEvents(prev, (await api.listAnalysisTaskEvents(t.id, s.id, task.analysis_task_id, prev.lastSequence)).items);
      },
      refetchInterval: (q: { state: { data?: TaskLiveState } }) => (q.state.data && !isTaskActive(q.state.data.state) ? false as const : 2000),
      staleTime: 0,
    })),
  });
  const map = new Map(active.map((x, i) => [x.analysis_task_id, results[i]?.data]));
  const ended = active.filter((x) => { const d = map.get(x.analysis_task_id); return d && !isTaskActive(d.state); }).map((x) => x.analysis_task_id).join();
  useEffect(() => { if (ended) { void qc.invalidateQueries({ queryKey: ['tasks'] }); void qc.invalidateQueries({ queryKey: ['reports'] }); } }, [ended, qc]);
  return map;
}

export function useRoster(session: TrainingSession | undefined) {
  const { tenant: t, site: s } = useWs();
  const id = session?.id ?? '', on = { enabled: Boolean(session) };
  const training = useQuery({ queryKey: ['training', id], queryFn: () => orNull(api.getSessionTrainingTask(t.id, s.id, id)), ...on, refetchInterval: session?.status === 'recording' ? 4000 : false });
  const people = useQuery({ queryKey: ['people', id], queryFn: () => api.listSessionParticipants(t.id, s.id, id), ...on });
  const members = useMembers();
  const assets = useQuery({ queryKey: ['assets', id], queryFn: () => all((cursor) => api.listSessionVideoAssets(t.id, s.id, id, { limit: 50, cursor })), ...on });
  const tasks = useQuery({ queryKey: ['tasks', id], queryFn: () => all((cursor) => api.listSessionAnalysisTasks(t.id, s.id, id, { limit: 50, cursor })), ...on });
  const latest = useMemo(() => {
    const m = new Map<string, AnalysisTask>();
    for (const x of tasks.data ?? []) { const old = m.get(x.capture_id); if (!old || old.created_at < x.created_at) m.set(x.capture_id, x); }
    return m;
  }, [tasks.data]);
  const live = useLive([...latest.values()]);
  const done = [...latest.values()].filter((x) => x.state === 'succeeded').map((x) => x.analysis_task_id).sort();
  const reports = useQuery({
    queryKey: ['reports', 'session', id, done.join()], enabled: tasks.isSuccess, placeholderData: (old) => old,
    queryFn: async () => new Map(await Promise.all(done.map(async (x) => [x, await api.getAnalysisReport(t.id, s.id, x)] as const))),
  });

  const queries = [training, people, members, assets, tasks, reports];
  const ready = queries.every((q) => q.data !== undefined);
  const rows = useMemo<Row[]>(() => {
    if (!session || !ready) return [];
    const captures = new Map((training.data?.captures ?? []).map((c) => [c.capture_id, c]));
    const make = (key: string, athleteId: string | null, name: string, lane: number, capture?: Capture): Row => {
      const task = capture && latest.get(capture.capture_id);
      const part = { capture, task, live: task && live.get(task.analysis_task_id), report: task && reports.data?.get(task.analysis_task_id) };
      return { key, athleteId, name, lane, asset: assets.data?.find((a) => a.source_capture_id === capture?.capture_id && a.status === 'ready'), ...part, ...judge(part, session) };
    };
    const out = (people.data ?? []).map((p, i) => {
      const c = p.capture_id ? captures.get(p.capture_id) : undefined;
      if (c) captures.delete(c.capture_id);
      return make(p.athlete_user_id, p.athlete_user_id, members.data?.find((m) => m.user_id === p.athlete_user_id)?.display_name ?? '未知学员', p.lane ?? (i % 6) + 1, c);
    });
    [...captures.values()].forEach((c, i) => out.push(make(c.capture_id, null, '未认领录像', (i % 6) + 1, c)));
    return out;
    // live 是每次渲染新建的 Map，用它的内容判断变化
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session, ready, training.data, people.data, members.data, assets.data, latest, reports.data, JSON.stringify([...live])]);
  return { rows, ready, training: training.data as SessionTrainingTask | null | undefined, people: people.data, tasks: tasks.data, error: queries.find((q) => q.error)?.error };
}

/** 全场馆的报告，用于报告列表、趋势和“上次”。后端缺少汇总接口，目前逐课逐任务读取。 */
export interface Entry { session: TrainingSession; taskId: string; captureId: string; athleteId: string | null; name: string; report: ReportData; }
export function useArchive() {
  const { tenant: t, site: s } = useWs();
  const sessions = useSessions();
  const done = sessions.data?.filter((x) => x.status === 'completed');
  return useQuery({
    queryKey: ['reports', 'archive', s.id, done?.map((x) => x.id).join()], enabled: Boolean(done), staleTime: 5000, placeholderData: (old) => old,
    queryFn: async () => (await Promise.all((done ?? []).map(async (session): Promise<Entry[]> => {
      const [people, tasks] = await Promise.all([api.listSessionParticipants(t.id, s.id, session.id), all((cursor) => api.listSessionAnalysisTasks(t.id, s.id, session.id, { limit: 50, cursor }))]);
      const newest = new Map<string, AnalysisTask>();
      for (const x of tasks) if (x.state === 'succeeded' && (newest.get(x.capture_id)?.created_at ?? '') < x.created_at) newest.set(x.capture_id, x);
      return Promise.all([...newest.values()].map(async (x) => {
        const report = await api.getAnalysisReport(t.id, s.id, x.analysis_task_id);
        return { session, taskId: x.analysis_task_id, captureId: x.capture_id, athleteId: people.find((p) => p.capture_id === x.capture_id)?.athlete_user_id ?? null, name: report.session_display.athlete_display_name ?? '未认领录像', report };
      }));
    }))).flat().sort((a, b) => startOf(b.session).localeCompare(startOf(a.session))),
  });
}
/** 同一学员在这节课之前最近的一份报告 */
export const before = (entries: Entry[] | undefined, athleteId: string | null, session: TrainingSession | undefined) =>
  session && athleteId ? entries?.find((e) => e.athleteId === athleteId && startOf(e.session) < startOf(session))?.report : undefined;

export const num = (r: ReportData | undefined, key: string) => { const m = r?.metrics.find((x) => x.metric_key === key); return m?.availability === 'available' ? m.value : undefined; };
export const elbowGap = (r: ReportData | undefined) => {
  const a = num(r, 'freestyle.left_elbow_mean'), b = num(r, 'freestyle.right_elbow_mean');
  return a === undefined || b === undefined ? undefined : Math.abs(a - b);
};

/** 只在本机或私有演示里存在的素材（不进仓库）；没有就返回空表 */
export interface Sprite { src: string; frames: number; width: number; height: number; fps: number; columns: number; headX: number; headY: number; }
export type LocalMedia = Record<string, { topview?: Sprite; side?: { src: string; note?: string } } | undefined>;
export function useLocalMedia(): LocalMedia {
  const base = `${import.meta.env.BASE_URL}local-media/`;
  const q = useQuery({
    queryKey: ['local-media'], staleTime: Infinity, retry: false,
    queryFn: async (): Promise<LocalMedia> => { try { const r = await fetch(`${base}manifest.json`); return r.ok ? ((await r.json()) as LocalMedia) : {}; } catch { return {}; } },
  });
  return useMemo(() => Object.fromEntries(Object.entries(q.data ?? {}).map(([k, v]) => [k, v && {
    topview: v.topview && { ...v.topview, src: base + v.topview.src }, side: v.side && { ...v.side, src: base + v.side.src },
  }])), [q.data, base]);
}
