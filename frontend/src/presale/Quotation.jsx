/** Making a quotation, and comparing quotations side by side. */
import { Fragment, useRef } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Field, Loaded, Notice, NumberBox, Page, Panel, Pill, Table } from './ui';
import { cn } from '@/lib/utils';
import { QUALITIES, api, count, dateText, nameOf, rupees, rupeesExact, todayIst, useLoad } from './lib';
import { DocPill, LinesEditor, PairsEditor, cleanLines, cleanPairs } from './kit';
import DocFrame, { mayChange, useDraft } from './DocFrame';
import { EstimateChoice } from './Proposal';
import { useSession } from './session';

const FIELDS = ['title', 'option', 'detail', 'extras', 'discount_type', 'discount_value', 'gst_pct', 'valid_until', 'payment_schedule', 'terms', 'notes'];
const paise = (n) => Math.round((Number(n) || 0) * 100);

/** Totals while typing, in paise so that nothing drifts. The server works them out again on save. */
export function quotationTotals(lines, { extras, discount_type, discount_value, gst_pct }) {
  const subtotal = [...lines, ...extras].reduce((sum, x) => sum + paise(x.amount), 0);
  const wanted = discount_type === 'percent' ? Math.round((subtotal * (Number(discount_value) || 0)) / 100) : paise(discount_value);
  const discount = Math.min(Math.max(wanted, 0), subtotal);
  const taxable = subtotal - discount;
  const gst = Math.round((taxable * (Number(gst_pct) || 0)) / 100);
  const total = Math.round((taxable + gst) / 100) * 100;
  return {
    subtotal: subtotal / 100, discount: discount / 100, taxable: taxable / 100, gst: gst / 100, round_off: (total - taxable - gst) / 100, total: total / 100,
    discount_pct: subtotal ? Math.round((discount * 10000) / subtotal) / 100 : 0,
  };
}

export default function QuotationPage() {
  const { quotationId } = useParams();
  const state = useLoad(`/quotations/${quotationId}`);
  return <Loaded state={state}>{(doc) => <Quotation key={`${doc.quotation_id}:${doc.status}`} doc={doc} reload={state.reload} />}</Loaded>;
}

