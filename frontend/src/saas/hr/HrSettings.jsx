import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Copy, Download, Loader2, Plus, Trash2, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import { api, dateText, download, MONTHS, rupees, todayIst, useAction, useLoad, WEEKDAYS } from '../lib';
import { useSession } from '../session';
import { Choice, Confirm, Empty, Field, Loaded, Modal, Notice, NumberBox, Page, Panel, Segments } from '../ui';

const TABS = [['time', 'Working time'], ['holidays', 'Holidays'], ['leave', 'Leave'], ['salary', 'Salary rules'], ['government', 'PF, ESI and tax'], ['lists', 'Departments'], ['machine', 'Fingerprint machine']];
const KEYS = ['departments', 'designations', 'shifts', 'default_shift_id', 'weekly_offs', 'saturday_off_weeks', 'holidays', 'leave_limits', 'require_gps', 'payroll', 'pf', 'esi', 'pt'];
const pick = (rules) => Object.fromEntries(KEYS.map((k) => [k, rules[k]]));
// A short id that never changes, also when the name does.
const newId = (name, used) => {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 30) || 'shift';
  let id = base;
  for (let n = 2; used.includes(id); n += 1) id = `${base}-${n}`;
  return id;
};

/** A switch with its meaning next to it, and more fields below when it is on. */
function Toggle({ id, title, about, on, onChange, children }) {
  return (
    <div className="rounded-xl border border-border">
      <label htmlFor={id} className="flex cursor-pointer items-start justify-between gap-4 px-4 py-3.5">
        <span><span className="block text-sm font-medium">{title}</span>{about && <span className="block max-w-[60ch] text-sm text-muted-foreground">{about}</span>}</span>
        <Switch id={id} checked={on} onCheckedChange={onChange} className="mt-0.5" />
      </label>
      {on && children && <div className="border-t border-border px-4 py-4">{children}</div>}
    </div>
  );
}

function DayButtons({ names, value, onChange, label }) {
  const toggle = (n) => onChange(value.includes(n) ? value.filter((v) => v !== n) : [...value, n].sort((a, b) => a - b));
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {names.map(([n, name]) => <Button key={n} type="button" size="sm" variant={value.includes(n) ? 'default' : 'outline'} aria-pressed={value.includes(n)} onClick={() => toggle(n)}>{name}</Button>)}
    </div>
  );
}

