/** One company: its users, its trial and payments, and what Drawlead noted and changed. */
import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, IndianRupee, Power } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Confirm, Empty, Field, Loading, Notice, Panel, Segments } from '@/presale/ui';
import { BusyButton, Facts } from '@/presale/kit';
import { api, companyPath, dateText, errorText, Frame, money, plural, StatePill, useLoad, useOverview, useTitle } from './shared';
import { CompanyUsers } from './People';
import { PaymentTable, RecordPayment } from './Payments';
import { ActivityList } from './Activity';

const TABS = [['users', 'Users'], ['billing', 'Trial and payment'], ['history', 'Notes and history']];

export function Company() {
  const { product, companyId } = useParams();
  const url = `/companies/${product}/${companyId}`;
  const [params, setParams] = useSearchParams();
  const tab = TABS.some(([key]) => key === params.get('tab')) ? params.get('tab') : 'users';
  const page = useLoad(url);
  const overview = useOverview();
  const [busy, setBusy] = useState('');
  const [turnOff, setTurnOff] = useState(false);
  const c = page.data?.company;
  useTitle(c?.name || 'Company');
  const reload = () => { page.reload(); overview.reload(); };
  const save = async (change, label) => {
    setBusy(label);
    try {
      await api.patch(url, change);
      toast.success('Saved');
      reload();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy('');
      setTurnOff(false);
    }
  };
  if (!c) return <Frame>{page.error ? <Notice tone="bad" action={<Button asChild size="sm" variant="outline"><Link to="/companies">All companies</Link></Button>}>{errorText(page.error)}</Notice> : <Loading />}</Frame>;
  return (
    <Frame>
      <Link to="/companies" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"><ArrowLeft className="h-4 w-4" />Companies</Link>
      <div className="mt-3 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2"><h1 className="break-words text-2xl font-semibold tracking-tight" data-testid="page-title">{c.name}</h1><StatePill state={c.state} /></div>
          <p className="mt-1 text-sm text-muted-foreground">{c.product_name} · signs in at <a href={c.address} target="_blank" rel="noreferrer" className="underline underline-offset-4">{c.address}</a></p>
        </div>
        {c.active
          ? <Button variant="outline" className="text-destructive" disabled={!!busy} onClick={() => setTurnOff(true)} data-testid="switch-off"><Power />Switch off</Button>
          : <BusyButton variant="outline" busy={busy === 'on'} disabled={!!busy} onClick={() => save({ active: true }, 'on')} data-testid="switch-on"><Power />Switch on</BusyButton>}
      </div>
      {!c.active && <Notice tone="wait" className="mt-4">This company is switched off. Nobody in it can sign in. Its data is kept.</Notice>}
      <Panel className="mt-5">
        <Facts
          className="grid-cols-2 lg:grid-cols-4"
          items={[
            ['Owner', c.owner.name], ['Phone', c.owner.phone], ['Email', c.owner.email],
            c.state === 'paid' ? ['Paid until', dateText(c.paid_until) || 'No payment recorded'] : ['Trial ends', dateText(c.plan.trial_ends_at)],
            ['Users', `${c.active_users} active of ${c.users}`], [c.unit === 'leads' ? 'Leads' : 'Projects', c.items], ['Joined', dateText(c.created_at)],
            ['Last sign-in', dateText(c.last_login_at)],
          ]}
        />
      </Panel>
      <Segments className="mb-4 mt-6 w-full sm:w-fit" value={tab} onChange={(key) => setParams(key === 'users' ? {} : { tab: key }, { replace: true })} items={TABS} />
      {tab === 'users' && <CompanyUsers key={companyId} company={c} onChanged={reload} />}
      {tab === 'billing' && <Billing company={c} plans={page.data.plans} trialDays={page.data.trial_days} payments={page.data.payments} busy={busy} save={save} reload={reload} />}
      {tab === 'history' && <History company={c} notes={page.data.notes} activity={page.data.activity} reload={page.reload} />}
      <Confirm open={turnOff} onClose={() => setTurnOff(false)} onYes={() => save({ active: false }, 'off')} busy={busy === 'off'} danger yes="Switch off"
        title={`Switch off ${c.name}?`} about={`${plural(c.active_users, 'user')} will be signed out and cannot sign in. The data is kept, and you can switch the company on again.`} />
    </Frame>
  );
}

