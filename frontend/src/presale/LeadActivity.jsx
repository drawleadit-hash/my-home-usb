/** Follow-ups: plan, finish, change. And the timeline of a lead. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { CalendarPlus, CheckCheck, CircleDot, Mail, MessageCircle, Pencil, Phone, StickyNote, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Empty, Field, Loaded, Modal, Panel, Pill } from './ui';
import { FOLLOW_KINDS, FOLLOW_KINDS_ON, ago, api, fromBox, inDays, nameOf, toBox, useAction, useLoad, when } from './lib';
import { BusyButton, Check, Pager } from './kit';
import { usePeople, useSession } from './session';

const Kind = ({ value, onChange, id = 'kind' }) => <Field label="How" htmlFor={id}><Choice id={id} value={value} onChange={onChange} options={FOLLOW_KINDS_ON.some(([k]) => k === value) ? FOLLOW_KINDS_ON : [...FOLLOW_KINDS_ON, ...FOLLOW_KINDS.filter(([k]) => k === value)]} /></Field>;
const Due = ({ value, onChange, id = 'due' }) => <Field label="When" htmlFor={id} required><Input id={id} type="datetime-local" required value={value} onChange={(e) => onChange(e.target.value)} /></Field>;

/** Plan a follow-up, or change one when `followup` is given. */
export function FollowUpForm({ leadId, followup, onClose, onSaved }) {
  const { user } = useSession();
  const people = usePeople('followups.manage');
  const [form, setForm] = useState(followup
    ? { kind: followup.kind, due_at: toBox(followup.due_at), assigned_to: followup.assigned_to, notes: followup.notes }
    : { kind: 'call', due_at: inDays(1), assigned_to: user.user_id, notes: '' });
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = () => run(async () => {
    const body = { ...form, due_at: fromBox(form.due_at) };
    if (followup) await api.patch(`/followups/${followup.followup_id}`, body); else await api.post(`/leads/${leadId}/followups`, body);
    await onSaved();
  }, followup ? 'Follow-up changed' : 'Follow-up planned');
  const cancel = () => run(async () => { await api.patch(`/followups/${followup.followup_id}`, { cancel: true }); await onSaved(); }, 'Follow-up cancelled');
  return (
    <Modal
      open
      onClose={onClose}
      title={followup ? 'Change the follow-up' : 'Plan a follow-up'}
      footer={<>{followup && <Button variant="ghost" onClick={cancel} disabled={busy} className="sm:mr-auto">Cancel this follow-up</Button>}<Button variant="outline" onClick={onClose}>Close</Button><BusyButton type="submit" form="followup-form" busy={busy} data-testid="save-followup">Save</BusyButton></>}
    >
      <form id="followup-form" className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <Kind value={form.kind} onChange={set('kind')} />
        <Due value={form.due_at} onChange={set('due_at')} />
        <Field label="Who" htmlFor="who" className="sm:col-span-2"><Choice id="who" value={form.assigned_to} onChange={set('assigned_to')} options={people} /></Field>
        <Field label="Notes" htmlFor="f_notes" className="sm:col-span-2"><Textarea id="f_notes" maxLength={4000} value={form.notes} onChange={(e) => set('notes')(e.target.value)} placeholder="What to talk about" /></Field>
      </form>
    </Modal>
  );
}

export function FinishFollowUp({ followup, onClose, onSaved }) {
  const [outcome, setOutcome] = useState('');
  const [again, setAgain] = useState(false);
  const [next, setNext] = useState({ kind: followup.kind, due_at: inDays(3), notes: '' });
  const [run, busy] = useAction();
  const save = () => run(async () => {
    await api.post(`/followups/${followup.followup_id}/done`, { outcome, ...(again ? { next: { ...next, due_at: fromBox(next.due_at), assigned_to: followup.assigned_to } } : {}) });
    await onSaved();
  }, 'Follow-up finished');
  return (
    <Modal open onClose={onClose} title="Finish the follow-up" about={`${nameOf(FOLLOW_KINDS, followup.kind)}, ${when(followup.due_at)}`} footer={<><Button variant="outline" onClick={onClose}>Close</Button><BusyButton type="submit" form="finish-form" busy={busy} disabled={outcome.trim().length < 2} data-testid="finish-followup">Finish</BusyButton></>}>
      <form id="finish-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <Field label="What did the customer say?" htmlFor="outcome" required><Textarea id="outcome" autoFocus maxLength={4000} value={outcome} onChange={(e) => setOutcome(e.target.value)} /></Field>
        <Check checked={again} onChange={setAgain}>Plan the next follow-up</Check>
        {again && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Kind id="next_kind" value={next.kind} onChange={(kind) => setNext({ ...next, kind })} />
            <Due id="next_due" value={next.due_at} onChange={(due_at) => setNext({ ...next, due_at })} />
            <Field label="Notes" htmlFor="next_notes" className="sm:col-span-2"><Input id="next_notes" maxLength={500} value={next.notes} onChange={(e) => setNext({ ...next, notes: e.target.value })} /></Field>
          </div>
        )}
      </form>
    </Modal>
  );
}

const STATE = { done: ['Done', 'good'], cancelled: ['Cancelled', 'quiet'] };

