import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Download, LayoutGrid, List, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Choice, Empty, Loaded, Page, Panel, Table } from './ui';
import { PROJECT_TYPES, STAGES, ago, download, rupees, shortRupees, useAction, useLoad, useSlow } from './lib';
import { Check, Pager, RatingPill, SearchBox, StagePill } from './kit';
import LeadForm from './LeadForm';
import { usePeople, useSession } from './session';

const SORTS = [['newest', 'Newest first'], ['activity', 'Last activity'], ['score', 'Best score'], ['value', 'Highest value'], ['name', 'Name'], ['oldest', 'Oldest first']];
const FILTERS = ['stage', 'owner', 'source', 'rating', 'project_type'];
const SIZE = 20;

export default function Leads() {
  const { can, options } = useSession();
  const people = usePeople('leads.edit');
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

  const filters = { search: get('search'), archived: get('archived') === '1', ...Object.fromEntries(FILTERS.map((f) => [f, get(f)])) };
  const used = filters.search || filters.archived || FILTERS.some((f) => filters[f]);
  const list = useLoad(board ? null : '/leads', { ...filters, sort: get('sort') || 'newest', page, size: SIZE });
  const columns = useLoad(board ? '/leads/board' : null, { ...filters, stage: '' });
  const close = () => put({ new: '', page: page > 1 ? String(page) : '' });
  const pick = (key, empty, values, label) => <Choice aria-label={label} className="w-auto max-w-[11rem]" value={get(key)} onChange={(v) => put({ [key]: v })} empty={empty} options={values} />;

  return (
    <Page
      title="Leads"
      className="max-w-7xl"
      actions={(
        <>
          {can('leads.export') && <Button variant="outline" disabled={busy} onClick={() => run(() => download('/leads/export', filters))}><Download /> Download</Button>}
          {can('leads.create') && <Button onClick={() => put({ new: '1' })} data-testid="new-enquiry"><Plus /> New enquiry</Button>}
        </>
      )}
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <SearchBox value={search} onChange={setSearch} placeholder="Name, phone or number" />
        {!board && pick('stage', 'All stages', [['open', 'All open'], ...STAGES, ['won', 'Won'], ['lost', 'Lost']], 'Stage')}
        {pick('rating', 'All ratings', [['hot', 'Hot'], ['warm', 'Warm'], ['cold', 'Cold'], ['none', 'Not scored']], 'Rating')}
        {pick('source', 'All sources', options.sources.map((s) => [s, s]), 'Source')}
        {pick('project_type', 'All projects', Object.entries(PROJECT_TYPES), 'Project type')}
        {can('leads.view_all') && pick('owner', 'All owners', people, 'Owner')}
        {!board && <Choice aria-label="Order" className="w-auto" value={get('sort') || 'newest'} onChange={(v) => put({ sort: v === 'newest' ? '' : v })} options={SORTS} />}
        {can('leads.archive') && <Check checked={filters.archived} onChange={(v) => put({ archived: v ? '1' : '' })}>Archived</Check>}
        {used && <Button variant="ghost" size="sm" onClick={() => { setSearch(''); setParams(board ? { view: 'board' } : {}, { replace: true }); }}>Clear</Button>}
        <div className="ml-auto inline-flex rounded-lg border border-border bg-card p-0.5" role="group" aria-label="View">
          <Button variant={board ? 'ghost' : 'soft'} size="sm" aria-pressed={!board} onClick={() => put({ view: '' })}><List /> List</Button>
          <Button variant={board ? 'soft' : 'ghost'} size="sm" aria-pressed={board} onClick={() => put({ view: 'board' })} data-testid="board-view"><LayoutGrid /> Board</Button>
        </div>
      </div>

      {board ? <Loaded state={columns}>{(data) => <Board columns={data} />}</Loaded> : (
        <Panel flush>
          <Loaded state={list}>
            {({ rows, total }) => (rows.length ? (
              <>
                <Table className={list.loading ? 'opacity-60 transition-opacity' : ''}>
                  <thead><tr><th>Lead</th><th>Stage</th><th>Rating</th><th>Source</th><th className="text-right">Value</th><th>Owner</th><th>Last activity</th></tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.lead_id} onClick={() => go(`/leads/${r.lead_id}`)} className="cursor-pointer transition-colors hover:bg-muted/50" data-testid="lead-row">
                        <td className="min-w-[14rem]">
                          <Link to={`/leads/${r.lead_id}`} onClick={(e) => e.stopPropagation()} className="font-medium underline-offset-4 hover:underline">{r.name}</Link>
                          <span className="block text-xs text-muted-foreground">{r.number} · {r.phone}{r.location ? ` · ${r.location}` : ''}</span>
                        </td>
                        <td><StagePill stage={r.stage} /></td>
                        <td className="whitespace-nowrap"><RatingPill rating={r.rating} score={r.score} /></td>
                        <td className="whitespace-nowrap">{r.source}</td>
                        <td className="whitespace-nowrap text-right tabular-nums">{r.value ? rupees(r.value) : '–'}</td>
                        <td className="whitespace-nowrap">{r.owner_name}</td>
                        <td className="whitespace-nowrap text-muted-foreground">{ago(r.last_activity_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
                <Pager page={page} size={SIZE} total={total} onChange={(p) => put({ page: p > 1 ? String(p) : '' })} />
              </>
            ) : used ? <Empty title="No leads match">Try other words, or clear the filters.</Empty> : (
              <Empty title="No leads yet" action={can('leads.create') && <Button onClick={() => put({ new: '1' })}><Plus /> New enquiry</Button>}>
                {can('leads.create') ? 'Add the first enquiry to start.' : 'A lead shows here when a manager gives it to you.'}
              </Empty>
            ))}
          </Loaded>
        </Panel>
      )}
      {params.get('new') && can('leads.create') && <LeadForm onClose={close} onSaved={({ lead_id }) => go(`/leads/${lead_id}`)} />}
    </Page>
  );
}

function Board({ columns }) {
  return (
    <div className="flex gap-3 overflow-x-auto pb-4" data-testid="board">
      {columns.map((c) => (
        <section key={c.stage} className="w-64 shrink-0 rounded-2xl bg-muted/60 p-2" aria-label={c.name}>
          <header className="flex items-baseline justify-between px-2 py-1.5">
            <h2 className="text-sm font-semibold">{c.name} <span className="font-normal text-muted-foreground">{c.count}</span></h2>
            <span className="text-xs text-muted-foreground">{c.value ? shortRupees(c.value) : ''}</span>
          </header>
          <div className="space-y-2">
            {c.rows.map((r) => (
              <Link key={r.lead_id} to={`/leads/${r.lead_id}`} className="block rounded-xl border border-border bg-card p-3 text-sm shadow-xs transition-shadow hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <span className="flex items-start justify-between gap-2"><span className="min-w-0 truncate font-medium">{r.name}</span>{r.rating && <RatingPill rating={r.rating} />}</span>
                <span className="mt-1 block truncate text-xs text-muted-foreground">{PROJECT_TYPES[r.project_type]}{r.location ? `, ${r.location}` : ''}</span>
                <span className="mt-2 flex justify-between gap-2 text-xs"><span className="font-medium">{r.value ? shortRupees(r.value) : ''}</span><span className="truncate text-muted-foreground">{r.owner_name}</span></span>
              </Link>
            ))}
            {c.count > c.rows.length && <Link to={`/leads?stage=${c.stage}`} className="block px-2 py-1 text-xs text-primary-strong underline-offset-4 hover:underline">See all {c.count}</Link>}
            {!c.count && <p className="px-2 py-4 text-center text-xs text-muted-foreground">Empty</p>}
          </div>
        </section>
      ))}
    </div>
  );
}
