import { useState, useLayoutEffect } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate, useLocation } from 'react-router-dom';
import {
  Bell, LogOut, Moon, Sun, ArrowLeft, Menu, ChevronsLeft, ChevronsRight, UserCircle,
  Landmark, Calculator, Megaphone, Briefcase, UserCog, Smartphone, Settings, BookOpen,
  BadgeCheck, Receipt, Banknote, CalendarClock, Scale, Wallet, FolderKanban, Gauge,
  LineChart, ShoppingCart, LayoutDashboard, Store, HardHat, ListChecks, Package,
  UserPlus, Target, FolderOpen, ShieldCheck, Headset, SlidersHorizontal, FileUp,
  ClipboardList, Boxes, PieChart, Users, Building2, Truck, FileText, Radio, CircleDot, DraftingCompass,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetTitle, SheetDescription } from '@/components/ui/sheet';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { tabChipClass } from '@/components/ui/tabs';
import axios from 'axios';
import { clientSignInUrl } from '@/lib/clientSignIn';
import { combinedNav, hasSeveralRoles, heldRoles } from '@/lib/roles';
import { useTheme } from '../hooks/useTheme';
import USBLookupBar from './USBLookupBar';
import AttendanceClock from './AttendanceClock';
import { AppMark } from './BrandMark';
import { useBranding } from '../hooks/useBranding';
import { TrialChip } from './CompanyTrial';
import { useUnreadNotifications } from '../hooks/useUnreadNotifications';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// ═══ ROLE-BASED NAVIGATION ═══

const ROLE_NAV = {
  super_admin: [
    { label: 'Finance Board', path: '/finance-board' },
    { label: 'Planning', path: '/planning-board' },
    { label: 'Marketing Board', path: '/marketing-board' },
    { label: 'HR', path: '/hr-portal' },
    { label: 'Sales CRM', path: '/crm-sales' },
    { label: 'Client Relations', path: '/cre-board' },
    { label: 'Procurement', path: '/procurement-board-v2' },
    { label: 'Project Management', path: '/pm-dashboard' },
    { label: 'Site Engineer', path: '/site-engineer' },
    { label: 'Quality Check', path: '/qc-dashboard' },
    { label: 'Architect', path: '/architect-dashboard' },
    { label: 'Users', path: '/users' },
    { label: 'User App', path: '/user-app' },
    { label: 'Settings', path: '/settings' },
  ],
  accountant: [
    { label: 'Cashbook', path: '/accounts-board?tab=cashbook' },
    { label: 'Approvals', path: '/accounts-board?tab=approvals' },
    { label: 'Expense', path: '/accounts-board?tab=cashbook&sub=expense' },
    { label: 'Cheque Management', path: '/accounts-board?tab=cheques' },
    { label: 'Carry Forward', path: '/accounts-board?tab=carry-forward' },
    { label: 'Suspense A/c', path: '/suspense-account' },
    { label: 'Other Accounts', path: '/other-accounts' },
    { label: 'Project Wise', path: '/accounts-board?tab=projects' },
  ],
  general_manager: [
    { label: 'Command Center', path: '/gm-dashboard' },
    { label: 'Projects', path: '/projects' },
    { label: 'Planning Board', path: '/planning-board' },
    { label: 'Financial', path: '/financial-overview' },
    { label: 'Approvals', path: '/approvals' },
    { label: 'Procurement', path: '/procurement-board-v2' },
  ],
  project_manager: [
    { label: 'Dashboard', path: '/pm-dashboard' },
  ],
  associate_pm: [
    { label: 'Petty Cash', path: '/pm-dashboard' },
  ],
  planning: [
    { label: 'Planning Board', path: '/planning-board' },
    { label: 'Projects', path: '/projects' },
    { label: 'Vendors', path: '/vendor-management' },
    { label: 'Contractors', path: '/contractor-management' },
    { label: 'BOQ', path: '/planning-board?tab=boq' },
  ],
  planning_person: [
    { label: 'Planning Board', path: '/planning-board' },
  ],
  procurement: [
    { label: 'Procurement', path: '/procurement-board-v2' },
    // Projects + Vendor Management used to live here. They were moved into
    // the Procurement Dashboard sub-tabs (All Projects · Material Vendors)
    // so the operator stays on one page for the entire flow.
    { label: 'Packages', path: '/packages' },
  ],
  cre: [],  // CRE has all sub-tabs inside the CRE Board page; no top nav
  pre_sales: [
    { label: 'Pre-Sales CRM', path: '/crm-pre-sales' },
    { label: 'User App', path: '/user-app' },
  ],
  sales: [
    { label: 'Sales CRM', path: '/crm-sales' },
    { label: 'User App', path: '/user-app' },
  ],
  site_engineer: [
    { label: 'Dashboard', path: '/site-engineer' },
  ],
  architect: [
    { label: 'My Projects', path: '/architect-dashboard' },
  ],
  hr: [
    { label: 'HR Portal', path: '/hr-portal' },
    { label: 'Projects', path: '/projects' },
  ],
  quality_check: [
    { label: 'QC Dashboard', path: '/qc-dashboard' },
  ],
  drawlead_marketing: [
    { label: 'All Projects', path: '/marketing-projects' },
  ],
  prospect: [],  // mobile app uses its own footer nav; AppHeader is hidden
};

