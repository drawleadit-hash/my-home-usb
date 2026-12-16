import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Coffee, Download, Loader2, LogIn, LogOut, MapPin, Play } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { getPosition } from '@/components/AttendanceClock';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import {
  api, clockText, dateText, daysText, download, minutesText, MONTHS, pad, rupees, showError, stampDate, todayIst, useAction, useLoad, WEEKDAYS, weekdayOf,
} from '../lib';
import { useSession } from '../session';
import {
  Choice, Confirm, dayKind, Empty, Field, Figure, Figures, LEAVE_TONES, leaveDates, Loaded, MonthPicker, Notice, Page, Panel, Pill, Segments, Table,
} from '../ui';
import { LeaveRequests } from './Leave';

const TABS = [['today', 'Today'], ['attendance', 'Attendance'], ['leave', 'Leave'], ['payslips', 'Payslips'], ['details', 'My details']];

// ==================== Check in ====================

function Clock({ requireGps }) {
  const { canEdit } = useSession();
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState('');
  const [asking, setAsking] = useState(false);
  const [now, setNow] = useState(Date.now());

  const load = useCallback(async () => {
    try { setStatus((await api.get('/hr/my-status')).data); } catch (error) { showError(error); }
  }, []);
  useEffect(() => {
    load();
    const tick = setInterval(() => setNow(Date.now()), 15000);
    window.addEventListener('focus', load);
    return () => { clearInterval(tick); window.removeEventListener('focus', load); };
  }, [load]);

  const punch = async (action, words) => {
    setBusy(action);
    setAsking(false);
    try {
      const place = requireGps ? await getPosition() : {};
      const { data } = await api.post(`/hr/${action}`, place);
      setStatus(data.attendance);
      setNow(Date.now());
      toast.success(data.is_late && action === 'check-in' ? `${words}. Late by ${minutesText(data.late_minutes)}.` : words);
    } catch (error) {
      showError(error);
      load();
    } finally {
      setBusy('');
    }
  };

  if (!status) return <Panel><div className="flex h-40 items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div></Panel>;
  const end = status.checked_out ? Date.parse(status.check_out_time) : now;
  const breaks = (status.breaks || []).reduce((sum, b) => sum + Math.max(0, (b.end ? Date.parse(b.end) : end) - Date.parse(b.start)), 0) / 60000;
  const worked = status.check_in_time ? (end - Date.parse(status.check_in_time)) / 60000 - breaks : 0;
  const onBreak = status.on_break && (now - Date.parse(status.current_break_start)) / 60000;
  const icon = (action, Icon) => (busy === action ? <Loader2 className="animate-spin" /> : <Icon />);
  const big = 'h-14 w-full rounded-xl text-base [&_svg]:size-5';

  return (
    <Panel data-testid="clock">
      <div className="mx-auto max-w-md space-y-5 text-center">
        <div aria-live="polite">
          <p className="text-sm text-muted-foreground">{!status.checked_in ? 'You have not checked in yet' : status.checked_out ? 'Done for today' : status.on_break ? `On a break for ${minutesText(onBreak)}` : 'Working'}</p>
          <p className="mt-1 text-5xl font-semibold tracking-tight tabular-nums">{status.checked_in ? minutesText(worked) : clockText(now)}</p>
          {status.checked_in && (
            <p className="mt-2 text-sm text-muted-foreground">
              In at {clockText(status.check_in_time)}{status.checked_out && `, out at ${clockText(status.check_out_time)}`}{breaks >= 1 && `, breaks ${minutesText(breaks)}`}
              {status.is_late && <Pill tone="wait" className="ml-2">Late by {minutesText(status.late_minutes)}</Pill>}
            </p>
          )}
        </div>
        {canEdit && !status.checked_in && (
          <Button className={cn(big, 'bg-[#079455] shadow-none hover:bg-[#067647] hover:shadow-none')} disabled={!!busy} onClick={() => punch('check-in', 'Checked in')} data-testid="check-in">
            {icon('check-in', LogIn)} {busy && requireGps ? 'Finding your place…' : 'Check in'}
          </Button>
        )}
        {canEdit && status.checked_in && !status.checked_out && (
          <div className="grid grid-cols-2 gap-3">
            {status.on_break
              ? <Button className={big} disabled={!!busy} onClick={() => punch('break-end', 'Welcome back')} data-testid="break-end">{icon('break-end', Play)} End break</Button>
              : <Button variant="outline" className={big} disabled={!!busy} onClick={() => punch('break-start', 'Break started')} data-testid="break-start">{icon('break-start', Coffee)} Break</Button>}
            <Button variant={status.on_break ? 'outline' : 'default'} className={big} disabled={!!busy} onClick={() => setAsking(true)} data-testid="check-out">{icon('check-out', LogOut)} Check out</Button>
          </div>
        )}
        {requireGps && canEdit && !status.checked_out && <p className="flex items-center justify-center gap-1.5 text-xs text-muted-foreground"><MapPin className="h-3.5 w-3.5" /> Your company saves your location each time you press a button here.</p>}
      </div>
      <Confirm open={asking} onClose={() => setAsking(false)} title="Check out for today?" about={`You worked ${minutesText(worked)}.${status.on_break ? ' Your break ends now too.' : ''}`} yes="Check out" onYes={() => punch('check-out', 'Checked out')} />
    </Panel>
  );
}

