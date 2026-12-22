import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router';
import { Link } from 'react-router';
import { api, isMockOperation, newIdempotencyKey, type AnalysisEvent } from '@/api';
import { useMembers, useWs } from '@/app/data';
import { errorDescription, errorTitle, PROVENANCE_LABELS, stageLabel, TASK_STATE_LABELS } from '@/lib/display';
import { initialTaskLiveState, reduceTaskEvents } from '@/lib/reduceTaskEvents';
import { isTaskActive } from '@/lib/status';
import { formatDateTime } from '@/lib/time';
import { Failed, Loading, useRun } from '@/ui/bits';

const say = (e: AnalysisEvent) => e.type === 'state_changed' ? TASK_STATE_LABELS[e.state] : e.type === 'progress' ? `${stageLabel(e.progress.stage)}，${Math.round(e.progress.fraction * 100)}%`
  : e.type === 'run_started' ? `第 ${e.attempt} 次运行开始` : `第 ${e.attempt} 次运行${e.state === 'succeeded' ? '完成' : e.state === 'failed' ? '失败' : '停止'}${e.error ? `：${errorTitle(e.error.code, e.error.message)}` : ''}`;

export function TaskPage() {
  const { taskId = '' } = useParams();
  const ws = useWs(), T = ws.tenant.id, S = ws.site.id;
  const nav = useNavigate();
  const qc = useQueryClient();
  const members = useMembers();
  const { busy, run } = useRun();
  const task = useQuery({ queryKey: ['task', taskId], queryFn: () => api.getAnalysisTask(T, S, taskId) });
  const log = useQuery({
    queryKey: ['log', taskId], enabled: task.isSuccess, staleTime: 0,
    // 只取没见过的事件，接在后面
    queryFn: async (): Promise<AnalysisEvent[]> => { const old = qc.getQueryData<AnalysisEvent[]>(['log', taskId]) ?? []; return [...old, ...(await api.listAnalysisTaskEvents(T, S, taskId, old.at(-1)?.sequence ?? 0)).items]; },
    refetchInterval: (q) => { const last = q.state.data?.findLast((e) => e.type === 'state_changed'); return last?.type === 'state_changed' && !isTaskActive(last.state) ? false : 1500; },
  });
  const session = useQuery({ queryKey: ['session', task.data?.session_id], enabled: task.isSuccess, queryFn: () => api.getTrainingSession(T, S, task.data?.session_id ?? '') });
  const people = useQuery({ queryKey: ['people', task.data?.session_id], enabled: task.isSuccess, queryFn: () => api.listSessionParticipants(T, S, task.data?.session_id ?? '') });
  const error = task.error ?? log.error;
  if (error) return <Failed error={error} retry={() => { void task.refetch(); void log.refetch(); }} />;
  if (!task.data || !log.data) return <Loading />;
  const t = task.data, live = reduceTaskEvents(initialTaskLiveState(t), log.data);
  const who = members.data?.find((m) => m.user_id === people.data?.find((p) => p.capture_id === t.capture_id)?.athlete_user_id)?.display_name ?? '未认领录像';
  const f = live.state === 'succeeded' ? 1 : live.progress?.fraction ?? 0;
  const v = t.latest_run?.version_manifest;
  const again = () => run('again', async () => {
    const n = await api.createAnalysisTask(T, S, t.session_id, { capture_id: t.capture_id, rerun_of_task_id: t.analysis_task_id }, newIdempotencyKey());
    await qc.invalidateQueries({ queryKey: ['tasks'] });
    await nav(ws.to(`tasks/${n.analysis_task_id}`));
  }, '已经重新排队');
  const stop = () => run('stop', async () => { await api.requestAnalysisTaskCancellation(T, S, taskId); await task.refetch(); }, '已经请求取消');
  return (
    <main className="page">
      <div className="title"><div><Link className="quiet" to={ws.to(`sessions/${t.session_id}?v=list`)}>回到{session.data?.title || '这节课'}</Link><h1>{who}，{TASK_STATE_LABELS[live.state]}</h1></div>
        <div className="row">
          {live.state === 'succeeded' && <Link className="solid" to={ws.to(`reports/${taskId}`)}>看报告</Link>}
          {isTaskActive(live.state) ? <button type="button" className="line" disabled={busy !== null || Boolean(t.cancel_requested_at)} onClick={() => void stop()}>{t.cancel_requested_at ? '正在取消' : '取消分析'}</button>
            : <button type="button" className="line" disabled={busy !== null} onClick={() => void again()}>重新分析</button>}
        </div></div>
      <div className={`lane ${live.state}`} role="progressbar" aria-valuenow={Math.round(f * 100)} aria-label="分析进度"><i style={{ width: `${f * 100}%` }} /><b>{Math.round(f * 100)}%</b></div>
      {live.error && <div className="warn"><strong>{errorTitle(live.error.code, live.error.message)}</strong><p>{errorDescription(live.error.code)}</p></div>}
      <div className="two">
        <section><h2>经过</h2><ol className="steps">{[...log.data].reverse().map((e) => <li key={e.sequence}><time>{formatDateTime(e.occurred_at, ws.site.timezone, 'M月D日 HH:mm:ss')}</time><span>{say(e)}</span></li>)}</ol></section>
        <section><h2>用的什么版本</h2>
          {v ? <dl className="facts">
            <div><dt>分析流程</dt><dd>{v.pipeline.id} {v.pipeline.version}</dd></div><div><dt>识别模型</dt><dd>{v.models.map((m) => `${m.name} ${m.version}`).join('，')}</dd></div>
            <div><dt>诊断规则</dt><dd>{v.diagnostics_rule_version}</dd></div><div><dt>报告格式</dt><dd>{v.report_schema_version}</dd></div><div><dt>数据来源</dt><dd>{isMockOperation('getAnalysisTask') ? '演示数据（WEB-M02）' : PROVENANCE_LABELS[v.provenance.kind]}</dd></div>
          </dl> : <p>开始运行后才有。</p>}
          {t.rerun_of_task_id && <Link className="quiet" to={ws.to(`tasks/${t.rerun_of_task_id}`)}>看重跑之前的那次</Link>}
        </section>
      </div>
    </main>
  );
}
