import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowDownRight, ArrowRight, ArrowUpRight, CalendarClock, CircleDashed, Flame, Plus, ReceiptText, Snowflake, Sun } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Choice, Empty, Loaded, Pill } from './ui';
import { Dial, Spark, Trend } from './charts';
import { FOLLOW_KINDS, ago, dayOnly, nameOf, plural, rupees, shortRupees, useLoad, when } from './lib';
import { useSession } from './session';

const ROW = 'flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-2xl px-3 py-3 text-sm transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring';
const ALL = 'rounded text-sm font-medium text-primary-strong underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';

function Card({ title, side, children, className, ...props }) {
  return (
    <section className={cn('min-w-0 rounded-3xl border border-border bg-card p-5 shadow-sm sm:p-6', className)} {...props}>
      <div className="flex min-h-9 items-center justify-between gap-3"><h2 className="text-base font-semibold tracking-tight">{title}</h2>{side}</div>
      {children}
    </section>
  );
}

export default function Dashboard() {
  const [months, setMonths] = useState(6);
  const state = useLoad('/dashboard', { months });
  return (
    <div className="mx-auto w-full max-w-7xl px-4 pb-10 pt-2 sm:px-6 lg:px-8">
      <Loaded state={state}>
        {(data) => (
          <div className="grid gap-5 lg:grid-cols-2">
            <Pipeline data={data} />
            <Won data={data} months={months} onMonths={setMonths} />
            <Ratings ratings={data.ratings} total={data.kpis.open_leads} fresh={data.kpis.new_this_month} />
            <Stages stages={data.pipeline} kpis={data.kpis} />
            {data.approvals.length > 0 && <Approvals rows={data.approvals} />}
            <FollowUps rows={data.followups} now={data.now} />
            <Visits rows={data.visits} />
          </div>
        )}
      </Loaded>
    </div>
  );
}

// ==================== The brick card ====================

/** How much it changed, in percent. Nothing when there was nothing to compare with. */
function Change({ now, before, light, about }) {
  if (!before) return null;
  const pct = Math.round(((now - before) * 100) / before);
  const Icon = pct < 0 ? ArrowDownRight : ArrowUpRight;
  return (
    <span title={about} className={cn('inline-flex items-center gap-0.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold', light ? 'bg-[#fffdfc] text-[#773320]' : 'bg-muted text-foreground')}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />{pct > 0 ? '+' : ''}{pct}%<span className="sr-only"> {about}</span>
    </span>
  );
}

/** The one thing that needs attention most: title, text, button, address. */
function attention({ kpis, approvals }, can) {
  if (kpis.overdue) return [`${plural(kpis.overdue, 'follow-up')} ${kpis.overdue === 1 ? 'is' : 'are'} late`, 'Call these customers first.', 'See them', '/follow-ups'];
  if (approvals.length) return [`${plural(approvals.length, 'document')} to approve`, `The first is for ${approvals[0].lead.name}.`, 'Open it', `/${approvals[0].kind}/${approvals[0].id}`];
  if (kpis.due_today) return [`${plural(kpis.due_today, 'follow-up')} left for today`, 'Finish them before the evening.', 'See them', '/follow-ups'];
  if (kpis.won_this_month) return [`${plural(kpis.won_this_month, 'deal')} won this month`, `Worth ${shortRupees(kpis.won_value_this_month)}. Well done.`, ...(can('reports.view') ? ['Reports', '/reports'] : ['See them', '/leads?stage=won'])];
  if (!kpis.open_leads && can('leads.create')) return ['No open leads', 'Add an enquiry to start.', 'Add', '/leads?new=1'];
  return ['Nothing is late', 'A good time to call an open lead.', 'Leads', '/leads?stage=open'];
}

