import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Calculator, Download, FileText, Loader2, RotateCcw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { api, clockText, dateText, download, MONTHS, pad, plural, rupees, stampDate, todayIst, useAction, useLoad } from '../lib';
import { useSession } from '../session';
import { Confirm, Empty, Field, Figure, Figures, Loaded, Loading, Modal, MonthPicker, Notice, NumberBox, Page, Panel, Person, Pill, Table, Warnings } from '../ui';

const STATUS = { draft: ['wait', 'Not approved yet'], approved: ['info', 'Approved'], paid: ['good', 'Paid'], calculating: ['quiet', 'Calculating'] };
const FILES = [
  ['register', 'Salary sheet', 'Everybody, all amounts'],
  ['bank', 'Bank payment file', 'For paying all salaries at once'],
  ['pf', 'PF file (ECR)', 'To upload on the EPFO website'],
  ['esi', 'ESI file', 'To upload on the ESIC website'],
];

/** The salary month people most likely want: last month until the 25th. */
function startMonth() {
  const [year, month, day] = todayIst().split('-').map(Number);
  if (day >= 25) return [year, month];
  return month === 1 ? [year - 1, 12] : [year, month - 1];
}

export function SlipLines({ slip }) {
  const Row = ({ label, amount, strong }) => (
    <div className={`flex justify-between gap-4 py-1.5 text-sm ${strong ? 'border-t border-border font-semibold' : ''}`}><dt>{label}</dt><dd className="tabular-nums">{rupees(amount)}</dd></div>
  );
  return (
    <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
      <dl><p className="pb-1 text-xs font-medium text-muted-foreground">Earned</p>{slip.earnings.map((e) => <Row key={e.key} label={e.label} amount={e.amount} />)}<Row label="Total earned" amount={slip.gross_earnings} strong /></dl>
      <dl><p className="pb-1 text-xs font-medium text-muted-foreground">Taken off</p>{slip.deductions.length ? slip.deductions.map((d) => <Row key={d.key} label={d.label} amount={d.amount} />) : <p className="py-1.5 text-sm text-muted-foreground">Nothing</p>}<Row label="Total taken off" amount={slip.total_deductions} strong /></dl>
    </div>
  );
}

export function daysLine(days) {
  const parts = [];
  const add = (count, one, many) => count && parts.push(plural(count, one, many));
  add(days.present + days.wfh, 'day worked', 'days worked');
  add(days.half_day, 'half day');
  add(days.leave, 'paid leave day');
  add(days.unpaid_leave, 'unpaid leave day');
  add(days.absent, 'day absent', 'days absent');
  add(days.weekly_off + days.holiday, 'day off', 'days off');
  add(days.unmarked, 'day not marked', 'days not marked');
  return parts.join(', ');
}

