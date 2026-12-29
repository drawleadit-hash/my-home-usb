/**
 * The clients' own sign-in page, at /clientlogin. Only client logins (made by CRE in
 * CRE Board → Client Logins) can sign in here; staff use /login, and /login refuses
 * clients. The server checks both (routes/auth.py, `portal`).
 */
import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { Building2, Eye, EyeOff, Lock, User } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useBranding } from '@/hooks/useBranding';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// Only pages of the client portal can be the page opened after signing in.
const safeNext = (next) => (next && /^\/client(-portal)?(\/|\?|$)/.test(next) ? next : '/client-portal');

function errorText(error) {
  if (!error.response || error.response.status >= 502) return "Can't reach the server. Please try again in a minute.";
  const detail = error.response.data?.detail;
  return typeof detail === 'string' ? detail : 'Sign in failed. Please try again.';
}

export default function ClientLogin() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const branding = useBranding();
  const next = safeNext(params.get('next'));
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => { document.title = `Client login | ${branding.app_name || 'Client portal'}`; }, [branding.app_name]);

  // Already signed in as a client: straight to the portal.
  useEffect(() => {
    axios.get(`${API}/auth/me`, { withCredentials: true })
      .then((r) => { if (r.data?.role === 'client') navigate(next, { replace: true }); })
      .catch(() => {});
  }, [navigate, next]);

  const submit = async (e) => {
    e.preventDefault();
    if (!email.trim() || !password) { setProblem('Enter your user ID and password'); return; }
    setBusy(true);
    setProblem('');
    try {
      const { data } = await axios.post(`${API}/auth/login`, { email: email.trim().toLowerCase(), password, portal: 'client' }, { withCredentials: true });
      if (window.__clearAuthCache) window.__clearAuthCache();
      try { sessionStorage.setItem('mhu_user_cache', JSON.stringify(data)); } catch { /* private mode */ }
      navigate(next, { replace: true });
    } catch (error) {
      setProblem(errorText(error));
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-b from-brand-50 via-background to-background px-4 py-10 dark:from-brand-950/30 flex items-center justify-center" data-testid="client-login-page">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          {branding.logo_url ? (
            <img src={branding.logo_url} alt={branding.app_name} className="mx-auto mb-4 h-14 w-auto max-w-[220px] object-contain" />
          ) : (
            <span className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-lg"><Building2 className="h-7 w-7" /></span>
          )}
          <p className="mb-2 inline-flex items-center rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-primary-strong ring-1 ring-inset ring-brand-200/70 dark:bg-brand-950/40 dark:ring-brand-800/60">Client portal</p>
          <h1 className="text-2xl font-semibold tracking-tight text-foreground">Sign in to your project</h1>
          <p className="mt-1 text-sm text-muted-foreground">See your payments, estimate, approvals and progress.</p>
        </div>

        <form onSubmit={submit} className="space-y-4 rounded-2xl border border-border bg-card p-6 shadow-sm">
          {problem && <p role="alert" className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-sm text-[#B42318] dark:border-[#B42318]/50 dark:bg-[#B42318]/15 dark:text-[#FDA29B]" data-testid="client-login-problem">{problem}</p>}
          <div className="space-y-1.5">
            <Label htmlFor="client-email" className="text-[13px]">User ID</Label>
            <div className="relative">
              <User className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input id="client-email" type="email" inputMode="email" autoComplete="username" placeholder="Your email" className="h-11 pl-9"
                value={email} onChange={(e) => setEmail(e.target.value)} data-testid="client-login-email" />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="client-password" className="text-[13px]">Password</Label>
            <div className="relative">
              <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input id="client-password" type={show ? 'text' : 'password'} autoComplete="current-password" className="h-11 pl-9 pr-10 [&::-ms-reveal]:hidden"
                value={password} onChange={(e) => setPassword(e.target.value)} data-testid="client-login-password" />
              <button type="button" onClick={() => setShow((v) => !v)} aria-label={show ? 'Hide password' : 'Show password'}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1.5 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>
          <Button type="submit" className="h-11 w-full" disabled={busy} data-testid="client-login-submit">{busy ? 'Signing in…' : 'Sign in'}</Button>
          <p className="text-center text-xs text-muted-foreground">Forgot your password? Ask your CRE (customer relations) to set a new one.</p>
        </form>

        <p className="mt-6 text-center text-xs text-muted-foreground">Staff member? <Link to="/login" className="font-medium text-primary-strong hover:underline">Staff sign-in</Link></p>
      </div>
    </div>
  );
}
