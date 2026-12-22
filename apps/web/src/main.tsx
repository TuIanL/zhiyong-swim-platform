import '@fontsource/smiley-sans/index.css';
import '@fontsource-variable/archivo/wdth.css';
import './styles/app.css';
import { StrictMode, useCallback, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AthleteLog } from './features/AthleteLog';
import { CoachPool } from './features/CoachPool';
import { ReportPage } from './features/ReportPage';
import { StoreProvider } from './lib/store';

export type Role = 'coach' | 'athlete';

function App() {
  const [role, setRole] = useState<Role>('coach');
  const [open, setOpen] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState('s4');
  const go = useCallback((id: string | null) => { setOpen(id); scrollTo(0, 0); }, []);
  const swap = useCallback((r: Role) => { setRole(r); setOpen(null); scrollTo(0, 0); }, []);
  if (open) return <ReportPage key={open} taskId={open} role={role} back={() => go(null)} open={go} />;
  return role === 'coach'
    ? <CoachPool sessionId={sessionId} pick={setSessionId} open={go} swap={swap} />
    : <AthleteLog open={go} swap={swap} />;
}

const root = document.getElementById('root');
if (root) createRoot(root).render(<StrictMode><StoreProvider><App /></StoreProvider></StrictMode>);
