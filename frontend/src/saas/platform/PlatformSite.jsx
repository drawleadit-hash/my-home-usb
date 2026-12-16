import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, Navigate, Route, Routes, useNavigate, useSearchParams } from 'react-router-dom';
import { Banknote, CalendarCheck, Check, CheckCircle2, Loader2, MailCheck, Plane } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { BrandMark } from '@/components/BrandMark';
import { AuthLayout } from '@/components/AuthLayout';
import { cn } from '@/lib/utils';
import { api, errorText, plural, rupees, useLoad } from '../lib';
import { useSession } from '../session';
import { Field, Loading } from '../ui';
import { PasswordBox } from '../SignIn';
import { passwordProblem } from '../Account';

const Admin = lazy(() => import('./Admin'));

function TopBar() {
  return (
    <header className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-5 sm:px-8">
      <Link to="/" className="flex items-center gap-2.5"><BrandMark className="h-9 w-9" /><span className="text-lg font-bold tracking-tight">Drawlead HR</span></Link>
      <nav className="flex items-center gap-2"><Button variant="ghost" asChild><Link to="/find-company">Sign in</Link></Button><Button asChild><Link to="/signup">Start free</Link></Button></nav>
    </header>
  );
}

const PARTS = [
  { icon: CalendarCheck, title: 'Attendance', points: ['Check in from a phone, with or without location', 'Reads your eSSL fingerprint machine', 'Day and night shifts', 'Late marks and half days worked out for you'] },
  { icon: Plane, title: 'Leave', points: ['Employees ask on their phone', 'The manager approves in one click', 'Balances and carry-forward are counted for you', 'Your own holidays and weekly offs'] },
  { icon: Banknote, title: 'Salary', points: ['PF, ESI and professional tax worked out', 'Upload files for EPFO, ESIC and your bank', 'Every employee sees their own payslip', 'You check everything before you approve'] },
];

const SAMPLE = [['Basic', 18000], ['HRA', 9000], ['Other', 5000]];
const CUTS = [['PF', 1800], ['Professional tax', 208]];

/** A small picture of the result: one payslip. */
function SamplePayslip() {
  const line = ([name, amount]) => <div key={name} className="flex justify-between py-1.5"><span className="text-muted-foreground">{name}</span><span className="tabular-nums">{rupees(amount)}</span></div>;
  const total = (rows) => rows.reduce((sum, [, amount]) => sum + amount, 0);
  return (
    <div className="hidden rounded-2xl border border-border bg-card p-7 text-sm shadow-xl lg:block" aria-hidden="true">
      <div className="flex items-baseline justify-between"><span className="text-base font-semibold">Priya S</span><span className="text-muted-foreground">Payslip, November</span></div>
      <p className="mt-0.5 text-muted-foreground">30 paid days</p>
      <div className="mt-5 border-t border-border pt-3">{SAMPLE.map(line)}</div>
      <div className="mt-2 border-t border-border pt-3">{CUTS.map(line)}</div>
      <div className="mt-3 flex items-baseline justify-between border-t border-border pt-4"><span className="font-medium">To the bank</span><span className="text-2xl font-semibold tabular-nums tracking-tight">{rupees(total(SAMPLE) - total(CUTS))}</span></div>
    </div>
  );
}

