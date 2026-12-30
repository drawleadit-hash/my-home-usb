import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';

/**
 * First parts of addresses the app uses itself. Any other first part is a company's own
 * address: /pre-sale/ram-builders/leads. The same list is in backend/presale/plans.py.
 */
export const RESERVED = new Set([
  'login', 'signup', 'verify', 'forgot', 'reset', 'plans', 'trial-ended', 'leads', 'follow-ups', 'visits',
  'estimates', 'rates', 'proposals', 'quotations', 'reports', 'people', 'audit', 'settings', 'account',
  'api', 'static', 'admin', 'saas-admin', 'pre-sale', 'company', 'help', 'app', 'www', 'creation',
]);
const first = (window.location.pathname.split('/')[2] || '').toLowerCase();
/** The company address in this page's URL, or ''. */
export const SLUG = first && !RESERVED.has(first) && /^[a-z0-9-]{1,40}$/.test(first) ? first : '';
/** Pages live under this path. The product has its own login, kept in its own cookie. */
export const ROOT = '/pre-sale';
/** The sign-up page also opens at /login/signup, from the login page of the ERP. */
export const FROM_LOGIN = /^\/login\/signup\/?$/.test(window.location.pathname);
export const BASE = FROM_LOGIN ? '/login' : SLUG ? `${ROOT}/${SLUG}` : ROOT;

/**
 * The plan chosen on the public site (?plan=growth on the sign-up or sign-in address). It is
 * kept for this tab through sign-up, sign-in and the move to the company's address, and the
 * Plans page offers it first. The server still decides: a trial starts only once.
 */
const PLAN_KEY = 'presale:plan';
const PLAN_KEYS = ['starter', 'growth', 'business'];
export function rememberPlan(key) {
  if (PLAN_KEYS.includes(key)) { try { sessionStorage.setItem(PLAN_KEY, key); } catch { /* private mode */ } }
}
export function chosenPlan() {
  try { const key = sessionStorage.getItem(PLAN_KEY); return PLAN_KEYS.includes(key) ? key : ''; } catch { return ''; }
}
export function forgetPlan() {
  try { sessionStorage.removeItem(PLAN_KEY); } catch { /* private mode */ }
}

let startingTrial;
export function startTrial() {
  if (!startingTrial) {
    startingTrial = api.post('/plan', { plan: chosenPlan() || 'growth' })
      .then(({ data }) => {
        forgetPlan();
        openCompany(data.slug);
      })
      .catch((error) => {
        startingTrial = null;
        throw error;
      });
  }
  return startingTrial;
}

/** Opens the same page under the company's own address (a full load: the router's base changes). */
export function openCompany(slug, inner = '/') {
  window.location.replace(`${ROOT}/${slug}${inner === '/' ? '' : inner}`);
}

// On a real server the pages and the API have the same address.
const server = process.env.NODE_ENV === 'production' ? '' : process.env.REACT_APP_BACKEND_URL || '';
export const API = `${server}/api/pre-sale`;
export const api = axios.create({ baseURL: API, withCredentials: true });

const SIGN_IN_AGAIN = 'presale:sign-in-again';
export const onSignInAgain = (fn) => {
  window.addEventListener(SIGN_IN_AGAIN, fn);
  return () => window.removeEventListener(SIGN_IN_AGAIN, fn);
};
api.interceptors.response.use((res) => res, (error) => {
  const code = error.response?.data?.detail?.code;
  const again = ['must_change_password', 'choose_plan', 'trial_over'].includes(code);
  if ((error.response?.status === 401 || again) && !error.config?.quiet) {
    window.dispatchEvent(new Event(SIGN_IN_AGAIN));
  }
  return Promise.reject(error);
});

