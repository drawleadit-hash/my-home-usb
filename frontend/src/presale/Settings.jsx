/** Settings of the product: company, lists, scoring, prices, texts, and what each role may do. */
import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Plus, Trash2, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Field, Loaded, Notice, NumberBox, Page, Panel, Segments, Table } from './ui';
import { API, api, useAction, useLoad } from './lib';
import { BusyButton, Check, LinesEditor, PairsEditor, cleanLines, cleanPairs } from './kit';
import { useSession } from './session';

const TABS = [['company', 'Company'], ['leads', 'Leads and scoring'], ['estimate', 'Estimates'], ['proposal', 'Proposals'], ['quotation', 'Quotations'], ['permissions', 'Permissions']];
const PARTS = ['company', 'sources', 'lost_reasons', 'require_site_visit', 'scoring', 'estimate', 'quotation', 'proposal'];

export default function Settings() {
  const [params, setParams] = useSearchParams();
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab') : 'company';
  const state = useLoad('/settings');
  return (
    <Page title="Settings" className="max-w-5xl">
      <Segments items={TABS} value={tab} onChange={(t) => setParams(t === 'company' ? {} : { tab: t }, { replace: true })} className="mb-5" />
      {tab === 'permissions' ? <Permissions /> : <Loaded state={state}>{(data) => <Form data={data} tab={tab} reload={state.reload} />}</Loaded>}
    </Page>
  );
}

function ready(form) {
  const texts = form.proposal;
  return {
    ...form,
    sources: cleanLines(form.sources),
    lost_reasons: cleanLines(form.lost_reasons),
    quotation: { ...form.quotation, terms: cleanLines(form.quotation.terms), payment_schedule: cleanPairs(form.quotation.payment_schedule, 'percent', true) },
    proposal: { ...texts, ...Object.fromEntries(['scope', 'inclusions', 'exclusions', 'deliverables', 'terms'].map((k) => [k, cleanLines(texts[k])])), timeline: cleanPairs(texts.timeline, 'duration') },
  };
}

