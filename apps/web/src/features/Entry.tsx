import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router';
import { api, DATA_MODE, DEMO_ACCOUNTS, errorMessage, isApiError } from '@/api';
import { useAuth } from '@/app/auth';
import { PoolTop, type CapSpot } from '@/scene/PoolTop';
import { Arrow, Field, Mark } from '@/ui/bits';

const still = () => undefined;
/** 登录页的水面：几道光在泳道里来回，不代表任何人 */
function Lights() {
  const box = useRef<HTMLDivElement>(null);
  const [spots, set] = useState<CapSpot[]>([]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let n = 0;
    const go = () => { n++; set([.1, .5, .3, .75, .2].map((d, i) => ({ key: String(i), x: el.clientWidth * (.25 + ((d + n * (.13 + i * .03)) % 1) * .7), y: (i + .5) * el.clientHeight / 5, wake: true }))); };
    go();
    const t = setInterval(go, 2600);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="lights" ref={box} aria-hidden="true">
      <PoolTop caps={spots} lanes={5} radius={11} place={still} />
    </div>
  );
}
const Frame = ({ title, children }: { title: string; children: ReactNode }) => (
  <main className="entry">
    <section className="welcome"><Lights /><Mark /><p className="slogan">每一次划水，<br />都看得见</p></section>
    <section className="form"><h1>{title}</h1>{children}</section>
  </main>
);

export function Login() {
  const { session, login } = useAuth();
  const at = useLocation() as { state: { from?: string; email?: string } | null };
  const [email, setEmail] = useState(at.state?.email ?? '');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  if (session) return <Navigate to={at.state?.from ?? '/'} replace />;
  const go = async (e: string, p: string) => {
    if (!e.trim() || !p) return setError('请填写邮箱和密码');
    setBusy(true); setError('');
    try { await login({ email: e, password: p }); } catch (x) { setError(errorMessage(x)); setBusy(false); }
  };
  return (
    <Frame title="登录">
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void go(email, password); }} noValidate>
        <Field label="邮箱"><input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label="密码" error={error}><input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <button className="solid" disabled={busy}>{busy ? '正在登录' : '登录'}</button>
        <p>还没有账号？<Link to="/register">注册</Link></p>
      </form>
      {DATA_MODE === 'mock' && (
        <div className="demo"><p>演示版，点一个身份直接进去</p>
          <ul>{DEMO_ACCOUNTS.map((a) => <li key={a.email}><button type="button" disabled={busy} onClick={() => void go(a.email, a.password)}><b>{a.roleLabel}</b>{a.name}<Arrow /></button></li>)}</ul>
        </div>
      )}
    </Frame>
  );
}

export function Register() {
  const nav = useNavigate();
  const [v, set] = useState({ display_name: '', email: '', password: '' });
  const [bad, setBad] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setBad({});
    try { await api.register(v); await nav('/login', { state: { email: v.email } }); }
    catch (x) { setBad(isApiError(x) && x.fieldErrors ? x.fieldErrors : { password: errorMessage(x) }); setBusy(false); }
  };
  const input = (k: keyof typeof v, type: string, auto: string) => <input type={type} autoComplete={auto} value={v[k]} onChange={(e) => set({ ...v, [k]: e.target.value })} />;
  return (
    <Frame title="注册">
      <form onSubmit={(e) => void submit(e)} noValidate>
        <Field label="姓名" error={bad.display_name}>{input('display_name', 'text', 'name')}</Field>
        <Field label="邮箱" error={bad.email}>{input('email', 'email', 'username')}</Field>
        <Field label="密码" error={bad.password} hint="12 到 128 位">{input('password', 'password', 'new-password')}</Field>
        <button className="solid" disabled={busy}>{busy ? '正在注册' : '注册'}</button>
        <p>已有账号？<Link to="/login">登录</Link></p>
      </form>
    </Frame>
  );
}
