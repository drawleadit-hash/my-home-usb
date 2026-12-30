/** Growth: Sales (who pays, and how much came in) and Marketing (who signs up, and how many of them pay). */
import { Link } from 'react-router-dom';
import { ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Bars } from '@/presale/charts';
import { Loading, Notice, Panel, Pill, Table } from '@/presale/ui';
import {
  Change, Columns, dateText, errorText, Frame, money, monthName, percent, plural, shortMoney, Stat, useData, useTitle,
} from './shared';
import { STATES } from './Module';

function useOverview() {
  const { overview } = useData();
  return overview;
}

function Wait({ state }) {
  if (state.error) return <Notice tone="bad">{errorText(state.error)}</Notice>;
  return <Loading />;
}

/** Signed up, chose a plan, paid: companies that came through the sign-up page. */
export function Funnel({ funnel }) {
  const rows = [
    { key: 'signed_up', name: 'Signed up', value: funnel.signed_up, label: funnel.signed_up },
    { key: 'chose_plan', name: 'Started a trial', value: funnel.chose_plan, label: `${funnel.chose_plan} · ${percent(funnel.chose_plan, funnel.signed_up)}` },
    { key: 'paid', name: 'Paid', value: funnel.paid, label: `${funnel.paid} · ${percent(funnel.paid, funnel.signed_up)}` },
  ];
  return <Bars rows={rows} empty="No company has signed up yet." />;
}

