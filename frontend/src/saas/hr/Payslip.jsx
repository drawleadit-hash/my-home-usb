import { useEffect } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Printer } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useBranding } from '@/hooks/useBranding';
import { dateText, MONTHS, rupees, rupeesInWords, useLoad } from '../lib';
import { Loaded } from '../ui';

// Always black on white, also when the app is in dark colours, because it is printed.
const CELL = 'border border-[#D6D3D1] px-3 py-1.5';

function Lines({ title, lines, total, totalLabel, height }) {
  return (
    <table className="w-full border-collapse text-sm">
      <thead><tr className="bg-[#F5F5F4]"><th className={`${CELL} text-left font-semibold`}>{title}</th><th className={`${CELL} w-32 text-right font-semibold`}>Amount</th></tr></thead>
      <tbody>
        {Array.from({ length: height }, (_, i) => lines[i]).map((line, i) => (
          <tr key={line?.key || i}><td className={CELL}>{line?.label || ' '}</td><td className={`${CELL} text-right tabular-nums`}>{line ? rupees(line.amount) : ''}</td></tr>
        ))}
        <tr className="font-semibold"><td className={CELL}>{totalLabel}</td><td className={`${CELL} text-right tabular-nums`}>{rupees(total)}</td></tr>
      </tbody>
    </table>
  );
}

function Slip({ payroll: p, staff, company }) {
  const branding = useBranding();
  const title = `${MONTHS[p.month - 1]} ${p.year}`;
  useEffect(() => {
    // The browser offers this as the file name for "Save as PDF".
    const before = document.title;
    document.title = `Payslip ${title} ${p.staff_name}`;
    return () => { document.title = before; };
  }, [title, p.staff_name]);

  const hide = (text) => (text ? `${'X'.repeat(Math.max(0, text.length - 4))}${text.slice(-4)}` : '');
  const facts = [
    ['Employee code', p.employee_code], ['Department', p.department], ['Designation', p.designation], ['Joining date', dateText(p.date_of_joining)],
    ['PAN', p.pan_number], ['PF number (UAN)', p.uan_number], ['ESI number', p.esi_number], ['Bank account', hide(p.account_number)],
    ['Days in month', p.days.total], ['Days paid', p.days.paid], ['Days not paid', p.lop_days || 0], ['Work place', staff.work_location],
  ].filter(([, v]) => v !== null && v !== undefined && v !== '');
  const height = Math.max(p.earnings.length, p.deductions.length, 1);

  return (
    <article className="mx-auto max-w-3xl rounded-2xl border border-border bg-white p-6 text-[#171310] shadow-sm print:max-w-none print:rounded-none print:border-0 print:p-0 print:shadow-none sm:p-10" data-testid="payslip">
      <header className="flex items-start justify-between gap-6 border-b-2 border-[#171310] pb-5">
        <div className="min-w-0">
          <h1 className="text-xl font-bold">{company.name}</h1>
          {company.address && <p className="mt-1 max-w-sm whitespace-pre-line text-sm text-[#57534E]">{company.address}</p>}
        </div>
        {branding.logo_url && <img src={branding.logo_url} alt="" className="max-h-16 max-w-[180px] object-contain" />}
      </header>
      <div className="flex flex-wrap items-baseline justify-between gap-2 py-5">
        <h2 className="text-lg font-semibold">{p.staff_name}</h2>
        <p className="text-sm">Payslip for <b>{title}</b></p>
      </div>
      <dl className="grid gap-x-10 gap-y-1.5 text-sm sm:grid-cols-2 print:grid-cols-2">
        {facts.map(([label, value]) => <div key={label} className="flex justify-between gap-4"><dt className="text-[#57534E]">{label}</dt><dd className="text-right font-medium">{value}</dd></div>)}
      </dl>
      <div className="mt-6 grid gap-4 sm:grid-cols-2 sm:gap-0 print:grid-cols-2 print:gap-0">
        <Lines title="Earnings" lines={p.earnings} total={p.gross_earnings} totalLabel="Total earnings" height={height} />
        <Lines title="Deductions" lines={p.deductions} total={p.total_deductions} totalLabel="Total deductions" height={height} />
      </div>
      <div className="mt-6 rounded-lg bg-[#F5F5F4] px-5 py-4 [print-color-adjust:exact]">
        <div className="flex items-baseline justify-between gap-4"><span className="font-semibold">Net pay</span><span className="text-2xl font-bold tabular-nums">{rupees(p.net_pay)}</span></div>
        <p className="mt-1 text-sm text-[#57534E]">{rupeesInWords(p.net_pay)}</p>
      </div>
      <footer className="mt-6 space-y-1 text-xs text-[#57534E]">
        {p.status === 'draft' && <p className="font-semibold text-[#B42318]">This salary is not approved yet. The amounts can still change.</p>}
        {p.adjustments?.note && <p>Note: {p.adjustments.note}</p>}
        {(p.employer.pf > 0 || p.employer.esi > 0) && <p>The company also paid PF {rupees(p.employer.pf)} and ESI {rupees(p.employer.esi)} for this month.</p>}
        <p>Made by computer. No signature is needed.</p>
      </footer>
    </article>
  );
}

export default function Payslip() {
  const { staffId, year, month } = useParams();
  const navigate = useNavigate();
  const state = useLoad(`/hr/payslip/${encodeURIComponent(staffId)}?year=${Number(year)}&month=${Number(month)}`);
  return (
    <div className="px-4 py-6 print:p-0 sm:px-6">
      <div className="mx-auto mb-4 flex max-w-3xl justify-between gap-2 print:hidden">
        <Button variant="ghost" onClick={() => navigate(-1)}><ArrowLeft /> Back</Button>
        <Button onClick={() => window.print()} disabled={!state.data} data-testid="print"><Printer /> Print or save as PDF</Button>
      </div>
      <Loaded state={state}>{(data) => <Slip {...data} />}</Loaded>
    </div>
  );
}
