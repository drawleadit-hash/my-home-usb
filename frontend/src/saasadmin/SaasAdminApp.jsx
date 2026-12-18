/**
 * SaaS Super Admin at /saas-admin: Drawlead's view of its SaaS products, the companies that
 * signed up for them, their subscriptions and payments, and how sales and sign-ups go.
 * It has its own login (API /api/saas-admin) and is separate from the ERP's Super Admin,
 * which stays as it is. src/index.js opens it for /saas-admin.
 *
 *   shared.jsx      API, formats, session, data, the frame and the menu
 *   Dashboard.jsx   the first page
 *   Module.jsx      one live product (Modules in the menu): its companies, Manage, Record a payment
 *   Operations.jsx  Subscriptions, Payments, Activity log
 *   Growth.jsx      Sales, Marketing
 */
import { useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useParams } from 'react-router-dom';
import { Boxes } from 'lucide-react';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Empty, Field, Loading, Notice } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import '@/presale/presale.css';
import { api, DataProvider, errorText, SessionProvider, useSession, useTitle } from './shared';
import { Dashboard } from './Dashboard';
import { Module } from './Module';
import { Activity, Payments, Subscriptions } from './Operations';
import { Marketing, Sales } from './Growth';

function SignIn() {
  const { refresh } = useSession();
  const [form, setForm] = useState({ email: '', password: '' });
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  useTitle('Sign in');
  const go = async (e) => {
    e.preventDefault();
    setBusy(true);
    setProblem('');
    try {
      await api.post('/auth/login', form);
      await refresh();
    } catch (error) {
      setProblem(errorText(error));
      setBusy(false);
    }
  };
  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-4">
      <form onSubmit={go} className="w-full max-w-sm space-y-4 rounded-2xl border border-border bg-card p-6 shadow-sm">
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-foreground text-background"><Boxes className="h-5 w-5" /></span>
          <div><h1 className="text-lg font-semibold leading-tight">SaaS Super Admin</h1><p className="text-sm text-muted-foreground">Drawlead</p></div>
        </div>
        {problem && <Notice tone="bad" role="alert">{problem}</Notice>}
        <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="username" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Password" htmlFor="password"><Input id="password" type="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="admin-sign-in">Sign in</BusyButton>
      </form>
    </div>
  );
}

/** The old addresses, /products/<key>, still open the module. */
function OldProduct() {
  const { key } = useParams();
  return <Navigate to={`/modules/${key}`} replace />;
}

function Pages() {
  const { status, refresh } = useSession();
  if (status === 'loading') return <Loading />;
  if (status === 'offline') return <Empty title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>Check your internet and try again.</Empty>;
  if (status === 'out') return <SignIn />;
  return (
    <DataProvider>
      <Routes>
        <Route index element={<Dashboard />} />
        <Route path="/modules/:key" element={<Module />} />
        <Route path="/products/:key" element={<OldProduct />} />
        <Route path="/subscriptions" element={<Subscriptions />} />
        <Route path="/payments" element={<Payments />} />
        <Route path="/activity" element={<Activity />} />
        <Route path="/sales" element={<Sales />} />
        <Route path="/marketing" element={<Marketing />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </DataProvider>
  );
}

export default function SaasAdminApp() {
  return (
    <BrowserRouter basename="/saas-admin">
      <SessionProvider>
        <Pages />
        <Toaster position="top-center" richColors closeButton />
      </SessionProvider>
    </BrowserRouter>
  );
}