function Form({ data, tab, reload }) {
  const { refresh } = useSession();
  const [form, setForm] = useState(() => Object.fromEntries(PARTS.map((k) => [k, data[k]])));
  const [saved, setSaved] = useState(() => JSON.stringify(form));
  const [run, busy] = useAction();
  const dirty = JSON.stringify(form) !== saved;
  const set = (part) => (value) => setForm((f) => ({ ...f, [part]: value }));
  const put = (part, key) => (value) => setForm((f) => ({ ...f, [part]: { ...f[part], [key]: value } }));
  const save = () => run(async () => { await api.put('/settings', ready(form)); setSaved(JSON.stringify(form)); await refresh(); }, 'Settings saved');
  useEffect(() => {
    if (!dirty) return undefined;
    const closing = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', closing);
    return () => window.removeEventListener('beforeunload', closing);
  }, [dirty]);
  const text = (part, key, label, props) => <Field label={label} htmlFor={`${part}_${key}`} className={props?.wide ? 'sm:col-span-2' : ''}><Input id={`${part}_${key}`} maxLength={200} value={form[part][key]} onChange={(e) => put(part, key)(e.target.value)} {...{ ...props, wide: undefined }} /></Field>;
  const number = (part, key, label, hint, prefix) => <Field label={label} hint={hint} htmlFor={`${part}_${key}`}><NumberBox id={`${part}_${key}`} prefix={prefix} value={form[part][key]} onChange={(v) => put(part, key)(v ?? 0)} /></Field>;
  const lines = (part, key, title, about) => <Panel key={key} title={title} about={about}><LinesEditor label={title} value={form[part][key]} onChange={put(part, key)} /></Panel>;

  return (
    <form className="space-y-5 pb-20" onSubmit={(e) => { e.preventDefault(); save(); }}>
      {tab === 'company' && (
        <>
          <Panel title="Company" about="Printed on every PDF.">
            <div className="grid gap-4 sm:grid-cols-2">
              {text('company', 'name', 'Name', { required: true, minLength: 2, maxLength: 100 })}{text('company', 'gst_number', 'GST number', { maxLength: 15 })}
              {text('company', 'phone', 'Phone', { type: 'tel', maxLength: 24 })}{text('company', 'email', 'Email', { type: 'email' })}
              {text('company', 'website', 'Website')}{text('company', 'address', 'Address', { wide: true })}
            </div>
          </Panel>
          <Logo has={data.has_logo} reload={reload} />
        </>
      )}

      {tab === 'leads' && (
        <>
          <div className="grid items-start gap-5 sm:grid-cols-2">
            <Panel title="Sources"><LinesEditor label="Source" value={form.sources} onChange={set('sources')} placeholder="Add a source" /></Panel>
            <Panel title="Reasons for lost deals"><LinesEditor label="Reason" value={form.lost_reasons} onChange={set('lost_reasons')} placeholder="Add a reason" /></Panel>
          </div>
          <Panel title="Site visit"><Check checked={form.require_site_visit} onChange={set('require_site_visit')}>A finished site visit report is needed before the BOQ</Check></Panel>
          <Scoring value={form.scoring} onChange={set('scoring')} />
        </>
      )}

      {tab === 'estimate' && (
        <Panel title="New estimates start with">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {number('estimate', 'overhead_pct', 'Overheads, %')}{number('estimate', 'contingency_pct', 'Contingency, %')}{number('estimate', 'profit_pct', 'Profit, %')}{number('estimate', 'gst_pct', 'GST, %')}
            {number('estimate', 'min_per_sqft', 'Usual lowest price per sqft', 'Below this, the BOQ shows a warning.', '₹')}{number('estimate', 'max_per_sqft', 'Usual highest price per sqft', 'Above this, the BOQ shows a warning.', '₹')}
          </div>
        </Panel>
      )}

      {tab === 'proposal' && (
        <>
          <Panel title="New proposals start with">
            <div className="grid gap-4 sm:grid-cols-4">
              <Field label="Introduction" htmlFor="intro" className="sm:col-span-3"><Textarea id="intro" rows={4} maxLength={4000} value={form.proposal.intro} onChange={(e) => put('proposal', 'intro')(e.target.value)} /></Field>
              {number('proposal', 'validity_days', 'Valid for, days')}
            </div>
          </Panel>
          {lines('proposal', 'scope', 'Scope of work')}{lines('proposal', 'inclusions', 'Included')}{lines('proposal', 'exclusions', 'Not included')}{lines('proposal', 'deliverables', 'Deliverables')}
          <Panel title="Timeline"><PairsEditor value={form.proposal.timeline} second="duration" names={['Stage', 'Time']} onChange={put('proposal', 'timeline')} /></Panel>
          {lines('proposal', 'terms', 'Terms')}
        </>
      )}

      {tab === 'quotation' && (
        <>
          <Panel title="New quotations start with">
            <div className="grid gap-4 sm:grid-cols-2">
              {number('quotation', 'discount_limit_pct', 'Discount limit, %', 'Above this, only the Business Owner can approve.')}{number('quotation', 'validity_days', 'Valid for, days')}
            </div>
          </Panel>
          <Panel title="Payment stages"><PairsEditor value={form.quotation.payment_schedule} second="percent" numeric sum names={['Stage', 'Percent']} onChange={put('quotation', 'payment_schedule')} /></Panel>
          {lines('quotation', 'terms', 'Terms')}
        </>
      )}
      <SaveBar show={dirty} busy={busy} onUndo={() => setForm(JSON.parse(saved))} />
    </form>
  );
}

const SaveBar = ({ show, busy, onUndo, onSave }) => (show ? (
  <div className="fixed inset-x-0 bottom-0 z-20 border-t border-border bg-background/95 px-4 py-3 backdrop-blur lg:pl-[18rem]">
    <div className="mx-auto flex max-w-5xl items-center justify-between gap-3 sm:px-6 lg:px-8">
      <span className="text-sm text-muted-foreground">Not saved yet</span>
      <span className="flex gap-2"><Button variant="outline" onClick={onUndo} disabled={busy}>Undo</Button><BusyButton type={onSave ? 'button' : 'submit'} onClick={onSave} busy={busy} data-testid="save-settings">Save</BusyButton></span>
    </div>
  </div>
) : null);

