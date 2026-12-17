/** Writing a proposal, and what changed between two versions. */
import { useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, GitCompare } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Empty, Field, Loaded, Page, Panel } from './ui';
import { api, dateText, dayOnly, rupees, todayIst, useLoad } from './lib';
import { DocPill, LinesEditor, PairsEditor, cleanLines, cleanPairs } from './kit';
import DocFrame, { mayChange, useDraft } from './DocFrame';
import { useSession } from './session';

const LISTS = [['scope', 'Scope of work'], ['inclusions', 'Included'], ['exclusions', 'Not included'], ['deliverables', 'Deliverables'], ['terms', 'Terms']];
const PRICE_MODES = [['total', 'Show the total'], ['sections', 'Show each section and the total'], ['hidden', 'Do not show a price']];
const FIELDS = ['title', 'intro', 'understanding', 'timeline', 'price_mode', 'valid_until', ...LISTS.map(([k]) => k)];

/** Takes the newest prices from an approved estimate. */
export function EstimateChoice({ leadId, current, currentNumber, value, onChange, disabled }) {
  const state = useLoad(disabled ? null : '/estimates', { lead_id: leadId, status: 'approved', size: 100 });
  const rows = (state.data?.rows || []).filter((e) => e.estimate_id !== current);
  return (
    <Field label="Prices from" htmlFor="estimate" hint={value ? 'The new prices show after you save.' : ''}>
      <Choice id="estimate" disabled={disabled} value={value} onChange={onChange} empty={currentNumber} options={rows.map((e) => [e.estimate_id, `${e.number} v${e.version}: ${rupees(e.totals.total)}`])} />
    </Field>
  );
}

export default function ProposalPage() {
  const { proposalId } = useParams();
  const state = useLoad(`/proposals/${proposalId}`);
  return <Loaded state={state}>{(doc) => <Proposal key={`${doc.proposal_id}:${doc.status}`} doc={doc} reload={state.reload} />}</Loaded>;
}

function Proposal({ doc, reload }) {
  const { can } = useSession();
  const edit = mayChange(doc, can, 'proposals');
  const { form, set, setForm, dirty, text, markSaved } = useDraft(() => ({ ...Object.fromEntries(FIELDS.map((k) => [k, doc[k]])), estimate_id: '' }));
  const revision = useRef(doc.revision);
  const save = async () => {
    const body = { ...form, estimate_id: form.estimate_id || null, timeline: cleanPairs(form.timeline, 'duration'), ...Object.fromEntries(LISTS.map(([k]) => [k, cleanLines(form[k])])) };
    const { data } = await api.put(`/proposals/${doc.proposal_id}`, { ...body, revision: revision.current });
    revision.current = data.revision;
    markSaved(form.estimate_id ? JSON.stringify({ ...form, estimate_id: '' }) : text);
    if (form.estimate_id) { setForm((f) => ({ ...f, estimate_id: '' })); await reload(); }
  };
  const area = (key, label, rows) => (
    <Panel title={label} key={key}>{edit ? <Textarea aria-label={label} rows={rows} maxLength={4000} value={form[key]} onChange={(e) => set(key, e.target.value)} /> : <p className="whitespace-pre-wrap text-sm">{form[key] || '–'}</p>}</Panel>
  );
  const older = doc.versions.find((v) => v.version < doc.version);
  return (
    <DocFrame kind="proposals" doc={doc} reload={reload} dirty={dirty} save={save} extra={older && <Button asChild variant="outline"><Link to={`/proposals/compare?a=${older.proposal_id}&b=${doc.proposal_id}`} data-testid="compare-versions"><GitCompare /> What changed</Link></Button>}>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-5">
          <Panel><Field label="Title" htmlFor="title"><Input id="title" disabled={!edit} maxLength={100} value={form.title} onChange={(e) => set('title', e.target.value)} /></Field></Panel>
          {area('intro', 'Introduction', 4)}
          {area('understanding', 'What the customer needs', 5)}
          {LISTS.slice(0, 4).map(([key, label]) => <Panel key={key} title={label}><LinesEditor label={label} disabled={!edit} value={form[key]} onChange={(v) => set(key, v)} /></Panel>)}
          <Panel title="Timeline"><PairsEditor value={form.timeline} disabled={!edit} second="duration" names={['Stage', 'Time']} onChange={(v) => set('timeline', v)} /></Panel>
          <Panel title="Terms"><LinesEditor label="Term" disabled={!edit} value={form.terms} onChange={(v) => set('terms', v)} /></Panel>
        </div>
        <Panel title="Price" className="lg:sticky lg:top-20">
          <div className="space-y-4">
            <dl className="space-y-2 text-sm">
              {[['Price before GST', doc.price.subtotal], [`GST ${doc.price.gst_pct}%`, doc.price.gst]].map(([n, v]) => <div key={n} className="flex justify-between gap-3"><dt className="text-muted-foreground">{n}</dt><dd className="tabular-nums">{rupees(v)}</dd></div>)}
              <div className="flex justify-between gap-3 border-t border-border pt-2 text-lg font-semibold"><dt>Total</dt><dd className="tabular-nums">{rupees(doc.price.total)}</dd></div>
            </dl>
            <EstimateChoice leadId={doc.lead_id} current={doc.price.estimate_id} currentNumber={doc.price.estimate_number} value={form.estimate_id} onChange={(v) => set('estimate_id', v)} disabled={!edit} />
            <Field label="In the PDF" htmlFor="price_mode"><Choice id="price_mode" disabled={!edit} value={form.price_mode} onChange={(v) => set('price_mode', v)} options={PRICE_MODES} /></Field>
            <Field label="Valid until" htmlFor="valid_until"><Input id="valid_until" type="date" disabled={!edit} min={todayIst()} value={form.valid_until} onChange={(e) => set('valid_until', e.target.value)} /></Field>
          </div>
        </Panel>
      </div>
    </DocFrame>
  );
}

