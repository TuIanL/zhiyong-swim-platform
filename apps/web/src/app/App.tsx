import { useQuery } from '@tanstack/react-query';
import { useMemo, useState, type ReactNode } from 'react';
import { Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate, useParams } from 'react-router';
import { api, DATA_MODE, DEMO_ACCOUNTS, MOCK_REGISTRY, type Tenant } from '@/api';
import { Admin } from '@/features/Admin';
import { AthletePage, Athletes } from '@/features/Athletes';
import { AthleteLog } from '@/features/AthleteLog';
import { Login, Register } from '@/features/Entry';
import { AthleteReport, CoachReport } from '@/features/ReportPage';
import { Reports } from '@/features/Reports';
import { SessionPage } from '@/features/SessionPage';
import { Sessions } from '@/features/Sessions';
import { TaskPage } from '@/features/TaskPage';
import { ROLE_LABELS } from '@/lib/display';
import { Arrow, Dialog, Empty, Failed, Loading, Mark, useRun, useSay } from '@/ui/bits';
import { useAuth } from './auth';
import { useWs, WorkspaceCtx, type Workspace } from './data';

const LAST = 'zl.last-site';
const remember = (v: string) => { try { localStorage.setItem(LAST, v); } catch { /* 沙箱里没有存储就不记 */ } };
const recall = () => { try { return localStorage.getItem(LAST); } catch { return null; } };