function Pipeline({ data }) {
  const { can } = useSession();
  const { kpis, weeks } = data;
  const [title, text, yes, to] = attention(data, can);
  const actions = [
    can('leads.create') && ['New enquiry', '/leads?new=1', Plus, 'new-enquiry'],
    ['Follow-ups', '/follow-ups', CalendarClock],
    can('quotations.view') && ['Quotations', '/quotations', ReceiptText],
  ].filter(Boolean);
  return (
    <section className="relative flex min-w-0 flex-col overflow-hidden rounded-3xl bg-gradient-to-br from-[#B14E2F] via-[#A3472A] to-[#6B2D1B] p-5 text-white shadow-brand-lg sm:p-6" data-testid="hero">
      <span className="pointer-events-none absolute -right-20 -top-24 h-72 w-72 rounded-full bg-white/[0.07]" aria-hidden="true" />
      <div className="relative flex min-h-9 items-center gap-2">
        <h2 className="text-base font-semibold tracking-tight">Pipeline value</h2>
        <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-xs font-medium">{plural(kpis.open_leads, 'open lead')}</span>
      </div>
      <div className="relative mt-1 flex flex-wrap items-center gap-3">
        <p className="text-3xl font-semibold tracking-tight sm:text-[2.6rem] sm:leading-tight" data-testid="pipeline-value">{rupees(kpis.pipeline_value)}</p>
        <Change light now={kpis.pipeline_value} before={weeks[weeks.length - 5].value} about="compared with 4 weeks ago" />
      </div>
      <div className="relative mt-4"><Spark label="Pipeline value, last 12 weeks" points={weeks.map((w) => ({ name: dayOnly(w.at), value: w.value, label: rupees(w.value) }))} /></div>
      <p className="relative mt-1 text-xs text-white/80">Open leads over the last 12 weeks</p>
      <div className="relative my-5 flex flex-wrap gap-2">
        {actions.map(([label, go, Icon, id]) => (
          <Link key={label} to={go} data-testid={id} className="inline-flex min-w-fit flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-full bg-white/15 px-4 py-2.5 text-sm font-medium transition-colors hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"><Icon className="h-4 w-4" />{label}</Link>
        ))}
      </div>
      <div className="relative mt-auto flex items-center justify-between gap-3 rounded-2xl bg-[#fffdfc] p-3 pl-4 text-[#171310]" data-testid="attention">
        <div className="min-w-0"><p className="text-sm font-semibold">{title}</p><p className="truncate text-xs text-[#57534E]">{text}</p></div>
        <Link to={to} className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#171310] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#3A302A] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2">{yes} <ArrowRight className="h-3.5 w-3.5" /></Link>
      </div>
    </section>
  );
}

// ==================== The other cards ====================

function Won({ data, months, onMonths }) {
  const sum = (key) => data.months.reduce((total, m) => total + m[key], 0);
  return (
    <Card title="Deals won" data-testid="won-card" side={<Choice aria-label="Time" value={String(months)} onChange={(v) => onMonths(Number(v))} className="w-auto rounded-full" options={[['6', 'Last 6 months'], ['12', 'Last 12 months']]} />}>
      <div className="mt-1 flex flex-wrap items-center gap-3">
        <p className="text-3xl font-semibold tracking-tight">{rupees(sum('won_value'))}</p>
        <Change now={sum('won_value')} before={data.won_value_before} about={`compared with the ${data.months.length} months before`} />
      </div>
      <p className="mb-5 mt-1 text-sm text-muted-foreground">{plural(sum('won'), 'deal')} won and {plural(sum('enquiries'), 'new enquiry', 'new enquiries')}</p>
      <Trend rows={data.months} money={shortRupees} />
    </Card>
  );
}

// Each line: key, name, icon, colour of the ticks, colour of the icon box.
const PARTS = [
  ['hot', 'Hot', Flame, 'stroke-[#B14E2F]', 'bg-[#B14E2F] text-white'],
  ['warm', 'Warm', Sun, 'stroke-[#E0A030] dark:stroke-[#C2942A]', 'bg-[#E0A030] text-[#171310] dark:bg-[#C2942A]'],
  ['cold', 'Cold', Snowflake, 'stroke-[#A8A29E] dark:stroke-[#8A827B]', 'bg-[#A8A29E] text-[#171310] dark:bg-[#8A827B]'],
  ['none', 'Not scored', CircleDashed, 'stroke-[#E2DEDA] dark:stroke-[#3A342F]', 'bg-[#E2DEDA] text-[#171310] dark:bg-[#3A342F] dark:text-white'],
];

