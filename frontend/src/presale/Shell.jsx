import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Bell, Calculator, CalendarClock, ChartColumn, ClipboardList, FileText, LayoutDashboard, LibraryBig, LogOut, MapPin, Menu, Moon,
  ReceiptText, Settings2, ShieldCheck, Sun, Users,
} from 'lucide-react';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Button } from '@/components/ui/button';
import { useTheme } from '@/hooks/useTheme';
import { cn } from '@/lib/utils';
import { ago, api, initials, when } from './lib';
import { useSession } from './session';
import { Mark } from './Welcome';

// `need`: one of these permissions shows the page. The server checks every call again.
const MENU = [
  { title: 'Work', items: [
    { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
    { to: '/leads', label: 'Leads', icon: ClipboardList },
    { to: '/follow-ups', label: 'Follow-ups', icon: CalendarClock },
    { to: '/visits', label: 'Site visits', icon: MapPin },
  ] },
  { title: 'Estimates and offers', items: [
    { to: '/estimates', label: 'BOQ and estimates', icon: Calculator, need: ['boq.view'] },
    { to: '/rates', label: 'Rate library', icon: LibraryBig, need: ['rates.manage'] },
    { to: '/proposals', label: 'Proposals', icon: FileText, need: ['proposals.view'] },
    { to: '/quotations', label: 'Quotations', icon: ReceiptText, need: ['quotations.view'] },
  ] },
  { title: 'Manage', items: [
    { to: '/reports', label: 'Reports', icon: ChartColumn, need: ['reports.view'] },
    { to: '/people', label: 'People', icon: Users, need: ['users.manage'] },
    { to: '/audit', label: 'Audit log', icon: ShieldCheck, need: ['audit.view'] },
    { to: '/settings', label: 'Settings', icon: Settings2, need: ['settings.manage'] },
  ] },
];

function SideMenu({ onGo }) {
  const { user, company, can, signOut } = useSession();
  return (
    <div className="flex h-full flex-col">
      <Link to="/" onClick={onGo} className="flex items-center gap-3 px-5 py-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <Mark className="h-9 w-9 shrink-0" />
        <span className="min-w-0 leading-tight">
          <span className="line-clamp-2 text-[15px] font-semibold text-sidebar-strong" data-testid="company-name">{company.name}</span>
          <span className="block text-xs text-sidebar-muted">Pre-Sales</span>
        </span>
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" aria-label="Menu" data-testid="side-menu">
        {MENU.map((group) => {
          const items = group.items.filter((i) => !i.need || i.need.some(can));
          if (!items.length) return null;
          return (
            <div key={group.title} className="space-y-0.5">
              <p className="px-3 pb-1 text-xs font-medium text-sidebar-muted">{group.title}</p>
              {items.map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  onClick={onGo}
                  className={({ isActive }) => cn(
                    'flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
                    isActive ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground' : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong',
                  )}
                >
                  <Icon className="h-[18px] w-[18px] shrink-0" /><span className="truncate">{label}</span>
                </NavLink>
              ))}
            </div>
          );
        })}
      </nav>
      <div className="flex items-center gap-3 border-t border-sidebar-border px-4 py-3">
        <Link to="/account" onClick={onGo} className="flex min-w-0 flex-1 items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground">{initials(user.name)}</span>
          <span className="min-w-0 leading-tight">
            <span className="block truncate text-sm font-medium text-sidebar-strong">{user.name}</span>
            <span className="block truncate text-xs text-sidebar-muted" data-testid="my-role">{user.role_name}</span>
          </span>
        </Link>
        <button type="button" onClick={signOut} title="Sign out" aria-label="Sign out" data-testid="sign-out" className="rounded-lg p-2 text-sidebar-muted transition-colors hover:bg-sidebar-hover hover:text-sidebar-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
          <LogOut className="h-[18px] w-[18px]" />
        </button>
      </div>
    </div>
  );
}

const PLACES = { estimates: 'estimates', proposals: 'proposals', quotations: 'quotations' };

/** The bell: follow-ups and visits due today, and what waits for this person's approval. */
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
        {data?.visits.map((v) => (
          <Link key={v.visit_id} to={`/visits/${v.visit_id}`} onClick={close} className={row}>
            <span className="font-medium">Site visit: {v.lead.name}</span><span className="block text-xs text-muted-foreground">{when(v.scheduled_at)}</span>
          </Link>
        ))}
        {data?.approvals.map((a) => (
          <Link key={a.id} to={`/${PLACES[a.kind]}/${a.id}`} onClick={close} className={row}>
            <span className="font-medium">Approve {a.name.toLowerCase()} {a.number} v{a.version}</span>
            <span className="block text-xs text-muted-foreground">{a.lead.name}, from {a.submitted_by_name}, {ago(a.updated_at)}</span>
          </Link>
        ))}
      </PopoverContent>
    </Popover>
  );
}

export default function Shell() {
  const [open, setOpen] = useState(false);
  const { isDark, toggleTheme } = useTheme();
  const { company } = useSession();
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
    const item = MENU.flatMap((g) => g.items).find((i) => (i.end ? pathname === i.to : pathname.startsWith(i.to)));
    document.title = `${item?.label || 'Pre-Sales'} | ${company.name}`;
  }, [pathname, company.name]);
  return (
    <div className="min-h-screen bg-canvas lg:pl-60">
      <a href="#page" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-primary-foreground">Skip the menu</a>
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-sidebar-border bg-sidebar lg:block"><SideMenu /></aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="left" className="w-72 border-sidebar-border bg-sidebar p-0 text-sidebar-foreground sm:max-w-72">
          <SheetTitle className="sr-only">Menu</SheetTitle>
          <SheetDescription className="sr-only">Pages you can open</SheetDescription>
          <SideMenu onGo={() => setOpen(false)} />
        </SheetContent>
      </Sheet>
      <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-border bg-background/95 px-3 backdrop-blur sm:px-6 lg:px-8">
        <Button variant="ghost" size="icon" onClick={() => setOpen(true)} className="lg:hidden" aria-label="Open the menu" data-testid="open-menu"><Menu /></Button>
        <span className="min-w-0 truncate text-sm font-semibold lg:hidden">{company.name}</span>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={isDark ? 'Use light colours' : 'Use dark colours'}>{isDark ? <Sun /> : <Moon />}</Button>
          <Reminders />
        </div>
      </header>
      <main id="page" tabIndex={-1} className="outline-none"><Outlet /></main>
    </div>
  );
}
