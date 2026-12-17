/** The Follow-ups page, the Site visits page, and one visit with its report and photos. */
import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Camera, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Confirm, Empty, Field, Loaded, Notice, NumberBox, Page, Panel, Segments } from './ui';
import { API, api, count, fromBox, nameOf, toBox, useAction, useLoad, when } from './lib';
import { BusyButton, Facts, LinesEditor, Pager, cleanLines } from './kit';
import { FollowUpList } from './LeadActivity';
import { VisitForm, VisitPill, VisitTable } from './LeadVisits';
import { useSession } from './session';

const SIZE = 20;

/** Tabs, "only mine" and pages around a list: the two pages differ only in the list. */
function ScheduleList({ title, url, tabs, empty, children }) {
  const { can, team } = useSession();
  const [tab, setTab] = useState(tabs[0][0]);
  const [person, setPerson] = useState(can('leads.view_all') ? '' : 'me');
  const [page, setPage] = useState(1);
  const state = useLoad(url, { state: tab, person, page, size: SIZE });
  const pick = (set) => (value) => { set(value); setPage(1); };
  return (
    <Page title={title}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <Segments items={tabs} value={tab} onChange={pick(setTab)} />
        <Choice aria-label="Whose" className="w-auto" value={person} onChange={pick(setPerson)} options={[['me', 'Mine'], ['', can('leads.view_all') ? 'Everyone' : 'On my leads'], ...(can('leads.view_all') ? team.map((p) => [p.user_id, p.name]) : [])]} />
      </div>
      <Panel flush>
        <Loaded state={state}>
          {({ rows, total }) => (rows.length
            ? <>{children(rows, state.reload)}<Pager page={page} size={SIZE} total={total} onChange={setPage} /></>
            : <Empty title="Nothing here">{empty}</Empty>)}
        </Loaded>
      </Panel>
    </Page>
  );
}

export const FollowUps = () => (
  <ScheduleList title="Follow-ups" url="/followups" tabs={[['pending', 'All planned'], ['overdue', 'Late'], ['today', 'Rest of today'], ['upcoming', 'Later'], ['done', 'Done']]} empty="Follow-ups are planned on a lead.">
    {(rows, reload) => <FollowUpList rows={rows} showLead onChanged={reload} />}
  </ScheduleList>
);

export const Visits = () => (
  <ScheduleList title="Site visits" url="/visits" tabs={[['upcoming', 'Planned'], ['overdue', 'Report missing'], ['completed', 'Done'], ['cancelled', 'Cancelled'], ['all', 'All']]} empty="Site visits are planned on a qualified lead.">
    {(rows) => <VisitTable rows={rows} showLead />}
  </ScheduleList>
);

// ==================== One visit ====================

const SOIL = [['red', 'Red soil'], ['black_cotton', 'Black cotton soil'], ['sandy', 'Sandy'], ['clay', 'Clay'], ['rocky', 'Rocky'], ['filled', 'Filled soil'], ['not_sure', 'Not sure']];
const LEVEL = [['flat', 'Flat'], ['slope', 'Slope'], ['below_road', 'Below the road'], ['above_road', 'Above the road']];
const ANSWER = [['yes', 'Yes'], ['partly', 'Partly'], ['no', 'No']];
const CHECKS = [['truck_access', 'Trucks can reach the site'], ['water', 'Water on site'], ['electricity', 'Electricity on site'], ['old_building', 'Old building to remove']];
const EMPTY = { met_with: '', plot_length: null, plot_width: null, road_width: null, soil: '', level: '', truck_access: '', water: '', electricity: '', old_building: '', hazards: [], findings: '', advice: '' };

export function VisitPage() {
  const { visitId } = useParams();
  const state = useLoad(`/visits/${visitId}`);
  return <Loaded state={state}>{(visit) => <OneVisit visit={visit} reload={state.reload} />}</Loaded>;
}