function TimeTab({ draft, set }) {
  const change = (index, key, value) => set('shifts', draft.shifts.map((s, i) => (i === index ? { ...s, [key]: value } : s)));
  const overnight = (s) => s.end <= s.start;
  const add = () => {
    const name = draft.shifts.length === 1 ? 'Night' : `Shift ${draft.shifts.length + 1}`;
    set('shifts', [...draft.shifts, { shift_id: newId(name, draft.shifts.map((s) => s.shift_id)), name, start: '21:00', end: '06:00', grace_minutes: 15, break_minutes: 60, min_half_day_hours: 0, min_full_day_hours: 0 }]);
  };
  return (
    <div className="space-y-6">
      <Panel title="Shifts" about="Most companies need only one. You can give a different shift to one employee on their own page." actions={<Button variant="outline" size="sm" onClick={add} data-testid="add-shift"><Plus /> Add shift</Button>} flush>
        <div className="divide-y divide-border">
          {draft.shifts.map((s, i) => (
            <div key={s.shift_id} className="space-y-4 px-5 py-5">
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Name" htmlFor={`shift-name-${i}`} className="min-w-[10rem] flex-1"><Input id={`shift-name-${i}`} value={s.name} maxLength={60} onChange={(e) => change(i, 'name', e.target.value)} /></Field>
                <Field label="Starts" htmlFor={`shift-start-${i}`}><Input id={`shift-start-${i}`} type="time" className="w-32" value={s.start} onChange={(e) => change(i, 'start', e.target.value)} /></Field>
                <Field label={overnight(s) ? 'Ends next day' : 'Ends'} htmlFor={`shift-end-${i}`}><Input id={`shift-end-${i}`} type="time" className="w-32" value={s.end} onChange={(e) => change(i, 'end', e.target.value)} /></Field>
                {draft.shifts.length > 1 && s.shift_id !== draft.default_shift_id && <Button variant="ghost" size="icon" aria-label={`Remove ${s.name}`} onClick={() => set('shifts', draft.shifts.filter((x) => x !== s))}><Trash2 /></Button>}
              </div>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <Field label="Late after (minutes)" hint="Minutes allowed after the start." htmlFor={`grace-${i}`}><NumberBox id={`grace-${i}`} value={s.grace_minutes} onChange={(v) => change(i, 'grace_minutes', v ?? 0)} /></Field>
                <Field label="Break (minutes)" hint="Not counted as work." htmlFor={`break-${i}`}><NumberBox id={`break-${i}`} value={s.break_minutes} onChange={(v) => change(i, 'break_minutes', v ?? 0)} /></Field>
                <Field label="Full day from (hours)" hint="0: hours do not matter." htmlFor={`full-${i}`}><NumberBox id={`full-${i}`} value={s.min_full_day_hours} onChange={(v) => change(i, 'min_full_day_hours', v ?? 0)} /></Field>
                <Field label="Half day from (hours)" hint="Less than this counts as absent." htmlFor={`half-${i}`}><NumberBox id={`half-${i}`} value={s.min_half_day_hours} onChange={(v) => change(i, 'min_half_day_hours', v ?? 0)} /></Field>
              </div>
            </div>
          ))}
        </div>
        {draft.shifts.length > 1 && (
          <div className="border-t border-border px-5 py-4"><Field label="Normal shift" hint="For everyone without their own shift." htmlFor="default-shift" className="max-w-xs"><Choice id="default-shift" value={draft.default_shift_id} onChange={(v) => set('default_shift_id', v)} options={draft.shifts.map((s) => [s.shift_id, s.name])} /></Field></div>
        )}
      </Panel>
      <Panel title="Days off every week" about="These days are paid and nobody has to check in.">
        <div className="space-y-5">
          <DayButtons label="Days off" names={WEEKDAYS.map((name, n) => [n, name])} value={draft.weekly_offs} onChange={(v) => set('weekly_offs', v)} />
          {!draft.weekly_offs.includes(5) && (
            <Field label="Only some Saturdays off" hint="For example the 2nd and 4th Saturday of each month.">
              <DayButtons label="Saturdays off" names={[[1, '1st'], [2, '2nd'], [3, '3rd'], [4, '4th'], [5, '5th']]} value={draft.saturday_off_weeks} onChange={(v) => set('saturday_off_weeks', v)} />
            </Field>
          )}
        </div>
      </Panel>
      <Toggle id="gps" title="Save the location at check-in" about="Employees must allow the location on their phone. You see the place on a map in Attendance." on={draft.require_gps} onChange={(v) => set('require_gps', v)} />
    </div>
  );
}

const NATIONAL = [['01-26', 'Republic Day'], ['05-01', 'May Day'], ['08-15', 'Independence Day'], ['10-02', 'Gandhi Jayanti']];

