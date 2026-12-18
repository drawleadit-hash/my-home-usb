/** The charts of the dashboard and the reports, in plain HTML and SVG. */
import { useEffect, useId, useRef, useState } from 'react';
import { cn } from '@/lib/utils';

// The colours are checked for colour blindness and contrast on the card colour, in light and dark.
const BAR = 'bg-[#B14E2F] dark:bg-[#CD7051]';

/** One bar for each row. `rows`: {key, name, value, label, note}. The note shows on hover and focus. */
export function Bars({ rows, empty = 'Nothing to show yet.' }) {
  const top = Math.max(...rows.map((r) => r.value), 0);
  if (!top) return <p className="py-6 text-center text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="space-y-1">
      {rows.map((row) => (
        <li key={row.key || row.name} className="group relative flex w-full items-center gap-3 rounded-lg px-1 py-1" tabIndex={row.note ? 0 : undefined}>
          <span className="w-28 shrink-0 truncate text-left text-sm text-muted-foreground sm:w-36">{row.name}</span>
          <span className="relative flex h-5 min-w-0 flex-1 items-center border-l border-border">
            <span className={cn('h-full rounded-r transition-opacity group-hover:opacity-80', BAR)} style={{ width: `calc((100% - 4rem) * ${row.value / top})`, minWidth: row.value ? 3 : 0 }} />
            <span className="ml-2 whitespace-nowrap text-sm font-medium tabular-nums">{row.label ?? row.value}</span>
          </span>
          {row.note && <span className="pointer-events-none absolute -top-8 right-0 z-10 hidden whitespace-nowrap rounded-lg bg-foreground px-2.5 py-1 text-xs text-background shadow-md group-hover:block group-focus-visible:block">{row.note}</span>}
        </li>
      ))}
    </ul>
  );
}

/** The width of a box in pixels, so that text in a chart has the same size on every screen. */
function useWidth() {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  return [box, width];
}

/** A soft line through the points that never goes above or below them. */
function softLine(points) {
  return points.map(([x, y], i) => {
    if (!i) return `M${x},${y}`;
    const [px, py] = points[i - 1];
    const half = (px + x) / 2;
    return `C${half},${py} ${half},${y} ${x},${y}`;
  }).join('');
}

function niceTop(n) {
  if (n <= 0) return 1;
  const step = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 3, 4, 5, 6, 8, 10].map((x) => x * step).find((x) => x >= n);
}

/** Which point is under the finger or the mouse; the arrow keys work too. */
function usePoint(count, first, gap) {
  const [on, setOn] = useState(null);
  const keep = (i) => Math.max(0, Math.min(count - 1, i));
  const near = (e) => setOn(keep(Math.round((e.clientX - e.currentTarget.getBoundingClientRect().left - first) / gap)));
  return [on, {
    tabIndex: 0,
    onPointerMove: near,
    onPointerDown: near,
    onPointerLeave: () => setOn(null),
    onFocus: () => setOn((old) => old ?? count - 1),
    onBlur: () => setOn(null),
    onKeyDown: (e) => {
      const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (by) { e.preventDefault(); setOn((old) => keep((old ?? count - 1) + by)); }
    },
  }];
}

const Tip = ({ x, width, top = 0, children }) => (
  <div className="pointer-events-none absolute z-10 w-max -translate-x-1/2 rounded-xl bg-[#171310] px-3 py-2 text-xs text-white shadow-lg dark:border dark:border-white/15" style={{ left: Math.max(84, Math.min(width - 84, x)), top }}>{children}</div>
);

