import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';

/** Pages live under this path. The product has its own login, kept in its own cookie. */
export const BASE = '/pre-sale';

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
  if ((error.response?.status === 401 || code === 'must_change_password') && !error.config?.quiet) {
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
export const initials = (name) => (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');

export const STAGES = [
  ['enquiry', 'Enquiry'], ['qualified', 'Qualified'], ['requirements', 'Requirements'], ['site_visit', 'Site visit'],
  ['estimation', 'BOQ and estimate'], ['proposal', 'Proposal'], ['quotation', 'Quotation'], ['follow_up', 'Follow-up'],
];
export const STAGE_NAMES = { ...Object.fromEntries(STAGES), won: 'Won', lost: 'Lost' };
export const stageTone = (stage) => ({ won: 'good', lost: 'bad', enquiry: 'quiet' }[stage] || 'info');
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
export const UNITS = ['sqft', 'sqm', 'cft', 'cum', 'rft', 'rmt', 'kg', 'ton', 'nos', 'set', 'ls', 'bag', 'litre', 'day', 'month'].map((u) => [u, u]);
export const nameOf = (pairs, key) => pairs.find(([k]) => k === key)?.[1] || key || '';
