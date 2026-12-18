/** Site visits: the list on a lead, and the form to plan or move one. */
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CalendarPlus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Empty, Field, Loaded, Modal, Notice, Panel, Pill, Table } from './ui';
import { api, fromBox, inDays, toBox, useAction, useLoad, when } from './lib';
import { BusyButton } from './kit';
import { usePeople, useSession } from './session';

export function visitState(visit) {
  if (visit.status === 'completed') return ['Report done', 'good'];
  if (visit.status === 'cancelled') return ['Cancelled', 'quiet'];
  return new Date(visit.scheduled_at).getTime() < Date.now() ? ['Report missing', 'wait'] : ['Planned', 'info'];
}
export const VisitPill = ({ visit }) => { const [name, tone] = visitState(visit); return <Pill tone={tone}>{name}</Pill>; };

export function VisitForm({ lead, visit, onClose, onSaved }) {
  const people = usePeople('visits.report');
  const [form, setForm] = useState(visit
    ? { scheduled_at: toBox(visit.scheduled_at), assigned_to: visit.assigned_to, address: visit.address, notes: visit.notes }
    : { scheduled_at: inDays(1, 11), assigned_to: '', address: [lead.address, lead.location].filter(Boolean).join(', '), notes: '' });
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = () => run(async () => {
    const body = { ...form, scheduled_at: fromBox(form.scheduled_at) };
    const { data } = visit ? await api.patch(`/visits/${visit.visit_id}`, body) : await api.post(`/leads/${lead.lead_id}/visits`, body);
    await onSaved(data);
  }, visit ? 'Visit changed' : 'Visit planned');
  return (
    <Modal open onClose={onClose} title={visit ? 'Change the visit' : 'Plan a site visit'} footer={<><Button variant="outline" onClick={onClose}>Close</Button><BusyButton type="submit" form="visit-form" busy={busy} data-testid="save-visit">Save</BusyButton></>}>
      <form id="visit-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <Field label="When" htmlFor="scheduled_at" required><Input id="scheduled_at" type="datetime-local" required value={form.scheduled_at} onChange={(e) => set('scheduled_at')(e.target.value)} /></Field>
        <Field label="Who visits" htmlFor="assigned_to" required hint="They can open this lead and write the report."><Choice id="assigned_to" required value={form.assigned_to} onChange={set('assigned_to')} empty="Choose a person" options={people} /></Field>
        <Field label="Address" htmlFor="address"><Input id="address" maxLength={200} value={form.address} onChange={(e) => set('address')(e.target.value)} /></Field>
        <Field label="Notes" htmlFor="v_notes"><Textarea id="v_notes" maxLength={4000} value={form.notes} onChange={(e) => set('notes')(e.target.value)} placeholder="What to check, who will be there" /></Field>
      </form>
    </Modal>
  );
}

export function VisitTable({ rows, showLead }) {
  const go = useNavigate();
  return (
    <Table>
      <thead><tr>{showLead && <th>Lead</th>}<th>When</th><th>Who</th><th>Address</th><th>State</th></tr></thead>
      <tbody>
        {rows.map((v) => (
          <tr key={v.visit_id} onClick={() => go(`/visits/${v.visit_id}`)} className="cursor-pointer transition-colors hover:bg-muted/50" data-testid="visit-row">
            {showLead && <td><span className="font-medium">{v.lead.name}</span><span className="block text-xs text-muted-foreground">{v.lead.number}</span></td>}
            <td className="whitespace-nowrap"><Link to={`/visits/${v.visit_id}`} onClick={(e) => e.stopPropagation()} className="font-medium underline-offset-4 hover:underline">{when(v.scheduled_at)}</Link></td>
            <td className="whitespace-nowrap">{v.person_name}</td><td>{v.address || '–'}</td><td><VisitPill visit={v} /></td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export default function LeadVisits({ lead, reload, locked }) {
  const { can } = useSession();
  const state = useLoad('/visits', { lead_id: lead.lead_id, size: 50 });
  const [plan, setPlan] = useState(false);
  const ready = lead.qualification?.decision === 'qualified';
  const add = can('visits.schedule') && !locked && ready && <Button size="sm" onClick={() => setPlan(true)} data-testid="plan-visit"><CalendarPlus /> Plan a visit</Button>;
  return (
    <>
      {!ready && <Notice tone="wait" className="mb-5">Qualify this lead first. Then you can plan a site visit.</Notice>}
      <Panel title="Site visits" flush actions={add}>
        <Loaded state={state}>{({ rows }) => (rows.length ? <VisitTable rows={rows} /> : <Empty title="No site visits yet">A visit report records the plot, the road, water and power.</Empty>)}</Loaded>
      </Panel>
      {plan && <VisitForm lead={lead} onClose={() => setPlan(false)} onSaved={async () => { setPlan(false); await Promise.all([state.reload(), reload()]); }} />}
    </>
  );
}
