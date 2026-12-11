import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Eye, EyeOff, KeyRound, Lock, LogOut, ShieldCheck, User } from 'lucide-react';
import axios from 'axios';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { AuthLayout } from '@/components/AuthLayout';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

function errorMessage(error, fallback) {
  if (!error.response || error.response.status >= 502) return "Can't reach the server. Please try again in a minute.";
  return typeof error.response.data?.detail === 'string' ? error.response.data.detail : fallback;
}

function PasswordInput({ id, value, onChange, placeholder, testId, autoComplete = 'new-password' }) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        id={id}
        data-testid={testId}
        type={show ? 'text' : 'password'}
        autoComplete={autoComplete}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 rounded-xl pl-10 pr-11"
      />
      <button
        type="button"
        onClick={() => setShow(!show)}
        className="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        aria-label={show ? 'Hide password' : 'Show password'}
      >
        {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  );
}

function UsernameInput({ id, value, onChange, testId, placeholder = 'Username' }) {
  return (
    <div className="relative">
      <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        id={id}
        data-testid={testId}
        autoComplete="off"
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-11 rounded-xl pl-10"
      />
    </div>
  );
}

// One credentials block: username + new password + confirm.
function AccountSection({ title, hint, prefix, form, setForm }) {
  const set = (key) => (v) => setForm((f) => ({ ...f, [key]: v }));
  return (
    <section className="space-y-3 rounded-2xl border border-border bg-muted/30 p-4" data-testid={`${prefix}-section`}>
      <div>
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
        <p className="text-xs text-muted-foreground">{hint}</p>
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${prefix}-username`}>Username</Label>
        <UsernameInput id={`${prefix}-username`} testId={`${prefix}-username-input`} value={form.username} onChange={set('username')} />
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${prefix}-password`}>New password</Label>
        <PasswordInput id={`${prefix}-password`} testId={`${prefix}-password-input`} placeholder="Leave blank to keep the current one" value={form.password} onChange={set('password')} />
      </div>
      {form.password && (
        <div className="space-y-2">
          <Label htmlFor={`${prefix}-confirm`}>Confirm new password</Label>
          <PasswordInput id={`${prefix}-confirm`} testId={`${prefix}-confirm-input`} placeholder="Type it again" value={form.confirm} onChange={set('confirm')} />
        </div>
      )}
    </section>
  );
}

