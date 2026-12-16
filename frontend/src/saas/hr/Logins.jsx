import { useState } from 'react';
import { Copy, Loader2, Plus, RefreshCw } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { api, easyPassword, roleName, useAction, useLoad } from '../lib';
import { useSession } from '../session';
import { Choice, Confirm, Empty, Field, Loaded, Modal, Page, Panel, Person, Pill, Table } from '../ui';
import { passwordProblem } from '../Account';

const ABOUT_ROLE = {
  employee: 'Checks in, asks for leave and sees own payslips. Managers also approve their team.',
  hr: 'Sees and changes all employees, attendance and salaries.',
  super_admin: 'Can do everything, also billing and company details.',
};

function useRoles() {
  const { site, isOwner } = useSession();
  return (site.roles || []).filter((r) => isOwner || !['super_admin', 'general_manager', 'hr'].includes(r)).map((r) => [r, roleName(r)]);
}

function NewPassword({ value, onChange }) {
  return (
    <Field label="First password" htmlFor="new-password" hint={passwordProblem(value) || 'The person can change it after signing in.'}>
      <div className="flex gap-2">
        <Input id="new-password" value={value} onChange={(e) => onChange(e.target.value)} maxLength={72} autoComplete="off" data-testid="login-password" />
        <Button variant="outline" size="icon" onClick={() => onChange(easyPassword())} aria-label="Make another password"><RefreshCw /></Button>
      </div>
    </Field>
  );
}

