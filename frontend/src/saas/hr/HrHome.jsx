import { Link } from 'react-router-dom';
import { ArrowRight, Check } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { dateText, minutesText, plural, todayIst, useLoad } from '../lib';
import { useSession } from '../session';
import { dayKind, Empty, Figure, Figures, Loaded, Page, Panel, Person, Pill } from '../ui';
import { LeaveRequests } from './Leave';

/** What a new company still has to do. Goes away when everything is done. */
function Setup({ setup }) {
  const steps = [
    { done: setup.rules_saved, to: '/hr/settings', title: 'Set your working hours and salary rules', text: 'Shifts, days off, leave, PF, ESI and professional tax.' },
    { done: setup.holidays, to: '/hr/settings?tab=holidays', title: 'Add your holidays', text: 'Nobody is marked absent on a holiday.' },
    { done: setup.employees > 0, to: '/hr/employees', title: 'Add your employees', text: 'One by one, or all together from a sheet.' },
    { done: setup.employees > 0 && setup.without_salary === 0, to: '/hr/employees', title: 'Type the salaries', text: setup.without_salary ? `${plural(setup.without_salary, 'employee')} without a salary.` : 'Needed before the first payslip.' },
    { done: setup.employees > 0 && setup.without_login === 0, to: '/hr/logins', title: 'Give logins', text: setup.without_login ? `${plural(setup.without_login, 'employee')} without a login.` : 'Employees check in, ask for leave and see payslips.' },
  ];
  const left = steps.filter((s) => !s.done);
  if (!left.length) return null;
  const next = left[0];
  return (
    <Panel title="Get started" about={`${steps.length - left.length} of ${steps.length} steps done.`} flush data-testid="setup-steps">
      <ol className="divide-y divide-border">
        {steps.map((step) => (
          <li key={step.title}>
            <Link to={step.to} className="flex items-center gap-4 px-5 py-3.5 transition-colors hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none">
              <span className={cn('flex h-6 w-6 shrink-0 items-center justify-center rounded-full border', step.done ? 'border-transparent bg-[#079455] text-white' : 'border-input')}>{step.done && <Check className="h-3.5 w-3.5" />}</span>
              <span className="min-w-0 flex-1">
                <span className={cn('block text-sm font-medium', step.done && 'text-muted-foreground')}>{step.title}</span>
                {!step.done && <span className="block text-sm text-muted-foreground">{step.text}</span>}
              </span>
              {step === next && <ArrowRight className="h-4 w-4 shrink-0 text-primary-strong" />}
            </Link>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

const LOOK_AT = ['yet_to_login', 'absent'];

function Today({ daily }) {
  const away = daily.employees.filter((e) => LOOK_AT.includes(e.status));
  const late = daily.employees.filter((e) => e.is_late);
  const rows = [...late, ...away.filter((e) => !late.includes(e))];
  return (
    <Panel title="Today" about="Late, absent or not checked in yet." actions={<Button variant="outline" size="sm" asChild><Link to="/hr/attendance">Open attendance</Link></Button>} flush>
      {rows.length === 0 ? <Empty title="Nothing to check">Everyone who should work today has checked in on time.</Empty> : (
        <ul className="divide-y divide-border">
          {rows.slice(0, 8).map((e) => (
            <li key={e.staff_id} className="flex items-center justify-between gap-3 px-5 py-3">
              <Person name={e.name} sub={e.department} />
              {e.is_late ? <Pill tone="wait">Late by {minutesText(e.late_minutes)}</Pill> : <Pill tone={dayKind(e.status).tone}>{e.status === 'yet_to_login' ? 'Not checked in' : 'Absent'}</Pill>}
            </li>
          ))}
          {rows.length > 8 && <li className="px-5 py-3 text-sm text-muted-foreground">And {rows.length - 8} more.</li>}
        </ul>
      )}
    </Panel>
  );
}

export default function HrHome() {
  const { user } = useSession();
  const figures = useLoad('/hr/dashboard');
  const rules = useLoad('/hr/rules');
  const daily = useLoad('/hr/attendance/daily');
  const leave = useLoad('/hr/leave/requests?status=pending');
  const today = todayIst();
  const holidays = (rules.data?.rules.holidays || []).filter((h) => h.date >= today).slice(0, 4);

  return (
    <Page title={`Hello ${user.name.split(' ')[0]}`} about={dateText(today)}>
      <div className="space-y-6">
        {rules.data && <Setup setup={rules.data.setup} />}
        <Loaded state={figures}>
          {(d) => (
            <Figures>
              <Figure label="Employees" value={d.total_staff} />
              <Figure label="Working today" value={d.today_present} note={d.today_late ? `${d.today_late} late` : undefined} />
              <Figure label="On leave" value={d.today_on_leave} />
              <Figure label="Not here" value={d.today_absent} tone={d.today_absent ? 'bad' : undefined} />
            </Figures>
          )}
        </Loaded>
        <div className="grid items-start gap-6 lg:grid-cols-5">
          <div className="space-y-6 lg:col-span-3">
            <Panel title="Leave waiting for an answer" flush>
              <Loaded state={leave}>
                {(list) => <LeaveRequests list={list} onChange={() => { leave.reload(); figures.reload(); daily.reload(); }} empty="No leave requests are waiting." />}
              </Loaded>
            </Panel>
          </div>
          <div className="space-y-6 lg:col-span-2">
            <Loaded state={daily}>{(d) => (d.employees.length ? <Today daily={d} /> : null)}</Loaded>
            {holidays.length > 0 && (
              <Panel title="Next holidays" flush>
                <ul className="divide-y divide-border">
                  {holidays.map((h) => <li key={h.date} className="flex justify-between gap-3 px-5 py-3 text-sm"><span>{h.name}</span><span className="whitespace-nowrap text-muted-foreground">{dateText(h.date)}</span></li>)}
                </ul>
              </Panel>
            )}
          </div>
        </div>
      </div>
    </Page>
  );
}
