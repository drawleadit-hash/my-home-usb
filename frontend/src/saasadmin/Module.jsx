/** One module (a live SaaS product): how companies sign up, who did, and what Drawlead can change for them. */
import { useEffect, useState } from 'react';
import { Navigate, useParams, useSearchParams } from 'react-router-dom';
import { Boxes, ExternalLink, IndianRupee, KeyRound, Power } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Confirm, Empty, Field, Loading, Modal, Notice, Panel, Pill, Segments, Table } from '@/presale/ui';
import { BusyButton, Facts, SearchBox } from '@/presale/kit';
import { api, dateText, errorText, Frame, ICONS, money, plural, Stat, useData, useLoad, useTitle } from './shared';

export const STATES = {
  choose: ['Choosing a plan', 'info'], trial: ['On trial', 'wait'], trial_over: ['Trial ended', 'bad'],
  paid: ['Paid', 'good'], none: ['No plan (opened by hand)', 'quiet'], off: ['Switched off', 'quiet'],
};

const METHODS = [['upi', 'UPI'], ['bank', 'Bank transfer'], ['card', 'Card'], ['cash', 'Cash'], ['cheque', 'Cheque'], ['other', 'Other']];
export const methodName = (key) => (METHODS.find(([k]) => k === key) || [key, key])[1];

const todayText = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());

/**
 * Money received from a company. `company`: {company_id, name, price} or null to choose one
 * from `choices` ([{company_id, name, price}]).
 */
