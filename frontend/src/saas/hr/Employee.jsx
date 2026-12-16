import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Download, Loader2, Trash2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Switch } from '@/components/ui/switch';
import { api, dateText, download, rupees, showError, stampDate, todayIst, useAction, useLoad, WEEKDAYS } from '../lib';
import { useSession } from '../session';
import {
  Choice, Confirm, Empty, Field, Loaded, Loading, NumberBox, Page, Panel, Pill, Segments,
} from '../ui';
import { GiveLogin } from './Logins';

const PAY = [['basic_salary', 'Basic'], ['da', 'Dearness allowance (DA)'], ['hra', 'House rent allowance (HRA)'], ['ta', 'Travel allowance'], ['other_allowances', 'Other allowances']];
const DOCUMENTS = [['photo', 'Photo'], ['aadhar', 'Aadhaar'], ['pan', 'PAN'], ['resume', 'Resume'], ['offer_letter', 'Offer letter'], ['certificate', 'Certificate'], ['bank_proof', 'Bank proof'], ['other', 'Other']];
const documentName = (type) => DOCUMENTS.find(([key]) => key === type)?.[1] || type.replace(/_/g, ' ');

/** The saved record plus what was typed since. A reload keeps what is not saved yet. */
function useForm(saved) {
  const [edits, setEdits] = useState({});
  const changes = useMemo(() => Object.fromEntries(Object.entries(edits).filter(([key, value]) => (
    JSON.stringify(value ?? '') !== JSON.stringify(saved[key] ?? '')))), [edits, saved]);
  return {
    form: { ...saved, ...edits },
    set: (key, value) => setEdits((e) => ({ ...e, [key]: value })),
    changes,
    undo: () => setEdits({}),
  };
}

const Grid = ({ children }) => <div className="grid gap-4 sm:grid-cols-2">{children}</div>;

function Text({ f, name, label, hint, type = 'text', required, ...props }) {
  return (
    <Field label={label} hint={hint} htmlFor={name} required={required}>
      <Input id={name} name={name} type={type} value={f.form[name] ?? ''} onChange={(e) => f.set(name, e.target.value)} required={required} data-testid={`field-${name}`} {...props} />
    </Field>
  );
}
function Amount({ f, name, label, hint }) {
  return <Field label={label} hint={hint} htmlFor={name}><NumberBox id={name} prefix="₹" value={f.form[name]} onChange={(v) => f.set(name, v)} data-testid={`field-${name}`} /></Field>;
}
function Pick({ f, name, label, hint, options, empty = 'Choose' }) {
  // A value that is no longer in the list stays visible.
  const known = options.some(([key]) => String(key) === String(f.form[name] ?? ''));
  const list = known || !f.form[name] ? options : [[f.form[name], f.form[name]], ...options];
  return <Field label={label} hint={hint} htmlFor={name}><Choice id={name} value={f.form[name]} onChange={(v) => f.set(name, v || null)} options={list} empty={empty} data-testid={`field-${name}`} /></Field>;
}
function YesNo({ f, name, label, hint }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-4 rounded-lg border border-border px-4 py-3" htmlFor={name}>
      <span><span className="block text-sm font-medium">{label}</span><span className="block text-xs text-muted-foreground">{hint}</span></span>
      <Switch id={name} checked={f.form[name] !== false} onCheckedChange={(on) => f.set(name, on)} />
    </label>
  );
}
const pairs = (list) => list.map((v) => [v, v]);