export function App() {
  // 换人就整棵重建，不留上一个人的数据
  const who = useAuth().session?.user.id ?? 'guest';
  return (
    <Routes key={who}>
      <Route path="login" element={<Login />} />
      <Route path="register" element={<Register />} />
      <Route element={<SignedIn />}>
        <Route index element={<Start />} />
        <Route path="pick" element={<Pick />} />
        <Route path="t/:tenantId/s/:siteId" element={<WorkspaceGate />}>
          <Route element={<Shell />}>
            <Route index element={<SessionPage key="home" />} />
            <Route path="sessions" element={<Sessions />} />
            <Route path="sessions/:sessionId" element={<SessionPage />} />
            <Route path="tasks/:taskId" element={<TaskPage />} />
            <Route path="reports" element={<Reports />} />
            <Route path="athletes" element={<Athletes />} />
            <Route path="athletes/:userId" element={<AthletePage />} />
            <Route path="admin" element={<Admin />} />
            <Route path="*" element={<NotFound />} />
          </Route>
          <Route path="reports/:taskId" element={<CoachReport />} />
        </Route>
        <Route path="a" element={<AthleteGate />}>
          <Route index element={<AthleteLog />} />
          <Route path="reports/:taskId" element={<AthleteReport />} />
        </Route>
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

const useTenants = () => useQuery({ queryKey: ['tenants'], queryFn: () => api.listTenants(), staleTime: 60_000 });

function SignedIn() {
  const { session } = useAuth();
  const at = useLocation();
  return session ? <Outlet /> : <Navigate to="/login" replace state={{ from: at.pathname + at.search }} />;
}
export const NotFound = () => <main className="missing"><h1>不存在或无权访问</h1><Link className="solid" to="/">回到首页</Link></main>;

function Start() {
  const { session } = useAuth();
  const tenants = useTenants();
  if (tenants.error) return <Failed error={tenants.error} retry={() => void tenants.refetch()} />;
  if (!tenants.data) return <Loading />;
  if (!tenants.data.length) return (
    <main className="missing"><h1>还没有加入机构</h1><p>把下面的用户编号发给管理员，请他把你加进来。</p><code>{session?.user.id}</code><SignOut /></main>
  );
  if (tenants.data.every((t) => t.role === 'athlete')) return <Navigate to="/a" replace />;
  const last = recall();
  return last && tenants.data.some((t) => last.startsWith(`/t/${t.id}/`)) ? <Navigate to={last} replace /> : <Pick auto />;
}

function Pick({ auto = false }: { auto?: boolean }) {
  const tenants = useTenants();
  const staffed = tenants.data?.filter((t) => t.role !== 'athlete');
  const sites = useQuery({
    queryKey: ['all-sites', staffed?.map((t) => t.id).join()], enabled: Boolean(staffed),
    queryFn: async () => (await Promise.all((staffed ?? []).map(async (tenant) => (await api.listSites(tenant.id)).map((site) => ({ tenant, site }))))).flat(),
  });
  const error = tenants.error ?? sites.error;
  if (error) return <Failed error={error} retry={() => { void tenants.refetch(); void sites.refetch(); }} />;
  if (!sites.data) return <Loading text="正在找你的场馆" />;
  if (auto && sites.data.length === 1) return <Navigate to={`/t/${sites.data[0].tenant.id}/s/${sites.data[0].site.id}`} replace />;
  return (
    <main className="pick">
      <div className="bar"><Mark /><SignOut /></div>
      <h1>今天在哪个馆</h1>
      {!sites.data.length && <Empty title="还没有给你开通场馆"><p>请管理员在“管理”里把场馆授权给你。</p></Empty>}
      <ul>{sites.data.map(({ tenant, site }) => (
        <li key={site.id}><Link to={`/t/${tenant.id}/s/${site.id}`}><strong>{site.name}</strong><span>{site.address || tenant.name}</span><Arrow /></Link></li>
      ))}</ul>
    </main>
  );
}

const SignOut = () => { const { logout } = useAuth(); return <button type="button" className="quiet" onClick={() => void logout()}>退出登录</button>; };

function WorkspaceGate() {
  const { tenantId = '', siteId = '' } = useParams();
  const tenants = useTenants();
  const tenant: Tenant | undefined = tenants.data?.find((t) => t.id === tenantId);
  const staff = Boolean(tenant && tenant.role !== 'athlete');
  const sites = useQuery({ queryKey: ['sites', tenantId], queryFn: () => api.listSites(tenantId), enabled: staff });
  const site = sites.data?.find((s) => s.id === siteId);
  const ws = useMemo<Workspace | null>(() => {
    if (!tenant || !site) return null;
    const base = `/t/${tenant.id}/s/${site.id}`;
    remember(base);
    return { tenant, site, sites: sites.data ?? [], role: tenant.role, admin: tenant.role === 'owner' || tenant.role === 'admin', to: (p) => (p ? `${base}/${p}` : base) };
  }, [tenant, site, sites.data]);
  const error = tenants.error ?? sites.error;
  if (error) return <Failed error={error} retry={() => { void tenants.refetch(); void sites.refetch(); }} />;
  if (tenants.data && (!staff || (sites.data && !site))) return <NotFound />;
  return ws ? <WorkspaceCtx value={ws}><Outlet /></WorkspaceCtx> : <Loading />;
}
function AthleteGate() {
  const tenants = useTenants();
  if (tenants.error) return <Failed error={tenants.error} retry={() => void tenants.refetch()} />;
  if (!tenants.data) return <Loading />;
  return tenants.data.some((t) => t.role === 'athlete') ? <Outlet /> : <NotFound />;
}

function Shell() {
  const ws = useWs();
  const links = [['', '泳池'], ['sessions', '训练课'], ['reports', '报告'], ['athletes', '学员'], ...(ws.admin ? [['admin', '管理']] : [])];
  return (
    <div className="shell">
      <header className="bar top">
        <Link to={ws.to('')} aria-label="智泳云枢，回到泳池"><Mark /></Link>
        {ws.sites.length > 1 ? <Link className="site" to="/pick" title="换场馆">{ws.site.name}</Link> : <span className="site">{ws.site.name}</span>}
        <nav aria-label="主导航">{links.map(([p, t]) => <NavLink key={p} to={ws.to(p)} end={p === ''}>{t}</NavLink>)}</nav>
        <Account role={ROLE_LABELS[ws.role]} />
      </header>
      <Outlet />
    </div>
  );
}

/** 演示数据标记，点开能看到哪些是占位、什么时候换掉 */
export function MockTag() {
  const [open, set] = useState(false);
  return (
    <>
      <button type="button" className="mocktag" onClick={() => set(true)}>{DATA_MODE === 'mock' ? '演示数据' : '部分演示'}</button>
      {open && (
        <Dialog title="哪些是演示数据" onClose={() => set(false)}>
          <p>{DATA_MODE === 'mock' ? '现在所有内容都来自本页内置的演示数据，刷新就会还原，不是真实分析。' : '下面这些接口后端还没有，暂时用演示数据，其余已连接后端。'}</p>
          <ul className="registry">{MOCK_REGISTRY.map((m) => <li key={m.id}><code>{m.id}</code><div><b>{m.title}</b><span>替换条件：{m.exitCriteria}</span></div></li>)}</ul>
        </Dialog>
      )}
    </>
  );
}

export function Account({ role }: { role: string }) {
  const { session, login, logout } = useAuth();
  const [open, set] = useState(false);
  const { busy, run } = useRun();
  const say = useSay();
  const nav = useNavigate();
  const user = session?.user;
  const Item = ({ children }: { children: ReactNode }) => <li>{children}</li>;
  return (
    <div className="account">
      <MockTag />
      <button type="button" className="me" onClick={() => set(true)} aria-label={`我的账号，${user?.display_name}`}>{user?.display_name[0]}</button>
      {open && (
        <Dialog title={user?.display_name ?? '我的账号'} onClose={() => set(false)}>
          <dl className="facts"><div><dt>身份</dt><dd>{role}</dd></div><div><dt>邮箱</dt><dd>{user?.email}</dd></div><div><dt>用户编号</dt><dd><code>{user?.id}</code>
            <button type="button" className="quiet" onClick={() => void navigator.clipboard?.writeText(user?.id ?? '').then(() => say('已复制'), () => say('复制不了，请手动选中', true))}>复制</button></dd></div></dl>
          {DATA_MODE === 'mock' && <><h3>换个身份看看</h3><ul className="swap">{DEMO_ACCOUNTS.map((a) => (
            <Item key={a.email}><button type="button" className="line" disabled={busy !== null || a.email === user?.email}
              onClick={() => void run(a.email, async () => { await nav('/'); await login({ email: a.email, password: a.password }); })}>{a.roleLabel}：{a.name}</button></Item>
          ))}</ul></>}
          <button type="button" className="line" onClick={() => void logout()}>退出登录</button>
        </Dialog>
      )}
    </div>
  );
}
