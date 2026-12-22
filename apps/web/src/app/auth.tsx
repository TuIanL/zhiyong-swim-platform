import { useQueryClient } from '@tanstack/react-query';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, readStoredSession, UNAUTHORIZED_EVENT, writeStoredSession, type AuthSession, type LoginInput } from '@/api';

interface Auth { session: AuthSession | null; login: (i: LoginInput) => Promise<void>; logout: () => Promise<void>; }
const Ctx = createContext<Auth | null>(null);
const live = (s: AuthSession | null) => (s && Date.parse(s.expires_at) > Date.now() ? s : null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [session, set] = useState(() => live(readStoredSession()));
  const clear = useCallback(() => { writeStoredSession(null); set(null); qc.clear(); }, [qc]);
  // 401 或到期：清掉登录信息；路由守卫会带着原地址回登录页
  useEffect(() => {
    addEventListener(UNAUTHORIZED_EVENT, clear);
    const left = session ? Date.parse(session.expires_at) - Date.now() : 0;
    const t = session ? setTimeout(clear, Math.min(left, 2e9)) : undefined;
    return () => { removeEventListener(UNAUTHORIZED_EVENT, clear); clearTimeout(t); };
  }, [session, clear]);
  const value = useMemo<Auth>(() => ({
    session,
    login: async (i) => { const s = await api.login(i); qc.clear(); writeStoredSession(s); set(s); },
    logout: async () => { try { await api.logout(); } finally { clear(); } },
  }), [session, qc, clear]);
  return <Ctx value={value}>{children}</Ctx>;
}
export function useAuth() {
  const a = useContext(Ctx);
  if (!a) throw new Error('AuthProvider missing');
  return a;
}
