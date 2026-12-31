/** All companies in one list, whatever product they signed up for, and opening a new one. */
import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Empty, Field, Loading, Modal, Notice, Panel, Segments, Table } from '@/presale/ui';
import { BusyButton, SearchBox } from '@/presale/kit';
import { api, companyPath, dateText, errorText, Frame, plural, STATES, StatePill, useLoad, useOverview, useSearch, useTitle } from './shared';
import { PasswordOnce } from './People';

const EMPTY = { business_name: '', owner_name: '', phone: '', email: '' };

function AddCompany({ onClose, onSaved }) {
  const go = useNavigate();
  const [form, setForm] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(null);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const { data } = await api.post('/companies', form);
      setMade(data);
      onSaved();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  if (made) {
    return (
      <Modal open onClose={onClose} title={`${made.company.name} is open`} about={`Its free trial has started: ${plural(made.company.plan.days_left, 'day')}.`}>
        <PasswordOnce name={form.owner_name} login={made.login} password={made.password} product="erp" />
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Close</Button>
          <Button onClick={() => go(companyPath(made.company))}>Open the company</Button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal open onClose={onClose} title="Add a company" about="Opens the Construction ERP for them, with its own database and a 30-day free trial.">
      <form onSubmit={save} className="space-y-4" data-testid="add-company">
        <Field label="Business name" htmlFor="c-business" required><Input id="c-business" required minLength={2} maxLength={100} value={form.business_name} onChange={set('business_name')} /></Field>
        <Field label="Owner's name" htmlFor="c-owner" required hint="They become the company's Super Admin."><Input id="c-owner" required minLength={2} maxLength={100} value={form.owner_name} onChange={set('owner_name')} /></Field>
        <Field label="Mobile number" htmlFor="c-phone" required><Input id="c-phone" type="tel" required maxLength={20} value={form.phone} onChange={set('phone')} /></Field>
        <Field label="Email" htmlFor="c-email" required hint="They sign in with the email or the mobile number."><Input id="c-email" type="email" required maxLength={100} value={form.email} onChange={set('email')} /></Field>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <BusyButton type="submit" busy={busy} data-testid="save-company">Add company</BusyButton>
        </div>
      </form>
    </Modal>
  );
}

export function Companies() {
  useTitle('Companies');
  const overview = useOverview();
  const [params, setParams] = useSearchParams();
  const state = STATES[params.get('state')] ? params.get('state') : 'all';
  const product = params.get('product') || '';
  const [search, setSearch, query] = useSearch('');
  const [adding, setAdding] = useState(false);
  const list = useLoad('/companies', { ...(query && { search: query }), ...(product && { product }), ...(state !== 'all' && { state }) });
  const choose = (key, value) => {
    const next = new URLSearchParams(params);
    if (value && value !== 'all') next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };
  const rows = list.data?.rows || [];
  const counts = list.data?.counts || {};
  return (
    <Frame
      title="Companies"
      about="Every company that uses a Drawlead product. Open one to manage its users, trial and payments."
      actions={<Button onClick={() => setAdding(true)} data-testid="new-company"><Plus />Add a company</Button>}
    >
      <div className="flex flex-col gap-2 sm:flex-row sm:justify-between">
        <SearchBox value={search} onChange={setSearch} placeholder="Company, email or phone" className="sm:w-80" />
        <Choice value={product} onChange={(v) => choose('product', v)} empty="Every product" className="sm:w-52" aria-label="Product" options={(list.data?.products || []).map((p) => [p.key, p.name])} />
      </div>
      <Segments
        className="mt-3"
        value={state}
        onChange={(v) => choose('state', v)}
        items={[['all', 'All', counts.all], ...Object.entries(STATES).map(([key, [label]]) => [key, label, counts[key]])]}
      />
      <Panel className="mt-4" flush>
        {list.error && <Notice tone="bad" className="m-4">{errorText(list.error)}</Notice>}
        {!list.data ? !list.error && <Loading /> : !rows.length ? <Empty title="No companies">No company matches.</Empty> : (
          <>
            <Table>
              <thead><tr><th>Company</th><th>Owner</th><th>Product</th><th>Status</th><th>Users</th><th>Joined</th><th>Last sign-in</th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.company_id} data-testid="company-row">
                    <td className="min-w-44"><Link to={companyPath(r)} className="font-medium underline-offset-4 hover:underline">{r.name}</Link></td>
                    <td><div>{r.owner.name || '–'}</div><div className="text-xs text-muted-foreground">{r.owner.phone || r.owner.email}</div></td>
                    <td className="whitespace-nowrap"><div>{r.product_name}</div>{r.product !== 'erp' && <div className="text-xs text-muted-foreground">{r.plan.name || 'No plan'}</div>}</td>
                    <td>
                      <StatePill state={r.state} />
                      {r.state === 'trial' && <div className="mt-1 whitespace-nowrap text-xs text-muted-foreground">{plural(r.plan.days_left, 'day')} left</div>}
                      {r.state === 'paid' && r.paid_until && <div className="mt-1 whitespace-nowrap text-xs text-muted-foreground">Until {dateText(r.paid_until)}</div>}
                    </td>
                    <td className="tabular-nums">{r.active_users}{r.plan.users ? ` / ${r.plan.users}` : ''}</td>
                    <td className="whitespace-nowrap">{dateText(r.created_at)}</td>
                    <td className="whitespace-nowrap">{dateText(r.last_login_at) || '–'}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
            {list.data.total > rows.length && <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">The newest {rows.length} of {list.data.total}. Search to find the others.</p>}
          </>
        )}
      </Panel>
      {adding && <AddCompany onClose={() => setAdding(false)} onSaved={() => { list.reload(); overview.reload(); }} />}
    </Frame>
  );
}