function SlipDialog({ slip, draft, onClose, onSaved }) {
  const { canEdit } = useSession();
  const [form, setForm] = useState(slip.adjustments);
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = () => run(async () => {
    const { data } = await api.put(`/hr/runs/${slip.year}/${slip.month}/staff/${slip.staff_id}`, form);
    onSaved(data);
  }, 'Salary worked out again');
  const changed = JSON.stringify(form) !== JSON.stringify(slip.adjustments);

  return (
    <Modal
      wide
      open
      onClose={onClose}
      title={slip.staff_name}
      about={`${MONTHS[slip.month - 1]} ${slip.year}. Paid for ${slip.days.paid} of ${slip.days.total} days. ${daysLine(slip.days)}.`}
      footer={<Button variant="outline" asChild><Link to={`/payslip/${slip.staff_id}/${slip.year}/${slip.month}`}><FileText /> Open payslip</Link></Button>}
    >
      <div className="space-y-5">
        <Warnings tone="bad" items={slip.problems} />
        <Warnings items={slip.warnings} />
        <SlipLines slip={slip} />
        <div className="flex items-baseline justify-between rounded-xl bg-muted px-4 py-3"><span className="font-medium">To pay</span><span className="text-2xl font-semibold tabular-nums" data-testid="slip-net">{rupees(slip.net_pay)}</span></div>
        {(slip.employer.pf > 0 || slip.employer.esi > 0) && <p className="text-sm text-muted-foreground">Your company also pays PF {rupees(slip.employer.pf)} and ESI {rupees(slip.employer.esi)}. Total cost {rupees(slip.company_cost)}.</p>}
        {draft && canEdit && (
          <div className="rounded-xl border border-border p-4">
            <p className="text-sm font-medium">Only for this month</p>
            <div className="mt-3 grid gap-4 sm:grid-cols-2">
              <Field label="Incentive or bonus" htmlFor="incentive"><NumberBox id="incentive" prefix="₹" value={form.incentive} onChange={set('incentive')} data-testid="adjust-incentive" /></Field>
              <Field label="Money spent for the company" htmlFor="reimbursement"><NumberBox id="reimbursement" prefix="₹" value={form.reimbursement} onChange={set('reimbursement')} /></Field>
              <Field label="TDS this month" htmlFor="tds" hint="Empty: the amount on the employee record."><NumberBox id="tds" prefix="₹" value={form.tds} onChange={set('tds')} /></Field>
              <Field label="Other deduction" htmlFor="deduction"><NumberBox id="deduction" prefix="₹" value={form.other_deduction} onChange={set('other_deduction')} /></Field>
              <Field label="Note" htmlFor="note" className="sm:col-span-2"><Input id="note" value={form.note || ''} maxLength={300} onChange={(e) => set('note')(e.target.value)} /></Field>
            </div>
            <Button className="mt-4" onClick={save} disabled={busy || !changed} data-testid="adjust-save">{busy && <Loader2 className="animate-spin" />} Save and work out again</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}

function Files({ run, year, month }) {
  const [act, busy] = useAction();
  const [left, setLeft] = useState(null);
  const get = (kind) => act(async () => {
    const headers = await download(`/hr/runs/${year}/${month}/file/${kind}`);
    const names = (headers['x-left-out'] || '').split('|').filter(Boolean);
    setLeft(names.length ? { kind, names } : null);
  });
  const ready = ['approved', 'paid'].includes(run.status);
  return (
    <Panel title="Files" about={ready ? undefined : 'The bank, PF and ESI files open after you approve.'} flush>
      <ul className="divide-y divide-border">
        {FILES.map(([kind, name, text]) => (
          <li key={kind} className="flex items-center justify-between gap-3 px-5 py-3">
            <span><span className="block text-sm font-medium">{name}</span><span className="block text-xs text-muted-foreground">{text}</span></span>
            <Button variant="outline" size="sm" disabled={busy || (kind !== 'register' && !ready)} onClick={() => get(kind)} data-testid={`file-${kind}`}><Download /> Download</Button>
          </li>
        ))}
      </ul>
      {left && (
        <div className="border-t border-border px-5 py-4" data-testid="left-out">
          <p className="text-sm font-medium">Left out of this file, because bank or government numbers are missing ({FILES.find(([k]) => k === left.kind)[1]}):</p>
          <p className="mt-1 text-sm text-muted-foreground">{left.names.join(', ')}</p>
        </div>
      )}
    </Panel>
  );
}

function Government({ totals }) {
  const rows = [['PF, employees', totals.pf_employee], ['PF, company', totals.pf_employer], ['ESI, employees', totals.esi_employee], ['ESI, company', totals.esi_employer],
    ['Professional tax', totals.pt], ['TDS', totals.tds]].filter(([, amount]) => amount);
  if (!rows.length) return null;
  return (
    <Panel title="To pay to the government" flush>
      <dl className="divide-y divide-border text-sm">
        {rows.map(([name, amount]) => <div key={name} className="flex justify-between gap-4 px-5 py-2.5"><dt>{name}</dt><dd className="tabular-nums">{rupees(amount)}</dd></div>)}
        <div className="flex justify-between gap-4 px-5 py-2.5 font-semibold"><dt>Total</dt><dd className="tabular-nums">{rupees(rows.reduce((sum, [, amount]) => sum + amount, 0))}</dd></div>
      </dl>
    </Panel>
  );
}

function Month({ year, month, data, reload, onChanged }) {
  const { canEdit, isOwner } = useSession();
  const { run, slips } = data;
  const [open, setOpen] = useState(null);
  const [ask, setAsk] = useState(null); // 'approve' | 'paid' | 'reopen'
  const [checked, setChecked] = useState(false);
  const [paidOn, setPaidOn] = useState(todayIst());
  const [text, setText] = useState('');
  const [act, busy] = useAction();
  const name = `${MONTHS[month - 1]} ${year}`;

  useEffect(() => {
    if (run?.status !== 'calculating') return undefined;
    const timer = setInterval(reload, 3000);
    return () => clearInterval(timer);
  }, [run?.status, reload]);

  const finish = async () => { setAsk(null); setChecked(false); setText(''); await onChanged(); };
  const calculate = () => act(async () => { await api.post('/hr/runs', { year, month }); await finish(); }, 'Salary worked out');
  const approve = () => act(async () => { await api.post(`/hr/runs/${year}/${month}/approve`, { checked, calculated_at: run.calculated_at }); await finish(); }, 'Approved. Employees can see their payslips now.');
  const paid = () => act(async () => { await api.post(`/hr/runs/${year}/${month}/paid`, { paid_on: paidOn, note: text }); await finish(); }, 'Marked as paid');
  const reopen = () => act(async () => { await api.post(`/hr/runs/${year}/${month}/reopen`, { reason: text }); await finish(); }, 'Opened again');

  if (run?.status === 'calculating' && !slips.length) return <Panel><Loading text="Working out the salaries…" /></Panel>;
  if (!run || !run.totals) {
    return (
      <Panel>
        <Empty title={`No salary for ${name} yet`} action={canEdit && <Button onClick={calculate} disabled={busy} data-testid="calculate">{busy ? <Loader2 className="animate-spin" /> : <Calculator />} Work out the salaries</Button>}>
          Check the attendance of the month first. You can work it out again as often as you like until you approve.
        </Empty>
      </Panel>
    );
  }
  const draft = run.status === 'draft';
  const { totals } = run;
  const [tone, word] = STATUS[run.status] || ['quiet', run.status];
  const bad = slips.filter((s) => s.problems.length);
  const last = `${year}-${pad(month)}-${pad(new Date(Date.UTC(year, month, 0)).getUTCDate())}`;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Pill tone={tone} data-testid="run-status">{word}</Pill>
          {draft && `Worked out on ${stampDate(run.calculated_at)} at ${clockText(run.calculated_at)}.`}
          {run.status === 'approved' && `By ${run.approved_by_name} on ${stampDate(run.approved_at)}.`}
          {run.status === 'paid' && `Paid on ${dateText(run.paid_on)}.`}
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            {draft && <Button variant="outline" onClick={calculate} disabled={busy} data-testid="calculate">{busy ? <Loader2 className="animate-spin" /> : <Calculator />} Work out again</Button>}
            {draft && <Button onClick={() => setAsk('approve')} disabled={busy || bad.length > 0} data-testid="approve">Approve</Button>}
            {run.status === 'approved' && <Button onClick={() => setAsk('paid')} disabled={busy} data-testid="mark-paid">Mark as paid</Button>}
            {!draft && isOwner && <Button variant="outline" onClick={() => setAsk('reopen')} disabled={busy} data-testid="reopen"><RotateCcw /> Open again</Button>}
          </div>
        )}
      </div>

      {draft && run.counted_until < last && <Notice tone="wait">{name} is not over yet. Attendance is counted until {dateText(run.counted_until)}, and the rest counts as worked.</Notice>}
      {bad.length > 0 && <Notice tone="bad" title="Fix these before you can approve">{bad.slice(0, 6).map((s) => `${s.staff_name}: ${s.problems.join(' ')}`).join(' ')}{bad.length > 6 ? ` And ${bad.length - 6} more.` : ''}</Notice>}

      <Figures>
        <Figure label="To pay" value={rupees(totals.net)} note={plural(totals.employees, 'employee')} />
        <Figure label="Earned" value={rupees(totals.gross)} />
        <Figure label="Taken off" value={rupees(totals.deductions)} />
        <Figure label="Cost for the company" value={rupees(totals.company_cost)} note="With company PF and ESI" />
      </Figures>

      <Panel flush>
        <Table>
          <thead><tr><th>Employee</th><th className="text-right">Days paid</th><th className="text-right">Earned</th><th className="text-right">Taken off</th><th className="text-right">To pay</th><th>To check</th></tr></thead>
          <tbody>
            {slips.map((s) => (
              <tr key={s.staff_id} className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(s)} data-testid="slip-row">
                <td><button type="button" className="rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Person name={s.staff_name} sub={s.employee_code} /></button></td>
                <td className="whitespace-nowrap text-right tabular-nums">{s.days.paid} of {s.days.total}</td>
                <td className="text-right tabular-nums">{rupees(s.gross_earnings)}</td>
                <td className="text-right tabular-nums">{rupees(s.total_deductions)}</td>
                <td className="text-right font-semibold tabular-nums">{rupees(s.net_pay)}</td>
                <td>{s.problems.length > 0 ? <Pill tone="bad">Fix</Pill> : s.warnings.length > 0 ? <Pill tone="wait" title={s.warnings.join(' ')}>{plural(s.warnings.length, 'thing')} to check</Pill> : <span className="text-muted-foreground">–</span>}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Panel>

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Files run={run} year={year} month={month} />
        <Government totals={totals} />
      </div>

      {open && <SlipDialog key={open.staff_id + open.updated_at} slip={open} draft={draft} onClose={() => setOpen(null)} onSaved={({ slip }) => { setOpen(slip); reload(); }} />}

      <Confirm open={ask === 'approve'} onClose={() => setAsk(null)} title={`Approve the salary of ${name}?`} about="Employees see their payslip, loans go down, and attendance of this month can no longer change." yes="Approve" busy={busy} disabled={totals.with_warnings > 0 && !checked} onYes={approve}>
        <p className="text-sm">{plural(totals.employees, 'employee')}, <b>{rupees(totals.net)}</b> to pay.</p>
        {totals.with_warnings > 0 && (
          <label className="flex items-start gap-3 rounded-xl border border-border p-3 text-sm" htmlFor="checked">
            <Checkbox id="checked" checked={checked} onCheckedChange={(v) => setChecked(v === true)} className="mt-0.5" data-testid="approve-checked" />
            <span>{plural(totals.with_warnings, 'employee has', 'employees have')} something to check. I have looked at {totals.with_warnings === 1 ? 'it' : 'them'}.</span>
          </label>
        )}
      </Confirm>
      <Confirm open={ask === 'paid'} onClose={() => setAsk(null)} title="Salaries are paid?" about="Use this after the money has left the bank." yes="Mark as paid" busy={busy} disabled={!paidOn} onYes={paid}>
        <Field label="Paid on" htmlFor="paid-on"><Input id="paid-on" type="date" value={paidOn} onChange={(e) => setPaidOn(e.target.value)} /></Field>
        <Field label="Note" htmlFor="paid-note"><Input id="paid-note" value={text} maxLength={200} onChange={(e) => setText(e.target.value)} placeholder="For example the bank reference" /></Field>
      </Confirm>
      <Confirm open={ask === 'reopen'} onClose={() => setAsk(null)} title={`Open ${name} again?`} about="Employees cannot see these payslips until you approve again. Loan instalments of this month are put back." yes="Open again" danger busy={busy} disabled={text.trim().length < 3} onYes={reopen}>
        <Field label="Why?" htmlFor="reopen-why" required><Textarea id="reopen-why" rows={2} value={text} maxLength={300} onChange={(e) => setText(e.target.value)} /></Field>
      </Confirm>
    </div>
  );
}

export default function Salary() {
  const [params, setParams] = useSearchParams();
  const fromUrl = /^(\d{4})-(\d{2})$/.exec(params.get('month') || '');
  const [year, month] = fromUrl ? [Number(fromUrl[1]), Number(fromUrl[2])] : startMonth();
  const state = useLoad(`/hr/runs/${year}/${month}`);
  const runs = useLoad('/hr/runs');
  const go = (y, m) => setParams({ month: `${y}-${pad(m)}` });
  const others = (runs.data || []).filter((r) => r.totals && !(r.year === year && r.month === month));

  return (
    <Page title="Salary" about="Work out, check, approve, pay." actions={<MonthPicker year={year} month={month} onChange={go} />}>
      <Loaded state={state}>
        {(data) => <Month key={`${year}-${month}`} year={year} month={month} data={data} reload={state.reload} onChanged={() => Promise.all([state.reload(), runs.reload()])} />}
      </Loaded>
      {others.length > 0 && (
        <Panel title="Other months" flush className="mt-6">
          <Table>
            <thead><tr><th>Month</th><th>State</th><th className="text-right">Employees</th><th className="text-right">Paid out</th></tr></thead>
            <tbody>
              {others.slice(0, 24).map((r) => (
                <tr key={r.run_id} className="cursor-pointer hover:bg-muted/40" onClick={() => go(r.year, r.month)}>
                  <td><button type="button" className="rounded font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{MONTHS[r.month - 1]} {r.year}</button></td>
                  <td><Pill tone={STATUS[r.status]?.[0]}>{STATUS[r.status]?.[1]}</Pill></td>
                  <td className="text-right tabular-nums">{r.totals.employees}</td>
                  <td className="text-right tabular-nums">{rupees(r.totals.net)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Panel>
      )}
    </Page>
  );
}