function TodayTab({ me }) {
  const today = me.today;
  const next = me.holidays.filter((h) => h.date >= today).slice(0, 3);
  const balance = Object.entries(me.leave_balance).filter(([, b]) => b.annual_limit != null && b.paid);
  return (
    <div className="space-y-6">
      <Clock requireGps={me.require_gps} />
      <div className="grid items-start gap-6 md:grid-cols-2">
        <Panel title="Your leave" actions={<Button variant="outline" size="sm" asChild><Link to="/me/leave">Ask for leave</Link></Button>} flush>
          <dl className="divide-y divide-border text-sm">{balance.map(([code, b]) => <div key={code} className="flex justify-between px-5 py-3"><dt>{b.name}</dt><dd className="font-medium">{daysText(b.available)} left</dd></div>)}</dl>
        </Panel>
        <Panel title="Your work" flush>
          <dl className="divide-y divide-border text-sm">
            <div className="flex justify-between gap-4 px-5 py-3"><dt className="text-muted-foreground">Shift</dt><dd className="text-right font-medium">{me.shift.name}, {me.shift.start} to {me.shift.end}</dd></div>
            <div className="flex justify-between gap-4 px-5 py-3"><dt className="text-muted-foreground">Days off</dt><dd className="text-right font-medium">{me.weekly_offs.map((d) => WEEKDAYS[d]).join(', ') || 'None'}</dd></div>
            {me.manager && <div className="flex justify-between gap-4 px-5 py-3"><dt className="text-muted-foreground">Manager</dt><dd className="text-right font-medium">{me.manager}</dd></div>}
            {next.map((h) => <div key={h.date} className="flex justify-between gap-4 px-5 py-3"><dt className="text-muted-foreground">{h.name}</dt><dd className="text-right font-medium">{dateText(h.date)}</dd></div>)}
          </dl>
        </Panel>
      </div>
      {me.is_manager && <Team me={me} />}
    </div>
  );
}

function Team({ me }) {
  const names = Object.fromEntries(me.leave_types.map((t) => [t.code, t.name]));
  const state = useLoad('/hr/team/leave');
  return (
    <Panel title="Leave of your team" flush>
      <Loaded state={state}>{(list) => <LeaveRequests list={[...list.filter((l) => l.status === 'pending'), ...list.filter((l) => l.status !== 'pending').slice(0, 5)]} names={names} onChange={state.reload} empty="No requests from your team" />}</Loaded>
    </Panel>
  );
}

// ==================== Attendance ====================