// ═══ SUB-MENUS (used by super_admin and accountant) ═══

const ROLE_SUB_MENUS = {
  super_admin: {
    '/projects': [{ label: 'All Projects', path: '/projects' }],
    '/financial-overview': [
      { label: 'Financial Overview', path: '/financial-overview' },
      { label: 'Approvals', path: '/approvals' },
      { label: 'Expenses', path: '/expenses' },
      { label: 'Indirect Costs', path: '/indirect-costs' },
    ],
    '/hr-portal': [
      { label: 'HR Portal', path: '/hr-portal' },
    ],
    // Planning opens straight into the Planning Board — BOQ, vendors and
    // contractors live in its own tabs, so no sidebar sub-items.
    '/planning-board': [{ label: 'Planning Board', path: '/planning-board' }],
    '/marketing-board': [{ label: 'Marketing Board', path: '/marketing-board' }],
    '/crm-sales': [
      { label: 'Sales CRM', path: '/crm-sales' },
      { label: 'Pre-Sales CRM', path: '/crm-pre-sales' },
      { label: 'RE Projects', path: '/crm/re-projects' },
      { label: 'Custom Fields', path: '/crm/custom-fields' },
      { label: 'CSV Import', path: '/crm/import-csv' },
    ],
    '/cre-board': [{ label: 'Client Relations', path: '/cre-board' }],
    '/procurement-board-v2': [
      { label: 'Procurement', path: '/procurement-board-v2' },
      { label: 'Work Orders', path: '/work-order-management' },
    ],
    '/pm-dashboard': [
      { label: 'PM Dashboard', path: '/pm-dashboard' },
      { label: 'GM Command Center', path: '/gm-dashboard' },
    ],
    '/site-engineer': [{ label: 'Site Engineer', path: '/site-engineer' }],
    '/qc-dashboard': [{ label: 'Quality Check', path: '/qc-dashboard' }],
    '/architect-dashboard': [{ label: 'Architect', path: '/architect-dashboard' }],
    '/users': [{ label: 'User Management', path: '/users' }],
    '/settings': [
      { label: 'Settings', path: '/settings' },
      { label: 'Materials', path: '/materials' },
      { label: 'Vendors', path: '/vendor-management' },
    ],
  },
  // Accountant has no sub-menus (all items are in the main nav)
};

// Build path-to-module maps per role
function buildPathMap(subMenus) {
  const map = {};
  if (!subMenus) return map;
  Object.entries(subMenus).forEach(([moduleKey, items]) => {
    items.forEach(item => { map[item.path] = moduleKey; });
  });
  return map;
}

function getModuleKey(pathname, role) {
  const subMenus = ROLE_SUB_MENUS[role];
  if (!subMenus) return null;
  const pathMap = buildPathMap(subMenus);
  if (pathMap[pathname]) return pathMap[pathname];
  if (pathname.startsWith('/projects/')) return '/projects';
  if (pathname.startsWith('/site-engineer/')) return '/site-engineer';
  if (pathname.startsWith('/boq/') || pathname === '/contractor-management') return '/planning-board';
  return null;
}

// Friendly display label for the role badge (top-left + profile dropdown).
// Falls back to `role.replace('_', ' ')` for any role not mapped here.
const ROLE_LABEL_MAP = {
  planning: 'Planning Head',
  planning_person: 'Planning Person',
  drawlead_marketing: 'Drawlead Marketing',
};
const roleLabel = (r) => (r ? (ROLE_LABEL_MAP[r] || r.replace(/_/g, ' ')) : '…');

// ═══ SHELL PRESENTATION ═══
// Everything below only decides how the navigation above is drawn — routes,
// roles and active-state rules are unchanged.

