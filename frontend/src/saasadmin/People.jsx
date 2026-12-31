/** The users of one company (a tab of Company.jsx) and of all companies (the Users page). */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Copy, KeyRound, LogOut, Pencil, Power, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Confirm, Empty, Field, Loading, Modal, Notice, Panel, Person, Pill, Table } from '@/presale/ui';
import { BusyButton, SearchBox } from '@/presale/kit';
import { api, companyPath, dateText, errorText, Frame, plural, useLoad, useSearch, useTitle } from './shared';

/** A new password: it is not saved anywhere, so this is the only time it can be read. */
export function PasswordOnce({ name, login, password, product, twoFactor }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`Sign in: ${login}\nPassword: ${password}`);
      toast.success('Copied');
    } catch {
      toast.error('Could not copy. Select the password instead.');
    }
  };
  return (
    <div className="space-y-3" data-testid="password-once">
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-2 rounded-xl border border-border bg-muted/40 p-4 text-sm">
        <dt className="text-muted-foreground">Signs in with</dt><dd className="select-all break-all font-medium">{login}</dd>
        <dt className="text-muted-foreground">Password</dt><dd><code className="select-all text-base font-semibold" data-testid="new-password">{password}</code></dd>
      </dl>
      <Button variant="outline" size="sm" onClick={copy}><Copy />Copy both</Button>
      <p className="text-sm text-muted-foreground">
        Give this to {name} now: it is shown only once.{product === 'erp' ? ' Ask them to change it under My Profile.' : ' They choose their own at the first sign-in.'}
        {twoFactor && ' They also need the code from their authenticator app.'}
      </p>
    </div>
  );
}

/** Add a user, or change one (`user`). */
function UserForm({ url, product, roles, user, onClose, onSaved }) {
  const [form, setForm] = useState({ name: user?.name || '', email: user?.email || '', phone: user?.phone || '', role: user?.role || '' });
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(null);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target ? e.target.value : e });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      if (user) {
        // Only what changed: an old name or phone number may not pass today's checks
        const change = Object.fromEntries(['name', 'phone', 'role'].filter((k) => form[k] !== (user[k] || '')).map((k) => [k, form[k]]));
        await api.patch(`${url}/${user.user_id}`, change);
        toast.success('Saved');
        onSaved();
        onClose();
      } else {
        const { data } = await api.post(url, form);
        setMade(data);
        onSaved();
      }
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  if (made) {
    return (
      <Modal open onClose={onClose} title={`${made.user.name} is added`} about={made.user.role_name}>
        <PasswordOnce name={made.user.name} login={made.user.login} password={made.password} product={product} />
        <div className="flex justify-end"><Button onClick={onClose}>Done</Button></div>
      </Modal>
    );
  }
  // A role that is not in the list (made by the app itself) stays as it is
  const options = roles.map((r) => [r.key, r.name]);
  if (user && !roles.some((r) => r.key === user.role)) options.unshift([user.role, user.role_name]);
  return (
    <Modal open onClose={onClose} title={user ? `Edit ${user.name || user.login}` : 'Add a user'} about={user ? undefined : 'They can sign in at once. You get a password to give them.'}>
      <form onSubmit={save} className="space-y-4" data-testid="user-form">
        <Field label="Name" htmlFor="u-name" required><Input id="u-name" required minLength={2} maxLength={100} value={form.name} onChange={set('name')} /></Field>
        <Field label="Email" htmlFor="u-email" required={!user} hint={user ? 'The email cannot be changed.' : 'They sign in with it.'}>
          <Input id="u-email" type="email" required={!user} disabled={!!user} maxLength={200} value={form.email} onChange={set('email')} />
        </Field>
        <Field label="Phone" htmlFor="u-phone"><Input id="u-phone" type="tel" maxLength={24} value={form.phone} onChange={set('phone')} /></Field>
        <Field label="Role" htmlFor="u-role" required hint={user?.extra_roles.length ? `Also holds: ${user.extra_roles.join(', ')}` : undefined}>
          <Choice id="u-role" required value={form.role} onChange={set('role')} empty="Choose a role" options={options} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <BusyButton type="submit" busy={busy} data-testid="save-user">{user ? 'Save' : 'Add user'}</BusyButton>
        </div>
      </form>
    </Modal>
  );
}

const ASK = {
  password: { yes: 'Make a new password', title: (u) => `New password for ${u.name}?`, about: 'They are signed out everywhere, and the old password stops working.' },
  signout: { yes: 'Sign out', title: (u) => `Sign ${u.name} out everywhere?`, about: 'For a lost phone or a shared computer. They can sign in again with their password.' },
  off: { yes: 'Switch off', danger: true, title: (u) => `Switch off ${u.name}?`, about: 'They are signed out and cannot sign in. Their work is kept, and you can switch them on again.' },
};

