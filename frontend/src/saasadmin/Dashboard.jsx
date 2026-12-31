/** The first page: how many companies and users there are, who to call today, and how it grows. */
import { Link } from 'react-router-dom';
import { ArrowRight, Building2, CalendarClock, IndianRupee, Users, Wallet } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Loading, Notice, Panel, Pill } from '@/presale/ui';
import {
  Change, Columns, companyPath, dateText, errorText, Frame, money, plural, shortMoney, Stat, StatePill, useOverview, useSession, useTitle,
} from './shared';

function greeting() {
  const hour = Number(new Intl.DateTimeFormat('en-IN', { hour: 'numeric', hourCycle: 'h23', timeZone: 'Asia/Kolkata' }).format(new Date()));
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
}

/** Most urgent first. */
const callList = (a) => [
  ...a.renewals_due.filter((r) => r.late).map((r) => [r, `Payment late since ${dateText(r.paid_until)}`, 'bad']),
  ...a.trials_ending.map((r) => [r, `Trial ends ${dateText(r.ends)}`, 'wait']),
  ...a.renewals_due.filter((r) => !r.late).map((r) => [r, `Renewal on ${dateText(r.paid_until)}`, 'wait']),
  ...a.trials_over.map((r) => [r, `Trial ended ${dateText(r.ended)}`, 'bad']),
  ...a.unpaid_records.map((r) => [r, 'Paid, no payment recorded', 'info']),
];

function FollowUp({ attention }) {
  const items = callList(attention);
  return (
    <Panel title={`Follow up${items.length ? ` (${items.length})` : ''}`} about="Trials and payments to call about." flush data-testid="follow-up">
      {!items.length ? <p className="px-5 py-6 text-sm text-muted-foreground">Nothing to follow up this week.</p> : (
        <ul className="max-h-[26rem] divide-y divide-border overflow-y-auto">
          {items.map(([r, text, tone]) => (
            <li key={r.company_id}>
              <Link to={companyPath(r, 'billing')} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3 text-sm hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none">
                <span className="min-w-0 flex-1"><span className="block truncate font-medium">{r.name}</span><span className="text-xs text-muted-foreground">{r.product_name}</span></span>
                <Pill tone={tone}>{text}</Pill>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function Dashboard() {
  useTitle('Dashboard');
  const { admin } = useSession();
  const { data: d, error } = useOverview();
  const first = (admin.name || '').split(' ')[0];
  return (
    <Frame
      title={`${greeting()}${first ? `, ${first}` : ''}`}
      about="Your companies and their users at a glance."
      actions={<Button asChild><Link to="/companies"><Building2 />All companies</Link></Button>}
    >
      {error && <Notice tone="bad" className="mb-4">{errorText(error)}</Notice>}
      {!d ? !error && <Loading /> : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat icon={Building2} label="Companies" value={d.states.companies} note={`${d.signups.this_month} new this month`} testId="stat-companies" />
            <Stat icon={Users} label="Active users" value={d.users} note="in all companies" testId="stat-users" />
            <Stat icon={CalendarClock} label="On free trial" value={d.states.trial} note={`${d.attention.trials_ending.length} end within 7 days`} />
            <Stat icon={Wallet} label="Paying" value={d.states.paid} note={`${d.customers.this_month} new this month`} testId="stat-paying" />
            <Stat icon={IndianRupee} label="Cash this month" value={money(d.cash.this_month)} note={`${money(d.cash.last_month)} last month`} className="col-span-2 lg:col-span-1" testId="cash-this-month" />
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <FollowUp attention={d.attention} />
            <Panel title="Newest companies" flush actions={<Button asChild size="sm" variant="ghost"><Link to="/companies">See all<ArrowRight /></Link></Button>}>
              {!d.newest.length ? <p className="px-5 py-6 text-sm text-muted-foreground">No company yet.</p> : (
                <ul className="divide-y divide-border">
                  {d.newest.slice(0, 6).map((c) => (
                    <li key={c.company_id}>
                      <Link to={companyPath(c)} className="flex items-center gap-3 px-5 py-3 text-sm hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none">
                        <span className="min-w-0 flex-1"><span className="block truncate font-medium">{c.name}</span><span className="text-xs text-muted-foreground">{c.product_name} · {dateText(c.created_at)}</span></span>
                        <StatePill state={c.state} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel title="New companies by month" about={d.products.map((p) => `${p.name} ${p.companies}`).join(' · ')}>
              <Columns label="New companies by month" rows={d.months.map((m) => ({ month: m.month, value: m.signups }))} empty="No company yet." />
            </Panel>
            <Panel title="Cash collected by month" about={<>{plural(d.cash.payments, 'payment')}, {money(d.cash.all_time)} in all. <Change now={d.cash.this_month} before={d.cash.last_month} /></>}>
              <Columns label="Cash collected by month" rows={d.months.map((m) => ({ month: m.month, value: m.cash }))} format={shortMoney} empty="No payment recorded yet." />
            </Panel>
          </div>
        </>
      )}
    </Frame>
  );
}
