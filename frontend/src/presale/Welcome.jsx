/** Everything before signing in: sign in, sign up, email check, and a new password. */
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ClipboardCheck, FileText, TrendingUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Field, Loading, Notice } from './ui';
import { api, errorText, useAction, useLoad } from './lib';
import { BusyButton } from './kit';
import { useSession } from './session';

export function Mark({ className = 'h-10 w-10' }) {
  return (
    <svg viewBox="0 0 40 40" className={className} aria-hidden="true">
      <rect width="40" height="40" rx="10" className="fill-primary" />
      <path d="M10 28V18l10-7 10 7v10" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinejoin="round" strokeLinecap="round" />
      <path d="M15.5 23.5l3.4 3.4 6-6.4" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

const POINTS = [
  [ClipboardCheck, 'One place for every enquiry', 'Score leads, record requirements and plan site visits.'],
  [FileText, 'BOQ to quotation', 'Build the BOQ from the requirements, then send proposals and quotations as PDF.'],
  [TrendingUp, 'Know what closes', 'Follow-ups on time, and reports that show what wins.'],
];

function Frame({ title, about, children, foot }) {
  useEffect(() => { document.title = `${title} | Drawlead Pre-Sales`; }, [title]);
  return (
    <div className="grid min-h-screen bg-canvas lg:grid-cols-[1fr_1.1fr]">
      <aside className="hidden flex-col justify-between bg-sidebar p-12 text-sidebar-foreground lg:flex">
        <div className="flex items-center gap-3"><Mark /><span className="text-lg font-semibold text-sidebar-strong">Drawlead Pre-Sales</span></div>
        <div className="max-w-md space-y-8">
          <p className="text-3xl font-semibold leading-tight text-sidebar-strong">From the first call to the signed deal.</p>
          <ul className="space-y-5">
            {POINTS.map(([Icon, name, text]) => (
              <li key={name} className="flex gap-4">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-sidebar-accent text-sidebar-accent-foreground"><Icon className="h-5 w-5" /></span>
                <span><span className="block font-medium text-sidebar-strong">{name}</span><span className="text-sm">{text}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-sm text-sidebar-muted">For construction companies</p>
      </aside>
      <main className="flex items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><Mark /><span className="text-lg font-semibold">Drawlead Pre-Sales</span></div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {about && <p className="mt-1.5 text-sm text-muted-foreground">{about}</p>}
          <div className="mt-6">{children}</div>
          {foot && <div className="mt-6 text-sm text-muted-foreground">{foot}</div>}
        </div>
      </main>
    </div>
  );
}

const LINK = 'font-medium text-primary-strong underline-offset-4 hover:underline';
const submit = (work) => (e) => { e.preventDefault(); work(); };

export function SignIn() {
  const { refresh } = useSession();
  const context = useLoad('/context');
  const [params] = useSearchParams();
  const [form, setForm] = useState({ email: params.get('email') || '', password: '' });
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
    <Frame title="Sign in" about="Use your Pre-Sales email and password." foot={context.data?.signup_open && <>New here? <Link to="/signup" className={LINK}>Open a company account</Link></>}>
      <form onSubmit={submit(go)} className="space-y-4">
        {params.get('ready') && <Notice tone="good">Your account is ready. Sign in to start.</Notice>}
        {problem && <Notice tone="bad" role="alert" data-testid="sign-in-problem">{problem}</Notice>}
        <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="username" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="Password" htmlFor="password"><Input id="password" type="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="sign-in">Sign in</BusyButton>
        <p className="text-center text-sm"><Link to="/forgot" className={LINK}>I forgot my password</Link></p>
      </form>
    </Frame>
  );
}

export function SignUp() {
  const context = useLoad('/context');
  const [form, setForm] = useState({ company_name: '', owner_name: '', email: '', phone: '', password: '' });
  const [sent, setSent] = useState(false);
  const [run, busy] = useAction();
  const box = (name, props) => ({ id: name, value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }), ...props });
  const back = <>Already have an account? <Link to="/login" className={LINK}>Sign in</Link></>;
  if (context.data && !context.data.signup_open) {
    return <Frame title="Open an account" foot={back}><Notice>Sign-up is not open yet. Please contact Drawlead and we will open your account.</Notice></Frame>;
  }
  if (sent) {
    return <Frame title="Check your email" foot={back}><Notice tone="good">We sent a link to <b>{form.email}</b>. Press it within 24 hours to open your account.</Notice></Frame>;
  }
  return (
    <Frame title="Open a company account" about="You become the Business Owner and can add your team." foot={back}>
      <form onSubmit={submit(() => run(() => api.post('/signup', form).then(() => setSent(true))))} className="space-y-4">
        <Field label="Company name" htmlFor="company_name" required><Input {...box('company_name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'organization' })} /></Field>
        <Field label="Your name" htmlFor="owner_name" required><Input {...box('owner_name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'name' })} /></Field>
        <Field label="Email" htmlFor="email" required><Input {...box('email', { required: true, type: 'email', autoComplete: 'username' })} /></Field>
        <Field label="Phone" htmlFor="phone"><Input {...box('phone', { type: 'tel', autoComplete: 'tel' })} /></Field>
        <Field label="Password" htmlFor="password" required hint="8 or more characters, with letters and numbers."><Input {...box('password', { required: true, type: 'password', minLength: 8, maxLength: 72, autoComplete: 'new-password' })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="sign-up">Continue</BusyButton>
      </form>
    </Frame>
  );
}

export function Verify() {
  const [params] = useSearchParams();
  const go = useNavigate();
  const [problem, setProblem] = useState('');
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return; // React runs effects twice while developing
    started.current = true;
    api.post('/signup/verify', { token: params.get('token') || '' }, { quiet: true })
      .then(({ data }) => go(`/login?ready=1&email=${encodeURIComponent(data.email)}`, { replace: true }))
      .catch((error) => setProblem(errorText(error)));
  }, [params, go]);
  return (
    <Frame title={problem ? 'This did not work' : 'Opening your account'}>
      {problem ? <div className="space-y-4"><Notice tone="bad">{problem}</Notice><Button asChild variant="outline"><Link to="/signup">Sign up again</Link></Button></div> : <Loading text="This takes a few seconds…" />}
    </Frame>
  );
}

export function Forgot() {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);
  const [run, busy] = useAction();
  return (
    <Frame title="Forgot your password?" about="We send a link to choose a new one." foot={<Link to="/login" className={LINK}>Back to sign in</Link>}>
      {sent ? <Notice tone="good">If this email has an account, the link is on its way. It works for 60 minutes.</Notice> : (
        <form onSubmit={submit(() => run(() => api.post('/auth/forgot', { email }).then(() => setSent(true))))} className="space-y-4">
          <Field label="Email" htmlFor="email"><Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></Field>
          <BusyButton type="submit" size="lg" className="w-full" busy={busy}>Send the link</BusyButton>
        </form>
      )}
    </Frame>
  );
}

export function Reset() {
  const [params] = useSearchParams();
  const go = useNavigate();
  const [password, setPassword] = useState('');
  const [run, busy] = useAction();
  const save = () => run(async () => {
    await api.post('/auth/reset', { token: params.get('token') || '', password });
    go('/login', { replace: true });
  }, 'Saved. Sign in with your new password.');
  return (
    <Frame title="Choose a new password" foot={<Link to="/forgot" className={LINK}>Ask for a new link</Link>}>
      <form onSubmit={submit(save)} className="space-y-4">
        <Field label="New password" htmlFor="password" hint="8 or more characters, with letters and numbers."><Input id="password" type="password" required minLength={8} maxLength={72} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy}>Save</BusyButton>
      </form>
    </Frame>
  );
}

export function PasswordForm({ first = false, onDone }) {
  const empty = { current_password: '', new_password: '', again: '' };
  const [form, setForm] = useState(empty);
  const [run, busy] = useAction();
  const differs = form.again && form.again !== form.new_password;
  const save = () => run(async () => {
    await api.post('/auth/password', { current_password: form.current_password, new_password: form.new_password });
    setForm(empty);
    await onDone?.();
  }, 'Your password is changed');
  const box = (name, autoComplete) => ({ id: name, type: 'password', required: true, maxLength: 72, autoComplete, value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }) });
  return (
    <form onSubmit={submit(save)} className="space-y-4">
      <Field label={first ? 'First password' : 'Current password'} htmlFor="current_password"><Input {...box('current_password', 'current-password')} /></Field>
      <Field label="New password" htmlFor="new_password" hint="8 or more characters, with letters and numbers."><Input {...box('new_password', 'new-password')} /></Field>
      <Field label="New password again" htmlFor="again" error={differs ? 'The two passwords are different' : ''}><Input {...box('again', 'new-password')} /></Field>
      <BusyButton type="submit" busy={busy} disabled={!form.again || differs} data-testid="save-password">Save password</BusyButton>
    </form>
  );
}

export function FirstPassword() {
  const { refresh, signOut, user } = useSession();
  return (
    <Frame title={`Welcome, ${user.name.split(' ')[0]}`} about="Choose your own password to start." foot={<button type="button" onClick={signOut} className={LINK}>Sign out</button>}>
      <PasswordForm first onDone={refresh} />
    </Frame>
  );
}