/** Loads one address. The old data stays on the screen while it loads again. */
export function useLoad(url, params) {
  const [state, setState] = useState({ data: null, error: null, loading: !!url });
  const call = useRef(0);
  const query = JSON.stringify(params || {});
  const load = useCallback(async () => {
    if (!url) return;
    call.current += 1;
    const mine = call.current;
    setState((s) => ({ ...s, loading: true }));
    try {
      const { data } = await api.get(url, { params: JSON.parse(query) });
      if (mine === call.current) setState({ data, error: null, loading: false });
    } catch (error) {
      if (mine === call.current) setState((s) => ({ data: s.data, error, loading: false }));
    }
  }, [url, query]);
  useEffect(() => { setState({ data: null, error: null, loading: !!url }); }, [url]);
  useEffect(() => {
    load();
    return () => { call.current += 1; };
  }, [load]);
  return { ...state, reload: load };
}

/** Runs one action at a time, with a busy flag and an error message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const run = useCallback(async (work, done) => {
    if (running.current) return undefined;
    running.current = true;
    setBusy(true);
    try {
      const result = await work();
      if (done) toast.success(done);
      return result === undefined ? true : result;
    } catch (error) {
      showError(error);
      return undefined;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }, []);
  return [run, busy];
}

/** Gives the text a moment later, so that a search does not start on every key. */
export function useSlow(value, ms = 300) {
  const [slow, setSlow] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return slow;
}

export function saveFile(content, name, type = 'text/csv;charset=utf-8') {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

export async function download(url, params) {
  try {
    const res = await api.get(url, { responseType: 'blob', params });
    const name = /filename="([^"]+)"/.exec(res.headers['content-disposition'] || '')?.[1] || 'file';
    saveFile(res.data, name);
  } catch (error) {
    // The reason came as a file too: read it, so it can be shown.
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()); } catch { /* keep it */ }
    }
    throw error;
  }
}

/** The reason in plain words, for any failed call. */
export function errorText(error, fallback = 'Something went wrong. Please try again.') {
  if (!error?.response) return error?.message && !error.isAxiosError ? error.message : 'Cannot reach the server. Check your internet and try again.';
  const detail = error.response.data?.detail;
  if (typeof detail === 'string') return detail;
  if (detail?.message) return detail.message;
  if (Array.isArray(detail) && detail[0]) {
    const field = [...(detail[0].loc || [])].reverse().find((part) => typeof part === 'string' && part !== 'body');
    const message = String(detail[0].msg || '').replace('Value error, ', '');
    return field ? `${field.replace(/_/g, ' ')}: ${message}` : message || fallback;
  }
  return fallback;
}

export const showError = (error) => toast.error(errorText(error));

/** The special code the server sent with an error. */
export const errorCode = (error) => error?.response?.data?.detail?.code;

// ==================== Numbers ====================

const whole = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const exact = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2, maximumFractionDigits: 2 });
const plain = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 3 });
export const rupees = (n) => whole.format(Number(n) || 0);
export const rupeesExact = (n) => exact.format(Number(n) || 0);
export const count = (n) => plain.format(Number(n) || 0);
/** ₹48.4 L, ₹1.25 Cr: for figures and boards. */
export function shortRupees(n) {
  const value = Number(n) || 0;
  const cut = (x) => x.toFixed(x >= 100 ? 0 : x >= 10 ? 1 : 2).replace(/\.?0+$/, '');
  if (Math.abs(value) >= 1e7) return `₹${cut(value / 1e7)} Cr`;
  if (Math.abs(value) >= 1e5) return `₹${cut(value / 1e5)} L`;
  return rupees(value);
}

// ==================== Dates, always in Indian time ====================

const IST = 'Asia/Kolkata';
const dayFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const stampFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: IST });
const clockFormat = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: IST });

