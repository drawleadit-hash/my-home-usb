/** The settings of one section: its name and icon, and what only it has (stages, fields, lists, kinds). */
import { useState } from 'react';
import { Lock, Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import { Choice, Field, Notice, Segments } from '../ui';
import { LinesEditor } from '../kit';
import { ICONS, iconOf } from '../menu';
import { SortableItem, SortableList } from './Sortable';

const FIELD_TYPES = [['text', 'Short text'], ['textarea', 'Long text'], ['number', 'Number'], ['dropdown', 'List of choices'], ['date', 'Date']];
const SWATCHES = ['#64748b', '#B14E2F', '#d97706', '#ca8a04', '#65a30d', '#15803d', '#0891b2', '#2563eb', '#7c3aed', '#db2777', '#dc2626', '#78716c'];
const newKey = () => `cs_${Math.random().toString(36).slice(2, 10).padEnd(8, '0')}`;

function Block({ title, about, children, actions }) {
  return (
    <section className="rounded-2xl border border-border bg-card p-4 sm:p-5">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{title}</h3>
          {about && <p className="mt-0.5 text-xs text-muted-foreground">{about}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

function General({ section, info, icons, onChange }) {
  return (
    <Block title="Name and icon" about="How this section appears in the menu and on its pages.">
      <Field label="Section name" htmlFor="section-name">
        <Input id="section-name" maxLength={40} value={section.label} onChange={(e) => onChange({ label: e.target.value })} data-testid="section-name" />
      </Field>
      <p className="mb-2 mt-4 text-sm font-medium">Icon</p>
      <div className="grid grid-cols-7 gap-1.5 sm:grid-cols-9">
        {icons.filter((n) => ICONS[n]).map((name) => {
          const Icon = ICONS[name];
          const on = (section.icon || info.icon) === name;
          return (
            <button key={name} type="button" onClick={() => onChange({ icon: name })} aria-label={name} aria-pressed={on}
              className={cn('flex aspect-square items-center justify-center rounded-xl border transition',
                on ? 'border-primary bg-primary text-primary-foreground shadow-brand' : 'border-border hover:border-primary/50 hover:bg-muted')}>
              <Icon className="h-4 w-4" />
            </button>
          );
        })}
      </div>
      {!info.can_switch_off && <p className="mt-4 flex items-center gap-1.5 text-xs text-muted-foreground"><Lock className="h-3.5 w-3.5" /> This section is always on.</p>}
    </Block>
  );
}

function ColorDot({ value, onChange, label }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-label={`Colour of ${label}`} aria-expanded={open}
        className="h-7 w-7 rounded-full ring-2 ring-background ring-offset-1 ring-offset-border transition hover:scale-110" style={{ background: value }} />
      {open && (
        <div className="absolute left-0 top-9 z-20 grid w-44 grid-cols-6 gap-1.5 rounded-xl border border-border bg-popover p-2 shadow-xl">
          {SWATCHES.map((c) => (
            <button key={c} type="button" aria-label={c} onClick={() => { onChange(c); setOpen(false); }}
              className={cn('h-6 w-6 rounded-full transition hover:scale-110', c === value && 'ring-2 ring-foreground ring-offset-1')} style={{ background: c }} />
          ))}
        </div>
      )}
    </div>
  );
}

function Stages({ rows, onChange, counts, locked, closed = false }) {
  const put = (key, change) => onChange(rows.map((r) => (r.key === key ? { ...r, ...change } : r)));
  const row = (r, handle) => {
    const n = counts[r.key] || 0;
    const fixed = locked.includes(r.key);
    const custom = r.key.startsWith('cs_');
    const busy = !closed && n > 0;
    return (
      <div className={cn('flex items-center gap-2 rounded-xl border border-border bg-background p-2 transition', !r.enabled && 'opacity-60')} data-testid={`stage-row-${r.key}`}>
        {handle}
        <ColorDot value={r.color} label={r.label} onChange={(color) => put(r.key, { color })} />
        <Input aria-label="Stage name" maxLength={40} value={r.label} onChange={(e) => put(r.key, { label: e.target.value })} className="h-8 min-w-0 flex-1" />
        {n > 0 && <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground" title="Open leads in this stage">{n}</span>}
        {fixed ? (
          <span title="This stage has its own rules, so it stays on" className="flex w-9 justify-center text-muted-foreground"><Lock className="h-3.5 w-3.5" /></span>
        ) : (
          <Switch checked={r.enabled} disabled={r.enabled && busy} onCheckedChange={(on) => put(r.key, { enabled: on })}
            title={r.enabled && busy ? 'Move its leads to another stage first' : undefined} aria-label={`${r.label} on`} />
        )}
        {custom && (
          <Button type="button" variant="ghost" size="icon" className="h-8 w-8" disabled={busy} title={busy ? 'Move its leads to another stage first' : 'Remove'}
            onClick={() => onChange(rows.filter((x) => x.key !== r.key))} aria-label={`Remove ${r.label}`}><Trash2 className="h-4 w-4" /></Button>
        )}
      </div>
    );
  };
  if (closed) return <div className="space-y-2">{rows.map((r) => <div key={r.key}>{row(r, <span className="w-6" />)}</div>)}</div>;
  return (
    <SortableList items={rows} idOf={(r) => r.key} onMove={onChange}>
      <div className="space-y-2">
        {rows.map((r) => <SortableItem key={r.key} id={r.key} label={r.label}>{(handle) => row(r, handle)}</SortableItem>)}
      </div>
    </SortableList>
  );
}

export function StagesBlock({ part, design, setDesign, data }) {
  const rows = design.stages[part];
  const set = (next) => setDesign({ ...design, stages: { ...design.stages, [part]: next } });
  const add = () => set([...rows, { key: newKey(), label: `New stage ${rows.length + 1}`, color: SWATCHES[(rows.length * 5) % SWATCHES.length], enabled: true }]);
  return (
    <Block title="Pipeline stages" about="Rename, recolour, drag into order, switch off, or add your own. Stages with a lock keep their rules."
      actions={<Button type="button" size="sm" variant="outline" onClick={add} disabled={rows.length >= 25} data-testid={`add-stage-${part}`}><Plus /> Stage</Button>}>
      <Stages rows={rows} onChange={set} counts={data.stage_counts} locked={data.locked_stages} />
      {part === 'sale' && (
        <div className="mt-5">
          <p className="mb-2 text-sm font-medium">How a deal ends</p>
          <Stages closed rows={design.stages.closed} counts={{}} locked={data.locked_stages}
            onChange={(closed) => setDesign({ ...design, stages: { ...design.stages, closed } })} />
        </div>
      )}
    </Block>
  );
}

export function FieldsBlock({ design, setDesign }) {
  const fields = design.lead_fields;
  const set = (next) => setDesign({ ...design, lead_fields: next });
  const put = (i, change) => set(fields.map((f, n) => (n === i ? { ...f, ...change } : f)));
  const [draft, setDraft] = useState({ label: '', field_type: 'text', options: '' });
  const add = (e) => {
    e.preventDefault();
    if (!draft.label.trim()) return;
    set([...fields, { field_id: '', tmp: `new-${Date.now()}`, label: draft.label.trim(), field_type: draft.field_type, required: false, hidden: false,
      options: draft.field_type === 'dropdown' ? draft.options.split(',').map((o) => o.trim()).filter(Boolean) : [] }]);
    setDraft({ label: '', field_type: 'text', options: '' });
  };
  const idOf = (f, i) => f.field_id || f.tmp || `new-${i}`;
  const withIds = fields.map((f, i) => ({ ...f, _id: idOf(f, i) }));
  return (
    <Block title="Lead form fields" about="The extra fields on every lead. Mark them required, hide them, or drag them into order. Values stay on leads when a field goes.">
      <SortableList items={withIds} idOf={(f) => f._id} onMove={(next) => set(next.map(({ _id, ...f }) => f))}>
        <div className="space-y-2">
          {withIds.map((f, i) => (
            <SortableItem key={f._id} id={f._id} label={f.label}>
              {(handle) => (
                <div className={cn('rounded-xl border border-border bg-background p-2', f.hidden && 'opacity-60')} data-testid={`field-row-${i}`}>
                  <div className="flex items-center gap-2">
                    {handle}
                    <Input aria-label="Field name" maxLength={100} value={f.label} onChange={(e) => put(i, { label: e.target.value })} className="h-8 min-w-0 flex-1" />
                    <span className="hidden shrink-0 rounded-md bg-muted px-2 py-1 text-[11px] text-muted-foreground sm:inline">{FIELD_TYPES.find(([k]) => k === f.field_type)?.[1]}</span>
                    {f.builtin ? <span title="Used by estimates and reports, so it stays" className="flex w-8 justify-center text-muted-foreground"><Lock className="h-3.5 w-3.5" /></span> : (
                      <Button type="button" variant="ghost" size="icon" className="h-8 w-8" onClick={() => set(fields.filter((_, n) => n !== i))} aria-label={`Remove ${f.label}`}><Trash2 className="h-4 w-4" /></Button>
                    )}
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2 pl-8 text-xs">
                    <label className="flex items-center gap-2"><Switch checked={!!f.required} onCheckedChange={(v) => put(i, { required: v, hidden: v ? false : f.hidden })} aria-label={`${f.label} required`} /> Required</label>
                    {!f.builtin && <label className="flex items-center gap-2"><Switch checked={!!f.hidden} disabled={f.required} onCheckedChange={(v) => put(i, { hidden: v })} aria-label={`${f.label} hidden`} /> Hidden</label>}
                    {f.field_type === 'dropdown' && !f.builtin && (
                      <Input aria-label={`Choices of ${f.label}`} value={f.options.join(', ')} placeholder="Choices, separated by commas"
                        onChange={(e) => put(i, { options: e.target.value.split(',').map((o) => o.trimStart()) })}
                        onBlur={() => put(i, { options: f.options.map((o) => o.trim()).filter(Boolean) })} className="h-7 min-w-[12rem] flex-1 text-xs" />
                    )}
                  </div>
                </div>
              )}
            </SortableItem>
          ))}
        </div>
      </SortableList>
      <form onSubmit={add} className="mt-4 grid gap-2 rounded-xl border border-dashed border-border p-3 sm:grid-cols-[1fr_10rem_auto]">
        <Input aria-label="New field name" maxLength={100} placeholder="New field, e.g. Plot facing" value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} data-testid="new-field-name" />
        <Choice aria-label="New field type" value={draft.field_type} onChange={(v) => setDraft({ ...draft, field_type: v })} options={FIELD_TYPES} />
        <Button type="submit" variant="outline" disabled={!draft.label.trim() || fields.length >= 30} data-testid="add-field"><Plus /> Add</Button>
        {draft.field_type === 'dropdown' && (
          <Input aria-label="Choices" className="sm:col-span-3" placeholder="Choices, separated by commas: East, West, North, South" value={draft.options} onChange={(e) => setDraft({ ...draft, options: e.target.value })} />
        )}
      </form>
    </Block>
  );
}

function KindsBlock({ design, setDesign }) {
  const put = (key, change) => setDesign({ ...design, followup_kinds: design.followup_kinds.map((k) => (k.key === key ? { ...k, ...change } : k)) });
  return (
    <Block title="Kinds of follow-up" about="Rename them, or switch off the ones your team does not use. Old follow-ups keep theirs.">
      <div className="space-y-2">
        {design.followup_kinds.map((k) => (
          <div key={k.key} className="flex items-center gap-2 rounded-xl border border-border bg-background p-2">
            <Input aria-label="Kind name" maxLength={40} value={k.label} onChange={(e) => put(k.key, { label: e.target.value })} className="h-8 flex-1" />
            <Switch checked={k.enabled} onCheckedChange={(on) => put(k.key, { enabled: on })} aria-label={`${k.label} on`} />
          </div>
        ))}
      </div>
    </Block>
  );
}

export function ListBlock({ title, about, value, onChange, label }) {
  return <Block title={title} about={about}><LinesEditor label={label} value={value} onChange={onChange} placeholder={`Add a ${label.toLowerCase()}`} /></Block>;
}

/** The tabs each section has. Every section has General; some have more. */
function partsOf(key) {
  return {
    presale: [['general', 'General'], ['stages', 'Stages'], ['fields', 'Lead form'], ['sources', 'Sources']],
    sale: [['general', 'General'], ['stages', 'Stages'], ['lost', 'Lost reasons']],
    followups: [['general', 'General'], ['kinds', 'Kinds']],
  }[key] || [['general', 'General']];
}

export default function Configure({ sectionKey, design, setDesign, data }) {
  const [part, setPart] = useState('general');
  const parts = partsOf(sectionKey);
  const now = parts.some(([k]) => k === part) ? part : 'general';
  const section = design.sections.find((s) => s.key === sectionKey);
  const info = data.catalog.find((c) => c.key === sectionKey) || {};
  if (!section) return null;
  const Icon = iconOf(section.icon, info.icon);
  const put = (change) => setDesign({ ...design, sections: design.sections.map((s) => (s.key === sectionKey ? { ...s, ...change } : s)) });
  return (
    <div className="space-y-4" data-testid="configure-panel">
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#B14E2F] text-white shadow-brand"><Icon className="h-5 w-5" /></span>
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Configure</p>
          <h2 className="truncate text-lg font-semibold">{section.label || info.label}</h2>
        </div>
      </div>
      {!section.enabled && <Notice tone="wait">This section is off. Its pages are hidden and its data is kept; switch it on to bring everything back.</Notice>}
      {parts.length > 1 && <Segments items={parts} value={now} onChange={setPart} />}
      {now === 'general' && <General section={section} info={info} icons={data.icons} onChange={put} />}
      {now === 'stages' && <StagesBlock part={sectionKey} design={design} setDesign={setDesign} data={data} />}
      {now === 'fields' && <FieldsBlock design={design} setDesign={setDesign} />}
      {now === 'sources' && <ListBlock title="Lead sources" about="Where enquiries come from. Leads keep a source that was taken out." label="Source" value={design.sources} onChange={(sources) => setDesign({ ...design, sources })} />}
      {now === 'lost' && <ListBlock title="Reasons for lost deals" about="Chosen when a deal is marked lost; shown in the reports." label="Reason" value={design.lost_reasons} onChange={(lost_reasons) => setDesign({ ...design, lost_reasons })} />}
      {now === 'kinds' && <KindsBlock design={design} setDesign={setDesign} />}
    </div>
  );
}
