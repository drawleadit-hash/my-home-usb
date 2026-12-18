import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Field, Modal, Notice, NumberBox } from './ui';
import { PROJECT_TYPES, api, errorCode, showError, useAction } from './lib';
import { BusyButton } from './kit';
import { usePeople, useSession } from './session';

const EMPTY = {
  name: '', company_name: '', phone: '', alt_phone: '', email: '', source: '', project_type: 'new_house', location: '', area_sqft: null,
  budget_min: null, budget_max: null, expected_start: '', notes: '',
};

/** Adds a lead to a part (`track`), or changes one when `lead` is given. */
export default function LeadForm({ lead, track = '', onClose, onSaved }) {
  const { options, can, user } = useSession();
  const people = usePeople(track ? `${track}.view` : 'leads.edit');
  const [form, setForm] = useState(() => (lead
    ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, lead[k] ?? EMPTY[k]]))
    : { ...EMPTY, source: options.sources[0], owner_id: user.user_id }));
  const [duplicate, setDuplicate] = useState(null);
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const text = (key, props) => <Input id={key} value={form[key]} onChange={(e) => set(key)(e.target.value)} {...props} />;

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
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={lead ? `Change ${lead.number}` : 'New lead'}
      about={lead ? undefined : 'Start with the name, phone and source. The rest can come later.'}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="lead-form" busy={busy} data-testid="save-lead">{lead ? 'Save' : 'Add lead'}</BusyButton></>}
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
        <Field label="Customer name" htmlFor="name" required>{text('name', { required: true, minLength: 2, maxLength: 100, autoFocus: true })}</Field>
        <Field label="Phone" htmlFor="phone" required>{text('phone', { required: true, type: 'tel', maxLength: 24 })}</Field>
        <Field label="Source" htmlFor="source" required><Choice id="source" value={form.source} onChange={set('source')} options={sources.map((s) => [s, s])} /></Field>
        <Field label="Project type" htmlFor="project_type" required><Choice id="project_type" value={form.project_type} onChange={set('project_type')} options={Object.entries(PROJECT_TYPES)} /></Field>
        <Field label="Place" htmlFor="location">{text('location', { maxLength: 200, placeholder: 'Area and city' })}</Field>
        <Field label="Area in sqft" htmlFor="area_sqft"><NumberBox id="area_sqft" value={form.area_sqft} onChange={set('area_sqft')} /></Field>
        <Field label="Lowest budget" htmlFor="budget_min"><NumberBox id="budget_min" prefix="₹" value={form.budget_min} onChange={set('budget_min')} /></Field>
        <Field label="Highest budget" htmlFor="budget_max"><NumberBox id="budget_max" prefix="₹" value={form.budget_max} onChange={set('budget_max')} /></Field>
        <Field label="Company" htmlFor="company_name">{text('company_name', { maxLength: 200 })}</Field>
        <Field label="Email" htmlFor="email">{text('email', { type: 'email', maxLength: 200 })}</Field>
        <Field label="Second phone" htmlFor="alt_phone">{text('alt_phone', { type: 'tel', maxLength: 24 })}</Field>
        <Field label="Wants to start on" htmlFor="expected_start">{text('expected_start', { type: 'date' })}</Field>
        {!lead && can('leads.assign') && <Field label="Lead owner" htmlFor="owner_id"><Choice id="owner_id" value={form.owner_id} onChange={set('owner_id')} options={people} /></Field>}
        <Field label="Notes" htmlFor="notes" className="sm:col-span-2"><Textarea id="notes" value={form.notes} onChange={(e) => set('notes')(e.target.value)} maxLength={4000} rows={3} /></Field>
      </form>
    </Modal>
  );
}
