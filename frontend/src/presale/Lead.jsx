/** One lead: its stage, details, and everything that belongs to it. */
import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Archive, ArrowLeft, Pencil, RotateCcw, ThumbsDown, Trophy, UserRoundCog } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Confirm, Field, Loaded, Modal, Notice, Page, Panel, Segments } from './ui';
import { cn } from '@/lib/utils';
import { PROJECT_TYPES, STAGES, api, count, dateText, dayOnly, rupees, todayIst, useAction, useLoad } from './lib';
import { BusyButton, Facts, RatingPill, StagePill } from './kit';
import { usePeople, useSession } from './session';
import LeadForm from './LeadForm';
import { Qualify, Requirements } from './LeadWork';
import Activity from './LeadActivity';
import LeadDocs from './LeadDocs';
import LeadVisits from './LeadVisits';

export default function Lead() {
  const { leadId } = useParams();
  const state = useLoad(`/leads/${leadId}`);
  return <Loaded state={state}>{(lead) => <LeadPage lead={lead} reload={state.reload} />}</Loaded>;
}

function LeadPage({ lead, reload }) {
  const { can } = useSession();
  const [params, setParams] = useSearchParams();
  const [box, setBox] = useState('');
  const [run, busy] = useAction();
  const closed = ['won', 'lost'].includes(lead.stage);
  const locked = closed || lead.archived;
  const url = `/leads/${lead.lead_id}`;
  const done = async () => { setBox(''); await reload(); };
  const tabs = [
    ['overview', 'Overview'], ['qualify', 'Qualification'], ['requirements', 'Requirements'], ['visits', 'Site visits', lead.counts.visits],
    can('boq.view') && ['estimates', 'BOQ and estimates', lead.counts.estimates],
    can('proposals.view') && ['proposals', 'Proposals', lead.counts.proposals],
    can('quotations.view') && ['quotations', 'Quotations', lead.counts.quotations],
    ['activity', 'Follow-ups and activity', lead.counts.followups],
  ].filter(Boolean);
  const tab = tabs.some(([k]) => k === params.get('tab')) ? params.get('tab') : 'overview';
  const open = (key) => setParams(key === 'overview' ? {} : { tab: key }, { replace: true });

  return (
    <Page
      title={lead.name}
      about={(
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link to="/leads" className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> Leads</Link>
          <span>{lead.number}</span><a href={`tel:${lead.phone.replace(/[^\d+]/g, '')}`} className="underline-offset-4 hover:underline">{lead.phone}</a>
          <StagePill stage={lead.stage} /><RatingPill rating={lead.rating} score={lead.score} />
        </span>
      )}
      actions={(
        <>
          {can('leads.edit') && !locked && <Button variant="outline" onClick={() => setBox('edit')}><Pencil /> Change</Button>}
          {can('leads.assign') && !locked && <Button variant="outline" onClick={() => setBox('assign')} data-testid="assign"><UserRoundCog /> People</Button>}
          {can('deals.close') && !locked && <Button variant="outline" onClick={() => setBox('lost')} data-testid="mark-lost"><ThumbsDown /> Lost</Button>}
          {can('deals.close') && !locked && <Button onClick={() => setBox('won')} data-testid="mark-won"><Trophy /> Won</Button>}
          {can('deals.reopen') && closed && !lead.archived && <Button variant="outline" onClick={() => setBox('reopen')} data-testid="reopen"><RotateCcw /> Open again</Button>}
          {can('leads.archive') && <Button variant="outline" disabled={busy} onClick={() => (lead.archived ? run(() => api.post(`${url}/archive`, { archived: false }).then(reload), 'Lead restored') : setBox('archive'))}><Archive /> {lead.archived ? 'Restore' : 'Archive'}</Button>}
        </>
      )}
    >
      <div className="space-y-5">
        {lead.archived && <Notice tone="wait">This lead is archived. Restore it to make changes.</Notice>}
        {lead.won && <Notice tone="good" title={`Won on ${dateText(lead.won.on)} for ${rupees(lead.won.value)}`}>With quotation {lead.won.quotation_number}, closed by {lead.won.by_name}. {lead.won.notes}</Notice>}
        {lead.lost && <Notice tone="bad" title={`Lost: ${lead.lost.reason}`}>{[lead.lost.competitor && `They chose ${lead.lost.competitor}.`, lead.lost.notes, `Closed by ${lead.lost.by_name}.`].filter(Boolean).join(' ')}</Notice>}
        {!closed && <Steps lead={lead} reload={reload} locked={locked || !can('leads.edit')} />}
        <Segments items={tabs} value={tab} onChange={open} />

        {tab === 'overview' && <Overview lead={lead} onOpen={open} />}
        {tab === 'qualify' && <Qualify key={lead.qualification?.at} lead={lead} reload={reload} locked={locked || !can('leads.qualify')} />}
        {tab === 'requirements' && <Requirements key={lead.requirements?.at} lead={lead} reload={reload} locked={locked || !can('requirements.edit')} />}
        {tab === 'visits' && <LeadVisits lead={lead} reload={reload} locked={locked} />}
        {['estimates', 'proposals', 'quotations'].includes(tab) && <LeadDocs key={tab} kind={tab} lead={lead} locked={locked} />}
        {tab === 'activity' && <Activity lead={lead} reload={reload} locked={locked} />}
      </div>

      {box === 'edit' && <LeadForm lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'assign' && <Assign lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'won' && <Won lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'lost' && <Lost lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'reopen' && <Reopen lead={lead} onClose={() => setBox('')} onSaved={done} />}
      <Confirm open={box === 'archive'} onClose={() => setBox('')} busy={busy} title="Archive this lead?" about="It leaves the lists and the reports. You can restore it later." yes="Archive" onYes={() => run(() => api.post(`${url}/archive`, { archived: true }).then(done), 'Lead archived')} />
    </Page>
  );
}

