import { useState } from 'react';
import { Check, Loader2, LogOut } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { api, daysText, errorText, paise, plural, rupees, showError, stampDate, useLoad } from './lib';
import { useSession } from './session';
import { Loaded, Modal, Notice, Page, Panel, Pill, Table } from './ui';
import { toast } from 'sonner';

const STATE = {
  trial: ['info', 'Free trial'], paid: ['good', 'Paid'], trial_ended: ['bad', 'Trial ended'], expired: ['bad', 'Plan ended'],
  complimentary: ['good', 'Free of charge'],
};

function stateLine(plan) {
  if (plan.kind === 'complimentary') return 'Your account is free of charge.';
  if (plan.kind === 'trial') return `Your free trial runs until ${stampDate(plan.ends_at)} (${daysText(plan.days_left)} left).`;
  if (plan.kind === 'paid') return `Paid until ${stampDate(plan.ends_at)} (${daysText(plan.days_left)} left).`;
  const view = plan.access === 'view_only' ? ` You can look at your data until ${stampDate(plan.view_only_until)}.` : '';
  return `Your plan ended on ${stampDate(plan.ends_at)}.${view} Your data is kept until ${stampDate(plan.delete_after)}.`;
}

function loadRazorpay() {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://checkout.razorpay.com/v1/checkout.js';
    script.onload = resolve;
    script.onerror = () => reject(new Error('The payment window could not be opened. Please try again.'));
    document.body.appendChild(script);
  });
}

function PlanChoice({ quote, selected, onSelect, saving }) {
  const yearly = quote.cycle === 'yearly';
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onSelect}
      data-testid={`plan-${quote.cycle}`}
      className={cn('flex w-full flex-col rounded-xl border p-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', selected ? 'border-primary bg-primary-soft' : 'border-border hover:border-ink-300')}
    >
      <span className="flex items-center justify-between gap-2">
        <span className="font-semibold">{yearly ? 'Every year' : 'Every month'}</span>
        <span className={cn('flex h-5 w-5 items-center justify-center rounded-full border', selected ? 'border-primary bg-primary text-primary-foreground' : 'border-input')}>{selected && <Check className="h-3 w-3" />}</span>
      </span>
      <span className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{paise(quote.subtotal_paise)}</span>
      <span className="text-sm text-muted-foreground">plus {quote.gst_percent}% GST{yearly && saving > 0 ? `. You save ${paise(saving)}` : ''}</span>
    </button>
  );
}

