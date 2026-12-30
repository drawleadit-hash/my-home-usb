/** Operations: Subscriptions (what needs doing), Payments (the money received) and the Activity log. */
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlarmClock, ArrowRight, CircleAlert, IndianRupee, Plus, ReceiptText, RotateCcw, Wallet } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Confirm, Empty, Field, Loading, Notice, Panel, Pill, Segments, Table } from '@/presale/ui';
import { SearchBox } from '@/presale/kit';
import { api, dateText, errorText, Frame, money, plural, Stat, useData, useLoad, useTitle } from './shared';
import { methodName, RecordPayment } from './Module';

const companyLink = (name, product = 'pre-sale') => `/modules/${product}?q=${encodeURIComponent(name)}`;

// ==================== Subscriptions ====================

const GROUPS = [
  ['renewals_due', 'Renewals due', 'Paid companies whose paid period ends within 7 days, or has ended.', Wallet,
    (r) => (r.late ? <Pill tone="bad">Ended {dateText(r.paid_until)}</Pill> : <Pill tone="wait">Ends {dateText(r.paid_until)}</Pill>)],
  ['trials_ending', 'Trials ending soon', 'Call them before the trial ends: this is when most companies decide.', AlarmClock,
    (r) => <Pill tone="wait">{r.days_left ? `${plural(r.days_left, 'day')} left` : 'Ends today'}</Pill>],
  ['trials_over', 'Trial ended, not paid', 'They can sign in but cannot work until they pay.', CircleAlert,
    (r) => <Pill tone="bad">Ended {dateText(r.ended)}</Pill>],
  ['unpaid_records', 'Paid, but no payment recorded', 'Marked as paid by hand. Record what they paid so Sales and cash are right.', ReceiptText,
    () => <Pill tone="info">No payment yet</Pill>],
];

