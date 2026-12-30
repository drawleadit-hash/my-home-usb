/** /login/signup: opens a company with a database of its own, and signs its Super Admin in. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import axios from 'axios';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { AuthLayout } from '@/components/AuthLayout';
import { openApp } from '@/lib/company';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const FIELDS = [
  ['name', 'Your name', { autoComplete: 'name', minLength: 2, maxLength: 100 }],
  ['phone', 'Phone number', { type: 'tel', inputMode: 'tel', autoComplete: 'tel', minLength: 10, maxLength: 20, placeholder: '98765 43210' }, 'You can sign in with this number.'],
  ['email', 'Email', { type: 'email', autoComplete: 'email', maxLength: 100, placeholder: 'you@company.com' }, 'You can sign in with it, and we use it to reset your password.'],
  ['business_name', 'Business name', { autoComplete: 'organization', minLength: 2, maxLength: 100 }, 'Shown to your team and on your documents.'],
  ['password', 'Password', { autoComplete: 'new-password', minLength: 8, maxLength: 72 }, '8 or more characters, with letters and numbers.'],
];

export default function SignUp() {
  const [form, setForm] = useState({ name: '', phone: '', email: '', business_name: '', password: '' });
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(true);

  useEffect(() => { document.title = 'Open a company account | Drawlead'; }, []);
  useEffect(() => {
    axios.get(`${API}/auth/setup-status`).then((r) => setOpen(r.data.signup_open)).catch(() => {});
  }, []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await axios.post(`${API}/auth/signup`, form);
      openApp('/finance-board');
    } catch (error) {
      const detail = error.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Could not open the account. Please check the details and try again.');
      setBusy(false);
    }
  };

  const signIn = <Link to="/login" className="font-medium text-primary-strong underline-offset-4 hover:underline" data-testid="sign-in-link">Sign in</Link>;
  return (
    <AuthLayout>
      <p className="mb-3 inline-flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-primary-strong ring-1 ring-inset ring-brand-200/70 dark:bg-brand-950/40 dark:ring-brand-800/60">Free trial</p>
      <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-foreground">Open a company account</h1>
      {!open ? (
        <p className="mt-2 text-sm text-muted-foreground" data-testid="sign-up-closed">New companies cannot sign up here. Have an account? {signIn}</p>
      ) : (
        <>
          <p className="mt-2 text-sm text-muted-foreground">Free for 30 days. You become the Super Admin of your company and can add your team.</p>
          <form onSubmit={submit} className="mt-7 space-y-4">
            {FIELDS.map(([key, label, props, hint]) => (
              <div key={key} className="space-y-1.5">
                <Label htmlFor={key}>{label} <span className="text-red-600" aria-hidden="true">*</span></Label>
                <div className="relative">
                  <Input
                    id={key}
                    required
                    {...props}
                    type={key === 'password' && !showPassword ? 'password' : props.type || 'text'}
                    value={form[key]}
                    onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                    aria-describedby={hint ? `${key}-hint` : undefined}
                    className={`h-11 rounded-xl ${key === 'password' ? 'pr-11' : ''}`}
                    data-testid={`sign-up-${key}`}
                  />
                  {key === 'password' && (
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-2 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  )}
                </div>
                {hint && <p id={`${key}-hint`} className="text-xs text-muted-foreground">{hint}</p>}
              </div>
            ))}
            <Button type="submit" disabled={busy} className="h-11 w-full rounded-xl text-[15px]" data-testid="sign-up">
              {busy ? 'Setting up your company…' : 'Open my account'}
            </Button>
          </form>
          <p className="mt-6 text-sm text-muted-foreground">Already have an account? {signIn}</p>
        </>
      )}
    </AuthLayout>
  );
}