export default function Billing({ locked = false }) {
  const { refresh, signOut } = useSession();
  const state = useLoad('/company/billing');
  const [cycle, setCycle] = useState('monthly');
  const [busy, setBusy] = useState(false);
  const [testOrder, setTestOrder] = useState(null);

  const confirm = async (order, payload) => {
    setBusy(true);
    try {
      const { data } = await api.post('/company/billing/confirm', { invoice_id: order.invoice_id, payload });
      toast.success(`Payment received. Your plan runs until ${stampDate(data.subscription.ends_at)}.`);
      setTestOrder(null);
      await Promise.all([state.reload(), refresh()]);
    } catch (error) {
      showError(error);
    } finally {
      setBusy(false);
    }
  };

  const pay = async () => {
    setBusy(true);
    try {
      const { data: order } = await api.post('/company/billing/checkout', { cycle });
      if (order.checkout.provider === 'fake') { setTestOrder(order); return; }
      await loadRazorpay();
      new window.Razorpay({
        key: order.checkout.key_id, order_id: order.order_id, amount: order.checkout.amount, currency: 'INR', name: 'Drawlead',
        description: cycle === 'yearly' ? 'One year' : 'One month',
        handler: (result) => confirm(order, { razorpay_payment_id: result.razorpay_payment_id, razorpay_signature: result.razorpay_signature }),
      }).open();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
    }
  };

  const page = (
    <Page
      title="Plan and billing"
      about="What you use, what it costs and your payments."
      actions={locked && <Button variant="outline" onClick={signOut}><LogOut /> Sign out</Button>}
    >
      <Loaded state={state}>
        {({ subscription, products, monthly, yearly, payment, invoices }) => {
          const quote = cycle === 'yearly' ? yearly : monthly;
          const [tone, word] = STATE[subscription.kind] || ['quiet', subscription.kind];
          const free = subscription.kind === 'complimentary';
          const saving = monthly.subtotal_paise * 12 - yearly.subtotal_paise;
          return (
            <div className="space-y-6">
              {locked && <Notice tone="bad" title="Your plan has ended">Your data is safe. Renew below to open your account again.</Notice>}
              <Panel title="Your plan" actions={<Pill tone={tone} data-testid="plan-state">{word}</Pill>}>
                <p className="text-sm">{stateLine(subscription)}</p>
                <ul className="mt-3 space-y-1 text-sm text-muted-foreground">
                  {products.map((p) => <li key={p.key}><b className="font-medium text-foreground">{p.name}</b>: {p.description.toLowerCase()}</li>)}
                </ul>
              </Panel>

              {!free && quote.total_paise > 0 && (
                <Panel title="Renew" about="Days you have not used are kept and added to the new period.">
                  <div className="grid gap-6 lg:grid-cols-2">
                    <div className="grid content-start gap-3 sm:grid-cols-2" role="radiogroup" aria-label="How often to pay">
                      <PlanChoice quote={monthly} selected={cycle === 'monthly'} onSelect={() => setCycle('monthly')} />
                      <PlanChoice quote={yearly} selected={cycle === 'yearly'} onSelect={() => setCycle('yearly')} saving={saving} />
                    </div>
                    <div>
                      <dl className="space-y-2 text-sm tabular-nums" data-testid="price-lines">
                        {quote.lines.map((line) => (
                          <div key={line.module}>
                            <div className="flex justify-between gap-4"><dt>{line.name}, up to {plural(line.included_employees, 'employee')}</dt><dd>{rupees(line.base_price)} a month</dd></div>
                            {line.extra_employees > 0 && <div className="flex justify-between gap-4 text-muted-foreground"><dt>{plural(line.extra_employees, 'extra employee')} at {rupees(line.extra_employee_price)}</dt><dd>{rupees(line.extra_employees * line.extra_employee_price)} a month</dd></div>}
                            {line.months_charged > 1 && <div className="flex justify-between gap-4 text-muted-foreground"><dt>12 months, you pay for {line.months_charged}</dt><dd>{paise(line.amount_paise)}</dd></div>}
                          </div>
                        ))}
                        <div className="flex justify-between gap-4 text-muted-foreground"><dt>GST {quote.gst_percent}%</dt><dd>{paise(quote.gst_paise)}</dd></div>
                        <div className="flex justify-between gap-4 border-t border-border pt-2 text-base font-semibold"><dt>Total to pay</dt><dd data-testid="total">{paise(quote.total_paise)}</dd></div>
                      </dl>
                      {payment
                        ? <Button size="lg" className="mt-4 w-full" onClick={pay} disabled={busy} data-testid="pay">{busy && <Loader2 className="animate-spin" />} Pay {paise(quote.total_paise)}</Button>
                        : <Notice tone="wait" className="mt-4">Online payment is not switched on yet. Please contact Drawlead support to renew.</Notice>}
                      <p className="mt-2 text-xs text-muted-foreground">Counted for {plural(quote.employees, 'active employee')} today. If you add people later, the price changes at the next renewal.</p>
                    </div>
                  </div>
                </Panel>
              )}

              <Panel title="Payments" flush>
                {invoices.length === 0 ? <p className="px-5 py-8 text-center text-sm text-muted-foreground">No payments yet.</p> : (
                  <Table>
                    <thead><tr><th>Number</th><th>Paid on</th><th>For</th><th className="text-right">Amount</th></tr></thead>
                    <tbody>
                      {invoices.map((i) => (
                        <tr key={i.invoice_id}>
                          <td className="font-medium">{i.number} {i.test && <Pill tone="wait" className="ml-1">Test</Pill>}</td>
                          <td className="whitespace-nowrap">{stampDate(i.paid_at)}</td>
                          <td className="whitespace-nowrap text-muted-foreground">{i.period_start ? `${stampDate(i.period_start)} to ${stampDate(i.period_end)}` : i.cycle}</td>
                          <td className="text-right font-medium tabular-nums">{paise(i.total_paise)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                )}
              </Panel>
            </div>
          );
        }}
      </Loaded>

      <Modal
        open={!!testOrder}
        onClose={() => setTestOrder(null)}
        title="Test payment"
        about="No real money moves. Choose what the payment service should answer."
        footer={(
          <>
            <Button variant="outline" disabled={busy} onClick={() => confirm(testOrder, { outcome: 'failed' })} data-testid="test-fail">Payment fails</Button>
            <Button disabled={busy} onClick={() => confirm(testOrder, { outcome: 'success', order_id: testOrder.order_id })} data-testid="test-success">Payment works</Button>
          </>
        )}
      >
        <p className="text-2xl font-semibold tabular-nums">{paise(testOrder?.total_paise)}</p>
      </Modal>
    </Page>
  );
  return locked ? <div className="min-h-screen bg-canvas">{page}</div> : page;
}
