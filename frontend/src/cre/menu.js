/**
 * The menu, built from the company's workspace (Creation). Used by the real menu (Shell) and by
 * Creation's live preview, so the preview is exactly what the team will see.
 */
import {
  ArrowRightLeft, BadgeCheck, Banknote, Briefcase, Building2, Calculator, CalendarClock, CalendarDays, ClipboardList, FileCheck, FileText,
  Hammer, Handshake, HardHat, Headset, Home, IndianRupee, Landmark, LayoutDashboard, ReceiptText, Settings2, ShieldCheck, Star, Target,
  Users, Wallet, Wand2,
} from 'lucide-react';

/** Icons a section can have (backend/cre/workspace.py keeps the same names). */
export const ICONS = {
  LayoutDashboard, CalendarClock, FileText, HardHat, Landmark, ArrowRightLeft, ClipboardList, Building2, ReceiptText, Users, ShieldCheck,
  Settings2, Wand2, Wallet, Banknote, IndianRupee, Calculator, Handshake, Home, Hammer, CalendarDays, BadgeCheck, FileCheck, Headset,
  Briefcase, Star, Target,
};

// Where each section lives. `need`: one of these permissions shows it (the server checks again).
export const PLACES = {
  dashboard: { to: '/', end: true, icon: 'LayoutDashboard' },
  payments: { to: '/payments', icon: 'CalendarClock', need: ['payments.view'] },
  estimates: { to: '/estimates', icon: 'FileText', need: ['estimates.view'] },
  precon: { to: '/pre-construction', icon: 'HardHat', need: ['precon.update', 'payments.view', 'estimates.view'] },
  cheques: { to: '/cheques', icon: 'Landmark', need: ['payments.view'] },
  transfers: { to: '/transfers', icon: 'ArrowRightLeft', need: ['transfers.request', 'transfers.receive', 'transfers.approve'] },
  additions: { to: '/additional-costs', icon: 'ClipboardList', need: ['payments.view', 'additions.edit'] },
  projects: { to: '/projects', icon: 'Building2', need: ['payments.view', 'estimates.view', 'projects.create', 'precon.update'] },
  collections: { to: '/collections', icon: 'ReceiptText', need: ['payments.view'], manage: true },
  people: { to: '/people', icon: 'Users', need: ['users.manage'], manage: true },
  audit: { to: '/audit', icon: 'ShieldCheck', need: ['audit.view'], manage: true },
  settings: { to: '/settings', icon: 'Settings2', need: ['settings.manage'], manage: true },
  creation: { to: '/creation', icon: 'Wand2', need: ['workspace.design'] },
};

const STANDARD = [
  ['dashboard', 'Dashboard'], ['payments', 'Payment Schedule'], ['estimates', 'Final Estimate'], ['precon', 'Pre-Construction'],
  ['cheques', 'Cheque Management'], ['transfers', 'DT Requests'], ['additions', 'Additional Costs'], ['projects', 'Projects'],
  ['collections', 'Collections'], ['people', 'People'], ['audit', 'Audit log'], ['settings', 'Settings'], ['creation', 'Creation'],
].map(([key, label]) => ({ key, label, icon: PLACES[key].icon, enabled: true }));

export const iconOf = (name, fallback = 'ClipboardList') => ICONS[name] || ICONS[fallback];

/** [{ title, items }] for the menu. Dashboard and Creation come first; the rest follow the company's order. */
export function buildMenu(sections, can = () => true) {
  const list = sections?.length ? sections : STANDARD;
  const item = (s) => ({ id: s.key, to: PLACES[s.key].to, end: PLACES[s.key].end, label: s.label, icon: iconOf(s.icon, PLACES[s.key].icon) });
  const allowed = (s) => s.enabled && PLACES[s.key] && (!PLACES[s.key].need || PLACES[s.key].need.some(can));
  const top = ['dashboard', 'creation'].map((k) => list.find((s) => s.key === k)).filter((s) => s && allowed(s)).map(item);
  const work = [];
  const manage = [];
  list.filter((s) => allowed(s) && !['dashboard', 'creation'].includes(s.key)).forEach((s) => (PLACES[s.key].manage ? manage : work).push(item(s)));
  return [{ title: 'Work', items: [...top, ...work] }, { title: 'Manage', items: manage }].filter((g) => g.items.length);
}
