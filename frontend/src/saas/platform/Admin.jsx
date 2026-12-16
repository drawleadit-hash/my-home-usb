import { useCallback, useEffect, useState } from 'react';
import { ExternalLink, Loader2, LogOut, Plus, Search, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { BrandMark } from '@/components/BrandMark';
import { api, clockText, daysText, errorText, onCheckAgain, paise, plural, stampDate, useAction, useLoad } from '../lib';
import { Confirm, Empty, Field, Figure, Figures, Loaded, Loading, Modal, NumberBox, Page, Panel, Pill, Segments, Table } from '../ui';
import { PasswordBox } from '../SignIn';

const ACCESS = { full: ['good', 'Open'], view_only: ['wait', 'View only'], locked: ['bad', 'Locked'], suspended: ['bad', 'Suspended'] };
const KIND = { trial: 'Trial', paid: 'Paid', trial_ended: 'Trial ended', expired: 'Plan ended', complimentary: 'Free of charge' };
const LOG = {
  company_created: 'Company made', profile_changed: 'Company details changed', modules_changed: 'Products changed', company_suspended: 'Suspended',
  company_active: 'Opened again', plan_extended: 'More days given', invoice_paid: 'Payment received',
};

function SignIn({ onDone }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setProblem('');
    try { await api.post('/platform/admin/login', { email, password }, { quiet: true }); await onDone(); } catch (error) { setProblem(errorText(error)); } finally { setBusy(false); }
  };
  return (
    <div className="flex min-h-screen items-center justify-center bg-canvas px-5">
      <form onSubmit={submit} className="w-full max-w-sm space-y-5 rounded-2xl border border-border bg-card p-8">
        <div><BrandMark className="h-10 w-10" /><h1 className="mt-4 text-xl font-semibold tracking-tight">Drawlead admin</h1><p className="mt-1 text-sm text-muted-foreground">For the people who run the platform, not for customers.</p></div>
        <Field label="Email" htmlFor="admin-email"><Input id="admin-email" type="email" autoComplete="username" className="h-11" required value={email} onChange={(e) => setEmail(e.target.value)} data-testid="admin-email" /></Field>
        <Field label="Password" htmlFor="admin-password"><PasswordBox id="admin-password" autoComplete="current-password" required value={password} onChange={setPassword} data-testid="admin-password" /></Field>
        {problem && <p className="text-sm text-destructive" role="alert">{problem}</p>}
        <Button type="submit" size="lg" className="w-full" disabled={busy} data-testid="admin-sign-in">{busy && <Loader2 className="animate-spin" />} Sign in</Button>
      </form>
    </div>
  );
}

