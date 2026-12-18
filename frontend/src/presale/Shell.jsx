import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Bell, BriefcaseBusiness, CalendarClock, ChartColumn, ChevronDown, ChevronUp, ClipboardList, Headset, LayoutDashboard, LogOut, MapPin, Menu,
  Moon, Settings2, ShieldCheck, Sun, Users,
} from 'lucide-react';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Button } from '@/components/ui/button';
import { useTheme } from '@/hooks/useTheme';
import { cn } from '@/lib/utils';
import { api, hourIst, initials, planText, rupees, when } from './lib';
import { SearchBox } from './kit';
import { useSession } from './session';
import { Mark } from './Welcome';

// `need`: one of these permissions shows the page. The server checks every call again.
// `items` under an item: its pages, shown below it when the item is opened.
const MENU = [
  { title: 'Work', items: [
    { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { label: 'Leads', icon: ClipboardList, items: [
      { to: '/leads/pre-sale', label: 'Pre-sale', icon: Headset, need: ['presale.view'] },
      { to: '/leads/sale', label: 'Sale', icon: BriefcaseBusiness, need: ['sale.view'] },
    ] },
    { to: '/follow-ups', label: 'Follow-ups', icon: CalendarClock },
    { to: '/visits', label: 'Site visits', icon: MapPin },
  ] },
  { title: 'Manage', items: [
    { to: '/reports', label: 'Reports', icon: ChartColumn, need: ['reports.view'] },
    { to: '/people', label: 'People', icon: Users, need: ['users.manage'] },
    { to: '/audit', label: 'Audit log', icon: ShieldCheck, need: ['audit.view'] },
    { to: '/settings', label: 'Settings', icon: Settings2, need: ['settings.manage'] },
  ] },
];

const LINE = 'flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary';

function MenuLink({ to, label, icon: Icon, end, onGo, inner }) {
  return (
    <NavLink
      to={to}
      end={end}
      onClick={onGo}
      data-testid={`menu-${label.toLowerCase().replace(/\W+/g, '-')}`}
      className={({ isActive }) => cn(
        LINE, inner && 'py-2',
        isActive ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground' : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong',
      )}
    >
      <Icon className="h-[18px] w-[18px] shrink-0" /><span className="truncate">{label}</span>
    </NavLink>
  );
}

/** An item with pages under it: a click opens it, a second click closes it. */
function MenuGroup({ item, onGo }) {
  const { pathname } = useLocation();
  const inside = item.items.some((c) => pathname.startsWith(c.to));
  const [open, setOpen] = useState(inside);
  useEffect(() => { if (inside) setOpen(true); }, [inside]);
  const id = `menu-group-${item.label.toLowerCase()}`;
  const Chevron = open ? ChevronUp : ChevronDown;
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls={id}
        data-testid={`menu-${item.label.toLowerCase()}`}
        className={cn(LINE, 'w-full font-medium hover:bg-sidebar-hover hover:text-sidebar-strong', inside ? 'text-sidebar-strong' : 'text-sidebar-foreground')}
      >
        <item.icon className="h-[18px] w-[18px] shrink-0" /><span className="flex-1 truncate text-left">{item.label}</span>
        <Chevron className="h-4 w-4 shrink-0 opacity-70" aria-hidden="true" />
      </button>
      {open && (
        <div id={id} className="ml-[1.3rem] mt-0.5 space-y-0.5 border-l border-sidebar-border pl-2">
          {item.items.map((child) => <MenuLink key={child.to} {...child} onGo={onGo} inner />)}
        </div>
      )}
    </div>
  );
}

function SideMenu({ onGo }) {
  const { company, can, signOut } = useSession();
  const allowed = (i) => !i.need || i.need.some(can);
  return (
    <div className="presale-menu flex h-full flex-col bg-sidebar">
      <Link to="/" onClick={onGo} className="flex items-center gap-3 px-5 py-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <Mark className="h-9 w-9 shrink-0" />
        <span className="min-w-0 leading-tight">
          <span className="line-clamp-2 text-[15px] font-semibold text-sidebar-strong" data-testid="company-name">{company.name}</span>
          <span className="block text-xs text-sidebar-muted">Pre-Sales</span>
          {company.plan?.status === 'trial' && (
            <span className="mt-1 block text-xs font-medium text-primary-strong" data-testid="trial-days">{planText(company.plan)}</span>
          )}
        </span>
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Menu" data-testid="side-menu">
        {MENU.map((group) => {
          const items = group.items.map((i) => (i.items ? { ...i, items: i.items.filter(allowed) } : i))
            .filter((i) => (i.items ? i.items.length : allowed(i)));
          if (!items.length) return null;
          return (
            <div key={group.title} className="space-y-0.5">
              <p className="px-3 pb-1 text-xs font-medium text-sidebar-muted">{group.title}</p>
              {items.map((item) => (item.items
                ? <MenuGroup key={item.label} item={item} onGo={onGo} />
                : <MenuLink key={item.to} {...item} onGo={onGo} />))}
            </div>
          );
        })}
      </nav>
      <div className="border-t border-sidebar-border p-3">
        <button type="button" onClick={signOut} data-testid="sign-out" className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-sidebar-foreground transition-colors hover:bg-sidebar-hover hover:text-sidebar-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
          <LogOut className="h-[18px] w-[18px]" /> Sign out
        </button>
      </div>
    </div>
  );
}

