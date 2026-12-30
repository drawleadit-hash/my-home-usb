/** The first page: cash, customers, sign-ups, and what needs doing today. */
import { Link } from 'react-router-dom';
import { ArrowRight, Boxes, CalendarClock, IndianRupee, Megaphone, TrendingUp, UserPlus, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Spark } from '@/presale/charts';
import { Loading, Notice, Panel, Pill } from '@/presale/ui';
import {
  Change, Columns, dateText, errorText, Frame, ICONS, money, monthName, percent, plural, shortMoney, Stat, useData, useSession, useTitle,
} from './shared';
import { Funnel } from './Growth';
import { STATES } from './Module';

function greeting() {
  const hour = Number(new Intl.DateTimeFormat('en-IN', { hour: 'numeric', hour12: false, timeZone: 'Asia/Kolkata' }).format(new Date()));
  return hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
}

/** The most urgent thing: [title, text, button, address]. */
function nextStep(a) {
  const late = a.renewals_due.filter((r) => r.late);
  if (late.length) return [`${plural(late.length, 'renewal')} ${late.length === 1 ? 'is' : 'are'} late`, `${late[0].name} first.`, 'Subscriptions', '/subscriptions'];
  if (a.trials_ending.length) return [`${plural(a.trials_ending.length, 'trial')} end within 7 days`, `Call ${a.trials_ending[0].name} first.`, 'Subscriptions', '/subscriptions'];
  if (a.renewals_due.length) return [`${plural(a.renewals_due.length, 'renewal')} due this week`, `${a.renewals_due[0].name} first.`, 'Subscriptions', '/subscriptions'];
  if (a.unpaid_records.length) return [`${plural(a.unpaid_records.length, 'payment')} to record`, 'Companies marked as paid with no payment.', 'Subscriptions', '/subscriptions'];
  return ['Nothing is waiting', 'No trial or renewal needs a call this week.', 'Payments', '/payments'];
}

function CashCard({ d }) {
  const [title, text, yes, to] = nextStep(d.attention);
  return (
    <section className="relative flex min-w-0 flex-col overflow-hidden rounded-3xl bg-gradient-to-br from-[#B14E2F] via-[#A3472A] to-[#6B2D1B] p-5 text-white shadow-brand-lg sm:p-6" data-testid="cash-card">
      <span className="pointer-events-none absolute -right-20 -top-24 h-72 w-72 rounded-full bg-white/[0.07]" aria-hidden="true" />
      <div className="relative flex items-center gap-2">
        <h2 className="text-base font-semibold tracking-tight">Cash collected this month</h2>
        <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-medium">{monthName(d.months[d.months.length - 1].month, true)}</span>
      </div>
      <div className="relative mt-1 flex flex-wrap items-center gap-3">
        <p className="text-3xl font-semibold tracking-tight sm:text-[2.6rem] sm:leading-tight" data-testid="cash-this-month">{money(d.cash.this_month)}</p>
        <Change light now={d.cash.this_month} before={d.cash.last_month} />
      </div>
      <div className="relative mt-4"><Spark label="Cash collected, last 12 months" points={d.months.map((m) => ({ name: monthName(m.month, true), value: m.cash, label: money(m.cash) }))} /></div>
      <p className="relative mt-1 text-xs text-white/80">Last 12 months · {money(d.cash.all_time)} in all</p>
      <div className="relative mt-5 grid grid-cols-3 gap-2 text-center">
        {[['MRR', shortMoney(d.mrr)], ['New sales', d.sales.this_month], ['Renewals', d.sales.renewals_this_month]].map(([label, value]) => (
          <div key={label} className="rounded-2xl bg-white/10 px-2 py-2.5"><p className="text-lg font-semibold tabular-nums">{value}</p><p className="text-[11px] text-white/80">{label}</p></div>
        ))}
      </div>
      <div className="relative mt-5 flex items-center justify-between gap-3 rounded-2xl bg-[#fffdfc] p-3 pl-4 text-[#171310]" data-testid="attention">
        <div className="min-w-0"><p className="text-sm font-semibold">{title}</p><p className="truncate text-xs text-[#57534E]">{text}</p></div>
        <Link to={to} className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#171310] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#3A302A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2">{yes} <ArrowRight className="h-3.5 w-3.5" /></Link>
      </div>
    </section>
  );
}