function HolidaysTab({ draft, set }) {
  const thisYear = Number(todayIst().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const [date, setDate] = useState('');
  const [name, setName] = useState('');
  const list = draft.holidays.filter((h) => h.date.startsWith(String(year)));
  const add = (items) => {
    const known = new Set(draft.holidays.map((h) => h.date));
    set('holidays', [...draft.holidays, ...items.filter((h) => !known.has(h.date))].sort((a, b) => a.date.localeCompare(b.date)));
  };
  const addOne = () => {
    if (!date || !name.trim()) return;
    if (draft.holidays.some((h) => h.date === date)) { toast.error('This date is already in the list'); return; }
    add([{ date, name: name.trim() }]);
    setYear(Number(date.slice(0, 4)));
    setDate('');
    setName('');
  };
  return (
    <Panel
      title="Holidays"
      about="Paid days when the company is closed."
      actions={<Choice value={year} onChange={(v) => setYear(Number(v))} options={[thisYear - 1, thisYear, thisYear + 1].map((y) => [y, y])} className="w-auto" aria-label="Year" />}
      flush
    >
      <div className="flex flex-wrap items-end gap-3 border-b border-border px-5 py-4">
        <Field label="Date" htmlFor="holiday-date"><Input id="holiday-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} className="w-40" /></Field>
        <Field label="Name" htmlFor="holiday-name" className="min-w-[12rem] flex-1"><Input id="holiday-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addOne(); } }} placeholder="For example Diwali" /></Field>
        <Button variant="outline" onClick={addOne} disabled={!date || !name.trim()} data-testid="add-holiday"><Plus /> Add</Button>
      </div>
      {list.length === 0
        ? <Empty title={`No holidays in ${year}`} action={<Button variant="outline" onClick={() => add(NATIONAL.map(([d, n]) => ({ date: `${year}-${d}`, name: n })))} data-testid="national-holidays">Add the fixed national days</Button>}>Start with the days that have the same date every year, then add your own festivals.</Empty>
        : <ul className="divide-y divide-border">{list.map((h) => <li key={h.date} className="flex items-center gap-4 px-5 py-2.5 text-sm"><span className="w-28 shrink-0 text-muted-foreground">{dateText(h.date)}</span><span className="flex-1 font-medium">{h.name}</span><Button variant="ghost" size="icon" aria-label={`Remove ${h.name}`} onClick={() => set('holidays', draft.holidays.filter((x) => x !== h))}><X /></Button></li>)}</ul>}
    </Panel>
  );
}

function LeaveTab({ draft, set }) {
  const [adding, setAdding] = useState(null);
  const change = (code, key, value) => set('leave_limits', { ...draft.leave_limits, [code]: { ...draft.leave_limits[code], [key]: value } });
  const remove = (code) => set('leave_limits', Object.fromEntries(Object.entries(draft.leave_limits).filter(([c]) => c !== code)));
  const code = (adding?.code || '').toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 10);
  const codeOk = /^[A-Z][A-Z0-9]*$/.test(code) && !draft.leave_limits[code];
  return (
    <Panel title="Kinds of leave" about="The leave year is January to December. Someone who joins during the year gets a part of it." actions={<Button variant="outline" size="sm" onClick={() => setAdding({ code: '', name: '' })}><Plus /> Add kind</Button>} flush>
      <div className="divide-y divide-border">
        {Object.entries(draft.leave_limits).map(([key, info]) => (
          <div key={key} className="grid items-end gap-4 px-5 py-4 sm:grid-cols-[1fr_7rem_7rem_auto]">
            <Field label={`Name (${key})`} htmlFor={`leave-${key}`}><Input id={`leave-${key}`} value={info.name} maxLength={40} onChange={(e) => change(key, 'name', e.target.value)} /></Field>
            <Field label="Days a year" htmlFor={`limit-${key}`}><NumberBox id={`limit-${key}`} value={info.annual_limit} placeholder="No limit" onChange={(v) => change(key, 'annual_limit', v)} /></Field>
            <Field label="Days to keep" htmlFor={`carry-${key}`}><NumberBox id={`carry-${key}`} value={info.carry_forward ? info.max_carry : 0} disabled={info.annual_limit == null} onChange={(v) => set('leave_limits', { ...draft.leave_limits, [key]: { ...info, max_carry: v ?? 0, carry_forward: (v ?? 0) > 0 } })} /></Field>
            <div className="flex items-center gap-3 pb-1.5">
              <label className="flex items-center gap-2 text-sm" htmlFor={`paid-${key}`}><Switch id={`paid-${key}`} checked={info.paid} disabled={key === 'WFH'} onCheckedChange={(v) => change(key, 'paid', v)} /> Paid</label>
              <Button variant="ghost" size="icon" aria-label={`Remove ${info.name}`} onClick={() => remove(key)} disabled={Object.keys(draft.leave_limits).length === 1}><Trash2 /></Button>
            </div>
          </div>
        ))}
      </div>
      <p className="border-t border-border px-5 py-3 text-sm text-muted-foreground">Days to keep: how many unused days move to the next year.</p>
      <Confirm open={!!adding} onClose={() => setAdding(null)} title="New kind of leave" yes="Add" disabled={!codeOk || !adding?.name.trim()} onYes={() => { set('leave_limits', { ...draft.leave_limits, [code]: { name: adding.name.trim(), annual_limit: 6, carry_forward: false, max_carry: 0, paid: true } }); setAdding(null); }}>
        <Field label="Name" htmlFor="new-leave-name"><Input id="new-leave-name" value={adding?.name || ''} maxLength={40} onChange={(e) => setAdding({ ...adding, name: e.target.value })} placeholder="For example Maternity leave" /></Field>
        <Field label="Short code" htmlFor="new-leave-code" hint="Up to 10 letters, for example ML."><Input id="new-leave-code" value={code} onChange={(e) => setAdding({ ...adding, code: e.target.value })} /></Field>
      </Confirm>
    </Panel>
  );
}

