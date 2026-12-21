/** One lead: its stage in Pre-sale or Sale, details, and everything that belongs to it. */
import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Archive, ArrowLeft, ArrowRightLeft, BadgeCheck, Handshake, Pencil, RotateCcw, Send, ThumbsDown, UserRoundCog } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Confirm, Field, Loaded, Modal, NumberBox, Notice, Page, Panel, Segments } from './ui';
import { cn } from '@/lib/utils';
import { OWN_STEP, PROJECT_TYPES, STAGE_COLORS, TRACKS, api, sectionLabel, sectionOn, count, dateText, dayOnly, rupees, todayIst, trackOf, useAction, useLoad, when } from './lib';
import { BusyButton, Facts, RatingPill, StagePill } from './kit';
import { usePeople, useSession } from './session';
import LeadForm from './LeadForm';
import LeadVisits from './LeadVisits';
import LeadDocs from './LeadDocs';
import { customFacts } from './LeadFields';
import { Qualify, Requirements } from './LeadWork';
import Activity from './LeadActivity';
import { Priority } from './Leads';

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
  const track = trackOf(lead);
  const sale = track === 'sale';
  const closed = ['won', 'lost'].includes(lead.stage);
  const locked = closed || lead.archived;
  const waiting = lead.stage === 'accountant_approval';
  const url = `/leads/${lead.lead_id}`;
  const done = async () => { setBox(''); await reload(); };
  // Sections switched off in Creation leave the lead; their records stay.
  const tabs = [
    ['overview', 'Overview'], ['qualify', 'Qualification'], ['requirements', 'Requirements'],
    ['activity', sectionOn('followups') ? 'Follow-ups and activity' : 'Activity', lead.counts.followups],
    sectionOn('visits') && ['visits', sectionLabel('visits', 'Site visits'), lead.counts.visits],
    sectionOn('estimates') && can('boq.view') && ['estimates', sectionLabel('estimates', 'BOQ and estimates'), lead.counts.estimates],
    sectionOn('proposals') && can('proposals.view') && ['proposals', sectionLabel('proposals', 'Proposals'), lead.counts.proposals],
    sectionOn('quotations') && can('quotations.view') && ['quotations', sectionLabel('quotations', 'Quotations'), lead.counts.quotations],
  ].filter(Boolean);
  const tab = tabs.some(([k]) => k === params.get('tab')) ? params.get('tab') : 'overview';
  const open = (key) => setParams(key === 'overview' ? {} : { tab: key }, { replace: true });
  const mayLose = can(sale ? 'deals.close' : 'leads.edit');

  return (
    <Page
      title={lead.name}
      className="max-w-7xl"
      about={(
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link to={TRACKS[track].path} className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> {TRACKS[track].name}</Link>
          <span>{lead.number}</span><a href={`tel:${lead.phone.replace(/[^\d+]/g, '')}`} className="underline-offset-4 hover:underline">{lead.phone}</a>
          <StagePill stage={lead.stage} />{sale ? <Priority rating={lead.rating} /> : <RatingPill rating={lead.rating} score={lead.score} />}
        </span>
      )}
      actions={(
        <>
          {can('leads.edit') && !locked && <Button variant="outline" onClick={() => setBox('edit')}><Pencil /> Change</Button>}
          {can('leads.assign') && !locked && <Button variant="outline" onClick={() => setBox('assign')} data-testid="assign"><UserRoundCog /> People</Button>}
          {mayLose && !locked && <Button variant="outline" onClick={() => setBox('lost')} data-testid="mark-lost"><ThumbsDown /> Lost</Button>}
          {can('deals.reopen') && closed && !lead.archived && <Button variant="outline" onClick={() => setBox('reopen')} data-testid="reopen"><RotateCcw /> Open again</Button>}
          {can('leads.archive') && <Button variant="outline" disabled={busy} onClick={() => (lead.archived ? run(() => api.post(`${url}/archive`, { archived: false }).then(reload), 'Lead restored') : setBox('archive'))}><Archive /> {lead.archived ? 'Restore' : 'Archive'}</Button>}
          {!sale && sectionOn('sale') && can('leads.edit') && !locked && <Button onClick={() => setBox('to-sale')} data-testid="to-sale"><ArrowRightLeft /> Send to Sale</Button>}
          {sale && can('deals.close') && !locked && !waiting && <Button variant={lead.stage === 'deal_close' ? 'outline' : 'default'} onClick={() => setBox('deal')} data-testid="close-deal"><Handshake /> {lead.stage === 'deal_close' ? 'Change amount' : 'Close deal'}</Button>}
          {sale && can('deals.close') && !locked && lead.stage === 'deal_close' && <Button onClick={() => setBox('to-accountant')} data-testid="to-accountant"><Send /> Send to accountant</Button>}
          {sale && can('deals.approve') && !locked && waiting && <Button onClick={() => setBox('accountant')} data-testid="accountant"><BadgeCheck /> Approve or send back</Button>}
        </>
      )}
    >
      <div className="space-y-5">
        {lead.archived && <Notice tone="wait">This lead is archived. Restore it to make changes.</Notice>}
        {lead.won && <Notice tone="good" title={`Project onboarded on ${dateText(lead.won.on)} for ${rupees(lead.won.value)}`}>{[lead.won.closed_by_name && `Deal closed by ${lead.won.closed_by_name}.`, `Approved by ${lead.won.by_name}.`, lead.won.notes].filter(Boolean).join(' ')}</Notice>}
        {lead.lost && <Notice tone="bad" title={`Lost: ${lead.lost.reason}`}>{[lead.lost.competitor && `They chose ${lead.lost.competitor}.`, lead.lost.notes, `Closed by ${lead.lost.by_name}.`].filter(Boolean).join(' ')}</Notice>}
        {lead.stage === 'deal_close' && lead.deal && <Notice tone="good" title={`Deal closed for ${rupees(lead.deal.amount)}`}>By {lead.deal.by_name}, {when(lead.deal.at)}. {lead.deal.notes} Send it to the accountant for approval.</Notice>}
        {waiting && <Notice tone="wait" title="Waiting for the accountant">{lead.deal ? `Deal of ${rupees(lead.deal.amount)}, closed by ${lead.deal.by_name}. ` : ''}The accountant approves it, or sends it back for revision.</Notice>}
        {lead.stage === 'revision' && lead.revision && <Notice tone="bad" title="Sent back for revision">{lead.revision.note} ({lead.revision.by_name}, {when(lead.revision.at)}). Fix it, then close the deal again.</Notice>}
        {!closed && <Steps lead={lead} reload={reload} locked={locked || waiting || !can('leads.edit')} />}
        <Segments items={tabs} value={tab} onChange={open} />

        {tab === 'overview' && <Overview lead={lead} onOpen={open} />}
        {tab === 'qualify' && <Qualify key={lead.qualification?.at} lead={lead} reload={reload} locked={locked || !can('leads.qualify')} />}
        {tab === 'requirements' && <Requirements key={lead.requirements?.at} lead={lead} reload={reload} locked={locked || !can('requirements.edit')} />}
        {tab === 'activity' && <Activity lead={lead} reload={reload} locked={locked} />}
        {tab === 'visits' && <LeadVisits lead={lead} reload={reload} locked={locked} />}
        {['estimates', 'proposals', 'quotations'].includes(tab) && <LeadDocs key={tab} kind={tab} lead={lead} locked={locked} />}
      </div>

      {box === 'edit' && <LeadForm lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'assign' && <Assign lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'to-sale' && <ToSale lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'deal' && <CloseDeal lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'accountant' && <AccountantBox lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'lost' && <Lost lead={lead} onClose={() => setBox('')} onSaved={done} />}
      {box === 'reopen' && <Reopen lead={lead} onClose={() => setBox('')} onSaved={done} />}
      <Confirm open={box === 'to-accountant'} onClose={() => setBox('')} busy={busy} title="Send this deal to the accountant?" about={`${rupees(lead.deal?.amount)}. Nobody can move the lead until the accountant decides.`} yes="Send" onYes={() => run(() => api.post(`${url}/to-accountant`).then(done), 'Sent to the accountant')} />
      <Confirm open={box === 'archive'} onClose={() => setBox('')} busy={busy} title="Archive this lead?" about="It leaves the lists and the reports. You can restore it later." yes="Archive" onYes={() => run(() => api.post(`${url}/archive`, { archived: true }).then(done), 'Lead archived')} />
    </Page>
  );
}