function Ratings({ ratings, total, fresh }) {
  const [active, setActive] = useState('');
  const show = (key) => ({ onPointerEnter: () => setActive(key), onPointerLeave: () => setActive(''), onFocus: () => setActive(key), onBlur: () => setActive('') });
  return (
    <Card title="Lead quality" side={<span className="text-sm text-muted-foreground">{fresh} new this month</span>} className="flex flex-col">
      <div className="my-auto py-4"><Dial title="Open leads" value={total} active={active} parts={PARTS.map(([key, name, , stroke]) => ({ key, name, value: ratings[key], stroke }))} /></div>
      <ul className="grid grid-cols-2 gap-1 border-t border-border pt-4 sm:grid-cols-4 lg:grid-cols-2 xl:grid-cols-4">
        {PARTS.map(([key, name, Icon, , tone]) => (
          <li key={key}>
            <Link to={`/leads?stage=open&rating=${key}`} {...show(key)} data-testid={`rating-${key}`} className="flex items-center gap-2.5 rounded-xl p-2 transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg', tone)}><Icon className="h-4 w-4" /></span>
              <span className="min-w-0 leading-tight"><span className="block whitespace-nowrap text-xs text-muted-foreground">{name}</span><span className="block text-sm font-semibold tabular-nums">{ratings[key]}</span></span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** A tile for each stage. The colour rises with the number of leads in it. */
function Stages({ stages, kpis }) {
  const top = Math.max(...stages.map((s) => s.count), 1);
  return (
    <Card title="Pipeline by stage" side={<Link to="/leads?view=board" className={ALL}>Open the board</Link>}>
      <p className="mt-1 text-3xl font-semibold tracking-tight" data-testid="conversion">{kpis.closed ? `${kpis.conversion_pct}%` : '–'}</p>
      <p className="mb-5 mt-1 text-sm text-muted-foreground">{kpis.closed ? `of closed deals are won: ${kpis.won} won, ${kpis.lost} lost` : 'No closed deals yet'}</p>
      <ul className="grid grid-cols-4 gap-x-2 gap-y-3 xl:gap-x-3">
        {stages.map((s) => (
          <li key={s.stage} className="min-w-0">
            <Link to={`/leads?stage=${s.stage}`} title={`${s.name}: ${plural(s.count, 'lead')}, ${rupees(s.value)}`} data-testid={`stage-${s.stage}`} className="group block rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <span className="relative flex h-[4.75rem] items-center justify-center overflow-hidden rounded-2xl bg-primary-soft">
                <span className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-[#B14E2F] to-[#CD7051] transition-opacity group-hover:opacity-85" style={{ height: `${(s.count / top) * 100}%` }} />
                <span className="relative rounded-full bg-card px-2.5 py-0.5 text-sm font-semibold tabular-nums shadow-sm">{s.count}</span>
              </span>
              <span className="-mx-1 mt-1.5 block truncate text-center text-[11px] font-medium tracking-tight sm:text-xs lg:text-[11px] xl:text-xs">{s.stage === 'estimation' ? 'Estimate' : s.name}</span>
              <span className="block truncate text-center text-xs text-muted-foreground">{s.count ? shortRupees(s.value) : '–'}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

// ==================== What comes next ====================

function Approvals({ rows }) {
  return (
    <Card title="Waiting for your approval" className="lg:col-span-2">
      <ul className="-mx-3 mt-2">
        {rows.map((a) => (
          <li key={a.id}>
            <Link to={`/${a.kind}/${a.id}`} className={ROW}>
              <span><b className="font-medium">{a.name} {a.number} v{a.version}</b> <span className="text-muted-foreground">for {a.lead.name}</span></span>
              <span className="text-muted-foreground">{a.totals ? `${rupees(a.totals.total)}, ` : ''}{a.submitted_by_name}, {ago(a.updated_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function FollowUps({ rows, now }) {
  return (
    <Card title="Next follow-ups" side={<Link to="/follow-ups" className={ALL}>See all</Link>}>
      {rows.length ? (
        <ul className="-mx-3 mt-2">
          {rows.map((f) => (
            <li key={f.followup_id}>
              <Link to={`/leads/${f.lead_id}?tab=activity`} className={ROW}>
                <span className="min-w-0"><b className="font-medium">{f.lead.name}</b> <span className="text-muted-foreground">{nameOf(FOLLOW_KINDS, f.kind)}, {f.person_name}</span></span>
                {f.due_at < now ? <Pill tone="bad">Late: {when(f.due_at)}</Pill> : <span className="text-muted-foreground">{when(f.due_at)}</span>}
              </Link>
            </li>
          ))}
        </ul>
      ) : <Empty title="No follow-ups planned">Open a lead and plan the next call or meeting.</Empty>}
    </Card>
  );
}

function Visits({ rows }) {
  return (
    <Card title="Next site visits" side={<Link to="/visits" className={ALL}>See all</Link>}>
      {rows.length ? (
        <ul className="-mx-3 mt-2">
          {rows.map((v) => (
            <li key={v.visit_id}>
              <Link to={`/visits/${v.visit_id}`} className={ROW}>
                <span className="min-w-0"><b className="font-medium">{v.lead.name}</b> <span className="text-muted-foreground">{v.address || v.lead.location}, {v.person_name}</span></span>
                <span className="text-muted-foreground">{when(v.scheduled_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : <Empty title="No site visits planned">Plan a visit from a qualified lead.</Empty>}
    </Card>
  );
}