function AttendanceTab() {
  const [[year, month], setMonth] = useState(() => todayIst().split('-').slice(0, 2).map(Number));
  const state = useLoad(`/hr/me/attendance?year=${year}&month=${month}`);
  return (
    <div className="space-y-4">
      <MonthPicker year={year} month={month} onChange={(y, m) => setMonth([y, m])} />
      <Loaded state={state}>
        {({ days, summary }) => {
          const rows = days.filter((d) => !['upcoming', 'not_employed'].includes(d.kind)).reverse();
          return (
            <>
              <Figures>
                <Figure label="Days worked" value={summary.present} />
                <Figure label="Leave" value={summary.leaves} />
                <Figure label="Absent" value={summary.absent} tone={summary.absent ? 'bad' : undefined} />
                <Figure label="Late" value={summary.late_count} note={summary.total_late_minutes ? minutesText(summary.total_late_minutes) : undefined} />
              </Figures>
              {summary.unmarked > 0 && <Notice tone="wait">{daysText(summary.unmarked)} without attendance. Ask HR if you worked then.</Notice>}
              <Panel flush>
                {rows.length === 0 ? <Empty title="Nothing in this month yet" /> : (
                  <ul className="divide-y divide-border">
                    {rows.map((d) => {
                      const kind = dayKind(d.kind);
                      return (
                        <li key={d.date} className="flex items-center gap-4 px-5 py-3 text-sm">
                          <span className="w-12 shrink-0 text-center leading-tight"><span className="block text-lg font-semibold tabular-nums">{Number(d.date.slice(8))}</span><span className="block text-xs text-muted-foreground">{WEEKDAYS[weekdayOf(d.date)].slice(0, 3)}</span></span>
                          <span className="min-w-0 flex-1">
                            {d.check_in ? <span className="tabular-nums">{clockText(d.check_in)}{d.check_out ? ` to ${clockText(d.check_out)}` : ', no check-out'}</span> : <span className="text-muted-foreground">{d.holiday || ''}</span>}
                            {d.work_hours > 0 && <span className="block text-xs text-muted-foreground">{minutesText(d.work_hours * 60)} worked</span>}
                          </span>
                          <span className="flex flex-wrap justify-end gap-1">{d.is_late && <Pill tone="wait">Late</Pill>}<Pill tone={kind.tone || 'quiet'}>{kind.name}</Pill></span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Panel>
            </>
          );
        }}
      </Loaded>
    </div>
  );
}

// ==================== Leave ====================

function LeaveTab({ me, reloadMe }) {
  const { canEdit } = useSession();
  const requests = useLoad('/hr/leave/my-requests');
  const names = Object.fromEntries(me.leave_types.map((t) => [t.code, t.name]));
  const [form, setForm] = useState({ leave_type: me.leave_types[0]?.code || '', start_date: '', end_date: '', is_half_day: false, reason: '' });
  const [removing, setRemoving] = useState(null);
  const [run, busy] = useAction();
  const chosen = me.leave_balance[form.leave_type];
  const reload = () => Promise.all([requests.reload(), reloadMe()]);

  const send = (e) => {
    e.preventDefault();
    run(async () => {
      await api.post('/hr/leave/apply', { ...form, end_date: form.is_half_day ? form.start_date : form.end_date || form.start_date });
      setForm((f) => ({ ...f, start_date: '', end_date: '', is_half_day: false, reason: '' }));
      await reload();
    }, 'Request sent');
  };

  return (
    <div className="grid items-start gap-6 lg:grid-cols-5">
      {me.is_manager && <div className="lg:col-span-5"><Team me={me} /></div>}
      {canEdit && (
        <Panel title="Ask for leave" className="lg:col-span-2">
          <form onSubmit={send} className="space-y-4">
            <Field label="Kind of leave" htmlFor="kind" hint={chosen && (chosen.available == null ? 'Not paid.' : `You have ${daysText(chosen.available)} left.`)}>
              <Choice id="kind" value={form.leave_type} onChange={(v) => setForm({ ...form, leave_type: v })} options={me.leave_types.map((t) => [t.code, t.name])} data-testid="leave-kind" />
            </Field>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
              <Field label={form.is_half_day ? 'Date' : 'From'} htmlFor="from"><Input id="from" type="date" required value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} data-testid="leave-from" /></Field>
              {!form.is_half_day && <Field label="To" htmlFor="to"><Input id="to" type="date" min={form.start_date || undefined} value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} data-testid="leave-to" /></Field>}
            </div>
            <label className="flex items-center gap-2 text-sm" htmlFor="half"><Checkbox id="half" checked={form.is_half_day} onCheckedChange={(v) => setForm({ ...form, is_half_day: v === true })} /> Only half a day</label>
            <Field label="Reason" htmlFor="why"><Textarea id="why" rows={2} maxLength={500} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></Field>
            <Button type="submit" className="w-full" disabled={busy || !form.start_date} data-testid="leave-send">{busy && <Loader2 className="animate-spin" />} Send request</Button>
          </form>
        </Panel>
      )}
      <Panel title="Your requests" flush className={canEdit ? 'lg:col-span-3' : 'lg:col-span-5'}>
        <Loaded state={requests}>
          {(list) => (list.length === 0 ? <Empty title="No requests yet" /> : (
            <ul className="divide-y divide-border">
              {list.map((l) => (
                <li key={l.leave_id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-sm" data-testid="my-leave-row">
                  <div className="min-w-0"><p className="font-medium">{names[l.leave_type] || l.leave_type}, {l.is_half_day ? 'half day' : daysText(l.days)}</p><p className="text-muted-foreground">{leaveDates(l, dateText)}</p>{l.remarks && <p className="text-muted-foreground">Answer: {l.remarks}</p>}</div>
                  <div className="flex items-center gap-2">
                    {l.status === 'pending' && canEdit && <Button size="sm" variant="ghost" onClick={() => setRemoving(l)}>Take back</Button>}
                    <Pill tone={LEAVE_TONES[l.status]}>{{ pending: 'Waiting', approved: 'Approved', rejected: 'Not approved', cancelled: 'Cancelled' }[l.status]}</Pill>
                  </div>
                </li>
              ))}
            </ul>
          ))}
        </Loaded>
      </Panel>
      <Confirm open={!!removing} onClose={() => setRemoving(null)} title="Take back this request?" yes="Take back" busy={busy} onYes={() => run(async () => { await api.post(`/hr/leave/${removing.leave_id}/cancel`); setRemoving(null); await reload(); }, 'Request taken back')} />
    </div>
  );
}

// ==================== Payslips and details ====================

function PayslipsTab({ me }) {
  const state = useLoad('/hr/me/payslips');
  return (
    <Panel flush>
      <Loaded state={state}>
        {(list) => (list.length === 0 ? <Empty title="No payslips yet">They show up here when HR approves the salary.</Empty> : (
          <Table>
            <thead><tr><th>Month</th><th className="!hidden text-right sm:!table-cell">Earned</th><th className="!hidden text-right sm:!table-cell">Taken off</th><th className="text-right">Paid to you</th><th><span className="sr-only">Open</span></th></tr></thead>
            <tbody>
              {list.map((p) => (
                <tr key={`${p.year}-${p.month}`} data-testid="my-payslip-row">
                  <td className="whitespace-nowrap font-medium">{MONTHS[p.month - 1]} {p.year}</td>
                  <td className="!hidden text-right tabular-nums sm:!table-cell">{rupees(p.gross_earnings)}</td>
                  <td className="!hidden text-right tabular-nums sm:!table-cell">{rupees(p.total_deductions)}</td>
                  <td className="text-right font-semibold tabular-nums">{rupees(p.net_pay)}</td>
                  <td className="text-right"><Button variant="outline" size="sm" asChild><Link to={`/payslip/${me.staff.staff_id}/${p.year}/${pad(p.month)}`}>Open</Link></Button></td>
                </tr>
              ))}
            </tbody>
          </Table>
        ))}
      </Loaded>
    </Panel>
  );
}

function DetailsTab({ me }) {
  const docs = useLoad('/hr/me/documents');
  const s = me.staff;
  const rows = [['Employee code', s.employee_code], ['Department', s.department], ['Designation', s.designation], ['Joined', dateText(s.date_of_joining)], ['Work place', s.work_location],
    ['Email', s.email], ['Phone', s.phone], ['Date of birth', dateText(s.date_of_birth)], ['Blood group', s.blood_group], ['Address', s.current_address],
    ['Emergency contact', [s.emergency_contact_name, s.emergency_contact_phone].filter(Boolean).join(', ')], ['PF number (UAN)', s.uan_number], ['ESI number', s.esi_number],
    ['Loan still to pay back', me.loan_balance ? rupees(me.loan_balance) : '']].filter(([, v]) => v);
  return (
    <div className="space-y-6">
      <Panel title="My details" about="Ask HR if something here is wrong." flush>
        <dl className="divide-y divide-border text-sm">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-6 px-5 py-2.5"><dt className="text-muted-foreground">{k}</dt><dd className="text-right font-medium">{v}</dd></div>)}</dl>
      </Panel>
      <Panel title="My documents" flush>
        <Loaded state={docs}>
          {(list) => (list.length === 0 ? <Empty title="No documents">HR can add your offer letter and other papers here.</Empty> : (
            <ul className="divide-y divide-border">
              {list.map((d) => (
                <li key={d.file_id} className="flex items-center justify-between gap-3 px-5 py-3 text-sm">
                  <span className="min-w-0"><span className="block truncate font-medium">{d.original_filename}</span><span className="text-xs text-muted-foreground">{stampDate(d.created_at)}</span></span>
                  <Button variant="outline" size="sm" onClick={() => download(`/hr/documents/${d.file_id}?download=true`).catch(showError)}><Download /> Download</Button>
                </li>
              ))}
            </ul>
          ))}
        </Loaded>
      </Panel>
    </div>
  );
}

export default function MySpace() {
  const { tab = 'today' } = useParams();
  const navigate = useNavigate();
  const { isHr, user } = useSession();
  const state = useLoad('/hr/me');
  const title = tab === 'today' ? `Hello ${user.name.split(' ')[0]}` : TABS.find(([key]) => key === tab)?.[1] || 'My space';
  return (
    <Page title={title} about={tab === 'today' ? `${WEEKDAYS[weekdayOf(todayIst())]}, ${dateText(todayIst())}` : undefined} className="max-w-4xl">
      <Loaded state={state}>
        {(me) => {
          if (!me.staff) return <Panel><Empty title="Your login has no employee record yet">{isHr ? 'Open Logins, choose your own login and link it to your employee record.' : 'Ask HR to link your login to your employee record.'}</Empty></Panel>;
          return (
            <div className="space-y-6">
              {isHr && <Segments className="w-fit max-w-full" items={TABS} value={tab} onChange={(key) => navigate(key === 'today' ? '/me' : `/me/${key}`)} />}
              {tab === 'attendance' ? <AttendanceTab /> : tab === 'leave' ? <LeaveTab me={me} reloadMe={state.reload} /> : tab === 'payslips' ? <PayslipsTab me={me} /> : tab === 'details' ? <DetailsTab me={me} /> : <TodayTab me={me} />}
            </div>
          );
        }}
      </Loaded>
    </Page>
  );
}
