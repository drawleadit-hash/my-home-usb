/**
 * SaaS Super Admin at /saas-admin: Drawlead's view of its SaaS products and the companies
 * that signed up for them. It has its own login (API /api/saas-admin) and is separate from
 * the ERP's Super Admin, which stays as it is. src/index.js opens it for /saas-admin.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useParams } from 'react-router-dom';
import axios from 'axios';
import {
  ArrowRight, Boxes, BriefcaseBusiness, ClipboardList, ExternalLink, KeyRound, LayoutDashboard, LogOut, Menu, Power, Users,
} from 'lucide-react';
import { Toaster } from '@/components/ui/sonner';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { cn } from '@/lib/utils';
import { Confirm, Empty, Field, Loading, Modal, Notice, Panel, Pill, Segments, Table } from '@/presale/ui';
import { BusyButton, Facts, SearchBox } from '@/presale/kit';
import '@/presale/presale.css';

window.posthog?.set_config?.({ autocapture: false, disable_session_recording: true, capture_pageleave: false });

const server = process.env.NODE_ENV === 'production' ? '' : process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${server}/api/saas-admin`, withCredentials: true });

function errorText(error) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return 'Check the values you entered.';
  return error?.response ? 'Something went wrong. Please try again.' : 'Cannot reach the server. Check your internet.';
}

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const day = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' });
const dateText = (moment) => (moment ? day.format(new Date(moment)) : '');
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function useLoad(url, params) {
  const [state, setState] = useState({ data: null, error: null });
  const query = JSON.stringify(params || {});
  const load = useCallback(async () => {
    try {
      const { data } = await api.get(url, { params: JSON.parse(query) });
      setState({ data, error: null });
    } catch (error) {
      setState((s) => ({ data: s.data, error }));
    }
  }, [url, query]);
  useEffect(() => { load(); }, [load]);
  return { ...state, reload: load };
}

// ==================== Who is signed in ====================

const Session = createContext(null);
const useSession = () => useContext(Session);

function SessionProvider({ children }) {
  const [state, setState] = useState({ status: 'loading' });
  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get('/auth/me');
      setState({ status: 'in', admin: data });
    } catch (error) {
      setState({ status: error.response?.status === 401 ? 'out' : 'offline' });
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    const id = api.interceptors.response.use((r) => r, (error) => {
      if (error.response?.status === 401 && !error.config.url.startsWith('/auth/')) setState({ status: 'out' });
      return Promise.reject(error);
    });
    return () => api.interceptors.response.eject(id);
  }, []);
  const signOut = useCallback(async () => {
    try { await api.post('/auth/logout'); } finally { setState({ status: 'out' }); }
  }, []);
  const value = useMemo(() => ({ ...state, refresh, signOut }), [state, refresh, signOut]);
  return <Session.Provider value={value}>{children}</Session.Provider>;
}

function SignIn() {
  const { refresh } = useSession();
  const [form, setForm] = useState({ email: '', password: '' });
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { document.title = 'Sign in | SaaS Super Admin'; }, []);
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

// ==================== The products, shared by the menu and the pages ====================

const Catalog = createContext(null);
const useCatalog = () => useContext(Catalog);
const ICONS = { 'pre-sale': ClipboardList, sale: BriefcaseBusiness, hr: Users };

function CatalogProvider({ children }) {
  const products = useLoad('/products');
  return <Catalog.Provider value={products}>{children}</Catalog.Provider>;
}

// ==================== Frame: the menu on the left, the page on the right ====================

const LINE = 'flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary';

function MenuLink({ to, label, icon: Icon, end, onGo, badge }) {
  return (
    <NavLink
      to={to}
      end={end}
      onClick={onGo}
      data-testid={`menu-${label.toLowerCase().replace(/\W+/g, '-')}`}
      className={({ isActive }) => cn(
        LINE,
        isActive ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground' : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong',
      )}
    >
      <Icon className="h-[18px] w-[18px] shrink-0" /><span className="flex-1 truncate">{label}</span>
      {badge && <span className="rounded-full border border-current px-1.5 text-[10px] font-medium opacity-70">{badge}</span>}
    </NavLink>
  );
}

function SideMenu({ onGo }) {
  const { signOut } = useSession();
  const products = useCatalog();
  return (
    <div className="presale-menu flex h-full flex-col bg-sidebar">
      <Link to="/" onClick={onGo} className="flex items-center gap-3 px-5 py-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sidebar-accent text-sidebar-accent-foreground"><Boxes className="h-5 w-5" /></span>
        <span className="min-w-0 leading-tight">
          <span className="block text-[15px] font-semibold text-sidebar-strong">SaaS Super Admin</span>
          <span className="block text-xs text-sidebar-muted">Drawlead</span>
        </span>
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Menu" data-testid="side-menu">
        <div className="space-y-0.5">
          <MenuLink to="/" end label="Dashboard" icon={LayoutDashboard} onGo={onGo} />
        </div>
        <div className="space-y-0.5">
          <p className="px-3 pb-1 text-xs font-medium text-sidebar-muted">SaaS products</p>
          {(products.data || []).map((p) => (
            <MenuLink key={p.key} to={`/products/${p.key}`} label={p.name} icon={ICONS[p.key] || Boxes} onGo={onGo} badge={p.live ? null : 'Soon'} />
          ))}
        </div>
      </nav>
      <div className="border-t border-sidebar-border p-3">
        <button type="button" onClick={signOut} data-testid="sign-out" className={cn(LINE, 'w-full font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong')}>
          <LogOut className="h-[18px] w-[18px]" /> Sign out
        </button>
      </div>
    </div>
  );
}

function Frame({ children }) {
  const { admin } = useSession();
  const [open, setOpen] = useState(false);
  return (
    <div className="presale-frame min-h-screen lg:pl-[17rem]">
      <a href="#page" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground">Skip the menu</a>
      <aside className="fixed inset-y-4 left-4 z-30 hidden w-60 overflow-hidden rounded-3xl border border-border shadow-md lg:block"><SideMenu /></aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="left" className="presale-menu w-72 border-sidebar-border bg-sidebar p-0 text-sidebar-foreground sm:max-w-72">
          <SheetTitle className="sr-only">Menu</SheetTitle>
          <SheetDescription className="sr-only">Pages you can open</SheetDescription>
          <SideMenu onGo={() => setOpen(false)} />
        </SheetContent>
      </Sheet>
      <header className="mx-auto flex h-16 max-w-7xl items-center gap-2 px-3 sm:px-6 lg:px-8">
        <Button variant="ghost" size="icon" onClick={() => setOpen(true)} className="lg:hidden" aria-label="Open the menu" data-testid="open-menu"><Menu /></Button>
        <span className="text-sm font-semibold lg:hidden">SaaS Super Admin</span>
        <span className="ml-auto truncate text-sm text-muted-foreground">{admin.name}</span>
      </header>
      <main id="page" tabIndex={-1} className="mx-auto max-w-7xl px-4 pb-10 outline-none sm:px-6 lg:px-8">{children}</main>
    </div>
  );
}

// ==================== Dashboard ====================

const STATES = {
  choose: ['Choosing a plan', 'info'], trial: ['On trial', 'wait'], trial_over: ['Trial ended', 'bad'],
  paid: ['Paid', 'good'], none: ['No plan (opened by hand)', 'quiet'], off: ['Switched off', 'quiet'],
};

function Tiles({ items, className }) {
  return (
    <dl className={cn('grid grid-cols-2 gap-3 sm:grid-cols-3', className)}>
      {items.map(([label, n]) => (
        <div key={label} className="rounded-xl bg-muted/50 px-3 py-2.5">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="text-xl font-semibold">{n}</dd>
        </div>
      ))}
    </dl>
  );
}

const countTiles = (c) => [['Companies', c.companies], ['On trial', c.trial], ['Paid', c.paid],
  ['Choosing a plan', c.choose], ['Trial ended', c.trial_over], ['Switched off', c.off]];

function Dashboard() {
  const products = useCatalog();
  const activity = useLoad('/audit');
  useEffect(() => { document.title = 'Dashboard | SaaS Super Admin'; }, []);
  const list = products.data || [];
  const live = list.filter((p) => p.live);
  const sum = (key) => live.reduce((n, p) => n + (p.counts?.[key] || 0), 0);
  return (
    <Frame>
      <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
      <p className="mt-1 text-sm text-muted-foreground">Every SaaS product, and the companies that signed up for them.</p>
      {products.error && <Notice tone="bad" className="mt-4">{errorText(products.error)}</Notice>}
      {!products.data && !products.error && <Loading />}
      {products.data && (
        <>
          <dl className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-5">
            {[['Products live', `${live.length} of ${list.length}`], ['Companies', sum('companies')], ['On trial', sum('trial')],
              ['Paid', sum('paid')], ['Trial ended', sum('trial_over')]].map(([label, n]) => (
              <div key={label} className="rounded-2xl border border-border bg-card px-4 py-3 shadow-sm">
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="mt-1 text-2xl font-semibold">{n}</dd>
              </div>
            ))}
          </dl>
          <h2 className="mt-8 text-lg font-semibold tracking-tight">SaaS products</h2>
          <div className="mt-3 grid gap-4 lg:grid-cols-3">
            {list.map((p) => {
              const Icon = ICONS[p.key] || Boxes;
              return (
                <section key={p.key} className="flex flex-col rounded-2xl border border-border bg-card p-5 shadow-sm" data-testid={`product-${p.key}`}>
                  <div className="flex items-start justify-between gap-3">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-muted"><Icon className="h-5 w-5" /></span>
                    {p.live ? <Pill tone="good">Live</Pill> : <Pill tone="quiet">Not open yet</Pill>}
                  </div>
                  <h3 className="mt-3 text-lg font-semibold">{p.name}</h3>
                  <p className="mt-1 flex-1 text-sm text-muted-foreground">{p.about}</p>
                  <p className="mt-4 text-sm">
                    {p.live ? <><b>{p.counts.companies}</b> companies · <b>{p.counts.trial}</b> on trial · <b>{p.counts.paid}</b> paid</>
                      : <span className="text-muted-foreground">No companies yet</span>}
                  </p>
                  <Button asChild variant={p.live ? 'default' : 'outline'} className="mt-4 self-start">
                    <Link to={`/products/${p.key}`}>Open {p.name}<ArrowRight /></Link>
                  </Button>
                </section>
              );
            })}
          </div>
        </>
      )}
      <Panel title="Recent changes" className="mt-8" flush>
        {activity.data?.length ? (
          <ul className="divide-y divide-border">
            {activity.data.slice(0, 20).map((a) => (
              <li key={a.audit_id} className="flex flex-col gap-0.5 px-5 py-3 text-sm sm:flex-row sm:justify-between">
                <span>{a.text}</span>
                <span className="text-xs text-muted-foreground">{a.admin_name} · {dateText(a.at)}</span>
              </li>
            ))}
          </ul>
        ) : <p className="px-5 py-4 text-sm text-muted-foreground">Nothing changed yet.</p>}
      </Panel>
    </Frame>
  );
}

// ==================== One product: how companies sign up, and who did ====================

function Steps({ product }) {
  return (
    <Panel
      title={`How companies create ${product.name} accounts`}
      about={product.live ? 'What an owner does on the sign-up page, and what happens next.' : 'The plan for when it opens.'}
      className="mt-6"
      data-testid="signup-steps"
    >
      <ol className="space-y-3">
        {product.steps.map((step, i) => (
          <li key={step} className="flex gap-3 text-sm">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{i + 1}</span>
            <span className="pt-0.5">{step}</span>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function Product() {
  const { key } = useParams();
  const products = useCatalog();
  const product = products.data?.find((p) => p.key === key);
  useEffect(() => { document.title = `${product?.name || 'Product'} | SaaS Super Admin`; }, [product?.name]);
  if (products.error) return <Frame><Notice tone="bad">{errorText(products.error)}</Notice></Frame>;
  if (!products.data) return <Frame><Loading /></Frame>;
  if (!product) return <Navigate to="/" replace />;
  const Icon = ICONS[product.key] || Boxes;
  return (
    <Frame>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-3">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-card shadow-sm"><Icon className="h-5 w-5" /></span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight">{product.name}</h1>
              {product.live ? <Pill tone="good">Live</Pill> : <Pill tone="quiet">Not open yet</Pill>}
            </div>
            <p className="mt-1 max-w-[70ch] text-sm text-muted-foreground">{product.about}</p>
          </div>
        </div>
        {product.signup && <Button asChild variant="outline"><a href={product.signup} target="_blank" rel="noreferrer">Sign-up page<ExternalLink /></a></Button>}
      </div>
      {product.live ? (
        <>
          <Tiles className="mt-6" items={countTiles(product.counts)} />
          <p className="mt-3 text-sm text-muted-foreground">
            Plans: {product.plans.map((plan) => `${plan.name} ${money.format(plan.price)}/month`).join(' · ')} · {product.trial_days}-day free trial
          </p>
        </>
      ) : (
        <Notice tone="info" className="mt-6" title={`${product.name} is not open yet`}>
          No company can sign up for {product.name} today, so there are no accounts to show. When it opens, every company that signs up appears here, like in Pre-Sales.
        </Notice>
      )}
      <Steps product={product} />
      {product.key === 'pre-sale' ? <Companies /> : (
        <Panel title={`${product.name} companies`} className="mt-6" flush>
          <Empty title={`No ${product.name} accounts yet`}>Companies appear here once they sign up.</Empty>
        </Panel>
      )}
    </Frame>
  );
}

// ==================== Pre-Sales companies ====================

function PlanCell({ row }) {
  const [label, tone] = STATES[row.state];
  return (
    <div className="space-y-1">
      <div className="font-medium">{row.plan.name || '–'}</div>
      <Pill tone={tone}>{label}</Pill>
      {row.state === 'trial' && <div className="text-xs text-muted-foreground">{plural(row.plan.days_left, 'day')} left</div>}
    </div>
  );
}

function Companies() {
  const [search, setSearch] = useState('');
  const [state, setState] = useState('all');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null);
  const products = useCatalog();
  useEffect(() => { const t = setTimeout(() => setQuery(search), 300); return () => clearTimeout(t); }, [search]);
  const list = useLoad('/products/pre-sale/companies', { search: query, ...(state !== 'all' && { state }) });
  const rows = list.data?.rows || [];
  return (
    <section className="mt-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Pre-Sales companies</h2>
          <p className="mt-1 text-sm text-muted-foreground">Who signed up, their plan, and how much of the trial is left.</p>
        </div>
        <SearchBox value={search} onChange={setSearch} placeholder="Business, owner or phone" />
      </div>
      <Segments
        className="mt-4"
        value={state}
        onChange={setState}
        items={[['all', 'All'], ['trial', 'On trial'], ['choose', 'Choosing'], ['trial_over', 'Trial ended'], ['paid', 'Paid'], ['none', 'No plan'], ['off', 'Off']]}
      />
      <Panel className="mt-4" flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data && !list.error ? <Loading /> : !rows.length ? <Empty title="No companies">No company matches.</Empty> : (
          <Table>
            <thead><tr><th>Business</th><th>Owner</th><th>Plan</th><th>Logins</th><th>Leads</th><th>Signed up</th><th>Last sign-in</th><th><span className="sr-only">Manage</span></th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.company_id} data-testid="company-row">
                  <td>
                    <div className="font-medium">{r.name}</div>
                    <a href={r.address} target="_blank" rel="noreferrer" className="text-xs text-muted-foreground underline-offset-4 hover:underline">{r.address}</a>
                  </td>
                  <td><div>{r.owner.name || '–'}</div><div className="text-xs text-muted-foreground">{r.owner.phone || r.owner.email}</div></td>
                  <td><PlanCell row={r} /></td>
                  <td>{r.logins}{r.plan.users ? ` / ${r.plan.users}` : ''}</td>
                  <td>{r.leads ?? '–'}</td>
                  <td className="whitespace-nowrap">{dateText(r.created_at)}</td>
                  <td className="whitespace-nowrap">{dateText(r.last_login_at) || '–'}</td>
                  <td><Button size="sm" variant="outline" onClick={() => setOpen(r)} data-testid="manage-company">Manage</Button></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
      {open && <Manage row={open} plans={list.data.plans} onClose={() => setOpen(null)} onSaved={(r) => { setOpen(r); list.reload(); products.reload(); }} />}
    </section>
  );
}

function Manage({ row, plans, onClose, onSaved }) {
  const [busy, setBusy] = useState('');
  const [days, setDays] = useState(15);
  const [ends, setEnds] = useState('');
  const [ask, setAsk] = useState('');
  const [password, setPassword] = useState(null);
  const url = `/products/pre-sale/companies/${row.company_id}`;
  const save = async (change, label) => {
    setBusy(label);
    try {
      const { data } = await api.patch(url, change);
      toast.success('Saved');
      onSaved(data);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy('');
      setAsk('');
    }
  };
  const newPassword = async () => {
    setBusy('password');
    try {
      const { data } = await api.post(`${url}/owner-password`);
      setPassword(data);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy('');
      setAsk('');
    }
  };
  const hasPlan = !!row.plan.key;
  return (
    <Modal open onClose={onClose} title={row.name} about={`Pre-Sales · ${row.address}`} wide>
      <div className="space-y-5">
        <Facts items={[
          ['Owner', row.owner.name], ['Signs in with', row.owner.phone || row.owner.email], ['State', STATES[row.state][0]],
          ['Trial ends', dateText(row.plan.trial_ends_at)], ['Logins', `${row.logins}${row.plan.users ? ` of ${row.plan.users}` : ''}`], ['Leads', row.leads],
        ]}
        />
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">Plan</h3>
          <div className="flex flex-wrap gap-2">
            {plans.map((p) => (
              <Button key={p.key} size="sm" variant={row.plan.key === p.key ? 'default' : 'outline'} disabled={!!busy || row.plan.key === p.key} onClick={() => save({ plan: p.key }, p.key)}>
                {p.name} · {money.format(p.price)}
              </Button>
            ))}
          </div>
          {!hasPlan && <p className="text-xs text-muted-foreground">Choosing a plan here starts the 30-day trial.</p>}
        </section>
        {hasPlan && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Trial and payment</h3>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Add days" htmlFor="days" className="w-24"><Input id="days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} /></Field>
              <BusyButton size="sm" variant="outline" busy={busy === 'days'} disabled={!!busy || !(days >= 1)} onClick={() => save({ extend_days: Number(days) }, 'days')}>Add to the trial</BusyButton>
              <Field label="Or trial ends on" htmlFor="ends" className="w-44"><Input id="ends" type="date" value={ends} onChange={(e) => setEnds(e.target.value)} /></Field>
              <BusyButton size="sm" variant="outline" busy={busy === 'ends'} disabled={!!busy || !ends} onClick={() => save({ trial_ends_on: ends }, 'ends')}>Set the date</BusyButton>
            </div>
            <div className="pt-1">
              {row.plan.status === 'paid'
                ? <BusyButton size="sm" variant="outline" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: false }, 'paid')}>Back to the trial</BusyButton>
                : <BusyButton size="sm" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: true }, 'paid')} data-testid="mark-paid">Mark as paid</BusyButton>}
            </div>
          </section>
        )}
        <section className="flex flex-wrap gap-2 border-t border-border pt-4">
          <Button size="sm" variant="outline" disabled={!!busy} onClick={() => setAsk('password')}><KeyRound />New owner password</Button>
          {row.active
            ? <Button size="sm" variant="outline" className="text-destructive" disabled={!!busy} onClick={() => setAsk('off')}><Power />Switch off</Button>
            : <BusyButton size="sm" variant="outline" busy={busy === 'on'} disabled={!!busy} onClick={() => save({ active: true }, 'on')}><Power />Switch on</BusyButton>}
        </section>
        {password && (
          <Notice tone="good" title={`New password for ${password.name}`}>
            Sign in with <b>{password.login}</b> and <code className="select-all rounded bg-card px-1.5 py-0.5 text-base">{password.password}</code>. Shown once; they choose their own at the next sign-in.
          </Notice>
        )}
      </div>
      <Confirm open={ask === 'off'} onClose={() => setAsk('')} onYes={() => save({ active: false }, 'off')} busy={busy === 'off'} danger yes="Switch off"
        title={`Switch off ${row.name}?`} about="Everyone in this company is signed out and cannot sign in. Their data is kept, and you can switch it on again." />
      <Confirm open={ask === 'password'} onClose={() => setAsk('')} onYes={newPassword} busy={busy === 'password'} yes="Make a new password"
        title="Make a new password for the owner?" about={`${row.owner.name} is signed out everywhere and must use the new password.`} />
    </Modal>
  );
}

// ==================== App ====================

function Pages() {
  const { status, refresh } = useSession();
  if (status === 'loading') return <Loading />;
  if (status === 'offline') return <Empty title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>Check your internet and try again.</Empty>;
  if (status === 'out') return <SignIn />;
  return (
    <CatalogProvider>
      <Routes>
        <Route index element={<Dashboard />} />
        <Route path="/products/:key" element={<Product />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </CatalogProvider>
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