/** The bell: follow-ups and site visits due today, and deals waiting for the accountant. */
function Reminders() {
  const { pathname } = useLocation();
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    const load = () => api.get('/reminders', { quiet: true }).then((r) => live && setData(r.data)).catch(() => {});
    load();
    const timer = setInterval(load, 60000);
    return () => { live = false; clearInterval(timer); };
  }, [pathname, open]);
  const total = data?.count || 0;
  const row = 'block rounded-lg px-3 py-2 text-sm hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';
  const close = () => setOpen(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={total ? `${total} reminders` : 'Reminders'} data-testid="reminders">
          <Bell />
          {total > 0 && <span className="absolute right-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">{total > 9 ? '9+' : total}</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-[70vh] w-[min(24rem,calc(100vw-1.5rem))] overflow-y-auto p-2">
        <p className="px-3 py-2 text-sm font-semibold">Needs you now</p>
        {!total && <p className="px-3 pb-3 text-sm text-muted-foreground">Nothing is due. Well done.</p>}
        {data?.followups.map((f) => (
          <Link key={f.followup_id} to={`/leads/${f.lead_id}?tab=activity`} onClick={close} className={row}>
            <span className="font-medium">Follow up with {f.lead.name}</span>
            <span className={cn('block text-xs', f.state === 'overdue' ? 'font-medium text-[#B42318] dark:text-[#FDA29B]' : 'text-muted-foreground')}>{f.state === 'overdue' ? 'Late: ' : ''}{when(f.due_at)}</span>
          </Link>
        ))}
        {data?.visits?.map((v) => (
          <Link key={v.visit_id} to={`/visits/${v.visit_id}`} onClick={close} className={row}>
            <span className="font-medium">Site visit: {v.lead.name}</span><span className="block text-xs text-muted-foreground">{when(v.scheduled_at)}</span>
          </Link>
        ))}
        {data?.deals.map((d) => (
          <Link key={d.lead_id} to={`/leads/${d.lead_id}`} onClick={close} className={row}>
            <span className="font-medium">Approve the deal of {d.name}</span>
            <span className="block text-xs text-muted-foreground">{d.number}, {rupees(d.value)}, since {when(d.stage_at)}</span>
          </Link>
        ))}
      </PopoverContent>
    </Popover>
  );
}

function Search() {
  const go = useNavigate();
  const [text, setText] = useState('');
  const find = (e) => {
    e.preventDefault();
    if (text.trim()) go(`/leads?search=${encodeURIComponent(text.trim())}`);
  };
  return <form role="search" className="hidden md:block" onSubmit={find} data-testid="top-search"><SearchBox value={text} onChange={setText} placeholder="Search leads" className="md:w-56 xl:w-72" /></form>;
}

function greeting() {
  const hour = hourIst();
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
}

export default function Shell() {
  const [open, setOpen] = useState(false);
  const { isDark, toggleTheme } = useTheme();
  const { company, user, can } = useSession();
  const { pathname } = useLocation();
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const look = () => setScrolled(window.scrollY > 8);
    window.addEventListener('scroll', look, { passive: true });
    return () => window.removeEventListener('scroll', look);
  }, []);
  useEffect(() => {
    window.scrollTo(0, 0);
    const item = MENU.flatMap((g) => g.items.flatMap((i) => i.items || [i])).find((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)));
    document.title = `${item?.label || 'Pre-Sales'} | ${company.name}`;
  }, [pathname, company.name]);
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
      <header className={cn('sticky top-0 z-20 transition-colors', scrolled && 'bg-canvas/85 shadow-sm backdrop-blur-md')}>
        <div className="mx-auto flex h-16 w-full max-w-7xl items-center gap-2 px-3 sm:px-6 lg:h-20 lg:px-8">
          <Button variant="ghost" size="icon" onClick={() => setOpen(true)} className="lg:hidden" aria-label="Open the menu" data-testid="open-menu"><Menu /></Button>
          {pathname === '/' ? (
            <div className="min-w-0">
              <h1 className="truncate text-lg font-semibold tracking-tight sm:text-2xl" data-testid="page-title">{greeting()}, {user.name.split(' ')[0]}</h1>
              <p className="hidden truncate text-sm text-muted-foreground sm:block">{can('leads.view_all') ? 'All leads of your company.' : 'The leads you work on.'}</p>
            </div>
          ) : <span className="min-w-0 truncate text-sm font-semibold lg:hidden">{company.name}</span>}
          <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
            {/* The Pre-sale and Sale pages have their own search. */}
            {!['/leads/pre-sale', '/leads/sale'].includes(pathname) && <Search />}
            <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={isDark ? 'Use light colours' : 'Use dark colours'}>{isDark ? <Sun /> : <Moon />}</Button>
            <Reminders />
            <Link to="/account" aria-label="My account" className="ml-1 flex items-center gap-2.5 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground">{initials(user.name)}</span>
              <span className="hidden max-w-[10rem] pr-1 leading-tight xl:block">
                <span className="block truncate text-sm font-medium">{user.name}</span>
                <span className="block truncate text-xs text-muted-foreground" data-testid="my-role">{user.role_name}</span>
              </span>
            </Link>
          </div>
        </div>
      </header>
      <main id="page" tabIndex={-1} className="outline-none"><Outlet /></main>
    </div>
  );
}
