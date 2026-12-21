/**
 * Creation: the company designs its own workspace. Choose the sections, configure each one,
 * see the live preview, then Generate: the menu and pages change for everyone at once.
 * Work in progress is kept as a draft on the server; every applied version can be restored.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, CircleDot, History, Layers3, RotateCcw, Sparkles, Wand2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { AuthBackdrop } from '@/components/AuthLayout';
import { cn } from '@/lib/utils';
import { Modal, Notice, Segments } from '../ui';
import { BusyButton } from '../kit';
import { api, errorText, showError, useLoad, when } from '../lib';
import { useSession } from '../session';
import SectionCards from './SectionCards';
import Configure from './Configure';
import Preview from './Preview';

/** Only what the server takes. */
export function payload(d) {
  return {
    sections: d.sections.map(({ key, label, icon, enabled }) => ({ key, label: label.trim() || key, icon: icon || '', enabled })),
    stages: Object.fromEntries(['presale', 'sale', 'closed'].map((p) => [p, d.stages[p].map(({ key, label, color, enabled }) => ({ key, label: label.trim() || key, color, enabled }))])),
    lead_fields: d.lead_fields.map(({ field_id, label, field_type, options, required, hidden }) => ({
      field_id: field_id || '', label: label.trim(), field_type, options: (options || []).map((o) => o.trim()).filter(Boolean), required: !!required, hidden: !!hidden })),
    sources: d.sources, lost_reasons: d.lost_reasons,
    followup_kinds: d.followup_kinds.map(({ key, label, enabled }) => ({ key, label: label.trim() || key, enabled })),
  };
}

/** What Generate will change, in words. */
function changes(before, after) {
  const out = [];
  const old = Object.fromEntries(before.sections.map((s) => [s.key, s]));
  after.sections.forEach((s) => {
    const was = old[s.key];
    if (!was) return;
    if (was.enabled !== s.enabled) out.push(`${s.enabled ? 'Switch on' : 'Switch off'} ${s.label}`);
    if (was.label !== s.label) out.push(`Rename ${was.label} to ${s.label}`);
    else if (was.icon !== s.icon) out.push(`New icon for ${s.label}`);
  });
  if (before.sections.map((s) => s.key).join() !== after.sections.map((s) => s.key).join()) out.push('New order of the menu');
  ['presale', 'sale', 'closed'].forEach((part) => {
    const was = Object.fromEntries(before.stages[part].map((r) => [r.key, r]));
    const now = Object.fromEntries(after.stages[part].map((r) => [r.key, r]));
    after.stages[part].forEach((r) => {
      if (!was[r.key]) out.push(`Add the stage ${r.label}`);
      else {
        if (was[r.key].label !== r.label) out.push(`Rename the stage ${was[r.key].label} to ${r.label}`);
        if (was[r.key].enabled !== r.enabled) out.push(`${r.enabled ? 'Switch on' : 'Switch off'} the stage ${r.label}`);
        if (was[r.key].color !== r.color) out.push(`New colour for ${r.label}`);
      }
    });
    before.stages[part].forEach((r) => { if (!now[r.key]) out.push(`Remove the stage ${r.label}`); });
    if (before.stages[part].map((r) => r.key).filter((k) => now[k]).join() !== after.stages[part].map((r) => r.key).filter((k) => was[k]).join()) {
      out.push(`New order of the ${part === 'presale' ? 'Pre-sale' : 'Sale'} stages`);
    }
  });
  const fieldsBefore = Object.fromEntries(before.lead_fields.map((f) => [f.field_id, f]));
  after.lead_fields.forEach((f) => {
    const was = fieldsBefore[f.field_id];
    if (!was) out.push(`Add the field ${f.label}${f.required ? ' (required)' : ''}`);
    else if (was.label !== f.label || !!was.required !== !!f.required || !!was.hidden !== !!f.hidden || (was.options || []).join() !== (f.options || []).join()) out.push(`Change the field ${f.label}`);
  });
  const kept = new Set(after.lead_fields.map((f) => f.field_id));
  before.lead_fields.forEach((f) => { if (!kept.has(f.field_id)) out.push(`Remove the field ${f.label} (leads keep their values)`); });
  if (before.lead_fields.map((f) => f.field_id).join() !== after.lead_fields.map((f) => f.field_id).filter((id) => fieldsBefore[id]).join() && !out.some((x) => x.startsWith('Add the field') || x.startsWith('Remove the field'))) out.push('New order of the lead fields');
  if (before.sources.join('|') !== after.sources.join('|')) out.push('Change the lead sources');
  if (before.lost_reasons.join('|') !== after.lost_reasons.join('|')) out.push('Change the reasons for lost deals');
  if (JSON.stringify(before.followup_kinds) !== JSON.stringify(after.followup_kinds)) out.push('Change the kinds of follow-up');
  return out;
}

