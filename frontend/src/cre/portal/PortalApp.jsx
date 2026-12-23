/**
 * The Client Portal at /client-relations/portal: a company's clients follow their projects
 * (payments, the final estimate, additional costs, pre-construction) and answer what waits for
 * them. Its own login and session; src/index.js opens it instead of the ERP.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Building2, ChevronRight, LogOut, Mail, Moon, Phone, Sun, UserRound } from 'lucide-react';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useTheme } from '@/hooks/useTheme';
import { Empty, Field, Loading, Notice, Page, Panel, PasswordInput, Pill } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import '@/presale/presale.css';
import { errorCode, errorText, initials } from '../lib';
import { Mark } from '../Welcome';
import { PORTAL, PROJECT, PortalSession, api, onSignInAgain, useAction, useLoad, usePortal } from './portal';
import ProjectPage from './Project';

// public/index.html records screens and clicks of the ERP. Clients of our customers must not be recorded.
window.posthog?.set_config?.({ autocapture: false, disable_session_recording: true, capture_pageleave: false });

function SessionProvider({ children }) {
  const [state, setState] = useState({ status: 'loading' });
  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get('/auth/me', { quiet: true });
      setState({ status: 'in', ...data });
    } catch (error) {
      if (errorCode(error) === 'portal_closed') setState({ status: 'closed', message: errorText(error) });
      else if (error.response?.status === 401) setState({ status: 'out' });
      else setState((s) => (s.status === 'loading' ? { status: 'offline' } : s));
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => onSignInAgain(refresh), [refresh]);
  const signOut = useCallback(async () => {
    try { await api.post('/auth/logout', null, { quiet: true }); } finally { setState({ status: 'out' }); }
  }, []);
  const value = useMemo(() => ({ ...state, refresh, signOut }), [state, refresh, signOut]);
  return <PortalSession.Provider value={value}>{children}</PortalSession.Provider>;
}

// ==================== Before signing in ====================

const LINK = 'font-medium text-primary-strong underline-offset-4 hover:underline';
const submit = (work) => (e) => { e.preventDefault(); work(); };

function Frame({ title, about, children, foot, company }) {
  useEffect(() => { document.title = `${title} | Client portal`; }, [title]);
  return (
    <div className="presale-frame flex min-h-screen items-center justify-center px-5 py-10">
      <main className="w-full max-w-[420px] rounded-3xl border border-border bg-card p-6 shadow-sm sm:p-8">
        <div className="mb-6 flex items-center gap-3">
          <Mark className="h-10 w-10 shrink-0" />
          <span className="min-w-0 leading-tight">
            <span className="block truncate font-semibold">{company || 'Client portal'}</span>
            <span className="block text-xs text-muted-foreground">{company ? 'Client portal' : 'Follow your home, step by step'}</span>
          </span>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {about && <p className="mt-1.5 text-sm text-muted-foreground">{about}</p>}
        <div className="mt-6">{children}</div>
        {foot && <div className="mt-6 text-sm text-muted-foreground">{foot}</div>}
      </main>
    </div>
  );
}

function SignIn() {
  const { refresh } = usePortal();
  const [form, setForm] = useState({ email: '', password: '' });
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    setProblem('');
    try {
      await api.post('/auth/login', form, { quiet: true });
      await refresh();
    } catch (error) {
      setProblem(errorText(error));
      setBusy(false);
    }
  };
  return (
    <Frame title="Sign in" about="See your project, your payments and anything that needs your answer."
      foot="No password yet? Use the link your builder sent you, or ask them to send it again.">
      <form onSubmit={submit(go)} className="space-y-4">
        {problem && <Notice tone="bad" role="alert" data-testid="portal-sign-in-problem">{problem}</Notice>}
        <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="username" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} data-testid="portal-email" /></Field>
        <Field label="Password" htmlFor="password"><PasswordInput id="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} data-testid="portal-password" /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="portal-sign-in">Sign in</BusyButton>
        <p className="text-center text-sm"><Link to="/forgot" className={LINK}>I forgot my password</Link></p>
      </form>
    </Frame>
  );
}

function Forgot() {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  const [run, busy] = useAction();
  return (
    <Frame title="Forgot your password?" about="We send a link to choose a new one." foot={<Link to="/login" className={LINK}>Back to sign in</Link>}>
      {sent ? <Notice tone="good">If this email has a client login, the link is on its way. It works for 60 minutes.</Notice> : (
        <form onSubmit={submit(() => run(() => api.post('/auth/forgot', { email }).then(() => setSent(true))))} className="space-y-4">
          <Field label="Email" htmlFor="email"><Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></Field>
          <BusyButton type="submit" size="lg" className="w-full" busy={busy}>Send the link</BusyButton>
        </form>
      )}
    </Frame>
  );
}

/** From the invitation or a reset link: choose a password, and you are signed in. */
function SetPassword() {
  const { refresh } = usePortal();
  const [params] = useSearchParams();
  const token = params.get('token') || '';
  const go = useNavigate();
  const link = useLoad(token ? `/auth/link?token=${encodeURIComponent(token)}` : null);
  const [form, setForm] = useState({ password: '', again: '' });
  const [run, busy] = useAction();
  const differs = form.again && form.again !== form.password;
  const save = () => run(async () => {
    await api.post('/auth/set-password', { token, password: form.password });
    await refresh();
    go('/', { replace: true });
  }, 'Your password is saved');
  if (!token || link.error) {
    return (
      <Frame title="This link does not work" foot={<Link to="/login" className={LINK}>Go to sign in</Link>}>
        <Notice tone="wait">{link.error ? errorText(link.error) : 'The link is not complete.'} Ask your builder to send a new one, or use “I forgot my password” on the sign-in page.</Notice>
      </Frame>
    );
  }
  if (!link.data) return <Loading />;
  const first = link.data.kind === 'invite';
  return (
    <Frame company={link.data.company} title={first ? `Welcome, ${link.data.name.split(' ')[0]}` : 'Choose a new password'}
      about={first ? `Choose a password for ${link.data.email}. You sign in with this email from now on.` : `For ${link.data.email}.`}>
      <form onSubmit={submit(save)} className="space-y-4">
        <Field label="Password" htmlFor="password" hint="8 or more characters, with letters and numbers."><PasswordInput id="password" required minLength={8} maxLength={72} autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} data-testid="portal-new-password" /></Field>
        <Field label="Password again" htmlFor="again" error={differs ? 'The two passwords are different' : ''}><PasswordInput id="again" required maxLength={72} autoComplete="new-password" value={form.again} onChange={(e) => setForm({ ...form, again: e.target.value })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} disabled={!form.again || differs} data-testid="portal-save-password">{first ? 'Open my portal' : 'Save'}</BusyButton>
      </form>
    </Frame>
  );
}

