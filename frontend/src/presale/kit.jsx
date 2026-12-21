/** Small pieces used by many Pre-Sales pages, on top of the basic ones in ui.jsx. */
import { useState } from 'react';
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Loader2, Plus, Search, Trash2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Pill } from './ui';
import { cn } from '@/lib/utils';
import { DOC_STATUS, RATINGS, STAGE_NAMES, stageTone } from './lib';

export const StagePill = ({ stage }) => <Pill tone={stageTone(stage)}>{STAGE_NAMES[stage] || stage}</Pill>;
export const DocPill = ({ status, expired }) => (
  <span className="inline-flex flex-wrap gap-1">
    <Pill tone={DOC_STATUS[status]?.[1]} data-testid="doc-status">{DOC_STATUS[status]?.[0] || status}</Pill>
    {expired && <Pill tone="bad">Expired</Pill>}
  </span>
);
export function RatingPill({ rating, score }) {
  if (!rating) return <span className="text-sm text-muted-foreground">Not scored</span>;
  const [name, tone] = RATINGS[rating];
  return <Pill tone={tone}>{name}{score !== undefined && score !== null ? ` · ${score}` : ''}</Pill>;
}

export function BusyButton({ busy, children, disabled, ...props }) {
  return <Button disabled={busy || disabled} {...props}>{busy && <Loader2 className="animate-spin" />}{children}</Button>;
}

export function SearchBox({ value, onChange, placeholder = 'Search', className }) {
  return (
    <div className={cn('relative w-full sm:w-72', className)}>
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
      <Input type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder} className="pl-9" maxLength={80} data-testid="search" />
    </div>
  );
}

export function Pager({ page, size, total, onChange }) {
  if (total <= size) return total ? <p className="px-4 py-3 text-sm text-muted-foreground">{total} in total</p> : null;
  const last = Math.ceil(total / size);
  return (
    <nav className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3 text-sm" aria-label="Pages">
      <span className="text-muted-foreground">{(page - 1) * size + 1} to {Math.min(page * size, total)} of {total}</span>
      <span className="flex items-center gap-2">
        <Button variant="outline" size="sm" onClick={() => onChange(page - 1)} disabled={page <= 1}><ChevronLeft /> Back</Button>
        <span className="tabular-nums">{page} / {last}</span>
        <Button variant="outline" size="sm" onClick={() => onChange(page + 1)} disabled={page >= last} data-testid="next-page">Next <ChevronRight /></Button>
      </span>
    </nav>
  );
}

