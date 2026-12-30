/** Everything before work: sign in, sign up, choose a plan, trial ended, and a new password. */
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { CalendarClock, Check, ClipboardCheck, Sparkles, TrendingUp } from 'lucide-react';
import { Input } from '@/components/ui/input';
import { AuthBackdrop } from '@/components/AuthLayout';
import { AppMark } from '@/components/BrandMark';
import { useBranding } from '@/hooks/useBranding';
import { cn } from '@/lib/utils';
import { Field, Loading, Notice, PasswordInput } from './ui';
import { ROOT, SLUG, api, chosenPlan, dayOnly, errorText, forgetPlan, openCompany, rememberPlan, rupees, showError, startTrial, useAction, useLoad } from './lib';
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
  [ClipboardCheck, 'Pre-sale and Sale pipelines', 'Every enquiry from the first call to the onboarded project.'],
  [CalendarClock, 'Follow-ups and site visits', 'Each next step planned, with a time and an owner.'],
  [TrendingUp, 'Know what closes', 'Reports that show which sources and people win.'],
];

/** The plan in the address (?plan=growth, from the public site) is kept for the Plans page. */
function useKeepPlan() {
  const [params] = useSearchParams();
  const plan = params.get('plan');
  useEffect(() => { if (plan) rememberPlan(plan); }, [plan]);
}