// ==================== Signed in ====================

function TopBar() {
  const { company, client, signOut } = usePortal();
  const { isDark, toggleTheme } = useTheme();
  return (
    <header className="sticky top-0 z-20 border-b border-border bg-canvas/85 backdrop-blur-md">
      <div className="mx-auto flex h-16 w-full max-w-6xl items-center gap-3 px-4 sm:px-6 lg:px-8">
        <Link to="/" className="flex min-w-0 items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <Mark className="h-9 w-9 shrink-0" />
          <span className="min-w-0 leading-tight">
            <span className="block truncate text-sm font-semibold sm:text-base" data-testid="portal-company">{company.name}</span>
            <span className="block text-xs text-muted-foreground">Client portal</span>
          </span>
        </Link>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={isDark ? 'Use light colours' : 'Use dark colours'}>{isDark ? <Sun /> : <Moon />}</Button>
          <Link to="/account" aria-label="My account" className="flex items-center gap-2 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground">{initials(client.name)}</span>
            <span className="hidden max-w-[10rem] truncate pr-1 text-sm font-medium md:block">{client.name}</span>
          </Link>
          <Button variant="ghost" size="icon" onClick={signOut} aria-label="Sign out" data-testid="portal-sign-out"><LogOut /></Button>
        </div>
      </div>
    </header>
  );
}

