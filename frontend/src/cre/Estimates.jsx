/** Final Estimate: the list with its status cards (as on the ERP's CRE board), and one estimate. */
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, CheckCircle2, Clock, Copy, Eye, FileText, MessageSquare, PencilRuler, Phone, Plus, RefreshCw, Save, Send, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';
import { Choice, Empty, Field, Loaded, Notice, NumberBox, Page, Panel, Pill, Table } from '@/presale/ui';
import { BusyButton, Facts, SearchBox } from '@/presale/kit';
import { FE_STATUS, ROOT, api, dateText, rupees, stampDate, useAction, useLoad, useSlow, when } from './lib';
import { Status, StatusCards, TextDialog } from './kit';
import { useSession } from './session';

const TITLES = {
  draft: ['Draft @ Planning', 'Projects whose final estimate Planning is preparing.'],
  awaiting: ['Awaiting You', 'Planning has prepared the Final Estimate. Approve directly or send a Review back to Planning.'],
  in_revision: ['In Revision @ Planning', 'Reviews you sent back. Planning works on them and sends a new revision.'],
  sent_to_client: ['Sent to Client', 'The client has the read-only link. Record their feedback, approve, or send a review.'],
  approved: ['Approved', 'Approved Final Estimates. Use Revision to request changes after approval.'],
  all: ['All', 'Every final estimate that has left Planning.'],
};
const IN_FLIGHT = ['pending_cre_review', 'review_pending', 'pending_client_review', 'feedback_received'];
const BORDER = { approved: 'border-l-4 border-l-[#12B76A] bg-[#ECFDF3]/40 dark:bg-[#067647]/10', pending_cre_review: 'border-l-4 border-l-violet-400', pending_client_review: 'border-l-4 border-l-blue-400', feedback_received: 'border-l-4 border-l-orange-400', review_pending: 'border-l-4 border-l-amber-400' };

export const publicLink = (token) => `${window.location.origin}${ROOT}/estimate/${token}`;

function useEstimateActions(reload) {
  const [run, busy] = useAction();
  const [box, setBox] = useState(null); // { kind: 'review' | 'revision' | 'feedback', project }
  const act = (project, path, body, done) => run(async () => { const { data } = await api.post(`/estimates/${project.project_id}/${path}`, body); await reload(); return data; }, done);
  const dialog = box && (
    <TextDialog open busy={busy} onClose={() => setBox(null)}
      title={{ review: `Review for ${box.project.name}`, revision: `Revision for ${box.project.name}`, feedback: `Client feedback: ${box.project.name}` }[box.kind]}
      about={{ review: 'It goes back to Planning, who send a new revision.', revision: 'The approved estimate goes back to Planning for a new revision.', feedback: 'What the client said about the estimate.' }[box.kind]}
      label={{ review: 'What must change', revision: 'What must change, and why', feedback: 'Their feedback' }[box.kind]}
      yes={{ review: 'Send review', revision: 'Request revision', feedback: 'Save' }[box.kind]}
      onSave={async (text) => { const ok = await act(box.project, box.kind, { text }, { review: 'Review sent to Planning', revision: 'Revision requested', feedback: 'Feedback saved' }[box.kind]); if (ok) setBox(null); return ok; }} />
  );
  return { act, busy, setBox, dialog };
}

