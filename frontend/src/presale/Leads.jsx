/**
 * The leads of one part, Pre-sale or Sale: a box for each stage on top (click to filter),
 * then the list or the board. /leads alone opens the part this person works on.
 */
import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowUpDown, BadgeCheck, Building2, CalendarCheck, CalendarDays, CalendarPlus, CircleX, Download, Eye, FilePlus2, Flame, Handshake,
  HardHat, LayoutGrid, List, MapPin, PackageCheck, PencilRuler, PhoneCall, PhoneMissed, PhoneOff, Plus, RotateCcw, Snowflake, Sun,
  Trophy, UserCheck, UserPlus, Users,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { Choice, Empty, Loaded, Panel, Table } from './ui';
import {
  PROJECT_TYPES, STAGE_NAMES, TRACKS, clockText, dayOnly, download, initials, rupees, shortRupees, todayIst, useAction, useLoad, useSlow,
} from './lib';
import { Check, Pager, RatingPill, SearchBox, StagePill } from './kit';
import LeadForm from './LeadForm';
import { usePeople, useSession } from './session';

const SORTS = [['newest', 'Newest first'], ['oldest', 'Oldest first'], ['activity', 'Last activity'], ['value', 'Highest value'], ['name', 'Name']];
const DATES = [['', 'Any date'], ['today', 'Today'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['month', 'This month'], ['fy', 'This financial year']];
const FILTERS = ['stage', 'owner', 'source', 'rating'];
const SIZE = 20;

const ICONS = {
  new_lead: UserPlus, rnr: PhoneMissed, new_rnr: PhoneOff, follow_up: PhoneCall, package_sent: PackageCheck, appointment: CalendarCheck,
  office_visit: Building2, new_appointment: CalendarPlus, sale_office_visit: Building2, sale_follow_up: PhoneCall, re_request: FilePlus2,
  re_planning: PencilRuler, re_client: UserCheck, land_visit: MapPin, projects_visit: HardHat, deal_close: Handshake,
  accountant_approval: BadgeCheck, revision: RotateCcw, won: Trophy, lost: CircleX,
};
// Warm tones of the brand, all dark enough for white text. Lost is grey.
const TONES = [
  'from-[#B14E2F] to-[#8A3A22]', 'from-[#9A4226] to-[#6B2D1B]', 'from-[#B54708] to-[#8A3A12]', 'from-[#7C4A2D] to-[#5C3520]',
  'from-[#A3472A] to-[#7A3420]', 'from-[#8A3A22] to-[#5C2617]', 'from-[#9A5B13] to-[#70420E]',
];
const TOTAL_TONE = 'from-[#6B2D1B] via-[#8A3A22] to-[#B14E2F]';
const LOST_TONE = 'from-[#57534E] to-[#3A3633]';
const PRIORITY = [['hot', 'P1', Flame], ['warm', 'P2', Sun], ['cold', 'P3', Snowflake]];

/** April to March, as Indian businesses count it: "2026-27". */
export function financialYear(day = todayIst()) {
  const [year, month] = day.split('-').map(Number);
  const first = month >= 4 ? year : year - 1;
  return `${first}-${String((first + 1) % 100).padStart(2, '0')}`;
}

function dayBefore(day, days) {
  const at = new Date(`${day}T00:00:00Z`);
  at.setUTCDate(at.getUTCDate() - days);
  return at.toISOString().slice(0, 10);
}

/** The first and last day of a choice in DATES, as the server wants them. */
function dateRange(choice) {
  const today = todayIst();
  if (!choice) return {};
  if (choice === 'today') return { start: today, end: today };
  if (choice === 'month') return { start: `${today.slice(0, 8)}01`, end: today };
  if (choice === 'fy') return { start: `${financialYear(today).slice(0, 4)}-04-01`, end: today };
  return { start: dayBefore(today, Number(choice) - 1), end: today };
}

/** /leads: the part of the person, keeping the search and filters of the address. */
export function LeadsHome() {
  const { can } = useSession();
  const { search } = useLocation();
  const stage = new URLSearchParams(search).get('stage');
  const mine = Object.keys(TRACKS).filter((t) => can(`${t}.view`));
  const fits = mine.find((t) => TRACKS[t].stages.some(([k]) => k === stage)) || (stage === 'won' && mine.includes('sale') ? 'sale' : mine[0]);
  if (!fits) return <Empty title="No leads for your role">Ask the Business Owner to give your role Pre-sale or Sale.</Empty>;
  return <Navigate to={`${TRACKS[fits].path}${search}`} replace />;
}

export default function Leads({ track }) {
  const part = TRACKS[track];
  const { can, options } = useSession();
  const people = usePeople(`${track}.view`);
  const go = useNavigate();
  // The filters live in the address, so Back and shared links keep them.
  const [params, setParams] = useSearchParams();
  const get = (key) => params.get(key) || '';
  const [search, setSearch] = useState(get('search'));
  const slow = useSlow(search);
  const board = get('view') === 'board';
  const page = Number(get('page')) || 1;
  const [run, busy] = useAction();

  const put = (changes) => setParams((old) => {
    const next = new URLSearchParams(old);
    if (!('page' in changes)) next.delete('page');
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    return next;
  }, { replace: true });
  useEffect(() => { if (slow !== (params.get('search') || '')) put({ search: slow }); }, [slow]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setSearch(params.get('search') || ''); }, [track]); // eslint-disable-line react-hooks/exhaustive-deps

  const filters = {
    track, search: get('search'), archived: get('archived') === '1', ...dateRange(get('date')),
    ...Object.fromEntries(FILTERS.map((f) => [f, get(f)])),
  };
  const used = filters.search || filters.archived || get('date') || FILTERS.some((f) => filters[f]);
  const summary = useLoad('/leads/summary', { ...filters, stage: '', rating: '' });
  const list = useLoad(board ? null : '/leads', { ...filters, sort: get('sort') || 'newest', page, size: SIZE });
  const columns = useLoad(board ? '/leads/board' : null, { ...filters, stage: '' });
  const close = () => put({ new: '', page: page > 1 ? String(page) : '' });
  const pick = (key, empty, values, label) => (
    <Choice aria-label={label} className="w-auto max-w-[12rem] rounded-xl bg-card" value={get(key)} onChange={(v) => put({ [key]: v })} empty={empty} options={values} />
  );
  const creates = can('leads.create') && (track === 'presale' || !can('presale.view'));

  return (
    <div className="mx-auto w-full max-w-7xl px-4 pb-10 pt-2 sm:px-6 lg:px-8" data-testid={`leads-${track}`}>
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">
            {part.name} <span aria-hidden="true">·</span> <span className="text-primary-strong">Financial year {financialYear()}</span>
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight" data-testid="page-title">{part.title}</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          {can('leads.export') && <Button variant="outline" className="rounded-xl" disabled={busy} onClick={() => run(() => download('/leads/export', filters))}><Download /> Download</Button>}
          {creates && <Button className="rounded-xl" onClick={() => put({ new: '1' })} data-testid="new-enquiry"><Plus /> Create lead</Button>}
        </div>
      </div>

      <Loaded state={summary}>
        {(data) => (
          <Boxes
            data={data}
            track={track}
            stage={get('stage')}
            rating={get('rating')}
            onStage={(stage) => put({ stage: stage === get('stage') ? '' : stage, rating: '' })}
            onRating={(rating) => put({ rating: rating === get('rating') ? '' : rating, stage: '' })}
            onAll={() => put({ stage: '', rating: '' })}
          />
        )}
      </Loaded>

      <div className="mb-4 mt-6 flex flex-wrap items-center gap-2">
        <SearchBox value={search} onChange={setSearch} placeholder="Search leads by name, phone or number" className="sm:w-80 lg:w-96 [&_input]:rounded-xl [&_input]:bg-card" />
        {!board && (
          <span className="relative inline-flex items-center">
            <ArrowUpDown className="pointer-events-none absolute left-3 h-4 w-4 text-muted-foreground" aria-hidden="true" />
            <Choice aria-label="Order" className="w-auto rounded-xl bg-card pl-9" value={get('sort') || 'newest'} onChange={(v) => put({ sort: v === 'newest' ? '' : v })} options={SORTS} />
          </span>
        )}
        <span className="relative inline-flex items-center">
          <CalendarDays className="pointer-events-none absolute left-3 h-4 w-4 text-muted-foreground" aria-hidden="true" />
          <Choice aria-label="Date" className="w-auto rounded-xl bg-card pl-9" value={get('date')} onChange={(v) => put({ date: v })} options={DATES} />
        </span>
        {pick('source', 'All sources', options.sources.map((s) => [s, s]), 'Source')}
        {can('leads.view_all') && pick('owner', 'All people', people, 'Assigned to')}
        {can('leads.archive') && <Check checked={filters.archived} onChange={(v) => put({ archived: v ? '1' : '' })}>Archived</Check>}
        {used && <Button variant="ghost" size="sm" onClick={() => { setSearch(''); setParams(board ? { view: 'board' } : {}, { replace: true }); }}>Clear</Button>}
        <div className="ml-auto inline-flex overflow-hidden rounded-xl border border-border bg-card" role="group" aria-label="View">
          <button type="button" aria-pressed={board} onClick={() => put({ view: 'board' })} data-testid="board-view" className={cn('inline-flex items-center gap-2 px-3.5 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', board ? 'bg-primary text-primary-foreground' : 'hover:bg-muted')}><LayoutGrid className="h-4 w-4" /> Kanban</button>
          <button type="button" aria-pressed={!board} onClick={() => put({ view: '' })} className={cn('inline-flex items-center gap-2 px-3.5 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', !board ? 'bg-primary text-primary-foreground' : 'hover:bg-muted')}><List className="h-4 w-4" /> List</button>
        </div>
      </div>

      {board ? <Loaded state={columns}>{(data) => <Board columns={data} track={track} />}</Loaded> : (
        <Panel flush className="rounded-2xl">
          <Loaded state={list}>
            {({ rows, total }) => (rows.length ? (
              <>
                <Rows rows={rows} track={track} loading={list.loading} onOpen={(id) => go(`/leads/${id}`)} />
                <Pager page={page} size={SIZE} total={total} onChange={(p) => put({ page: p > 1 ? String(p) : '' })} />
              </>
            ) : used ? <Empty title="No leads match">Try other words, or clear the filters.</Empty> : (
              <Empty title="No leads yet" action={creates && <Button onClick={() => put({ new: '1' })}><Plus /> Create lead</Button>}>
                {track === 'sale' ? 'A lead shows here when Pre-sale sends it to Sale.' : creates ? 'Add the first lead to start.' : 'A lead shows here when a manager gives it to you.'}
              </Empty>
            ))}
          </Loaded>
        </Panel>
      )}
      {params.get('new') && creates && <LeadForm track={track} onClose={close} onSaved={({ lead_id }) => go(`/leads/${lead_id}`)} />}
    </div>
  );
}