function Landing() {
  const state = useLoad('/platform/plans');
  const hr = state.data?.products.find((p) => p.key === 'hr' && p.available);
  return (
    <div className="min-h-screen bg-background">
      <TopBar />
      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pb-16 pt-14 sm:px-8 sm:pt-20 lg:grid-cols-[1.5fr_1fr]">
          <div>
          <h1 className="max-w-[15ch] text-4xl font-semibold leading-[1.08] tracking-tight sm:text-6xl">Pay your people right, every month.</h1>
          <p className="mt-5 max-w-[52ch] text-lg text-muted-foreground">Attendance, leave and salary for companies in India. Your employees check in from their phone, and the payslip is ready at the end of the month.</p>
          <div className="mt-8 flex flex-wrap items-center gap-4"><Button size="lg" asChild><Link to="/signup" data-testid="start-free">Start free for {state.data?.trial_days || 30} days</Link></Button><span className="text-sm text-muted-foreground">No card needed.</span></div>
          </div>
          <SamplePayslip />
        </section>
        <section className="border-y border-border bg-canvas">
          <div className="mx-auto grid max-w-6xl gap-10 px-5 py-16 sm:px-8 md:grid-cols-3">
            {PARTS.map(({ icon: Icon, title, points }) => (
              <div key={title}>
                <Icon className="h-6 w-6 text-primary" />
                <h2 className="mt-3 text-xl font-semibold tracking-tight">{title}</h2>
                <ul className="mt-3 space-y-2 text-sm text-muted-foreground">{points.map((p) => <li key={p} className="flex gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" />{p}</li>)}</ul>
              </div>
            ))}
          </div>
        </section>
        {hr && (
          <section className="mx-auto max-w-6xl px-5 py-16 sm:px-8">
            <div className="grid items-center gap-8 rounded-2xl bg-ink-950 p-8 text-white sm:p-12 md:grid-cols-2">
              <div>
                <h2 className="text-3xl font-semibold tracking-tight">One simple price</h2>
                <p className="mt-3 max-w-[45ch] text-white/70">Everything is included. Pay for a year and you pay only {hr.plan.yearly_pay_months} months.</p>
              </div>
              <div className="md:text-right">
                <p className="text-5xl font-semibold tabular-nums tracking-tight" data-testid="price">{rupees(hr.plan.base_price)}<span className="text-lg font-normal text-white/60"> a month</span></p>
                <p className="mt-2 text-white/70">Up to {plural(hr.plan.included_employees, 'employee')}. Then {rupees(hr.plan.extra_employee_price)} for each extra employee. Plus {state.data.gst_percent}% GST.</p>
                <Button size="lg" className="mt-6" asChild><Link to="/signup">Start free</Link></Button>
              </div>
            </div>
          </section>
        )}
      </main>
      <footer className="border-t border-border px-5 py-8 text-center text-sm text-muted-foreground">© {new Date().getFullYear()} Drawlead</footer>
    </div>
  );
}

const toSlug = (name) => name.toLowerCase().replace(/&/g, ' and ').replace(/\b(pvt|private|ltd|limited|llp|the)\b/g, ' ').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30).replace(/-+$/, '');

/** The company's own address, checked while typing. */
function AddressBox({ value, onChange, onState }) {
  const { site } = useSession();
  const [check, setCheck] = useState(null);
  useEffect(() => {
    setCheck(null);
    onState(false);
    if (!value) return undefined;
    let live = true;
    const timer = setTimeout(async () => {
      try {
        const { data } = await api.get('/platform/address-check', { params: { slug: value } });
        if (live) { setCheck(data); onState(data.ok); }
      } catch (error) {
        if (live) setCheck({ ok: false, problem: errorText(error) });
      }
    }, 350);
    return () => { live = false; clearTimeout(timer); };
  }, [value, onState]);
  return (
    <Field label="Your address on the internet" htmlFor="slug" required error={check && !check.ok ? check.problem : ''} hint={check?.ok ? 'This address is free.' : 'You and your employees sign in here.'}>
      <div className={cn('flex h-11 items-center rounded-lg border bg-background focus-within:border-primary focus-within:ring-4 focus-within:ring-ring/15', check && !check.ok ? 'border-destructive' : 'border-input')}>
        <input id="slug" value={value} onChange={(e) => onChange(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ''))} maxLength={30} className="h-full min-w-0 flex-1 rounded-l-lg bg-transparent pl-3 text-sm focus:outline-none" required data-testid="slug" />
        <span className="shrink-0 pr-3 text-sm text-muted-foreground">.{site.base_domain}</span>
      </div>
    </Field>
  );
}