export default function Estimates() {
  const { can } = useSession();
  const go = useNavigate();
  const [params, setParams] = useSearchParams();
  const view = params.get('view') || (can('estimates.approve') || !can('estimates.prepare') ? 'awaiting' : 'draft');
  const [text, setText] = useState('');
  const search = useSlow(text);
  const state = useLoad('/estimates', { view, search });
  const { act, busy, setBox, dialog } = useEstimateActions(state.reload);
  const counts = state.data?.counts || {};
  const cards = [
    can('estimates.prepare') && ['draft', 'Draft @ Planning', counts.draft, PencilRuler, 'neutral'],
    ['awaiting', 'Awaiting You', counts.awaiting, Clock, 'violet'],
    ['in_revision', 'In Revision @ Planning', counts.in_revision, RefreshCw, 'warning'],
    ['sent_to_client', 'Sent to Client', counts.sent_to_client, Send, 'info'],
    ['approved', 'Approved', counts.approved, CheckCircle2, 'positive'],
    ['all', 'All', counts.all, FileText, 'neutral'],
  ].filter(Boolean);
  const [title, about] = TITLES[view];
  return (
    <Page title="Final Estimate" about="Planning prepares the final estimate of each project; CRE approves it, sends a review back, or shares it with the client."
      className="max-w-7xl" actions={<SearchBox value={text} onChange={setText} placeholder="Project, client or code" />}>
      <StatusCards items={cards} value={view} onChange={(v) => setParams({ view: v })} className={cards.length > 5 ? 'lg:grid-cols-6' : 'lg:grid-cols-5'} />
      <Panel flush className="mt-5" title={<span className="flex items-center gap-2"><FileText className="h-4 w-4 text-primary" />Final Estimate — {title}</span>} about={about}>
        <Loaded state={state}>
          {({ rows }) => (rows.length ? (
            <ul className="divide-y divide-border">
              {rows.map((p) => {
                const fe = p.fe;
                return (
                  <li key={p.project_id} className={cn('p-4 transition-colors hover:bg-muted/40', BORDER[fe.status])} data-testid={`fe-project-${p.project_id}`}>
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="mb-2 flex flex-wrap items-center gap-2">
                          <span className="rounded bg-violet-100 px-2 py-0.5 font-mono text-xs text-violet-800 dark:bg-violet-500/15 dark:text-violet-200">{p.code}</span>
                          <Pill>Rev {fe.revision || 0}</Pill>
                          <h3 className="font-semibold">{p.name}</h3>
                          <Status map={FE_STATUS} value={fe.status} />
                          {fe.reviews > 0 && <Pill tone="wait"><MessageSquare className="h-3 w-3" /> {fe.reviews} review{fe.reviews > 1 ? 's' : ''}</Pill>}
                        </div>
                        <div className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
                          <div><span className="text-muted-foreground">Client</span><p className="font-medium">{p.client_name}</p></div>
                          <div><span className="text-muted-foreground">Location</span><p>{p.location || '–'}</p></div>
                          <div><span className="text-muted-foreground">Sent to CRE</span><p>{fe.sent_to_cre_at ? stampDate(fe.sent_to_cre_at) : '–'}</p></div>
                          <div><span className="text-muted-foreground">Total</span><p className="font-medium tabular-nums">{fe.totals?.grand ? rupees(fe.totals.grand) : '–'}</p></div>
                        </div>
                        {p.client_phone && <p className="mt-2 flex items-center gap-1 text-xs text-muted-foreground"><Phone className="h-3 w-3" /> {p.client_phone}</p>}
                      </div>
                      <div className="ml-auto flex flex-wrap items-center gap-2">
                        <Button variant="outline" size="sm" onClick={() => go(`/estimates/${p.project_id}`)} data-testid={`fe-view-${p.project_id}`}><Eye /> {can('estimates.prepare') && ['draft', 'review_pending'].includes(fe.status) ? 'Open' : 'View'}</Button>
                        {can('estimates.approve') && fe.status === 'approved' && <Button size="sm" variant="outline" onClick={() => setBox({ kind: 'revision', project: p })} data-testid={`fe-revision-${p.project_id}`}><RefreshCw /> Revision</Button>}
                        {can('estimates.approve') && IN_FLIGHT.includes(fe.status) && (
                          <>
                            <BusyButton size="sm" busy={busy} onClick={() => act(p, 'approve', null, 'Final estimate approved')} data-testid={`fe-approve-${p.project_id}`}><CheckCircle2 /> Approve</BusyButton>
                            <Button size="sm" variant="outline" onClick={() => setBox({ kind: 'review', project: p })} data-testid={`fe-review-${p.project_id}`}><MessageSquare /> Review</Button>
                          </>
                        )}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="px-5 py-14 text-center text-muted-foreground"><FileText className="mx-auto mb-2 h-10 w-10 opacity-50" /><p className="text-sm">No projects in this category</p></div>
          ))}
        </Loaded>
      </Panel>
      {dialog}
    </Page>
  );
}

// ==================== One final estimate ====================

const KINDS = [['scope', 'Scope'], ['addition', 'Addition'], ['deduction', 'Deduction']];
const blank = (kind = 'scope') => ({ item_id: '', kind, description: '', unit: kind === 'scope' ? 'sqft' : 'ls', qty: 1, rate: null });

function totalsOf(items, gst) {
  const sum = (k) => items.filter((i) => i.kind === k).reduce((s, i) => s + (Number(i.qty) || 0) * (Number(i.rate) || 0), 0);
  const subtotal = sum('scope') + sum('addition') - sum('deduction');
  const tax = (subtotal * (Number(gst) || 0)) / 100;
  return { scope: sum('scope'), additions: sum('addition'), deductions: sum('deduction'), subtotal, gst: tax, grand: subtotal + tax };
}

function Totals({ t }) {
  return (
    <dl className="ml-auto w-full max-w-sm space-y-1.5 text-sm">
      {[['Scope', t.scope], ['Additions', t.additions], ['Deductions', -t.deductions], ['Subtotal', t.subtotal], ['GST', t.gst]].map(([k, v]) => (
        <div key={k} className="flex justify-between"><dt className="text-muted-foreground">{k}</dt><dd className="tabular-nums">{rupees(v)}</dd></div>
      ))}
      <div className="flex justify-between border-t border-border pt-2 text-base font-semibold"><dt>Grand total</dt><dd className="tabular-nums" data-testid="fe-grand">{rupees(t.grand)}</dd></div>
    </dl>
  );
}

function Editor({ data, reload }) {
  const fe = data.fe;
  const [items, setItems] = useState(() => (fe.items.length ? fe.items.map((i) => ({ ...i })) : [blank()]));
  const [gst, setGst] = useState(fe.gst_pct || 0);
  const [notes, setNotes] = useState(fe.notes || '');
  const [run, busy] = useAction();
  const t = useMemo(() => totalsOf(items, gst), [items, gst]);
  const put = (i, change) => setItems(items.map((x, n) => (n === i ? { ...x, ...change } : x)));
  const body = () => ({ items: items.filter((i) => i.description.trim()).map(({ item_id, kind, description, unit, qty, rate }) => ({ item_id: item_id || '', kind, description: description.trim(), unit: (unit || '').trim(), qty: Number(qty) || 0, rate: Number(rate) || 0 })), gst_pct: Number(gst) || 0, notes });
  const save = () => run(async () => { await api.put(`/estimates/${data.project_id}`, body()); await reload(); }, 'Saved');
  const send = () => run(async () => { await api.put(`/estimates/${data.project_id}`, body()); await api.post(`/estimates/${data.project_id}/send`, {}); await reload(); }, 'Sent to CRE');
  return (
    <Panel flush title="Items" about="Scope of work, additions and deductions. The grand total becomes the project value when CRE approves."
      actions={<><BusyButton variant="outline" busy={busy} onClick={save} data-testid="fe-save"><Save /> Save</BusyButton><BusyButton busy={busy} onClick={send} data-testid="fe-send"><Send /> {fe.sent_count ? 'Send new revision to CRE' : 'Send to CRE'}</BusyButton></>}>
      <Table className="[&_td]:py-2">
        <thead><tr><th className="w-32">Kind</th><th>Description</th><th className="w-24">Unit</th><th className="w-28 text-right">Qty</th><th className="w-36 text-right">Rate</th><th className="w-36 text-right">Amount</th><th className="w-10"><span className="sr-only">Remove</span></th></tr></thead>
        <tbody>
          {items.map((it, i) => (
            <tr key={it.item_id || `new-${i}`} data-testid={`fe-item-${i}`}>
              <td><Choice aria-label="Kind" value={it.kind} onChange={(v) => put(i, { kind: v })} options={KINDS} /></td>
              <td><Input aria-label="Description" maxLength={500} value={it.description} onChange={(e) => put(i, { description: e.target.value })} placeholder="e.g. RCC framed structure" /></td>
              <td><Input aria-label="Unit" maxLength={20} value={it.unit} onChange={(e) => put(i, { unit: e.target.value })} /></td>
              <td><NumberBox aria-label="Quantity" value={it.qty} onChange={(v) => put(i, { qty: v })} className="text-right" /></td>
              <td><NumberBox aria-label="Rate" prefix="₹" value={it.rate} onChange={(v) => put(i, { rate: v })} className="text-right" /></td>
              <td className={cn('text-right tabular-nums', it.kind === 'deduction' && 'text-[#B42318] dark:text-[#FDA29B]')}>{it.kind === 'deduction' ? '− ' : ''}{rupees((Number(it.qty) || 0) * (Number(it.rate) || 0))}</td>
              <td><Button variant="ghost" size="icon" onClick={() => setItems(items.filter((_, n) => n !== i))} aria-label="Remove"><Trash2 /></Button></td>
            </tr>
          ))}
        </tbody>
      </Table>
      <div className="flex flex-col gap-5 border-t border-border p-5 lg:flex-row">
        <div className="flex-1 space-y-4">
          <div className="flex flex-wrap gap-2">{KINDS.map(([k, n]) => <Button key={k} variant="outline" size="sm" onClick={() => setItems([...items, blank(k)])} disabled={items.length >= 300}><Plus /> {n}</Button>)}</div>
          <div className="grid max-w-md gap-4 sm:grid-cols-[8rem_1fr]">
            <Field label="GST %" htmlFor="fe-gst"><NumberBox id="fe-gst" value={gst} onChange={(v) => setGst(v ?? 0)} /></Field>
            <Field label="Notes" htmlFor="fe-notes"><Textarea id="fe-notes" rows={2} maxLength={4000} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
          </div>
        </div>
        <Totals t={t} />
      </div>
    </Panel>
  );
}

function ReadOnly({ fe }) {
  return (
    <Panel flush title="Items">
      {fe.items.length ? (
        <Table>
          <thead><tr><th>Kind</th><th>Description</th><th>Unit</th><th className="text-right">Qty</th><th className="text-right">Rate</th><th className="text-right">Amount</th></tr></thead>
          <tbody>{fe.items.map((it) => (
            <tr key={it.item_id}><td className="capitalize">{it.kind}</td><td>{it.description}</td><td>{it.unit}</td><td className="text-right tabular-nums">{it.qty}</td><td className="text-right tabular-nums">{rupees(it.rate)}</td>
              <td className={cn('text-right tabular-nums', it.kind === 'deduction' && 'text-[#B42318] dark:text-[#FDA29B]')}>{it.kind === 'deduction' ? '− ' : ''}{rupees(it.amount)}</td></tr>
          ))}</tbody>
        </Table>
      ) : <Empty title="No items yet">Planning has not added items.</Empty>}
      <div className="border-t border-border p-5">{fe.notes && <p className="mb-4 whitespace-pre-line text-sm text-muted-foreground">{fe.notes}</p>}<Totals t={fe.totals} /></div>
    </Panel>
  );
}

export function EstimatePage() {
  const { projectId } = useParams();
  const { can } = useSession();
  const state = useLoad(`/estimates/${projectId}`);
  const { act, busy, setBox, dialog } = useEstimateActions(state.reload);
  const [copied, setCopied] = useState(false);
  useEffect(() => { if (copied) { const t = setTimeout(() => setCopied(false), 2000); return () => clearTimeout(t); } return undefined; }, [copied]);
  return (
    <Loaded state={state}>
      {(d) => {
        const fe = d.fe;
        const editing = can('estimates.prepare') && ['draft', 'review_pending'].includes(fe.status);
        const approver = can('estimates.approve');
        const latestReview = [...(fe.reviews || [])].reverse()[0];
        const copy = (token) => { navigator.clipboard?.writeText(publicLink(token)); setCopied(true); };
        return (
          <Page title={`${d.name}`} className="max-w-7xl"
            about={<span className="flex flex-wrap items-center gap-2"><Link to="/estimates" className="inline-flex items-center gap-1 text-primary-strong hover:underline"><ArrowLeft className="h-3.5 w-3.5" />Final Estimate</Link><span>·</span><span>{d.code} · {d.client_name}</span></span>}
            actions={(
              <>
                <Status map={FE_STATUS} value={fe.status} />
                {approver && IN_FLIGHT.includes(fe.status) && <BusyButton busy={busy} onClick={() => act(d, 'approve', null, 'Final estimate approved')} data-testid="fe-approve"><CheckCircle2 /> Approve</BusyButton>}
                {approver && IN_FLIGHT.includes(fe.status) && <Button variant="outline" onClick={() => setBox({ kind: 'review', project: d })} data-testid="fe-review"><MessageSquare /> Review</Button>}
                {approver && ['pending_cre_review', 'feedback_received', 'pending_client_review'].includes(fe.status) && (
                  <BusyButton variant="outline" busy={busy} onClick={async () => { const r = await act(d, 'send-to-client', null, 'Client link ready'); if (r?.public_token) copy(r.public_token); }} data-testid="fe-send-client"><Send /> {fe.status === 'pending_client_review' ? 'Resend to client' : 'Send to client'}</BusyButton>
                )}
                {approver && fe.status === 'pending_client_review' && <Button variant="outline" onClick={() => setBox({ kind: 'feedback', project: d })}><MessageSquare /> Client feedback</Button>}
                {approver && fe.status === 'approved' && <Button variant="outline" onClick={() => setBox({ kind: 'revision', project: d })} data-testid="fe-revision"><RefreshCw /> Revision</Button>}
              </>
            )}>
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
              <div className="min-w-0 space-y-5">
                {fe.status === 'review_pending' && latestReview && <Notice tone="wait" title={`Review #${latestReview.review_no} from ${latestReview.by_name}`}>{latestReview.text}</Notice>}
                {d.public_token && ['pending_client_review', 'feedback_received', 'approved'].includes(fe.status) && (
                  <Notice tone="info" title="Client link" action={<Button size="sm" variant="outline" onClick={() => copy(d.public_token)}><Copy /> {copied ? 'Copied' : 'Copy link'}</Button>}>
                    <span className="break-all">{publicLink(d.public_token)}</span>
                  </Notice>
                )}
                {editing ? <Editor key={fe.updated_at || 'new'} data={d} reload={state.reload} /> : <ReadOnly fe={fe} />}
              </div>
              <div className="space-y-5">
                <Panel title="About"><Facts className="sm:grid-cols-1" items={[['Number', fe.number || 'Given when first sent'], ['Revision', `Rev ${fe.revision || 0}`], ['Planner', d.planner_name], ['CRE', d.cre_name], ['Project value', rupees(d.total_value)], ['Sent to CRE', fe.sent_to_cre_at && when(fe.sent_to_cre_at)], ['Sent to client', fe.sent_to_client_at && when(fe.sent_to_client_at)], ['Approved', fe.approved_at && `${when(fe.approved_at)} by ${fe.approved_by_name}`]]} /></Panel>
                {(fe.reviews?.length > 0 || fe.feedback?.length > 0) && (
                  <Panel title="Reviews and feedback">
                    <ol className="space-y-3 text-sm">
                      {[...(fe.reviews || []).map((r) => ({ ...r, who: r.kind === 'post_approval_revision' ? 'Revision' : `Review #${r.review_no}` })), ...(fe.feedback || []).map((f) => ({ ...f, who: 'Client feedback' }))]
                        .sort((a, b) => (a.at < b.at ? 1 : -1)).map((r) => (
                          <li key={`${r.who}-${r.at}`} className="rounded-lg bg-muted/50 p-3"><p className="text-xs text-muted-foreground">{r.who} · Rev {r.revision} · {r.by_name} · {when(r.at)}</p><p className="mt-1 whitespace-pre-line">{r.text}</p></li>
                        ))}
                    </ol>
                  </Panel>
                )}
                <Panel title="History">
                  {fe.history?.length ? (
                    <ol className="space-y-2.5 text-sm">{[...fe.history].reverse().map((h) => <li key={`${h.action}-${h.at}`}><span className="font-medium capitalize">{h.action.replace(/_/g, ' ')}</span> <span className="text-muted-foreground">· Rev {h.revision} · {h.by_name} · {dateText(h.at)}</span></li>)}</ol>
                  ) : <p className="text-sm text-muted-foreground">Nothing has happened yet.</p>}
                </Panel>
              </div>
            </div>
            {dialog}
          </Page>
        );
      }}
    </Loaded>
  );
}

// ==================== The client's read-only page, without signing in ====================

export function PublicEstimate() {
  const { token } = useParams();
  const state = useLoad(`/public/estimates/${token}`);
  useEffect(() => { document.title = 'Final estimate'; }, []);
  return (
    <div className="presale-frame min-h-screen px-4 py-8 sm:px-8">
      <div className="mx-auto max-w-4xl">
        <Loaded state={state}>
          {(d) => (
            <div className="space-y-5">
              <div className="rounded-3xl border border-border bg-card p-6">
                <p className="text-sm text-muted-foreground">{d.company.name}{d.company.phone ? ` · ${d.company.phone}` : ''}</p>
                <h1 className="mt-1 text-2xl font-semibold tracking-tight">Final estimate {d.fe.number} · Rev {d.fe.revision}</h1>
                <p className="mt-1 text-sm">{d.project.name} for {d.project.client_name}{d.project.location ? `, ${d.project.location}` : ''}</p>
                {d.fe.status === 'approved' && <Pill tone="good" className="mt-3">Approved</Pill>}
              </div>
              <ReadOnly fe={d.fe} />
              <p className="text-center text-xs text-muted-foreground">Questions? Please contact {d.company.name}{d.company.email ? ` at ${d.company.email}` : ''}.</p>
            </div>
          )}
        </Loaded>
      </div>
    </div>
  );
}