function WorkFields({ f, rules, people, staffId }) {
  const own = Array.isArray(f.form.weekly_offs) && f.form.weekly_offs.length > 0;
  const toggle = (day) => {
    const now = f.form.weekly_offs || [];
    f.set('weekly_offs', now.includes(day) ? now.filter((d) => d !== day) : [...now, day].sort());
  };
  return (
    <Panel title="Work">
      <Grid>
        <Text f={f} name="name" label="Full name" required maxLength={100} />
        <Text f={f} name="employee_code" label="Employee code" hint="Leave empty and we give the next number. Use the same code in your fingerprint machine." maxLength={30} />
        <Text f={f} name="email" label="Email" type="email" />
        <Text f={f} name="phone" label="Phone" type="tel" maxLength={20} />
        <Pick f={f} name="department" label="Department" options={pairs(rules.departments)} />
        <Pick f={f} name="designation" label="Designation" options={pairs(rules.designations)} />
        <Text f={f} name="date_of_joining" label="Joining date" type="date" hint="Needed for a correct first salary and leave." />
        <Pick f={f} name="reporting_manager_id" label="Manager" hint="The manager can approve this person's leave." empty="No manager" options={people.filter((p) => p.staff_id !== staffId && p.status === 'active').map((p) => [p.staff_id, `${p.name} (${p.employee_code})`])} />
        <Pick f={f} name="shift_id" label="Shift" empty={`Normal shift (${rules.shifts.find((s) => s.shift_id === rules.default_shift_id)?.name})`} options={rules.shifts.map((s) => [s.shift_id, `${s.name}, ${s.start} to ${s.end}`])} />
        <Text f={f} name="work_location" label="Work place" />
      </Grid>
      <div className="mt-5 space-y-2">
        <label className="flex items-center gap-2 text-sm" htmlFor="own-offs">
          <Switch id="own-offs" checked={own} onCheckedChange={(on) => f.set('weekly_offs', on ? (rules.weekly_offs.length ? rules.weekly_offs : [6]) : [])} />
          Different days off from the rest of the company
        </label>
        {own && (
          <div className="flex flex-wrap gap-2">
            {WEEKDAYS.map((name, day) => <Button key={name} type="button" size="sm" variant={f.form.weekly_offs.includes(day) ? 'default' : 'outline'} aria-pressed={f.form.weekly_offs.includes(day)} onClick={() => toggle(day)}>{name.slice(0, 3)}</Button>)}
          </div>
        )}
      </div>
    </Panel>
  );
}

function SalaryFields({ f, rules }) {
  const total = PAY.reduce((sum, [key]) => sum + (Number(f.form[key]) || 0), 0);
  return (
    <div className="space-y-6">
      <Panel title="Salary for one month" about="The full amounts before anything is taken off." actions={<span className="text-sm">Total <b className="text-lg tabular-nums" data-testid="salary-total">{rupees(total)}</b></span>}>
        <Grid>{PAY.map(([key, label]) => <Amount key={key} f={f} name={key} label={label} />)}</Grid>
      </Panel>
      <Panel title="Taken off every month" about="PF, ESI and professional tax are worked out for you.">
        <Grid>
          <Amount f={f} name="tds" label="TDS (income tax)" hint="Type the amount your accountant gives you." />
          <Amount f={f} name="other_deductions" label="Other deductions" />
          <Amount f={f} name="loan_balance" label="Loan or advance still to pay back" />
          <Amount f={f} name="loan_instalment" label="Loan instalment each month" hint="Stops by itself when the loan is paid back." />
        </Grid>
        {(rules.pf.enabled || rules.esi.enabled || rules.pt.enabled) && (
          <div className="mt-5 grid gap-3 sm:grid-cols-2">
            {rules.pf.enabled && <YesNo f={f} name="pf_applicable" label="Has PF" hint="Turn off only if this person is not in PF." />}
            {rules.pf.enabled && <YesNo f={f} name="eps_member" label="Pension part of PF" hint="Turn off for people outside the pension scheme." />}
            {rules.esi.enabled && <YesNo f={f} name="esi_applicable" label="Has ESI" hint="The salary limit is checked for you." />}
            {rules.pt.enabled && <YesNo f={f} name="pt_applicable" label="Pays professional tax" hint="Turn off for people who do not have to pay it." />}
          </div>
        )}
      </Panel>
      <Panel title="Bank and government numbers">
        <Grid>
          <Pick f={f} name="payment_method" label="Salary is paid by" options={[['bank_transfer', 'Bank transfer'], ['upi', 'UPI'], ['cheque', 'Cheque'], ['cash', 'Cash']]} />
          <Text f={f} name="bank_name" label="Bank" />
          <Text f={f} name="account_number" label="Account number" inputMode="numeric" />
          <Text f={f} name="ifsc_code" label="IFSC" className="uppercase" maxLength={11} />
          <Text f={f} name="pan_number" label="PAN" className="uppercase" maxLength={10} />
          <Text f={f} name="aadhar_number" label="Aadhaar number" inputMode="numeric" maxLength={14} />
          <Text f={f} name="uan_number" label="PF number (UAN)" inputMode="numeric" maxLength={12} />
          <Text f={f} name="esi_number" label="ESI number" inputMode="numeric" maxLength={17} />
        </Grid>
      </Panel>
    </div>
  );
}

