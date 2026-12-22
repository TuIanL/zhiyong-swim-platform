import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { errorMessage } from '@/api';

export type Tone = 'todo' | 'bad' | 'ready' | 'busy' | 'wait' | 'done' | 'none';

/** 泳帽：全站统一的学员标记，颜色表示状态 */
export const Cap = ({ name, tone = 'done', fraction = 0 }: { name: string; tone?: Tone; fraction?: number }) => (
  <span className={`cap ${tone}`} style={{ '--p': `${fraction * 360}deg` } as CSSProperties} aria-hidden="true">{name[0] ?? '?'}</span>
);
export const Arrow = ({ back }: { back?: boolean }) => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" style={back ? { rotate: '180deg' } : undefined}><path d="M2 8h11M8.5 3l5 5-5 5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" /></svg>
);
export const Mark = () => (
  <span className="mark">
    <svg viewBox="0 0 36 24" width="36" height="24" aria-hidden="true"><path d="M1 8c5.7-7 11.3-7 17 0s11.3 7 17 0M1 18c5.7-7 11.3-7 17 0s11.3 7 17 0" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" /></svg>
    智泳云枢
  </span>
);

export const Loading = ({ text = '正在读取' }: { text?: string }) => (
  <div className="loading" role="status"><svg viewBox="0 0 120 20" aria-hidden="true"><path d="M-40 10c10-12 20-12 30 0s20 12 30 0 20-12 30 0 20 12 30 0 20-12 30 0 20 12 30 0" fill="none" stroke="currentColor" strokeWidth="5" strokeLinecap="round" /></svg>{text}</div>
);
export const Failed = ({ error, retry }: { error: unknown; retry?: () => void }) => (
  <div className="empty" role="alert"><h2>{errorMessage(error)}</h2>{retry && <button type="button" className="solid" onClick={retry}>再试一次</button>}</div>
);
export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => <div className="empty"><h2>{title}</h2>{children}</div>;

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (d && !d.open) d.showModal(); }, []);
  return (
    <dialog ref={ref} className="dialog" aria-label={title} onClose={onClose} onCancel={onClose} onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div><header><h2>{title}</h2><button type="button" className="x" aria-label="关闭" onClick={onClose}>×</button></header>{children}</div>
    </dialog>
  );
}
export const Field = ({ label, error, hint, children }: { label: string; error?: string; hint?: string; children: ReactNode }) => (
  <label className="field"><span>{label}</span>{children}{error ? <em role="alert">{error}</em> : hint && <small>{hint}</small>}</label>
);

interface Say { (text: string, bad?: boolean): void; }
const ToastCtx = createContext<Say>(() => undefined);
export const useSay = () => useContext(ToastCtx);
export function Toasts({ children }: { children: ReactNode }) {
  const [list, set] = useState<{ id: number; text: string; bad: boolean }[]>([]);
  const n = useRef(0);
  const say = useCallback<Say>((text, bad = false) => {
    const id = ++n.current;
    set((l) => [...l.slice(-2), { id, text, bad }]);
    setTimeout(() => set((l) => l.filter((t) => t.id !== id)), bad ? 6000 : 3500);
  }, []);
  return <ToastCtx value={say}>{children}<div className="toasts" aria-live="polite">{list.map((t) => <p key={t.id} className={t.bad ? 'bad' : ''}>{t.text}</p>)}</div></ToastCtx>;
}

/** 执行一次写操作：防重复点击，失败时说明原因 */
export function useRun() {
  const say = useSay();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(async (key: string, job: () => Promise<unknown>, done?: string) => {
    setBusy(key);
    try { await job(); if (done) say(done); return true; } catch (e) { say(errorMessage(e), true); return false; } finally { setBusy(null); }
  }, [say]);
  return useMemo(() => ({ busy, run }), [busy, run]);
}
