/**
 * What every page of Drawlead Super Admin shares: the API, formats, who is signed in, the
 * numbers of the dashboard, the states of a company, and the frame with the menu on the left.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Link, NavLink } from 'react-router-dom';
import axios from 'axios';
import { Boxes, Building2, History, LayoutDashboard, LogOut, Menu, Users, Wallet } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { Pill } from '@/presale/ui';
import { cn } from '@/lib/utils';

window.posthog?.set_config?.({ autocapture: false, disable_session_recording: true, capture_pageleave: false });

const server = process.env.NODE_ENV === 'production' ? '' : process.env.REACT_APP_BACKEND_URL || '';
export const api = axios.create({ baseURL: `${server}/api/saas-admin`, withCredentials: true });

export function errorText(error) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return 'Check the values you entered.';
  return error?.response ? 'Something went wrong. Please try again.' : 'Cannot reach the server. Check your internet.';
}

const rupee = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
export const money = (n) => rupee.format(n || 0);
/** ₹1.2L, ₹3.4Cr: for big numbers in small places. */
export function shortMoney(n) {
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(n >= 1e8 ? 0 : 1)}Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(n >= 1e6 ? 0 : 1)}L`;
  if (n >= 1e3) return `₹${(n / 1e3).toFixed(n >= 1e4 ? 0 : 1)}k`;
  return money(n);
}
const day = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' });
export const dateText = (moment) => (moment ? day.format(new Date(moment.length === 10 ? `${moment}T12:00:00+05:30` : moment)) : '');
export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "2026-03" as "Mar" or "Mar 2026". */
export const monthName = (key, long) => `${MONTHS[Number(key.slice(5)) - 1]}${long ? ` ${key.slice(0, 4)}` : ''}`;

export function useLoad(url, params) {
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

export function useTitle(title) {
  useEffect(() => { document.title = `${title} | Drawlead Super Admin`; }, [title]);
}

// ==================== Who is signed in ====================

const Session = createContext(null);
export const useSession = () => useContext(Session);

export function SessionProvider({ children }) {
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

// ==================== The numbers, shared by the menu and the dashboard ====================

const Overview = createContext(null);
/** { data, error, reload } of the dashboard numbers. Call reload after a change. */
export const useOverview = () => useContext(Overview);
export function OverviewProvider({ children }) {
  const overview = useLoad('/overview');
  return <Overview.Provider value={overview}>{children}</Overview.Provider>;
}

// ==================== A company ====================

export const STATES = {
  trial: ['On trial', 'wait'], paid: ['Paid', 'good'], trial_over: ['Trial ended', 'bad'], choose: ['Choosing a plan', 'info'],
  none: ['No plan', 'quiet'], off: ['Switched off', 'quiet'],
};
export const StatePill = ({ state }) => <Pill tone={STATES[state][1]}>{STATES[state][0]}</Pill>;
export const companyPath = (c, tab) => `/companies/${c.product}/${c.company_id}${tab ? `?tab=${tab}` : ''}`;

/** What a search box holds, a moment after the last key. */
export function useSearch(start = '') {
  const [text, setText] = useState(start);
  const [query, setQuery] = useState(start);
  useEffect(() => { const t = setTimeout(() => setQuery(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  return [text, setText, query];
}

// ==================== Frame: the menu on the left, the page on the right ====================

const LINE = 'flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary';
const testId = (label) => `menu-${label.toLowerCase().replace(/\W+/g, '-')}`;

function MenuLink({ to, label, icon: Icon, end, onGo, count }) {
  return (
    <NavLink
      to={to}
      end={end}
      onClick={onGo}
      data-testid={testId(label)}
      className={({ isActive }) => cn(
        LINE,
        isActive ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground' : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong',
      )}
    >
      <Icon className="h-[18px] w-[18px] shrink-0" /><span className="flex-1 truncate">{label}</span>
      {count ? <span className="rounded-full bg-[#B14E2F] px-1.5 text-[11px] font-semibold leading-5 text-white" aria-label={`${count} need attention`}>{count}</span> : null}
    </NavLink>
  );
}

function SideMenu({ onGo }) {
  const { signOut } = useSession();
  const a = useOverview().data?.attention;
  const due = a ? Object.values(a).reduce((sum, rows) => sum + rows.length, 0) : 0;
  return (
    <div className="presale-menu flex h-full flex-col bg-sidebar">
      <Link to="/" onClick={onGo} className="flex items-center gap-3 px-5 py-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sidebar-accent text-sidebar-accent-foreground"><Boxes className="h-5 w-5" /></span>
        <span className="min-w-0 leading-tight">
          <span className="block text-[15px] font-semibold text-sidebar-strong">Super Admin</span>
          <span className="block text-xs text-sidebar-muted">Drawlead</span>
        </span>
      </Link>
      <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-4" aria-label="Menu" data-testid="side-menu">
        <MenuLink to="/" end label="Dashboard" icon={LayoutDashboard} onGo={onGo} count={due} />
        <MenuLink to="/companies" label="Companies" icon={Building2} onGo={onGo} />
        <MenuLink to="/users" label="Users" icon={Users} onGo={onGo} />
        <MenuLink to="/payments" label="Payments" icon={Wallet} onGo={onGo} />
        <MenuLink to="/activity" label="Activity log" icon={History} onGo={onGo} />
      </nav>
      <div className="border-t border-sidebar-border p-3">
        <button type="button" onClick={signOut} data-testid="sign-out" className={cn(LINE, 'w-full font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong')}>
          <LogOut className="h-[18px] w-[18px]" /> Sign out
        </button>
      </div>
    </div>
  );
}

export function Frame({ title, about, actions, children }) {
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
        <span className="text-sm font-semibold lg:hidden">Super Admin</span>
        <span className="ml-auto flex items-center gap-2 truncate text-sm text-muted-foreground">
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-card text-xs font-semibold text-foreground shadow-sm" aria-hidden="true">{(admin.name || '?').slice(0, 1).toUpperCase()}</span>
          {admin.name}
        </span>
      </header>
      <main id="page" tabIndex={-1} className="mx-auto max-w-7xl px-4 pb-12 outline-none sm:px-6 lg:px-8">
        {title && (
          <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div className="min-w-0">
              <h1 className="text-2xl font-semibold tracking-tight" data-testid="page-title">{title}</h1>
              {about && <p className="mt-1 max-w-[70ch] text-sm text-muted-foreground">{about}</p>}
            </div>
            {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
          </div>
        )}
        {children}
      </main>
    </div>
  );
}

// ==================== Small pieces used by several pages ====================

/** A number with its name, in a card. `tone` "bad" turns the number red. */
export function Stat({ label, value, note, icon: Icon, tone, className, testId: id }) {
  return (
    <div className={cn('min-w-0 rounded-2xl border border-border bg-card p-4 shadow-sm', className)} data-testid={id}>
      <div className="flex items-center justify-between gap-2">
        <p className="truncate text-sm text-muted-foreground">{label}</p>
        {Icon && <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted"><Icon className="h-4 w-4" /></span>}
      </div>
      <p className={cn('mt-2 truncate text-2xl font-semibold tracking-tight tabular-nums', tone === 'bad' && 'text-[#B42318] dark:text-[#FDA29B]')}>{value}</p>
      {note && <p className="mt-0.5 truncate text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}

/** "+12% on last month", or nothing when there is nothing to compare with. */
export function Change({ now, before, light }) {
  if (!before) return null;
  const pct = Math.round(((now - before) * 100) / before);
  return (
    <span className={cn('inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold', light ? 'bg-[#fffdfc] text-[#773320]' : 'bg-muted text-foreground')}>
      {pct > 0 ? '+' : ''}{pct}% on last month
    </span>
  );
}

// The bar colour of the Pre-Sales charts: checked for contrast on the card, light and dark.
const BAR = 'fill-[#B14E2F] dark:fill-[#CD7051]';

/** One column for each month, one series. `rows`: {month, value}; `format` writes a value. */
export function Columns({ rows, format = String, label, empty = 'Nothing yet.' }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [on, setOn] = useState(null);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const most = Math.max(...rows.map((r) => r.value), 0);
  const height = 180;
  const top = 12;
  const bottom = 22;
  const gap = width / Math.max(rows.length, 1);
  const bar = Math.max(4, Math.min(28, gap - 8));
  const y = (v) => top + (height - top - bottom) * (1 - v / (most || 1));
  return (
    <div
      ref={box}
      className="relative outline-none focus-visible:rounded-lg focus-visible:ring-2 focus-visible:ring-ring"
      role="img"
      aria-label={`${label}: ${rows.map((r) => `${monthName(r.month, true)} ${format(r.value)}`).join(', ')}`}
      tabIndex={0}
      onKeyDown={(e) => {
        const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
        if (by) { e.preventDefault(); setOn((old) => Math.max(0, Math.min(rows.length - 1, (old ?? rows.length - 1) + by))); }
      }}
      onFocus={() => setOn((old) => old ?? rows.length - 1)}
      onBlur={() => setOn(null)}
      onPointerLeave={() => setOn(null)}
    >
      {!most && <p className="absolute inset-x-0 top-16 text-center text-sm text-muted-foreground">{empty}</p>}
      {width > 0 && (
        <svg width={width} height={height} className="block">
          <line x1="0" x2={width} y1={y(most || 1) } y2={y(most || 1)} className="stroke-border" strokeDasharray="2 4" />
          {most > 0 && <text x="0" y={y(most) - 3} className="fill-muted-foreground text-[10px]">{format(most)}</text>}
          <line x1="0" x2={width} y1={height - bottom} y2={height - bottom} className="stroke-border" />
          {rows.map((r, i) => {
            const cx = gap * i + gap / 2;
            const h = height - bottom - y(r.value);
            return (
              <g key={r.month} onPointerEnter={() => setOn(i)} onPointerDown={() => setOn(i)}>
                <rect x={gap * i} y="0" width={gap} height={height} fill="transparent" />
                {r.value > 0 && <path d={`M${cx - bar / 2},${height - bottom}V${height - bottom - h + Math.min(4, h)}q0,-${Math.min(4, h)} ${Math.min(4, h)},-${Math.min(4, h)}H${cx + bar / 2 - Math.min(4, h)}q${Math.min(4, h)},0 ${Math.min(4, h)},${Math.min(4, h)}V${height - bottom}Z`} className={cn(BAR, on !== null && on !== i && 'opacity-50')} />}
                {(rows.length <= 6 || i % 2 === (rows.length - 1) % 2) && <text x={cx} y={height - 6} textAnchor="middle" className="fill-muted-foreground text-[11px]">{monthName(r.month)}</text>}
              </g>
            );
          })}
        </svg>
      )}
      {on !== null && width > 0 && (
        <div className="pointer-events-none absolute z-10 w-max -translate-x-1/2 rounded-xl bg-[#171310] px-3 py-2 text-xs text-white shadow-lg" style={{ left: Math.max(60, Math.min(width - 60, gap * on + gap / 2)), top: -8 }}>
          <span className="block text-white/70">{monthName(rows[on].month, true)}</span><b>{format(rows[on].value)}</b>
        </div>
      )}
    </div>
  );
}