/** A name and its value, for details that are only read. */
export function Facts({ items, className }) {
  return (
    <dl className={cn('grid gap-x-6 gap-y-4 sm:grid-cols-2', className)}>
      {items.filter(Boolean).map(([name, value]) => (
        <div key={name} className="min-w-0">
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="mt-0.5 break-words text-sm font-medium">{value || value === 0 ? value : <span className="font-normal text-muted-foreground">–</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Check({ checked, onChange, children, disabled, ...props }) {
  return (
    <label className={cn('flex items-start gap-2.5 text-sm', disabled ? 'opacity-60' : 'cursor-pointer')}>
      <input type="checkbox" checked={!!checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 accent-[hsl(var(--primary))]" {...props} />
      <span>{children}</span>
    </label>
  );
}

/** A list of texts: change, move, remove, add. Used for scope, terms and so on. */
export function LinesEditor({ value, onChange, disabled, placeholder = 'Add a line', label }) {
  const [next, setNext] = useState('');
  const put = (i, text) => onChange(value.map((x, n) => (n === i ? text : x)));
  const move = (i, by) => {
    const list = [...value];
    [list[i], list[i + by]] = [list[i + by], list[i]];
    onChange(list);
  };
  const add = () => {
    if (!next.trim()) return;
    onChange([...value, next.trim()]);
    setNext('');
  };
  if (disabled) {
    return value.length
      ? <ul className="list-disc space-y-1.5 pl-5 text-sm marker:text-primary">{value.map((x, i) => <li key={i}>{x}</li>)}</ul>
      : <p className="text-sm text-muted-foreground">Nothing here.</p>;
  }
  return (
    <div className="space-y-2">
      {value.map((text, i) => (
        <div key={i} className="flex items-start gap-1">
          <Textarea value={text} onChange={(e) => put(i, e.target.value)} rows={Math.max(1, Math.ceil(text.length / 80))} maxLength={500} className="min-h-9 flex-1 resize-y py-1.5 [field-sizing:content]" aria-label={`${label || 'Line'} ${i + 1}`} />
          <Button variant="ghost" size="icon" className="hidden sm:inline-flex" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up"><ArrowUp /></Button>
          <Button variant="ghost" size="icon" className="hidden sm:inline-flex" onClick={() => move(i, 1)} disabled={i === value.length - 1} aria-label="Move down"><ArrowDown /></Button>
          <Button variant="ghost" size="icon" onClick={() => onChange(value.filter((_, n) => n !== i))} aria-label="Remove"><X /></Button>
        </div>
      ))}
      <div className="flex gap-2">
        <Input value={next} onChange={(e) => setNext(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } }} placeholder={placeholder} maxLength={500} aria-label={placeholder} />
        <Button variant="outline" onClick={add} disabled={!next.trim()}><Plus /> Add</Button>
      </div>
    </div>
  );
}

/** Rows with two boxes: payment stages (name, percent) and timeline (name, time). */
export function PairsEditor({ value, onChange, disabled, second, names, numeric = false, sum }) {
  const put = (i, key, v) => onChange(value.map((x, n) => (n === i ? { ...x, [key]: v } : x)));
  const total = numeric ? Math.round(value.reduce((s, x) => s + (Number(x[second]) || 0), 0) * 100) / 100 : 0;
  return (
    <div className="space-y-2">
      {value.map((row, i) => (
        <div key={i} className="flex items-center gap-2">
          <Input value={row.name} disabled={disabled} onChange={(e) => put(i, 'name', e.target.value)} placeholder={names[0]} aria-label={`${names[0]} ${i + 1}`} maxLength={200} className="flex-1" />
          <Input value={row[second] ?? ''} disabled={disabled} inputMode={numeric ? 'decimal' : 'text'} onChange={(e) => put(i, second, numeric ? e.target.value.replace(/[^\d.]/g, '') : e.target.value)} placeholder={names[1]} aria-label={`${names[1]} ${i + 1}`} maxLength={60} className={numeric ? 'w-20 text-right' : 'w-32'} />
          {numeric && <span className="text-sm text-muted-foreground">%</span>}
          {!disabled && <Button variant="ghost" size="icon" onClick={() => onChange(value.filter((_, n) => n !== i))} aria-label="Remove"><Trash2 /></Button>}
        </div>
      ))}
      <div className="flex flex-wrap items-center justify-between gap-2">
        {!disabled && <Button variant="outline" size="sm" onClick={() => onChange([...value, { name: '', [second]: numeric ? '' : '' }])}><Plus /> Add</Button>}
        {sum && value.length > 0 && <span className={cn('text-sm', total === 100 ? 'text-muted-foreground' : 'font-medium text-[#B42318] dark:text-[#FDA29B]')}>Total {total}%{total === 100 ? '' : ', it must be 100%'}</span>}
      </div>
    </div>
  );
}

/** Rows of two texts or text and number, ready for the server. */
export const cleanPairs = (rows, second, numeric) => rows.filter((r) => r.name.trim()).map((r) => ({ name: r.name.trim(), [second]: numeric ? Number(r[second]) || 0 : (r[second] || '').trim() }));
export const cleanLines = (lines) => lines.map((x) => x.trim()).filter(Boolean);

/** Fixed at the bottom while something on the page is not saved. Without onSave it submits its form. */
export const SaveBar = ({ show, busy, onUndo, onSave }) => (show ? (
  <div className="fixed inset-x-0 bottom-0 z-20 border-t border-border bg-background/95 px-4 py-3 backdrop-blur lg:pl-[18rem]">
    <div className="mx-auto flex max-w-5xl items-center justify-between gap-3 sm:px-6 lg:px-8">
      <span className="text-sm text-muted-foreground">Not saved yet</span>
      <span className="flex gap-2"><Button variant="outline" onClick={onUndo} disabled={busy}>Undo</Button><BusyButton type={onSave ? 'button' : 'submit'} onClick={onSave} busy={busy} data-testid="save-settings">Save</BusyButton></span>
    </div>
  </div>
) : null);