/** The white line on the brick card. `points`: {name, value, label} */
export function Spark({ points, label }) {
  const [box, width] = useWidth();
  const id = useId();
  const height = 96;
  const gap = (width - 12) / (points.length - 1);
  const top = Math.max(...points.map((p) => p.value), 1);
  const at = points.map((p, i) => [6 + gap * i, 10 + (height - 20) * (1 - p.value / top)]);
  const [on, events] = usePoint(points.length, 6, gap);
  const dot = at[on ?? points.length - 1];
  return (
    <div ref={box} className="relative h-24 cursor-crosshair rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-white/70" role="img" aria-label={`${label}: ${points.map((p) => `${p.name} ${p.label}`).join(', ')}`} {...events}>
      {width > 0 && (
        <svg width={width} height={height} className="block">
          <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#fff" stopOpacity="0.28" /><stop offset="1" stopColor="#fff" stopOpacity="0" /></linearGradient></defs>
          <path d={`${softLine(at)}V${height}H${at[0][0]}Z`} fill={`url(#${id})`} />
          <path d={softLine(at)} fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
          {on !== null && <line x1={dot[0]} x2={dot[0]} y1="0" y2={height} stroke="#fff" strokeOpacity="0.5" />}
          <circle cx={dot[0]} cy={dot[1]} r="5" fill="#fff" stroke="#923F26" strokeWidth="2" />
        </svg>
      )}
      {on !== null && <Tip x={dot[0]} width={width} top={-44}><span className="block text-white/70">{points[on].name}</span><b>{points[on].label}</b></Tip>}
    </div>
  );
}

const LINES = {
  won: { line: 'stroke-[#B14E2F] dark:stroke-[#CD7051]', fill: 'fill-[#B14E2F] dark:fill-[#CD7051]', key: 'bg-[#B14E2F] dark:bg-[#CD7051]' },
  came: { line: 'stroke-[#78716C] dark:stroke-[#A8A29E]', fill: 'fill-[#78716C] dark:fill-[#A8A29E]', key: 'bg-[#78716C] dark:bg-[#A8A29E]' },
};

/** Two lines in rupees on one scale. `rows`: {month, enquiries, enquiry_value, won, won_value} */
export function Trend({ rows, money }) {
  const [box, width] = useWidth();
  const id = useId();
  const height = 200, left = 52, right = 14, upper = 10, bottom = 26;
  const top = niceTop(Math.max(...rows.flatMap((r) => [r.enquiry_value, r.won_value])));
  const gap = (width - left - right) / (rows.length - 1);
  const x = (i) => left + gap * i;
  const y = (v) => upper + (height - upper - bottom) * (1 - v / top);
  const [on, events] = usePoint(rows.length, left, gap);
  const name = (m, year) => new Date(`${m}-01T00:00:00Z`).toLocaleDateString('en-IN', { month: 'short', timeZone: 'UTC', ...(year ? { year: 'numeric' } : {}) });
  const path = (key) => softLine(rows.map((r, i) => [x(i), y(r[key])]));
  const each = gap < 34 ? 2 : 1; // every second month when there is little room
  const key = (line, text) => <span className="flex items-center gap-2"><span className={cn('h-1 w-4 rounded-full', LINES[line].key)} />{text}</span>;
  return (
    <figure>
      <figcaption className="mb-3 flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">{key('won', 'Onboarded')}{key('came', 'New enquiries')}</figcaption>
      <div ref={box} className="relative h-[200px] cursor-crosshair rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring" role="img" aria-label={rows.map((r) => `${name(r.month, true)}: ${r.enquiries} enquiries ${money(r.enquiry_value)}, ${r.won} won ${money(r.won_value)}`).join('. ')} {...events}>
        {width > 0 && (
          <svg width={width} height={height} className="block">
            <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#B14E2F" stopOpacity="0.28" /><stop offset="1" stopColor="#B14E2F" stopOpacity="0" /></linearGradient></defs>
            {[0, top / 2, top].map((t) => (
              <g key={t}>
                <line x1={left} x2={width - right} y1={y(t)} y2={y(t)} className="stroke-border" />
                <text x={left - 10} y={y(t) + 4} textAnchor="end" className="fill-muted-foreground text-[11px] tabular-nums">{t > 1 ? money(t) : t === 0 ? '0' : ''}</text>
              </g>
            ))}
            {rows.map((r, i) => ((rows.length - 1 - i) % each ? null : <text key={r.month} x={x(i)} y={height - 6} textAnchor="middle" className="fill-muted-foreground text-[11px]">{name(r.month)}</text>))}
            {on !== null && <line x1={x(on)} x2={x(on)} y1={upper} y2={y(0)} className="stroke-foreground/30" />}
            <path d={path('enquiry_value')} fill="none" strokeWidth="2" className={LINES.came.line} strokeLinecap="round" />
            <path d={`${path('won_value')}V${y(0)}H${x(0)}Z`} fill={`url(#${id})`} />
            <path d={path('won_value')} fill="none" strokeWidth="2" className={LINES.won.line} strokeLinecap="round" />
            {on !== null && [['enquiry_value', 'came'], ['won_value', 'won']].map(([k, n]) => <circle key={k} cx={x(on)} cy={y(rows[on][k])} r="5" strokeWidth="2" className={cn('stroke-card', LINES[n].fill)} />)}
          </svg>
        )}
        {on !== null && (
          <Tip x={x(on)} width={width} top={-30}>
            <span className="mb-1 block text-white/70">{name(rows[on].month, true)}</span>
            <span className="block"><b>{money(rows[on].won_value)}</b> onboarded, {rows[on].won} {rows[on].won === 1 ? 'project' : 'projects'}</span>
            <span className="block"><b>{money(rows[on].enquiry_value)}</b> new, {rows[on].enquiries} {rows[on].enquiries === 1 ? 'enquiry' : 'enquiries'}</span>
          </Tip>
        )}
      </div>
    </figure>
  );
}

