import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { BASE, FROM_LOGIN, ROOT, SLUG, api, applyWorkspace, forgetPlan, onSignInAgain, openCompany } from './lib';

const Session = createContext(null);
export const useSession = () => useContext(Session);

/** Who is signed in, what they may do, and the lists of their company. */
export function SessionProvider({ children }) {
  const [state, setState] = useState({ status: 'loading' });

  const refresh = useCallback(async () => {
    try {
      const { data: me } = await api.get('/auth/me', { quiet: true });
      if (me.user.must_change_password) {
        setState({ status: 'new_password', ...me });
        return;
      }
      const plan = me.company.plan?.status;
      // A plan chosen on the public site matters only until this company has one.
      if (plan !== 'choose') forgetPlan();
      // Only signing up happens at /login/signup. This page is under Pre-Sales' own address.
      if (plan === 'trial_over' && FROM_LOGIN) {
        window.location.replace(ROOT);
        return;
      }
      if (plan === 'choose' || plan === 'trial_over') {
        setState({ status: plan === 'choose' ? 'choose_plan' : 'trial_over', ...me });
        return;
      }
      // The work pages are under the company's own address: /pre-sale/<address>/...
      if (me.company.slug && me.company.slug !== SLUG) {
        const { pathname, search } = window.location;
        openCompany(me.company.slug, (pathname.slice(BASE.length) || '/') + search);
        return;
      }
      const [options, team] = await Promise.all([api.get('/options', { quiet: true }), api.get('/team', { quiet: true })]);
      applyWorkspace(options.data.workspace);
      // The owner of a new company sets it up at the first sign-in (Setup.jsx).
      const setup = me.user.role === 'business_owner' && !options.data.workspace.version
        && (await api.get('/workspace/setup', { quiet: true })).data.open;
      setState({ status: 'in', ...me, options: options.data, team: team.data, setup });
    } catch (error) {
      // Only a clear "no" signs a person out. A network problem keeps the page.
      const signedOut = [401, 403].includes(error.response?.status);
      setState((s) => (signedOut ? { status: 'out' } : s.status === 'loading' ? { status: 'offline' } : s));
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => onSignInAgain(refresh), [refresh]);

  const signOut = useCallback(async () => {
    try { await api.post('/auth/logout', null, { quiet: true }); } finally { setState({ status: 'out' }); }
  }, []);

  const value = useMemo(() => {
    const allowed = new Set(state.permissions || []);
    return { ...state, can: (p) => allowed.has(p), isOwner: state.user?.role === 'business_owner', refresh, signOut };
  }, [state, refresh, signOut]);
  return <Session.Provider value={value}>{children}</Session.Provider>;
}

/** People who can get this work: [id, name] pairs for a list box. */
export function usePeople(permission) {
  const { team = [] } = useSession();
  return useMemo(() => team.filter((p) => p.active && (!permission || p.can.includes(permission)))
    .map((p) => [p.user_id, `${p.name} (${p.role_name})`]), [team, permission]);
}