export default function DemoAdmin() {
  const [gate, setGate] = useState(null); // { enabled, authenticated, role, username }
  const [busy, setBusy] = useState(false);

  // Admin sign-in
  const [loginUser, setLoginUser] = useState('');
  const [loginPass, setLoginPass] = useState('');

  // Credentials form
  const [viewer, setViewer] = useState({ username: '', password: '', confirm: '' });
  const [admin, setAdmin] = useState({ username: '', password: '', confirm: '' });
  const [current, setCurrent] = useState('');
  const [saved, setSaved] = useState(null); // { viewer_username, admin_username }

  const isAdmin = gate?.authenticated && gate.role === 'admin';

  useEffect(() => {
    document.title = 'Demo Access Admin';
    axios.get(`${API}/demo-gate/status`, { withCredentials: true })
      .then((res) => setGate(res.data))
      .catch(() => setGate({ enabled: true, authenticated: false }));
  }, []);

  useEffect(() => {
    if (!isAdmin) return;
    axios.get(`${API}/demo-gate/admin/credentials`, { withCredentials: true })
      .then((res) => {
        setSaved(res.data);
        setViewer({ username: res.data.viewer_username, password: '', confirm: '' });
        setAdmin({ username: res.data.admin_username, password: '', confirm: '' });
      })
      .catch((err) => {
        if (err.response?.status === 401) setGate((g) => ({ ...g, authenticated: false, role: null }));
        else toast.error(errorMessage(err, 'Could not load the current usernames'));
      });
  }, [isAdmin]);

  const handleAdminLogin = async (e) => {
    e.preventDefault();
    if (!loginUser || !loginPass) {
      toast.error('Please enter username and password');
      return;
    }
    setBusy(true);
    try {
      const res = await axios.post(`${API}/demo-gate/login`,
        { username: loginUser, password: loginPass, as_admin: true }, { withCredentials: true });
      setGate({ enabled: true, ...res.data });
      setLoginPass('');
    } catch (err) {
      toast.error(errorMessage(err, 'Sign-in failed'));
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = async () => {
    try { await axios.post(`${API}/demo-gate/logout`, {}, { withCredentials: true }); } catch { /* ignore */ }
    setGate({ enabled: true, authenticated: false });
    setSaved(null);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    for (const [label, f] of [['Demo Access', viewer], ['Admin', admin]]) {
      if (f.username.trim().length < 3) return toast.error(`${label} username must be at least 3 characters`);
      if (f.password && f.password.length < 8) return toast.error(`${label} password must be at least 8 characters`);
      if (f.password && f.password !== f.confirm) return toast.error(`${label} passwords don't match`);
    }
    if (!current) return toast.error('Enter your current admin password to save');

    const payload = { current_password: current };
    if (viewer.username.trim() !== saved?.viewer_username) payload.viewer_username = viewer.username.trim();
    if (viewer.password) payload.viewer_password = viewer.password;
    if (admin.username.trim() !== saved?.admin_username) payload.admin_username = admin.username.trim();
    if (admin.password) payload.admin_password = admin.password;
    if (Object.keys(payload).length === 1) return toast.info('Nothing to change');

    setBusy(true);
    try {
      const res = await axios.put(`${API}/demo-gate/admin/credentials`, payload, { withCredentials: true });
      setSaved({ viewer_username: res.data.viewer_username, admin_username: res.data.admin_username });
      setViewer({ username: res.data.viewer_username, password: '', confirm: '' });
      setAdmin({ username: res.data.admin_username, password: '', confirm: '' });
      setCurrent('');
      setGate((g) => ({ ...g, username: res.data.admin_username }));
      toast.success('Saved. Anyone signed in with the old details has been signed out.');
    } catch (err) {
      toast.error(errorMessage(err, 'Could not save'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout>
      <div data-testid="demo-admin-page">
        <Link to="/login" className="mb-6 inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Demo Access
        </Link>

        <div className="mb-8">
          <p className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-primary-strong ring-1 ring-inset ring-brand-200/70 dark:bg-brand-950/40 dark:ring-brand-800/60">
            <ShieldCheck className="h-3.5 w-3.5" /> Admin
          </p>
          <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-foreground">Demo Access settings</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            {isAdmin ? 'Change the usernames and passwords for Demo Access.' : 'Sign in with the admin account to continue.'}
          </p>
        </div>

        {gate === null && <p className="text-sm text-muted-foreground">Loading…</p>}

        {gate && gate.enabled === false && (
          <p className="rounded-xl border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground" data-testid="gate-disabled">
            Demo Access is turned off on this server.
          </p>
        )}

        {gate && gate.enabled !== false && !isAdmin && (
          <form onSubmit={handleAdminLogin} className="space-y-5" data-testid="admin-login-form">
            <div className="space-y-2">
              <Label htmlFor="admin-login-username">Admin username</Label>
              <UsernameInput id="admin-login-username" testId="admin-login-username" placeholder="Enter admin username" value={loginUser} onChange={setLoginUser} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="admin-login-password">Password</Label>
              <PasswordInput id="admin-login-password" testId="admin-login-password" autoComplete="current-password" placeholder="Enter your password" value={loginPass} onChange={setLoginPass} />
            </div>
            <Button type="submit" disabled={busy} className="h-11 w-full rounded-xl text-[15px]" data-testid="admin-login-btn">
              {busy ? 'Signing in...' : 'Sign in'}
            </Button>
          </form>
        )}

        {isAdmin && (
          <form onSubmit={handleSave} className="space-y-4" data-testid="credentials-form">
            <AccountSection
              title="Demo Access login"
              hint="Share these with people who should see the demo."
              prefix="viewer"
              form={viewer}
              setForm={setViewer}
            />
            <AccountSection
              title="Admin login"
              hint="Opens this page. Also works for Demo Access."
              prefix="admin"
              form={admin}
              setForm={setAdmin}
            />

            <div className="space-y-2 pt-1">
              <Label htmlFor="current-password" className="flex items-center gap-1.5">
                <KeyRound className="h-3.5 w-3.5 text-primary" /> Current admin password
              </Label>
              <PasswordInput id="current-password" testId="current-password-input" autoComplete="current-password" placeholder="Required to save changes" value={current} onChange={setCurrent} />
            </div>

            <Button type="submit" disabled={busy} className="h-11 w-full rounded-xl text-[15px]" data-testid="save-credentials-btn">
              {busy ? 'Saving...' : 'Save changes'}
            </Button>

            <div className="flex items-center justify-between pt-1 text-xs text-muted-foreground">
              <span>Signed in as <span className="font-medium text-foreground">{gate.username}</span></span>
              <button type="button" onClick={handleLogout} className="inline-flex items-center gap-1 font-medium hover:text-foreground" data-testid="admin-logout-btn">
                <LogOut className="h-3.5 w-3.5" /> Sign out
              </button>
            </div>
          </form>
        )}
      </div>
    </AuthLayout>
  );
}