function Quotation({ doc, reload }) {
  const { can, isOwner } = useSession();
  const edit = mayChange(doc, can, 'quotations');
  const { form, set, setForm, dirty, text, markSaved } = useDraft(() => ({ ...Object.fromEntries(FIELDS.map((k) => [k, doc[k]])), estimate_id: '' }));
  const revision = useRef(doc.revision);
  const totals = edit ? quotationTotals(doc.lines, form) : doc.totals;
  const over = totals.discount_pct > doc.discount_limit_pct;
  const save = async () => {
    const { data } = await api.put(`/quotations/${doc.quotation_id}`, {
      ...form, estimate_id: form.estimate_id || null, discount_value: form.discount_value || 0, gst_pct: form.gst_pct || 0, terms: cleanLines(form.terms),
      payment_schedule: cleanPairs(form.payment_schedule, 'percent', true),
      extras: form.extras.filter((x) => x.description.trim() || x.amount).map((x) => ({ description: x.description, amount: x.amount || 0 })), revision: revision.current,
    });
    revision.current = data.revision;
    markSaved(form.estimate_id ? JSON.stringify({ ...form, estimate_id: '' }) : text);
    if (form.estimate_id) { setForm((f) => ({ ...f, estimate_id: '' })); await reload(); }
  };
  const extra = (i, change) => set('extras', (list) => list.map((x, n) => (n === i ? { ...x, ...change } : x)));
  const sections = [...new Set(doc.lines.map((l) => l.section))];
  const line = (name, value, strong) => <div className={cn('flex justify-between gap-3', strong && 'border-t border-border pt-2 text-lg font-semibold')}><dt className={strong ? '' : 'text-muted-foreground'}>{name}</dt><dd className="tabular-nums">{value}</dd></div>;
  return (
    <DocFrame
      kind="quotations"
      doc={doc}
      reload={reload}
      dirty={dirty}
      save={save}
      blocked={doc.owner_must_approve && !isOwner ? `The discount is above ${doc.discount_limit_pct}%. Only the Business Owner can approve it.` : ''}
      warnings={edit && over && <Notice tone="wait">The discount is above {doc.discount_limit_pct}%. The Business Owner must approve this quotation.</Notice>}
    >
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="min-w-0 space-y-5">
          <Panel>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Title" htmlFor="title"><Input id="title" disabled={!edit} maxLength={100} value={form.title} onChange={(e) => set('title', e.target.value)} /></Field>
              <Field label="Option name" htmlFor="option"><Input id="option" disabled={!edit} maxLength={200} value={form.option} onChange={(e) => set('option', e.target.value)} placeholder="For example: Premium finish" /></Field>
            </div>
          </Panel>
          <Panel title="Work" about={`From ${doc.estimate_number}, ${nameOf(QUALITIES, doc.quality).toLowerCase()} finish, ${count(doc.area_sqft)} sqft`} flush>
            <div className="max-h-[32rem] overflow-y-auto">
              <Table className="[&_td]:py-2">
                <thead><tr><th>Item</th><th className="text-right">Quantity</th><th className="text-right">Rate</th><th className="text-right">Amount</th></tr></thead>
                <tbody>
                  {sections.map((name) => {
                    const lines = doc.lines.filter((l) => l.section === name);
                    return (
                      <Fragment key={name}>
                        <tr className="bg-muted/40 font-medium"><td colSpan={3}>{name}</td><td className="whitespace-nowrap text-right tabular-nums">{rupees(lines.reduce((s, l) => s + l.amount, 0))}</td></tr>
                        {form.detail === 'items' && lines.map((l, i) => <tr key={i}><td className="min-w-[14rem]">{l.description}</td><td className="whitespace-nowrap text-right tabular-nums">{count(l.quantity)} {l.unit}</td><td className="whitespace-nowrap text-right tabular-nums">{rupeesExact(l.rate)}</td><td className="whitespace-nowrap text-right tabular-nums">{rupees(l.amount)}</td></tr>)}
                      </Fragment>
                    );
                  })}
                </tbody>
              </Table>
            </div>
          </Panel>
          {(edit || form.extras.length > 0) && (
            <Panel title="Extra work" about="Charged in addition to the BOQ.">
              <div className="space-y-2">
                {form.extras.map((x, i) => (
                  <div key={i} className="flex items-center gap-2">
                    <Input aria-label={`Extra work ${i + 1}`} disabled={!edit} maxLength={500} value={x.description} onChange={(e) => extra(i, { description: e.target.value })} className="flex-1" placeholder="For example: Borewell" />
                    <div className="w-36"><NumberBox aria-label={`Amount ${i + 1}`} disabled={!edit} prefix="₹" value={x.amount} onChange={(amount) => extra(i, { amount })} className="text-right" /></div>
                    {edit && <Button variant="ghost" size="icon" aria-label="Remove" onClick={() => set('extras', (list) => list.filter((_, n) => n !== i))}><Trash2 /></Button>}
                  </div>
                ))}
                {edit && <Button variant="outline" size="sm" onClick={() => set('extras', (list) => [...list, { description: '', amount: null }])} data-testid="add-extra"><Plus /> Add extra work</Button>}
              </div>
            </Panel>
          )}
          <Panel title="Payment stages"><PairsEditor value={form.payment_schedule} disabled={!edit} second="percent" numeric sum names={['Stage', 'Percent']} onChange={(v) => set('payment_schedule', v)} /></Panel>
          <Panel title="Terms"><LinesEditor label="Term" disabled={!edit} value={form.terms} onChange={(v) => set('terms', v)} /></Panel>
          <Panel title="Notes for the customer">{edit ? <Textarea aria-label="Notes" maxLength={4000} value={form.notes} onChange={(e) => set('notes', e.target.value)} /> : <p className="whitespace-pre-wrap text-sm">{form.notes || 'No notes.'}</p>}</Panel>
        </div>
        <Panel title="Price" className="lg:sticky lg:top-20" data-testid="totals">
          <div className="space-y-4">
            {edit && (
              <div className="grid grid-cols-[1fr_7rem] gap-3">
                <Field label="Discount" htmlFor="discount_value"><NumberBox id="discount_value" value={form.discount_value} onChange={(v) => set('discount_value', v)} /></Field>
                <Field label="In" htmlFor="discount_type"><Choice id="discount_type" value={form.discount_type} onChange={(v) => setForm((f) => ({ ...f, discount_type: v, discount_value: 0 }))} options={[['percent', 'Percent'], ['amount', 'Rupees']]} /></Field>
                <Field label="GST, %" htmlFor="gst_pct"><NumberBox id="gst_pct" value={form.gst_pct} onChange={(v) => set('gst_pct', v)} /></Field>
              </div>
            )}
            <dl className="space-y-2 text-sm">
              {line('Price', rupees(totals.subtotal))}
              {totals.discount > 0 && line(`Discount, ${totals.discount_pct}%`, `- ${rupees(totals.discount)}`)}
              {totals.discount > 0 && line('After discount', rupees(totals.taxable))}
              {line(`GST, ${form.gst_pct || 0}%`, rupees(totals.gst))}
              {line('Total', rupees(totals.total), true)}
            </dl>
            <EstimateChoice leadId={doc.lead_id} current={doc.estimate_id} currentNumber={doc.estimate_number} value={form.estimate_id} onChange={(v) => set('estimate_id', v)} disabled={!edit} />
            <Field label="In the PDF" htmlFor="detail"><Choice id="detail" disabled={!edit} value={form.detail} onChange={(v) => set('detail', v)} options={[['items', 'Every item with its rate'], ['sections', 'Only the section totals']]} /></Field>
            <Field label="Valid until" htmlFor="valid_until"><Input id="valid_until" type="date" disabled={!edit} min={todayIst()} value={form.valid_until} onChange={(e) => set('valid_until', e.target.value)} /></Field>
          </div>
        </Panel>
      </div>
    </DocFrame>
  );
}