// ==================== The boxes ====================

function Box({ label, count, note, icon: Icon, tone, active, onClick, testid }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      data-testid={testid}
      className={cn(
        'group relative flex min-h-[7.5rem] flex-col overflow-hidden rounded-2xl bg-gradient-to-br p-4 text-left text-white shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2',
        tone, active && 'ring-2 ring-[#171310] ring-offset-2 ring-offset-canvas dark:ring-white',
      )}
    >
      <span className="pointer-events-none absolute -right-6 -top-8 h-24 w-24 rounded-full bg-white/[0.08]" aria-hidden="true" />
      <span className="flex items-start justify-between gap-2">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/15"><Icon className="h-[18px] w-[18px]" aria-hidden="true" /></span>
        {active && <span className="rounded-full bg-white/20 px-2 py-0.5 text-[11px] font-semibold">Showing</span>}
      </span>
      <span className="mt-3 line-clamp-2 text-[13px] font-medium leading-tight text-white/90">{label}</span>
      <span className="mt-auto flex items-end justify-between gap-2 pt-1">
        <span className="text-2xl font-semibold tabular-nums tracking-tight">{count}</span>
        {note && <span className="truncate pb-1 text-xs text-white/80">{note}</span>}
      </span>
    </button>
  );
}

function Boxes({ data, track, stage, rating, onStage, onRating, onAll }) {
  const share = (n) => (data.total ? `${Math.round((n * 100) / data.total)}%` : '');
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6" data-testid="stage-boxes">
        <Box label="Total leads" count={data.total} note={data.value ? shortRupees(data.value) : ''} icon={Users} tone={TOTAL_TONE} active={!stage && !rating} onClick={onAll} testid="box-total" />
        {data.stages.map((s, i) => (
          <Box
            key={s.stage}
            label={s.name}
            count={s.count}
            note={track === 'sale' && s.value ? shortRupees(s.value) : share(s.count)}
            icon={ICONS[s.stage] || Users}
            tone={s.stage === 'lost' ? LOST_TONE : TONES[i % TONES.length]}
            active={stage === s.stage}
            onClick={() => onStage(s.stage)}
            testid={`box-${s.stage}`}
          />
        ))}
      </div>
      {track === 'sale' && (
        <div className="grid grid-cols-3 gap-3 lg:max-w-2xl" aria-label="Priority of open leads">
          {PRIORITY.map(([key, label, Icon], i) => (
            <Box key={key} label={`${label} priority`} count={data.ratings[key].count} note={shortRupees(data.ratings[key].value)} icon={Icon} tone={TONES[(i + 2) % TONES.length]} active={rating === key} onClick={() => onRating(key)} testid={`box-${label}`} />
          ))}
        </div>
      )}
    </div>
  );
}

