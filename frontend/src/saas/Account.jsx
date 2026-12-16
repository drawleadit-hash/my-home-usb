import { useEffect, useState } from 'react';
import { Loader2, LogOut } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { api, errorText, roleName, useAction, useLoad } from './lib';
import { useSession } from './session';
import { Field, Loaded, Page, Panel, Pill } from './ui';
import { PasswordBox } from './SignIn';

export const passwordProblem = (password) => (password.length < 8 || !/[a-z]/i.test(password) || !/\d/.test(password)
  ? 'Use 8 or more characters with letters and numbers.' : '');

function Details({ profile, reload }) {
  const { refresh } = useSession();
  const [name, setName] = useState(profile.name || '');
  const [phone, setPhone] = useState(profile.phone || '');
  const [run, busy] = useAction();
  const save = (e) => {
    e.preventDefault();
    run(async () => {
      await api.put('/auth/profile', { name, phone });
      await Promise.all([reload(), refresh()]);
    }, 'Saved');
  };
  return (
    <Panel title="Your details">
      <form onSubmit={save} className="max-w-md space-y-4">
        <Field label="Email" hint="Ask HR to change it. You use it to sign in."><Input value={profile.email} disabled /></Field>
        <Field label="Name" htmlFor="name"><Input id="name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={100} /></Field>
        <Field label="Phone" htmlFor="phone"><Input id="phone" type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={20} /></Field>
        <Button type="submit" disabled={busy}>{busy && <Loader2 className="animate-spin" />} Save</Button>
      </form>
    </Panel>
  );
}

function ChangePassword() {
  const [form, setForm] = useState({ now: '', next: '', again: '' });
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = async (e) => {
    e.preventDefault();
    const found = passwordProblem(form.next) || (form.next !== form.again ? 'The two new passwords are not the same.' : '');
    setProblem(found);
    if (found) return;
    setBusy(true);
    try {
      // A wrong current password also answers 401, which is not a lost login.
      await api.post('/auth/change-password', { current_password: form.now, new_password: form.next }, { quiet: true });
      setForm({ now: '', next: '', again: '' });
      toast.success('Password changed. Other devices are signed out.');
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Panel title="Password">
      <form onSubmit={save} className="max-w-md space-y-4">
        <Field label="Password now" htmlFor="now"><PasswordBox id="now" autoComplete="current-password" value={form.now} onChange={set('now')} required /></Field>
        <Field label="New password" htmlFor="next" hint="8 or more characters with letters and numbers."><PasswordBox id="next" autoComplete="new-password" value={form.next} onChange={set('next')} required /></Field>
        <Field label="New password again" htmlFor="again"><PasswordBox id="again" autoComplete="new-password" value={form.again} onChange={set('again')} required /></Field>
        {problem && <p className="text-sm text-destructive" role="alert">{problem}</p>}
        <Button type="submit" disabled={busy} data-testid="change-password">{busy && <Loader2 className="animate-spin" />} Change password</Button>
      </form>
    </Panel>
  );
}

function TwoStep({ on, reload }) {
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [setup, setSetup] = useState(null);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { setPassword(''); setCode(''); setSetup(null); setProblem(''); }, [on]);

  const call = (work) => async (e) => {
    e.preventDefault();
    setBusy(true);
    setProblem('');
    try { await work(); } catch (error) { setProblem(errorText(error)); } finally { setBusy(false); }
  };
  const start = call(async () => setSetup((await api.post('/auth/2fa/setup', { password }, { quiet: true })).data));
  const finish = call(async () => { await api.post('/auth/2fa/verify', { code }, { quiet: true }); toast.success('Two-step sign-in is on'); await reload(); });
  const stop = call(async () => { await api.post('/auth/2fa/disable', { password, code }, { quiet: true }); toast.success('Two-step sign-in is off'); await reload(); });

  const codeBox = (
    <Field label="6-digit code from the app" htmlFor="totp">
      <Input id="totp" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} required />
    </Field>
  );
  const passwordBox = <Field label="Your password" htmlFor="totp-password"><PasswordBox id="totp-password" autoComplete="current-password" value={password} onChange={setPassword} required /></Field>;

  return (
    <Panel
      title="Two-step sign-in"
      about="After the password, you also type a code from an app on your phone, like Google Authenticator. We advise this for owners and HR."
      actions={<Pill tone={on ? 'good' : 'quiet'}>{on ? 'On' : 'Off'}</Pill>}
    >
      <form onSubmit={on ? stop : setup ? finish : start} className="max-w-md space-y-4">
        {!on && setup && (
          <div className="flex flex-wrap items-center gap-4">
            <img src={setup.qr_code} alt="Code to scan with your authenticator app" className="h-40 w-40 rounded-lg border border-border bg-white" />
            <p className="max-w-[14rem] text-sm text-muted-foreground">Scan this with the app, or type this key by hand: <b className="break-all text-foreground">{setup.secret}</b></p>
          </div>
        )}
        {(on || !setup) && passwordBox}
        {(on || setup) && codeBox}
        {problem && <p className="text-sm text-destructive" role="alert">{problem}</p>}
        <Button type="submit" variant={on ? 'outline' : 'default'} disabled={busy}>{busy && <Loader2 className="animate-spin" />} {on ? 'Turn off' : setup ? 'Turn on' : 'Set up'}</Button>
      </form>
    </Panel>
  );
}

export default function Account() {
  const { signOut, user } = useSession();
  const state = useLoad('/auth/profile');
  return (
    <Page title="My account" about={`Signed in as ${roleName(user.role)}.`} actions={<Button variant="outline" onClick={signOut}><LogOut /> Sign out</Button>}>
      <Loaded state={state}>
        {(profile) => (
          <div className="space-y-6">
            <Details profile={profile} reload={state.reload} />
            <ChangePassword />
            <TwoStep on={!!profile.two_factor_enabled} reload={state.reload} />
          </div>
        )}
      </Loaded>
    </Page>
  );
}