export function QuotationCompare() {
  const [params] = useSearchParams();
  const state = useLoad('/quotations/compare', { ids: params.get('ids') || '' });
  return (
    <Loaded state={state}>
      {({ lead, quotations, sections }) => {
        const row = (name, values, strong) => <tr key={name} className={strong ? 'font-semibold' : ''}><td className={strong ? '' : 'text-muted-foreground'}>{name}</td>{values.map((v, i) => <td key={i} className="whitespace-nowrap text-right tabular-nums">{v}</td>)}</tr>;
        const all = (fn) => quotations.map(fn);
        return (
          <Page className="max-w-7xl" title="Compare quotations" about={<Link to={`/leads/${lead.lead_id}?tab=quotations`} className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> {lead.name}</Link>}>
            <Panel flush>
              <Table>
                <thead>
                  <tr>
                    <th className="min-w-[12rem]"><span className="sr-only">Part</span></th>
                    {quotations.map((q) => (
                      <th key={q.quotation_id} className="min-w-[11rem] !text-right align-top">
                        <Link to={`/quotations/${q.quotation_id}`} className="block text-sm font-semibold text-foreground underline-offset-4 hover:underline">{q.number} v{q.version}</Link>
                        <span className="block whitespace-normal font-normal">{q.option || 'Standard'}</span>
                        <span className="mt-1 inline-flex flex-wrap justify-end gap-1"><DocPill status={q.status} expired={q.expired} />{q.lowest && <Pill tone="good">Lowest</Pill>}</span>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody data-testid="compare-table">
                  {row('Finish', all((q) => nameOf(QUALITIES, q.quality)))}
                  {row('Area', all((q) => `${count(q.area_sqft)} sqft`))}
                  {sections.map((s) => row(s.name, s.amounts.map((a) => (a === null ? 'Not included' : rupees(a)))))}
                  {row('Price', all((q) => rupees(q.totals.subtotal)), true)}
                  {row('Discount', all((q) => (q.totals.discount ? `- ${rupees(q.totals.discount)} (${q.totals.discount_pct}%)` : '–')))}
                  {row('GST', all((q) => `${rupees(q.totals.gst)} (${q.gst_pct}%)`))}
                  {row('Total', all((q) => rupees(q.totals.total)), true)}
                  {row('Per sqft before GST', all((q) => rupees(q.per_sqft)))}
                  {row('First payment', all((q) => (q.payment_schedule[0] ? `${q.payment_schedule[0].percent}%` : '–')))}
                  {row('Valid until', all((q) => dateText(q.valid_until)))}
                </tbody>
              </Table>
            </Panel>
          </Page>
        );
      }}
    </Loaded>
  );
}