function Projects() {
  const { projects, client } = usePortal();
  useEffect(() => { document.title = 'My projects | Client portal'; }, []);
  if (projects.length === 1) return <Navigate to={`/projects/${projects[0].project_id}`} replace />;
  return (
    <Page title={`Hello, ${client.name.split(' ')[0]}`} about={projects.length ? 'Choose a project to see its payments, estimate and progress.' : undefined}>
      {!projects.length ? (
        <Panel><Empty title="No project is shared with you yet">Your builder adds your project here. Please contact them if you expected to see it.</Empty></Panel>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {projects.map((p) => (
            <Link key={p.project_id} to={`/projects/${p.project_id}`} data-testid={`portal-project-${p.project_id}`}
              className="flex items-center gap-4 rounded-2xl border border-border bg-card p-5 transition-colors hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary-soft text-primary-strong"><Building2 className="h-5 w-5" /></span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">{p.name}</span>
                <span className="block truncate text-sm text-muted-foreground">{[p.code, p.location].filter(Boolean).join(' · ')}</span>
                <span className="mt-2 flex flex-wrap gap-1.5">
                  <Pill tone={PROJECT[p.status]?.[1]}>{PROJECT[p.status]?.[0] || p.status}</Pill>
                  {p.waiting > 0 && <Pill tone="wait">{p.waiting} need{p.waiting === 1 ? 's' : ''} your answer</Pill>}
                </span>
              </span>
              <ChevronRight className="h-5 w-5 shrink-0 text-muted-foreground" />
            </Link>
          ))}
        </div>
      )}
    </Page>
  );
}

function Account() {
  const { client, company } = usePortal();
  const empty = { current_password: '', new_password: '', again: '' };
  const [form, setForm] = useState(empty);
  const [run, busy] = useAction();
  const differs = form.again && form.again !== form.new_password;
  useEffect(() => { document.title = 'My account | Client portal'; }, []);
  const save = () => run(async () => {
    await api.post('/auth/password', { current_password: form.current_password, new_password: form.new_password });
    setForm(empty);
  }, 'Your password is changed');
  const box = (name, autoComplete) => ({ id: name, required: true, maxLength: 72, autoComplete, value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }) });
  return (
    <Page title="My account">
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="You">
          <dl className="space-y-3 text-sm">
            <div className="flex items-center gap-3"><UserRound className="h-4 w-4 text-muted-foreground" /><dd className="font-medium">{client.name}</dd></div>
            <div className="flex items-center gap-3"><Mail className="h-4 w-4 text-muted-foreground" /><dd>{client.email}</dd></div>
            {client.phone && <div className="flex items-center gap-3"><Phone className="h-4 w-4 text-muted-foreground" /><dd>{client.phone}</dd></div>}
          </dl>
          <p className="mt-4 text-sm text-muted-foreground">To change your email or phone, please ask {company.name}.</p>
        </Panel>
        <Panel title="Change password">
          <form onSubmit={submit(save)} className="space-y-4">
            <Field label="Current password" htmlFor="current_password"><PasswordInput {...box('current_password', 'current-password')} /></Field>
            <Field label="New password" htmlFor="new_password" hint="8 or more characters, with letters and numbers."><PasswordInput {...box('new_password', 'new-password')} /></Field>
            <Field label="New password again" htmlFor="again" error={differs ? 'The two passwords are different' : ''}><PasswordInput {...box('again', 'new-password')} /></Field>
            <BusyButton type="submit" busy={busy} disabled={!form.again || differs}>Save password</BusyButton>
          </form>
        </Panel>
      </div>
    </Page>
  );
}

function Pages() {
  const { status, message, refresh, signOut } = usePortal();
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  if (status === 'loading') return <Loading />;
  if (status === 'offline') return <Empty title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>Check your internet and try again.</Empty>;
  if (status === 'closed') {
    return (
      <Frame title="The portal is not open right now" foot={<button type="button" onClick={signOut} className={LINK}>Sign out</button>}>
        <Notice tone="wait">{message}</Notice>
      </Frame>
    );
  }
  if (status === 'out') {
    return (
      <Routes>
        <Route path="/forgot" element={<Forgot />} />
        <Route path="/set-password" element={<SetPassword />} />
        {/* The address stays, so signing in opens the page that was asked for. */}
        <Route path="*" element={<SignIn />} />
      </Routes>
    );
  }
  return (
    <div className="presale-frame min-h-screen">
      <TopBar />
      <main id="page">
        <Routes>
          {/* A link from an email works for a signed-in client too. */}
          <Route path="/set-password" element={<SetPassword />} />
          {['/login', '/forgot'].map((path) => <Route key={path} path={path} element={<Navigate to="/" replace />} />)}
          <Route index element={<Projects />} />
          <Route path="/projects/:projectId" element={<ProjectPage />} />
          <Route path="/account" element={<Account />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export default function PortalApp() {
  return (
    <BrowserRouter basename={PORTAL}>
      <SessionProvider>
        <Pages />
        <Toaster position="top-center" richColors closeButton />
      </SessionProvider>
    </BrowserRouter>
  );
}
