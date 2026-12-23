/** One project in the Client Portal: overview, payments, final estimate, additional costs, progress and vendor payments. */
import { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, CalendarClock, Check, CheckCircle2, Circle, Clock, Copy, Mail, MessageCircle, Phone, Printer, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { SummaryBar } from '@/components/SummaryCard';
import { cn } from '@/lib/utils';
import { Empty, Field, Figure, Figures, Loaded, Modal, Notice, Page, Panel, Pill, Segments, Table } from '@/presale/ui';
import { BusyButton, Facts } from '@/presale/kit';
import { count, dateText, rupees, rupeesExact, stampDate } from '../lib';
import { ADDITION, ESTIMATE, PRECON, PROJECT, STAGE, TRANSFER, api, useAction, useLoad, usePortal } from './portal';

const Tag = ({ map, value }) => <Pill tone={map[value]?.[1]}>{map[value]?.[0] || value}</Pill>;
const late = 'text-[#B42318] dark:text-[#FDA29B]';

export default function ProjectPage() {
  const { projectId } = useParams();
  const { projects, refresh } = usePortal();
  const state = useLoad(`/projects/${projectId}`);
  const reload = async () => { await state.reload(); await refresh(); };
  return (
    <Loaded state={state}>
      {(data) => <Project data={data} reload={reload} many={projects.length > 1} />}
    </Loaded>
  );
}

function Project({ data, reload, many }) {
  const { project, sections } = data;
  const [params, setParams] = useSearchParams();
  const waitingAdditions = (data.additions || []).filter((a) => a.status === 'pending_client');
  const tabs = [
    ['overview', 'Overview'],
    sections.payments && ['payments', 'Payments'],
    sections.estimates && data.estimate && ['estimate', sections.estimates, data.estimate.can_answer ? 1 : 0],
    sections.additions && data.additions?.length > 0 && ['additions', sections.additions, waitingAdditions.length],
    sections.precon && data.precon?.length > 0 && ['progress', sections.precon],
    sections.transfers && data.transfers?.length > 0 && ['vendors', 'Vendor payments', data.transfers.filter((t) => t.status === 'to_pay').length],
  ].filter(Boolean);
  const tab = tabs.some(([key]) => key === params.get('tab')) ? params.get('tab') : 'overview';
  const open = (key) => setParams(key === 'overview' ? {} : { tab: key }, { replace: true });
  useEffect(() => { document.title = `${project.name} | Client portal`; }, [project.name]);
  return (
    <Page
      title={project.name}
      about={[project.code, project.location].filter(Boolean).join(' · ')}
      actions={<Tag map={PROJECT} value={project.status} />}
    >
      {many && <Link to="/" className="-mt-3 mb-4 inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" /> All my projects</Link>}
      <div className="space-y-3">
        {data.estimate?.can_answer && tab !== 'estimate' && (
          <Notice tone="wait" title={`Your ${sections.estimates.toLowerCase()} is ready`} data-testid="portal-estimate-waiting"
            action={<Button size="sm" onClick={() => open('estimate')}>Review it</Button>}>
            Look through it, then accept it or tell us what to change.
          </Notice>
        )}
        {waitingAdditions.length > 0 && tab !== 'additions' && (
          <Notice tone="wait" title={`${waitingAdditions.length} additional cost${waitingAdditions.length === 1 ? '' : 's'} need${waitingAdditions.length === 1 ? 's' : ''} your answer`}
            action={<Button size="sm" onClick={() => open('additions')}>Answer</Button>}>
            {rupees(waitingAdditions.reduce((s, a) => s + a.amount, 0))} of work outside the agreed scope.
          </Notice>
        )}
      </div>
      <Segments items={tabs} value={tab} onChange={open} className="my-5" />
      {tab === 'overview' && <Overview data={data} onOpen={open} />}
      {tab === 'payments' && <Payments data={data} />}
      {tab === 'estimate' && <Estimate project={project} estimate={data.estimate} title={sections.estimates} reload={reload} />}
      {tab === 'additions' && <Additions rows={data.additions} reload={reload} />}
      {tab === 'progress' && <Progress rows={data.precon} />}
      {tab === 'vendors' && <Vendors rows={data.transfers} />}
    </Page>
  );
}

// ==================== Overview ====================

const digits = (phone) => (phone || '').replace(/\D/g, '');
const whatsapp = (phone) => { const d = digits(phone); return `https://wa.me/${d.length === 10 ? `91${d}` : d}`; };

function Overview({ data, onOpen }) {
  const { project, money, contact, sections } = data;
  const { company } = usePortal();
  const share = money.billed ? Math.min(100, Math.round((money.paid / money.billed) * 100)) : 0;
  const next = money.next;
  return (
    <div className="space-y-4">
      <Figures>
        <Figure label="Project value" value={rupees(money.value)} />
        <Figure label="Paid" value={rupees(money.paid)} note={money.billed ? `${share}% of the schedule` : undefined} />
        <Figure label="Balance" value={rupees(money.balance)} tone={money.overdue > 0 ? 'bad' : undefined} note={money.overdue > 0 ? `${rupees(money.overdue)} overdue` : undefined} />
      </Figures>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div className="space-y-4">
          {sections.payments && (
            <Panel title="Next payment" actions={<Button variant="outline" size="sm" onClick={() => onOpen('payments')}>All payments</Button>}>
              {next ? (
                <div className="flex flex-wrap items-center justify-between gap-3" data-testid="portal-next-payment">
                  <div className="min-w-0">
                    <p className="font-semibold">{next.name}</p>
                    <p className={cn('text-sm', next.state === 'overdue' ? late : 'text-muted-foreground')}>
                      {next.due_date ? `${next.state === 'overdue' ? 'Was due' : 'Due'} ${dateText(next.due_date)}` : 'Date to be confirmed'}
                      {next.received > 0 ? ` · ${rupees(next.received)} paid` : ''}
                    </p>
                  </div>
                  <p className="text-2xl font-semibold tabular-nums">{rupees(next.balance)}</p>
                </div>
              ) : <p className="text-sm text-muted-foreground">Nothing is due. Every payment on the schedule is paid.</p>}
              {money.billed > 0 && <div className="mt-4"><SummaryBar pct={share} /></div>}
            </Panel>
          )}
          <Panel title="Your project">
            <Facts items={[
              ['Project code', project.code],
              ['Location', project.location],
              ['Building type', project.building_type],
              ['Package', project.package],
              ['Built-up area', project.sqft ? `${count(project.sqft)} sq.ft` : ''],
              ['Start', project.start_date && dateText(project.start_date)],
              ['Handover', project.handover_date && dateText(project.handover_date)],
            ]} />
          </Panel>
        </div>
        <Panel title="Your contact" about={contact ? `At ${company.name}` : undefined}>
          {contact ? (
            <div className="space-y-3">
              <p className="font-semibold" data-testid="portal-contact">{contact.name}</p>
              <div className="flex flex-wrap gap-2">
                {contact.phone && <Button asChild variant="outline" size="sm"><a href={`tel:${digits(contact.phone)}`}><Phone /> Call</a></Button>}
                {contact.phone && <Button asChild variant="outline" size="sm"><a href={whatsapp(contact.phone)} target="_blank" rel="noreferrer"><MessageCircle /> WhatsApp</a></Button>}
                {contact.email && <Button asChild variant="outline" size="sm"><a href={`mailto:${contact.email}`}><Mail /> Email</a></Button>}
              </div>
            </div>
          ) : (
            <div className="space-y-2 text-sm">
              <p className="font-semibold">{company.name}</p>
              {company.phone && <p><a className="text-primary-strong hover:underline" href={`tel:${digits(company.phone)}`}>{company.phone}</a></p>}
              {company.email && <p><a className="text-primary-strong hover:underline" href={`mailto:${company.email}`}>{company.email}</a></p>}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}

// ==================== Payments ====================

function Payments({ data }) {
  const { stages = [], payments = [], money } = data;
  return (
    <div className="space-y-4">
      <Panel title="Payment schedule" about={`${rupees(money.paid)} paid of ${rupees(money.billed)}.`} flush>
        {!stages.length ? <Empty title="The schedule is not ready yet" /> : (
          <ul className="divide-y divide-border" data-testid="portal-stages">
            {stages.map((s, i) => (
              <li key={s.stage_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
                <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold', s.state === 'paid' ? 'bg-[#ECFDF3] text-[#067647] dark:bg-[#067647]/20 dark:text-[#75E0A7]' : 'bg-muted text-muted-foreground')}>
                  {s.state === 'paid' ? <Check className="h-4 w-4" /> : i + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{s.name}{s.extra && <span className="ml-2 text-xs font-normal text-muted-foreground">Additional work</span>}</p>
                  <p className={cn('text-sm', s.state === 'overdue' ? late : 'text-muted-foreground')}>
                    {s.due_date ? `Due ${dateText(s.due_date)}` : 'Date to be confirmed'}
                    {s.state === 'partly_paid' ? ` · ${rupees(s.received)} paid, ${rupees(s.balance)} left` : ''}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span className="font-semibold tabular-nums">{rupees(s.amount)}</span>
                  <Tag map={STAGE} value={s.state} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel title="What you paid" about="Payments being verified are counted once the accounts team confirms them." flush>
        {!payments.length ? <Empty title="No payment yet" /> : (
          <Table>
            <thead><tr><th>Date</th><th>For</th><th>How</th><th className="text-right">Amount</th><th>Status</th></tr></thead>
            <tbody>
              {payments.map((r) => (
                <tr key={r.receipt_id}>
                  <td className="whitespace-nowrap">{dateText(r.paid_on)}</td>
                  <td><span className="block">{r.stage_name || '–'}</span><span className="block text-xs text-muted-foreground">{r.number}</span></td>
                  <td><span className="block">{r.mode}</span>{r.reference && <span className="block text-xs text-muted-foreground">{r.reference}</span>}</td>
                  <td className="text-right font-medium tabular-nums">{rupees(r.amount)}</td>
                  <td><Pill tone={r.status === 'Received' ? 'good' : 'info'}>{r.status}</Pill></td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
    </div>
  );
}

// ==================== Final estimate ====================

const KINDS = [['scope', 'Scope of work'], ['addition', 'Additions'], ['deduction', 'Deductions']];

function Estimate({ project, estimate, title, reload }) {
  const [box, setBox] = useState(null); // 'accept' | 'changes'
  const [text, setText] = useState('');
  const [run, busy] = useAction();
  if (estimate.status === 'in_progress') {
    return <Panel><Empty title={`Your ${title.toLowerCase()} is being prepared`}>We will let you know as soon as it is ready for you to see.</Empty></Panel>;
  }
  const t = estimate.totals || {};
  const answer = () => run(async () => {
    await api.post(`/projects/${project.project_id}/estimate/answer`, { revision: estimate.revision, accept: box === 'accept', text: text.trim() });
    setBox(null);
    setText('');
    await reload();
  }, box === 'accept' ? 'Thank you. We will confirm it shortly.' : 'Thank you. We will send you a new revision.');
  const last = estimate.answers?.filter((a) => a.revision === estimate.revision).at(-1);
  return (
    <div className="space-y-4 print:space-y-2">
      {estimate.can_answer ? (
        <Notice tone="wait" title="Waiting for your answer" className="print:hidden"
          action={(
            <div className="flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => setBox('changes')} data-testid="portal-estimate-changes">Ask for changes</Button>
              <Button onClick={() => setBox('accept')} data-testid="portal-estimate-accept"><Check /> Accept</Button>
            </div>
          )}>
          Please check every line. Accept it if it is right, or tell us what to change.
        </Notice>
      ) : estimate.status === 'feedback_received' && (
        <Notice tone="info" className="print:hidden" title={last?.accepted ? 'You accepted this estimate' : 'We have your answer'}>
          {last?.accepted ? 'We will confirm it shortly.' : 'We are working on it and will send you a new revision.'}
        </Notice>
      )}
      <Panel
        title={`${title}${estimate.number ? ` ${estimate.number}` : ''}`}
        about={`Revision ${estimate.revision}${estimate.sent_to_client_at ? ` · sent ${stampDate(estimate.sent_to_client_at)}` : ''}`}
        actions={<><Tag map={ESTIMATE} value={estimate.status} /><Button variant="ghost" size="icon" className="print:hidden" onClick={() => window.print()} aria-label="Print"><Printer /></Button></>}
        flush
      >
        <Table>
          <thead><tr><th>Item</th><th className="text-right">Qty</th><th className="text-right">Rate</th><th className="text-right">Amount</th></tr></thead>
          {KINDS.map(([kind, name]) => {
            const items = (estimate.items || []).filter((i) => i.kind === kind);
            if (!items.length) return null;
            return (
              <tbody key={kind}>
                <tr className="bg-muted/40"><td colSpan={4} className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{name}</td></tr>
                {items.map((i) => (
                  <tr key={i.item_id}>
                    <td className="min-w-[12rem]">{i.description}</td>
                    <td className="whitespace-nowrap text-right tabular-nums">{count(i.qty)}{i.unit ? ` ${i.unit}` : ''}</td>
                    <td className="whitespace-nowrap text-right tabular-nums">{rupeesExact(i.rate)}</td>
                    <td className="whitespace-nowrap text-right font-medium tabular-nums">{kind === 'deduction' ? '−' : ''}{rupeesExact(i.amount)}</td>
                  </tr>
                ))}
              </tbody>
            );
          })}
        </Table>
        <dl className="space-y-1.5 border-t border-border px-5 py-4 text-sm">
          {[['Scope of work', t.scope], t.additions ? ['Additions', t.additions] : null, t.deductions ? ['Deductions', -t.deductions] : null,
            ['Subtotal', t.subtotal], estimate.gst_pct ? [`GST (${estimate.gst_pct}%)`, t.gst] : null].filter(Boolean).map(([name, value]) => (
            <div key={name} className="flex justify-between gap-4"><dt className="text-muted-foreground">{name}</dt><dd className="tabular-nums">{value < 0 ? `−${rupeesExact(-value)}` : rupeesExact(value)}</dd></div>
          ))}
          <div className="flex justify-between gap-4 border-t border-border pt-2 text-base font-semibold"><dt>Total</dt><dd className="tabular-nums" data-testid="portal-estimate-total">{rupeesExact(t.grand)}</dd></div>
        </dl>
        {estimate.notes && <p className="whitespace-pre-line border-t border-border px-5 py-4 text-sm text-muted-foreground">{estimate.notes}</p>}
      </Panel>
      {estimate.answers?.length > 0 && (
        <Panel title="Your answers" className="print:hidden">
          <ul className="space-y-3">
            {[...estimate.answers].reverse().map((a, n) => (
              <li key={n} className="text-sm">
                <p className="text-xs text-muted-foreground">Revision {a.revision} · {stampDate(a.at)}{a.accepted ? ' · accepted' : ''}</p>
                <p className="whitespace-pre-line">{a.text}</p>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <Modal open={!!box} onClose={() => { setBox(null); setText(''); }}
        title={box === 'accept' ? `Accept revision ${estimate.revision}?` : 'What would you like changed?'}
        about={box === 'accept' ? `Total ${rupeesExact(t.grand)}. We confirm it, and the payment schedule follows this total.` : 'We prepare a new revision with your changes.'}
        footer={<><Button variant="outline" onClick={() => setBox(null)}>Cancel</Button><BusyButton busy={busy} disabled={box === 'changes' && !text.trim()} onClick={answer} data-testid="portal-estimate-send">{box === 'accept' ? 'Accept estimate' : 'Send'}</BusyButton></>}>
        <Field label={box === 'accept' ? 'A note (optional)' : 'Your changes'} htmlFor="answer-text" required={box === 'changes'}>
          <Textarea id="answer-text" rows={4} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} autoFocus data-testid="portal-estimate-text" />
        </Field>
      </Modal>
    </div>
  );
}

// ==================== Additional costs ====================

function Additions({ rows, reload }) {
  const [box, setBox] = useState(null); // { row, approved }
  const [note, setNote] = useState('');
  const [run, busy] = useAction();
  const answer = () => run(async () => {
    await api.post(`/additions/${box.row.addition_id}/answer`, { approved: box.approved, note: note.trim() });
    setBox(null);
    setNote('');
    await reload();
  }, box?.approved ? 'Thank you. It will be added to your payments.' : 'Thank you. We have your answer.');
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">Work outside the agreed scope. Nothing is charged until you agree to it.</p>
      {rows.map((a) => (
        <Panel key={a.addition_id} data-testid={`portal-addition-${a.addition_id}`}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-xs text-muted-foreground">{a.number} · added {stampDate(a.created_at)}</p>
              <p className="mt-0.5 font-semibold">{a.title}</p>
              {a.description && <p className="mt-1 whitespace-pre-line text-sm text-muted-foreground">{a.description}</p>}
              {a.due_date && <p className="mt-1 text-sm text-muted-foreground">To be paid by {dateText(a.due_date)}</p>}
            </div>
            <div className="text-right">
              <p className="text-xl font-semibold tabular-nums">{rupees(a.amount)}</p>
              <div className="mt-1"><Tag map={ADDITION} value={a.status} /></div>
            </div>
          </div>
          {a.status === 'pending_client' && (
            <div className="mt-4 flex flex-wrap justify-end gap-2 border-t border-border pt-4">
              <Button variant="outline" onClick={() => setBox({ row: a, approved: false })} data-testid="portal-addition-decline"><X /> Decline</Button>
              <Button onClick={() => setBox({ row: a, approved: true })} data-testid="portal-addition-agree"><Check /> Agree</Button>
            </div>
          )}
        </Panel>
      ))}
      <Modal open={!!box} onClose={() => { setBox(null); setNote(''); }}
        title={box?.approved ? `Agree to ${box?.row.title}?` : `Decline ${box?.row.title}?`}
        about={box?.approved ? `${rupees(box?.row.amount)} is added to your payment schedule once it is confirmed.` : 'The work is not done and nothing is charged.'}
        footer={<><Button variant="outline" onClick={() => setBox(null)}>Cancel</Button><BusyButton busy={busy} variant={box?.approved ? 'default' : 'destructive'} onClick={answer} data-testid="portal-addition-send">{box?.approved ? 'Agree' : 'Decline'}</BusyButton></>}>
        <Field label={box?.approved ? 'A note (optional)' : 'Why? (optional)'} htmlFor="addition-note">
          <Textarea id="addition-note" rows={3} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </Modal>
    </div>
  );
}

// ==================== Pre-construction ====================

function Progress({ rows }) {
  const done = rows.filter((r) => r.status === 'completed').length;
  const Icon = { completed: CheckCircle2, scheduled: Clock, pending: Circle };
  return (
    <Panel title="Before the work starts" about={`${done} of ${rows.length} done.`} flush>
      <div className="px-5 pt-4"><SummaryBar pct={rows.length ? Math.round((done / rows.length) * 100) : 0} /></div>
      <ul className="divide-y divide-border" data-testid="portal-precon">
        {rows.map((r) => {
          const I = Icon[r.status] || Circle;
          return (
            <li key={r.key} className="flex items-center gap-3 px-5 py-3.5">
              <I className={cn('h-5 w-5 shrink-0', r.status === 'completed' ? 'text-[#12B76A]' : r.status === 'scheduled' ? 'text-[#2E90FA]' : 'text-muted-foreground')} />
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{r.label}</span>
                {r.status === 'scheduled' && r.scheduled_on && <span className="flex items-center gap-1 text-sm text-muted-foreground"><CalendarClock className="h-3.5 w-3.5" /> {dateText(r.scheduled_on)}</span>}
                {r.status === 'completed' && r.completed_at && <span className="block text-sm text-muted-foreground">Done {stampDate(r.completed_at)}</span>}
              </span>
              <Tag map={PRECON} value={r.status} />
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

// ==================== Paying vendors directly ====================

function CopyLine({ name, value }) {
  if (!value) return null;
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); toast.success(`${name} copied`); } catch { toast.error('Could not copy. Please select it instead.'); }
  };
  return (
    <div className="flex items-center justify-between gap-3 py-1">
      <span className="min-w-0"><span className="block text-xs text-muted-foreground">{name}</span><span className="block break-all font-mono text-sm">{value}</span></span>
      <Button variant="ghost" size="icon" onClick={copy} aria-label={`Copy the ${name.toLowerCase()}`}><Copy /></Button>
    </div>
  );
}

function Vendors({ rows }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">Payments you make straight to a vendor for material or labour. They count as paid to us once the accounts team confirms them.</p>
      {rows.map((t) => (
        <Panel key={t.dt_id}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-xs text-muted-foreground">{t.number} · {stampDate(t.created_at)}</p>
              <p className="mt-0.5 font-semibold">Pay {t.vendor_name}</p>
              <p className="text-sm text-muted-foreground">{t.title}</p>
            </div>
            <div className="text-right">
              <p className="text-xl font-semibold tabular-nums">{rupees(t.amount)}</p>
              <div className="mt-1"><Tag map={TRANSFER} value={t.status} /></div>
            </div>
          </div>
          {t.bank && (
            <div className="mt-4 rounded-xl border border-border px-4 py-2">
              <CopyLine name="Account number" value={t.bank.account_number} />
              <CopyLine name="IFSC" value={t.bank.ifsc} />
              <CopyLine name="UPI id" value={t.bank.upi_id} />
              {(t.bank.bank_name || t.bank.branch) && <p className="py-1 text-sm text-muted-foreground">{[t.bank.bank_name, t.bank.branch].filter(Boolean).join(', ')}</p>}
              <p className="py-1 text-xs text-muted-foreground">After paying, tell your contact the amount and the transaction reference.</p>
            </div>
          )}
        </Panel>
      ))}
    </div>
  );
}
