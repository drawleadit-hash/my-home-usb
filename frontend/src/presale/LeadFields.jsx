/** The company's own fields on the lead form ("Custom Fields"): the boxes, and the dialogs to add and remove them. */
import { useState } from 'react';
import { Lock, Plus, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Confirm, Field, Modal, NumberBox } from './ui';
import { PROJECT_TYPES, api, count, dateText, useAction } from './lib';
import { BusyButton } from './kit';
import { useSession } from './session';

export const FIELD_TYPES = [['text', 'Text'], ['number', 'Number'], ['dropdown', 'Dropdown'], ['textarea', 'Long text'], ['date', 'Date']];

/** One field of the form. Built-in fields fill the lead's own key; the others its `custom_fields`. */
export function CustomFieldBox({ field, form, setForm }) {
  const id = `field-${field.field_id}`;
  if (field.builtin === 'project_type') {
    return <Choice id={id} value={form.project_type} onChange={(v) => setForm((f) => ({ ...f, project_type: v }))} empty={`Select ${field.label}`} options={Object.entries(PROJECT_TYPES)} />;
  }
  if (field.builtin === 'area_sqft') {
    return <NumberBox id={id} value={form.area_sqft} onChange={(v) => setForm((f) => ({ ...f, area_sqft: v }))} />;
  }
  const value = form.custom_fields[field.field_id] ?? '';
  const set = (v) => setForm((f) => ({ ...f, custom_fields: { ...f.custom_fields, [field.field_id]: v } }));
  switch (field.field_type) {
    case 'number': return <NumberBox id={id} value={value === '' ? null : value} onChange={set} />;
    case 'textarea': return <Textarea id={id} value={value} onChange={(e) => set(e.target.value)} maxLength={4000} rows={3} />;
    case 'date': return <Input id={id} type="date" value={value} onChange={(e) => set(e.target.value)} />;
    case 'dropdown': {
      // A choice taken out of the list stays on the leads that have it.
      const options = field.options.includes(value) || !value ? field.options : [value, ...field.options];
      return <Choice id={id} value={value} onChange={set} empty={`Select ${field.label}`} options={options.map((o) => [o, o])} />;
    }
    default: return <Input id={id} value={value} onChange={(e) => set(e.target.value)} maxLength={200} />;
  }
}

/** [label, text] of each filled field, for the lead's details. */
export function customFacts(fields, lead) {
  return fields.filter((f) => !f.builtin && !f.hidden).map((f) => {
    const value = lead.custom_fields?.[f.field_id];
    if (value === undefined || value === null || value === '') return null;
    const text = f.field_type === 'number' ? count(value) : f.field_type === 'date' ? dateText(value) : String(value);
    return [f.label, text];
  }).filter(Boolean);
}

export function AddField({ onClose }) {
  const { refresh } = useSession();
  const [form, setForm] = useState({ label: '', field_type: 'text', options: [] });
  const [option, setOption] = useState('');
  const [run, busy] = useAction();
  const addOption = () => {
    const text = option.trim();
    if (text && !form.options.includes(text)) setForm((f) => ({ ...f, options: [...f.options, text] }));
    setOption('');
  };
  const save = () => run(async () => {
    await api.post('/lead-fields', { ...form, options: form.field_type === 'dropdown' ? form.options : [] });
    await refresh();
    onClose();
  }, 'Field added');
  return (
    <Modal
      open
      onClose={onClose}
      title="Add custom field"
      about="A new field on the form of every lead."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="field-form" busy={busy} data-testid="save-field"><Plus /> Add field</BusyButton></>}
    >
      <form id="field-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <Field label="Name" htmlFor="field-label" required><Input id="field-label" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} required maxLength={100} placeholder="e.g. Plot size" autoFocus /></Field>
        <Field label="Field type" htmlFor="field-type"><Choice id="field-type" value={form.field_type} onChange={(v) => setForm({ ...form, field_type: v })} options={FIELD_TYPES} /></Field>
        {form.field_type === 'dropdown' && (
          <Field label="Choices" htmlFor="field-option" hint="Press Enter after each choice.">
            <div className="flex gap-2">
              <Input id="field-option" value={option} maxLength={100} onChange={(e) => setOption(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addOption(); } }} placeholder="Add a choice" />
              <Button type="button" variant="outline" size="icon" onClick={addOption} aria-label="Add the choice"><Plus /></Button>
            </div>
            {form.options.length > 0 && (
              <div className="flex flex-wrap gap-2 pt-1">
                {form.options.map((o) => (
                  <span key={o} className="inline-flex items-center gap-1 rounded-full bg-muted px-2.5 py-1 text-xs">
                    {o}
                    <button type="button" aria-label={`Remove ${o}`} className="rounded-full hover:text-destructive" onClick={() => setForm((f) => ({ ...f, options: f.options.filter((x) => x !== o) }))}><X className="h-3 w-3" /></button>
                  </span>
                ))}
              </div>
            )}
          </Field>
        )}
      </form>
    </Modal>
  );
}

export function ManageFields({ onClose, onAdd }) {
  const { options, refresh } = useSession();
  const [drop, setDrop] = useState(null);
  const [run, busy] = useAction();
  const remove = () => run(async () => {
    await api.delete(`/lead-fields/${drop.field_id}`);
    await refresh();
    setDrop(null);
  }, 'Field removed');
  const kind = Object.fromEntries(FIELD_TYPES);
  return (
    <>
      <Modal
        open={!drop}
        onClose={onClose}
        title="Manage custom fields"
        about="Removing a field takes it off the form. Leads keep what was filled in."
        footer={<><Button variant="outline" onClick={onClose}>Close</Button><Button onClick={onAdd} data-testid="add-field"><Plus /> Add field</Button></>}
      >
        <ul className="divide-y divide-border rounded-xl border border-border" data-testid="field-list">
          {options.lead_fields.map((f) => (
            <li key={f.field_id} className="flex items-center gap-3 px-3 py-2.5">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{f.label}</span>
                <span className="block truncate text-xs text-muted-foreground">{kind[f.field_type]}{f.field_type === 'dropdown' && f.options.length ? `: ${f.options.join(', ')}` : ''}</span>
              </span>
              {f.builtin
                ? <span className="inline-flex items-center gap-1 text-xs text-muted-foreground" title="Used by estimates and reports"><Lock className="h-3.5 w-3.5" /> Built in</span>
                : <Button variant="ghost" size="icon" aria-label={`Remove ${f.label}`} onClick={() => setDrop(f)} className="text-muted-foreground hover:text-destructive"><Trash2 /></Button>}
            </li>
          ))}
        </ul>
      </Modal>
      <Confirm open={!!drop} onClose={() => setDrop(null)} busy={busy} danger title={`Remove ${drop?.label}?`} about="It leaves the form of every lead. Leads keep what was filled in." yes="Remove" onYes={remove} />
    </>
  );
}