function Logo({ has, reload }) {
  const pick = useRef(null);
  const [run, busy] = useAction();
  const [shown, setShown] = useState(Date.now());
  const send = (file) => run(async () => {
    const body = new FormData();
    body.append('file', file);
    await api.post('/settings/logo', body);
    await reload();
    setShown(Date.now());
  }, 'Logo saved');
  return (
    <Panel title="Logo" about="PNG or JPG, up to 3 MB. It is saved at once.">
      <div className="flex flex-wrap items-center gap-4">
        {has && <img src={`${API}/settings/logo?${shown}`} alt="Your logo" crossOrigin="use-credentials" className="h-16 max-w-[14rem] rounded-lg border border-border bg-white object-contain p-2" />}
        <input ref={pick} type="file" accept="image/png,image/jpeg" className="hidden" data-testid="logo-input" onChange={(e) => { const file = e.target.files[0]; e.target.value = ''; if (file) send(file); }} />
        <BusyButton variant="outline" busy={busy} onClick={() => pick.current.click()}>{!busy && <Upload />} {has ? 'Change the logo' : 'Add a logo'}</BusyButton>
        {has && <Button variant="ghost" disabled={busy} onClick={() => run(() => api.delete('/settings/logo').then(reload), 'Logo removed')}>Remove</Button>}
      </div>
    </Panel>
  );
}

const newKey = (letter) => `${letter}${Date.now().toString(36)}${Math.floor(Math.random() * 1000)}`;

function Scoring({ value, onChange }) {
  const put = (i, change) => onChange({ ...value, criteria: value.criteria.map((c, n) => (n === i ? { ...c, ...change } : c)) });
  const option = (i, o, change) => put(i, { options: value.criteria[i].options.map((x, n) => (n === o ? { ...x, ...change } : x)) });
  const best = value.criteria.reduce((sum, c) => sum + Math.max(0, ...c.options.map((o) => o.points || 0)), 0);
  const whole = (v) => Math.round(v ?? 0);
  return (
    <Panel title="Lead score" about="The answers give points. The score is the points as a percent of the best possible.">
      <div className="grid max-w-md grid-cols-2 gap-4">
        <Field label="Hot from" htmlFor="hot"><NumberBox id="hot" value={value.hot} onChange={(v) => onChange({ ...value, hot: whole(v) })} /></Field>
        <Field label="Warm from" htmlFor="warm"><NumberBox id="warm" value={value.warm} onChange={(v) => onChange({ ...value, warm: whole(v) })} /></Field>
      </div>
      <div className="mt-6 space-y-6">
        {value.criteria.map((c, i) => (
          <fieldset key={c.key} className="border-t border-border pt-5">
            <legend className="sr-only">{c.label}</legend>
            <div className="flex items-center gap-2">
              <Input aria-label={`Question ${i + 1}`} required maxLength={500} value={c.label} onChange={(e) => put(i, { label: e.target.value })} className="max-w-md font-medium" placeholder="Question" />
              <Button variant="ghost" size="icon" disabled={value.criteria.length < 2} onClick={() => onChange({ ...value, criteria: value.criteria.filter((_, n) => n !== i) })} aria-label={`Remove question ${c.label}`}><Trash2 /></Button>
            </div>
            <div className="mt-3 space-y-2 sm:pl-6">
              {c.options.map((o, n) => (
                <div key={o.key} className="flex items-center gap-2">
                  <Input aria-label="Answer" required maxLength={500} value={o.label} onChange={(e) => option(i, n, { label: e.target.value })} className="max-w-sm flex-1" placeholder="Answer" />
                  <div className="w-16"><NumberBox aria-label="Points" value={o.points} onChange={(v) => option(i, n, { points: whole(v) })} className="text-right" /></div><span className="text-sm text-muted-foreground">points</span>
                  <Button variant="ghost" size="icon" disabled={c.options.length < 3} onClick={() => put(i, { options: c.options.filter((_, x) => x !== n) })} aria-label={`Remove answer ${o.label}`}><Trash2 /></Button>
                </div>
              ))}
              <Button variant="ghost" size="sm" disabled={c.options.length >= 10} onClick={() => put(i, { options: [...c.options, { key: newKey('o'), label: '', points: 0 }] })}><Plus /> Add an answer</Button>
            </div>
          </fieldset>
        ))}
      </div>
      <div className="mt-5 flex items-center justify-between gap-3 border-t border-border pt-4">
        <Button variant="outline" size="sm" disabled={value.criteria.length >= 15} onClick={() => onChange({ ...value, criteria: [...value.criteria, { key: newKey('c'), label: '', options: [{ key: newKey('o'), label: 'Yes', points: 10 }, { key: newKey('p'), label: 'No', points: 0 }] }] })}><Plus /> Add a question</Button>
        <span className="text-sm text-muted-foreground">Best possible: {best} points</span>
      </div>
    </Panel>
  );
}