/** Shown once, so HR can send it to the person. The password cannot be read again later. */
function Handover({ login, onClose }) {
  const text = `Sign in at ${window.location.origin}\nEmail: ${login.email}\nPassword: ${login.password}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); toast.success('Copied'); } catch { toast.error('Could not copy. Please select the text.'); }
  };
  return (
    <Modal open onClose={onClose} title="Send this to the person" about="The password is shown only now." footer={<><Button variant="outline" onClick={copy}><Copy /> Copy</Button><Button onClick={onClose} data-testid="handover-done">Done</Button></>}>
      <pre className="whitespace-pre-wrap break-words rounded-xl bg-muted p-4 text-sm" data-testid="handover">{text}</pre>
    </Modal>
  );
}

export function GiveLogin({ staff, people, onClose, onDone }) {
  const roles = useRoles();
  const [chosen, setChosen] = useState(staff?.staff_id || '');
  const person = staff || people?.find((p) => p.staff_id === chosen);
  const [email, setEmail] = useState(staff?.email || '');
  const [role, setRole] = useState('employee');
  const [password, setPassword] = useState(easyPassword);
  const [made, setMade] = useState(null);
  const [run, busy] = useAction();
  if (made) return <Handover login={made} onClose={onClose} />;

  const save = () => run(async () => {
    await api.post('/hr/users/create', { staff_id: person.staff_id, name: person.name, phone: person.phone || '', email, role, password, confirm_password: password });
    await onDone();
    setMade({ email: email.trim().toLowerCase(), password });
  }, 'Login made');

  return (
    <Modal
      open
      onClose={onClose}
      title={staff ? `Login for ${staff.name}` : 'New login'}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || !person || !email || !!passwordProblem(password)} data-testid="login-save">{busy && <Loader2 className="animate-spin" />} Make login</Button></>}
    >
      <div className="space-y-4">
        {!staff && <Field label="Employee" htmlFor="login-person"><Choice id="login-person" value={chosen} onChange={(id) => { setChosen(id); setEmail(people.find((p) => p.staff_id === id)?.email || ''); }} empty="Choose" options={people.map((p) => [p.staff_id, `${p.name} (${p.employee_code})`])} data-testid="login-person" /></Field>}
        <Field label="Email to sign in with" htmlFor="login-email"><Input id="login-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} data-testid="login-email" /></Field>
        <Field label="What they can do" htmlFor="login-role" hint={ABOUT_ROLE[role]}><Choice id="login-role" value={role} onChange={setRole} options={roles} data-testid="login-role" /></Field>
        <NewPassword value={password} onChange={setPassword} />
      </div>
    </Modal>
  );
}

function EditLogin({ login, people, onClose, onDone }) {
  const roles = useRoles();
  const { user, isOwner } = useSession();
  const me = login.user_id === user.user_id;
  const [form, setForm] = useState({ email: login.email, role: login.role, is_active: login.is_active !== false });
  const [password, setPassword] = useState('');
  const [link, setLink] = useState('');
  const [made, setMade] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [run, busy] = useAction();
  if (made) return <Handover login={made} onClose={onClose} />;

  const save = () => run(async () => {
    const changes = Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== (k === 'is_active' ? login.is_active !== false : login[k])));
    if (Object.keys(changes).length) await api.patch(`/hr/users/${login.user_id}/update-role`, changes);
    if (link) await api.post(`/hr/users/${login.user_id}/link-staff`, { staff_id: link });
    if (password) await api.post(`/hr/users/${login.user_id}/reset-password`, { new_password: password });
    await onDone();
    if (password) setMade({ email: form.email, password }); else onClose();
  }, 'Saved');

  const free = people.filter((p) => p.status === 'active' && !p.linked_user_id);
  return (
    <>
      <Modal
        open={!removing}
        onClose={onClose}
        title={login.name}
        footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={busy || (!!password && !!passwordProblem(password))} data-testid="login-save">{busy && <Loader2 className="animate-spin" />} Save</Button></>}
      >
        <div className="space-y-4">
          <Field label="Email to sign in with" htmlFor="edit-email"><Input id="edit-email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          {!me && <Field label="What they can do" htmlFor="edit-role" hint={ABOUT_ROLE[form.role]}><Choice id="edit-role" value={form.role} onChange={(role) => setForm({ ...form, role })} options={roles.some(([r]) => r === form.role) ? roles : [[form.role, roleName(form.role)], ...roles]} /></Field>}
          {!me && <Field label="Login works" htmlFor="edit-active"><Choice id="edit-active" value={form.is_active ? 'yes' : 'no'} onChange={(v) => setForm({ ...form, is_active: v === 'yes' })} options={[['yes', 'Yes'], ['no', 'No, switched off']]} /></Field>}
          {!login.staff_link && free.length > 0 && <Field label="Employee record" htmlFor="edit-link" hint="Needed for check-in, leave and payslips."><Choice id="edit-link" value={link} onChange={setLink} empty="Not linked" options={free.map((p) => [p.staff_id, `${p.name} (${p.employee_code})`])} data-testid="link-person" /></Field>}
          {!me && (password
            ? <NewPassword value={password} onChange={setPassword} />
            : <Button variant="outline" onClick={() => setPassword(easyPassword())}>Give a new password</Button>)}
          {isOwner && !me && <button type="button" className="block text-sm text-destructive hover:underline" onClick={() => setRemoving(true)}>Delete this login</button>}
        </div>
      </Modal>
      <Confirm open={removing} onClose={() => setRemoving(false)} title={`Delete the login of ${login.name}?`} about="The employee record, attendance and salaries stay." yes="Delete login" danger busy={busy} onYes={() => run(async () => { await api.delete(`/hr/users/${login.user_id}`); await onDone(); onClose(); }, 'Login deleted')} />
    </>
  );
}

export default function Logins() {
  const { canEdit, isOwner, user } = useSession();
  const logins = useLoad('/hr/users');
  const staff = useLoad('/hr/staff');
  const [making, setMaking] = useState(false);
  const [editing, setEditing] = useState(null);
  const people = staff.data || [];
  const without = people.filter((p) => p.status === 'active' && !p.linked_user_id);
  const reload = () => Promise.all([logins.reload(), staff.reload()]);
  // The server has the same rule: HR cannot change the owner or another HR login.
  const mayEdit = (login) => canEdit && (isOwner || login.user_id === user.user_id || !['super_admin', 'general_manager', 'hr'].includes(login.role));

  return (
    <Page
      title="Logins"
      about="Who can sign in, and what they can do."
      actions={canEdit && <Button onClick={() => setMaking(true)} disabled={!without.length} data-testid="new-login"><Plus /> New login</Button>}
    >
      <Panel flush>
        <Loaded state={logins}>
          {(list) => (list.length === 0 ? <Empty title="No logins" /> : (
            <Table>
              <thead><tr><th>Person</th><th>Can do</th><th>Employee record</th><th>State</th><th><span className="sr-only">Change</span></th></tr></thead>
              <tbody>
                {list.map((login) => (
                  <tr key={login.user_id} data-testid="login-row">
                    <td><Person name={login.name} sub={login.email} /></td>
                    <td className="whitespace-nowrap">{roleName(login.role)}</td>
                    <td className="whitespace-nowrap">{login.staff_link ? login.staff_link.employee_code : <span className="text-muted-foreground">Not linked</span>}</td>
                    <td><Pill tone={login.is_active === false ? 'bad' : 'good'}>{login.is_active === false ? 'Switched off' : 'Works'}</Pill></td>
                    <td className="text-right">{mayEdit(login) && <Button variant="outline" size="sm" onClick={() => setEditing(login)}>Change</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          ))}
        </Loaded>
      </Panel>
      {without.length > 0 && <p className="mt-3 text-sm text-muted-foreground">{without.length} working {without.length === 1 ? 'employee has' : 'employees have'} no login yet.</p>}
      {making && <GiveLogin people={without} onClose={() => setMaking(false)} onDone={reload} />}
      {editing && <EditLogin login={editing} people={people} onClose={() => setEditing(null)} onDone={reload} />}
    </Page>
  );
}
