/** Everything before work: sign in, sign up, starting the trial, trial ended, and a new password. Same flow as Pre-Sales. */
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { CalendarClock, FileCheck, Landmark } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { AuthBackdrop } from '@/components/AuthLayout';
import { AppMark } from '@/components/BrandMark';
import { useBranding } from '@/hooks/useBranding';
import { Field, Notice, PasswordInput } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import { PRODUCT, SLUG, api, chosenPlan, dayOnly, errorText, rememberPlan, startTrial, useAction, useLoad } from './lib';
import { useSession } from './session';

const TITLE = `Drawlead ${PRODUCT}`;

export function Mark({ className = 'h-10 w-10' }) {
  return (
    <svg viewBox="0 0 40 40" className={className} aria-hidden="true">
      <rect width="40" height="40" rx="10" className="fill-primary" />
      <path d="M11 27.5c2.5-3 5.4-4.5 9-4.5s6.5 1.5 9 4.5" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" />
      <circle cx="20" cy="15.5" r="4.3" fill="none" stroke="#fff" strokeWidth="2.6" />
    </svg>
  );
}

const POINTS = [
  [CalendarClock, 'Payment schedule and collections', 'Every stage requested, collected and approved, with cheques and transfers.'],
  [FileCheck, 'Final estimate with Planning', 'Approve, send a review back, or share it with the client.'],
  [Landmark, 'Pre-construction to handover', 'Bhoomi pooja, approvals and extra work, tracked for every project.'],
];

function useKeepPlan() {
  const [params] = useSearchParams();
  const plan = params.get('plan');
  useEffect(() => { if (plan) rememberPlan(plan); }, [plan]);
}

function BrandPanel() {
  const branding = useBranding();
  return (
    <aside className="relative hidden overflow-hidden bg-ink-950 p-12 text-white lg:flex lg:flex-col lg:justify-between xl:p-16">
      <AuthBackdrop />
      <div className="relative flex items-center gap-3">
        <AppMark branding={branding} className="h-10 w-10 shrink-0" />
        <div className="leading-tight"><p className="text-lg font-bold tracking-tight">{TITLE}</p><p className="text-xs text-white/50">Powered by Drawlead</p></div>
      </div>
      <div className="relative max-w-md">
        <p className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs font-medium text-brand-300">
          <span className="h-1.5 w-1.5 rounded-full bg-primary" /> From signed deal to handover
        </p>
        <p className="text-4xl font-semibold leading-[1.1] tracking-tight xl:text-[44px]">Every client payment, estimate and approval — <span className="text-brand-400">in one place.</span></p>
        <ul className="mt-10 space-y-5">
          {POINTS.map(([Icon, name, text]) => (
            <li key={name} className="flex items-start gap-4">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/[0.06] ring-1 ring-inset ring-white/10"><Icon className="h-[18px] w-[18px] text-brand-300" /></span>
              <span><span className="block text-sm font-semibold">{name}</span><span className="block text-sm text-white/55">{text}</span></span>
            </li>
          ))}
        </ul>
      </div>
      <p className="relative text-xs text-white/40">© {new Date().getFullYear()} Drawlead</p>
    </aside>
  );
}