/** The stages as steps. A step opens only when its work is done; the server decides. */
function Steps({ lead, reload, locked }) {
  const [run, busy] = useAction();
  const at = STAGES.findIndex(([k]) => k === lead.stage);
  return (
    <ol className="scrollbar-hide flex gap-1 overflow-x-auto" aria-label="Stages">
      {STAGES.map(([key, name], i) => {
        const why = i > at ? lead.next_steps[key] : '';
        return (
          <li key={key} className="min-w-[6.5rem] flex-1">
            <button
              type="button"
              disabled={locked || busy || i === at || !!why}
              title={why || (i === at ? 'This lead is here' : `Move to ${name}`)}
              aria-current={i === at ? 'step' : undefined}
              onClick={() => run(() => api.post(`/leads/${lead.lead_id}/stage`, { stage: key }).then(reload), `Moved to ${name}`)}
              className={cn(
                'w-full border-t-4 px-1 pt-2 text-left text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                i <= at ? 'border-primary' : 'border-border', i === at ? 'font-semibold text-foreground' : 'text-muted-foreground enabled:hover:text-foreground',
              )}
            >
              {name}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

const NEXT = [
  ['qualify', 'Qualify this lead', 'Answer a few questions to get a score.', (l) => l.qualification?.decision !== 'qualified'],
  ['requirements', 'Record the requirements', 'Area, floors, rooms and finish. The smart BOQ uses them.', (l) => !l.requirements],
  ['estimates', 'Make the BOQ and estimate', 'Start from the smart BOQ, then send it for approval.', (l) => l.next_steps.estimation],
  ['proposals', 'Send a proposal', 'It is written from the requirements and the estimate.', (l) => l.next_steps.proposal],
  ['quotations', 'Send a quotation', 'With the discount, payment stages and terms.', (l) => l.next_steps.quotation],
  ['activity', 'Plan a follow-up', 'Agree on the next step with the customer.', (l) => !l.counts.followups],
];

function Overview({ lead, onOpen }) {
  const { can } = useSession();
  const need = { estimates: 'boq.view', proposals: 'proposals.view', quotations: 'quotations.view' };
  const next = !['won', 'lost'].includes(lead.stage) && !lead.archived && NEXT.find(([key, , , open]) => open(lead) && (!need[key] || can(need[key])));
  const budget = [lead.budget_min, lead.budget_max].filter(Boolean).map(rupees).join(' to ');
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Details" className="lg:col-span-2">
        <Facts items={[
          ['Project', PROJECT_TYPES[lead.project_type]], ['Place', lead.location], ['Area', lead.area_sqft ? `${count(lead.area_sqft)} sqft` : ''],
          ['Budget', budget], ['Wants to start on', dateText(lead.expected_start)], ['Source', lead.source], ['Company', lead.company_name],
          ['Email', lead.email], ['Second phone', lead.alt_phone], ['Enquiry date', dayOnly(lead.created_at)],
        ]} />
        {lead.notes && <div className="mt-5 border-t border-border pt-4"><p className="text-xs text-muted-foreground">Notes</p><p className="mt-1 whitespace-pre-wrap text-sm">{lead.notes}</p></div>}
      </Panel>
      <div className="space-y-5">
        {next && (
          <Panel title="Next step">
            <p className="font-medium">{next[1]}</p><p className="mt-1 text-sm text-muted-foreground">{next[2]}</p>
            <Button className="mt-4" onClick={() => onOpen(next[0])} data-testid="next-step">Open</Button>
          </Panel>
        )}
        <Panel title="Deal">
          <Facts className="sm:grid-cols-1" items={[['Value', lead.value ? rupees(lead.value) : ''], ['Lead owner', lead.owner_name], ['Estimation engineer', lead.estimator_name]]} />
        </Panel>
      </div>
    </div>
  );
}

// ==================== Boxes ====================

function Box({ title, about, yes, danger, onClose, onSave, children, disabled }) {
  const [run, busy] = useAction();
  return (
    <Modal open onClose={onClose} title={title} about={about} footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="box-form" variant={danger ? 'destructive' : 'default'} busy={busy} disabled={disabled} data-testid="box-save">{yes}</BusyButton></>}>
      <form id="box-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); run(onSave, 'Saved'); }}>{children}</form>
    </Modal>
  );
}

function Assign({ lead, onClose, onSaved }) {
  const owners = usePeople('leads.edit');
  const estimators = usePeople('boq.edit');
  const [form, setForm] = useState({ owner_id: lead.owner_id, estimator_id: lead.estimator_id || '' });
  return (
    <Box title="Who works on this lead" onClose={onClose} yes="Save" onSave={async () => { await api.post(`/leads/${lead.lead_id}/assign`, { owner_id: form.owner_id, estimator_id: form.estimator_id || null }); await onSaved(); }}>
      <Field label="Lead owner" htmlFor="owner"><Choice id="owner" value={form.owner_id} onChange={(v) => setForm({ ...form, owner_id: v })} options={owners} /></Field>
      <Field label="Estimation engineer" htmlFor="estimator" hint="They can open this lead and make its BOQ."><Choice id="estimator" value={form.estimator_id} onChange={(v) => setForm({ ...form, estimator_id: v })} empty="Nobody yet" options={estimators} /></Field>
    </Box>
  );
}

function Won({ lead, onClose, onSaved }) {
  const state = useLoad('/quotations', { lead_id: lead.lead_id, size: 100 });
  const [form, setForm] = useState({ quotation_id: '', won_on: todayIst(), notes: '' });
  const ready = (state.data?.rows || []).filter((q) => ['sent', 'accepted'].includes(q.status) && !q.expired);
  return (
    <Box title="Deal won" about="Choose the quotation the customer agreed to. The other quotations are closed." yes="Mark as won" onClose={onClose} disabled={!form.quotation_id} onSave={async () => { await api.post(`/leads/${lead.lead_id}/won`, form); await onSaved(); }}>
      <Loaded state={state}>
        {() => (ready.length ? (
          <>
            <Field label="Quotation" htmlFor="quotation" required><Choice id="quotation" value={form.quotation_id} onChange={(v) => setForm({ ...form, quotation_id: v })} empty="Choose a quotation" options={ready.map((q) => [q.quotation_id, `${q.number} v${q.version}${q.option ? `, ${q.option}` : ''}: ${rupees(q.totals.total)}`])} /></Field>
            <Field label="Date" htmlFor="won_on"><Input id="won_on" type="date" max={todayIst()} value={form.won_on} onChange={(e) => setForm({ ...form, won_on: e.target.value })} /></Field>
            <Field label="Notes" htmlFor="won_notes"><Textarea id="won_notes" value={form.notes} maxLength={4000} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          </>
        ) : <Notice tone="wait">No quotation was sent yet, or it has expired. Send a quotation to the customer first.</Notice>)}
      </Loaded>
    </Box>
  );
}

function Lost({ lead, onClose, onSaved }) {
  const { options } = useSession();
  const [form, setForm] = useState({ reason: '', competitor: '', notes: '' });
  return (
    <Box title="Deal lost" about="The reason helps you to see why deals are lost." yes="Mark as lost" danger onClose={onClose} disabled={!form.reason} onSave={async () => { await api.post(`/leads/${lead.lead_id}/lost`, form); await onSaved(); }}>
      <Field label="Reason" htmlFor="reason" required><Choice id="reason" value={form.reason} onChange={(v) => setForm({ ...form, reason: v })} empty="Choose a reason" options={options.lost_reasons.map((r) => [r, r])} /></Field>
      <Field label="Competitor" htmlFor="competitor"><Input id="competitor" maxLength={200} value={form.competitor} onChange={(e) => setForm({ ...form, competitor: e.target.value })} /></Field>
      <Field label="Notes" htmlFor="lost_notes"><Textarea id="lost_notes" maxLength={4000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
    </Box>
  );
}

function Reopen({ lead, onClose, onSaved }) {
  const [reason, setReason] = useState('');
  return (
    <Box title="Open this deal again" yes="Open again" onClose={onClose} disabled={reason.trim().length < 3} onSave={async () => { await api.post(`/leads/${lead.lead_id}/reopen`, { reason }); await onSaved(); }}>
      <Field label="Reason" htmlFor="why" required><Textarea id="why" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
    </Box>
  );
}
