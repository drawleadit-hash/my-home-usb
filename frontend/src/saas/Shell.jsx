import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  Banknote, Bell, Building2, CalendarCheck, CalendarDays, Clock, CreditCard, FileText, KeyRound, LayoutDashboard, LogOut,
  Menu, Moon, Plane, Settings2, Sun, UserRound, UserRoundCheck, Users,
} from 'lucide-react';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import { Button } from '@/components/ui/button';
import { AppMark } from '@/components/BrandMark';
import AttendanceClock from '@/components/AttendanceClock';
import { useBranding } from '@/hooks/useBranding';
import { useTheme } from '@/hooks/useTheme';
import { cn } from '@/lib/utils';
import { api, daysText, initials, roleName, stampDate } from './lib';
import { useSession } from './session';

// The menu. A group shows only when the company has its product and the person's role
// is listed. New products add their own group here.
const MENU = [
  {
    title: 'HR',
    product: 'hr',
    roles: ['super_admin', 'hr'],
    items: [
      { to: '/hr', label: 'Home', icon: LayoutDashboard, end: true },
      { to: '/hr/employees', label: 'Employees', icon: Users },
      { to: '/hr/attendance', label: 'Attendance', icon: CalendarDays },
      { to: '/hr/leave', label: 'Leave', icon: Plane },
      { to: '/hr/salary', label: 'Salary', icon: Banknote },
      { to: '/hr/logins', label: 'Logins', icon: KeyRound },
      { to: '/hr/settings', label: 'HR settings', icon: Settings2 },
    ],
  },
  {
    title: 'Me',
    product: 'hr',
    notFor: ['super_admin', 'hr'],
    items: [
      { to: '/me', label: 'Today', icon: Clock, end: true },
      { to: '/me/attendance', label: 'Attendance', icon: CalendarCheck },
      { to: '/me/leave', label: 'Leave', icon: Plane },
      { to: '/me/payslips', label: 'Payslips', icon: FileText },
      { to: '/me/details', label: 'My details', icon: UserRound },
    ],
  },
  {
    title: 'Me',
    product: 'hr',
    roles: ['super_admin', 'hr'],
    onlyStaff: true,
    items: [{ to: '/me', label: 'My space', icon: UserRoundCheck }],
  },
  {
    title: 'Company',
    roles: ['super_admin'],
    items: [
      { to: '/company', label: 'Company details', icon: Building2 },
      { to: '/billing', label: 'Plan and billing', icon: CreditCard },
    ],
  },
];

function menuFor({ site, user, hasStaff }) {
  return MENU.filter((group) => (!group.product || site.modules.includes(group.product))
    && (!group.roles || group.roles.includes(user.role))
    && (!group.notFor || !group.notFor.includes(user.role))
    && (!group.onlyStaff || hasStaff));
}

function SideLink({ item, onClick }) {
  const Icon = item.icon;
  return (
    <NavLink
      to={item.to}
      end={item.end}
      onClick={onClick}
      data-testid={`menu-${item.to.slice(1).replace(/\//g, '-')}`}
      className={({ isActive }) => cn(
        'flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
        isActive ? 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground' : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong',
      )}
    >
      <Icon className="h-[18px] w-[18px] shrink-0" />
      <span className="truncate">{item.label}</span>
    </NavLink>
  );
}

function SideMenu({ onGo }) {
  const session = useSession();
  const branding = useBranding();
  const groups = menuFor(session);
  const { user, signOut, plan, isOwner } = session;
  return (
    <div className="flex h-full flex-col">
      <Link to="/" onClick={onGo} className="flex items-center gap-3 px-5 py-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        {branding.has_custom_logo
          ? <img src={branding.logo_url} alt="" className="h-10 w-10 shrink-0 rounded-lg bg-white object-contain p-1" />
          : <AppMark branding={branding} className="h-10 w-10 shrink-0" />}
        <span className="line-clamp-2 min-w-0 text-[15px] font-semibold leading-tight text-sidebar-strong" data-testid="company-name">{branding.app_name}</span>
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-4" data-testid="side-menu">
        {groups.map((group) => (
          <div key={group.title + group.items[0].to} className="space-y-0.5">
            {groups.length > 1 && <p className="px-3 pb-1 text-xs font-medium text-sidebar-muted">{group.title}</p>}
            {group.items.map((item) => <SideLink key={item.to} item={item} onClick={onGo} />)}
          </div>
        ))}
      </nav>
      {isOwner && plan?.kind === 'trial' && (
        <Link to="/billing" onClick={onGo} className="mx-3 mb-3 rounded-lg bg-sidebar-hover px-3 py-2.5 text-sm text-sidebar-foreground hover:text-sidebar-strong" data-testid="trial-note">
          <span className="font-semibold text-sidebar-strong">Free trial</span>
          <span className="block text-xs">{daysText(plan.days_left)} left</span>
        </Link>
      )}
      <div className="flex items-center gap-3 border-t border-sidebar-border px-4 py-3">
        <Link to="/account" onClick={onGo} className="flex min-w-0 flex-1 items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary" data-testid="menu-account">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground">{initials(user.name)}</span>
          <span className="min-w-0 leading-tight">
            <span className="block truncate text-sm font-medium text-sidebar-strong">{user.name}</span>
            <span className="block truncate text-xs text-sidebar-muted">{roleName(user.role)}</span>
          </span>
        </Link>
        <button type="button" onClick={signOut} title="Sign out" aria-label="Sign out" data-testid="sign-out" className="rounded-lg p-2 text-sidebar-muted transition-colors hover:bg-sidebar-hover hover:text-sidebar-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
          <LogOut className="h-[18px] w-[18px]" />
        </button>
      </div>
    </div>
  );
}