/** The stages of the lead's part. Any of them can be chosen, except the ones with their own step. */
function Steps({ lead, reload, locked }) {
  const [run, busy] = useAction();
  const stages = TRACKS[trackOf(lead)].stages;
  const at = stages.findIndex(([k]) => k === lead.stage);
  return (
    <ol className="scrollbar-hide flex gap-1 overflow-x-auto" aria-label="Stages" data-testid="stages">
      {stages.map(([key, name], i) => {
        const own = OWN_STEP.includes(key);
        return (
          <li key={key} className="min-w-[5.5rem] flex-1">
            <button
              type="button"
              disabled={locked || busy || i === at || own}
              title={i === at ? 'This lead is here' : own ? 'This stage has its own step' : `Move to ${name}`}
              aria-current={i === at ? 'step' : undefined}
              style={i <= at && STAGE_COLORS[key] ? { borderTopColor: STAGE_COLORS[key] } : undefined}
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
  ['qualify', 'Qualify this lead', 'Answer a few questions to get a score.', (l) => !l.qualification],
  ['requirements', 'Record the requirements', 'Area, floors, rooms and finish.', (l) => !l.requirements],
  ['activity', 'Plan a follow-up', 'Agree on the next step with the customer.', (l) => !l.counts.followups],
];

function Overview({ lead, onOpen }) {
  const { options } = useSession();
  const next = !['won', 'lost'].includes(lead.stage) && !lead.archived && NEXT.find(([, , , open]) => open(lead));
  const budget = [lead.budget_min, lead.budget_max].filter(Boolean).map(rupees).join(' to ');
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <Panel title="Details" className="lg:col-span-2">
        <Facts items={[
          ['Source', lead.source], ['Email', lead.email], ['Alternative phone', lead.alt_phone], ['Address', lead.address],
          ['City', lead.city], ['State', lead.state], !lead.city && !lead.state && ['Place', lead.location],
          ['Project', PROJECT_TYPES[lead.project_type]], ['Area', lead.area_sqft ? `${count(lead.area_sqft)} sqft` : ''],
          ...customFacts(options.lead_fields || [], lead),
          ['Budget', budget], ['Wants to start on', dateText(lead.expected_start)], ['Company', lead.company_name],
          ['Enquiry date', dayOnly(lead.created_at)],
        ].filter(Boolean)} />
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
          <Facts className="sm:grid-cols-1" items={[
            ['Value', lead.value ? rupees(lead.value) : ''], ['Next follow-up', when(lead.next_followup_at)], ['Lead owner', lead.owner_name],
            lead.presale_owner_name && ['Pre-sale by', lead.presale_owner_name], lead.sent_to_sale_at && ['Sent to Sale', when(lead.sent_to_sale_at)],
          ]} />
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
  const owners = usePeople(`${trackOf(lead)}.view`);
  const [owner, setOwner] = useState(lead.owner_id);
  return (
    <Box title="Who works on this lead" onClose={onClose} yes="Save" onSave={async () => { await api.post(`/leads/${lead.lead_id}/assign`, { owner_id: owner }); await onSaved(); }}>
      <Field label="Lead owner" htmlFor="owner"><Choice id="owner" value={owner} onChange={setOwner} options={owners} /></Field>
    </Box>
  );
}

function ToSale({ lead, onClose, onSaved }) {
  const sellers = usePeople('sale.view');
  const [form, setForm] = useState({ owner_id: '', note: '' });
  return (
    <Box title="Send to Sale" about="The lead starts in Sale as a New Appointment. Choose who in the sales team takes it." yes="Send to Sale" onClose={onClose} onSave={async () => { await api.post(`/leads/${lead.lead_id}/to-sale`, { owner_id: form.owner_id || null, note: form.note }); await onSaved(); }}>
      <Field label="Sales person" htmlFor="seller" hint="Nobody chosen: the lead keeps its owner."><Choice id="seller" value={form.owner_id} onChange={(v) => setForm({ ...form, owner_id: v })} empty="Keep the owner" options={sellers} /></Field>
      <Field label="Note for the sales team" htmlFor="sale_note"><Textarea id="sale_note" maxLength={4000} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="When is the appointment, what does the customer want?" /></Field>
    </Box>
  );
}

function CloseDeal({ lead, onClose, onSaved }) {
  const [form, setForm] = useState({ amount: lead.deal?.amount || lead.value || null, notes: '' });
  return (
    <Box title="Close the deal" about="The amount the customer agreed to. Next, send it to the accountant for approval." yes="Close deal" onClose={onClose} disabled={!form.amount} onSave={async () => { await api.post(`/leads/${lead.lead_id}/close-deal`, form); await onSaved(); }}>
      <Field label="Deal amount" htmlFor="amount" required><NumberBox id="amount" prefix="₹" value={form.amount} onChange={(v) => setForm({ ...form, amount: v })} /></Field>
      <Field label="Notes" htmlFor="deal_notes"><Textarea id="deal_notes" maxLength={4000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
    </Box>
  );
}

function AccountantBox({ lead, onClose, onSaved }) {
  const [form, setForm] = useState({ approve: true, on: todayIst(), note: '' });
  const back = !form.approve;
  return (
    <Box
      title="Accountant approval"
      about={lead.deal ? `Deal of ${rupees(lead.deal.amount)}, closed by ${lead.deal.by_name}.` : undefined}
      yes={back ? 'Send back' : 'Approve: project onboarded'}
      danger={back}
      onClose={onClose}
      disabled={back && form.note.trim().length < 3}
      onSave={async () => { await api.post(`/leads/${lead.lead_id}/accountant`, form); await onSaved(); }}
    >
      <Field label="Decision" htmlFor="decision"><Choice id="decision" value={back ? 'back' : 'approve'} onChange={(v) => setForm({ ...form, approve: v === 'approve' })} options={[['approve', 'Approve'], ['back', 'Send back for revision']]} /></Field>
      {!back && <Field label="Date" htmlFor="on"><Input id="on" type="date" max={todayIst()} value={form.on} onChange={(e) => setForm({ ...form, on: e.target.value })} /></Field>}
      <Field label={back ? 'What has to change' : 'Notes'} htmlFor="acc_note" required={back}><Textarea id="acc_note" maxLength={4000} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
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
