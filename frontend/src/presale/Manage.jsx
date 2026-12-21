/** Reports, people, the audit log, and a person's own account. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Download, KeyRound, Pencil, Plus, SlidersHorizontal, Trash2, UserPlus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Confirm, Empty, Field, Figure, Figures, Loaded, Modal, Notice, Page, Panel, Person, Pill, Segments, Table } from './ui';
import { Bars } from './charts';
import { ago, api, download, planText, plural, rupees, shortRupees, todayIst, useAction, useLoad, useSlow, when } from './lib';
import { BusyButton, Facts, Pager, SearchBox } from './kit';
import { PasswordForm } from './Welcome';
import NewRole from './NewRole';
import { useSession } from './session';

// ==================== Reports ====================

const RANGES = [['month', 'This month'], ['quarter', 'Last 3 months'], ['year', 'Last 12 months'], ['all', 'All time'], ['own', 'Own dates']];
function rangeOf(kind) {
  const today = todayIst();
  const [y, m] = today.split('-').map(Number);
  const first = (back) => new Date(Date.UTC(y, m - 1 - back, 1)).toISOString().slice(0, 10);
  return { month: [first(0), today], quarter: [first(2), today], year: [first(11), today], all: ['', ''] }[kind];
}

export function Reports() {
  const [kind, setKind] = useState('quarter');
  const [dates, setDates] = useState(rangeOf('quarter'));
  const [run, busy] = useAction();
  const params = { start: dates[0], end: dates[1] };
  const state = useLoad('/reports', params);
  const pick = (next) => { setKind(next); if (next !== 'own') setDates(rangeOf(next)); };
  return (
    <Page title="Reports" about="About the leads that came in between these dates, and what became of them." actions={<Button variant="outline" disabled={busy} onClick={() => run(() => download('/reports/export', params))}><Download /> Download</Button>}>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <Segments items={RANGES} value={kind} onChange={pick} />
        {kind === 'own' && <><Input type="date" aria-label="From" className="w-40" value={dates[0]} max={dates[1] || undefined} onChange={(e) => setDates([e.target.value, dates[1]])} /><span className="text-sm text-muted-foreground">to</span><Input type="date" aria-label="To" className="w-40" value={dates[1]} min={dates[0] || undefined} onChange={(e) => setDates([dates[0], e.target.value])} /></>}
      </div>
      <Loaded state={state}>
        {({ summary: s, funnel, sources, people, lost_reasons: reasons }) => (
          <div className="space-y-6">
            <Figures>
              <Figure label="Leads" value={s.leads} note={`${s.won} won, ${s.lost} lost`} />
              <Figure label="Conversion" value={s.won + s.lost ? `${s.conversion_pct}%` : '–'} note="Won, of all closed deals" />
              <Figure label="Won value" value={shortRupees(s.won_value)} note={s.won ? `${shortRupees(s.average_deal)} on average` : 'No deals won'} />
              <Figure label="Quotations sent" value={s.quotations_sent} note={s.quotations_sent ? `${s.average_discount_pct}% average discount` : ''} />
              <Figure label="Days to win" value={s.days_to_win ?? '–'} note="From enquiry to won" />
            </Figures>
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel title="How far leads come" about="Leads that reached each stage."><Bars rows={funnel.map((f) => ({ key: f.stage, name: f.name, value: f.count, label: `${f.count} (${f.pct}%)` }))} empty="No leads in this time." /></Panel>
              <Panel title="Why deals are lost"><Bars rows={reasons.map((r) => ({ name: r.name, value: r.count, note: rupees(r.value) }))} empty="No lost deals in this time." /></Panel>
            </div>
            <Split title="By source" first="Source" rows={sources} />
            <Split title="By lead owner" first="Person" rows={people} />
          </div>
        )}
      </Loaded>
    </Page>
  );
}

const Split = ({ title, first, rows }) => (
  <Panel title={title} flush>
    {rows.length ? (
      <Table>
        <thead><tr><th>{first}</th>{['Leads', 'Qualified', 'Won', 'Lost', 'Conversion', 'Won value', 'Still open'].map((h) => <th key={h} className="text-right">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key || r.name}><td className="font-medium">{r.name}</td>{[r.leads, r.qualified, r.won, r.lost, r.won + r.lost ? `${r.conversion_pct}%` : '–', rupees(r.won_value), rupees(r.open_value)].map((v, i) => <td key={i} className="whitespace-nowrap text-right tabular-nums">{v}</td>)}</tr>
          ))}
        </tbody>
      </Table>
    ) : <Empty title="No leads in this time" />}
  </Panel>
);

// ==================== People: the "Create user" page ====================

export function People() {
  const { options, user: me, refresh, isOwner } = useSession();
  const state = useLoad('/users');
  const [box, setBox] = useState(null); // the person being changed
  const [shown, setShown] = useState(null); // a new password, shown once
  const [reset, setReset] = useState(null);
  const [run, busy] = useAction();
  const changed = () => { state.reload(); refresh(); };
  const newPassword = () => run(async () => {
    const { data } = await api.post(`/users/${reset.user_id}/password`);
    setShown({ name: reset.name, email: reset.email, password: data.password });
    setReset(null);
  });
  return (
    <Page title="Create user" about="Give your employees their own login and role, and manage the ones they have.">
      <CreateUser onCreated={(made) => { setShown(made); changed(); }} />
      <Panel flush className="mt-6" title="Users" about="Everyone who has a login.">
        <Loaded state={state}>
          {(rows) => (
            <Table>
              <thead><tr><th>Person</th><th>Role</th><th>Phone</th><th>Last sign-in</th><th>Login</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {rows.map((u) => (
                  <tr key={u.user_id} data-testid="person-row">
                    <td><Person name={u.name} sub={u.email} /></td><td className="whitespace-nowrap">{u.role_name}</td><td className="whitespace-nowrap">{u.phone || '–'}</td>
                    <td className="whitespace-nowrap text-muted-foreground">{u.last_login_at ? ago(u.last_login_at) : 'Never'}</td>
                    <td><Pill tone={u.is_active ? 'good' : 'quiet'}>{u.is_active ? 'On' : 'Off'}</Pill></td>
                    <td className="whitespace-nowrap text-right">
                      {(isOwner || u.role !== 'business_owner') && (
                        <>
                          <Button variant="ghost" size="icon" onClick={() => setBox(u)} aria-label={`Change ${u.name}`}><Pencil /></Button>
                          {u.user_id !== me.user_id && <Button variant="ghost" size="icon" onClick={() => setReset(u)} aria-label={`New password for ${u.name}`}><KeyRound /></Button>}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Loaded>
      </Panel>
      {box && <PersonForm person={box} self={box.user_id === me.user_id} roles={Object.entries(options.roles)} onClose={() => setBox(null)} onSaved={() => { setBox(null); changed(); }} />}
      <Confirm open={!!reset} onClose={() => setReset(null)} busy={busy} title={`New password for ${reset?.name}?`} about="The old password stops working at once, and they are signed out." yes="Make a new password" onYes={newPassword} />
      {shown && (
        <Modal open onClose={() => setShown(null)} title={`First password for ${shown.name}`} about="Give it to them now. It is not shown again, and they choose their own at the first sign-in." footer={<Button onClick={() => setShown(null)}>Done</Button>}>
          <Facts className="sm:grid-cols-1" items={[['Email', shown.email], ['Password', <code key="p" className="select-all rounded-md bg-muted px-2 py-1 text-base" data-testid="first-password">{shown.password}</code>]]} />
        </Modal>
      )}
    </Page>
  );
}

const NEW_USER = { name: '', email: '', phone: '', role: 'presales_executive' };

/** Name, email, phone and role: the same boxes for a new user and for changing one. `onNewRole` shows a + next to the roles. */
function UserFields({ id, form, set, roles, person, self, onNewRole }) {
  return (
    <>
      <Field label="Name" htmlFor={`${id}_name`} required><Input id={`${id}_name`} required minLength={2} maxLength={100} value={form.name} onChange={set('name')} /></Field>
      <Field label="Email" htmlFor={`${id}_email`} required hint={person ? 'The email cannot be changed.' : 'They sign in with this.'}><Input id={`${id}_email`} type="email" required maxLength={200} disabled={!!person} value={form.email} onChange={set('email')} /></Field>
      <Field label="Phone" htmlFor={`${id}_phone`}><Input id={`${id}_phone`} type="tel" maxLength={24} value={form.phone} onChange={set('phone')} /></Field>
      <Field label="Role" htmlFor={`${id}_role`} required>
        <div className="flex gap-2">
          <Choice id={`${id}_role`} required disabled={self} value={form.role} onChange={set('role')} options={roles} />
          {onNewRole && <Button type="button" variant="outline" size="icon" className="h-9 w-9 shrink-0" onClick={onNewRole} aria-label="Add a new role" title="Add a new role" data-testid="add-role"><Plus /></Button>}
        </div>
      </Field>
    </>
  );
}