function SalaryTab({ draft, set }) {
  const p = draft.payroll;
  const change = (key, value) => set('payroll', { ...p, [key]: value });
  return (
    <Panel title="Salary rules">
      <div className="space-y-5">
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="One day of salary is" htmlFor="basis"><Choice id="basis" value={p.days_basis} onChange={(v) => change('days_basis', v)} options={[['calendar', 'Monthly salary ÷ all days of the month'], ['working', 'Monthly salary ÷ working days only']]} /></Field>
          <Field label="A day without any attendance" htmlFor="unmarked" hint="You always get a warning before you approve."><Choice id="unmarked" value={p.unmarked_days} onChange={(v) => change('unmarked_days', v)} options={[['unpaid', 'Is not paid'], ['paid', 'Is paid']]} /></Field>
        </div>
        <Toggle id="overtime" title="Pay overtime" about="Extra minutes after the shift, and work on days off. Needs check-in and check-out times." on={p.overtime.enabled} onChange={(v) => change('overtime', { ...p.overtime, enabled: v })}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Times the normal hour" htmlFor="ot-rate" hint="2 means double pay."><NumberBox id="ot-rate" value={p.overtime.rate} onChange={(v) => change('overtime', { ...p.overtime, rate: v })} /></Field>
            <Field label="Starts after (minutes)" htmlFor="ot-min"><NumberBox id="ot-min" value={p.overtime.min_minutes} onChange={(v) => change('overtime', { ...p.overtime, min_minutes: v ?? 0 })} /></Field>
          </div>
        </Toggle>
        <Toggle id="late" title="Cut half a day for coming late often" on={p.late_rule.enabled} onChange={(v) => change('late_rule', { ...p.late_rule, enabled: v })}>
          <Field label="Late days for half a day's cut" htmlFor="late-days" className="max-w-xs" hint={`With ${p.late_rule.days || 3}, the ${p.late_rule.days || 3}rd late day costs half a day.`.replace(/(1)rd/g, '$1st').replace(/(2)rd/g, '$1nd').replace(/([04-9])rd/g, '$1th')}><NumberBox id="late-days" value={p.late_rule.days} onChange={(v) => change('late_rule', { ...p.late_rule, days: v })} /></Field>
        </Toggle>
      </div>
    </Panel>
  );
}

function GovernmentTab({ draft, set, statutory }) {
  const { pf, esi, pt } = draft;
  const today = todayIst();
  const limit = [...statutory.pf.ceilings].reverse().find((c) => c.from <= today) || statutory.pf.ceilings[0];
  const state = statutory.pt[pt.state];
  return (
    <div className="space-y-6">
      <Notice tone="wait" title="Please ask your accountant once">These are the numbers we use today. Your accountant should look at the first payslips before you pay.</Notice>
      <Toggle id="pf" title="PF (provident fund)" about={`${statutory.pf.employee_percent}% from the employee and ${statutory.pf.employer_percent}% from the company. Today's limit is ${rupees(limit.amount)} a month.`} on={pf.enabled} onChange={(v) => set('pf', { ...pf, enabled: v })}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="PF code of your company" htmlFor="pf-code"><Input id="pf-code" value={pf.establishment_code} maxLength={40} onChange={(e) => set('pf', { ...pf, establishment_code: e.target.value })} /></Field>
          <Field label="PF is counted on" htmlFor="pf-limit"><Choice id="pf-limit" value={pf.limit_to_ceiling ? 'limit' : 'full'} onChange={(v) => set('pf', { ...pf, limit_to_ceiling: v === 'limit' })} options={[['limit', `Wages up to the limit (${rupees(limit.amount)})`], ['full', 'Full wages, no limit']]} /></Field>
          <Field label="What counts as wages" htmlFor="pf-base" className="sm:col-span-2" hint="Ask your accountant which one your company uses."><Choice id="pf-base" value={pf.wage_base} onChange={(v) => set('pf', { ...pf, wage_base: v })} options={[['basic_da', 'Basic and DA'], ['labour_code', 'Basic and DA, but at least half of the salary'], ['gross_less_hra', 'Full salary without HRA']]} /></Field>
        </div>
      </Toggle>
      <Toggle id="esi" title="ESI (state insurance)" about={`${statutory.esi.employee_percent}% from the employee and ${statutory.esi.employer_percent}% from the company, for salaries up to ${rupees(statutory.esi.ceiling)} a month.`} on={esi.enabled} onChange={(v) => set('esi', { ...esi, enabled: v })}>
        <Field label="ESI code of your company" htmlFor="esi-code" className="max-w-sm"><Input id="esi-code" value={esi.establishment_code} maxLength={40} onChange={(e) => set('esi', { ...esi, establishment_code: e.target.value })} /></Field>
      </Toggle>
      <Toggle id="pt" title="Professional tax" about="Taken two times a year, worked out from the salary of the half-year." on={pt.enabled} onChange={(v) => set('pt', { ...pt, enabled: v })}>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="State" htmlFor="pt-state"><Choice id="pt-state" value={pt.state} onChange={(v) => set('pt', { ...pt, state: v })} options={Object.entries(statutory.pt).map(([key, s]) => [key, s.name])} /></Field>
          <Field label="For April to September, take in" htmlFor="pt-first"><Choice id="pt-first" value={pt.deduct_months.find((m) => m >= 4 && m <= 9)} onChange={(v) => set('pt', { ...pt, deduct_months: [Number(v), pt.deduct_months.find((m) => m < 4 || m > 9)] })} options={[4, 5, 6, 7, 8, 9].map((m) => [m, MONTHS[m - 1]])} /></Field>
          <Field label="For October to March, take in" htmlFor="pt-second"><Choice id="pt-second" value={pt.deduct_months.find((m) => m < 4 || m > 9)} onChange={(v) => set('pt', { ...pt, deduct_months: [pt.deduct_months.find((m) => m >= 4 && m <= 9), Number(v)] })} options={[10, 11, 12, 1, 2, 3].map((m) => [m, MONTHS[m - 1]])} /></Field>
        </div>
        {state && (
          <table className="mt-4 w-full max-w-sm text-sm">
            <thead><tr className="text-left text-xs text-muted-foreground"><th className="py-1 font-medium">Salary in six months</th><th className="py-1 text-right font-medium">Tax</th></tr></thead>
            <tbody>{state.slabs.map((s, i) => <tr key={s.upto ?? 'top'} className="border-t border-border"><td className="py-1.5">{s.upto ? `Up to ${rupees(s.upto)}` : `More than ${rupees(state.slabs[i - 1]?.upto || 0)}`}</td><td className="py-1.5 text-right tabular-nums">{s.amount ? rupees(s.amount) : 'None'}</td></tr>)}</tbody>
          </table>
        )}
      </Toggle>
    </div>
  );
}