function PersonalFields({ f }) {
  return (
    <Panel title="Personal">
      <Grid>
        <Text f={f} name="date_of_birth" label="Date of birth" type="date" hint="Also used for the pension age limit." />
        <Pick f={f} name="gender" label="Gender" options={pairs(['Female', 'Male', 'Other'])} />
        <Pick f={f} name="marital_status" label="Married" options={pairs(['Single', 'Married', 'Divorced', 'Widowed'])} />
        <Pick f={f} name="blood_group" label="Blood group" options={pairs(['A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-'])} />
        <Text f={f} name="father_name" label="Father's name" />
        <Text f={f} name="mother_name" label="Mother's name" />
        <Text f={f} name="spouse_name" label="Husband's or wife's name" />
        <Text f={f} name="qualification" label="Studies" />
        <Text f={f} name="previous_employer" label="Company before this one" />
        <Text f={f} name="emergency_contact_name" label="Emergency contact" />
        <Text f={f} name="emergency_contact_relation" label="Relation" />
        <Text f={f} name="emergency_contact_phone" label="Emergency phone" type="tel" />
        {[['current_address', 'Address now'], ['permanent_address', 'Permanent address'], ['notes', 'Notes (only HR can see this)']].map(([key, label]) => (
          <Field key={key} label={label} htmlFor={key} className="sm:col-span-2"><Textarea id={key} rows={2} value={f.form[key] ?? ''} onChange={(e) => f.set(key, e.target.value)} /></Field>
        ))}
      </Grid>
    </Panel>
  );
}