// Sidebar icon per nav label.
const NAV_ICONS = {
  'Finance Board': Landmark, 'Planning': Calculator, 'Marketing Board': Megaphone, 'HR': Briefcase,
  'Users': UserCog, 'User App': Smartphone, 'Settings': Settings,
  'Cashbook': BookOpen, 'Approvals': BadgeCheck, 'Expense': Receipt, 'Cheque Management': Banknote,
  'Carry Forward': CalendarClock, 'Suspense A/c': Scale, 'Other Accounts': Wallet, 'Project Wise': FolderKanban,
  'Command Center': Gauge, 'GM Command Center': Gauge, 'Projects': FolderKanban, 'All Projects': FolderKanban,
  'Planning Board': ClipboardList, 'Financial': LineChart, 'Financial Overview': LineChart,
  'Procurement': ShoppingCart, 'Dashboard': LayoutDashboard, 'Vendors': Store, 'Contractors': HardHat,
  'BOQ': ListChecks, 'Packages': Package, 'Pre-Sales CRM': UserPlus, 'Sales CRM': Target,
  'My Projects': FolderOpen, 'HR Portal': Briefcase, 'QC Dashboard': ShieldCheck, 'PM Dashboard': LayoutDashboard,
  'CRE Board': Headset, 'RE Projects': Calculator, 'Custom Fields': SlidersHorizontal, 'CSV Import': FileUp,
  'Work Orders': ClipboardList, 'User Management': UserCog, 'Materials': Boxes, 'Expenses': Receipt,
  'Indirect Costs': PieChart,
  'Client Relations': Headset, 'Project Management': LayoutDashboard, 'Site Engineer': HardHat,
  'Quality Check': ShieldCheck, 'Architect': DraftingCompass, 'Workflow Master': SlidersHorizontal,
  'Marketing Projects': Megaphone,
};
// Pages that pass `customNav` name each item's icon as a string, or pass the
// icon component itself.
const CUSTOM_NAV_ICONS = { Building2, Package, Truck, Users, FileText, Radio };
const iconFor = (item) =>
  (item.icon && typeof item.icon !== 'string' ? item.icon : CUSTOM_NAV_ICONS[item.icon])
  || NAV_ICONS[item.label] || CircleDot;

const ACRONYMS = { crm: 'CRM', hr: 'HR', boq: 'BOQ', gm: 'GM', pm: 'PM', qc: 'QC', re: 'RE', dt: 'DT', usb: 'USB' };
// Fallback page title from the URL ("/crm/re-projects" → "RE Projects"), skipping id-like segments.
function titleFromPath(pathname) {
  const segs = pathname.split('/').filter(Boolean).filter((s) => !(/\d/.test(s) && s.length >= 6));
  const seg = segs[segs.length - 1];
  if (!seg) return '';
  return seg.split('-').map((w) => ACRONYMS[w] || (w.charAt(0).toUpperCase() + w.slice(1))).join(' ');
}