function OneVisit({ visit, reload }) {
  const { can, user } = useSession();
  const [box, setBox] = useState('');
  const [reason, setReason] = useState('');
  const [editing, setEditing] = useState(false);
  const [run, busy] = useAction();
  const closed = ['won', 'lost'].includes(visit.lead.stage);
  const planned = visit.status === 'scheduled';
  const mayReport = can('visits.report') && (visit.assigned_to === user.user_id || can('leads.view_all')) && !closed && visit.status !== 'cancelled';
  const done = async () => { setBox(''); setEditing(false); await reload(); };
  return (
    <Page
      title={`Site visit: ${visit.lead.name}`}
      about={(
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link to={`/leads/${visit.lead_id}?tab=visits`} className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> {visit.lead.number}</Link>
          <span>{when(visit.scheduled_at)}</span><VisitPill visit={visit} />
        </span>
      )}
      actions={can('visits.schedule') && planned && !closed && <><Button variant="outline" onClick={() => setBox('cancel')}>Cancel visit</Button><Button variant="outline" onClick={() => setBox('edit')}>Change</Button></>}
    >
      <div className="space-y-5">
        {visit.status === 'cancelled' && <Notice tone="quiet" title="This visit was cancelled">{visit.cancel_reason}</Notice>}
        <Panel title="Plan"><Facts items={[['Who visits', visit.person_name], ['Phone', visit.lead.phone], ['Address', visit.address], ['Notes', visit.notes]]} /></Panel>
        {visit.report && !editing ? <ReportView visit={visit} onEdit={mayReport ? () => setEditing(true) : null} />
          : mayReport ? <ReportForm visit={visit} onSaved={done} onCancel={visit.report ? () => setEditing(false) : null} />
            : planned && <Notice>The report is not written yet.</Notice>}
        {visit.status !== 'cancelled' && <Photos visit={visit} reload={reload} mayEdit={mayReport} />}
      </div>
      {box === 'edit' && <VisitForm visit={visit} onClose={() => setBox('')} onSaved={done} />}
      <Confirm open={box === 'cancel'} onClose={() => setBox('')} danger busy={busy} disabled={reason.trim().length < 2} title="Cancel this visit?" yes="Cancel the visit" onYes={() => run(async () => { await api.post(`/visits/${visit.visit_id}/cancel`, { reason }); await done(); }, 'Visit cancelled')}>
        <Field label="Reason" htmlFor="cancel_reason" required><Input id="cancel_reason" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </Confirm>
    </Page>
  );
}

const feet = (n) => (n ? `${count(n)} ft` : '');

function ReportView({ visit, onEdit }) {
  const r = visit.report;
  return (
    <Panel title="Report" about={`Written by ${r.by_name}, ${when(r.at)}`} actions={onEdit && <Button variant="outline" size="sm" onClick={onEdit}>Change</Button>} data-testid="visit-report">
      <Facts className="lg:grid-cols-3" items={[
        ['Visited on', when(r.visited_at)], ['Met with', r.met_with], ['Plot', r.plot_length && r.plot_width ? `${count(r.plot_length)} x ${count(r.plot_width)} ft` : ''],
        ['Road width', feet(r.road_width)], ['Soil', nameOf(SOIL, r.soil)], ['Level', nameOf(LEVEL, r.level)], ...CHECKS.map(([k, name]) => [name, nameOf(ANSWER, r[k])]),
      ]} />
      <div className="mt-5 space-y-4 border-t border-border pt-4 text-sm">
        {r.hazards.length > 0 && <div><p className="text-xs text-muted-foreground">Risks</p><ul className="mt-1 list-disc pl-5">{r.hazards.map((h) => <li key={h}>{h}</li>)}</ul></div>}
        <div><p className="text-xs text-muted-foreground">Findings</p><p className="mt-1 whitespace-pre-wrap">{r.findings}</p></div>
        {r.advice && <div><p className="text-xs text-muted-foreground">Advice for the estimate</p><p className="mt-1 whitespace-pre-wrap">{r.advice}</p></div>}
      </div>
    </Panel>
  );
}

