/** The money companies paid to Drawlead: the list, recording a payment, and voiding one. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Confirm, Empty, Field, Loading, Modal, Notice, Panel, Pill, Segments, Table } from '@/presale/ui';
import { BusyButton, SearchBox } from '@/presale/kit';
import { api, companyPath, dateText, errorText, Frame, money, plural, Stat, useLoad, useOverview, useSearch, useTitle } from './shared';

const METHODS = [['upi', 'UPI'], ['bank', 'Bank transfer'], ['card', 'Card'], ['cash', 'Cash'], ['cheque', 'Cheque'], ['other', 'Other']];
const methodName = (key) => (METHODS.find(([k]) => k === key) || [key, key])[1];

const todayText = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());

/**
 * Money received from a company. `company`: {product, company_id, name, plan, price} or null to
 * choose one from `choices`.
 */
export function RecordPayment({ company, choices, onClose, onSaved }) {
  const [chosen, setChosen] = useState(company?.company_id || '');
  const target = company || choices?.find((c) => c.company_id === chosen);
  const [form, setForm] = useState({ amount: company?.price || '', months: 1, method: 'upi', reference: '', paid_on: todayText(), note: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!company && target?.price) setForm((f) => ({ ...f, amount: target.price * f.months }));
  }, [company, target?.price]);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target ? e.target.value : e });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const { data } = await api.post(`${companyPath(target)}/payments`, {
        ...form, amount: Number(form.amount), months: Number(form.months),
      });
      toast.success(`Saved. ${target.name} is paid until ${dateText(data.paid_until)}.`);
      onSaved(data);
    } catch (error) {
      toast.error(errorText(error));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Record a payment" about={target ? `${target.name}${target.plan ? ` · ${target.plan}` : ''}` : 'Money a company paid to Drawlead'}>
      <form onSubmit={save} className="space-y-4" data-testid="record-payment">
        {!company && (
          <Field label="Company" htmlFor="pay-company" required>
            <Choice id="pay-company" value={chosen} onChange={setChosen} empty="Choose a company" required
              options={(choices || []).map((c) => [c.company_id, `${c.name}${c.plan ? ` · ${c.plan}` : ''}`])} />
          </Field>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount (₹)" htmlFor="pay-amount" required>
            <Input id="pay-amount" type="number" min={1} max={10000000} required value={form.amount} onChange={set('amount')} />
          </Field>
          <Field label="Months it covers" htmlFor="pay-months" required hint={target?.price ? `${money(target.price)} a month on this plan` : undefined}>
            <Input id="pay-months" type="number" min={1} max={36} required value={form.months}
              onChange={(e) => setForm({ ...form, months: e.target.value, ...(target?.price && Number(e.target.value) >= 1 && { amount: target.price * Number(e.target.value) }) })} />
          </Field>
          <Field label="Paid by" htmlFor="pay-method"><Choice id="pay-method" value={form.method} onChange={set('method')} options={METHODS} /></Field>
          <Field label="Paid on" htmlFor="pay-on" required><Input id="pay-on" type="date" required max={todayText()} value={form.paid_on} onChange={set('paid_on')} /></Field>
        </div>
        <Field label="Reference" htmlFor="pay-ref" hint="UTR, transaction or cheque number"><Input id="pay-ref" maxLength={80} value={form.reference} onChange={set('reference')} /></Field>
        <Field label="Note" htmlFor="pay-note"><Input id="pay-note" maxLength={200} value={form.note} onChange={set('note')} /></Field>
        <p className="text-xs text-muted-foreground">The company is marked as paid. Its paid period starts on this date, or when the period it already paid for ends.</p>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <BusyButton type="submit" busy={busy} disabled={!target || !(Number(form.amount) >= 1)} data-testid="save-payment">Save payment</BusyButton>
        </div>
      </form>
    </Modal>
  );
}

function VoidPayment({ payment, onClose, onDone }) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await api.post(`/payments/${payment.payment_id}/void`, { reason });
      toast.success('Payment voided');
      onDone();
    } catch (error) {
      toast.error(errorText(error));
      setBusy(false);
    }
  };
  return (
    <Confirm open onClose={onClose} onYes={go} busy={busy} disabled={reason.trim().length < 3} danger yes="Void the payment"
      title={`Void ${money(payment.amount)} from ${payment.company_name}?`}
      about="It stays in the list, but no longer counts in cash collected or in the paid period. The company stays paid: change that on its page if needed."
    >
      <Field label="Why" htmlFor="void-reason" required><Input id="void-reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Entered twice" /></Field>
    </Confirm>
  );
}

