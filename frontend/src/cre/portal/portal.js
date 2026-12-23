/**
 * The Client Portal of Client Relations, at /client-relations/portal: the API (its own cookie,
 * at /api/client-relations/portal) and the words clients read. Clients are not the team, so
 * nothing here uses the team's session.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { API, ROOT, errorText } from '../lib';

export const PORTAL = `${ROOT}/portal`;

/** The signed-in client: { status, client, company, projects, refresh, signOut } (PortalApp provides it). */
export const PortalSession = createContext(null);
export const usePortal = () => useContext(PortalSession);
export const api = axios.create({ baseURL: `${API}/portal`, withCredentials: true });

const SIGN_IN_AGAIN = 'cre-portal:sign-in-again';
export const onSignInAgain = (fn) => {
  window.addEventListener(SIGN_IN_AGAIN, fn);
  return () => window.removeEventListener(SIGN_IN_AGAIN, fn);
};
api.interceptors.response.use((res) => res, (error) => {
  const closed = error.response?.data?.detail?.code === 'portal_closed';
  if ((error.response?.status === 401 || closed) && !error.config?.quiet) window.dispatchEvent(new Event(SIGN_IN_AGAIN));
  return Promise.reject(error);
});

/** Loads one address. The old data stays on the screen while it loads again. */
export function useLoad(url) {
  const [state, setState] = useState({ data: null, error: null, loading: !!url });
  const call = useRef(0);
  const load = useCallback(async () => {
    if (!url) return;
    call.current += 1;
    const mine = call.current;
    setState((s) => ({ ...s, loading: true }));
    try {
      const { data } = await api.get(url);
      if (mine === call.current) setState({ data, error: null, loading: false });
    } catch (error) {
      if (mine === call.current) setState((s) => ({ data: s.data, error, loading: false }));
    }
  }, [url]);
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

// ==================== Words a client reads ====================

export const STAGE = { paid: ['Paid', 'good'], partly_paid: ['Partly paid', 'info'], due: ['Upcoming', 'quiet'], overdue: ['Overdue', 'bad'] };
export const ADDITION = {
  pending_client: ['Needs your answer', 'wait'], client_approved: ['You agreed', 'info'], approved: ['Added to your payments', 'good'],
  declined: ['Declined', 'quiet'],
};
export const ESTIMATE = { pending_client_review: ['Waiting for your answer', 'wait'], feedback_received: ['Answer received', 'info'], approved: ['Approved', 'good'] };
export const PRECON = { pending: ['Not started', 'quiet'], scheduled: ['Scheduled', 'info'], completed: ['Done', 'good'] };
export const TRANSFER = { to_pay: ['To pay', 'wait'], being_verified: ['Being verified', 'info'], done: ['Counted as paid', 'good'] };
export const PROJECT = { active: ['In progress', 'good'], completed: ['Completed', 'info'], cancelled: ['Cancelled', 'bad'] };
