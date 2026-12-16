import { useEffect, useState } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { Eye, EyeOff, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { AuthLayout } from '@/components/AuthLayout';
import { useBranding } from '@/hooks/useBranding';
import { api, errorText } from './lib';
import { homePath, useSession } from './session';
import { Field } from './ui';

export function PasswordBox({ value, onChange, ...props }) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Input type={show ? 'text' : 'password'} value={value} onChange={(e) => onChange(e.target.value)} className="h-11 pr-11" maxLength={72} {...props} />
      <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-lg p-2 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  );
}

export default function SignIn() {
  const { user, site, refresh } = useSession();
  const branding = useBranding();
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get('email') || '');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [needsCode, setNeedsCode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');

  useEffect(() => { document.title = branding.app_name; }, [branding.app_name]);

  if (user) {
    const next = params.get('next') || '';
    // Only a page of this site: "//other.com" would leave it.
    return <Navigate to={/^\/(?![/\\])/.test(next) ? next : homePath(user, site)} replace />;
  }

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setProblem('');
    try {
      const { data } = await api.post('/auth/login', { email: email.trim(), password, ...(needsCode && { totp_code: code }) }, { quiet: true });
      if (data.requires_2fa) setNeedsCode(true);
      else await refresh();
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthLayout>
      <div className="mb-8">
        {branding.logo_url && <img src={branding.logo_url} alt={branding.app_name} className="mb-6 h-14 w-auto max-w-[240px] object-contain object-left" data-testid="company-logo" />}
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight" data-testid="sign-in-title">{branding.app_name}</h1>
        <p className="mt-2 text-sm text-muted-foreground">{needsCode ? 'Open your authenticator app and type the 6-digit code.' : 'Sign in with the email and password your company gave you.'}</p>
      </div>
      <form onSubmit={submit} className="space-y-5">
        {needsCode ? (
          <Field label="6-digit code" htmlFor="code">
            <Input id="code" inputMode="numeric" autoComplete="one-time-code" autoFocus maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} className="h-11 text-lg tracking-[0.3em]" required />
          </Field>
        ) : (
          <>
            <Field label="Email" htmlFor="email">
              <Input id="email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} className="h-11" required data-testid="email" />
            </Field>
            <Field label="Password" htmlFor="password">
              <PasswordBox id="password" autoComplete="current-password" value={password} onChange={setPassword} required data-testid="password" />
            </Field>
          </>
        )}
        {problem && <p className="text-sm text-destructive" role="alert" data-testid="sign-in-problem">{problem}</p>}
        <Button type="submit" size="lg" className="w-full" disabled={busy} data-testid="sign-in">
          {busy && <Loader2 className="animate-spin" />} Sign in
        </Button>
        <p className="text-sm">
          {needsCode
            ? <button type="button" className="text-primary-strong hover:underline" onClick={() => { setNeedsCode(false); setCode(''); setProblem(''); }}>Use another login</button>
            : <Link to="/forgot-password" className="text-primary-strong hover:underline">Forgot password?</Link>}
        </p>
      </form>
    </AuthLayout>
  );
}
