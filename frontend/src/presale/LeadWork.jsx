/** Qualification with a score, and the customer's requirements. */
import { useState } from 'react';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Field, Notice, NumberBox, Panel, Pill } from './ui';
import { cn } from '@/lib/utils';
import { QUALITIES, RATINGS, api, useAction, when } from './lib';
import { BusyButton, Check, LinesEditor, cleanLines } from './kit';
import { useSession } from './session';

const DECISIONS = [['qualified', 'Qualified', 'Work on it now'], ['nurture', 'Keep in touch', 'Not ready yet'], ['disqualified', 'Not a fit', 'We cannot help']];

export function Qualify({ lead, reload, locked }) {
  const { scoring } = useSession().options;
  const saved = lead.qualification;
  const [answers, setAnswers] = useState(saved?.answers || {});
  const [decision, setDecision] = useState(saved?.decision || 'qualified');
  const [notes, setNotes] = useState(saved?.notes || '');
  const [run, busy] = useAction();
  // The same sum as on the server, so the score moves while answering.
  const best = scoring.criteria.reduce((s, c) => s + Math.max(...c.options.map((o) => o.points)), 0);
  const points = scoring.criteria.reduce((s, c) => s + (c.options.find((o) => o.key === answers[c.key])?.points || 0), 0);
  const score = best ? Math.round((points * 100) / best) : 0;
  const rating = score >= scoring.hot ? 'hot' : score >= scoring.warm ? 'warm' : 'cold';
  const missing = scoring.criteria.filter((c) => !c.options.some((o) => o.key === answers[c.key])).length;
  const save = () => run(async () => { await api.post(`/leads/${lead.lead_id}/qualification`, { answers, decision, notes }); await reload(); }, 'Saved');
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Questions" about={saved ? `Last saved by ${saved.by_name}, ${when(saved.at)}` : undefined} className="lg:col-span-2">
        <div className="space-y-6">
          {scoring.criteria.map((c) => (
            <fieldset key={c.key} disabled={locked}>
              <legend className="mb-2 text-sm font-medium">{c.label}</legend>
              <div className="flex flex-wrap gap-2">
                {c.options.map((o) => (
                  <label key={o.key} className={cn('cursor-pointer rounded-lg border px-3 py-2 text-sm transition-colors focus-within:ring-2 focus-within:ring-ring', answers[c.key] === o.key ? 'border-primary bg-primary-soft font-medium text-primary-strong' : 'border-border hover:bg-muted', locked && 'cursor-default opacity-70')}>
                    <input type="radio" name={`answer-${c.key}`} className="sr-only" checked={answers[c.key] === o.key} onChange={() => setAnswers({ ...answers, [c.key]: o.key })} />{o.label}
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
        </div>
      </Panel>
      <Panel title="Score" className="self-start">
        <p className="text-5xl font-semibold tracking-tight" data-testid="score">{score}</p>
        <div className="mt-2 flex items-center gap-2"><Pill tone={RATINGS[rating][1]}>{RATINGS[rating][0]}</Pill>{missing > 0 && <span className="text-sm text-muted-foreground">{missing} not answered</span>}</div>
        <fieldset disabled={locked} className="mt-5 space-y-2">
          <legend className="mb-2 text-sm font-medium">Decision</legend>
          {DECISIONS.map(([key, name, hint]) => (
            <label key={key} className="flex cursor-pointer items-center gap-2.5 text-sm">
              <input type="radio" name="decision" className="h-4 w-4 accent-[hsl(var(--primary))]" checked={decision === key} onChange={() => setDecision(key)} /><span>{name} <span className="text-muted-foreground">– {hint}</span></span>
            </label>
          ))}
          <Field label="Notes" htmlFor="q_notes" className="pt-3"><Textarea id="q_notes" value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} /></Field>
        </fieldset>
        {!locked && <BusyButton busy={busy} onClick={save} className="mt-4 w-full" data-testid="save-qualification">Save</BusyButton>}
      </Panel>
    </div>
  );
}

const FACING = [['north', 'North'], ['south', 'South'], ['east', 'East'], ['west', 'West'], ['north_east', 'North-east'], ['north_west', 'North-west'], ['south_east', 'South-east'], ['south_west', 'South-west']];
const APPROVAL = [['not_started', 'Not started'], ['applied', 'Applied'], ['approved', 'Approved']];
const EMPTY = {
  built_up_area: null, plot_area: null, plot_length: null, plot_width: null, floors: 1, bedrooms: 0, bathrooms: 0, kitchens: 1, parking: 0, facing: '',
  quality: 'standard', compound_wall: false, vastu: false, drawings_ready: false, approval_status: '', target_start: '', target_finish: '',
  must_have: [], materials: '', notes: '',
};

export function Requirements({ lead, reload, locked }) {
  const saved = lead.requirements;
  const [form, setForm] = useState(() => ({ ...EMPTY, built_up_area: lead.area_sqft, target_start: lead.expected_start || '', ...Object.fromEntries(Object.entries(saved || {}).filter(([k]) => k in EMPTY)) }));
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  if (!saved && lead.qualification?.decision !== 'qualified') return <Notice tone="wait">Qualify this lead first. Then you can record the requirements.</Notice>;

  const whole = (key, label) => <Field label={label} htmlFor={key}><NumberBox id={key} disabled={locked} value={form[key]} onChange={(v) => set(key)(v === null ? null : Math.round(v))} /></Field>;
  const size = (key, label, props) => <Field label={label} htmlFor={key} {...props}><NumberBox id={key} disabled={locked} value={form[key]} onChange={set(key)} /></Field>;
  const side = (key) => (value) => setForm((f) => {
    const next = { ...f, [key]: value };
    // Both sides known: fill the plot area, until it is typed by hand.
    const old = f.plot_length && f.plot_width ? Math.round(f.plot_length * f.plot_width) : null;
    if (next.plot_length && next.plot_width && (!f.plot_area || f.plot_area === old)) next.plot_area = Math.round(next.plot_length * next.plot_width);
    return next;
  });
  const save = () => run(async () => {
    const zero = Object.fromEntries(['bedrooms', 'bathrooms', 'kitchens', 'parking'].map((k) => [k, form[k] || 0]));
    await api.put(`/leads/${lead.lead_id}/requirements`, { ...form, ...zero, floors: form.floors || 1, must_have: cleanLines(form.must_have) });
    await reload();
  }, 'Requirements saved');

  return (
    <form onSubmit={(e) => { e.preventDefault(); save(); }} className="space-y-5">
      <Panel title="Building" about={saved ? `Last saved by ${saved.by_name}, ${when(saved.at)}` : 'The smart BOQ works from these numbers.'}>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {size('built_up_area', 'Built-up area, sqft', { required: true })}
          {whole('floors', 'Floors')}{whole('bedrooms', 'Bedrooms')}{whole('bathrooms', 'Bathrooms')}{whole('kitchens', 'Kitchens')}{whole('parking', 'Parking spaces')}
          <Field label="Finish" htmlFor="quality"><Choice id="quality" disabled={locked} value={form.quality} onChange={set('quality')} options={QUALITIES} /></Field>
          <Field label="Approval" htmlFor="approval"><Choice id="approval" disabled={locked} value={form.approval_status} onChange={set('approval_status')} empty="Not known" options={APPROVAL} /></Field>
        </div>
      </Panel>
      <Panel title="Plot">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Length, ft" htmlFor="plot_length"><NumberBox id="plot_length" disabled={locked} value={form.plot_length} onChange={side('plot_length')} /></Field>
          <Field label="Width, ft" htmlFor="plot_width"><NumberBox id="plot_width" disabled={locked} value={form.plot_width} onChange={side('plot_width')} /></Field>
          {size('plot_area', 'Plot area, sqft')}
          <Field label="Facing" htmlFor="facing"><Choice id="facing" disabled={locked} value={form.facing} onChange={set('facing')} empty="Not known" options={FACING} /></Field>
        </div>
        <div className="mt-5 flex flex-wrap gap-x-8 gap-y-3">
          <Check disabled={locked} checked={form.compound_wall} onChange={set('compound_wall')}>Compound wall and gate</Check>
          <Check disabled={locked} checked={form.vastu} onChange={set('vastu')}>Follow Vastu</Check>
          <Check disabled={locked} checked={form.drawings_ready} onChange={set('drawings_ready')}>Drawings are ready</Check>
        </div>
      </Panel>
      <Panel title="Wishes">
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Must have"><LinesEditor label="Must have" disabled={locked} value={form.must_have} onChange={set('must_have')} placeholder="For example: Pooja room" /></Field>
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <Field label="Start" htmlFor="target_start"><Input id="target_start" type="date" disabled={locked} value={form.target_start} onChange={(e) => set('target_start')(e.target.value)} /></Field>
              <Field label="Finish" htmlFor="target_finish"><Input id="target_finish" type="date" disabled={locked} value={form.target_finish} onChange={(e) => set('target_finish')(e.target.value)} /></Field>
            </div>
            <Field label="Materials and brands" htmlFor="materials"><Textarea id="materials" disabled={locked} maxLength={4000} value={form.materials} onChange={(e) => set('materials')(e.target.value)} /></Field>
            <Field label="Other notes" htmlFor="r_notes"><Textarea id="r_notes" disabled={locked} maxLength={4000} value={form.notes} onChange={(e) => set('notes')(e.target.value)} /></Field>
          </div>
        </div>
      </Panel>
      {!locked && <BusyButton type="submit" busy={busy} disabled={!form.built_up_area} data-testid="save-requirements">Save requirements</BusyButton>}
    </form>
  );
}