function SignUp() {
  const [form, setForm] = useState({ company_name: '', slug: '', owner_name: '', email: '', phone: '', password: '' });
  const [ownSlug, setOwnSlug] = useState(false);
  const [slugOk, setSlugOk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [sent, setSent] = useState(false);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    const weak = passwordProblem(form.password);
    if (weak) { setProblem(weak); return; }
    setBusy(true);
    setProblem('');
    try {
      await api.post('/platform/signup', form);
      setSent(true);
      window.scrollTo(0, 0);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setBusy(false);
    }
  };

  if (sent) {
    return (
      <AuthLayout>
        <div data-testid="check-email">
          <MailCheck className="h-10 w-10 text-primary" />
          <h1 className="mt-4 text-[28px] font-semibold tracking-tight">Check your email</h1>
          <p className="mt-2 text-sm text-muted-foreground">We sent a link to <b className="text-foreground">{form.email}</b>. Press it to open your company. The link works for 24 hours.</p>
          <p className="mt-4 text-sm text-muted-foreground">Nothing there? Look in the spam folder, or <button type="button" className="text-primary-strong hover:underline" onClick={() => setSent(false)}>check the address and send again</button>.</p>
        </div>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout>
      <h1 className="text-[28px] font-semibold tracking-tight">Start your free trial</h1>
      <p className="mt-2 text-sm text-muted-foreground">30 days, no card needed. Already have a company here? <Link to="/find-company" className="text-primary-strong hover:underline">Sign in</Link></p>
      <form onSubmit={submit} className="mt-7 space-y-4">
        <Field label="Company name" htmlFor="company" required><Input id="company" className="h-11" required minLength={2} maxLength={80} value={form.company_name} onChange={(e) => setForm((f) => ({ ...f, company_name: e.target.value, slug: ownSlug ? f.slug : toSlug(e.target.value) }))} data-testid="company-name" /></Field>
        <AddressBox value={form.slug} onChange={(slug) => { setOwnSlug(!!slug); setForm((f) => ({ ...f, slug })); }} onState={setSlugOk} />
        <Field label="Your name" htmlFor="owner" required><Input id="owner" className="h-11" autoComplete="name" required minLength={2} maxLength={80} value={form.owner_name} onChange={set('owner_name')} data-testid="owner-name" /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Email" htmlFor="email" required><Input id="email" type="email" className="h-11" autoComplete="email" required value={form.email} onChange={set('email')} data-testid="email" /></Field>
          <Field label="Phone" htmlFor="phone"><Input id="phone" type="tel" className="h-11" autoComplete="tel" maxLength={20} value={form.phone} onChange={set('phone')} /></Field>
        </div>
        <Field label="Password" htmlFor="password" required hint="8 or more characters with letters and numbers."><PasswordBox id="password" autoComplete="new-password" required value={form.password} onChange={(password) => setForm((f) => ({ ...f, password }))} data-testid="password" /></Field>
        {problem && <p className="text-sm text-destructive" role="alert" data-testid="sign-up-problem">{problem}</p>}
        <Button type="submit" size="lg" className="w-full" disabled={busy || !slugOk} data-testid="sign-up">{busy && <Loader2 className="animate-spin" />} Start free</Button>
      </form>
    </AuthLayout>
  );
}

function Verify() {
  const [params] = useSearchParams();
  const token = params.get('token') || '';
  const [state, setState] = useState({ step: 'ready', problem: '', done: null });
  const [slug, setSlug] = useState('');
  const [slugOk, setSlugOk] = useState(false);

  const open = async (other) => {
    setState((s) => ({ ...s, step: 'working', problem: '' }));
    try {
      const { data } = await api.post('/platform/signup/verify', { token, ...(other && { slug: other }) });
      setState({ step: 'done', problem: '', done: data });
      window.location.assign(`${data.company_url}/login?email=${encodeURIComponent(data.email)}`);
    } catch (error) {
      const taken = error.response?.data?.detail?.code === 'address_taken';
      setState({ step: taken ? 'taken' : 'failed', problem: errorText(error), done: null });
    }
  };

  // A button, not automatic: some email programs open every link to check it.
  return (
    <AuthLayout>
      {state.step === 'done' ? (
        <div data-testid="account-ready">
          <CheckCircle2 className="h-10 w-10 text-primary" />
          <h1 className="mt-4 text-[28px] font-semibold tracking-tight">Your company is ready</h1>
          <p className="mt-2 text-sm text-muted-foreground">Your address is</p>
          <p className="mt-1 break-all font-semibold">{state.done.company_url}</p>
          <Button size="lg" className="mt-6 w-full" asChild><a href={`${state.done.company_url}/login?email=${encodeURIComponent(state.done.email)}`}>Sign in</a></Button>
        </div>
      ) : (
        <div>
          <h1 className="text-[28px] font-semibold tracking-tight">{state.step === 'taken' ? 'Choose another address' : 'Open your company'}</h1>
          <p className="mt-2 text-sm text-muted-foreground">{!token ? 'This link is not complete. Please use the button in the email.' : state.step === 'taken' ? 'Someone took this address a moment ago.' : 'Your email is confirmed. Press the button to make your company.'}</p>
          <div className="mt-6 space-y-4">
            {state.step === 'taken' && <AddressBox value={slug} onChange={setSlug} onState={setSlugOk} />}
            {state.problem && state.step === 'failed' && <p className="text-sm text-destructive" role="alert" data-testid="verify-problem">{state.problem}</p>}
            {token && <Button size="lg" className="w-full" disabled={state.step === 'working' || (state.step === 'taken' && !slugOk)} onClick={() => open(state.step === 'taken' ? slug : '')} data-testid="open-company">{state.step === 'working' && <Loader2 className="animate-spin" />} {state.step === 'working' ? 'Making your company…' : 'Open my company'}</Button>}
            {state.step === 'failed' && <p className="text-sm"><Link to="/signup" className="text-primary-strong hover:underline">Sign up again</Link></p>}
          </div>
        </div>
      )}
    </AuthLayout>
  );
}

function FindCompany() {
  const { site } = useSession();
  const navigate = useNavigate();
  const [slug, setSlug] = useState('');
  const [email, setEmail] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [problem, setProblem] = useState('');

  const go = async (e) => {
    e.preventDefault();
    setProblem('');
    setBusy(true);
    try {
      // "ok" means free, so nobody has this address.
      const { data } = await api.get('/platform/address-check', { params: { slug } });
      if (data.ok) setProblem('No company has this address. Check the spelling.');
      else if (data.problem !== 'This address is already used.') setProblem(data.problem);
      else window.location.assign(`${window.location.protocol}//${slug}.${window.location.host}/login`);
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  const ask = async (e) => {
    e.preventDefault();
    try {
      await api.post('/platform/find-company', { email });
      setMessage(`If ${email} has a company here, the address is on its way to you.`);
    } catch (error) {
      setMessage(errorText(error));
    }
  };

  return (
    <AuthLayout>
      <h1 className="text-[28px] font-semibold tracking-tight">Sign in to your company</h1>
      <p className="mt-2 text-sm text-muted-foreground">Every company has its own address.</p>
      <form onSubmit={go} className="mt-6 space-y-4">
        <Field label="Your company's address" htmlFor="slug" error={problem}>
          <div className="flex h-11 items-center rounded-lg border border-input bg-background focus-within:border-primary focus-within:ring-4 focus-within:ring-ring/15">
            <input id="slug" value={slug} onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ''))} required maxLength={30} className="h-full min-w-0 flex-1 rounded-l-lg bg-transparent pl-3 text-sm focus:outline-none" data-testid="find-slug" />
            <span className="shrink-0 pr-3 text-sm text-muted-foreground">.{site.base_domain}</span>
          </div>
        </Field>
        <Button type="submit" size="lg" className="w-full" disabled={busy || !slug} data-testid="find-go">Continue</Button>
      </form>
      <form onSubmit={ask} className="mt-10 space-y-3 border-t border-border pt-6">
        <Field label="Owner and forgot the address?" htmlFor="find-email" hint="Employees: please ask your HR.">
          <div className="flex gap-2"><Input id="find-email" type="email" required placeholder="Your email" className="h-11" value={email} onChange={(e) => setEmail(e.target.value)} /><Button type="submit" variant="outline" className="h-11">Email it</Button></div>
        </Field>
        {message && <p className="text-sm" role="status">{message}</p>}
      </form>
      <p className="mt-8 text-sm text-muted-foreground">New here? <button type="button" className="text-primary-strong hover:underline" onClick={() => navigate('/signup')}>Start a free trial</button></p>
    </AuthLayout>
  );
}

export default function PlatformSite() {
  useEffect(() => { document.title = 'Drawlead HR'; }, []);
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/signup" element={<SignUp />} />
        <Route path="/verify" element={<Verify />} />
        <Route path="/find-company" element={<FindCompany />} />
        <Route path="/login" element={<Navigate to="/find-company" replace />} />
        <Route path="/admin" element={<Admin />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );
}
