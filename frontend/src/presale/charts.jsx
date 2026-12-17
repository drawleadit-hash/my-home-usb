/** The charts of the dashboard and the reports, in plain HTML and SVG. */
import { useState } from 'react';
import { cn } from '@/lib/utils';

// Checked for colour blindness and contrast on the card colour, in light and dark.
const SERIES = ['bg-[#B14E2F] dark:bg-[#CD7051]', 'bg-[#2A78D6] dark:bg-[#3987E5]'];
const FILLS = ['fill-[#B14E2F] dark:fill-[#CD7051]', 'fill-[#2A78D6] dark:fill-[#3987E5]'];

/** One bar for each row. `rows`: {key, name, value, label, note}. The note shows on hover and focus. */
export function Bars({ rows, onPick, empty = 'Nothing to show yet.' }) {
  const top = Math.max(...rows.map((r) => r.value), 0);
  if (!top) return <p className="py-6 text-center text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="space-y-1">
      {rows.map((row) => {
        const body = (
          <>
            <span className="w-28 shrink-0 truncate text-left text-sm text-muted-foreground sm:w-36">{row.name}</span>
            <span className="relative flex h-5 min-w-0 flex-1 items-center border-l border-border">
              <span className={cn('h-full rounded-r transition-opacity group-hover:opacity-80', SERIES[0])} style={{ width: `calc((100% - 4rem) * ${row.value / top})`, minWidth: row.value ? 3 : 0 }} />
              <span className="ml-2 whitespace-nowrap text-sm font-medium tabular-nums">{row.label ?? row.value}</span>
            </span>
            {row.note && <span className="pointer-events-none absolute -top-8 right-0 z-10 hidden whitespace-nowrap rounded-lg bg-foreground px-2.5 py-1 text-xs text-background shadow-md group-hover:block group-focus-visible:block">{row.note}</span>}
          </>
        );
        const look = 'group relative flex w-full items-center gap-3 rounded-lg px-1 py-1';
        return (
          <li key={row.key || row.name}>
            {onPick
              ? <button type="button" onClick={() => onPick(row)} className={cn(look, 'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring hover:bg-muted/60')} aria-label={`${row.name}: ${row.label ?? row.value}${row.note ? `, ${row.note}` : ''}`}>{body}</button>
              : <div className={look} tabIndex={row.note ? 0 : undefined}>{body}</div>}
          </li>
        );
      })}
    </ul>
  );
}

const niceTop = (n) => {
  if (n <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 4, 5, 8, 10].map((x) => x * step).find((x) => x >= n);
};

/** Two columns for each month, on one scale. */
export function Months({ data, names }) {
  const [on, setOn] = useState(null);
  const keys = ['enquiries', 'won'];
  const top = niceTop(Math.max(...data.flatMap((d) => keys.map((k) => d[k])), 0));
  const W = 560, H = 210, left = 34, bottom = 28, upper = 12;
  const band = (W - left) / data.length;
  const y = (v) => upper + (H - bottom - upper) * (1 - v / top);
  const month = (m) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString('en-IN', { month: 'short', timeZone: 'UTC' });
  const column = (x, v) => {
    const h = y(0) - y(v);
    const r = Math.min(4, h);
    return `M${x},${y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${18 - 2 * r}q${r},0 ${r},${r}v${h - r}z`;
  };
  return (
    <figure>
      <figcaption className="mb-2 flex flex-wrap gap-4 text-sm text-muted-foreground">
        {names.map((n, i) => <span key={n} className="flex items-center gap-2"><span className={cn('h-2.5 w-2.5 rounded-sm', SERIES[i])} />{n}</span>)}
      </figcaption>
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={data.map((d) => `${month(d.month)}: ${d.enquiries} enquiries, ${d.won} won`).join('. ')}>
          {[0, top / 4, top / 2, (top * 3) / 4, top].filter((t) => Number.isInteger(t)).map((t) => (
            <g key={t}>
              <line x1={left} x2={W} y1={y(t)} y2={y(t)} className="stroke-border" strokeWidth="1" />
              <text x={left - 8} y={y(t) + 4} textAnchor="end" className="fill-muted-foreground text-[11px] max-sm:text-[20px] tabular-nums">{t}</text>
            </g>
          ))}
          {data.map((d, i) => {
            const x = left + band * i + band / 2;
            return (
              <g key={d.month} onPointerEnter={() => setOn(i)} onPointerLeave={() => setOn(null)} onFocus={() => setOn(i)} onBlur={() => setOn(null)} tabIndex={0} className="outline-none">
                <rect x={left + band * i} y={0} width={band} height={H} className={on === i ? 'fill-muted/60' : 'fill-transparent'} />
                {keys.map((k, n) => (d[k] ? <path key={k} d={column(x - 19 + n * 20, d[k])} className={FILLS[n]} /> : null))}
                <text x={x} y={H - 8} textAnchor="middle" className="fill-muted-foreground text-[11px] max-sm:text-[20px]">{month(d.month)}</text>
              </g>
            );
          })}
        </svg>
        {on !== null && (
          <div className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-md" style={{ left: `${Math.min(88, Math.max(14, ((left + band * (on + 0.5)) / W) * 100))}%` }}>
            <p className="mb-1 text-muted-foreground">{month(data[on].month)} {data[on].month.slice(0, 4)}</p>
            {keys.map((k, n) => <p key={k} className="flex items-center gap-2 whitespace-nowrap"><span className={cn('h-0.5 w-3', SERIES[n])} /><b>{data[on][k]}</b> {names[n]}</p>)}
          </div>
        )}
      </div>
    </figure>
  );
}