/** `linked`: with the company's name, for a list of several companies. */
export function PaymentTable({ rows, linked, onChanged }) {
  const [voiding, setVoiding] = useState(null);
  return (
    <>
      <Table>
        <thead><tr><th>Paid on</th>{linked && <th>Company</th>}<th>Type</th><th>Paid by</th><th>Reference</th><th>Months</th><th className="text-right">Amount</th><th>Entered by</th><th><span className="sr-only">Void</span></th></tr></thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.payment_id} className={p.voided ? 'text-muted-foreground' : ''} data-testid="payment-row">
              <td className="whitespace-nowrap">{dateText(p.paid_on)}</td>
              {linked && <td><Link to={companyPath(p, 'billing')} className="font-medium underline-offset-4 hover:underline">{p.company_name}</Link></td>}
              <td>{p.voided ? <Pill tone="quiet" title={p.void_reason}>Voided</Pill> : p.kind === 'new' ? <Pill tone="good">First payment</Pill> : <Pill tone="info">Renewal</Pill>}</td>
              <td>{methodName(p.method)}</td>
              <td className="max-w-[12rem] truncate" title={p.note}>{p.reference || '–'}</td>
              <td>{p.months}</td>
              <td className={`whitespace-nowrap text-right font-semibold tabular-nums ${p.voided ? 'line-through' : ''}`}>{money(p.amount)}</td>
              <td className="whitespace-nowrap text-xs">{p.admin_name}</td>
              <td>{!p.voided && <Button size="sm" variant="ghost" onClick={() => setVoiding(p)} title="Void" aria-label={`Void ${money(p.amount)} from ${p.company_name}`}><RotateCcw /></Button>}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      {voiding && <VoidPayment payment={voiding} onClose={() => setVoiding(null)} onDone={() => { setVoiding(null); onChanged(); }} />}
    </>
  );
}

/** Choosing the company is part of recording a payment here; its list loads when it is needed. */
function AddPayment(props) {
  const list = useLoad('/companies');
  if (!list.data) return null;
  const choices = list.data.rows.filter((r) => r.plan.key)
    .map((r) => ({ product: r.product, company_id: r.company_id, name: r.name, plan: r.plan.name, price: r.plan.price }));
  return <RecordPayment choices={choices} {...props} />;
}

export function Payments() {
  useTitle('Payments');
  const overview = useOverview();
  const [search, setSearch, query] = useSearch('');
  const [kind, setKind] = useState('all');
  const [method, setMethod] = useState('');
  const [adding, setAdding] = useState(false);
  const list = useLoad('/payments', { ...(query && { search: query }), ...(kind !== 'all' && { kind }), ...(method && { method }) });
  const cash = overview.data?.cash;
  const done = () => { list.reload(); overview.reload(); };
  return (
    <Frame
      title="Payments"
      about="Every payment a company made to Drawlead. Recording one marks the company as paid and sets how long it is paid for."
      actions={<Button onClick={() => setAdding(true)} data-testid="new-payment"><Plus />Record a payment</Button>}
    >
      {cash && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="This month" value={money(cash.this_month)} note={`${money(cash.last_month)} last month`} />
          <Stat label="All time" value={money(cash.all_time)} note={plural(cash.payments, 'payment')} />
          <Stat label="Monthly revenue (MRR)" value={money(overview.data.mrr)} note="Pre-Sales and Client Relations plans" />
          <Stat label="Renewals due" value={overview.data.attention.renewals_due.length} note="within 7 days or late" />
        </div>
      )}
      <div className="mt-6 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <Segments value={kind} onChange={setKind} items={[['all', 'All'], ['new', 'First payments'], ['renewal', 'Renewals'], ['voided', 'Voided']]} />
        <div className="flex flex-col gap-2 sm:flex-row">
          <Choice value={method} onChange={setMethod} empty="Every method" className="sm:w-44" aria-label="Paid by" options={METHODS} />
          <SearchBox value={search} onChange={setSearch} placeholder="Company, reference or note" />
        </div>
      </div>
      <Panel className="mt-4" flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data ? !list.error && <Loading /> : !list.data.rows.length ? <Empty title="No payments">When a company pays, record it here.</Empty> : (
          <>
            <PaymentTable rows={list.data.rows} linked onChanged={done} />
            <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">{plural(list.data.count, 'payment')} counted · <b className="text-foreground">{money(list.data.total)}</b></p>
          </>
        )}
      </Panel>
      {adding && <AddPayment onClose={() => setAdding(false)} onSaved={() => { setAdding(false); done(); }} />}
    </Frame>
  );
}
