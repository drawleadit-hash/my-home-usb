import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Pencil, Plus, Settings } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Field, Modal, Notice } from './ui';
import { api, errorCode, showError, useAction } from './lib';
import { BusyButton } from './kit';
import { usePeople, useSession } from './session';
import { AddField, CustomFieldBox, ManageFields } from './LeadFields';

const EMPTY = {
  name: '', phone: '', alt_phone: '', email: '', source: '', address: '', city: '', state: '', project_type: '', area_sqft: null,
  notes: '', custom_fields: {},
  // Not on this form any more. They are sent back as they are, so a change keeps them.
  company_name: '', location: '', budget_min: null, budget_max: null, expected_start: '',
};

/** Adds a lead to a part (`track`), or changes one when `lead` is given. The same form as the old Pre-Sales. */
export default function LeadForm({ lead, track = '', onClose, onSaved }) {
  const { options, can, user } = useSession();
  const people = usePeople(track ? `${track}.view` : 'leads.edit');
  const [form, setForm] = useState(() => {
    if (!lead) return { ...EMPTY, source: options.sources[0], owner_id: user.user_id };
    const data = Object.fromEntries(Object.keys(EMPTY).map((k) => [k, lead[k] ?? EMPTY[k]]));
    // The place of a newer lead comes from its city and state.
    if (lead.city || lead.state) data.location = '';
    return data;
  });
  const [box, setBox] = useState('');
  const [duplicate, setDuplicate] = useState(null);
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const text = (key, props) => <Input id={key} value={form[key]} onChange={(e) => set(key)(e.target.value)} {...props} />;
  const manages = can('settings.manage');

  const save = (allow_duplicate = false) => run(async () => {
    try {
      const { data } = lead ? await api.put(`/leads/${lead.lead_id}`, form) : await api.post('/leads', { ...form, allow_duplicate, track });
      onSaved(data);
    } catch (error) {
      if (errorCode(error) === 'duplicate') setDuplicate(error.response.data.detail);
      else showError(error);
    }
  });

  const sources = options.sources.includes(form.source) || !form.source ? options.sources : [form.source, ...options.sources];
  const fields = options.lead_fields || [];
  return (
    <>
      <Modal
        open={!box}
        wide
        onClose={onClose}
        title={(
          <span className="flex items-center justify-between gap-3 pr-6">
            <span>{lead ? `Change ${lead.number}` : 'Add New Lead'}</span>
            {manages && <Button type="button" variant="outline" size="sm" onClick={() => setBox('add')} data-testid="open-add-field"><Plus /> Add Field</Button>}
          </span>
        )}
        about="Enter lead details. Custom fields appear below."
        footer={(
          <>
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <BusyButton type="submit" form="lead-form" busy={busy} data-testid="save-lead">{lead ? 'Save' : <><Plus /> Create Lead</>}</BusyButton>
          </>
        )}
      >
        <form id="lead-form" onSubmit={(e) => { e.preventDefault(); save(); }} className="grid gap-4 sm:grid-cols-2">
          {duplicate && (
            <Notice
              tone="wait"
              className="sm:col-span-2"
              title={duplicate.message}
              action={!lead && <Button type="button" size="sm" variant="outline" onClick={() => save(true)} data-testid="add-anyway">Add anyway</Button>}
            >
              {duplicate.lead_id && <Link to={`/leads/${duplicate.lead_id}`} onClick={onClose} className="underline underline-offset-4">Open that lead</Link>}
            </Notice>
          )}
          <Field label="Name" htmlFor="name" required>{text('name', { required: true, minLength: 2, maxLength: 100, autoFocus: true, placeholder: 'Full name' })}</Field>
          <Field label="Source" htmlFor="source" required><Choice id="source" value={form.source} onChange={set('source')} options={sources.map((s) => [s, s])} /></Field>
          <Field label="Email" htmlFor="email">{text('email', { type: 'email', maxLength: 200, placeholder: 'email@example.com' })}</Field>
          <Field label="Phone" htmlFor="phone" required>{text('phone', { required: true, type: 'tel', maxLength: 24, placeholder: '+91 9876543210' })}</Field>
          <Field label="Alternative Phone" htmlFor="alt_phone">{text('alt_phone', { type: 'tel', maxLength: 24, placeholder: 'Optional secondary number' })}</Field>
          {!lead && can('leads.assign')
            ? <Field label="Lead owner" htmlFor="owner_id"><Choice id="owner_id" value={form.owner_id} onChange={set('owner_id')} options={people} /></Field>
            : <div className="hidden sm:block" />}
          <Field label="Address" htmlFor="address" className="sm:col-span-2">{text('address', { maxLength: 200, placeholder: 'Street address' })}</Field>
          <Field label="City" htmlFor="city">{text('city', { maxLength: 200, placeholder: 'City' })}</Field>
          <Field label="State" htmlFor="state">{text('state', { maxLength: 200, placeholder: 'State' })}</Field>

          {fields.length > 0 && (
            <div className="mt-1 flex items-center justify-between border-t border-border pt-4 sm:col-span-2">
              <span className="flex items-center gap-2 text-sm font-medium"><Settings className="h-4 w-4 text-primary" /> Custom Fields</span>
              {manages && <Button type="button" variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setBox('manage')} data-testid="manage-fields"><Pencil /> Manage</Button>}
            </div>
          )}
          {fields.filter((field) => !field.hidden).map((field) => (
            <Field key={field.field_id} label={field.label} required={!!field.required} htmlFor={`field-${field.field_id}`} className={field.field_type === 'textarea' ? 'sm:col-span-2' : ''}>
              <CustomFieldBox field={field} form={form} setForm={setForm} />
            </Field>
          ))}

          <Field label="Notes" htmlFor="notes" className="sm:col-span-2"><Textarea id="notes" value={form.notes} onChange={(e) => set('notes')(e.target.value)} maxLength={4000} rows={3} placeholder="Additional notes..." /></Field>
        </form>
      </Modal>
      {box === 'add' && <AddField onClose={() => setBox('')} />}
      {box === 'manage' && <ManageFields onClose={() => setBox('')} onAdd={() => setBox('add')} />}
    </>
  );
}