/** "2026-12-16" -> "16 Dec 2026" */
export function dateText(day) {
  if (!day) return '';
  const value = new Date(`${String(day).slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(value.getTime()) ? String(day) : dayFormat.format(value);
}
/** A stored moment as an Indian date. */
export const stampDate = (moment) => (moment ? stampFormat.format(new Date(moment)) : '');
export const clockText = (moment) => (moment ? clockFormat.format(new Date(moment)) : '');
export const todayIst = () => new Date().toLocaleDateString('en-CA', { timeZone: IST });

export const when = (moment) => (moment ? `${stampDate(moment)}, ${clockText(moment)}` : '');
export const dayOnly = (moment) => stampDate(moment);
/** A stored moment for a date-and-time box, and back. */
export const toBox = (moment) => (moment ? new Date(moment).toLocaleString('sv-SE', { timeZone: 'Asia/Kolkata' }).slice(0, 16).replace(' ', 'T') : '');
export const fromBox = (text) => (text ? `${text.slice(0, 16)}:00+05:30` : '');
export const hourIst = () => Number(new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }).slice(0, 2));
export const inDays = (days, hour = 10) => `${new Date(Date.now() + days * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' })}T${String(hour).padStart(2, '0')}:00`;

export function ago(moment) {
  const minutes = Math.round((Date.now() - new Date(moment).getTime()) / 60000);
  if (minutes < 1) return 'now';
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} h ago`;
  if (minutes < 10080) return `${Math.floor(minutes / 1440)} d ago`;
  return stampDate(moment);
}

// ==================== Words and colours ====================

export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
/** "Growth plan · free trial, 12 days left" */
export function planText(plan) {
  if (!plan?.key) return '';
  if (plan.status === 'trial') return `${plan.name} plan · free trial, ${plural(plan.days_left, 'day')} left`;
  return { paid: `${plan.name} plan`, trial_over: `${plan.name} plan · trial ended` }[plan.status] || plan.name;
}
export const initials = (name) => (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');

// The two parts of the way of a lead. The server has the same lists (presale/stages.py).
export const PRESALE_STAGES = [
  ['new_lead', 'New Lead'], ['rnr', 'RNR'], ['new_rnr', 'New RNR Leads'], ['follow_up', 'Follow-up'],
  ['package_sent', 'Package Details Send'], ['appointment', 'Appointment Booked'], ['office_visit', 'Office Visit'],
];
export const SALE_STAGES = [
  ['new_appointment', 'New Appointment'], ['sale_office_visit', 'Office Visit'], ['sale_follow_up', 'Followup'],
  ['re_request', 'RE - Request'], ['re_planning', 'RE - Planning'], ['re_client', 'RE - Client'], ['land_visit', 'Client Land Visit'],
  ['projects_visit', 'Our Projects Visit'], ['deal_close', 'Deal Close'], ['accountant_approval', 'Accountant Approval'], ['revision', 'Revision'],
];
export const STAGES = [...PRESALE_STAGES, ...SALE_STAGES];
export const STAGE_NAMES = { ...Object.fromEntries(STAGES), won: 'Project Onboarded', lost: 'Lost' };
// Stages chosen with one click. Deal Close, the accountant and Revision have their own steps.
export const OWN_STEP = ['deal_close', 'accountant_approval', 'revision'];
export const TRACKS = {
  presale: { name: 'Pre-sale', title: 'Pre-Sales CRM', path: '/leads/pre-sale', stages: PRESALE_STAGES },
  sale: { name: 'Sale', title: 'Sales CRM', path: '/leads/sale', stages: SALE_STAGES },
};
export const trackOf = (lead) => lead.track || 'presale';
export const stageTone = (stage) => ({
  won: 'good', lost: 'bad', new_lead: 'quiet', new_appointment: 'quiet', accountant_approval: 'wait', revision: 'bad', deal_close: 'good',
}[stage] || 'info');
export const RATINGS = { hot: ['Hot', 'bad'], warm: ['Warm', 'wait'], cold: ['Cold', 'info'] };
export const DOC_STATUS = {
  draft: ['Draft', 'quiet'], submitted: ['Waiting for approval', 'wait'], approved: ['Approved', 'good'], sent: ['Sent', 'info'],
  accepted: ['Accepted', 'good'], rejected: ['Refused', 'bad'], superseded: ['Replaced', 'quiet'], not_selected: ['Not selected', 'quiet'],
};
export const PROJECT_TYPES = {
  new_house: 'New house', villa: 'Villa', apartment: 'Apartment building', commercial: 'Commercial building',
  renovation: 'Renovation', interior: 'Interior work', other: 'Other',
};
export const QUALITIES = [['basic', 'Basic'], ['standard', 'Standard'], ['premium', 'Premium'], ['luxury', 'Luxury']];
export const FOLLOW_KINDS = [['call', 'Call'], ['whatsapp', 'WhatsApp'], ['email', 'Email'], ['meeting', 'Meeting'], ['other', 'Other']];
/** The kinds a new follow-up can have (Creation can switch some off; old follow-ups keep theirs). */
export const FOLLOW_KINDS_ON = [...FOLLOW_KINDS];

// ==================== The company's own workspace (designed in Creation) ====================

/** The applied design: sections of the menu, stage colours. Filled by applyWorkspace. */
export const WORKSPACE = { version: 0, sections: [] };
export const STAGE_COLORS = {};
export const sectionOf = (key) => WORKSPACE.sections.find((s) => s.key === key);
/** Is the section on? Unknown sections (or no design yet) count as on, except the ones that start off. */
export const sectionOn = (key) => sectionOf(key)?.enabled ?? true;
export const sectionLabel = (key, fallback) => sectionOf(key)?.label || fallback;

/**
 * Puts the company's design into the shared lists above, so every page that already reads
 * them (lists, the board, the lead, the dashboard) shows the company's own names, order and
 * stages without changes of its own. Called by the session, and by Creation's preview.
 */
export function applyWorkspace(ws) {
  if (!ws) return;
  const fill = (list, rows) => list.splice(0, list.length, ...rows);
  const on = (rows) => rows.filter((r) => r.enabled).map((r) => [r.key, r.label]);
  fill(PRESALE_STAGES, on(ws.stages.presale));
  fill(SALE_STAGES, on(ws.stages.sale));
  fill(STAGES, [...PRESALE_STAGES, ...SALE_STAGES]);
  [...ws.stages.presale, ...ws.stages.sale, ...ws.stages.closed].forEach((r) => {
    STAGE_NAMES[r.key] = r.label;
    STAGE_COLORS[r.key] = r.color;
  });
  WORKSPACE.version = ws.version;
  fill(WORKSPACE.sections, ws.sections);
  TRACKS.presale.name = sectionLabel('presale', 'Pre-sale');
  TRACKS.sale.name = sectionLabel('sale', 'Sale');
  fill(FOLLOW_KINDS, ws.followup_kinds.map((k) => [k.key, k.label]));
  fill(FOLLOW_KINDS_ON, ws.followup_kinds.filter((k) => k.enabled).map((k) => [k.key, k.label]));
}
export const UNITS = ['sqft', 'sqm', 'cft', 'cum', 'rft', 'rmt', 'kg', 'ton', 'nos', 'set', 'ls', 'bag', 'litre', 'day', 'month'].map((u) => [u, u]);
export const nameOf = (pairs, key) => pairs.find(([k]) => k === key)?.[1] || key || '';

/** Adds permissions, with everything they need. */
export function give(have, keys, needs) {
  const set = new Set(have);
  keys.forEach((key) => { for (let k = key; k; k = needs[k]) set.add(k); });
  return [...set];
}

/** Takes permissions away, with everything that cannot work without them. */
export function take(have, keys, needs) {
  const set = new Set(have);
  const drop = [...keys];
  while (drop.length) {
    const gone = drop.pop();
    set.delete(gone);
    set.forEach((k) => { if (needs[k] === gone) drop.push(k); });
  }
  return [...set];
}
