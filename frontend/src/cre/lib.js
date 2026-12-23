/**
 * Client Relations (CRE) at /client-relations: the address, the API, loading helpers and the
 * company's workspace. Numbers, dates and words are the same as Pre-Sales' (presale/lib.js).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { errorText } from '@/presale/lib';

export {
  ago, clockText, count, dateText, dayOnly, errorCode, errorText, hourIst, initials, nameOf, planText, plural, rupees, rupeesExact,
  saveFile, shortRupees, showError, stampDate, todayIst, toBox, fromBox, useSlow, when,
} from '@/presale/lib';

/** First parts of addresses the app uses itself; any other first part is a company's own address. Same list: backend/cre/plans.py */
export const RESERVED = new Set([
  'login', 'signup', 'forgot', 'reset', 'plans', 'trial-ended', 'projects', 'payments', 'estimates', 'pre-construction',
  'cheques', 'transfers', 'additional-costs', 'collections', 'people', 'audit', 'settings', 'account', 'creation',
  'estimate', 'api', 'static', 'admin', 'saas-admin', 'pre-sale', 'client-relations', 'company', 'help', 'app', 'www', 'portal',
]);
const first = (window.location.pathname.split('/')[2] || '').toLowerCase();
export const SLUG = first && !RESERVED.has(first) && /^[a-z0-9-]{1,40}$/.test(first) ? first : '';
export const ROOT = '/client-relations';
export const BASE = SLUG ? `${ROOT}/${SLUG}` : ROOT;
export const PRODUCT = 'Client Relations';

// ==================== The plan chosen on the public site ====================

const PLAN_KEY = 'cre:plan';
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
      .then(({ data }) => { forgetPlan(); openCompany(data.slug); })
      .catch((error) => { startingTrial = null; throw error; });
  }
  return startingTrial;
}

/** Opens the same page under the company's own address (a full load: the router's base changes). */
export function openCompany(slug, inner = '/') {
  window.location.replace(`${ROOT}/${slug}${inner === '/' ? '' : inner}`);
}

// ==================== The API ====================

const server = process.env.NODE_ENV === 'production' ? '' : process.env.REACT_APP_BACKEND_URL || '';
export const API = `${server}/api/client-relations`;
export const api = axios.create({ baseURL: API, withCredentials: true });

const SIGN_IN_AGAIN = 'cre:sign-in-again';
export const onSignInAgain = (fn) => {
  window.addEventListener(SIGN_IN_AGAIN, fn);
  return () => window.removeEventListener(SIGN_IN_AGAIN, fn);
};
api.interceptors.response.use((res) => res, (error) => {
  const code = error.response?.data?.detail?.code;
  if ((error.response?.status === 401 || ['must_change_password', 'choose_plan', 'trial_over'].includes(code)) && !error.config?.quiet) {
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

/** Runs one action at a time, with a busy flag and the error shown as a message. */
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
      toast.error(errorText(error));
      return undefined;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }, []);
  return [run, busy];
}

// ==================== Words of this product ====================

export const STAGE_STATE = {
  pending: ['Pending', 'wait'], partial: ['Partial', 'info'], approval: ['Waiting for accountant', 'wait'], collected: ['Collected', 'good'],
};
export const RECEIPT_STATUS = { pending: ['Waiting for approval', 'wait'], approved: ['Approved', 'good'], rejected: ['Rejected', 'bad'], bounced: ['Cheque bounced', 'bad'] };
export const FE_STATUS = {
  draft: ['Draft @ Planning', 'quiet'], pending_cre_review: ['Awaiting You', 'info'], review_pending: ['In Revision @ Planning', 'wait'],
  pending_client_review: ['Sent to Client', 'info'], feedback_received: ['Client Feedback', 'wait'], approved: ['Approved', 'good'],
};
export const CHEQUE_STATUS = { issued: ['Issued', 'info'], deposited: ['Deposited', 'wait'], cleared: ['Cleared', 'good'], bounced: ['Bounced', 'bad'], cancelled: ['Cancelled', 'quiet'] };
export const ADDITION_STATUS = { pending_client: ['Pending client', 'wait'], client_approved: ['Client approved · need CRE action', 'info'], approved: ['Approved', 'good'], declined: ['Declined', 'bad'] };
export const DT_STATUS = { pending_cre_recv: ['Mark received', 'info'], pending_accountant_review: ['In review', 'wait'], completed: ['Completed', 'good'] };
export const PRECON_STATUS = { pending: ['Pending', 'quiet'], scheduled: ['Scheduled', 'info'], completed: ['Completed', 'good'] };
export const PROJECT_STATUS = { active: ['Active', 'good'], completed: ['Completed', 'info'], cancelled: ['Cancelled', 'bad'] };

// ==================== The company's own workspace (designed in Creation) ====================

export const WORKSPACE = {
  version: 0, sections: [], precon_stages: [], payment_modes: [], building_types: [], payments: { require_request: false, accountant_approval: true },
};
export const sectionOf = (key) => WORKSPACE.sections.find((s) => s.key === key);
export const sectionOn = (key) => sectionOf(key)?.enabled ?? true;
export const sectionLabel = (key, fallback) => sectionOf(key)?.label || fallback;
export const modeName = (key) => (key === 'direct_transfer' ? 'Direct transfer' : WORKSPACE.payment_modes.find((m) => m.key === key)?.label || key);
export const modesOn = () => WORKSPACE.payment_modes.filter((m) => m.enabled).map((m) => [m.key, m.label]);

export function applyWorkspace(ws) {
  if (!ws) return;
  Object.assign(WORKSPACE, ws);
}
