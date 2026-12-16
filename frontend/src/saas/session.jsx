import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { publishBranding } from '@/hooks/useBranding';
import { api, onCheckAgain } from './lib';

const SessionContext = createContext(null);
export const useSession = () => useContext(SessionContext);

const quiet = { quiet: true };
const orNull = (promise) => promise.then((res) => res.data).catch(() => null);

/**
 * Which site this is (the platform or one company), who is signed in, and what the
 * plan allows. The server checks all of this again on every call; here it only
 * decides what to show.
 */
export function SessionProvider({ children }) {
  const [state, setState] = useState({ status: 'loading', site: null, user: null, plan: null, hasStaff: false });
  const working = useRef(null);

  const refresh = useCallback(() => {
    if (working.current) return working.current;
    const work = async () => {
      let site;
      try {
        site = (await api.get('/company/context', quiet)).data;
      } catch (error) {
        const unknown = error.response?.data?.code === 'unknown_company';
        // A short network problem must not throw people out of their page.
        setState((s) => (s.site && !unknown ? s : { ...s, status: unknown ? 'unknown' : 'offline' }));
        return;
      }
      if (site.platform || site.access === 'suspended') {
        publishBranding(null); // no company branding here, so nothing to load
        setState({ status: 'ready', site, user: null, plan: null, hasStaff: false });
        return;
      }
      let user = null;
      try {
        user = (await api.get('/auth/me', quiet)).data;
      } catch (error) {
        if (!error.response || error.response.status >= 500 || error.response.status === 429) {
          setState((s) => ({ ...s, status: s.user ? 'ready' : 'offline', site }));
          return;
        }
      }
      const open = user && site.access !== 'locked';
      const [plan, clock] = await Promise.all([
        open ? orNull(api.get('/company/subscription', quiet)) : null,
        open && site.modules.includes('hr') ? orNull(api.get('/hr/my-status', quiet)) : null,
      ]);
      setState({ status: 'ready', site, user, plan, hasStaff: !!clock?.has_staff_profile });
    };
    working.current = work().finally(() => { working.current = null; });
    return working.current;
  }, []);

  useEffect(() => {
    refresh();
    return onCheckAgain(refresh);
  }, [refresh]);

  useEffect(() => {
    if (state.status !== 'offline') return undefined;
    const timer = setInterval(refresh, 8000);
    return () => clearInterval(timer);
  }, [state.status, refresh]);

  const signOut = useCallback(async () => {
    try { await api.post('/auth/logout', {}, quiet); } catch { /* the next check shows the real state */ }
    await refresh();
  }, [refresh]);

  const value = useMemo(() => ({
    ...state,
    refresh,
    signOut,
    isOwner: state.user?.role === 'super_admin',
    isHr: ['super_admin', 'hr'].includes(state.user?.role),
    canEdit: state.site?.access === 'full',
  }), [state, refresh, signOut]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export const homePath = (user, site) => (['super_admin', 'hr'].includes(user?.role) && site?.modules.includes('hr') ? '/hr' : '/me');
