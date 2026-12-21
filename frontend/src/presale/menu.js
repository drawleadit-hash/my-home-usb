/**
 * The menu, built from the company's workspace (Creation). Used by the real menu (Shell) and
 * by Creation's live preview, so the preview is exactly what the team will see.
 */
import {
  BarChart3, Briefcase, BriefcaseBusiness, Building2, Calculator, Calendar, CalendarClock, CalendarDays, ChartColumn, ClipboardList,
  FileText, Handshake, HardHat, Headset, Home, LayoutDashboard, LibraryBig, Map, MapPin, Phone, ReceiptText, Settings2, ShieldCheck,
  Star, Target, UserPlus, Users, Wand2,
} from 'lucide-react';

/** Icons a section can have (the server keeps the same list of names). */
export const ICONS = {
  LayoutDashboard, Headset, BriefcaseBusiness, CalendarClock, MapPin, Calculator, LibraryBig, FileText, ReceiptText, ChartColumn,
  Users, ShieldCheck, Settings2, Wand2, ClipboardList, Phone, Building2, HardHat, Handshake, Home, Target, Star, Briefcase,
  CalendarDays, Map, Calendar, BarChart3,
};

// Where each section lives. `need`: one of these permissions shows it (the server checks again).
// `tid`: the test id it always had, whatever the company calls it.
// `menu`: the menu's own words for a section, until the company gives it another name in Creation.
export const PLACES = {
  dashboard: { to: '/', end: true, icon: 'LayoutDashboard', tid: 'dashboard' },
  presale: { to: '/leads/pre-sale', icon: 'Headset', need: ['presale.view'], tid: 'pre-sale', lead: true },
  sale: { to: '/leads/sale', icon: 'BriefcaseBusiness', need: ['sale.view'], tid: 'sale', lead: true },
  followups: { to: '/follow-ups', icon: 'CalendarClock', tid: 'follow-ups' },
  visits: { to: '/visits', icon: 'MapPin', tid: 'site-visits' },
  estimates: { to: '/estimates', icon: 'Calculator', need: ['boq.view'], tid: 'boq-and-estimates' },
  rates: { to: '/rates', icon: 'LibraryBig', need: ['rates.manage'], tid: 'rate-library' },
  proposals: { to: '/proposals', icon: 'FileText', need: ['proposals.view'], tid: 'proposals' },
  quotations: { to: '/quotations', icon: 'ReceiptText', need: ['quotations.view'], tid: 'quotations' },
  reports: { to: '/reports', icon: 'ChartColumn', need: ['reports.view'], tid: 'reports', manage: true },
  people: { to: '/people', icon: 'Users', need: ['users.manage'], tid: 'people', manage: true, menu: { instead: 'People', label: 'Create user', icon: UserPlus } },
  audit: { to: '/audit', icon: 'ShieldCheck', need: ['audit.view'], tid: 'audit-log', manage: true },
  settings: { to: '/settings', icon: 'Settings2', need: ['settings.manage'], tid: 'settings', manage: true },
  creation: { to: '/creation', icon: 'Wand2', need: ['workspace.design'], tid: 'creation', pinned: true },
};

const STANDARD = [
  ['dashboard', 'Dashboard'], ['presale', 'Pre-sale'], ['sale', 'Sale'], ['followups', 'Follow-ups'], ['visits', 'Site visits'],
  ['estimates', 'BOQ and estimates', false], ['rates', 'Rate library', false], ['proposals', 'Proposals', false],
  ['quotations', 'Quotations', false], ['reports', 'Reports'], ['people', 'People'], ['audit', 'Audit log'], ['settings', 'Settings'],
  ['creation', 'Creation'],
].map(([key, label, enabled = true]) => ({ key, label, icon: PLACES[key].icon, enabled }));

export const iconOf = (name, fallback = 'ClipboardList') => ICONS[name] || ICONS[fallback];

/**
 * [{ title, items }] for the menu. Dashboard and Creation come first; Pre-sale and Sale sit
 * under "Leads" at the place of the first of them; the rest follow the company's order.
 */
export function buildMenu(sections, can = () => true) {
  const list = sections?.length ? sections : STANDARD;
  const item = (s) => {
    const place = PLACES[s.key];
    const own = place.menu?.instead === s.label ? place.menu : null;
    const icon = own && s.icon === place.icon ? own.icon : iconOf(s.icon, place.icon);
    return { id: s.key, to: place.to, end: place.end, label: own?.label || s.label, icon, tid: place.tid };
  };
  const allowed = (s) => s.enabled && PLACES[s.key] && (!PLACES[s.key].need || PLACES[s.key].need.some(can));
  const top = ['dashboard', 'creation'].map((k) => list.find((s) => s.key === k)).filter((s) => s && allowed(s)).map(item);
  const work = [];
  const manage = [];
  const leads = { id: 'leads', label: 'Leads', icon: ClipboardList, items: [] };
  list.filter((s) => allowed(s) && !['dashboard', 'creation'].includes(s.key)).forEach((s) => {
    if (PLACES[s.key].lead) {
      if (!leads.items.length) work.push(leads);
      leads.items.push(item(s));
    } else (PLACES[s.key].manage ? manage : work).push(item(s));
  });
  return [{ title: 'Work', items: [...top, ...work] }, { title: 'Manage', items: manage }].filter((g) => g.items.length);
}