/** The list of follow-ups, with their actions. Used on a lead and on the Follow-ups page. */
export function FollowUpList({ rows, showLead, locked, onChanged }) {
  const { can } = useSession();
  const [finish, setFinish] = useState(null);
  const [edit, setEdit] = useState(null);
  const now = Date.now();
  const done = async () => { setFinish(null); setEdit(null); await onChanged(); };
  return (
    <>
      <ul className="divide-y divide-border">
        {rows.map((f) => {
          const open = f.status === 'pending';
          const late = open && new Date(f.due_at).getTime() < now;
          const [name, tone] = STATE[f.status] || (late ? ['Late', 'bad'] : ['Planned', 'info']);
          const closed = locked || ['won', 'lost'].includes(f.lead?.stage);
          return (
            <li key={f.followup_id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-4" data-testid="followup-row">
              <div className="min-w-0 flex-1 basis-64">
                <p className="flex flex-wrap items-center gap-2 text-sm">
                  {showLead && <Link to={`/leads/${f.lead_id}?tab=activity`} className="font-medium underline-offset-4 hover:underline">{f.lead.name}</Link>}
                  <span className={showLead ? 'text-muted-foreground' : 'font-medium'}>{nameOf(FOLLOW_KINDS, f.kind)}, {when(f.due_at)}</span>
                  <Pill tone={tone}>{name}</Pill>
                </p>
                <p className="mt-1 text-sm text-muted-foreground">{f.person_name}{showLead && f.lead.phone ? ` · ${f.lead.phone}` : ''}{f.notes ? ` · ${f.notes}` : ''}</p>
                {f.outcome && <p className="mt-1 whitespace-pre-wrap text-sm">{f.outcome}</p>}
              </div>
              {open && !closed && can('followups.manage') && (
                <div className="flex gap-2">
                  <Button variant="outline" size="sm" onClick={() => setEdit(f)}><Pencil /> Change</Button>
                  <Button size="sm" onClick={() => setFinish(f)} data-testid="finish"><CheckCheck /> Finish</Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {finish && <FinishFollowUp followup={finish} onClose={() => setFinish(null)} onSaved={done} />}
      {edit && <FollowUpForm followup={edit} onClose={() => setEdit(null)} onSaved={done} />}
    </>
  );
}

const ICONS = { note: StickyNote, call: Phone, whatsapp: MessageCircle, email: Mail, meeting: Users, system: CircleDot };
const NOTE_KINDS = [['note', 'Note'], ['call', 'Call'], ['whatsapp', 'WhatsApp'], ['email', 'Email'], ['meeting', 'Meeting']];

export default function Activity({ lead, reload, locked }) {
  const { can } = useSession();
  const [page, setPage] = useState(1);
  const followups = useLoad('/followups', { lead_id: lead.lead_id, state: 'all', size: 50 });
  const timeline = useLoad(`/leads/${lead.lead_id}/timeline`, { page });
  const [plan, setPlan] = useState(false);
  const [form, setForm] = useState({ kind: 'note', note: '' });
  const [run, busy] = useAction();
  const again = async () => { setPlan(false); await Promise.all([followups.reload(), timeline.reload(), reload()]); };
  const add = () => run(async () => {
    await api.post(`/leads/${lead.lead_id}/timeline`, form);
    setForm({ ...form, note: '' });
    await timeline.reload();
  });
  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <Panel title="Follow-ups" flush actions={can('followups.manage') && !locked && <Button size="sm" onClick={() => setPlan(true)} data-testid="plan-followup"><CalendarPlus /> Plan</Button>}>
        <Loaded state={followups}>
          {({ rows }) => (rows.length ? <FollowUpList rows={rows} locked={locked} onChanged={again} /> : <Empty title="No follow-ups yet">Plan the next call, so that this lead is not forgotten.</Empty>)}
        </Loaded>
      </Panel>
      <Panel title="Activity" flush>
        <form className="flex flex-wrap items-start gap-2 border-b border-border p-4" onSubmit={(e) => { e.preventDefault(); add(); }}>
          <Choice aria-label="Kind" className="w-32" value={form.kind} onChange={(kind) => setForm({ ...form, kind })} options={NOTE_KINDS} />
          <Textarea aria-label="Note" rows={1} maxLength={4000} className="min-h-9 flex-1 basis-48 py-1.5" placeholder="Write what happened" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} data-testid="note" />
          <BusyButton type="submit" variant="outline" busy={busy} disabled={!form.note.trim()} data-testid="add-note">Add</BusyButton>
        </form>
        <Loaded state={timeline}>
          {({ rows, total, size }) => (
            <>
              <ol className="space-y-4 p-5" data-testid="timeline">
                {rows.map((a) => {
                  const Icon = ICONS[a.kind] || CircleDot;
                  return (
                    <li key={a.activity_id} className="flex gap-3">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground"><Icon className="h-3.5 w-3.5" /></span>
                      <div className="min-w-0 pt-0.5 text-sm">
                        <p className="font-medium">{a.text}</p>
                        {a.note && <p className="mt-0.5 whitespace-pre-wrap break-words">{a.note}</p>}
                        <p className="mt-0.5 text-xs text-muted-foreground" title={when(a.at)}>{a.user_name}, {ago(a.at)}</p>
                      </div>
                    </li>
                  );
                })}
              </ol>
              {total > size && <Pager page={page} size={size} total={total} onChange={setPage} />}
            </>
          )}
        </Loaded>
      </Panel>
      {plan && <FollowUpForm leadId={lead.lead_id} onClose={() => setPlan(false)} onSaved={again} />}
    </div>
  );
}