const STEPS = [['Choose sections', Layers3], ['Configure', Wand2], ['Preview', CircleDot], ['Generate', Sparkles]];

function Header({ data, dirty, saving, savedAt, onVersions, onDiscard, onGenerate }) {
  return (
    <div className="relative overflow-hidden rounded-3xl bg-ink-950 px-5 py-6 text-white sm:px-8 sm:py-8">
      <AuthBackdrop />
      <div className="relative flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-2xl">
          <p className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs font-medium text-brand-300">
            <span className="h-1.5 w-1.5 rounded-full bg-primary" /> Workspace builder
          </p>
          <h1 className="mt-4 text-3xl font-semibold tracking-tight sm:text-4xl" data-testid="page-title">Creation</h1>
          <p className="mt-2 text-sm text-white/60">Shape the product around the way your team sells: choose sections, configure each one, preview, and generate.</p>
          <ol className="mt-5 flex flex-wrap gap-2">
            {STEPS.map(([name, Icon], i) => (
              <li key={name} className={cn('inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset',
                i === 3 && dirty ? 'bg-[#B14E2F] text-white ring-[#B14E2F]' : 'bg-white/[0.05] text-white/70 ring-white/10')}>
                <Icon className="h-3.5 w-3.5" /> {i + 1}. {name}
              </li>
            ))}
          </ol>
        </div>
        <div className="flex flex-col items-start gap-3 lg:items-end">
          <p className="text-xs text-white/50" data-testid="workspace-version">
            {data.version ? <>Live: version {data.version}{data.applied_at && <>, {when(data.applied_at)} by {data.applied_by}</>}</> : 'Standard workspace: nothing generated yet'}
          </p>
          <p className="h-4 text-xs text-white/50" aria-live="polite">{saving ? 'Saving draft…' : dirty && savedAt ? `Draft saved ${when(savedAt)}` : ''}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={onVersions} className="border-white/15 bg-white/[0.04] text-white hover:bg-white/10 hover:text-white" data-testid="open-versions"><History /> Versions</Button>
            {dirty && <Button variant="outline" onClick={onDiscard} className="border-white/15 bg-white/[0.04] text-white hover:bg-white/10 hover:text-white"><RotateCcw /> Discard</Button>}
            <Button onClick={onGenerate} disabled={!dirty} className="bg-[#B14E2F] text-white shadow-brand hover:bg-[#93402a]" data-testid="generate"><Sparkles /> Generate workspace</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Versions({ open, onClose, onRestored }) {
  const list = useLoad(open ? '/workspace/versions' : null);
  const [busy, setBusy] = useState(0);
  const restore = async (v) => {
    setBusy(v);
    try {
      const { data } = await api.post(`/workspace/versions/${v}/restore`);
      onRestored(data.version, v);
    } catch (error) { showError(error); } finally { setBusy(0); }
  };
  const rows = list.data?.versions || [];
  return (
    <Modal open={open} onClose={onClose} wide title="Versions" about="Every generated workspace is kept. Restoring makes it the live one again, as a new version.">
      {list.error && <Notice tone="bad">{errorText(list.error)}</Notice>}
      {!list.data && !list.error && <p className="py-6 text-center text-sm text-muted-foreground">Loading…</p>}
      {list.data && !rows.length && <p className="py-6 text-center text-sm text-muted-foreground">No version yet. Generate your workspace to make the first one.</p>}
      <ol className="max-h-[60vh] space-y-2 overflow-y-auto">
        {rows.map((r) => (
          <li key={r.version} className="flex items-center gap-3 rounded-xl border border-border p-3" data-testid={`version-${r.version}`}>
            <span className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold', r.version === list.data.current ? 'bg-[#B14E2F] text-white' : 'bg-muted')}>v{r.version}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium">{r.version === list.data.current ? 'Live now' : `Version ${r.version}`}{r.restored_from ? ` · restored from v${r.restored_from}` : ''}</span>
              <span className="block truncate text-xs text-muted-foreground">{when(r.at)} by {r.by}{r.note ? ` · ${r.note}` : ''}</span>
            </span>
            {r.version !== list.data.current && <BusyButton size="sm" variant="outline" busy={busy === r.version} disabled={!!busy} onClick={() => restore(r.version)}>Restore</BusyButton>}
          </li>
        ))}
      </ol>
    </Modal>
  );
}

function Loading() {
  return (
    <div className="mx-auto w-full max-w-[1500px] space-y-6 px-4 pb-10 pt-4 sm:px-6 lg:px-8" aria-busy="true">
      <div className="h-48 animate-pulse rounded-3xl bg-muted" />
      <div className="grid gap-3 sm:grid-cols-2 xl:w-1/2">{Array.from({ length: 8 }, (_, i) => <div key={i} className="h-32 animate-pulse rounded-2xl bg-muted" />)}</div>
    </div>
  );
}

export default function Creation() {
  const { can, company, refresh } = useSession();
  const state = useLoad('/workspace');
  const data = state.data;
  const [design, setDesign] = useState(null);
  const [chosen, setChosen] = useState('presale');
  const [focus, setFocus] = useState('presale');
  const [panel, setPanel] = useState('configure');
  const [box, setBox] = useState('');
  const [note, setNote] = useState('');
  const [applying, setApplying] = useState(false);
  const [problem, setProblem] = useState('');
  const [done, setDone] = useState(null);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(null);
  const saved = useRef('');

  useEffect(() => { document.title = `Creation | ${company.name}`; }, [company.name]);

  // The design starts from the draft, else from what is live. Built-in fields keep their lock.
  const applied = data?.applied;
  useEffect(() => {
    if (!data) return;
    const builtin = new Set(data.applied.lead_fields.filter((f) => f.builtin).map((f) => f.field_id));
    const start = data.draft || data.applied;
    const next = { ...start, lead_fields: start.lead_fields.map((f) => ({ ...f, builtin: builtin.has(f.field_id) ? true : undefined })) };
    setDesign(next);
    saved.current = JSON.stringify(payload(next));
    setSavedAt(data.draft_saved_at);
  }, [data]);

  const body = useMemo(() => (design ? JSON.stringify(payload(design)) : ''), [design]);
  const liveBody = useMemo(() => (applied ? JSON.stringify(payload(applied)) : ''), [applied]);
  const dirty = !!design && body !== liveBody;
  const list = useMemo(() => (design && applied ? changes(applied, design) : []), [design, applied]);

  // Keep the draft on the server a moment after each change.
  useEffect(() => {
    if (!design || body === saved.current) return undefined;
    const timer = setTimeout(async () => {
      setSaving(true);
      try {
        const { data: r } = await api.put('/workspace/draft', JSON.parse(body), { quiet: true });
        saved.current = body;
        setSavedAt(r.saved_at);
      } catch { /* the draft is a convenience: the next change tries again */ } finally { setSaving(false); }
    }, 1200);
    return () => clearTimeout(timer);
  }, [body, design]);

  const choose = useCallback((key) => { setChosen(key); setFocus(key); setPanel('configure'); }, []);
  const preview = useCallback((key) => { setFocus(key); setChosen(key); setPanel('preview'); }, []);

  const discard = async () => {
    const next = { ...applied, lead_fields: applied.lead_fields.map((f) => ({ ...f })) };
    setDesign(next);
    saved.current = JSON.stringify(payload(next));
    try { await api.delete('/workspace/draft'); } catch (error) { showError(error); }
  };

  const generate = async () => {
    setApplying(true);
    setProblem('');
    try {
      const { data: r } = await api.post('/workspace/apply', { ...payload(design), note: note.trim() });
      setBox('');
      setNote('');
      setDone({ version: r.version, count: list.length });
      await refresh(); // the menu and every page take the new design
      state.reload();
    } catch (error) {
      setProblem(errorText(error));
      const stage = error.response?.data?.detail?.stage;
      if (stage) choose(design.stages.presale.some((r) => r.key === stage) ? 'presale' : 'sale');
    } finally { setApplying(false); }
  };

  if (state.error && !data) {
    return <div className="mx-auto max-w-3xl p-6"><Notice tone="bad" title="Creation could not open" action={<Button variant="outline" onClick={state.reload}>Try again</Button>}>{errorText(state.error)}</Notice></div>;
  }
  if (!data || !design) return <Loading />;

  return (
    <div className="mx-auto w-full max-w-[1500px] space-y-6 px-4 pb-10 pt-4 sm:px-6 lg:px-8" data-testid="creation">
      <Header data={data} dirty={dirty} saving={saving} savedAt={savedAt} onVersions={() => setBox('versions')} onDiscard={discard} onGenerate={() => { setProblem(''); setBox('generate'); }} />

      {done && (
        <div className="flex flex-col gap-3 rounded-2xl border border-[#abefc6] bg-[#ecfdf3] p-4 text-[#067647] sm:flex-row sm:items-center dark:border-[#0f5a3a] dark:bg-[#0b2a1d] dark:text-[#75e0a7]" role="status" data-testid="generated">
          <CheckCircle2 className="h-6 w-6 shrink-0" />
          <p className="flex-1 text-sm"><b>Version {done.version} is live.</b> The menu and pages changed for everyone in {company.name}.</p>
          <div className="flex gap-2"><Button asChild size="sm" variant="outline"><Link to="/">Open the dashboard</Link></Button><Button size="sm" variant="ghost" onClick={() => setDone(null)}>Close</Button></div>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section aria-labelledby="sections-title">
          <div className="mb-3 flex items-end justify-between gap-3">
            <div>
              <h2 id="sections-title" className="text-lg font-semibold">Sections</h2>
              <p className="text-sm text-muted-foreground">Switch on what you need. Drag to set the order of the menu.</p>
            </div>
            <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-xs font-medium">{design.sections.filter((s) => s.enabled).length} of {design.sections.length} on</span>
          </div>
          <SectionCards sections={design.sections} catalog={data.catalog} chosen={chosen} onChoose={choose} onPreview={preview}
            onChange={(sections) => setDesign({ ...design, sections })} />
        </section>

        <section className="xl:sticky xl:top-24 xl:self-start" aria-label="Configure and preview">
          <Segments items={[['configure', 'Configure'], ['preview', 'Live preview']]} value={panel} onChange={setPanel} className="mb-4" />
          {panel === 'configure'
            ? <Configure key={chosen} sectionKey={chosen} design={design} setDesign={setDesign} data={data} />
            : <Preview design={design} focus={focus} onFocus={setFocus} counts={data.stage_counts} company={company.name} can={can} />}
        </section>
      </div>

      <Modal open={box === 'generate'} onClose={() => setBox('')} wide title="Generate your workspace?"
        about="The menu and the pages change for everyone at once. Nothing is deleted, and you can restore this version later."
        footer={<><Button variant="outline" onClick={() => setBox('')}>Keep editing</Button><BusyButton busy={applying} onClick={generate} data-testid="confirm-generate"><Sparkles /> Generate</BusyButton></>}>
        {problem && <Notice tone="bad" role="alert" className="mb-3" data-testid="generate-problem">{problem}</Notice>}
        <ul className="max-h-64 space-y-1.5 overflow-y-auto rounded-xl bg-muted/50 p-3 text-sm">
          {(list.length ? list : ['Save the design as it is']).map((c) => <li key={c} className="flex gap-2"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#B14E2F]" />{c}</li>)}
        </ul>
        <label htmlFor="version-note" className="mt-4 block text-sm font-medium">Note for this version (optional)</label>
        <Input id="version-note" className="mt-1.5" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Plot check stage for villa leads" />
      </Modal>
      <Versions open={box === 'versions'} onClose={() => setBox('')} onRestored={async (version, from) => {
        setBox('');
        setDone({ version, from });
        await refresh();
        state.reload();
      }} />
    </div>
  );
}