const TICKS = 33;

/** How many of the ticks each part gets: by size, and at least one when there is something. */
export function shareTicks(values) {
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const total = sum(values);
  if (!total) return values.map(() => 0);
  const exact = values.map((v) => (v * TICKS) / total);
  const ticks = exact.map((v, i) => (values[i] ? Math.max(1, Math.floor(v)) : 0));
  const next = values.map((_, i) => i).filter((i) => values[i]).sort((a, b) => (exact[b] % 1) - (exact[a] % 1));
  for (let n = 0; sum(ticks) < TICKS; n += 1) ticks[next[n % next.length]] += 1;
  while (sum(ticks) > TICKS) ticks[ticks.indexOf(Math.max(...ticks))] -= 1;
  return ticks;
}

/** A half circle of ticks. `parts`: {key, name, value, stroke} */
export function Dial({ parts, title, value, active }) {
  const owner = shareTicks(parts.map((p) => p.value)).flatMap((n, i) => Array(n).fill(parts[i]));
  return (
    <div className="relative mx-auto w-full max-w-[21rem]">
      <svg viewBox="0 0 320 170" className="block w-full" role="img" aria-label={parts.map((p) => `${p.name}: ${p.value}`).join(', ')}>
        {Array.from({ length: TICKS }, (_, i) => {
          const angle = Math.PI * (1 - (i + 0.5) / TICKS);
          const point = (r) => [160 + r * Math.cos(angle), 162 - r * Math.sin(angle)];
          const [[x1, y1], [x2, y2], [x3, y3]] = [point(106), point(146), point(90)];
          const part = owner[i];
          return (
            <g key={i} className={cn('transition-opacity', active && part?.key !== active && 'opacity-25')}>
              <line x1={x1} y1={y1} x2={x2} y2={y2} strokeWidth="8" strokeLinecap="round" className={part?.stroke || 'stroke-muted'} />
              <circle cx={x3} cy={y3} r="1.5" className="fill-muted-foreground/40" />
            </g>
          );
        })}
      </svg>
      <div className="absolute inset-x-0 bottom-1 text-center"><p className="text-sm text-muted-foreground">{title}</p><p className="text-3xl font-semibold tracking-tight" data-testid="dial-value">{value}</p></div>
    </div>
  );
}
