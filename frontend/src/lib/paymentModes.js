// Payment modes the finance team adds on the Finance Board (G Pay, PhonePe, …)
// on top of the built-in ones. Loaded once per page from /api/payment-modes
// and shared by every screen that offers or labels a payment mode.
import { useEffect, useState } from 'react';
import axios from 'axios';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// Dot / text colour per mode colour name (the server hands these out).
// Built-in dots match the Account Liquidity Matrix.
export const MODE_DOT = {
  violet: 'bg-violet-500', orange: 'bg-orange-500', primary: 'bg-primary', ink: 'bg-ink-700',
  blue: 'bg-blue-500', amber: 'bg-amber-500', emerald: 'bg-emerald-500', sky: 'bg-sky-500',
  pink: 'bg-pink-500', teal: 'bg-teal-500', lime: 'bg-lime-500', fuchsia: 'bg-fuchsia-500',
  cyan: 'bg-cyan-500', rose: 'bg-rose-500', indigo: 'bg-indigo-500', yellow: 'bg-yellow-500',
  slate: 'bg-slate-400',
};
export const MODE_TEXT = {
  emerald: 'text-emerald-600', sky: 'text-sky-600', pink: 'text-pink-600', teal: 'text-teal-600',
  lime: 'text-lime-600', fuchsia: 'text-fuchsia-600', cyan: 'text-cyan-600', rose: 'text-rose-600',
  indigo: 'text-indigo-600', yellow: 'text-yellow-600',
};

// Same normalisation as the server's payment_mode_key().
const norm = (mode) => String(mode || '').toLowerCase().trim().replace(/\s+/g, '_');

// Other spellings forms use for the built-in accounts.
const ACCOUNT_ALIASES = {
  hdfc_current: 'current_account', hdfc_savings: 'savings_account', savings: 'savings_account',
  bank: 'current_account', cash_dt: 'direct_transfer', dt: 'direct_transfer',
};

let snapshot = null;   // { modes, removed, accounts }
let inflight = null;
let added = {};        // key -> added mode (current or removed)
let accounts = {};     // key -> account { key, label, built_in, renamed, color }
const listeners = new Set();

function store(data) {
  snapshot = { modes: data.modes || [], removed: data.removed || [], accounts: data.accounts || [] };
  added = {};
  [...snapshot.modes, ...snapshot.removed].forEach((m) => { if (!m.built_in) added[m.key] = m; });
  accounts = {};
  snapshot.accounts.forEach((a) => { accounts[a.key] = a; });
  listeners.forEach((fn) => fn(snapshot));
}

export function loadPaymentModes(force = false) {
  if (snapshot && !force) return Promise.resolve(snapshot);
  if (inflight && !force) return inflight;
  inflight = axios.get(`${API}/payment-modes`)
    .then((r) => { store(r.data); return snapshot; })
    .finally(() => { inflight = null; });
  return inflight;
}

// The added mode a raw payment_mode value belongs to, or null for built-ins.
export function addedModeFor(raw) {
  return added[norm(raw)] || null;
}

// The name to show for an account, given any spelling of its key. A built-in
// account keeps the screen's own spelling (`fallback`, e.g. 'HDFC CURRENT')
// until the finance team renames it on the Finance Board.
export function accountLabel(raw, fallback) {
  const k = norm(raw);
  const a = accounts[k] || accounts[ACCOUNT_ALIASES[k]];
  if (!a) return fallback;
  return a.built_in && !a.renamed && fallback ? fallback : a.label;
}

// Accounts the finance team added (a second bank, …), oldest first.
export function addedAccounts() {
  return (snapshot?.accounts || []).filter((a) => !a.built_in);
}

// { modes, removed, accounts } once loaded, null before.
export function usePaymentModes() {
  const [state, setState] = useState(snapshot);
  useEffect(() => {
    listeners.add(setState);
    loadPaymentModes().catch(() => {});
    return () => { listeners.delete(setState); };
  }, []);
  return state;
}