export function RecordPayment({ company, choices, onClose, onSaved }) {
  const [chosen, setChosen] = useState(company?.company_id || '');
  const target = company || choices?.find((c) => c.company_id === chosen);
  const [form, setForm] = useState({ amount: company?.price || '', months: 1, method: 'upi', reference: '', paid_on: todayText(), note: '' });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!company && target?.price) setForm((f) => ({ ...f, amount: target.price * f.months }));
  }, [company, target?.price]);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target ? e.target.value : e });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const { data } = await api.post(`/products/${target.product || 'pre-sale'}/companies/${target.company_id}/payments`, {
        ...form, amount: Number(form.amount), months: Number(form.months),
      });
      toast.success(`Saved. ${target.name} is paid until ${dateText(data.paid_until)}.`);
      onSaved(data);
    } catch (error) {
      toast.error(errorText(error));
      setBusy(false);
    }
  };
  return (
    <Modal open onClose={onClose} title="Record a payment" about={target ? `${target.name}${target.plan ? ` · ${target.plan}` : ''}` : 'Money a company paid to Drawlead'}>
      <form onSubmit={save} className="space-y-4" data-testid="record-payment">
        {!company && (
          <Field label="Company" htmlFor="pay-company" required>
            <Choice id="pay-company" value={chosen} onChange={setChosen} empty="Choose a company" required
              options={(choices || []).map((c) => [c.company_id, `${c.name}${c.plan ? ` · ${c.plan}` : ''}`])} />
          </Field>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount (₹)" htmlFor="pay-amount" required>
            <Input id="pay-amount" type="number" min={1} max={10000000} required value={form.amount} onChange={set('amount')} />
          </Field>
          <Field label="Months it covers" htmlFor="pay-months" required hint={target?.price ? `${money(target.price)} a month on this plan` : undefined}>
            <Input id="pay-months" type="number" min={1} max={36} required value={form.months}
              onChange={(e) => setForm({ ...form, months: e.target.value, ...(target?.price && Number(e.target.value) >= 1 && { amount: target.price * Number(e.target.value) }) })} />
          </Field>
          <Field label="Paid by" htmlFor="pay-method"><Choice id="pay-method" value={form.method} onChange={set('method')} options={METHODS} /></Field>
          <Field label="Paid on" htmlFor="pay-on" required><Input id="pay-on" type="date" required max={todayText()} value={form.paid_on} onChange={set('paid_on')} /></Field>
        </div>
        <Field label="Reference" htmlFor="pay-ref" hint="UTR, transaction or cheque number"><Input id="pay-ref" maxLength={80} value={form.reference} onChange={set('reference')} /></Field>
        <Field label="Note" htmlFor="pay-note"><Input id="pay-note" maxLength={200} value={form.note} onChange={set('note')} /></Field>
        <p className="text-xs text-muted-foreground">The company is marked as paid. Its paid period starts on this date, or when the period it already paid for ends.</p>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <BusyButton type="submit" busy={busy} disabled={!target || !(Number(form.amount) >= 1)} data-testid="save-payment">Save payment</BusyButton>
        </div>
      </form>
    </Modal>
  );
}

function Steps({ product }) {
  return (
    <Panel title={`How companies create ${product.name} accounts`} about="What an owner does on the sign-up page, and what happens next." className="mt-6" data-testid="signup-steps">
      <ol className="space-y-3">
        {product.steps.map((step, i) => (
          <li key={step} className="flex gap-3 text-sm">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold">{i + 1}</span>
            <span className="pt-0.5">{step}</span>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

export function Module() {
  const { key } = useParams();
  const { products } = useData();
  const product = products.data?.find((p) => p.key === key);
  useTitle(product?.name || 'Module');
  if (products.error) return <Frame><Notice tone="bad">{errorText(products.error)}</Notice></Frame>;
  if (!products.data) return <Frame><Loading /></Frame>;
  if (!product || !product.live) return <Navigate to="/" replace />;
  const Icon = ICONS[product.key] || Boxes;
  const c = product.counts;
  return (
    <Frame>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-3">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-card shadow-sm"><Icon className="h-5 w-5" /></span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight" data-testid="page-title">{product.name}</h1>
              <Pill tone="good">Live</Pill>
            </div>
            <p className="mt-1 max-w-[70ch] text-sm text-muted-foreground">{product.about}</p>
          </div>
        </div>
        {product.signup && <Button asChild variant="outline"><a href={product.signup} target="_blank" rel="noreferrer">Sign-up page<ExternalLink /></a></Button>}
      </div>
      <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {[['Companies', c.companies], ['On trial', c.trial], ['Paid', c.paid], ['Choosing a plan', c.choose], ['Trial ended', c.trial_over, c.trial_over ? 'bad' : null], ['Switched off', c.off]]
          .map(([label, n, tone]) => <Stat key={label} label={label} value={n} tone={tone} />)}
      </div>
      <p className="mt-3 text-sm text-muted-foreground">
        {product.plans.length ? `Plans: ${product.plans.map((plan) => `${plan.name} ${money(plan.price)}/month`).join(' · ')} · ` : ''}{product.trial_days}-day free trial
      </p>
      <Companies key={product.key} product={product} />
      <Steps product={product} />
    </Frame>
  );
}

function PlanCell({ row }) {
  const [label, tone] = STATES[row.state];
  return (
    <div className="space-y-1">
      <div className="font-medium">{row.plan.name || '–'}</div>
      <Pill tone={tone}>{label}</Pill>
      {row.state === 'trial' && <div className="text-xs text-muted-foreground">{plural(row.plan.days_left, 'day')} left</div>}
      {row.state === 'paid' && row.paid_until && <div className="text-xs text-muted-foreground">Until {dateText(row.paid_until)}</div>}
    </div>
  );
}

function Companies({ product }) {
  const [params] = useSearchParams();
  const [search, setSearch] = useState(params.get('q') || '');
  const [state, setState] = useState('all');
  const [query, setQuery] = useState(search);
  const [open, setOpen] = useState(null);
  const { reloadAll } = useData();
  useEffect(() => { const t = setTimeout(() => setQuery(search), 300); return () => clearTimeout(t); }, [search]);
  const list = useLoad(`/products/${product.key}/companies`, { search: query, ...(state !== 'all' && { state }) });
  const rows = list.data?.rows || [];
  return (
    <section className="mt-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Companies</h2>
          <p className="mt-1 text-sm text-muted-foreground">Who signed up, their plan, and how much of the trial or paid period is left.</p>
        </div>
        <SearchBox value={search} onChange={setSearch} placeholder="Business, owner or phone" />
      </div>
      <Segments
        className="mt-4"
        value={state}
        onChange={setState}
        items={[['all', 'All'], ['trial', 'On trial'], ['choose', 'Choosing'], ['trial_over', 'Trial ended'], ['paid', 'Paid'], ['none', 'No plan'], ['off', 'Off']]}
      />
      <Panel className="mt-4" flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data && !list.error ? <Loading /> : !rows.length ? <Empty title="No companies">No company matches.</Empty> : (
          <Table>
            <thead><tr><th>Business</th><th>Owner</th><th>Plan</th><th>Logins</th><th>{product.unit}</th><th>Signed up</th><th>Last sign-in</th><th><span className="sr-only">Manage</span></th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.company_id} data-testid="company-row">
                  <td>
                    <div className="font-medium">{r.name}</div>
                    <a href={r.address} target="_blank" rel="noreferrer" className="text-xs text-muted-foreground underline-offset-4 hover:underline">{r.address}</a>
                  </td>
                  <td><div>{r.owner.name || '–'}</div><div className="text-xs text-muted-foreground">{r.owner.phone || r.owner.email}</div></td>
                  <td><PlanCell row={r} /></td>
                  <td>{r.logins}{r.plan.users ? ` / ${r.plan.users}` : ''}</td>
                  <td>{r.items ?? '–'}</td>
                  <td className="whitespace-nowrap">{dateText(r.created_at)}</td>
                  <td className="whitespace-nowrap">{dateText(r.last_login_at) || '–'}</td>
                  <td><Button size="sm" variant="outline" onClick={() => setOpen(r)} data-testid="manage-company">Manage</Button></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
      {open && <Manage product={product} row={open} plans={list.data.plans} onClose={() => setOpen(null)} onSaved={(r) => { setOpen(r); list.reload(); reloadAll(); }} />}
    </section>
  );
}

function Manage({ product, row, plans, onClose, onSaved }) {
  const [busy, setBusy] = useState('');
  const [days, setDays] = useState(15);
  const [ends, setEnds] = useState('');
  const [ask, setAsk] = useState('');
  const [password, setPassword] = useState(null);
  const url = `/products/${product.key}/companies/${row.company_id}`;
  const save = async (change, label) => {
    setBusy(label);
    try {
      const { data } = await api.patch(url, change);
      toast.success('Saved');
      onSaved(data);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy('');
      setAsk('');
    }
  };
  const newPassword = async () => {
    setBusy('password');
    try {
      const { data } = await api.post(`${url}/owner-password`);
      setPassword(data);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy('');
      setAsk('');
    }
  };
  const reload = async () => {
    const { data } = await api.get(`/products/${product.key}/companies`, { params: { search: row.name } });
    onSaved(data.rows.find((r) => r.company_id === row.company_id) || row);
  };
  const hasPlan = !!row.plan.key;
  if (ask === 'pay') {
    return <RecordPayment company={{ product: product.key, company_id: row.company_id, name: row.name, plan: row.plan.name, price: row.plan.price }} onClose={() => setAsk('')} onSaved={() => { setAsk(''); reload(); }} />;
  }
  return (
    <Modal open onClose={onClose} title={row.name} about={`${product.name} · ${row.address}`} wide>
      <div className="space-y-5">
        <Facts items={[
          ['Owner', row.owner.name], ['Signs in with', row.owner.phone || row.owner.email], ['State', STATES[row.state][0]],
          row.state === 'paid' ? ['Paid until', dateText(row.paid_until) || 'No payment recorded'] : ['Trial ends', dateText(row.plan.trial_ends_at)],
          ['Logins', `${row.logins}${row.plan.users ? ` of ${row.plan.users}` : ''}`], [product.unit, row.items],
        ]}
        />
        {plans.length > 0 && <section className="space-y-2">
          <h3 className="text-sm font-semibold">Plan</h3>
          <div className="flex flex-wrap gap-2">
            {plans.map((p) => (
              <Button key={p.key} size="sm" variant={row.plan.key === p.key ? 'default' : 'outline'} disabled={!!busy || row.plan.key === p.key} onClick={() => save({ plan: p.key }, p.key)}>
                {p.name} · {money(p.price)}
              </Button>
            ))}
          </div>
          {!hasPlan && <p className="text-xs text-muted-foreground">Choosing a plan here starts the 30-day trial.</p>}
        </section>}
        {hasPlan && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold">Trial and payment</h3>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Add days" htmlFor="days" className="w-24"><Input id="days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} /></Field>
              <BusyButton size="sm" variant="outline" busy={busy === 'days'} disabled={!!busy || !(days >= 1)} onClick={() => save({ extend_days: Number(days) }, 'days')}>Add to the trial</BusyButton>
              <Field label="Or trial ends on" htmlFor="ends" className="w-44"><Input id="ends" type="date" value={ends} onChange={(e) => setEnds(e.target.value)} /></Field>
              <BusyButton size="sm" variant="outline" busy={busy === 'ends'} disabled={!!busy || !ends} onClick={() => save({ trial_ends_on: ends }, 'ends')}>Set the date</BusyButton>
            </div>
            <div className="flex flex-wrap gap-2 pt-1">
              {product.key !== 'cre' && <Button size="sm" disabled={!!busy} onClick={() => setAsk('pay')} data-testid="record-payment-open"><IndianRupee />Record a payment</Button>}
              {row.plan.status === 'paid'
                ? <BusyButton size="sm" variant="outline" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: false }, 'paid')}>Back to the trial</BusyButton>
                : <BusyButton size="sm" variant="outline" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: true }, 'paid')} data-testid="mark-paid">Mark as paid without a payment</BusyButton>}
            </div>
          </section>
        )}
        <section className="flex flex-wrap gap-2 border-t border-border pt-4">
          <Button size="sm" variant="outline" disabled={!!busy} onClick={() => setAsk('password')}><KeyRound />New owner password</Button>
          {row.active
            ? <Button size="sm" variant="outline" className="text-destructive" disabled={!!busy} onClick={() => setAsk('off')}><Power />Switch off</Button>
            : <BusyButton size="sm" variant="outline" busy={busy === 'on'} disabled={!!busy} onClick={() => save({ active: true }, 'on')}><Power />Switch on</BusyButton>}
        </section>
        {password && (
          <Notice tone="good" title={`New password for ${password.name}`}>
            Sign in with <b>{password.login}</b> and <code className="select-all rounded bg-card px-1.5 py-0.5 text-base">{password.password}</code>. Shown once{product.key === 'erp' ? '. Ask them to change it under My Profile.' : '; they choose their own at the next sign-in.'}
          </Notice>
        )}
      </div>
      <Confirm open={ask === 'off'} onClose={() => setAsk('')} onYes={() => save({ active: false }, 'off')} busy={busy === 'off'} danger yes="Switch off"
        title={`Switch off ${row.name}?`} about="Everyone in this company is signed out and cannot sign in. Their data is kept, and you can switch it on again." />
      <Confirm open={ask === 'password'} onClose={() => setAsk('')} onYes={newPassword} busy={busy === 'password'} yes="Make a new password"
        title="Make a new password for the owner?" about={`${row.owner.name} is signed out everywhere and must use the new password.`} />
    </Modal>
  );
}