/** The box at the top of the page: a login for an employee, next to what their role may do. */
function CreateUser({ onCreated }) {
  const { options, permissions, isOwner, can, refresh } = useSession();
  const access = useLoad('/permissions');
  const [form, setForm] = useState(NEW_USER);
  const [adding, setAdding] = useState(false); // the box for a new role is open
  const [run, busy] = useAction();
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? e.target.value : e }));
  // Nobody can give a role that may do more than they may themselves (the server checks it too).
  const mayGive = (role) => isOwner || (role !== 'business_owner' && (access.data?.allowed[role] || []).every((p) => permissions.includes(p)));
  const roles = Object.entries(options.roles).filter(([key]) => mayGive(key));
  const role = roles.some(([key]) => key === form.role) ? form.role : roles[0]?.[0] || '';
  const create = () => run(async () => {
    const { data } = await api.post('/users', { ...form, role });
    setForm({ ...NEW_USER, role });
    onCreated({ name: data.user.name, email: data.user.email, password: data.password });
  }, 'User created');
  const roleAdded = async (made) => {
    await Promise.all([access.reload(), refresh()]);
    set('role')(made.key);
    setAdding(false);
  };
  return (
    <Panel title="New user" about="Enter the employee’s details and choose their role. You get a first password to give them." data-testid="create-user">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <form onSubmit={(e) => { e.preventDefault(); create(); }}>
          <div className="grid gap-4 sm:grid-cols-2"><UserFields id="new" form={{ ...form, role }} set={set} roles={roles} onNewRole={isOwner && access.data ? () => setAdding(true) : undefined} /></div>
          <div className="mt-5 flex flex-wrap gap-2">
            <BusyButton type="submit" busy={busy} disabled={!role} data-testid="save-person"><UserPlus /> Create user</BusyButton>
            <Button type="button" variant="outline" disabled={busy} onClick={() => setForm(NEW_USER)}>Clear</Button>
          </div>
        </form>
        <div className="rounded-xl bg-muted/50 p-4" data-testid="role-access">
          <Loaded state={access}>
            {(data) => (
              <>
                <h3 className="text-sm font-semibold">{options.roles[role] || 'This role'} can</h3>
                <RoleAccess permissions={data.permissions} allowed={data.allowed[role] || []} />
                {isOwner && can('settings.manage') && <Link to={`/settings?tab=permissions&role=${role}`} data-testid="change-role" className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1.5 text-xs font-semibold text-primary-foreground transition hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><SlidersHorizontal className="h-3.5 w-3.5" /> Change what this role can do</Link>}
              </>
            )}
          </Loaded>
        </div>
      </div>
      {adding && <NewRole data={access.data} onClose={() => setAdding(false)} onAdded={roleAdded} />}
    </Panel>
  );
}

