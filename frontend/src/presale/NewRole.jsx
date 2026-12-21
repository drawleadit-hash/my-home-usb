/** The box to add a role of the company's own: its name, and what it may do. */
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Field, Modal } from './ui';
import { BusyButton, Check } from './kit';
import { api, give, take, useAction } from './lib';

/** `data`: the answer of /permissions. `onAdded` gets the new role: { key, name }. */
export default function NewRole({ data, onClose, onAdded }) {
  const [name, setName] = useState('');
  const [from, setFrom] = useState('');
  const [allowed, setAllowed] = useState([]);
  const [run, busy] = useAction();
  const needs = Object.fromEntries(data.permissions.map((p) => [p.key, p.needs]));
  const names = Object.fromEntries(data.permissions.map((p) => [p.key, p.label]));
  const start = (role) => { setFrom(role); setAllowed(role ? data.allowed[role] : []); };
  const add = () => run(async () => {
    const { data: role } = await api.post('/roles', { name, allowed });
    await onAdded(role);
  }, 'Role added');
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="New role"
      about="Name the role and choose what people with it may do. You can change this later in Settings."
      data-testid="new-role"
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="role-form" busy={busy} disabled={!allowed.length} data-testid="save-role">Add role</BusyButton></>}
    >
      <form id="role-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Role name" htmlFor="role_name" required><Input id="role_name" required minLength={2} maxLength={40} placeholder="Site Coordinator" value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Copy access from" htmlFor="role_from"><Choice id="role_from" value={from} onChange={start} empty="Start with nothing" options={data.roles.filter((r) => !r.locked).map((r) => [r.key, r.name])} /></Field>
        </div>
        <div>
          <p className="mb-2 flex items-baseline justify-between gap-3 text-[13px] font-medium">This role can <span className="text-xs font-normal tabular-nums text-muted-foreground">{allowed.length ? `${allowed.length} of ${data.permissions.length}` : 'Choose at least one'}</span></p>
          <div className="max-h-[42vh] space-y-4 overflow-y-auto rounded-xl border border-border p-4">
            {[...new Set(data.permissions.map((p) => p.group))].map((group) => (
              <fieldset key={group}>
                <legend className="mb-2 text-xs text-muted-foreground">{group}</legend>
                <div className="grid gap-x-6 gap-y-2.5 sm:grid-cols-2">
                  {data.permissions.filter((p) => p.group === group).map((p) => (
                    <Check key={p.key} checked={allowed.includes(p.key)} onChange={(on) => setAllowed((have) => (on ? give : take)(have, [p.key], needs))} data-testid={`new-role-${p.key}`}>
                      {p.label}{p.needs && <span className="block text-xs text-muted-foreground">Also needs: {names[p.needs]}</span>}
                    </Check>
                  ))}
                </div>
              </fieldset>
            ))}
          </div>
        </div>
      </form>
    </Modal>
  );
}