// ==================== Two versions ====================

const show = (part, value) => (part === 'Valid until' ? dateText(value) : part === 'Price shown' ? PRICE_MODES.find(([k]) => k === value)?.[1] : value) || '–';
const OLD = 'rounded-lg border-l-4 border-[#F04438] bg-[#FEF3F2] px-3 py-2 dark:bg-[#B42318]/15';
const NEW = 'rounded-lg border-l-4 border-[#17B26A] bg-[#ECFDF3] px-3 py-2 dark:bg-[#067647]/15';

export function ProposalCompare() {
  const [params, setParams] = useSearchParams();
  const a = params.get('a') || '';
  const b = params.get('b') || '';
  const state = useLoad('/proposals/compare', { a, b });
  const versions = useLoad(b ? `/proposals/${b}` : null);
  const options = (versions.data?.versions || []).map((v) => [v.proposal_id, `Version ${v.version}`]);
  const [open] = useState(b);
  return (
    <Page
      title="What changed"
      about={<Link to={`/proposals/${open}`} className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> Back to the proposal</Link>}
      actions={options.length > 1 && <><Choice aria-label="Older version" className="w-auto" value={a} onChange={(v) => setParams({ a: v, b }, { replace: true })} options={options} /><span className="text-sm text-muted-foreground">to</span><Choice aria-label="Newer version" className="w-auto" value={b} onChange={(v) => setParams({ a, b: v }, { replace: true })} options={options} /></>}
    >
      <Loaded state={state}>
        {({ old, new: next, changes }) => (
          <div className="space-y-5">
            <div className="grid gap-5 sm:grid-cols-2">
              {[old, next].map((v, i) => <Panel key={i}><p className="flex items-center gap-2 font-medium">{v.number} v{v.version} <DocPill status={v.status} /></p><p className="mt-1 text-sm text-muted-foreground">{v.created_by_name}, {dayOnly(v.created_at)}</p></Panel>)}
            </div>
            {!changes.length && <Panel><Empty title="These versions are the same" /></Panel>}
            {changes.map((c) => (
              <Panel key={c.part} title={c.part} data-testid="change">
                <div className="space-y-2 text-sm">
                  {c.kind === 'list' ? (
                    <>{c.removed.map((x) => <p key={`r${x}`} className={OLD}><b>Removed:</b> {x}</p>)}{c.added.map((x) => <p key={`a${x}`} className={NEW}><b>Added:</b> {x}</p>)}</>
                  ) : (
                    <><p className={OLD}><b>Before:</b> <span className="whitespace-pre-wrap">{c.kind === 'money' ? rupees(c.old) : show(c.part, c.old)}</span></p><p className={NEW}><b>Now:</b> <span className="whitespace-pre-wrap">{c.kind === 'money' ? rupees(c.new) : show(c.part, c.new)}</span></p></>
                  )}
                </div>
              </Panel>
            ))}
          </div>
        )}
      </Loaded>
    </Page>
  );
}
