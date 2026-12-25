import '@fontsource/smiley-sans/index.css';
import '@fontsource-variable/archivo/wdth.css';
import './styles/app.css';
import './styles/pages.css';
import './styles/print.css';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StrictMode, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, MemoryRouter, useLocation } from 'react-router';
import { isApiError } from '@/api';
import { App } from '@/app/App';
import { AuthProvider } from '@/app/auth';
import { Toasts } from '@/ui/bits';

const qc = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, staleTime: 5000, retry: (n, e) => n < 2 && !(isApiError(e) && e.status > 0 && e.status < 500) } } });
// 嵌在沙箱页面里没有地址栏可用，改用内存路由
const Router = import.meta.env.VITE_ROUTER === 'memory' ? MemoryRouter : BrowserRouter;
function ToTop() { const { pathname } = useLocation(); useEffect(() => { void scrollTo(0, 0); }, [pathname]); return null; }

const root = document.getElementById('root');
if (root) createRoot(root).render(
  <StrictMode><QueryClientProvider client={qc}><Router><ToTop /><AuthProvider><Toasts><App /></Toasts></AuthProvider></Router></QueryClientProvider></StrictMode>,
);