// ==================== The list and the board ====================

function Avatar({ name, className }) {
  return <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#171310] text-xs font-semibold text-white dark:bg-[#3A302A]', className)} aria-hidden="true">{initials(name) || '–'}</span>;
}

/** On the Sale page Hot, Warm and Cold are called P1, P2 and P3. */
export function Priority({ rating }) {
  const found = PRIORITY.find(([key]) => key === rating);
  if (!found) return <span className="text-muted-foreground">–</span>;
  const [, label, Icon] = found;
  return <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs font-semibold"><Icon className="h-3 w-3" aria-hidden="true" />{label}</span>;
}

function FollowUpDate({ at }) {
  if (!at) return <span className="text-muted-foreground">–</span>;
  const late = at < new Date().toISOString();
  return (
    <span className={cn('inline-block whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium leading-snug', late ? 'bg-[#FEF3F2] text-[#B42318] dark:bg-[#B42318]/15 dark:text-[#FDA29B]' : 'bg-muted text-foreground')} title={late ? 'Late' : undefined}>
      {dayOnly(at)}<span className="block font-normal opacity-80">{late ? 'Late, ' : ''}{clockText(at)}</span>
    </span>
  );
}

function Rows({ rows, track, loading, onOpen }) {
  const sale = track === 'sale';
  return (
    <Table className={cn('[&_td]:px-3 [&_th]:px-3', loading && 'opacity-60 transition-opacity')}>
      <thead>
        <tr>
          <th>Lead</th><th>Contact</th>{!sale && <th>Source</th>}<th>Assigned</th><th>Stage</th>
          {sale ? <><th>Priority</th><th className="text-right">Value</th></> : <th>Rating</th>}
          <th>Follow-up</th><th>Created</th><th className="text-right">Actions</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.lead_id} onClick={() => onOpen(r.lead_id)} className="cursor-pointer transition-colors hover:bg-muted/50" data-testid="lead-row">
            <td className="min-w-[12rem]">
              <span className="flex items-center gap-3">
                <Avatar name={r.name} className="bg-primary dark:bg-primary" />
                <span className="min-w-0">
                  <Link to={`/leads/${r.lead_id}`} onClick={(e) => e.stopPropagation()} className="block truncate font-medium underline-offset-4 hover:underline">{r.name}</Link>
                  <span className="block truncate text-xs text-muted-foreground">{r.number}{r.location ? ` · ${r.location}` : ''}</span>
                </span>
              </span>
            </td>
            <td className="whitespace-nowrap text-xs"><span className="block text-sm">{r.phone}</span>{r.email && <span className="block text-muted-foreground">{r.email}</span>}</td>
            {!sale && <td><span className="whitespace-nowrap rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium">{r.source || '–'}</span></td>}
            <td className="whitespace-nowrap"><span className="flex items-center gap-2"><Avatar name={r.owner_name} className="h-7 w-7 text-[11px]" />{r.owner_name || '–'}</span></td>
            <td><StagePill stage={r.stage} /></td>
            {sale ? (
              <>
                <td><Priority rating={r.rating} /></td>
                <td className="whitespace-nowrap text-right tabular-nums">{r.value ? rupees(r.value) : '–'}</td>
              </>
            ) : <td className="whitespace-nowrap"><RatingPill rating={r.rating} /></td>}
            <td><FollowUpDate at={r.next_followup_at} /></td>
            <td className="whitespace-nowrap text-muted-foreground">{dayOnly(r.created_at)}</td>
            <td className="text-right">
              <Link to={`/leads/${r.lead_id}`} onClick={(e) => e.stopPropagation()} aria-label={`Open ${r.name}`} className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Eye className="h-4 w-4" /></Link>
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Board({ columns, track }) {
  return (
    <div className="flex gap-3 overflow-x-auto pb-4" data-testid="board">
      {columns.map((c) => (
        <section key={c.stage} className="w-64 shrink-0 rounded-2xl bg-muted/60 p-2" aria-label={c.name}>
          <header className="flex items-baseline justify-between px-2 py-1.5">
            <h2 className="text-sm font-semibold">{STAGE_NAMES[c.stage] || c.name} <span className="font-normal text-muted-foreground">{c.count}</span></h2>
            <span className="text-xs text-muted-foreground">{c.value ? shortRupees(c.value) : ''}</span>
          </header>
          <div className="space-y-2">
            {c.rows.map((r) => (
              <Link key={r.lead_id} to={`/leads/${r.lead_id}`} className="block rounded-xl border border-border bg-card p-3 text-sm shadow-xs transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <span className="flex items-start justify-between gap-2"><span className="min-w-0 truncate font-medium">{r.name}</span>{r.rating && (track === 'sale' ? <Priority rating={r.rating} /> : <RatingPill rating={r.rating} />)}</span>
                <span className="mt-1 block truncate text-xs text-muted-foreground">{PROJECT_TYPES[r.project_type]}{r.location ? `, ${r.location}` : ''}</span>
                <span className="mt-2 flex justify-between gap-2 text-xs"><span className="font-medium">{r.value ? shortRupees(r.value) : ''}</span><span className="truncate text-muted-foreground">{r.owner_name}</span></span>
              </Link>
            ))}
            {c.count > c.rows.length && <Link to={`${TRACKS[track].path}?stage=${c.stage}`} className="block px-2 py-1 text-xs text-primary-strong underline-offset-4 hover:underline">See all {c.count}</Link>}
            {!c.count && <p className="px-2 py-4 text-center text-xs text-muted-foreground">Empty</p>}
          </div>
        </section>
      ))}
    </div>
  );
}