function Billing({ company: c, plans, trialDays, payments, busy, save, reload }) {
  const [days, setDays] = useState(15);
  const [ends, setEnds] = useState('');
  const [paying, setPaying] = useState(false);
  const hasPlan = !!c.plan.key;
  return (
    <div className="space-y-4">
      {plans.length > 0 && (
        <Panel title="Plan" about={hasPlan ? 'The plan sets the price and how many users can sign in.' : `Choosing a plan here starts the ${trialDays}-day trial.`}>
          <div className="flex flex-wrap gap-2">
            {plans.map((p) => (
              <Button key={p.key} variant={c.plan.key === p.key ? 'default' : 'outline'} disabled={!!busy || c.plan.key === p.key} onClick={() => save({ plan: p.key }, p.key)}>
                {p.name} · {money(p.price)} · {p.users ? plural(p.users, 'user') : 'no limit'}
              </Button>
            ))}
          </div>
        </Panel>
      )}
      {hasPlan && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel title="Free trial" about={c.state === 'paid' ? 'This company is paid, so the trial does not matter now.' : c.plan.trial_ends_at ? `${c.plan.status === 'trial_over' ? 'Ended' : 'Ends'} on ${dateText(c.plan.trial_ends_at)}.` : 'No end date.'}>
            <div className="flex flex-wrap items-end gap-2">
              <Field label="Add days" htmlFor="days" className="w-24"><Input id="days" type="number" min={1} max={365} value={days} onChange={(e) => setDays(e.target.value)} /></Field>
              <BusyButton variant="outline" busy={busy === 'days'} disabled={!!busy || !(days >= 1 && days <= 365)} onClick={() => save({ extend_days: Number(days) }, 'days')} data-testid="extend-trial">Add</BusyButton>
            </div>
            <div className="mt-4 flex flex-wrap items-end gap-2">
              <Field label="Or end it on" htmlFor="ends" className="w-44"><Input id="ends" type="date" value={ends} onChange={(e) => setEnds(e.target.value)} /></Field>
              <BusyButton variant="outline" busy={busy === 'ends'} disabled={!!busy || !ends} onClick={() => save({ trial_ends_on: ends }, 'ends')}>Set</BusyButton>
            </div>
          </Panel>
          <Panel title="Payment" about={c.state === 'paid' ? (c.paid_until ? `Paid until ${dateText(c.paid_until)}.` : 'Marked as paid, but no payment is recorded.') : 'Recording a payment marks the company as paid.'}>
            <div className="flex flex-wrap gap-2">
              <Button disabled={!!busy} onClick={() => setPaying(true)} data-testid="record-payment-open"><IndianRupee />Record a payment</Button>
              {c.plan.status === 'paid'
                ? <BusyButton variant="outline" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: false }, 'paid')}>Back to the trial</BusyButton>
                : <BusyButton variant="outline" busy={busy === 'paid'} disabled={!!busy} onClick={() => save({ paid: true }, 'paid')} data-testid="mark-paid">Mark as paid without a payment</BusyButton>}
            </div>
          </Panel>
        </div>
      )}
      <Panel title="Payments of this company" flush>
        {payments.length ? <PaymentTable rows={payments} onChanged={reload} /> : <Empty title="No payment yet">When they pay, record it here.</Empty>}
      </Panel>
      {paying && <RecordPayment company={{ ...c, plan: c.plan.name, price: c.plan.price }} onClose={() => setPaying(false)} onSaved={() => { setPaying(false); reload(); }} />}
    </div>
  );
}

function History({ company, notes, activity, reload }) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const add = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await api.post(`${companyPath(company)}/notes`, { text });
      setText('');
      reload();
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title="Notes" about="Calls and promises, for your own team. The company does not see them." flush>
        <form onSubmit={add} className="space-y-2 border-b border-border p-5">
          <Textarea aria-label="New note" rows={2} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} placeholder="Called the owner: will pay on Monday" data-testid="note-text" />
          <div className="flex justify-end"><BusyButton type="submit" size="sm" busy={busy} disabled={!text.trim()} data-testid="add-note">Add note</BusyButton></div>
        </form>
        {!notes.length ? <p className="px-5 py-4 text-sm text-muted-foreground">No notes yet.</p> : (
          <ol className="divide-y divide-border">
            {notes.map((n) => (
              <li key={n.note_id} className="px-5 py-3 text-sm" data-testid="note"><p className="whitespace-pre-wrap break-words">{n.text}</p><p className="mt-1 text-xs text-muted-foreground">{n.admin_name} · {dateText(n.at)}</p></li>
            ))}
          </ol>
        )}
      </Panel>
      <Panel title="History" about="What Drawlead changed for this company." flush><ActivityList rows={activity} /></Panel>
    </div>
  );
}