function Frame({ title, about, children, foot, badge }) {
  useEffect(() => { document.title = `${title} | ${TITLE}`; }, [title]);
  return (
    <div className="min-h-screen bg-background lg:grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      <BrandPanel />
      <main className="flex min-h-screen items-center justify-center px-5 py-10 sm:px-10">
        <div className="w-full max-w-[420px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><Mark /><span className="text-lg font-semibold">{TITLE}</span></div>
          <p className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-primary-strong ring-1 ring-inset ring-brand-200/70 dark:bg-brand-950/40 dark:ring-brand-800/60">{badge || PRODUCT}</p>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight">{title}</h1>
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
const PLAN_NAMES = { starter: 'Starter', growth: 'Growth', business: 'Business' };

export function SignIn() {
  const { refresh } = useSession();
  const context = useLoad('/context');
  const company = useLoad(SLUG ? `/company/${SLUG}` : null);
  const [params] = useSearchParams();
  useKeepPlan();
  const [form, setForm] = useState({ login: params.get('login') || '', password: '' });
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
  const name = company.data?.name;
  return (
    <Frame title={name ? `Sign in to ${name}` : 'Sign in'} about="Use your phone number or email, and your password."
      foot={context.data?.signup_open && <>New here? <Link to="/signup" className={LINK}>Open a company account</Link></>}>
      <form onSubmit={submit(go)} className="space-y-4">
        {company.error && <Notice tone="wait">No company has the address <b>{SLUG}</b>. You can still sign in here.</Notice>}
        {problem && <Notice tone="bad" role="alert" data-testid="sign-in-problem">{problem}</Notice>}
        <Field label="Phone number or email" htmlFor="login"><Input id="login" autoComplete="username" required value={form.login} onChange={(e) => setForm({ ...form, login: e.target.value })} data-testid="sign-in-login" /></Field>
        <Field label="Password" htmlFor="password"><PasswordInput id="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="sign-in">Sign in</BusyButton>
        <p className="text-center text-sm"><Link to="/forgot" className={LINK}>I forgot my password</Link></p>
      </form>
    </Frame>
  );
}

export function SignUp() {
  const { refresh } = useSession();
  const [form, setForm] = useState({ name: '', phone: '', business_name: '', password: '' });
  const [run, busy] = useAction();
  useKeepPlan();
  const [params] = useSearchParams();
  const plan = PLAN_NAMES[params.get('plan')] || PLAN_NAMES[chosenPlan()];
  const box = (name, props) => ({ id: name, value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }), ...props });
  const go = () => run(async () => { await api.post('/signup', form); await refresh(); });
  return (
    <Frame title="Open a company account" badge={plan ? `${plan} plan · free trial` : 'Free trial'} about="Free for 30 days. You become the Business Owner and can add your team."
      foot={<>Already have an account? <Link to="/login" className={LINK}>Sign in</Link></>}>
      <form onSubmit={submit(go)} className="space-y-4">
        <Field label="Your name" htmlFor="name" required><Input {...box('name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'name' })} data-testid="sign-up-name" /></Field>
        <Field label="Phone number" htmlFor="phone" required hint="You sign in with this number."><Input {...box('phone', { required: true, type: 'tel', inputMode: 'tel', minLength: 10, maxLength: 20, autoComplete: 'tel', placeholder: '98765 43210' })} data-testid="sign-up-phone" /></Field>
        <Field label="Business name" htmlFor="business_name" required hint="Shown to your team and on the estimates you share."><Input {...box('business_name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'organization' })} data-testid="sign-up-business" /></Field>
        <Field label="Password" htmlFor="password" required hint="8 or more characters, with letters and numbers."><PasswordInput {...box('password', { required: true, minLength: 8, maxLength: 72, autoComplete: 'new-password' })} data-testid="sign-up-password" /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="sign-up">Continue</BusyButton>
      </form>
    </Frame>
  );
}

export function StartingTrial() {
  const [attempt, setAttempt] = useState(0);
  const [problem, setProblem] = useState('');
  const selected = chosenPlan() || 'growth';
  useEffect(() => {
    let live = true;
    startTrial().catch((error) => { if (live) setProblem(errorText(error)); });
    return () => { live = false; };
  }, [attempt]);
  return (
    <Frame title="Getting your account ready" badge={`${PLAN_NAMES[selected]} plan · free trial`} about="Starting your free trial. This should only take a moment.">
      {problem ? (
        <div className="space-y-4">
          <Notice tone="bad" role="alert">{problem}</Notice>
          <BusyButton onClick={() => { setProblem(''); setAttempt((n) => n + 1); }} data-testid="retry-trial">Try again</BusyButton>
        </div>
      ) : <p className="text-sm text-muted-foreground" role="status" data-testid="starting-trial">Preparing your company account…</p>}
    </Frame>
  );
}

export function TrialOver() {
  const { company, isOwner, signOut } = useSession();
  const { plan } = company;
  return (
    <Frame title="Your free trial has ended" foot={<button type="button" onClick={signOut} className={LINK}>Sign out</button>}>
      <div className="space-y-4" data-testid="trial-over">
        <Notice tone="wait" title={company.name}>The free trial of the {plan.name} plan ended on {dayOnly(plan.trial_ends_at)}. All your projects, payments and estimates are kept.</Notice>
        <p className="text-sm text-muted-foreground">{isOwner ? 'Contact Drawlead to continue with your plan.' : 'Ask your Business Owner to contact Drawlead to continue.'}</p>
      </div>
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
      <p className="mt-4 text-sm text-muted-foreground">Signed up with your phone number? Contact Drawlead and we will give you a new password.</p>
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
        <Field label="New password" htmlFor="password" hint="8 or more characters, with letters and numbers."><PasswordInput id="password" required minLength={8} maxLength={72} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" /></Field>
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
  const box = (name, autoComplete) => ({ id: name, required: true, maxLength: 72, autoComplete, value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }) });
  return (
    <form onSubmit={submit(save)} className="space-y-4">
      <Field label={first ? 'First password' : 'Current password'} htmlFor="current_password"><PasswordInput {...box('current_password', 'current-password')} /></Field>
      <Field label="New password" htmlFor="new_password" hint="8 or more characters, with letters and numbers."><PasswordInput {...box('new_password', 'new-password')} /></Field>
      <Field label="New password again" htmlFor="again" error={differs ? 'The two passwords are different' : ''}><PasswordInput {...box('again', 'new-password')} /></Field>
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