function Watchlist({ a }) {
  const items = [
    ...a.renewals_due.map((r) => [r.company_id, r.name, r.late ? `Renewal late since ${dateText(r.paid_until)}` : `Renewal on ${dateText(r.paid_until)}`, r.late ? 'bad' : 'wait']),
    ...a.trials_ending.map((r) => [r.company_id, r.name, r.days_left ? `Trial ends in ${plural(r.days_left, 'day')}` : 'Trial ends today', 'wait']),
    ...a.trials_over.map((r) => [r.company_id, r.name, 'Trial ended, not paid', 'bad']),
  ];
  return (
    <Panel title="Follow up" about="Trials and renewals to call about." flush className="flex flex-col" actions={<Button asChild size="sm" variant="ghost"><Link to="/subscriptions">See all<ArrowRight /></Link></Button>}>
      {!items.length ? <p className="px-5 py-6 text-sm text-muted-foreground">Nothing to follow up this week.</p> : (
        <ul className="divide-y divide-border">
          {items.slice(0, 6).map(([id, name, text, tone]) => (
            <li key={`${id}${text}`} className="flex items-center gap-3 px-5 py-3 text-sm">
              <Link to={`/modules/pre-sale?q=${encodeURIComponent(name)}`} className="min-w-0 flex-1 truncate font-medium underline-offset-4 hover:underline">{name}</Link>
              <Pill tone={tone}>{text}</Pill>
            </li>
          ))}
          {items.length > 6 && <li className="px-5 py-2.5 text-xs text-muted-foreground">and {items.length - 6} more</li>}
        </ul>
      )}
    </Panel>
  );
}