function RoleAccess({ permissions, allowed }) {
  const mine = permissions.filter((p) => allowed.includes(p.key));
  if (!mine.length) return <p className="mt-2 text-sm text-muted-foreground">Nothing yet.</p>;
  return (
    <dl className="mt-3 max-h-64 space-y-3 overflow-y-auto pr-1 text-sm" tabIndex={0} aria-label="What this role may do">
      {[...new Set(mine.map((p) => p.group))].map((group) => (
        <div key={group}>
          <dt className="text-xs text-muted-foreground">{group}</dt>
          {mine.filter((p) => p.group === group).map((p) => <dd key={p.key} className="mt-1 flex items-start gap-2"><Check className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />{p.label}</dd>)}
        </div>
      ))}
    </dl>
  );
}

function PersonForm({ person, self, roles, onClose, onSaved }) {
  const { isOwner } = useSession();
  const [form, setForm] = useState({ name: person.name, email: person.email || '', phone: person.phone || '', role: person.role, is_active: person.is_active });
  const [run, busy] = useAction();
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? e.target.value : e }));
  const save = () => run(async () => {
    await api.patch(`/users/${person.user_id}`, { name: form.name, phone: form.phone, ...(self ? {} : { role: form.role, is_active: form.is_active }) });
    onSaved();
  }, 'Saved');
  return (
    <Modal open onClose={onClose} title={person.name} footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="person-form" busy={busy}>Save</BusyButton></>}>
      <form id="person-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <UserFields id="p" form={form} set={set} person={person} self={self} roles={roles.filter(([k]) => isOwner || k !== 'business_owner' || form.role === k)} />
        {!self && <Field label="Login" htmlFor="p_active"><Choice id="p_active" value={form.is_active ? 'on' : 'off'} onChange={(v) => set('is_active')(v === 'on')} options={[['on', 'On'], ['off', 'Off: they cannot sign in']]} /></Field>}
      </form>
    </Modal>
  );
}

