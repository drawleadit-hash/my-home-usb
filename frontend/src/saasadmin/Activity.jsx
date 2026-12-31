/** The activity log: what every admin changed. */
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Loading, Notice, Panel } from '@/presale/ui';
import { SearchBox } from '@/presale/kit';
import { companyPath, errorText, Frame, useLoad, useTitle } from './shared';

const moment = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' });

export function ActivityList({ rows, linked }) {
  if (!rows.length) return <p className="px-5 py-4 text-sm text-muted-foreground">No changes.</p>;
  return (
    <ol className="divide-y divide-border">
      {rows.map((a) => (
        <li key={a.audit_id} className="px-5 py-3 text-sm">
          <p className="break-words">{linked ? <Link to={companyPath(a, 'history')} className="underline-offset-4 hover:underline">{a.text}</Link> : a.text}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">{a.admin_name} · {moment.format(new Date(a.at))}</p>
        </li>
      ))}
    </ol>
  );
}

export function Activity() {
  useTitle('Activity log');
  const activity = useLoad('/audit');
  const [search, setSearch] = useState('');
  const rows = useMemo(() => {
    const text = search.trim().toLowerCase();
    return (activity.data || []).filter((a) => !text || `${a.text} ${a.admin_name}`.toLowerCase().includes(text));
  }, [activity.data, search]);
  return (
    <Frame title="Activity log" about="The last 200 changes by every admin: companies, users, passwords, trials and payments." actions={<SearchBox value={search} onChange={setSearch} placeholder="Search the log" />}>
      <Panel flush>
        {activity.error && <Notice tone="bad" className="m-4">{errorText(activity.error)}</Notice>}
        {!activity.data ? !activity.error && <Loading /> : <ActivityList rows={rows} linked />}
      </Panel>
    </Frame>
  );
}