export function CompanyUsers({ company, onChanged }) {
  const url = `${companyPath(company)}/users`;
  const list = useLoad(url);
  const [search, setSearch] = useState('');
  const [form, setForm] = useState(null); // {} to add, {user} to edit
  const [ask, setAsk] = useState(null); // {what, user}
  const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState(null);
  const changed = () => { list.reload(); onChanged(); };
  const run = async (what, user) => {
    setBusy(true);
    try {
      if (what === 'password') setFresh((await api.post(`${url}/${user.user_id}/password`)).data);
      else if (what === 'signout') { await api.post(`${url}/${user.user_id}/sign-out`); toast.success(`${user.name} is signed out`); }
      else { await api.patch(`${url}/${user.user_id}`, { active: what === 'on' }); toast.success(what === 'on' ? 'Switched on' : 'Switched off'); }
      changed();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
      setAsk(null);
    }
  };
  if (!list.data) return list.error ? <Notice tone="bad">{errorText(list.error)}</Notice> : <Loading />;
  const text = search.trim().toLowerCase();
  const rows = list.data.rows.filter((u) => !text || [u.name, u.email, u.phone, u.role_name].join(' ').toLowerCase().includes(text));
  const active = list.data.rows.filter((u) => u.active).length;
  return (
    <>
      <Panel
        title="Users"
        about={`${plural(active, 'active user')}${list.data.limit ? `. The plan allows ${list.data.limit}.` : ` of ${list.data.rows.length}`}`}
        flush
        actions={(
          <>
            {list.data.rows.length > 8 && <SearchBox value={search} onChange={setSearch} placeholder="Name, email or role" />}
            <Button onClick={() => setForm({})} data-testid="add-user"><UserPlus />Add a user</Button>
          </>
        )}
      >
        {!rows.length ? <Empty title="No users">No one matches.</Empty> : (
          <Table>
            <thead><tr><th>Name</th><th>Role</th><th>Phone</th><th>Status</th><th>Last sign-in</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.user_id} data-testid="user-row" className={u.active ? '' : 'text-muted-foreground'}>
                  <td className="min-w-52"><Person name={u.name || '–'} sub={u.email || u.login} /></td>
                  <td><div>{u.role_name}</div>{u.extra_roles.length > 0 && <div className="text-xs text-muted-foreground">+ {u.extra_roles.join(', ')}</div>}</td>
                  <td className="whitespace-nowrap">{u.phone || '–'}</td>
                  <td>{!u.active ? <Pill>Switched off</Pill> : u.invited ? <Pill tone="wait">Invited</Pill> : <Pill tone="good">Active</Pill>}</td>
                  <td className="whitespace-nowrap">{dateText(u.last_login_at) || '–'}</td>
                  <td>
                    <div className="flex justify-end gap-1">
                      <IconButton label={`Edit ${u.name}`} icon={Pencil} onClick={() => setForm({ user: u })} />
                      <IconButton label={`New password for ${u.name}`} icon={KeyRound} onClick={() => setAsk({ what: 'password', user: u })} />
                      <IconButton label={`Sign ${u.name} out everywhere`} icon={LogOut} onClick={() => setAsk({ what: 'signout', user: u })} />
                      {u.active
                        ? <IconButton label={`Switch off ${u.name}`} icon={Power} className="text-destructive" onClick={() => setAsk({ what: 'off', user: u })} />
                        : <Button size="sm" variant="outline" disabled={busy} onClick={() => run('on', u)}>Switch on</Button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
      {form && <UserForm url={url} product={company.product} roles={list.data.roles} user={form.user} onClose={() => setForm(null)} onSaved={changed} />}
      {ask && (
        <Confirm open onClose={() => setAsk(null)} onYes={() => run(ask.what, ask.user)} busy={busy} danger={ASK[ask.what].danger}
          yes={ASK[ask.what].yes} title={ASK[ask.what].title(ask.user)} about={ASK[ask.what].about} />
      )}
      {fresh && (
        <Modal open onClose={() => setFresh(null)} title={`New password for ${fresh.user.name}`}>
          <PasswordOnce name={fresh.user.name} login={fresh.user.login} password={fresh.password} product={company.product} twoFactor={fresh.user.two_factor} />
          <div className="flex justify-end"><Button onClick={() => setFresh(null)}>Done</Button></div>
        </Modal>
      )}
    </>
  );
}

const IconButton = ({ label, icon: Icon, ...props }) => (
  <Button size="icon" variant="ghost" title={label} aria-label={label} {...props}><Icon /></Button>
);

export function AllUsers() {
  useTitle('Users');
  const [search, setSearch, query] = useSearch('');
  const list = useLoad('/users', query ? { search: query } : {});
  const rows = list.data?.rows || [];
  return (
    <Frame title="Users" about="Find a person in any company. Open their company to change their login." actions={<SearchBox value={search} onChange={setSearch} placeholder="Name, email or phone" className="sm:w-80" />}>
      <Panel flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data ? !list.error && <Loading /> : !rows.length ? <Empty title="No users">No one matches.</Empty> : (
          <>
            <Table>
              <thead><tr><th>Name</th><th>Company</th><th>Role</th><th>Phone</th><th>Status</th><th>Added</th></tr></thead>
              <tbody>
                {rows.map((u) => (
                  <tr key={u.user_id} data-testid="user-row">
                    <td className="min-w-52"><Person name={u.name || '–'} sub={u.email || u.login} /></td>
                    <td><Link to={companyPath(u.company)} className="font-medium underline-offset-4 hover:underline">{u.company.name}</Link><div className="text-xs text-muted-foreground">{u.company.product_name}</div></td>
                    <td>{u.role_name}</td>
                    <td className="whitespace-nowrap">{u.phone || '–'}</td>
                    <td>{!u.active ? <Pill>Switched off</Pill> : u.invited ? <Pill tone="wait">Invited</Pill> : <Pill tone="good">Active</Pill>}</td>
                    <td className="whitespace-nowrap">{dateText(u.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {list.data.more && <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">The newest {rows.length} are shown. Search to find the others.</p>}
          </>
        )}
      </Panel>
    </Frame>
  );
}