export function Sales() {
  useTitle('Sales');
  const state = useOverview();
  const d = state.data;
  return (
    <Frame title="Sales" about="Companies that became paying customers, renewals, and the cash collected.">
      {!d ? <Wait state={state} /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <Stat label="New sales this month" value={d.sales.this_month} note={`${d.sales.last_month} last month`} testId="sales-this-month" />
            <Stat label="Cash this month" value={money(d.cash.this_month)} note={`${money(d.cash.last_month)} last month`} />
            <Stat label="Renewals this month" value={d.sales.renewals_this_month} />
            <Stat label="Paying customers" value={d.states.paid} note={`${d.sales.all_time} sales in all`} />
            <Stat label="MRR" value={money(d.mrr)} note={`${money(d.mrr * 12)} a year`} />
            <Stat label="Days from trial to paid" value={d.sales.days_to_pay ?? '–'} note="on average" />
          </div>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <Panel title="New sales by month" about="Companies that paid for the first time.">
              <Columns label="New sales by month" rows={d.months.map((m) => ({ month: m.month, value: m.sales }))} empty="No sales yet." />
            </Panel>
            <Panel title="Cash collected by month" about={<>All payments, new and renewals. <Change now={d.cash.this_month} before={d.cash.last_month} /></>}>
              <Columns label="Cash collected by month" rows={d.months.map((m) => ({ month: m.month, value: m.cash }))} format={shortMoney} empty="No payment recorded yet." />
            </Panel>
          </div>
          <Panel title="Month by month" className="mt-6" flush>
            <Table>
              <thead><tr><th>Month</th><th>New sales</th><th>Renewals</th><th className="text-right">Cash collected</th></tr></thead>
              <tbody>
                {[...d.months].reverse().map((m) => (
                  <tr key={m.month}><td>{monthName(m.month, true)}</td><td>{m.sales}</td><td>{m.renewals}</td><td className="text-right tabular-nums">{money(m.cash)}</td></tr>
                ))}
              </tbody>
            </Table>
          </Panel>
          <Panel title="Latest payments" className="mt-6" flush actions={<Button asChild size="sm" variant="outline"><Link to="/payments">All payments</Link></Button>}>
            {!d.recent_payments.length ? <p className="px-5 py-4 text-sm text-muted-foreground">No payment recorded yet.</p> : (
              <ul className="divide-y divide-border">
                {d.recent_payments.map((p) => (
                  <li key={p.payment_id} className="flex items-center gap-3 px-5 py-3 text-sm">
                    <span className="min-w-0 flex-1"><span className="font-medium">{p.company_name}</span><span className="block text-xs text-muted-foreground">{dateText(p.paid_on)} · {plural(p.months, 'month')}</span></span>
                    {p.voided ? <Pill tone="quiet">Voided</Pill> : p.kind === 'new' ? <Pill tone="good">New sale</Pill> : <Pill tone="info">Renewal</Pill>}
                    <span className={`w-24 text-right font-semibold tabular-nums ${p.voided ? 'text-muted-foreground line-through' : ''}`}>{money(p.amount)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </>
      )}
    </Frame>
  );
}

export function Marketing() {
  useTitle('Marketing');
  const state = useOverview();
  const { products } = useData();
  const d = state.data;
  const live = (products.data || []).filter((p) => p.live && p.signup);
  return (
    <Frame
      title="Marketing"
      about="How many companies create an account, and how many of them start a trial and pay."
      actions={live.map((p) => <Button key={p.key} asChild variant="outline"><a href={p.signup} target="_blank" rel="noreferrer">{p.name} sign-up page<ExternalLink /></a></Button>)}
    >
      {!d ? <Wait state={state} /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <Stat label="Accounts this month" value={d.signups.this_month} note={`${d.signups.last_month} last month`} testId="signups-this-month" />
            <Stat label="Last 7 days" value={d.signups.last_7_days} />
            <Stat label="All accounts" value={d.states.companies} note={`${d.signups.self} signed up · ${d.signups.by_hand} by hand`} />
            <Stat label="Started a trial" value={percent(d.funnel.chose_plan, d.funnel.signed_up)} note="of those who signed up" />
            <Stat label="Bought a plan" value={percent(d.funnel.paid, d.funnel.signed_up)} note="of those who signed up" />
            <Stat label="Still choosing a plan" value={d.states.choose} />
          </div>
          <div className="mt-6 grid gap-4 lg:grid-cols-5">
            <Panel title="From sign-up to paid" about="Companies that came through the sign-up page." className="lg:col-span-2">
              <Funnel funnel={d.funnel} />
            </Panel>
            <Panel title="New accounts by month" about={<>Every company account made. <Change now={d.signups.this_month} before={d.signups.last_month} /></>} className="lg:col-span-3">
              <Columns label="New accounts by month" rows={d.months.map((m) => ({ month: m.month, value: m.signups }))} empty="No account made yet." />
            </Panel>
          </div>
          <Panel title="Month by month" className="mt-6" flush>
            <Table>
              <thead><tr><th>Month</th><th>New accounts</th><th>Through sign-up</th><th>Trials started</th><th>Became paying</th><th>Trial to paid</th></tr></thead>
              <tbody>
                {[...d.months].reverse().map((m) => (
                  <tr key={m.month}><td>{monthName(m.month, true)}</td><td>{m.signups}</td><td>{m.self_signups}</td><td>{m.trials}</td><td>{m.sales}</td><td>{percent(m.sales, m.trials)}</td></tr>
                ))}
              </tbody>
            </Table>
          </Panel>
          <Panel title="Newest accounts" className="mt-6" flush>
            <Table>
              <thead><tr><th>Business</th><th>Made</th><th>How</th><th>Plan</th><th>State</th></tr></thead>
              <tbody>
                {d.recent_signups.map((c) => (
                  <tr key={c.company_id}>
                    <td><Link to={`/modules/${c.product}?q=${encodeURIComponent(c.name)}`} className="font-medium underline-offset-4 hover:underline">{c.name}</Link></td>
                    <td className="whitespace-nowrap">{dateText(c.created_at)}</td>
                    <td>{c.source === 'signup' ? 'Sign-up page' : 'By hand'}</td>
                    <td>{c.plan || '–'}</td>
                    <td><Pill tone={STATES[c.state][1]}>{STATES[c.state][0]}</Pill></td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Panel>
        </>
      )}
    </Frame>
  );
}