function NameList({ title, about, values, onChange }) {
  const [text, setText] = useState('');
  const add = () => {
    const name = text.trim();
    if (!name) return;
    if (values.some((v) => v.toLowerCase() === name.toLowerCase())) toast.error('This name is already in the list');
    else onChange([...values, name]);
    setText('');
  };
  return (
    <Panel title={title} about={about}>
      <ul className="flex flex-wrap gap-2">
        {values.map((v) => (
          <li key={v} className="flex items-center gap-1 rounded-full border border-border bg-muted/50 py-1 pl-3 pr-1 text-sm">{v}
            <button type="button" aria-label={`Remove ${v}`} disabled={values.length === 1} onClick={() => onChange(values.filter((x) => x !== v))} className="rounded-full p-1 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"><X className="h-3.5 w-3.5" /></button>
          </li>
        ))}
      </ul>
      <div className="mt-4 flex max-w-sm gap-2">
        <Input value={text} maxLength={60} aria-label={`New name for ${title}`} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }} />
        <Button variant="outline" onClick={add} disabled={!text.trim()}><Plus /> Add</Button>
      </div>
    </Panel>
  );
}

function MachineTab() {
  const { isOwner, canEdit } = useSession();
  const [run, busy] = useAction();
  const [key, setKey] = useState(null);
  const [ask, setAsk] = useState(null);
  const copy = async () => { try { await navigator.clipboard.writeText(key); toast.success('Copied'); } catch { toast.error('Could not copy. Please select the key.'); } };
  return (
    <Panel title="Connect an eSSL fingerprint machine" about="A small program on your office computer reads the machine's software (eTimeTrackLite) and sends check-in times here every few minutes.">
      <ol className="space-y-6 text-sm">
        <li><p className="font-medium">1. Use the same employee codes</p><p className="text-muted-foreground">The employee code here and in the machine must be the same. You can change it on the employee&apos;s page.</p></li>
        <li>
          <p className="font-medium">2. Make a secret key</p>
          <p className="text-muted-foreground">Only the owner can do this. A new key stops the old one.</p>
          {isOwner
            ? <div className="mt-2 flex flex-wrap gap-2"><Button variant="outline" disabled={busy || !canEdit} onClick={() => setAsk('new')} data-testid="make-key">Make a key</Button><Button variant="ghost" disabled={busy || !canEdit} onClick={() => setAsk('stop')}>Stop the key</Button></div>
            : <p className="mt-2">Please ask the owner.</p>}
        </li>
        <li>
          <p className="font-medium">3. Put the program on the office computer</p>
          <p className="text-muted-foreground">Open it with Notepad, put your key and the database name of eTimeTrackLite at the top, and start it. The steps are written inside the file.</p>
          <Button variant="outline" className="mt-2" disabled={busy} onClick={() => run(() => download('/hr/attendance/sync-script'))} data-testid="sync-script"><Download /> Download the program</Button>
        </li>
      </ol>
      <Confirm open={ask === 'new'} onClose={() => setAsk(null)} title="Make a new key?" about="If a program is using the old key, it stops until you put the new one in." yes="Make key" busy={busy} onYes={() => run(async () => { setKey((await api.post('/hr/attendance/generate-sync-key')).data.sync_key); setAsk(null); })} />
      <Confirm open={ask === 'stop'} onClose={() => setAsk(null)} title="Stop the key?" about="The fingerprint program cannot send times any more." yes="Stop" danger busy={busy} onYes={() => run(async () => { await api.delete('/hr/attendance/revoke-sync-key'); setAsk(null); }, 'The key is stopped')} />
      <Modal open={!!key} onClose={() => setKey(null)} title="Your secret key" about="Copy it now. It is shown only once." footer={<><Button variant="outline" onClick={copy}><Copy /> Copy</Button><Button onClick={() => setKey(null)}>Done</Button></>}>
        <p className="break-all rounded-xl bg-muted p-4 text-sm font-medium" data-testid="sync-key">{key}</p>
      </Modal>
    </Panel>
  );
}