export function Dashboard() {
  useTitle('Dashboard');
  const { admin } = useSession();
  const { overview, products } = useData();
  const d = overview.data;
  const live = (products.data || []).filter((p) => p.live);
  const first = (admin.name || '').split(' ')[0];
  return (
    <Frame
      title={`${greeting()}${first ? `, ${first}` : ''}`}
      about={`${new Intl.DateTimeFormat('en-IN', { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'Asia/Kolkata' }).format(new Date())} · Your SaaS business at a glance.`}
      actions={(
        <>
          <Button asChild variant="outline"><Link to="/marketing"><Megaphone />Marketing</Link></Button>
          <Button asChild><Link to="/payments"><IndianRupee />Payments</Link></Button>
        </>
      )}
    >
      {overview.error && <Notice tone="bad" className="mb-4">{errorText(overview.error)}</Notice>}
      {!d ? <Loading /> : (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            <CashCard d={d} />
            <div className="grid min-w-0 content-start gap-4">
              <div className="grid grid-cols-2 gap-3">
                <Stat icon={Users} label="Paying customers" value={d.states.paid} note={`of ${plural(d.states.companies, 'company', 'companies')}`} testId="stat-paying" />
                <Stat icon={UserPlus} label="New accounts this month" value={d.signups.this_month} note={`${d.signups.last_month} last month`} testId="stat-signups" />
                <Stat icon={CalendarClock} label="On free trial" value={d.states.trial} note={`${d.attention.trials_ending.length} end within 7 days`} />
                <Stat icon={TrendingUp} label="Trial to paid" value={percent(d.funnel.paid, d.funnel.signed_up)} note={d.sales.days_to_pay != null ? `${plural(d.sales.days_to_pay, 'day')} on average` : 'of companies that signed up'} />
              </div>
              <Panel title="New accounts by month" about="Companies that created an account, last 12 months.">
                <Columns label="New accounts by month" rows={d.months.map((m) => ({ month: m.month, value: m.signups }))} empty="No account made yet." />
              </Panel>
            </div>
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <Watchlist a={d.attention} />
            <Panel title="From sign-up to paid" about="Companies that came through the sign-up page.">
              <Funnel funnel={d.funnel} />
            </Panel>
            <Panel title="Latest payments" flush actions={<Button asChild size="sm" variant="ghost"><Link to="/payments">All<ArrowRight /></Link></Button>}>
              {!d.recent_payments.length ? <p className="px-5 py-6 text-sm text-muted-foreground">No payment recorded yet. Record one under Payments when a company pays.</p> : (
                <ul className="divide-y divide-border">
                  {d.recent_payments.slice(0, 6).map((p) => (
                    <li key={p.payment_id} className="flex items-center gap-3 px-5 py-3 text-sm">
                      <span className="min-w-0 flex-1"><span className="block truncate font-medium">{p.company_name}</span><span className="text-xs text-muted-foreground">{dateText(p.paid_on)}{p.voided ? ' · voided' : ''}</span></span>
                      <span className={`font-semibold tabular-nums ${p.voided ? 'text-muted-foreground line-through' : ''}`}>{money(p.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          <h2 className="mt-8 text-lg font-semibold tracking-tight">Modules</h2>
          <p className="mt-1 text-sm text-muted-foreground">{plural(d.modules.live, 'module')} live{d.modules.planned ? ` · ${d.modules.planned} more planned` : ''}. A module shows here and in the menu once companies can sign up for it.</p>
          <div className="mt-3 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {live.map((p) => {
              const Icon = ICONS[p.key] || Boxes;
              const c = p.counts;
              return (
                <Link key={p.key} to={`/modules/${p.key}`} data-testid={`module-${p.key}`} className="group flex flex-col rounded-2xl border border-border bg-card p-5 shadow-sm transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
                  <div className="flex items-center gap-3">
                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-muted"><Icon className="h-5 w-5" /></span>
                    <span className="flex-1 text-base font-semibold">{p.name}</span>
                    <Pill tone="good">Live</Pill>
                  </div>
                  <p className="mt-2 line-clamp-2 text-sm text-muted-foreground">{p.about}</p>
                  <dl className="mt-4 grid grid-cols-4 gap-2 text-sm">
                    {[['Companies', c.companies], ['Paid', c.paid], ['Trial', c.trial], ['Ended', c.trial_over]].map(([label, n]) => (
                      <div key={label}><dt className="text-xs text-muted-foreground">{label}</dt><dd className="font-semibold tabular-nums">{n}</dd></div>
                    ))}
                  </dl>
                  <span className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-primary-strong">Open {p.name}<ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" /></span>
                </Link>
              );
            })}
          </div>

          <Panel title="Newest accounts" className="mt-8" flush actions={<Button asChild size="sm" variant="ghost"><Link to="/marketing">Marketing<ArrowRight /></Link></Button>}>
            {!d.recent_signups.length ? <p className="px-5 py-6 text-sm text-muted-foreground">No company yet.</p> : (
              <ul className="divide-y divide-border">
                {d.recent_signups.slice(0, 5).map((c) => (
                  <li key={c.company_id} className="flex flex-wrap items-center gap-3 px-5 py-3 text-sm">
                    <Link to={`/modules/${c.product}?q=${encodeURIComponent(c.name)}`} className="min-w-0 flex-1 truncate font-medium underline-offset-4 hover:underline">{c.name}</Link>
                    <span className="text-xs text-muted-foreground">{dateText(c.created_at)} · {c.source === 'signup' ? 'sign-up page' : 'by hand'}</span>
                    <Pill tone={STATES[c.state][1]}>{STATES[c.state][0]}</Pill>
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