export function Subscriptions() {
  useTitle('Subscriptions');
  const { overview, reloadAll } = useData();
  const [paying, setPaying] = useState(null);
  const data = overview.data;
  const price = (name) => data?.plans.find((p) => p.name === name)?.price;
  return (
    <Frame title="Subscriptions" about="Trials that end soon, renewals that are due, and the plans companies are on.">
      {overview.error && <Notice tone="bad">{errorText(overview.error)}</Notice>}
      {!data ? <Loading /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Paying companies" value={data.states.paid} note={`${money(data.mrr)} a month`} />
            <Stat label="On trial" value={data.states.trial} note={`${data.attention.trials_ending.length} end within 7 days`} />
            <Stat label="Trial ended, not paid" value={data.states.trial_over} tone={data.states.trial_over ? 'bad' : null} />
            <Stat label="Renewals due" value={data.attention.renewals_due.length} note="within 7 days or late" tone={data.attention.renewals_due.some((r) => r.late) ? 'bad' : null} />
          </div>
          <div className="mt-6 grid gap-4 xl:grid-cols-2">
            {GROUPS.map(([key, title, about, Icon, badge]) => {
              const rows = data.attention[key];
              return (
                <Panel key={key} title={<span className="flex items-center gap-2"><Icon className="h-4 w-4" />{title}<span className="text-sm font-normal text-muted-foreground">{rows.length}</span></span>} about={about} flush data-testid={`group-${key}`}>
                  {!rows.length ? <p className="px-5 py-4 text-sm text-muted-foreground">Nothing here.</p> : (
                    <ul className="divide-y divide-border">
                      {rows.map((r) => (
                        <li key={r.company_id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
                          <div className="min-w-0 flex-1">
                            <Link to={companyLink(r.name, r.product)} className="font-medium underline-offset-4 hover:underline">{r.name}</Link>
                            <p className="text-xs text-muted-foreground">{r.plan || 'No plan'}</p>
                          </div>
                          {badge(r)}
                          <Button size="sm" variant="outline" onClick={() => setPaying({ ...r, price: r.price ?? price(r.plan) })}><IndianRupee />Payment</Button>
                        </li>
                      ))}
                    </ul>
                  )}
                </Panel>
              );
            })}
          </div>
          <Panel title="Plans" about="How many companies chose each plan, and how many of them pay." className="mt-6" flush>
            <Table>
              <thead><tr><th>Plan</th><th>Price a month</th><th>Companies</th><th>Paying</th><th>Monthly revenue</th></tr></thead>
              <tbody>
                {data.plans.map((p) => (
                  <tr key={p.key}><td className="font-medium">{p.name}</td><td>{money(p.price)}</td><td>{p.companies}</td><td>{p.paying}</td><td>{money(p.paying * p.price)}</td></tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        </>
      )}
      {paying && <RecordPayment company={paying} onClose={() => setPaying(null)} onSaved={() => { setPaying(null); reloadAll(); }} />}
    </Frame>
  );
}

// ==================== Payments ====================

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
      about="It stays in the list, but no longer counts in cash collected or in the paid period. The company stays paid: change that under Modules if needed."
    >
      <Field label="Why" htmlFor="void-reason" required><Input id="void-reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Entered twice" /></Field>
    </Confirm>
  );
}

export function Payments() {
  useTitle('Payments');
  const { overview, reloadAll } = useData();
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('all');
  const [method, setMethod] = useState('');
  const [adding, setAdding] = useState(false);
  const [voiding, setVoiding] = useState(null);
  useEffect(() => { const t = setTimeout(() => setQuery(search), 300); return () => clearTimeout(t); }, [search]);
  const list = useLoad('/payments', { search: query, ...(kind !== 'all' && { kind }), ...(method && { method }) });
  const companies = useLoad('/products/pre-sale/companies');
  const erpCompanies = useLoad('/products/erp/companies');
  const choices = [...(erpCompanies.data?.rows || []), ...(companies.data?.rows || [])].filter((r) => r.plan.key)
    .map((r) => ({ product: r.product, company_id: r.company_id, name: r.name, plan: r.plan.name, price: r.plan.price }));
  const cash = overview.data?.cash;
  const done = () => { list.reload(); reloadAll(); };
  return (
    <Frame
      title="Payments"
      about="Every payment a company made to Drawlead. Recording one marks the company as paid and sets how long it is paid for."
      actions={<Button onClick={() => setAdding(true)} data-testid="new-payment"><Plus />Record a payment</Button>}
    >
      {cash && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Cash collected, all time" value={money(cash.all_time)} note={plural(cash.payments, 'payment')} />
          <Stat label="This month" value={money(cash.this_month)} note={`${money(cash.last_month)} last month`} />
          <Stat label="Monthly revenue (MRR)" value={money(overview.data.mrr)} note="paid companies, at their plan price" />
          <Stat label="Renewals this month" value={overview.data.sales.renewals_this_month} />
        </div>
      )}
      <div className="mt-6 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <Segments value={kind} onChange={setKind} items={[['all', 'All'], ['new', 'New sales'], ['renewal', 'Renewals'], ['voided', 'Voided']]} />
        <div className="flex flex-col gap-2 sm:flex-row">
          <Choice value={method} onChange={setMethod} empty="Every method" className="sm:w-44" aria-label="Paid by"
            options={[['upi', 'UPI'], ['bank', 'Bank transfer'], ['card', 'Card'], ['cash', 'Cash'], ['cheque', 'Cheque'], ['other', 'Other']]} />
          <SearchBox value={search} onChange={setSearch} placeholder="Company, reference or note" />
        </div>
      </div>
      <Panel className="mt-4" flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data && !list.error ? <Loading /> : !list.data?.rows.length ? (
          <Empty title="No payments" action={<Button variant="outline" onClick={() => setAdding(true)}><Plus />Record a payment</Button>}>
            When a company pays, record it here: the amount, how they paid and the months it covers.
          </Empty>
        ) : (
          <>
            <Table>
              <thead><tr><th>Paid on</th><th>Company</th><th>Type</th><th>Paid by</th><th>Reference</th><th>Months</th><th className="text-right">Amount</th><th>Entered by</th><th><span className="sr-only">Void</span></th></tr></thead>
              <tbody>
                {list.data.rows.map((p) => (
                  <tr key={p.payment_id} className={p.voided ? 'text-muted-foreground' : ''} data-testid="payment-row">
                    <td className="whitespace-nowrap">{dateText(p.paid_on)}</td>
                    <td><Link to={companyLink(p.company_name, p.product)} className="font-medium underline-offset-4 hover:underline">{p.company_name}</Link></td>
                    <td>{p.voided ? <Pill tone="quiet" title={p.void_reason}>Voided</Pill> : p.kind === 'new' ? <Pill tone="good">New sale</Pill> : <Pill tone="info">Renewal</Pill>}</td>
                    <td>{methodName(p.method)}</td>
                    <td className="max-w-[12rem] truncate" title={p.note}>{p.reference || '–'}</td>
                    <td>{p.months}</td>
                    <td className={`whitespace-nowrap text-right font-semibold tabular-nums ${p.voided ? 'line-through' : ''}`}>{money(p.amount)}</td>
                    <td className="whitespace-nowrap text-xs">{p.admin_name}</td>
                    <td>{!p.voided && <Button size="sm" variant="ghost" onClick={() => setVoiding(p)} aria-label={`Void ${money(p.amount)} from ${p.company_name}`}><RotateCcw /></Button>}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">
              {plural(list.data.count, 'payment')} counted · <b className="text-foreground">{money(list.data.total)}</b>
            </p>
          </>
        )}
      </Panel>
      {adding && <RecordPayment choices={choices} onClose={() => setAdding(false)} onSaved={() => { setAdding(false); done(); }} />}
      {voiding && <VoidPayment payment={voiding} onClose={() => setVoiding(null)} onDone={() => { setVoiding(null); done(); }} />}
    </Frame>
  );
}

// ==================== Activity log ====================

export function Activity() {
  useTitle('Activity log');
  const activity = useLoad('/audit');
  const [search, setSearch] = useState('');
  const rows = useMemo(() => {
    const text = search.trim().toLowerCase();
    return (activity.data || []).filter((a) => !text || `${a.text} ${a.admin_name}`.toLowerCase().includes(text));
  }, [activity.data, search]);
  return (
    <Frame title="Activity log" about="What every admin changed: plans, trials, payments, passwords, companies switched off." actions={<SearchBox value={search} onChange={setSearch} placeholder="Search the log" />}>
      <Panel flush>
        {activity.error && <Notice tone="bad" className="m-4">{errorText(activity.error)}</Notice>}
        {!activity.data && !activity.error ? <Loading /> : !rows.length ? <Empty title="Nothing here">No change matches.</Empty> : (
          <ol className="divide-y divide-border">
            {rows.map((a) => (
              <li key={a.audit_id} className="flex flex-col gap-1 px-5 py-3 text-sm sm:flex-row sm:items-center sm:gap-4">
                <span className="w-28 shrink-0 text-xs text-muted-foreground">{dateText(a.at)}</span>
                <span className="min-w-0 flex-1">{a.text}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{a.admin_name}</span>
              </li>
            ))}
          </ol>
        )}
      </Panel>
      <p className="mt-3 text-xs text-muted-foreground">The last 200 changes. <Link to="/" className="inline-flex items-center gap-1 underline-offset-4 hover:underline">Dashboard <ArrowRight className="h-3 w-3" /></Link></p>
    </Frame>
  );
}
