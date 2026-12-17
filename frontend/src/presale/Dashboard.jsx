import { Link, useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Empty, Figure, Figures, Loaded, Page, Panel, Pill } from './ui';
import { Bars, Months } from './charts';
import { FOLLOW_KINDS, ago, nameOf, plural, rupees, shortRupees, useLoad, when } from './lib';
import { useSession } from './session';

const ROW = 'flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 py-3 text-sm transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring';
const PLACES = { estimates: 'estimates', proposals: 'proposals', quotations: 'quotations' };

export default function Dashboard() {
  const { user, can } = useSession();
  const go = useNavigate();
  const state = useLoad('/dashboard');
  return (
    <Page
      title={`Hello, ${user.name.split(' ')[0]}`}
      about={can('leads.view_all') ? 'All leads of your company.' : 'The leads you work on.'}
      actions={can('leads.create') && <Button asChild data-testid="new-enquiry"><Link to="/leads?new=1"><Plus /> New enquiry</Link></Button>}
    >
      <Loaded state={state}>
        {({ kpis: k, pipeline, months, followups, visits, approvals, now }) => (
          <div className="space-y-6">
            <Figures>
              <Figure label="Open leads" value={k.open_leads} note={`${k.hot_leads} hot, ${k.new_this_month} new this month`} />
              <Figure label="Pipeline value" value={shortRupees(k.pipeline_value)} note="All open leads" />
              <Figure label="Won this month" value={shortRupees(k.won_value_this_month)} note={plural(k.won_this_month, 'deal')} />
              <Figure label="Conversion" value={k.closed ? `${k.conversion_pct}%` : '–'} note={k.closed ? `Won, of ${plural(k.closed, 'closed deal')}` : 'No closed deals yet'} />
              <Figure label="Late follow-ups" value={k.overdue} tone={k.overdue ? 'bad' : undefined} note={`${k.due_today} more due today`} />
            </Figures>

            <div className="grid gap-6 lg:grid-cols-2">
              <Panel title="Pipeline" about="Open leads by stage. Press a stage to see them.">
                <Bars
                  rows={pipeline.map((p) => ({ key: p.stage, name: p.name, value: p.count, note: rupees(p.value) }))}
                  onPick={(row) => go(`/leads?stage=${row.key}`)}
                  empty="No open leads yet."
                />
              </Panel>
              <Panel title="Last 6 months" about="Enquiries that came in, and deals won.">
                <Months data={months} names={['Enquiries', 'Won']} />
              </Panel>
            </div>

            {approvals.length > 0 && (
              <Panel title="Waiting for your approval" flush>
                <ul className="divide-y divide-border">
                  {approvals.map((a) => (
                    <li key={a.id}>
                      <Link to={`/${PLACES[a.kind]}/${a.id}`} className={ROW}>
                        <span><b className="font-medium">{a.name} {a.number} v{a.version}</b> <span className="text-muted-foreground">for {a.lead.name}</span></span>
                        <span className="text-muted-foreground">{a.totals ? `${rupees(a.totals.total)}, ` : ''}{a.submitted_by_name}, {ago(a.updated_at)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              </Panel>
            )}

            <div className="grid gap-6 lg:grid-cols-2">
              <Panel title="Next follow-ups" flush actions={<Button asChild variant="outline" size="sm"><Link to="/follow-ups">See all</Link></Button>}>
                {followups.length ? (
                  <ul className="divide-y divide-border">
                    {followups.map((f) => (
                      <li key={f.followup_id}>
                        <Link to={`/leads/${f.lead_id}?tab=activity`} className={ROW}>
                          <span className="min-w-0"><b className="font-medium">{f.lead.name}</b> <span className="text-muted-foreground">{nameOf(FOLLOW_KINDS, f.kind)}, {f.person_name}</span></span>
                          {f.due_at < now ? <Pill tone="bad">Late: {when(f.due_at)}</Pill> : <span className="text-muted-foreground">{when(f.due_at)}</span>}
                        </Link>
                      </li>
                    ))}
                  </ul>
                ) : <Empty title="No follow-ups planned">Open a lead and plan the next call or meeting.</Empty>}
              </Panel>
              <Panel title="Next site visits" flush actions={<Button asChild variant="outline" size="sm"><Link to="/visits">See all</Link></Button>}>
                {visits.length ? (
                  <ul className="divide-y divide-border">
                    {visits.map((v) => (
                      <li key={v.visit_id}>
                        <Link to={`/visits/${v.visit_id}`} className={ROW}>
                          <span className="min-w-0"><b className="font-medium">{v.lead.name}</b> <span className="text-muted-foreground">{v.address || v.lead.location}, {v.person_name}</span></span>
                          <span className="text-muted-foreground">{when(v.scheduled_at)}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                ) : <Empty title="No site visits planned">Plan a visit from a qualified lead.</Empty>}
              </Panel>
            </div>
          </div>
        )}
      </Loaded>
    </Page>
  );
}