const initialsOf = (name) => (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');

// Indian financial year (April–March) for today, e.g. "2026-27".
const financialYear = (d = new Date()) => {
  const start = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, '0')}`;
};

// Short role names read as acronyms ("hr" → "HR", "cre" → "CRE").
const displayRole = (r) => {
  const label = roleLabel(r);
  return label.length <= 3 ? label.toUpperCase() : label;
};

// v2: the icon rail is the default shell, so earlier saved choices are reset once.
const COLLAPSE_KEY = 'usb_sidebar_collapsed_v2';
// Remembered choice wins; otherwise start as the icon rail.
const readCollapsed = () => {
  try {
    const saved = window.localStorage.getItem(COLLAPSE_KEY);
    if (saved === '1' || saved === '0') return saved === '1';
  } catch { /* ignore */ }
  return true;
};

// Sub-navigation strips use the same bordered pill as every other tab.
const stripTabClass = (active) => tabChipClass(active);

export function AppHeader({ user, unreadNotifs, customNav, activeCustomNav, onCustomNavChange, headerActions, hideNav = false, backTo = null }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { isDark, toggleTheme } = useTheme();
  const branding = useBranding();
  const appName = branding.app_name;
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // Embedded mode: hosted inside Finance Board (or another) iframe.
  // - `?embedded=1` alone → render nothing (parent already has its own header).
  // - `?embedded=1&navRole=<role>` → render a slim sub-nav strip using that role's
  //   ROLE_NAV (e.g. show Cashbook/Approvals/Expense for super_admin viewing
  //   /accounts-board through the Finance Board's Accounts tab).
  // - Defense-in-depth: if we are inside an iframe (window.parent !== window)
  //   but the embedded=1 flag was somehow lost (e.g. internal navigate() without
  //   query-string preservation), still suppress the full header — render nothing.
  //   This eliminates the "double header" bug seen on the Super Admin Finance Board.
  let embedded = false;
  let navRole = null;
  if (typeof window !== 'undefined') {
    const qs = new URLSearchParams(window.location.search);
    let inIframe = false;
    try { inIframe = window.self !== window.top; } catch { inIframe = true; }
    if (qs.get('embedded') === '1' || inIframe) {
      embedded = true;
      navRole = qs.get('navRole');
    }
  }

  const handleLogout = async () => {
    try { await axios.post(`${API}/auth/logout`, {}, { withCredentials: true }); } catch {}
    // Clear auth cache
    if (window.__clearAuthCache) window.__clearAuthCache();
    navigate(user?.role === 'client' ? clientSignInUrl() : '/login', { replace: true });
  };

  // While the user object is loading on a page, fall back to the cached
  // user from sessionStorage so the nav renders instantly. Avoids the
  // "empty header on /hr-portal until /auth/me resolves" flash.
  let effectiveUser = user;
  if (!effectiveUser && typeof window !== 'undefined') {
    try {
      const raw = sessionStorage.getItem('mhu_user_cache');
      if (raw) effectiveUser = JSON.parse(raw);
    } catch { /* ignore */ }
  }
  // Pages that already load notifications pass their own count; every other page
  // gets it from the hook.
  const fetchedUnread = useUnreadNotifications(effectiveUser?.user_id, !embedded && unreadNotifs === undefined);
  const unreadCount = unreadNotifs ?? fetchedUnread;
  const unreadLabel = unreadCount > 99 ? '99+' : unreadCount;
  const role = effectiveUser?.role;
  const severalRoles = hasSeveralRoles(effectiveUser);
  const navItems = severalRoles ? combinedNav(effectiveUser, ROLE_NAV) : (ROLE_NAV[role] || []);
  // The badge names the main role; the others show as a count, listed on hover.
  const roleSuffix = severalRoles ? ` +${heldRoles(effectiveUser).length - 1}` : '';
  const allRoles = heldRoles(effectiveUser).map(displayRole).join(', ');
  const currentPath = location.pathname;
  const currentSearch = location.search || '';
  const moduleKey = getModuleKey(currentPath, role);
  const subMenus = ROLE_SUB_MENUS[role];
  const subItems = moduleKey && subMenus ? subMenus[moduleKey] : null;
  const hasCustomNav = customNav && customNav.length > 0;

  const isMainActive = (path) => {
    if (subMenus) {
      const mk = getModuleKey(currentPath, role);
      // Pages outside every module (e.g. /finance-board) match their own item below.
      if (mk) return mk === path;
    }
    // If path contains query string (e.g. ?tab=cashbook), match full path+search
    if (path.includes('?')) {
      return (currentPath + currentSearch) === path;
    }
    // If current URL has a query string but nav item doesn't, this nav is NOT active
    // (prevents e.g. /accounts-board from matching when user is on /accounts-board?tab=approvals)
    // With several roles the board has one entry, so it stays active on the board's own tabs.
    if (currentSearch && path === currentPath) {
      return severalRoles && !navItems.some((i) => i.path === currentPath + currentSearch);
    }
    if (path === currentPath) return true;
    if (path !== '/' && currentPath.startsWith(path)) return true;
    return false;
  };

  const isSubActive = (path) => currentPath === path || currentPath.startsWith(path + '/');

  // For super_admin, never let a page's customNav replace the main top nav.
  // Instead, render the customNav as a sub-strip below — this way Super Admin's
  // shell (Finance Board · Planning · Marketing · HR · Users · …) is always
  // visible no matter which inner page they're on. Same for a person with several
  // roles: their sidebar is the way to their other boards.
  const customNavAsSub = (role === 'super_admin' || severalRoles) && hasCustomNav;
  const showMainNav = !hasCustomNav || customNavAsSub;

  // Sidebar entries: a page's customNav replaces the role nav (except for
  // super_admin, see above); a role nav is only shown when it has >1 entry.
  const sidebarItems = hasCustomNav && !customNavAsSub
    ? customNav.map((item) => ({
        key: item.value,
        label: item.label,
        icon: iconFor(item),
        testid: `nav-${item.value.replace(/_/g, '-')}`,
        active: activeCustomNav === item.value,
        badge: item.badge > 0 ? item.badge : 0,
        onSelect: () => onCustomNavChange?.(item.value),
      }))
    : (showMainNav && navItems.length > 1 ? navItems.map((item) => {
        const children = subMenus?.[item.path];
        return {
          key: item.path,
          path: item.path,
          label: item.label,
          icon: iconFor(item),
          testid: `nav-${item.label.toLowerCase().replace(/\s/g, '-')}`,
          active: isMainActive(item.path),
          onSelect: () => navigate(item.path),
          children: children && children.length > 1 ? children : null,
        };
      }) : []);
  const hasSidebar = !embedded && !hideNav && sidebarItems.length > 0;
  // When the active module's sub-pages are listed in the expanded sidebar,
  // the horizontal sub-nav strip is only needed below the desktop breakpoint.
  const moduleInSidebar = hasSidebar && !collapsed && sidebarItems.some((i) => i.path === moduleKey && i.children);

  const activeMain = navItems.find((i) => isMainActive(i.path));
  const activeSub = subItems ? subItems.find((i) => isSubActive(i.path)) : null;
  const activeCustom = hasCustomNav ? customNav.find((i) => i.value === activeCustomNav) : null;
  const pageTitle = activeCustom?.label || activeSub?.label || activeMain?.label || titleFromPath(currentPath) || 'Home';
  const pageParent = activeMain && activeMain.label !== pageTitle ? activeMain.label : displayRole(role);
  const userName = effectiveUser?.name || '';
  const initials = initialsOf(userName) || <UserCircle className="h-4 w-4" />;
  const goHome = () => navigate(navItems[0]?.path || '/dashboard');
  // backTo is a path, or -1 for the previous page. With no previous page in the
  // app (opened from a link or a new tab), -1 goes to the role's home instead.
  const goBack = () => {
    if (backTo === -1 && !(window.history.state?.idx > 0)) goHome();
    else navigate(backTo);
  };

  // Offset the page for the fixed desktop sidebar (see index.css). Removal is
  // deferred so a page → page navigation (old header unmounts, new one
  // mounts in the same commit) doesn't make the layout jump.
  useLayoutEffect(() => {
    if (!hasSidebar) return undefined;
    const root = document.documentElement;
    clearTimeout(window.__appShellRelease);
    root.classList.add('has-app-sidebar');
    return () => {
      window.__appShellRelease = setTimeout(() => root.classList.remove('has-app-sidebar'), 0);
    };
  }, [hasSidebar]);

  useLayoutEffect(() => {
    if (embedded) return;
    document.documentElement.classList.toggle('app-sidebar-collapsed', collapsed);
  }, [collapsed, embedded]);

  const toggleCollapsed = () => {
    const next = !collapsed;
    setCollapsed(next);
    try { window.localStorage.setItem(COLLAPSE_KEY, next ? '1' : '0'); } catch { /* ignore */ }
  };

  if (embedded) {
    const embeddedNav = navRole ? (ROLE_NAV[navRole] || []) : [];
    if (embeddedNav.length === 0) return null;
    const currentFull = location.pathname + (location.search || '');
    const isEmbedActive = (path) => {
      // Strip the embedded= and navRole= params before comparing
      const target = path.includes('?')
        ? `${path}${path.includes('&') ? '&' : '&'}embedded=1&navRole=${navRole}`
        : `${path}?embedded=1&navRole=${navRole}`;
      // Loose match — strip query and compare base path + tab param if present
      const [tp, tq] = target.split('?');
      const [cp, cq] = currentFull.split('?');
      if (tp !== cp) return false;
      const tparams = new URLSearchParams(tq || '');
      const cparams = new URLSearchParams(cq || '');
      // Compare sub too — Cashbook and Expense share tab=cashbook
      return tparams.get('tab') === cparams.get('tab')
        && (tparams.get('sub') || '') === (cparams.get('sub') || '');
    };
    return (
      <div className="sticky top-0 z-40 border-b border-border bg-background/90 px-3 backdrop-blur-md lg:px-8" data-testid="embedded-sub-nav">
        <nav className="flex items-center gap-2 overflow-x-auto py-2.5 scrollbar-hide">
          {embeddedNav.map((item) => {
            // Preserve embedded flags when navigating between sub-nav items
            const sep = item.path.includes('?') ? '&' : '?';
            const target = `${item.path}${sep}embedded=1&navRole=${navRole}`;
            return (
              <button
                key={item.path}
                data-testid={`embed-nav-${item.label.toLowerCase().replace(/\s/g, '-')}`}
                onClick={() => navigate(target)}
                className={stripTabClass(isEmbedActive(item.path))}
              >
                {item.label}
              </button>
            );
          })}
        </nav>
      </div>
    );
  }

  // ── Sidebar building blocks (desktop rail + mobile drawer) ──
  // In the mobile drawer the Sheet's close (X) button sits in the top-right
  // corner, so the brand row keeps extra right padding to stay clear of it.
  const renderBrand = (rail, withTestId, inDrawer = false) => (
    <div className={`flex h-[76px] shrink-0 items-center ${rail ? 'justify-center' : inDrawer ? 'pl-5 pr-14' : 'px-5'}`}>
      <button
        type="button"
        onClick={() => { goHome(); setDrawerOpen(false); }}
        className="flex min-w-0 items-center gap-3 rounded-xl text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        data-testid={withTestId ? 'header-brand' : undefined}
        title={rail ? appName : undefined}
      >
        <AppMark branding={branding} className="h-11 w-11 shrink-0 rounded-[12px] shadow-brand" />
        {!rail && (
          <span className="line-clamp-2 min-w-0 text-[15px] font-bold leading-tight tracking-tight text-sidebar-strong" title={appName} data-testid="sidebar-app-name">
            {appName}
          </span>
        )}
      </button>
    </div>
  );

  const renderRoleChip = () => (
    <div className="px-3 pb-2">
      <div className="flex items-center gap-2.5 rounded-xl bg-sidebar-accent px-3 py-2">
        <span className="live-dot h-1.5 w-1.5 bg-brand-400" />
        <span className="truncate text-[11px] font-semibold uppercase tracking-[0.1em] text-sidebar-accent-foreground" title={allRoles}>{roleLabel(role)}{roleSuffix}</span>
      </div>
    </div>
  );

  const sectionLabel = (text) => (
    <p className="px-3 pb-2 pt-1 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-sidebar-muted">{text}</p>
  );

  // Active item: brick-tinted tile, light-brick label and a brick accent bar
  // on its left edge (labelled sidebar only).
  const navButtonClass = (active, rail) =>
    `group relative flex items-center rounded-xl text-[13.5px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/60 ${
      rail ? 'mx-auto h-11 w-11 justify-center' : 'w-full gap-3 px-3 py-2.5'
    } ${
      active
        ? `bg-sidebar-accent font-semibold text-sidebar-accent-foreground ${rail ? '' : "before:absolute before:left-0 before:top-1/2 before:h-5 before:w-[3px] before:-translate-y-1/2 before:rounded-r-full before:bg-primary before:content-['']"}`
        : 'font-medium text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong'
    }`;

  const navIconClass = (active) =>
    `h-[19px] w-[19px] shrink-0 ${active ? 'text-brand-400' : 'text-sidebar-muted group-hover:text-sidebar-strong'}`;

  const renderNav = (inDrawer) => {
    const rail = collapsed && !inDrawer;
    const close = () => { if (inDrawer) setDrawerOpen(false); };
    return (
      <nav
        className={`min-h-0 flex-1 overflow-y-auto py-3 scrollbar-hide ${rail ? 'space-y-2 px-2' : 'space-y-1 px-3'}`}
        data-testid={inDrawer ? 'drawer-nav' : 'header-nav'}
      >
        {!rail && sectionLabel('Workspace')}
        {sidebarItems.map((item) => {
          const Icon = item.icon;
          const showChildren = item.active && item.children && !rail;
          const button = (
            <button
              type="button"
              data-testid={inDrawer ? `drawer-${item.testid}` : item.testid}
              onClick={() => { item.onSelect(); close(); }}
              aria-current={item.active ? 'page' : undefined}
              className={navButtonClass(item.active, rail)}
            >
              <Icon className={navIconClass(item.active)} />
              {rail ? <span className="sr-only">{item.label}</span> : <span className="truncate">{item.label}</span>}
              {item.badge > 0 && (rail ? (
                <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-red-500 ring-2 ring-sidebar" aria-hidden="true" />
              ) : (
                <span className="ml-auto shrink-0 rounded-full bg-red-500 px-1.5 text-[10px] font-semibold leading-[18px] text-white">{item.badge}</span>
              ))}
            </button>
          );
          return (
            <div key={item.key}>
              {rail ? (
                <Tooltip>
                  <TooltipTrigger asChild>{button}</TooltipTrigger>
                  <TooltipContent side="right" sideOffset={10}>{item.label}</TooltipContent>
                </Tooltip>
              ) : button}
              {showChildren && (
                <div className="mb-2 ml-[22px] mt-1 space-y-0.5 border-l border-sidebar-border pl-3">
                  {item.children.map((child) => {
                    const childActive = isSubActive(child.path);
                    return (
                      <button
                        type="button"
                        key={child.path}
                        data-testid={`${inDrawer ? 'drawer-' : ''}sidenav-${child.label.toLowerCase().replace(/\s/g, '-')}`}
                        onClick={() => { navigate(child.path); close(); }}
                        className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                          childActive ? 'bg-sidebar-hover font-semibold text-sidebar-strong' : 'text-sidebar-foreground hover:bg-sidebar-hover hover:text-sidebar-strong'
                        }`}
                      >
                        <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${childActive ? 'bg-brand-400' : 'bg-sidebar-muted/60'}`} />
                        <span className="truncate">{child.label}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}

        {inDrawer && (
          <div className="pt-5">
            {sectionLabel('Account')}
            <button type="button" onClick={() => { navigate('/notifications'); close(); }} className={navButtonClass(currentPath === '/notifications', false)} data-testid="drawer-notifications">
              <Bell className={navIconClass(currentPath === '/notifications')} />
              <span className="flex-1 text-left">Notifications</span>
              {unreadCount > 0 && <span className="rounded-full bg-red-500 px-1.5 text-[10px] font-semibold text-white">{unreadLabel}</span>}
            </button>
            <button type="button" onClick={() => { navigate('/profile'); close(); }} className={navButtonClass(currentPath === '/profile', false)} data-testid="drawer-profile">
              <UserCircle className={navIconClass(currentPath === '/profile')} />
              <span>Profile</span>
            </button>
          </div>
        )}
      </nav>
    );
  };

  const renderFooter = (inDrawer) => {
    const rail = collapsed && !inDrawer;
    const avatar = (
      <button
        type="button"
        onClick={() => { navigate('/profile'); if (inDrawer) setDrawerOpen(false); }}
        title="Profile"
        aria-label="Profile"
        className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-primary text-[13px] font-bold tracking-wide text-primary-foreground shadow-brand transition-transform hover:scale-[1.04] focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-primary/30"
      >
        {initials}
      </button>
    );
    const logout = (
      <button
        type="button"
        onClick={handleLogout}
        title="Log out"
        aria-label="Log out"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-sidebar-muted transition-colors hover:bg-red-500/15 hover:text-red-400"
        data-testid={inDrawer ? 'drawer-logout' : 'header-logout'}
      >
        <LogOut className="h-[18px] w-[18px]" />
      </button>
    );
    // Desktop sidebar: the profile card lives in the header (right of the
    // notifications bell), so the sidebar foot only keeps the collapse toggle.
    if (!inDrawer) {
      return (
        <div className={`shrink-0 pb-4 pt-3 ${rail ? 'px-2' : 'px-3'}`}>
          <button
            type="button"
            onClick={toggleCollapsed}
            className={`flex w-full items-center gap-2 rounded-lg py-1.5 text-xs font-medium text-sidebar-muted transition-colors hover:bg-sidebar-hover hover:text-sidebar-strong ${rail ? 'justify-center' : 'px-3'}`}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            data-testid="sidebar-collapse-toggle"
          >
            {collapsed ? <ChevronsRight className="h-4 w-4" /> : <><ChevronsLeft className="h-4 w-4" /> Collapse</>}
          </button>
        </div>
      );
    }
    return (
      <div className={`shrink-0 pb-4 pt-3 ${rail ? 'px-2' : 'px-3'}`}>
        {rail ? (
          <div className="flex flex-col items-center gap-3">
            {avatar}
            <p className="sr-only" data-testid="header-username">{userName}</p>
            {logout}
          </div>
        ) : (
          <div className="flex items-center gap-3 rounded-2xl border border-sidebar-border p-2">
            {avatar}
            <div className="min-w-0 flex-1 leading-tight">
              <p className="truncate text-sm font-semibold text-sidebar-strong" data-testid={inDrawer ? 'drawer-username' : 'header-username'}>{userName}</p>
              <p className="truncate text-[11px] capitalize text-sidebar-muted" title={allRoles}>{displayRole(role)}{roleSuffix}</p>
            </div>
            {logout}
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      {hasSidebar && createPortal(
        <aside
          className="fixed inset-y-0 left-0 z-40 hidden flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground lg:flex"
          style={{ width: 'var(--app-sidebar-w)' }}
          data-testid="app-sidebar"
        >
          <TooltipProvider delayDuration={120}>
            {renderBrand(collapsed, true)}
            {!collapsed && renderRoleChip()}
            {renderNav(false)}
            {renderFooter(false)}
          </TooltipProvider>
        </aside>,
        document.body
      )}

      {hasSidebar && (
        <Sheet open={drawerOpen} onOpenChange={setDrawerOpen}>
          <SheetContent
            side="left"
            className="flex w-[288px] flex-col gap-0 border-sidebar-border bg-sidebar p-0 text-sidebar-foreground sm:max-w-[288px]"
          >
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <SheetDescription className="sr-only">Main navigation</SheetDescription>
            {renderBrand(false, false, true)}
            {renderRoleChip()}
            {renderNav(true)}
            {renderFooter(true)}
          </SheetContent>
        </Sheet>
      )}

      <div className="sticky top-0 z-50">
        <header data-testid="app-header" className="border-b border-border bg-background/90 backdrop-blur-md supports-[backdrop-filter]:bg-background/80">
          <div className={`flex h-14 items-center gap-2 px-3 sm:px-4 lg:px-8 ${hasSidebar ? 'lg:h-[76px]' : ''}`}>
            {/* Left: menu (mobile) · brand (when there is no sidebar) · Back · page title */}
            <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
              {hasSidebar && (
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setDrawerOpen(true)}
                  className="h-9 w-9 shrink-0 lg:hidden"
                  aria-label="Open menu"
                  data-testid="header-menu-btn"
                >
                  <Menu className="h-5 w-5" />
                </Button>
              )}
              <div
                className={`flex cursor-pointer items-center gap-2.5 ${backTo ? 'shrink-0' : "h-9 min-w-0 flex-wrap content-start overflow-hidden before:-mr-2.5 before:h-9 before:w-0 before:content-['']"} ${hasSidebar ? 'lg:hidden' : ''}`}
                onClick={goHome}
                data-testid={hasSidebar ? 'header-brand-mobile' : 'header-brand'}
              >
                <AppMark branding={branding} className="h-8 w-8 shrink-0" />
                <div className={`leading-tight ${backTo ? 'hidden min-w-0 sm:block' : 'min-w-[3.25rem] flex-1'}`}>
                  <span className="block max-w-[11rem] truncate text-[15px] font-bold tracking-tight text-foreground sm:max-w-[18rem]" title={appName}>{appName}</span>
                  <span className="block truncate text-[10px] font-semibold uppercase tracking-[0.12em] text-primary-strong">
                    {roleLabel(role)}{roleSuffix}
                  </span>
                </div>
              </div>
              {backTo && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={goBack}
                  className="h-8 shrink-0 gap-1 rounded-full px-3 text-xs"
                  data-testid="app-header-back-btn"
                >
                  <ArrowLeft className="h-3.5 w-3.5" /> Back
                </Button>
              )}
              {hasSidebar && (
                <div className="hidden min-w-0 overflow-hidden lg:block">
                  <p className={`${headerActions ? 'hidden xl:flex' : 'flex'} min-w-0 items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground`}>
                    <span className="truncate">{pageParent}</span>
                    <span className="h-1 w-1 shrink-0 rounded-full bg-ink-300" aria-hidden="true" />
                    <span className="shrink-0 text-primary-strong" data-testid="header-financial-year">Financial Year {financialYear()}</span>
                  </p>
                  <h1 className="mt-0.5 truncate text-[22px] font-bold leading-tight tracking-tight text-foreground" data-testid="header-page-title">{pageTitle}</h1>
                </div>
              )}
            </div>

            {/* Right: lookup · page actions · theme · notifications · profile */}
            <div className="flex shrink-0 items-center gap-0.5 min-[375px]:gap-1 sm:gap-2">
              <TrialChip user={effectiveUser} />
              {role === 'super_admin' && <USBLookupBar />}
              {headerActions}
              {(headerActions || role === 'super_admin') && <div className="mx-1 hidden h-6 w-px bg-border sm:block" />}
              <AttendanceClock role={role} compact={!!headerActions} />
              <Button
                variant="ghost"
                size="icon"
                onClick={toggleTheme}
                className="h-8 w-8 rounded-full text-muted-foreground hover:text-foreground max-[359px]:hidden sm:h-9 sm:w-9"
                data-testid="header-theme-toggle"
                title={isDark ? 'Switch to light mode' : 'Switch to dark mode'}
                aria-label="Toggle theme"
              >
                {isDark ? <Sun className="h-[18px] w-[18px]" /> : <Moon className="h-[18px] w-[18px]" />}
              </Button>
              <Button
                variant="ghost"
                size="icon"
                onClick={() => navigate('/notifications')}
                className="relative h-8 w-8 rounded-full text-muted-foreground hover:text-foreground sm:h-9 sm:w-9"
                data-testid="header-notifications"
                aria-label={unreadCount > 0 ? `Notifications, ${unreadCount} unread` : 'Notifications'}
              >
                <Bell className="h-[18px] w-[18px]" />
                {unreadCount > 0 && (
                  <span className="absolute right-0.5 top-0.5 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-semibold text-white ring-2 ring-background">{unreadLabel}</span>
                )}
              </Button>
              {/* Mobile / tablet: avatar only (full card is in the drawer). */}
              <button
                type="button"
                onClick={() => navigate('/profile')}
                className="ml-0.5 flex h-9 w-9 items-center justify-center rounded-full bg-primary text-xs font-bold text-primary-foreground transition-transform hover:scale-[1.04] focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-primary/30 lg:hidden"
                data-testid="header-profile"
                title="Profile"
                aria-label="Profile"
              >
                {initials}
              </button>
              {/* Desktop: profile card — avatar · name · role · logout */}
              <div className="ml-1 hidden items-center gap-2.5 rounded-2xl border border-border bg-card py-1.5 pl-1.5 pr-1 lg:flex" data-testid="header-profile-card">
                <button
                  type="button"
                  onClick={() => navigate('/profile')}
                  className="flex min-w-0 items-center gap-2.5 rounded-xl text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
                  title="Profile"
                  aria-label="Profile"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold tracking-wide text-primary-foreground shadow-brand">
                    {initials}
                  </span>
                  <span className="min-w-0 max-w-[10rem] leading-tight">
                    <span className="block truncate text-sm font-semibold text-foreground" data-testid="header-username">{userName}</span>
                    <span className="block truncate text-[11px] capitalize text-muted-foreground" title={allRoles}>{displayRole(role)}{roleSuffix}</span>
                  </span>
                </button>
                <button
                  type="button"
                  onClick={handleLogout}
                  title="Log out"
                  aria-label="Log out"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-red-500/10 hover:text-red-600"
                  data-testid="header-logout"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            </div>
          </div>
        </header>

        {/* Sub-navigation strip — for super_admin we surface the page's customNav
            here so the Super Admin shell stays visible at the top. */}
        {!hideNav && customNavAsSub && customNav && customNav.length > 0 && (
          <div className="border-b border-border bg-background/90 px-3 backdrop-blur-md sm:px-4 lg:px-8" data-testid="sub-nav">
            <div className="flex items-center gap-2 overflow-x-auto py-2.5 scrollbar-hide">
              {customNav.map((item) => (
                <button
                  key={item.value}
                  data-testid={`subnav-${item.value.replace(/_/g, '-')}`}
                  onClick={() => onCustomNavChange?.(item.value)}
                  className={stripTabClass(activeCustomNav === item.value)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Module sub-pages (roles with sub-menus). On desktop these live in the
            expanded sidebar, so the strip is only needed on smaller screens. */}
        {!hideNav && !hasCustomNav && subItems && subItems.length > 1 && (
          <div className={`border-b border-border bg-background/90 px-3 backdrop-blur-md sm:px-4 lg:px-8 ${moduleInSidebar ? 'lg:hidden' : ''}`} data-testid="sub-nav">
            <div className="flex items-center gap-2 overflow-x-auto py-2.5 scrollbar-hide">
              {subItems.map((item) => (
                <button
                  key={item.path}
                  data-testid={`subnav-${item.label.toLowerCase().replace(/\s/g, '-')}`}
                  onClick={() => navigate(item.path)}
                  className={stripTabClass(isSubActive(item.path))}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
