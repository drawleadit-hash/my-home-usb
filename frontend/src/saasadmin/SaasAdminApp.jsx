/**
 * Drawlead Super Admin at /saas-admin: the companies that signed up, in every product, and the
 * people in them. It has its own login (API /api/saas-admin) and is separate from the ERP's
 * Super Admin. src/index.js opens it for /saas-admin.
 *
 *   shared.jsx     API, formats, session, the frame and the menu
 *   Dashboard.jsx  the first page: who to call today, and the numbers
 *   Companies.jsx  all companies, and opening a new one
 *   Company.jsx    one company: users, trial and payment, notes and history
 *   People.jsx     users of a company or of all companies: add, change, password, switch off
 *   Payments.jsx   the money received
 *   Activity.jsx   what every admin changed
 */
import { useState } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Boxes } from 'lucide-react';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Empty, Field, Loading, Notice } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import '@/presale/presale.css';
import { api, errorText, OverviewProvider, SessionProvider, useSession, useTitle } from './shared';
import { Dashboard } from './Dashboard';
import { Companies } from './Companies';
import { Company } from './Company';
import { AllUsers } from './People';
import { Payments } from './Payments';
import { Activity } from './Activity';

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
          <div><h1 className="text-lg font-semibold leading-tight">Drawlead Super Admin</h1><p className="text-sm text-muted-foreground">Companies and their users</p></div>
        </div>
        {problem && <Notice tone="bad" role="alert">{problem}</Notice>}
        <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="username" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Password" htmlFor="password"><Input id="password" type="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="admin-sign-in">Sign in</BusyButton>
      </form>
    </div>
  );
}

function Pages() {
  const { status, refresh } = useSession();
  if (status === 'loading') return <Loading />;
  if (status === 'offline') return <Empty title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>Check your internet and try again.</Empty>;
  if (status === 'out') return <SignIn />;
  return (
    <OverviewProvider>
      <Routes>
        <Route index element={<Dashboard />} />
        <Route path="/companies" element={<Companies />} />
        <Route path="/companies/:product/:companyId" element={<Company />} />
        <Route path="/users" element={<AllUsers />} />
        <Route path="/payments" element={<Payments />} />
        <Route path="/activity" element={<Activity />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </OverviewProvider>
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
