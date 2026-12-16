import { useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Download, Loader2, Plus, Search, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { api, dateText, plural, readCsv, rupees, saveFile, todayIst, useAction, useLoad } from '../lib';
import { useSession } from '../session';
import { Choice, Empty, Loaded, Modal, Page, Panel, Person, Pill, Segments, Table, Warnings } from '../ui';

// Column titles people really use -> our field names.
const COLUMNS = {
  name: 'name', employee_name: 'name', full_name: 'name',
  employee_code: 'employee_code', code: 'employee_code', emp_code: 'employee_code', employee_id: 'employee_code', emp_id: 'employee_code',
  email: 'email', email_id: 'email', phone: 'phone', mobile: 'phone', mobile_number: 'phone', phone_number: 'phone',
  department: 'department', designation: 'designation', job_title: 'designation', work_location: 'work_location',
  date_of_joining: 'date_of_joining', joining_date: 'date_of_joining', doj: 'date_of_joining',
  date_of_birth: 'date_of_birth', dob: 'date_of_birth', birth_date: 'date_of_birth', gender: 'gender',
  basic: 'basic_salary', basic_salary: 'basic_salary', da: 'da', dearness_allowance: 'da', hra: 'hra', house_rent_allowance: 'hra',
  ta: 'ta', travel_allowance: 'ta', other_allowances: 'other_allowances', tds: 'tds', other_deductions: 'other_deductions',
  loan_balance: 'loan_balance', loan_instalment: 'loan_instalment',
  aadhaar: 'aadhar_number', aadhar: 'aadhar_number', aadhaar_number: 'aadhar_number', aadhar_number: 'aadhar_number',
  pan: 'pan_number', pan_number: 'pan_number', uan: 'uan_number', uan_number: 'uan_number', pf_number: 'uan_number',
  esi: 'esi_number', esi_number: 'esi_number', pf_applicable: 'pf_applicable', esi_applicable: 'esi_applicable',
  bank: 'bank_name', bank_name: 'bank_name', account_number: 'account_number', account_no: 'account_number', bank_account: 'account_number',
  ifsc: 'ifsc_code', ifsc_code: 'ifsc_code', payment_method: 'payment_method',
  current_address: 'current_address', address: 'current_address', permanent_address: 'permanent_address',
  father_name: 'father_name', blood_group: 'blood_group',
};
const SAMPLE = [
  ['Name', 'Employee code', 'Email', 'Phone', 'Department', 'Designation', 'Date of joining', 'Date of birth', 'Gender', 'Basic', 'DA', 'HRA', 'Travel allowance',
    'Other allowances', 'Aadhaar number', 'PAN', 'UAN', 'ESI number', 'Bank name', 'Account number', 'IFSC'],
  ['Example Person', 'EMP0001', 'person@example.com', '9000000000', 'Accounts', 'Accountant', '01-04-2026', '15-08-1995', 'Female', '15000', '0', '7500', '1500', '1000', '', '', '', '', '', '', ''],
];

function ImportDialog({ open, onClose, onDone }) {
  const picker = useRef(null);
  const [sheet, setSheet] = useState(null);
  const [result, setResult] = useState(null);
  const [run, busy] = useAction();
  const close = () => { setSheet(null); setResult(null); onClose(); };

  const read = (file) => {
    if (!file) return;
    setResult(null);
    const reader = new FileReader();
    reader.onload = () => {
      const [titles = [], ...rows] = readCsv(String(reader.result));
      const fields = titles.map((t) => COLUMNS[t.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')]);
      setSheet({
        name: file.name,
        unknown: titles.filter((t, i) => t.trim() && !fields[i]),
        hasName: fields.includes('name'),
        rows: rows.map((row) => Object.fromEntries(fields.map((f, i) => [f, (row[i] || '').trim()]).filter(([f, v]) => f && v))),
      });
    };
    reader.readAsText(file);
  };
  const send = () => run(async () => {
    const { data } = await api.post('/hr/staff/bulk-import', { employees: sheet.rows });
    setResult(data);
    setSheet(null);
    onDone();
  });

  return (
    <Modal
      open={open}
      onClose={close}
      title="Add employees from a sheet"
      about="Save your Excel sheet as CSV and choose it here. An employee with the same code or email is updated, not added twice."
      footer={result
        ? <Button onClick={close}>Done</Button>
        : <Button onClick={send} disabled={busy || !sheet?.rows.length || !sheet.hasName} data-testid="import-send">{busy && <Loader2 className="animate-spin" />} {sheet?.rows.length ? `Add ${plural(sheet.rows.length, 'employee')}` : 'Add'}</Button>}
    >
      <input ref={picker} type="file" accept=".csv,text/csv" className="hidden" data-testid="import-file" onChange={(e) => { read(e.target.files?.[0]); e.target.value = ''; }} />
      {result ? (
        <div className="space-y-3 text-sm" data-testid="import-result">
          <p>{plural(result.imported, 'employee')} added, {result.updated} updated{result.errors.length ? `, ${plural(result.errors.length, 'row')} not used` : ''}.</p>
          <div className="max-h-56 overflow-y-auto"><Warnings tone="bad" items={result.errors} /></div>
        </div>
      ) : (
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => picker.current.click()}><Upload /> Choose CSV file</Button>
            <Button variant="ghost" onClick={() => saveFile(`﻿${SAMPLE.map((r) => r.join(',')).join('\r\n')}`, 'employees-sample.csv')}><Download /> Sample sheet</Button>
          </div>
          {sheet && (
            <>
              <p><b>{sheet.name}</b>: {plural(sheet.rows.length, 'employee')} found.</p>
              {!sheet.hasName && <Warnings tone="bad" items={['There is no "Name" column. The first row must have the column titles.']} />}
              {sheet.unknown.length > 0 && <Warnings items={[`These columns are not used: ${sheet.unknown.join(', ')}`]} />}
            </>
          )}
        </div>
      )}
    </Modal>
  );
}

export default function Employees() {
  const navigate = useNavigate();
  const { canEdit } = useSession();
  const state = useLoad('/hr/staff');
  const [view, setView] = useState('active');
  const [search, setSearch] = useState('');
  const [department, setDepartment] = useState('');
  const [importing, setImporting] = useState(false);

  const people = useMemo(() => state.data || [], [state.data]);
  const departments = useMemo(() => [...new Set(people.map((p) => p.department).filter(Boolean))].sort(), [people]);
  const active = people.filter((p) => p.status === 'active');
  const left = people.filter((p) => p.status !== 'active');
  const words = search.trim().toLowerCase();
  const shown = (view === 'active' ? active : left).filter((p) => (!department || p.department === department)
    && (!words || [p.name, p.employee_code, p.email, p.phone, p.designation].some((v) => String(v || '').toLowerCase().includes(words))));

  const exportList = () => {
    const safe = (v) => `"${String(v ?? '').replace(/"/g, '""').replace(/^([=+\-@])/, "'$1")}"`;
    const rows = [['Code', 'Name', 'Department', 'Designation', 'Email', 'Phone', 'Joined', 'Left', 'Monthly salary'],
      ...shown.map((p) => [p.employee_code, p.name, p.department, p.designation, p.email, p.phone, p.date_of_joining, p.last_working_day, p.gross_salary])];
    saveFile(`﻿${rows.map((r) => r.map(safe).join(',')).join('\r\n')}`, `employees-${todayIst()}.csv`);
  };

  const buttons = canEdit && (
    <>
      <Button variant="outline" onClick={() => setImporting(true)} data-testid="import-open"><Upload /> From a sheet</Button>
      <Button asChild><Link to="/hr/employees/new" data-testid="add-employee"><Plus /> Add employee</Link></Button>
    </>
  );

  return (
    <Page title="Employees" about="Everyone who works, or has worked, in your company." actions={buttons}>
      <Loaded state={state}>
        {() => (people.length === 0 ? (
          <Panel><Empty title="No employees yet" action={buttons}>Add them one by one, or all together from an Excel sheet saved as CSV.</Empty></Panel>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <Segments items={[['active', 'Working', active.length], ['left', 'Left', left.length]]} value={view} onChange={setView} />
              <div className="relative min-w-[14rem] flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name, code, email or phone" className="pl-9" aria-label="Search employees" data-testid="search" />
              </div>
              <Choice value={department} onChange={setDepartment} options={departments.map((d) => [d, d])} empty="All departments" className="w-auto" aria-label="Department" />
              <Button variant="ghost" onClick={exportList}><Download /> Save list</Button>
            </div>
            <Panel flush>
              {shown.length === 0 ? <Empty title="Nobody found">{view === 'left' && !left.length ? 'People who leave the company are kept here with their records.' : 'Try another name or department.'}</Empty> : (
                <Table>
                  <thead><tr><th>Employee</th><th>Department</th><th>{view === 'left' ? 'Last day' : 'Joined'}</th><th className="text-right">Monthly salary</th><th><span className="sr-only">To check</span></th></tr></thead>
                  <tbody>
                    {shown.map((p) => (
                      <tr key={p.staff_id} onClick={() => navigate(`/hr/employees/${p.staff_id}`)} className="cursor-pointer hover:bg-muted/40" data-testid="employee-row">
                        <td><Link to={`/hr/employees/${p.staff_id}`} onClick={(e) => e.stopPropagation()} className="block rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Person name={p.name} sub={p.employee_code} /></Link></td>
                        <td><span className="block">{p.department || '–'}</span><span className="block text-xs text-muted-foreground">{p.designation}</span></td>
                        <td className="whitespace-nowrap">{dateText(view === 'left' ? p.last_working_day : p.date_of_joining) || '–'}</td>
                        <td className="text-right tabular-nums">{p.gross_salary ? rupees(p.gross_salary) : '–'}</td>
                        <td className="space-x-1 whitespace-nowrap text-right">
                          {view === 'active' && !p.gross_salary && <Pill tone="wait">No salary</Pill>}
                          {view === 'active' && !p.linked_user_id && <Pill>No login</Pill>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Panel>
          </div>
        ))}
      </Loaded>
      <ImportDialog open={importing} onClose={() => setImporting(false)} onDone={state.reload} />
    </Page>
  );
}