/** The dark brand panel of the sign-in screens, the same look as the ERP's. */
function BrandPanel() {
  const branding = useBranding();
  return (
    <aside className="relative hidden overflow-hidden bg-ink-950 p-12 text-white lg:flex lg:flex-col lg:justify-between xl:p-16">
      <AuthBackdrop />
      <div className="relative flex items-center gap-3">
        <AppMark branding={branding} className="h-10 w-10 shrink-0" />
        <div className="leading-tight">
          <p className="text-lg font-bold tracking-tight">Drawlead Construction Sales</p>
          <p className="text-xs text-white/50">Powered by Drawlead</p>
        </div>
      </div>
      <div className="relative max-w-md">
        <p className="mb-5 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs font-medium text-brand-300">
          <span className="h-1.5 w-1.5 rounded-full bg-primary" /> Construction sales, end to end
        </p>
        <p className="text-4xl font-semibold leading-[1.1] tracking-tight xl:text-[44px]">
          Every enquiry, site visit and deal — <span className="text-brand-400">in one place.</span>
        </p>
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
  useEffect(() => { document.title = `${title} | Drawlead Construction Sales`; }, [title]);
  return (
    <div className="min-h-screen bg-background lg:grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      <BrandPanel />
      <main className="flex min-h-screen items-center justify-center px-5 py-10 sm:px-10">
        <div className="w-full max-w-[420px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><Mark /><span className="text-lg font-semibold">Drawlead Construction Sales</span></div>
          <p className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-primary-strong ring-1 ring-inset ring-brand-200/70 dark:bg-brand-950/40 dark:ring-brand-800/60">{badge || 'Construction Sales'}</p>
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
    <Frame
      title={name ? `Sign in to ${name}` : 'Sign in'}
      about="Use your phone number or email, and your password."
      foot={context.data?.signup_open && <>New here? <Link to="/signup" className={LINK}>Open a company account</Link></>}
    >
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
  // A full address: at /login/signup, "/login" would be the login page of the ERP.
  const back = <>Already have an account? <a href={`${ROOT}/login`} className={LINK}>Sign in</a></>;
  // The company is opened at once and its owner is signed in: next they choose a plan.
  const go = () => run(async () => { await api.post('/signup', form); await refresh(); });
  return (
    <Frame title="Open a company account" badge={plan ? `${plan} plan · free trial` : 'Free trial'} about="Free for 30 days. You become the Business Owner and can add your team." foot={back}>
      <form onSubmit={submit(go)} className="space-y-4">
        <Field label="Your name" htmlFor="name" required><Input {...box('name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'name' })} data-testid="sign-up-name" /></Field>
        <Field label="Phone number" htmlFor="phone" required hint="You sign in with this number."><Input {...box('phone', { required: true, type: 'tel', inputMode: 'tel', minLength: 10, maxLength: 20, autoComplete: 'tel', placeholder: '98765 43210' })} data-testid="sign-up-phone" /></Field>
        <Field label="Business name" htmlFor="business_name" required hint="Shown in your Pre-Sales and on your quotations."><Input {...box('business_name', { required: true, minLength: 2, maxLength: 100, autoComplete: 'organization' })} data-testid="sign-up-business" /></Field>
        <Field label="Password" htmlFor="password" required hint="8 or more characters, with letters and numbers."><PasswordInput {...box('password', { required: true, minLength: 8, maxLength: 72, autoComplete: 'new-password' })} data-testid="sign-up-password" /></Field>
        <BusyButton type="submit" size="lg" className="w-full" busy={busy} data-testid="sign-up">Continue</BusyButton>
      </form>
    </Frame>
  );
}

const PLAN_NAMES = { starter: 'Starter', growth: 'Growth', business: 'Business' };

export function StartingTrial() {
  const [attempt, setAttempt] = useState(0);
  const [problem, setProblem] = useState('');
  const selectedPlan = chosenPlan() || 'growth';

  useEffect(() => {
    let live = true;
    startTrial().catch((error) => {
      if (live) setProblem(errorText(error));
    });
    return () => { live = false; };
  }, [attempt]);

  return (
    <Frame
      title="Getting your account ready"
      badge={`${PLAN_NAMES[selectedPlan]} plan · free trial`}
      about="Starting your free trial. This should only take a moment."
    >
      {problem ? (
        <div className="space-y-4">
          <Notice tone="bad" role="alert">{problem}</Notice>
          <BusyButton onClick={() => { setProblem(''); setAttempt((n) => n + 1); }} data-testid="retry-trial">
            Try again
          </BusyButton>
        </div>
      ) : (
        <p className="text-sm text-muted-foreground" role="status" data-testid="starting-trial">
          Preparing your company account…
        </p>
      )}
    </Frame>
  );
}

const FEATURES = ['Leads, scoring and follow-ups', 'Site visits and requirements', 'BOQ and estimates', 'Proposals and quotations as PDF', 'Reports and audit log'];

/** After sign-up: the three plans, each with a 30-day free trial. */
export function Plans() {
  const { company, user, signOut } = useSession();
  const plans = useLoad('/plans');
  const [picking, setPicking] = useState('');
  const wanted = chosenPlan();
  useEffect(() => { document.title = 'Choose a plan | Drawlead Construction Sales'; }, []);
  const pick = async (key) => {
    setPicking(key);
    try {
      const { data } = await api.post('/plan', { plan: key });
      forgetPlan();
      openCompany(data.slug); // the company's own address, where its Pre-Sales opens
    } catch (error) {
      showError(error);
      setPicking('');
    }
  };
  const days = plans.data?.trial_days || 30;
  return (
    <div className="presale-frame min-h-screen px-4 py-8 sm:px-8 lg:py-14">
      <div className="mx-auto max-w-5xl">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3"><Mark /><span className="text-lg font-semibold">Drawlead Construction Sales</span></div>
          <button type="button" onClick={signOut} className={LINK}>Sign out</button>
        </div>
        <div className="mt-10 max-w-2xl">
          <p className="text-sm font-medium text-muted-foreground">Welcome, {user.name.split(' ')[0]}</p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight sm:text-3xl" data-testid="plans-title">Choose a plan for {company.name}</h1>
          <p className="mt-2 text-muted-foreground">Every plan has all the screens. Try it free for {days} days; no payment now.</p>
        </div>
        {plans.error && <Notice tone="bad" className="mt-6">{errorText(plans.error)}</Notice>}
        {!plans.data && !plans.error && <div className="mt-10"><Loading /></div>}
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          {(plans.data?.plans || []).map((plan) => (
            <section key={plan.key} className={cn('relative flex flex-col rounded-2xl border bg-card p-6 shadow-sm', plan.key === wanted ? 'border-primary ring-2 ring-primary' : 'border-border')} data-testid={`plan-${plan.key}`}>
              {plan.key === wanted && <span className="absolute -top-3 left-6 inline-flex items-center gap-1 rounded-full bg-primary px-2.5 py-0.5 text-xs font-semibold text-primary-foreground" data-testid="plan-chosen"><Sparkles className="h-3 w-3" /> Your choice</span>}
              <h2 className="text-lg font-semibold">{plan.name}</h2>
              <p className="mt-3"><span className="text-3xl font-semibold tracking-tight">{rupees(plan.price)}</span><span className="text-sm text-muted-foreground"> / month</span></p>
              <p className="mt-1 text-sm font-medium">{plan.users ? `Up to ${plan.users} logins` : 'Unlimited logins'}</p>
              <p className="mt-3 text-sm text-muted-foreground">{plan.about}</p>
              <ul className="mt-5 flex-1 space-y-2 text-sm">
                {FEATURES.map((f) => <li key={f} className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-primary-strong" aria-hidden="true" />{f}</li>)}
              </ul>
              <BusyButton size="lg" variant={!wanted || plan.key === wanted ? 'default' : 'outline'} className="mt-6 w-full" busy={picking === plan.key} disabled={!!picking} onClick={() => pick(plan.key)} data-testid={`try-${plan.key}`}>
                Try {days} days free
              </BusyButton>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}

/** The trial has ended: the data is kept, but work waits until Drawlead opens the plan. */
export function TrialOver() {
  const { company, isOwner, signOut } = useSession();
  const { plan } = company;
  return (
    <Frame title="Your free trial has ended" foot={<button type="button" onClick={signOut} className={LINK}>Sign out</button>}>
      <div className="space-y-4" data-testid="trial-over">
        <Notice tone="wait" title={company.name}>
          The free trial of the {plan.name} plan ended on {dayOnly(plan.trial_ends_at)}. All your leads, estimates and quotations are kept.
        </Notice>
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