// ==================== Permissions ====================

function Permissions() {
  const state = useLoad('/permissions');
  return <Loaded state={state}>{(data) => <Matrix key={JSON.stringify(data.allowed)} data={data} reload={state.reload} />}</Loaded>;
}

function Matrix({ data, reload }) {
  const { isOwner } = useSession();
  const [allowed, setAllowed] = useState(data.allowed);
  const [run, busy] = useAction();
  const sorted = (map) => JSON.stringify(Object.fromEntries(Object.entries(map).map(([k, v]) => [k, [...v].sort()])));
  const dirty = sorted(allowed) !== sorted(data.allowed);
  const needs = Object.fromEntries(data.permissions.map((p) => [p.key, p.needs]));
  const toggle = (role, key) => setAllowed((all) => {
    const set = new Set(all[role]);
    if (set.has(key)) {
      // Taking one away also takes away what cannot work without it.
      const drop = [key];
      while (drop.length) { const gone = drop.pop(); set.delete(gone); set.forEach((k) => { if (needs[k] === gone) drop.push(k); }); }
    } else for (let k = key; k; k = needs[k]) set.add(k);
    return { ...all, [role]: [...set] };
  });
  const groups = [...new Set(data.permissions.map((p) => p.group))];
  return (
    <div className="space-y-5 pb-20">
      {!isOwner && <Notice>Only the Business Owner can change permissions.</Notice>}
      <Panel flush title="What each role may do" about="The Business Owner can always do everything." actions={isOwner && <Button variant="outline" size="sm" onClick={() => setAllowed(data.standard)}>Use the standard</Button>}>
        <Table className="[&_td]:py-2">
          <thead><tr><th>Permission</th>{data.roles.map((r) => <th key={r.key} className="!whitespace-normal text-center">{r.name}</th>)}</tr></thead>
          <tbody>
            {groups.map((g) => [
              <tr key={g} className="bg-muted/40"><td colSpan={data.roles.length + 1} className="text-xs font-semibold">{g}</td></tr>,
              ...data.permissions.filter((p) => p.group === g).map((p) => (
                <tr key={p.key}>
                  <td className="min-w-[15rem]">{p.label}</td>
                  {data.roles.map((r) => <td key={r.key} className="text-center"><input type="checkbox" aria-label={`${r.name}: ${p.label}`} disabled={r.locked || !isOwner} checked={allowed[r.key].includes(p.key)} onChange={() => toggle(r.key, p.key)} className="h-4 w-4 accent-[hsl(var(--primary))]" data-testid={`perm-${r.key}-${p.key}`} /></td>)}
                </tr>
              )),
            ])}
          </tbody>
        </Table>
      </Panel>
      <SaveBar show={dirty} busy={busy} onUndo={() => setAllowed(data.allowed)} onSave={() => run(async () => { await api.put('/permissions', { allowed }); await reload(); }, 'Permissions saved')} />
    </div>
  );
}