function LeaveTab({ staffId, f }) {
  const state = useLoad(`/hr/leave/balance/${staffId}`);
  return (
    <Panel title="Leave this year" about="If this person already used leave before you started here, or brought days from last year, type it under Opening. Use a minus number for days already used." flush>
      <Loaded state={state}>
        {(balance) => (
          <div className="divide-y divide-border">
            {Object.entries(balance).map(([code, b]) => (
              <div key={code} className="flex flex-wrap items-center justify-between gap-4 px-5 py-3">
                <div><p className="text-sm font-medium">{b.name}</p><p className="text-xs text-muted-foreground">{b.annual_limit == null ? `No limit. ${b.used} used.` : `${b.available} left of ${b.annual_limit + b.carried}. ${b.used} used${b.pending ? `, ${b.pending} waiting` : ''}.`}</p></div>
                {b.annual_limit != null && (
                  <div className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">Opening</span>
                    <NumberBox value={f.form.leave_opening?.[code] ?? null} className="w-20 text-right" aria-label={`Opening days for ${b.name}`} onChange={(v) => { const next = { ...(f.form.leave_opening || {}) }; if (v == null) delete next[code]; else next[code] = v; f.set('leave_opening', next); }} />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Loaded>
    </Panel>
  );
}

function DocumentsTab({ staffId }) {
  const { canEdit } = useSession();
  const state = useLoad(`/hr/staff/${staffId}/documents`);
  const picker = useRef(null);
  const [type, setType] = useState('aadhar');
  const [removing, setRemoving] = useState(null);
  const [run, busy] = useAction();

  const upload = (file) => file && run(async () => {
    if (file.size > 10 * 1024 * 1024) throw new Error('The file is larger than 10 MB.');
    const form = new FormData();
    form.append('file', file);
    form.append('doc_type', type);
    await api.post(`/hr/staff/${staffId}/upload-document`, form);
    await state.reload();
  }, 'Document saved');

  return (
    <Panel
      title="Documents"
      about="PDF, Word or photo, up to 10 MB. The employee can see these too."
      flush
      actions={canEdit && (
        <>
          <Choice value={type} onChange={setType} options={DOCUMENTS} className="w-auto" aria-label="Kind of document" />
          <input ref={picker} type="file" className="hidden" accept=".pdf,.png,.jpg,.jpeg,.webp,.doc,.docx" data-testid="document-file" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
          <Button variant="outline" onClick={() => picker.current.click()} disabled={busy}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} Add file</Button>
        </>
      )}
    >
      <Loaded state={state}>
        {(docs) => (docs.length === 0 ? <Empty title="No documents yet" /> : (
          <ul className="divide-y divide-border">
            {docs.map((d) => (
              <li key={d.file_id} className="flex items-center gap-3 px-5 py-3">
                <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{documentName(d.doc_type)}</p><p className="truncate text-xs text-muted-foreground">{d.original_filename}, {stampDate(d.created_at)}</p></div>
                <Button variant="ghost" size="icon" aria-label="Download" onClick={() => download(`/hr/documents/${d.file_id}?download=true`).catch(showError)}><Download /></Button>
                {canEdit && <Button variant="ghost" size="icon" aria-label="Delete" onClick={() => setRemoving(d)}><Trash2 /></Button>}
              </li>
            ))}
          </ul>
        ))}
      </Loaded>
      <Confirm
        open={!!removing}
        onClose={() => setRemoving(null)}
        title="Delete this document?"
        about={`${removing?.original_filename} will be removed for good.`}
        yes="Delete"
        danger
        busy={busy}
        onYes={() => run(async () => { await api.delete(`/hr/documents/${removing.file_id}`); setRemoving(null); await state.reload(); }, 'Document deleted')}
      />
    </Panel>
  );
}

function EndWork({ staff, reload }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [form, setForm] = useState({ last_working_day: staff.last_working_day || todayIst(), exit_reason: '', rehire_eligibility: 'eligible' });
  const [run, busy] = useAction();

  if (staff.status !== 'active') {
    return (
      <Panel title="Left the company">
        <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-muted-foreground">Last working day</dt><dd>{dateText(staff.last_working_day)}</dd>
          <dt className="text-muted-foreground">Reason</dt><dd>{staff.exit_reason || 'Not written'}</dd>
          <dt className="text-muted-foreground">Can come back</dt><dd>{staff.rehire_eligibility === 'not_eligible' ? 'No' : 'Yes'}</dd>
        </dl>
        <Button variant="outline" className="mt-4" onClick={() => setRemoving(true)}><Trash2 /> Delete the record</Button>
        <Confirm open={removing} onClose={() => setRemoving(false)} title={`Delete ${staff.name}?`} about="Use this only for someone added by mistake. Attendance, leave and documents are removed for good. People with a salary record cannot be deleted." yes="Delete for good" danger busy={busy} onYes={() => run(async () => { await api.delete(`/hr/staff/${staff.staff_id}/permanent`); navigate('/hr/employees'); }, 'Deleted')} />
      </Panel>
    );
  }
  return (
    <Panel title="Leaving the company" about="The login stops working at once. The last salary is worked out until the last working day. All records are kept.">
      <Button variant="outline" onClick={() => setOpen(true)} data-testid="end-work">This person is leaving</Button>
      <Confirm
        open={open}
        onClose={() => setOpen(false)}
        title={`${staff.name} is leaving`}
        about="Their login stops working as soon as you save."
        yes="Save"
        danger
        busy={busy}
        onYes={() => run(async () => { await api.delete(`/hr/staff/${staff.staff_id}`, { params: form }); setOpen(false); await reload(); }, 'Saved')}
      >
        <div className="space-y-4">
          <Field label="Last working day" htmlFor="last-day"><Input id="last-day" type="date" value={form.last_working_day} onChange={(e) => setForm({ ...form, last_working_day: e.target.value })} /></Field>
          <Field label="Reason" htmlFor="reason"><Textarea id="reason" rows={2} value={form.exit_reason} onChange={(e) => setForm({ ...form, exit_reason: e.target.value })} /></Field>
          <Field label="Would you take them back?" htmlFor="rehire"><Choice id="rehire" value={form.rehire_eligibility} onChange={(v) => setForm({ ...form, rehire_eligibility: v })} options={[['eligible', 'Yes'], ['not_eligible', 'No']]} /></Field>
        </div>
      </Confirm>
    </Panel>
  );
}

const TABS = [['work', 'Work'], ['salary', 'Salary and bank'], ['personal', 'Personal'], ['leave', 'Leave'], ['documents', 'Documents'], ['leaving', 'Leaving']];
const NO_STAFF = {};

function Editor({ staff, rules, people, reload }) {
  const isNew = !staff;
  const navigate = useNavigate();
  const { canEdit } = useSession();
  const f = useForm(staff || NO_STAFF);
  const [tab, setTab] = useState('work');
  const [loginOpen, setLoginOpen] = useState(false);
  const [run, busy] = useAction();
  const changed = Object.keys(f.changes).length > 0;

  useEffect(() => {
    if (!changed) return undefined;
    const ask = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', ask);
    return () => window.removeEventListener('beforeunload', ask);
  }, [changed]);

  const save = (e) => {
    e?.preventDefault();
    if (!String(f.form.name || '').trim()) { setTab('work'); toast.error("Enter the employee's name"); return; }
    run(async () => {
      if (isNew) {
        const { data } = await api.post('/hr/staff', f.changes);
        navigate(`/hr/employees/${data.staff_id}`, { replace: true });
      } else {
        await api.patch(`/hr/staff/${staff.staff_id}`, f.changes);
        await reload();
        f.undo();
      }
    }, 'Saved');
  };

  return (
    <Page
      title={isNew ? 'New employee' : staff.name}
      about={isNew ? 'Only the name is needed now. You can fill the rest later.' : [staff.employee_code, staff.designation, staff.department].filter(Boolean).join(', ')}
      actions={<Button variant="ghost" asChild><Link to="/hr/employees"><ArrowLeft /> All employees</Link></Button>}
      className="max-w-4xl"
    >
      <div className="space-y-5">
        {!isNew && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Pill tone={staff.status === 'active' ? 'good' : 'quiet'}>{staff.status === 'active' ? 'Working' : 'Left'}</Pill>
            {staff.linked_user_id ? <Pill tone="good">Has a login</Pill> : staff.status === 'active' && canEdit && <Button size="sm" variant="outline" onClick={() => setLoginOpen(true)} data-testid="give-login">Give a login</Button>}
          </div>
        )}
        <Segments items={isNew ? TABS.slice(0, 3) : TABS} value={tab} onChange={setTab} />
        <form onSubmit={save}>
          <fieldset disabled={!canEdit} className="space-y-6">
            {tab === 'work' && <WorkFields f={f} rules={rules} people={people} staffId={staff?.staff_id} />}
            {tab === 'salary' && <SalaryFields f={f} rules={rules} />}
            {tab === 'personal' && <PersonalFields f={f} />}
            {tab === 'leave' && <LeaveTab staffId={staff.staff_id} f={f} />}
          </fieldset>
          <button type="submit" className="hidden" aria-hidden="true" tabIndex={-1} />
        </form>
        {tab === 'documents' && <DocumentsTab staffId={staff.staff_id} />}
        {tab === 'leaving' && <EndWork staff={staff} reload={reload} />}
        {canEdit && (changed || isNew) && (
          <div className="sticky bottom-4 z-10 flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3 shadow-lg">
            <span className="text-sm text-muted-foreground">{isNew ? 'Not saved yet' : 'You have changes that are not saved'}</span>
            <span className="flex gap-2">
              {!isNew && <Button variant="ghost" onClick={f.undo}>Undo</Button>}
              <Button onClick={save} disabled={busy} data-testid="save-employee">{busy && <Loader2 className="animate-spin" />} Save</Button>
            </span>
          </div>
        )}
      </div>
      {loginOpen && <GiveLogin staff={staff} onClose={() => setLoginOpen(false)} onDone={reload} />}
    </Page>
  );
}

export default function Employee() {
  const { staffId } = useParams();
  const isNew = staffId === 'new';
  const rules = useLoad('/hr/rules');
  const people = useLoad('/hr/staff');
  const staff = useLoad(isNew ? null : `/hr/staff/${staffId}`);
  return (
    <Loaded state={rules}>
      {({ rules: values }) => (!people.data && people.loading ? <Loading /> : isNew
        ? <Editor key="new" staff={null} rules={values} people={people.data || []} />
        : <Loaded state={staff}>{(data) => <Editor key={staffId} staff={data} rules={values} people={people.data || []} reload={staff.reload} />}</Loaded>)}
    </Loaded>
  );
}