function CompanyDialog({ id, products, onClose, onChanged }) {
  const state = useLoad(`/platform/admin/companies/${id}`);
  const [run, busy] = useAction();
  const [modules, setModules] = useState(null);
  const [ask, setAsk] = useState(null); // 'suspend' | 'extend'
  const [text, setText] = useState('');
  const [days, setDays] = useState(30);
  const company = state.data?.company;
  const chosen = modules || company?.modules || [];
  const changed = company && [...chosen].sort().join() !== [...company.modules].sort().join();
  const done = async () => { setAsk(null); setText(''); setModules(null); await Promise.all([state.reload(), onChanged()]); };
  const status = (value) => run(async () => { await api.put(`/platform/admin/companies/${id}/status`, { status: value, reason: text }); await done(); }, value === 'active' ? 'Opened again' : 'Suspended');

  return (
    <>
      <Modal open={!ask} onClose={onClose} wide title={company?.name || 'Company'} about={company ? `${company.owner_name}, ${company.owner_email}${company.owner_phone ? `, ${company.owner_phone}` : ''}` : ''}>
        <Loaded state={state}>
          {({ invoices, log }) => (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Pill tone={ACCESS[company.subscription.access][0]} data-testid="company-state">{ACCESS[company.subscription.access][1]}</Pill>
                <span>{KIND[company.subscription.kind]}{company.subscription.ends_at && ` until ${stampDate(company.subscription.ends_at)}`}</span>
                <span className="text-muted-foreground">{plural(company.active_employees, 'employee')}</span>
                <a href={company.url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-primary-strong hover:underline">{company.slug} <ExternalLink className="h-3.5 w-3.5" /></a>
              </div>
              {company.suspend_reason && <p className="text-sm text-muted-foreground">Reason: {company.suspend_reason}</p>}
              <div>
                <p className="text-sm font-medium">Products</p>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {products.map((m) => (
                    <label key={m.key} htmlFor={`module-${m.key}`} className="flex items-start gap-2.5 rounded-lg border border-border px-3 py-2 text-sm">
                      <Checkbox id={`module-${m.key}`} className="mt-0.5" checked={chosen.includes(m.key)} onCheckedChange={(on) => setModules(on ? [...chosen, m.key] : chosen.filter((k) => k !== m.key))} data-testid={`module-${m.key}`} />
                      <span>{m.name}{!m.available && <span className="block text-xs text-muted-foreground">Not ready to sell yet</span>}</span>
                    </label>
                  ))}
                </div>
                {changed && <Button className="mt-3" disabled={busy} onClick={() => run(async () => { await api.put(`/platform/admin/companies/${id}/modules`, { modules: chosen }); await done(); }, 'Products changed')} data-testid="save-modules">Save products</Button>}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={() => setAsk('extend')} data-testid="extend">Give more days</Button>
                {company.status === 'active'
                  ? <Button variant="outline" onClick={() => setAsk('suspend')} data-testid="suspend">Suspend</Button>
                  : <Button onClick={() => status('active')} disabled={busy} data-testid="activate">Open again</Button>}
              </div>
              {invoices.length > 0 && (
                <div><p className="mb-2 text-sm font-medium">Payments</p>
                  <ul className="divide-y divide-border rounded-lg border border-border text-sm">{invoices.map((i) => <li key={i.invoice_id} className="flex justify-between gap-3 px-3 py-2"><span>{i.number || 'Not finished'} {i.test && <Pill tone="wait">Test</Pill>}</span><span className="text-muted-foreground">{stampDate(i.paid_at || i.created_at)}</span><span className="tabular-nums">{paise(i.total_paise)}</span></li>)}</ul>
                </div>
              )}
              <div><p className="mb-2 text-sm font-medium">What happened</p>
                <ul className="max-h-48 space-y-1.5 overflow-y-auto text-sm">{log.map((l, i) => <li key={`${l.at}${i}`} className="flex justify-between gap-4"><span>{LOG[l.action] || l.action.replace(/_/g, ' ')}{l.details?.note ? `: ${l.details.note}` : ''}</span><span className="shrink-0 text-muted-foreground">{stampDate(l.at)}, {clockText(l.at)}</span></li>)}</ul>
              </div>
            </div>
          )}
        </Loaded>
      </Modal>
      <Confirm open={ask === 'suspend'} onClose={() => setAsk(null)} title={`Suspend ${company?.name}?`} about="Nobody in this company can use the app from the next click. No data is lost." yes="Suspend" danger busy={busy} onYes={() => status('suspended')}>
        <Field label="Reason (only you see this)" htmlFor="why"><Textarea id="why" rows={2} maxLength={300} value={text} onChange={(e) => setText(e.target.value)} /></Field>
      </Confirm>
      <Confirm open={ask === 'extend'} onClose={() => setAsk(null)} title="Give more days" about="For a longer trial, or when someone paid you outside the app." yes="Save" busy={busy} disabled={!days || text.trim().length < 3} onYes={() => run(async () => { await api.post(`/platform/admin/companies/${id}/extend`, { days, note: text }); await done(); }, `${daysText(days)} added`)}>
        <Field label="Days" htmlFor="days"><NumberBox id="days" value={days} onChange={setDays} data-testid="extend-days" /></Field>
        <Field label="Why?" htmlFor="note" required><Input id="note" maxLength={300} value={text} onChange={(e) => setText(e.target.value)} data-testid="extend-note" /></Field>
      </Confirm>
    </>
  );
}

function Companies() {
  const state = useLoad('/platform/admin/companies');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(null);
  return (
    <Loaded state={state}>
      {({ companies, modules }) => {
        const words = search.trim().toLowerCase();
        const shown = companies.filter((c) => !words || [c.name, c.slug, c.owner_name, c.owner_email, c.owner_phone].some((v) => String(v || '').toLowerCase().includes(words)));
        const count = (kind) => companies.filter((c) => c.subscription.kind === kind && c.status === 'active').length;
        return (
          <div className="space-y-5">
            <Figures>
              <Figure label="Companies" value={companies.length} />
              <Figure label="Paying" value={count('paid')} />
              <Figure label="On trial" value={count('trial')} />
              <Figure label="Ended" value={count('trial_ended') + count('expired')} />
            </Figures>
            <div className="relative max-w-sm"><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" /><Input className="pl-9" placeholder="Name, address, owner, email or phone" aria-label="Search companies" value={search} onChange={(e) => setSearch(e.target.value)} /></div>
            <Panel flush>
              {shown.length === 0 ? <Empty title={companies.length ? 'Nothing found' : 'No companies yet'} /> : (
                <Table>
                  <thead><tr><th>Company</th><th>Owner</th><th>Plan</th><th>State</th><th className="text-right">Employees</th><th>Since</th></tr></thead>
                  <tbody>
                    {shown.map((c) => (
                      <tr key={c.company_id} className="cursor-pointer hover:bg-muted/40" onClick={() => setOpen(c.company_id)} data-testid="company-row">
                        <td><button type="button" className="rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><span className="block font-medium">{c.name}</span><span className="block text-xs text-muted-foreground">{c.slug}</span></button></td>
                        <td><span className="block">{c.owner_name}</span><span className="block text-xs text-muted-foreground">{c.owner_email}</span></td>
                        <td className="whitespace-nowrap">{KIND[c.subscription.kind]}{c.subscription.days_left > 0 && <span className="block text-xs text-muted-foreground">{daysText(c.subscription.days_left)} left</span>}</td>
                        <td><Pill tone={ACCESS[c.subscription.access][0]}>{ACCESS[c.subscription.access][1]}</Pill></td>
                        <td className="text-right tabular-nums">{c.active_employees}</td>
                        <td className="whitespace-nowrap">{stampDate(c.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Panel>
            {open && <CompanyDialog id={open} products={modules} onClose={() => setOpen(null)} onChanged={state.reload} />}
          </div>
        );
      }}
    </Loaded>
  );
}

const PRICE = [['base_price', 'Price a month', '₹'], ['included_employees', 'Employees included', ''], ['extra_employee_price', 'Each extra employee', '₹'], ['yearly_pay_months', 'Months to pay for a year', '']];

function Plan({ plan, onSaved }) {
  const [form, setForm] = useState(plan);
  const [run, busy] = useAction();
  useEffect(() => setForm(plan), [plan]);
  const full = PRICE.every(([key]) => form[key] != null);
  return (
    <Panel title={plan.module === 'hr' ? 'HR' : plan.module} about="A new price counts from the next payment of each company.">
      <div className="grid gap-4 sm:grid-cols-4">{PRICE.map(([key, label, prefix]) => <Field key={key} label={label} htmlFor={key}><NumberBox id={key} prefix={prefix} value={form[key]} onChange={(v) => setForm((f) => ({ ...f, [key]: v }))} /></Field>)}</div>
      <Button className="mt-4" disabled={busy || !full} onClick={() => run(async () => { await api.put(`/platform/admin/plans/${plan.module}`, { ...Object.fromEntries(PRICE.map(([k]) => [k, form[k]])), active: plan.active !== false }); await onSaved(); }, 'Price saved')} data-testid="save-price">Save price</Button>
    </Panel>
  );
}

function Prices() {
  const state = useLoad('/platform/admin/plans');
  return <Loaded state={state}>{(plans) => <div className="space-y-5">{plans.map((p) => <Plan key={p.module} plan={p} onSaved={state.reload} />)}</div>}</Loaded>;
}

function Numbers() {
  const state = useLoad('/platform/admin/statutory');
  const [form, setForm] = useState(null);
  const [run, busy] = useAction();
  useEffect(() => { if (state.data) setForm(state.data.values); }, [state.data]);
  if (!form) return <Loaded state={state}>{() => <Loading />}</Loaded>;
  const set = (part, key, value) => setForm((f) => ({ ...f, [part]: { ...f[part], [key]: value } }));
  const box = (part, key, label, prefix) => <Field label={label} htmlFor={`${part}-${key}`}><NumberBox id={`${part}-${key}`} prefix={prefix} value={form[part][key]} onChange={(v) => set(part, key, v)} /></Field>;
  const setCeiling = (i, key, value) => set('pf', 'ceilings', form.pf.ceilings.map((c, n) => (n === i ? { ...c, [key]: value } : c)));
  const setSlabs = (key, slabs) => setForm((f) => ({ ...f, pt: { ...f.pt, [key]: { ...f.pt[key], slabs } } }));
  const save = () => run(async () => { state.setData((await api.put('/platform/admin/statutory', form)).data); }, 'Numbers saved');

  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">Used by every company from the next salary calculation. Approved salaries do not change. {state.data.updated_at ? `Last change: ${stampDate(state.data.updated_at)}.` : 'Nobody has changed these yet.'}</p>
      <Panel title="PF">
        <div className="grid gap-4 sm:grid-cols-4">{box('pf', 'employee_percent', 'Employee %')}{box('pf', 'employer_percent', 'Company %')}{box('pf', 'eps_percent', 'Pension %')}{box('pf', 'eps_age_limit', 'Pension until age')}</div>
        <p className="mb-2 mt-5 text-sm font-medium">Wage limit</p>
        <div className="space-y-2">
          {form.pf.ceilings.map((c, i) => (
            <div key={i} className="flex items-center gap-2"><span className="text-sm text-muted-foreground">From</span><Input type="date" className="w-40" aria-label="From" value={c.from} onChange={(e) => setCeiling(i, 'from', e.target.value)} /><div className="w-36"><NumberBox prefix="₹" aria-label="Limit" value={c.amount} onChange={(v) => setCeiling(i, 'amount', v)} /></div>
              {form.pf.ceilings.length > 1 && <Button variant="ghost" size="icon" aria-label="Remove" onClick={() => set('pf', 'ceilings', form.pf.ceilings.filter((_, n) => n !== i))}><Trash2 /></Button>}</div>
          ))}
          <Button variant="outline" size="sm" onClick={() => set('pf', 'ceilings', [...form.pf.ceilings, { from: '', amount: null }])}><Plus /> New limit from a date</Button>
        </div>
      </Panel>
      <Panel title="ESI"><div className="grid gap-4 sm:grid-cols-3">{box('esi', 'employee_percent', 'Employee %')}{box('esi', 'employer_percent', 'Company %')}{box('esi', 'ceiling', 'Salary limit a month', '₹')}</div></Panel>
      {Object.entries(form.pt).map(([key, table]) => (
        <Panel key={key} title={`Professional tax, ${table.name}`} about="For the salary of six months. The last row has no upper limit.">
          <div className="space-y-2">
            {table.slabs.map((slab, i) => {
              const last = i === table.slabs.length - 1;
              const change = (k, v) => setSlabs(key, table.slabs.map((s, n) => (n === i ? { ...s, [k]: v } : s)));
              return (
                <div key={i} className="flex flex-wrap items-center gap-2 text-sm">
                  {last ? <span className="w-[13.5rem]">More than that</span> : <><span className="w-12 text-muted-foreground">Up to</span><div className="w-40"><NumberBox prefix="₹" aria-label="Up to" value={slab.upto} onChange={(v) => change('upto', v)} /></div></>}
                  <span className="text-muted-foreground">tax</span><div className="w-28"><NumberBox prefix="₹" aria-label="Tax" value={slab.amount} onChange={(v) => change('amount', v)} /></div>
                  {!last && <Button variant="ghost" size="icon" aria-label="Remove" onClick={() => setSlabs(key, table.slabs.filter((_, n) => n !== i))}><Trash2 /></Button>}
                </div>
              );
            })}
            <Button variant="outline" size="sm" onClick={() => setSlabs(key, [...table.slabs.slice(0, -1), { upto: null, amount: null }, table.slabs[table.slabs.length - 1]])}><Plus /> Add a row</Button>
          </div>
        </Panel>
      ))}
      <Button onClick={save} disabled={busy} data-testid="save-numbers">{busy && <Loader2 className="animate-spin" />} Save numbers</Button>
    </div>
  );
}

export default function Admin() {
  const [admin, setAdmin] = useState(undefined);
  const [tab, setTab] = useState('companies');
  const check = useCallback(() => api.get('/platform/admin/me', { quiet: true }).then(({ data }) => setAdmin(data)).catch(() => setAdmin(null)), []);
  useEffect(() => { document.title = 'Drawlead admin'; check(); return onCheckAgain(check); }, [check]);
  if (admin === undefined) return <Loading />;
  if (!admin) return <SignIn onDone={check} />;
  return (
    <div className="min-h-screen bg-canvas">
      <Page title="Drawlead admin" about={`Signed in as ${admin.name}.`} actions={<Button variant="outline" onClick={async () => { await api.post('/platform/admin/logout').catch(() => {}); check(); }}><LogOut /> Sign out</Button>}>
        <div className="space-y-5">
          <Segments className="w-fit max-w-full" items={[['companies', 'Companies'], ['prices', 'Prices'], ['numbers', 'PF, ESI and tax']]} value={tab} onChange={setTab} />
          {tab === 'companies' && <Companies />}
          {tab === 'prices' && <Prices />}
          {tab === 'numbers' && <Numbers />}
        </div>
      </Page>
    </div>
  );
}