// ==================== Audit log ====================

const ENTITIES = [['lead', 'Leads'], ['visit', 'Site visits'], ['estimate', 'Estimates'], ['proposal', 'Proposals'], ['quotation', 'Quotations'], ['followup', 'Follow-ups'], ['rate', 'Rates'], ['user', 'People and logins'], ['settings', 'Settings'], ['permissions', 'Permissions'], ['report', 'Reports']];

export function Audit() {
  const [form, setForm] = useState({ search: '', entity: '', start: '', end: '' });
  const [page, setPage] = useState(1);
  const search = useSlow(form.search);
  const state = useLoad('/audit', { ...form, search, page, size: 25 });
  const set = (key) => (value) => { setForm((f) => ({ ...f, [key]: value })); setPage(1); };
  return (
    <Page title="Audit log" about="Who did what, and when. Nobody can change or delete these lines.">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <SearchBox value={form.search} onChange={set('search')} placeholder="Person or action" />
        <Choice aria-label="Part" className="w-auto" value={form.entity} onChange={set('entity')} empty="Everything" options={ENTITIES} />
        <Input type="date" aria-label="From" className="w-40" value={form.start} onChange={(e) => set('start')(e.target.value)} /><span className="text-sm text-muted-foreground">to</span>
        <Input type="date" aria-label="To" className="w-40" value={form.end} onChange={(e) => set('end')(e.target.value)} />
      </div>
      <Panel flush>
        <Loaded state={state}>
          {({ rows, total, size }) => (rows.length ? (
            <>
              <Table>
                <thead><tr><th>When</th><th>Who</th><th>What</th><th>From</th></tr></thead>
                <tbody>{rows.map((r) => <tr key={r.audit_id} data-testid="audit-row"><td className="whitespace-nowrap text-muted-foreground">{when(r.at)}</td><td className="whitespace-nowrap font-medium">{r.user_name}</td><td className="min-w-[16rem]">{r.text}</td><td className="whitespace-nowrap text-muted-foreground">{r.ip}</td></tr>)}</tbody>
              </Table>
              <Pager page={page} size={size} total={total} onChange={setPage} />
            </>
          ) : <Empty title="Nothing found">Try other words or dates.</Empty>)}
        </Loaded>
      </Panel>
    </Page>
  );
}

// ==================== My account ====================

export function Account() {
  const { user, company, permissions, refresh, signOut } = useSession();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [run, busy] = useAction();
  const deleteAccount = async () => {
    const deleted = await run(async () => {
      await api.delete('/auth/account');
      await signOut();
    }, 'Your login has been deleted');
    if (deleted) setConfirmDelete(false);
  };
  return (
    <Page title="My account" className="max-w-3xl">
      <div className="space-y-5">
        <Panel title="About me"><Facts items={[['Name', user.name], ['Email', user.email], ['Role', user.role_name], ['Company', company.name], ['Plan', planText(company.plan)], ['Phone', user.phone], ['Access', plural(permissions.length, 'permission')]]} /></Panel>
        <Panel title="Change my password" about="Other devices are signed out."><div className="max-w-sm"><PasswordForm onDone={refresh} /></div></Panel>
        {user.role !== 'business_owner' && (
          <Panel title="Delete my account" about="This permanently removes your login. Your company's work and data will not be deleted.">
            <Button variant="destructive" onClick={() => setConfirmDelete(true)}><Trash2 /> Delete my account</Button>
          </Panel>
        )}
      </div>
      <Confirm
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        onYes={deleteAccount}
        busy={busy}
        title="Delete your account?"
        about="You will immediately lose access and be signed out on every device. This cannot be undone. Your company’s work and data will remain."
        yes="Delete my account"
        danger
      />
    </Page>
  );
}

export const NoAccess = () => <Page title="No access" className="max-w-2xl"><Notice tone="wait">Your role cannot open this page. Ask the Business Owner for access.</Notice></Page>;