function ReportForm({ visit, onSaved, onCancel }) {
  const [form, setForm] = useState(() => {
    const saved = visit.report || {};
    const start = new Date(Math.min(Date.now(), new Date(visit.scheduled_at).getTime())).toISOString();
    return { ...EMPTY, ...Object.fromEntries(Object.entries(saved).filter(([k]) => k in EMPTY)), visited_at: toBox(saved.visited_at || start) };
  });
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = () => run(async () => {
    await api.put(`/visits/${visit.visit_id}/report`, { ...form, visited_at: fromBox(form.visited_at), hazards: cleanLines(form.hazards) });
    await onSaved();
  }, 'Report saved');
  const size = (key, label) => <Field label={label} htmlFor={key}><NumberBox id={key} value={form[key]} onChange={set(key)} /></Field>;
  const choice = (key, label, options) => <Field key={key} label={label} htmlFor={key}><Choice id={key} value={form[key]} onChange={set(key)} empty="Not checked" options={options} /></Field>;
  return (
    <Panel title="Write the report">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Visited on" htmlFor="visited_at" required><Input id="visited_at" type="datetime-local" required value={form.visited_at} max={toBox(new Date().toISOString())} onChange={(e) => set('visited_at')(e.target.value)} /></Field>
          <Field label="Met with" htmlFor="met_with"><Input id="met_with" maxLength={200} value={form.met_with} onChange={(e) => set('met_with')(e.target.value)} /></Field>
          {size('road_width', 'Road width, ft')}{size('plot_length', 'Plot length, ft')}{size('plot_width', 'Plot width, ft')}
          {choice('soil', 'Soil', SOIL)}{choice('level', 'Level', LEVEL)}{CHECKS.map(([key, name]) => choice(key, name, ANSWER))}
        </div>
        <Field label="Risks"><LinesEditor label="Risk" value={form.hazards} onChange={set('hazards')} placeholder="For example: Power line above the plot" /></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Findings" htmlFor="findings" required><Textarea id="findings" required minLength={5} maxLength={6000} rows={5} value={form.findings} onChange={(e) => set('findings')(e.target.value)} /></Field>
          <Field label="Advice for the estimate" htmlFor="advice"><Textarea id="advice" maxLength={4000} rows={5} value={form.advice} onChange={(e) => set('advice')(e.target.value)} /></Field>
        </div>
        <div className="flex gap-2"><BusyButton type="submit" busy={busy} data-testid="save-report">Save report</BusyButton>{onCancel && <Button variant="outline" onClick={onCancel}>Close</Button>}</div>
      </form>
    </Panel>
  );
}

function Photos({ visit, reload, mayEdit }) {
  const pick = useRef(null);
  const [big, setBig] = useState(null);
  const [run, busy] = useAction();
  const add = (files) => run(async () => {
    try {
      for (const file of files) { // one at a time: phones have slow uploads
        const body = new FormData();
        body.append('file', file);
        await api.post(`/visits/${visit.visit_id}/photos`, body);
      }
    } finally { await reload(); }
  });
  const src = (p) => `${API}/files/${p.file_id}`;
  if (!visit.photos.length && !mayEdit) return null;
  return (
    <Panel title="Photos" actions={mayEdit && <BusyButton variant="outline" size="sm" busy={busy} onClick={() => pick.current.click()}>{!busy && <Camera />} Add photos</BusyButton>}>
      <input ref={pick} type="file" accept="image/*" multiple className="hidden" data-testid="photo-input" onChange={(e) => { const files = [...e.target.files]; e.target.value = ''; if (files.length) add(files); }} />
      {visit.photos.length ? (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {visit.photos.map((p, i) => (
            <li key={p.file_id} className="group relative">
              <button type="button" onClick={() => setBig(p)} className="block w-full overflow-hidden rounded-xl border border-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <img src={src(p)} alt={p.caption || `Site, photo ${i + 1}`} loading="lazy" crossOrigin="use-credentials" className="aspect-[4/3] w-full object-cover" />
              </button>
              {mayEdit && <Button variant="outline" size="icon" aria-label={`Remove photo ${i + 1}`} disabled={busy} className="absolute right-2 top-2 h-8 w-8" onClick={() => run(() => api.delete(`/visits/${visit.visit_id}/photos/${p.file_id}`).then(reload), 'Photo removed')}><Trash2 /></Button>}
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-muted-foreground">No photos yet. Add the plot, the road and the neighbours.</p>}
      {big && (
        <div role="dialog" aria-modal="true" aria-label="Photo" className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4" onClick={() => setBig(null)} onKeyDown={(e) => e.key === 'Escape' && setBig(null)}>
          <Button autoFocus variant="outline" size="icon" aria-label="Close" className="absolute right-4 top-4"><X /></Button>
          <img src={src(big)} alt={big.caption || 'Site'} crossOrigin="use-credentials" className="max-h-full max-w-full rounded-lg" />
        </div>
      )}
    </Panel>
  );
}
