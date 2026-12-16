import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight, Loader2, MapPin, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { cn } from '@/lib/utils';
import { api, clockText, clockValue, dateText, MONTHS, minutesText, pad, plural, todayIst, useAction, useLoad, WEEKDAYS, weekdayOf } from '../lib';
import { useSession } from '../session';
import {
  Choice, DAY_KINDS, dayKind, Empty, Field, Figure, Figures, Loaded, Modal, MonthPicker, Page, Panel, Person, Pill, Segments, Table, toneClass, Warnings,
} from '../ui';

/** HR sets one day: either the times, or a status. */
function DayDialog({ day, leaveTypes, onClose, onDone }) {
  const { canEdit } = useSession();
  const [checkIn, setCheckIn] = useState(clockValue(day.check_in));
  const [checkOut, setCheckOut] = useState(clockValue(day.check_out));
  const [status, setStatus] = useState('');
  const [run, busy] = useAction();
  const kind = dayKind(day.status);

  const done = async () => { await onDone(); onClose(); };
  const saveTimes = () => run(async () => {
    await api.post('/hr/attendance/times', { staff_id: day.staff_id, date: day.date, check_in: checkIn, check_out: checkOut });
    await done();
  }, 'Times saved');
  const saveStatus = () => run(async () => {
    await api.post('/hr/attendance/mark', { staff_id: day.staff_id, date: day.date, status });
    await done();
  }, 'Saved');

  const options = [['P', 'Present'], ['A', 'Absent'], ['Halfday', 'Half day'], ['WFH', 'Work from home'],
    ...leaveTypes.filter(([code]) => code !== 'WFH'), ['CLEAR', 'Empty this day']];
  return (
    <Modal open onClose={onClose} title={day.name} about={`${WEEKDAYS[weekdayOf(day.date)]}, ${dateText(day.date)}`}>
      <div className="space-y-5">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Pill tone={kind.tone || 'quiet'}>{kind.name}</Pill>
          {day.holiday && <span>{day.holiday}</span>}
          {day.check_in && <span className="text-muted-foreground">{clockText(day.check_in)} to {clockText(day.check_out) || 'no check-out'}</span>}
          {day.is_late && <Pill tone="wait">Late by {minutesText(day.late_minutes)}</Pill>}
        </div>
        {canEdit && day.date <= todayIst() && (
          <div className="rounded-xl border border-border p-4">
            <p className="text-sm font-medium">Correct the times</p>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <Field label="In" htmlFor="in-time"><Input id="in-time" type="time" value={checkIn} onChange={(e) => setCheckIn(e.target.value)} className="w-32" /></Field>
              <Field label="Out" htmlFor="out-time"><Input id="out-time" type="time" value={checkOut} onChange={(e) => setCheckOut(e.target.value)} className="w-32" /></Field>
              <Button onClick={saveTimes} disabled={busy || !checkIn} data-testid="save-times">Save times</Button>
            </div>
          </div>
        )}
        {canEdit && (
          <div className="rounded-xl border border-border p-4">
            <p className="text-sm font-medium">Or set the day without times</p>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <Choice value={status} onChange={setStatus} options={options} empty="Choose" className="w-48" aria-label="Status" data-testid="day-status" />
              <Button variant="outline" onClick={saveStatus} disabled={busy || !status} data-testid="save-status">Save</Button>
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}

function UploadSheet({ open, onClose, onDone }) {
  const picker = useRef(null);
  const [result, setResult] = useState(null);
  const [run, busy] = useAction();
  const close = () => { setResult(null); onClose(); };
  const send = (file) => file && run(async () => {
    const form = new FormData();
    form.append('file', file);
    setResult((await api.post('/hr/attendance/csv-upload', form)).data);
    await onDone();
  });
  return (
    <Modal open={open} onClose={close} title="Attendance from a sheet" about="Use the CSV file from your fingerprint software. It needs these columns: EmployeeCode, Date, InTime, OutTime, Status.">
      <input ref={picker} type="file" accept=".csv,text/csv" className="hidden" data-testid="attendance-file" onChange={(e) => { send(e.target.files?.[0]); e.target.value = ''; }} />
      {result && (
        <div className="space-y-2 text-sm">
          <p>{plural(result.synced, 'day')} saved from {plural(result.total, 'row')}.</p>
          <div className="max-h-56 overflow-y-auto"><Warnings tone="bad" items={result.errors} /></div>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => picker.current.click()} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Choose CSV file</Button>
        <Link to="/hr/settings?tab=machine" className="text-sm text-primary-strong hover:underline">Or connect the machine, so this happens by itself</Link>
      </div>
    </Modal>
  );
}

const DAILY_WORDS = { yet_to_login: 'Not checked in' };
const mapLink = (p) => `https://www.google.com/maps?q=${p.latitude},${p.longitude}`;

function OneDay({ onPick, version }) {
  const [date, setDate] = useState(todayIst());
  const state = useLoad(`/hr/attendance/daily?date=${date}`, version);
  const move = (by) => setDate(new Date(Date.parse(`${date}T00:00:00Z`) + by * 86400000).toISOString().slice(0, 10));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="icon" onClick={() => move(-1)} aria-label="Day before"><ChevronLeft /></Button>
        <Input type="date" value={date} max={todayIst()} onChange={(e) => e.target.value && setDate(e.target.value)} className="w-40" aria-label="Date" />
        <Button variant="outline" size="icon" onClick={() => move(1)} disabled={date >= todayIst()} aria-label="Day after"><ChevronRight /></Button>
        <span className="text-sm text-muted-foreground">{WEEKDAYS[weekdayOf(date)]}</span>
      </div>
      <Loaded state={state}>
        {({ summary, employees }) => (
          <>
            <Figures>
              <Figure label="Present" value={summary.present} note={summary.wfh ? `${summary.wfh} from home` : undefined} />
              <Figure label="Late" value={summary.late} />
              <Figure label="On leave" value={summary.on_leave} />
              <Figure label="Not checked in" value={summary.yet_to_login + summary.absent} tone={summary.yet_to_login + summary.absent ? 'bad' : undefined} />
            </Figures>
            <Panel flush>
              {employees.length === 0 ? <Empty title="No employees on this day" /> : (
                <Table>
                  <thead><tr><th>Employee</th><th>Status</th><th>In</th><th>Out</th><th className="text-right">Hours</th></tr></thead>
                  <tbody>
                    {employees.map((e) => {
                      const kind = dayKind(e.status);
                      return (
                        <tr key={e.staff_id} className="cursor-pointer hover:bg-muted/40" data-testid="daily-row" onClick={() => onPick({ staff_id: e.staff_id, name: e.name, date, status: e.status, check_in: e.check_in_raw, check_out: e.check_out_raw, is_late: e.is_late, late_minutes: e.late_minutes })}>
                          <td><button type="button" className="rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Person name={e.name} sub={e.department} /></button></td>
                          <td className="space-x-1 whitespace-nowrap">
                            <Pill tone={kind.tone || 'quiet'}>{DAILY_WORDS[e.status] || kind.name}</Pill>
                            {e.is_late && <Pill tone="wait">Late {minutesText(e.late_minutes)}</Pill>}
                            {e.live === 'on_break' && <Pill>On a break</Pill>}
                          </td>
                          {[['check_in', 'check_in_location'], ['check_out', 'check_out_location']].map(([time, place]) => (
                            <td key={time} className="whitespace-nowrap tabular-nums">
                              {e[time] || '–'}
                              {e[place]?.latitude != null && <a href={mapLink(e[place])} target="_blank" rel="noreferrer" onClick={(ev) => ev.stopPropagation()} className="ml-1.5 inline-block align-[-2px] text-muted-foreground hover:text-primary" aria-label="Show the place on a map"><MapPin className="h-3.5 w-3.5" /></a>}
                            </td>
                          ))}
                          <td className="text-right tabular-nums">{e.work_hours || '–'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
              )}
            </Panel>
          </>
        )}
      </Loaded>
    </div>
  );
}

function OneMonth({ onPick, version }) {
  const [[year, month], setMonth] = useState(() => todayIst().split('-').slice(0, 2).map(Number));
  const state = useLoad(`/hr/attendance/monthly?year=${year}&month=${month}`, version);
  const today = todayIst();
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <MonthPicker year={year} month={month} onChange={(y, m) => setMonth([y, m])} />
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="What the letters mean">
          {Object.entries(DAY_KINDS).filter(([, k]) => k.short).map(([key, k]) => (
            <li key={key} className="flex items-center gap-1.5"><span className={cn('flex h-5 w-5 items-center justify-center rounded border text-[10px] font-semibold', toneClass(k.tone))}>{k.short}</span>{k.name}</li>
          ))}
        </ul>
      </div>
      <Panel flush>
        <Loaded state={state}>
          {(data) => (data.staff.length === 0 ? <Empty title={`No employees in ${MONTHS[month - 1]} ${year}`} /> : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm" data-testid="month-table">
                <thead>
                  <tr className="border-b border-border text-xs text-muted-foreground">
                    <th className="sticky left-0 z-10 min-w-[11rem] bg-card px-4 py-2 text-left font-medium">Employee</th>
                    {Array.from({ length: data.days_in_month }, (_, i) => {
                      const date = `${year}-${pad(month)}-${pad(i + 1)}`;
                      return <th key={date} className={cn('px-0.5 py-1 text-center font-medium', date === today && 'text-primary-strong')}><span className="block text-[10px]">{WEEKDAYS[weekdayOf(date)][0]}</span>{i + 1}</th>;
                    })}
                    <th className="whitespace-nowrap px-3 py-2 text-right font-medium">Days worked</th>
                    <th className="whitespace-nowrap px-3 py-2 text-right font-medium">Late</th>
                    <th className="whitespace-nowrap px-4 py-2 text-right font-medium">Not marked</th>
                  </tr>
                </thead>
                <tbody>
                  {data.staff.map((s) => (
                    <tr key={s.staff_id} className="border-b border-border last:border-0">
                      <td className="sticky left-0 z-10 bg-card px-4 py-2"><span className="block max-w-[11rem] truncate font-medium">{s.name}</span><span className="block text-xs text-muted-foreground">{s.employee_code}</span></td>
                      {Object.values(s.days).map((d) => {
                        const kind = DAY_KINDS[d.kind] || dayKind(d.status);
                        const open = d.kind !== 'not_employed';
                        const words = `${s.name}, ${dateText(d.date)}: ${kind.name}${d.is_late ? ', late' : ''}`;
                        return (
                          <td key={d.date} className="px-0.5 py-1 text-center">
                            <button
                              type="button"
                              disabled={!open}
                              title={words}
                              aria-label={words}
                              onClick={() => onPick({ ...d, staff_id: s.staff_id, name: s.name, status: d.kind })}
                              className={cn('relative flex h-7 w-7 items-center justify-center rounded border text-[11px] font-semibold transition-transform enabled:hover:scale-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', toneClass(kind.tone))}
                            >
                              {kind.short}
                              {d.is_late && <span className="absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full bg-amber-500" />}
                            </button>
                          </td>
                        );
                      })}
                      <td className="px-3 text-right font-medium tabular-nums">{s.summary.present}</td>
                      <td className="px-3 text-right tabular-nums">{s.summary.late_count || '–'}</td>
                      <td className={cn('px-4 text-right tabular-nums', s.summary.unmarked && 'font-medium text-[#B54708] dark:text-[#FEC84B]')}>{s.summary.unmarked || '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </Loaded>
      </Panel>
    </div>
  );
}

export default function Attendance() {
  const { canEdit } = useSession();
  const [view, setView] = useState('day');
  const [picked, setPicked] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [version, setVersion] = useState(0);
  const rules = useLoad('/hr/rules');
  const leaveTypes = Object.entries(rules.data?.rules.leave_limits || {}).map(([code, info]) => [code, info.name]);
  const again = () => setVersion((v) => v + 1);
  return (
    <Page
      title="Attendance"
      about="Click a person or a day to correct it."
      actions={canEdit && <Button variant="outline" onClick={() => setUploading(true)}><Upload /> From a sheet</Button>}
    >
      <div className="space-y-4">
        <Segments className="w-fit" items={[['day', 'One day'], ['month', 'Whole month']]} value={view} onChange={setView} />
        {view === 'day' ? <OneDay onPick={setPicked} version={version} /> : <OneMonth onPick={setPicked} version={version} />}
      </div>
      {picked && <DayDialog key={`${picked.staff_id}${picked.date}`} day={picked} leaveTypes={leaveTypes} onClose={() => setPicked(null)} onDone={again} />}
      <UploadSheet open={uploading} onClose={() => setUploading(false)} onDone={again} />
    </Page>
  );
}
