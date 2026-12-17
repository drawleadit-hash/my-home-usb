/** Estimates, proposals and quotations as lists: on a lead, and on their own pages. */
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Columns3, FilePlus2, Wand2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Empty, Field, Loaded, Modal, Notice, Page, Panel, Table } from './ui';
import { DOC_STATUS, ago, api, dateText, rupees, useAction, useLoad, useSlow } from './lib';
import { BusyButton, DocPill, Pager, SearchBox } from './kit';
import { useSession } from './session';

export const DOCS = {
  estimates: { id: 'estimate_id', name: 'Estimate', title: 'BOQ and estimates', edit: 'boq.edit', total: (d) => d.totals?.total },
  proposals: { id: 'proposal_id', name: 'Proposal', title: 'Proposals', edit: 'proposals.edit', total: (d) => d.price?.total },
  quotations: { id: 'quotation_id', name: 'Quotation', title: 'Quotations', edit: 'quotations.edit', total: (d) => d.totals?.total },
};

function DocTable({ kind, rows, showLead, chosen, onChoose }) {
  const go = useNavigate();
  const { id, total } = DOCS[kind];
  return (
    <Table>
      <thead><tr>{onChoose && <th><span className="sr-only">Compare</span></th>}<th>Number</th>{showLead && <th>Lead</th>}<th>{kind === 'quotations' ? 'Option' : 'Title'}</th><th className="text-right">Total with GST</th><th>State</th>{kind !== 'estimates' && <th>Valid until</th>}<th>Changed</th></tr></thead>
      <tbody>
        {rows.map((d) => (
          <tr key={d[id]} onClick={() => go(`/${kind}/${d[id]}`)} className="cursor-pointer transition-colors hover:bg-muted/50" data-testid="doc-row">
            {onChoose && <td onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Compare ${d.number} v${d.version}`} checked={chosen.includes(d[id])} disabled={!chosen.includes(d[id]) && chosen.length >= 4} onChange={() => onChoose(d[id])} className="h-4 w-4 accent-[hsl(var(--primary))]" /></td>}
            <td className="whitespace-nowrap"><Link to={`/${kind}/${d[id]}`} onClick={(e) => e.stopPropagation()} className="font-medium underline-offset-4 hover:underline">{d.number} v{d.version}</Link></td>
            {showLead && <td className="min-w-[9rem]">{d.lead.name}<span className="block text-xs text-muted-foreground">{d.lead.number}</span></td>}
            <td className="min-w-[10rem]">{kind === 'quotations' ? d.option || 'Standard' : d.title}</td>
            <td className="whitespace-nowrap text-right tabular-nums">{rupees(total(d))}</td>
            <td><DocPill status={d.status} expired={d.expired} /></td>
            {kind !== 'estimates' && <td className="whitespace-nowrap">{dateText(d.valid_until)}</td>}
            <td className="whitespace-nowrap text-muted-foreground">{ago(d.updated_at)}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

/** One of the three list pages. */
export function DocsPage({ kind }) {
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const slow = useSlow(search);
  const state = useLoad(`/${kind}`, { search: slow, status, page, size: 20 });
  const statuses = Object.entries(DOC_STATUS).filter(([k]) => kind !== 'estimates' || ['draft', 'submitted', 'approved', 'superseded'].includes(k))
    .filter(([k]) => kind === 'quotations' || k !== 'not_selected').map(([k, [name]]) => [k, name]);
  return (
    <Page title={DOCS[kind].title}>
      <div className="mb-4 flex flex-wrap gap-2">
        <SearchBox value={search} onChange={(v) => { setSearch(v); setPage(1); }} placeholder="Number or customer" />
        <Choice aria-label="State" className="w-auto" value={status} onChange={(v) => { setStatus(v); setPage(1); }} empty="All states" options={statuses} />
      </div>
      <Panel flush>
        <Loaded state={state}>
          {({ rows, total, size }) => (rows.length
            ? <><DocTable kind={kind} rows={rows} showLead /><Pager page={page} size={size} total={total} onChange={setPage} /></>
            : <Empty title={search || status ? 'Nothing matches' : `No ${kind} yet`}>{search || status ? 'Try other words.' : `Open a lead to make its first ${DOCS[kind].name.toLowerCase()}.`}</Empty>)}
        </Loaded>
      </Panel>
    </Page>
  );
}

/** The tab on a lead, with the button to make a new one. */
export default function LeadDocs({ kind, lead, locked }) {
  const { can, options } = useSession();
  const go = useNavigate();
  const { id, title, edit, name } = DOCS[kind];
  const state = useLoad(`/${kind}`, { lead_id: lead.lead_id, size: 100 });
  const [chosen, setChosen] = useState([]);
  const [box, setBox] = useState(false);
  const may = can(edit) && !locked;
  const noVisit = options.require_site_visit && lead.next_steps.estimation.startsWith('Finish a site visit');
  const problem = !lead.requirements ? 'Record the customer requirements first.'
    : kind === 'estimates' ? (noVisit ? 'Finish a site visit report first.' : '') : lead.next_steps.estimation;
  const choose = (key) => setChosen((list) => (list.includes(key) ? list.filter((k) => k !== key) : [...list, key]));
  return (
    <>
      {may && problem && <Notice tone="wait" className="mb-5">{problem}</Notice>}
      <Panel
        title={title}
        flush
        actions={(
          <>
            {chosen.length > 1 && <Button size="sm" variant="outline" onClick={() => go(`/quotations/compare?ids=${chosen.join(',')}`)} data-testid="compare"><Columns3 /> Compare {chosen.length}</Button>}
            {may && !problem && <Button size="sm" onClick={() => setBox(true)} data-testid="new-doc"><FilePlus2 /> New {name.toLowerCase()}</Button>}
          </>
        )}
      >
        <Loaded state={state}>
          {({ rows }) => (rows.length
            ? <DocTable kind={kind} rows={rows} chosen={chosen} onChoose={kind === 'quotations' && rows.length > 1 ? choose : undefined} />
            : <Empty title={`No ${kind === 'estimates' ? 'BOQ' : name.toLowerCase()} yet`}>{{ estimates: 'The smart BOQ makes a first draft from the requirements.', proposals: 'A proposal explains the work, the timeline and the price.', quotations: 'Make one or more quotations, for example one for each finish, and compare them.' }[kind]}</Empty>)}
        </Loaded>
      </Panel>
      {box && <NewDoc kind={kind} lead={lead} onClose={() => setBox(false)} onMade={(data) => go(`/${kind}/${data[id]}`)} />}
    </>
  );
}

function NewDoc({ kind, lead, onClose, onMade }) {
  const [run, busy] = useAction();
  const approved = useLoad(kind === 'estimates' ? null : '/estimates', { lead_id: lead.lead_id, status: 'approved', size: 100 });
  const [form, setForm] = useState({ estimate_id: '', option: '', title: '' });
  const url = `/leads/${lead.lead_id}/${kind}`;
  const make = (body) => run(async () => onMade((await api.post(url, body)).data));
  if (kind === 'estimates') {
    const card = 'flex w-full items-start gap-4 rounded-xl border border-border p-4 text-left transition-colors hover:border-primary hover:bg-primary-soft/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60';
    return (
      <Modal open onClose={onClose} title="New estimate" about="You can make more than one, for example for two finishes.">
        <div className="space-y-4">
          <Field label="Title" htmlFor="title"><Input id="title" maxLength={100} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder={`${lead.name} - ${lead.requirements?.built_up_area} sqft`} /></Field>
          <button type="button" disabled={busy} className={card} onClick={() => make({ mode: 'smart', title: form.title })} data-testid="smart-boq">
            <Wand2 className="mt-0.5 h-5 w-5 shrink-0 text-primary" /><span><span className="block font-medium">Smart BOQ</span><span className="text-sm text-muted-foreground">Works out quantities from the area, floors, rooms and finish. Check them before you send it.</span></span>
          </button>
          <button type="button" disabled={busy} className={card} onClick={() => make({ mode: 'blank', title: form.title })}>
            <FilePlus2 className="mt-0.5 h-5 w-5 shrink-0 text-primary" /><span><span className="block font-medium">Empty BOQ</span><span className="text-sm text-muted-foreground">Add the sections and items yourself.</span></span>
          </button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal open onClose={onClose} title={`New ${DOCS[kind].name.toLowerCase()}`} about="The prices come from an approved estimate." footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton busy={busy} onClick={() => make({ estimate_id: form.estimate_id || approved.data?.rows[0]?.estimate_id || null, ...(kind === 'quotations' ? { option: form.option } : {}) })} data-testid="make-doc">Make it</BusyButton></>}>
      <Loaded state={approved}>
        {({ rows }) => (
          <div className="space-y-4">
            <Field label="Estimate" htmlFor="estimate_id"><Choice id="estimate_id" value={form.estimate_id || rows[0]?.estimate_id} onChange={(v) => setForm({ ...form, estimate_id: v })} options={rows.map((e) => [e.estimate_id, `${e.number} v${e.version}: ${e.title}, ${rupees(e.totals.total)}`])} /></Field>
            {kind === 'quotations' && <Field label="Option name" htmlFor="option" hint="Helps the customer tell the quotations apart."><Input id="option" maxLength={200} value={form.option} onChange={(e) => setForm({ ...form, option: e.target.value })} placeholder="For example: Premium finish" /></Field>}
          </div>
        )}
      </Loaded>
    </Modal>
  );
}