/** Says what the plan allows, only when someone must do something. */
function PlanNotice() {
  const { site, plan, isOwner } = useSession();
  const { pathname } = useLocation();
  if (pathname === '/billing') return null;
  let text = null;
  if (site.access === 'view_only') {
    text = isOwner
      ? `Your plan has ended. You can look at your data until ${stampDate(plan?.view_only_until)}, but not change it.`
      : 'The company plan has ended. You can look, but not change anything. Please tell the owner.';
  } else if (isOwner && plan && ['trial', 'paid'].includes(plan.kind) && plan.days_left <= 7) {
    text = `Your ${plan.kind === 'trial' ? 'free trial' : 'plan'} ends on ${stampDate(plan.ends_at)}.`;
  }
  if (!text) return null;
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 bg-[#FFFAEB] px-4 py-2 text-center text-sm text-[#93370D] dark:bg-[#4E2A0C] dark:text-[#FEC84B]" data-testid="plan-notice">
      <span>{text}</span>
      {isOwner && <Link to="/billing" className="font-semibold underline underline-offset-4">Renew now</Link>}
    </div>
  );
}

function useUnread() {
  const [count, setCount] = useState(0);
  const { pathname } = useLocation();
  useEffect(() => {
    let live = true;
    const load = () => api.get('/notifications', { quiet: true })
      .then(({ data }) => live && setCount(data.filter((n) => !n.read).length)).catch(() => {});
    load();
    const timer = setInterval(load, 120000);
    return () => { live = false; clearInterval(timer); };
  }, [pathname]);
  return count;
}

export default function Shell() {
  const session = useSession();
  const [open, setOpen] = useState(false);
  const { isDark, toggleTheme } = useTheme();
  const unread = useUnread();
  const { pathname } = useLocation();
  const branding = useBranding();
  const groups = menuFor(session);
  // On a phone an employee gets the four main pages at the bottom of the screen.
  const bottom = session.isHr ? [] : groups.find((g) => g.title === 'Me')?.items.slice(0, 4) || [];

  useEffect(() => { document.title = branding.app_name; }, [branding.app_name]);
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);

  return (
    <div className="min-h-screen bg-canvas print:bg-white print:pl-0 lg:pl-60">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-sidebar-border bg-sidebar lg:block print:hidden"><SideMenu /></aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="left" className="w-72 border-sidebar-border bg-sidebar p-0 text-sidebar-foreground sm:max-w-72">
          <SheetTitle className="sr-only">Menu</SheetTitle>
          <SheetDescription className="sr-only">Pages you can open</SheetDescription>
          <SideMenu onGo={() => setOpen(false)} />
        </SheetContent>
      </Sheet>

      <header className="sticky top-0 z-20 print:hidden">
        <div className="flex h-14 items-center gap-2 border-b border-border bg-background/95 px-3 backdrop-blur sm:px-6 lg:px-8">
          <Button variant="ghost" size="icon" onClick={() => setOpen(true)} className="lg:hidden" aria-label="Open the menu" data-testid="open-menu"><Menu /></Button>
          <span className="min-w-0 truncate text-sm font-semibold lg:hidden">{branding.app_name}</span>
          <div className="ml-auto flex shrink-0 items-center gap-1 sm:gap-2">
            {session.hasStaff && session.canEdit && !pathname.startsWith('/me') && <AttendanceClock role="employee" />}
            <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={isDark ? 'Use light colours' : 'Use dark colours'}>{isDark ? <Sun /> : <Moon />}</Button>
            <Button variant="ghost" size="icon" asChild className="relative">
              <Link to="/notifications" aria-label={unread ? `${unread} new messages` : 'Messages'} data-testid="open-notifications">
                <Bell />
                {unread > 0 && <span className="absolute right-0.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground">{unread > 9 ? '9+' : unread}</span>}
              </Link>
            </Button>
          </div>
        </div>
        <PlanNotice />
      </header>

      <main className={bottom.length ? 'pb-20 lg:pb-0' : ''}><Outlet /></main>

      {bottom.length > 0 && (
        <nav className="fixed inset-x-0 bottom-0 z-20 flex border-t border-border bg-background pb-[env(safe-area-inset-bottom)] lg:hidden print:hidden">
          {bottom.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => cn('flex flex-1 flex-col items-center gap-1 py-2.5 text-[11px] font-medium', isActive ? 'text-primary-strong' : 'text-muted-foreground')}>
                <Icon className="h-5 w-5" />{item.label}
              </NavLink>
            );
          })}
        </nav>
      )}
    </div>
  );
}
