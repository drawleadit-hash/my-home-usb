import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';

export const api = axios.create({ baseURL: `${process.env.REACT_APP_BACKEND_URL}/api`, withCredentials: true });

// The app root listens to this and checks the login and the plan again.
const CHECK_AGAIN = 'saas:check-again';
export const onCheckAgain = (fn) => {
  window.addEventListener(CHECK_AGAIN, fn);
  return () => window.removeEventListener(CHECK_AGAIN, fn);
};

api.interceptors.response.use((res) => res, (error) => {
  const status = error.response?.status;
  const code = error.response?.data?.code;
  if ((status === 401 || code === 'locked' || code === 'suspended' || code === 'view_only') && !error.config?.quiet) {
    window.dispatchEvent(new Event(CHECK_AGAIN));
  }
  return Promise.reject(error);
});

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

/** Loads one address and keeps the old data on screen while it loads again.
 *  A new `version` also loads again. */
export function useLoad(url, version = 0) {
  const [state, setState] = useState({ data: null, error: null, loading: !!url });
  const current = useRef(0);
  const load = useCallback(async () => {
    if (!url) { setState({ data: null, error: null, loading: false }); return; }
    const mine = ++current.current;
    setState((s) => ({ ...s, loading: true }));
    try {
      const { data } = await api.get(url);
      if (mine === current.current) setState({ data, error: null, loading: false });
    } catch (error) {
      if (mine === current.current) setState((s) => ({ data: s.data, error, loading: false }));
    }
  }, [url]);
  useEffect(() => { setState({ data: null, error: null, loading: !!url }); }, [url]);
  useEffect(() => {
    load();
    return () => { current.current += 1; };
  }, [load, version]);
  const setData = useCallback((data) => setState((s) => ({ ...s, data })), []);
  return { ...state, reload: load, setData };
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

/** Downloads a file that needs the login. Returns the response headers. */
export async function download(url) {
  let res;
  try {
    res = await api.get(url, { responseType: 'blob' });
  } catch (error) {
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()); } catch { /* keep the blob */ }
    }
    throw error;
  }
  const header = res.headers['content-disposition'] || '';
  const name = /filename\*=UTF-8''([^;]+)/.exec(header)?.[1] || /filename="([^"]+)"/.exec(header)?.[1] || 'file';
  saveFile(res.data, decodeURIComponent(name));
  return res.headers;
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

// ==================== Formats ====================

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 });
const moneyPaise = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 });
export const rupees = (amount) => money.format(Number(amount) || 0);
export const paise = (amount) => moneyPaise.format((Number(amount) || 0) / 100);

export const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']; // 0 = Monday, as on the server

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
/** A stored moment as "09:30" for a time box. */
export const clockValue = (moment) => (moment ? new Date(moment).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: IST }) : '');
export const weekdayOf = (day) => (new Date(`${day}T00:00:00Z`).getUTCDay() + 6) % 7;

export function minutesText(minutes) {
  const total = Math.max(0, Math.floor(minutes || 0));
  const hours = Math.floor(total / 60);
  return hours ? `${hours}h ${total % 60}m` : `${total}m`;
}
export const daysText = (days) => `${Number(days)} ${Number(days) === 1 ? 'day' : 'days'}`;
export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

export const todayIst = () => new Date().toLocaleDateString('en-CA', { timeZone: IST });
export const pad = (n) => String(n).padStart(2, '0');

/** Rupees in words for payslips: 125000 -> "One lakh twenty-five thousand rupees only" */
export function rupeesInWords(amount) {
  const ones = ['', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve', 'thirteen',
    'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen'];
  const tens = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];
  const below100 = (n) => (n < 20 ? ones[n] : `${tens[Math.floor(n / 10)]}${n % 10 ? `-${ones[n % 10]}` : ''}`);
  const below1000 = (n) => [n >= 100 ? `${ones[Math.floor(n / 100)]} hundred` : '', n % 100 ? below100(n % 100) : ''].filter(Boolean).join(' ');
  const say = (n) => {
    const parts = [];
    if (n >= 10000000) parts.push(`${say(Math.floor(n / 10000000))} crore`);
    const rest = n % 10000000;
    if (rest >= 100000) parts.push(`${below100(Math.floor(rest / 100000))} lakh`);
    if (rest % 100000 >= 1000) parts.push(`${below100(Math.floor((rest % 100000) / 1000))} thousand`);
    if (rest % 1000) parts.push(below1000(rest % 1000));
    return parts.join(' ');
  };
  const whole = Math.round(Math.abs(amount || 0));
  const text = `${amount < 0 ? 'minus ' : ''}${whole ? say(whole) : 'zero'} rupees only`;
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// ==================== Sheets (CSV) ====================

/** Rows of cells from a CSV text: quotes, commas and line breaks inside quotes are kept. */
export function readCsv(text) {
  const rows = [];
  let row = [];
  let cell = '';
  let quoted = false;
  const source = text.replace(/^﻿/, '');
  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i];
    if (quoted) {
      if (ch === '"' && source[i + 1] === '"') { cell += '"'; i += 1; } else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ',') { row.push(cell); cell = ''; } else if (ch === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; } else if (ch !== '\r') cell += ch;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter((r) => r.some((c) => c.trim()));
}

// ==================== People ====================

export const ROLE_NAMES = {
  super_admin: 'Owner', hr: 'HR', employee: 'Employee', general_manager: 'General manager', accountant: 'Accountant',
  project_manager: 'Project manager', associate_pm: 'Associate project manager', planning: 'Planning head',
  planning_person: 'Planning person', procurement: 'Procurement', site_engineer: 'Site engineer',
  sr_site_engineer: 'Senior site engineer', pre_sales: 'Pre-sales', sales: 'Sales', marketing_head: 'Marketing head',
  architect: 'Architect', super_architect: 'Head architect', quality_check: 'Quality check', cre: 'Client relations',
  client: 'Client', vendor: 'Vendor',
};
export const roleName = (role) => ROLE_NAMES[role] || String(role || '').replace(/_/g, ' ');
export const initials = (name) => (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');

/** A password that is easy to read out: no 0/O or 1/l. */
export function easyPassword() {
  const letters = 'abcdefghjkmnpqrstuvwxyz';
  const digits = '23456789';
  const pick = (set, count) => Array.from(window.crypto.getRandomValues(new Uint32Array(count)), (n) => set[n % set.length]).join('');
  return `${pick(letters, 4)}-${pick(letters, 4)}-${pick(digits, 4)}`;
}