function Editor({ data, onSaved }) {
  const { canEdit } = useSession();
  const [params, setParams] = useSearchParams();
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab') : 'time';
  const saved = useMemo(() => pick(data.rules), [data.rules]);
  const [draft, setDraft] = useState(saved);
  const [run, busy] = useAction();
  useEffect(() => setDraft(saved), [saved]);
  const set = (key, value) => setDraft((d) => ({ ...d, [key]: value }));
  const changed = JSON.stringify(draft) !== JSON.stringify(saved);
  const first = !data.rules.rules_saved;

  useEffect(() => {
    if (!changed) return undefined;
    const ask = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', ask);
    return () => window.removeEventListener('beforeunload', ask);
  }, [changed]);

  const save = () => run(async () => { onSaved((await api.put('/hr/rules', draft)).data); }, 'HR settings saved');
  const props = { draft, set };
  return (
    <div className="space-y-6">
      <Segments items={TABS} value={tab} onChange={(key) => setParams({ tab: key }, { replace: true })} />
      <fieldset disabled={!canEdit} className={cn('min-w-0', !canEdit && 'opacity-80')}>
        {tab === 'time' && <TimeTab {...props} />}
        {tab === 'holidays' && <HolidaysTab {...props} />}
        {tab === 'leave' && <LeaveTab {...props} />}
        {tab === 'salary' && <SalaryTab {...props} />}
        {tab === 'government' && <GovernmentTab {...props} statutory={data.statutory} />}
        {tab === 'lists' && (
          <div className="space-y-6">
            <NameList title="Departments" values={draft.departments} onChange={(v) => set('departments', v)} />
            <NameList title="Designations" about="Job titles." values={draft.designations} onChange={(v) => set('designations', v)} />
          </div>
        )}
        {tab === 'machine' && <MachineTab />}
      </fieldset>
      {canEdit && (changed || first) && tab !== 'machine' && (
        <div className="sticky bottom-4 z-10 flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3 shadow-lg" data-testid="save-bar">
          <span className="text-sm text-muted-foreground">{changed ? 'You have changes that are not saved' : 'Look through the tabs, then save once to confirm your rules'}</span>
          <span className="flex gap-2">
            {changed && <Button variant="ghost" onClick={() => setDraft(saved)}>Undo</Button>}
            <Button onClick={save} disabled={busy} data-testid="save-rules">{busy && <Loader2 className="animate-spin" />} Save</Button>
          </span>
        </div>
      )}
    </div>
  );
}

export default function HrSettings() {
  const state = useLoad('/hr/rules');
  return (
    <Page title="HR settings" about="Your company's own rules. Approved salaries never change when you change something here.">
      <Loaded state={state}>{(data) => <Editor data={data} onSaved={state.setData} />}</Loaded>
    </Page>
  );
}
