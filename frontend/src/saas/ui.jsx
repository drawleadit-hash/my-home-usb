import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Loader2, RefreshCw, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { cn } from '@/lib/utils';
import { errorText, initials, MONTHS, todayIst } from './lib';

// The theme turns Tailwind's green into the brick brand colour, so "good" states
// use fixed colours here.
const TONES = {
  good: 'border-[#ABEFC6] bg-[#ECFDF3] text-[#067647] dark:border-[#067647]/50 dark:bg-[#067647]/15 dark:text-[#75E0A7]',
  wait: 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708] dark:border-[#B54708]/50 dark:bg-[#B54708]/15 dark:text-[#FEC84B]',
  bad: 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318] dark:border-[#B42318]/50 dark:bg-[#B42318]/15 dark:text-[#FDA29B]',
  info: 'border-[#B2DDFF] bg-[#EFF8FF] text-[#175CD3] dark:border-[#175CD3]/50 dark:bg-[#175CD3]/20 dark:text-[#84CAFF]',
  quiet: 'border-border bg-muted text-muted-foreground',
};

export function Pill({ tone = 'quiet', children, className, ...props }) {
  return <span className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium', TONES[tone], className)} {...props}>{children}</span>;
}

export function Notice({ tone = 'info', title, children, action, className, ...props }) {
  return (
    <div className={cn('flex flex-col gap-3 rounded-xl border px-4 py-3 text-sm sm:flex-row sm:items-center', TONES[tone], className)} {...props}>
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={title ? 'mt-0.5' : ''}>{children}</div>}
      </div>
      {action}
    </div>
  );
}

export function Page({ title, about, actions, children, className }) {
  return (
    <div className={cn('mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8', className)}>
      <div className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight text-foreground" data-testid="page-title">{title}</h1>
          {about && <p className="mt-1 max-w-[65ch] text-sm text-muted-foreground">{about}</p>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function Panel({ title, about, actions, children, className, flush = false, ...props }) {
  return (
    <section className={cn('overflow-hidden rounded-2xl border border-border bg-card', className)} {...props}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            {title && <h2 className="text-base font-semibold tracking-tight">{title}</h2>}
            {about && <p className="mt-0.5 max-w-[70ch] text-sm text-muted-foreground">{about}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={flush ? '' : 'p-5'}>{children}</div>
    </section>
  );
}

export function Loading({ text = 'Loading…' }) {
  return (
    <div className="flex items-center justify-center gap-2 py-14 text-sm text-muted-foreground" role="status">
      <Loader2 className="h-4 w-4 animate-spin" /> {text}
    </div>
  );
}

export function Empty({ title, children, action }) {
  return (
    <div className="px-5 py-12 text-center">
      <p className="font-medium text-foreground">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">{children}</p>}
      {action && <div className="mt-4 flex justify-center gap-2">{action}</div>}
    </div>
  );
}

/** Shows loading, the error with a try-again button, or the content. */
export function Loaded({ state, children }) {
  if (state.data !== null && state.data !== undefined) return children(state.data);
  if (state.error) {
    return (
      <Empty title="This could not be loaded" action={<Button variant="outline" onClick={state.reload}><RefreshCw /> Try again</Button>}>
        {errorText(state.error)}
      </Empty>
    );
  }
  return <Loading />;
}

export function Field({ label, hint, error, required, htmlFor, children, className }) {
  return (
    <div className={cn('space-y-1.5', className)}>
      <Label htmlFor={htmlFor} className="text-[13px] font-medium">
        {label}{required && <span className="text-destructive"> *</span>}
      </Label>
      {children}
      {error ? <p className="text-xs text-destructive">{error}</p> : hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

const CONTROL = 'h-9 w-full rounded-lg border border-input bg-background px-3 text-sm text-foreground focus-visible:border-primary focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-ring/15 disabled:cursor-not-allowed disabled:opacity-60';

/** The browser's own list box: quick, and easy to use on a phone. `options`: [value, label] */
export function Choice({ value, onChange, options, empty, className, ...props }) {
  return (
    <select value={value ?? ''} onChange={(e) => onChange(e.target.value)} className={cn(CONTROL, 'pr-8', className)} {...props}>
      {empty !== undefined && <option value="">{empty}</option>}
      {options.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select>
  );
}

/** Number box that can be empty. Gives a number or null. */
export function NumberBox({ value, onChange, prefix, className, ...props }) {
  const [text, setText] = useState(value ?? '');
  useEffect(() => {
    setText((old) => ((old === '' ? null : Number(old)) === (value ?? null) ? old : value ?? ''));
  }, [value]);
  return (
    <div className="relative">
      {prefix && <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">{prefix}</span>}
      <Input
        inputMode="decimal"
        value={text}
        onChange={(e) => {
          const next = e.target.value.replace(/,/g, '');
          if (!/^-?\d*\.?\d*$/.test(next)) return;
          setText(next);
          const number = next === '' || next === '-' || next === '.' ? null : Number(next);
          onChange(Number.isNaN(number) ? null : number);
        }}
        className={cn(prefix && 'pl-7', className)}
        {...props}
      />
    </div>
  );
}

export function MonthPicker({ year, month, onChange, max = true }) {
  const now = todayIst();
  const atEnd = max && `${year}-${String(month).padStart(2, '0')}` >= now.slice(0, 7);
  const move = (by) => {
    const index = year * 12 + (month - 1) + by;
    onChange(Math.floor(index / 12), (index % 12) + 1);
  };
  return (
    <div className="inline-flex items-center rounded-lg border border-border bg-card" data-testid="month-picker">
      <Button variant="ghost" size="icon" onClick={() => move(-1)} aria-label="Month before"><ChevronLeft /></Button>
      <span className="min-w-[8.5rem] text-center text-sm font-semibold" data-testid="month-name">{MONTHS[month - 1]} {year}</span>
      <Button variant="ghost" size="icon" onClick={() => move(1)} disabled={atEnd} aria-label="Month after"><ChevronRight /></Button>
    </div>
  );
}

export function Person({ name, sub, size = 'md' }) {
  return (
    <span className="flex min-w-0 items-center gap-3">
      <span className={cn('flex shrink-0 items-center justify-center rounded-full bg-primary-soft font-semibold text-primary-strong', size === 'lg' ? 'h-12 w-12 text-base' : 'h-8 w-8 text-xs')} aria-hidden="true">
        {initials(name) || '?'}
      </span>
      <span className="min-w-0 leading-tight">
        <span className={cn('block truncate font-medium text-foreground', size === 'lg' && 'text-lg font-semibold')}>{name}</span>
        {sub && <span className="block truncate text-xs text-muted-foreground">{sub}</span>}
      </span>
    </span>
  );
}

export function Figure({ label, value, note, tone }) {
  return (
    <div className="min-w-0 px-5 py-4">
      <p className="truncate text-sm text-muted-foreground">{label}</p>
      <p className={cn('mt-1 truncate text-2xl font-semibold tracking-tight tabular-nums', tone === 'bad' && 'text-[#B42318] dark:text-[#FDA29B]')}>{value}</p>
      {note && <p className="mt-0.5 truncate text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}

/** A row of figures in one box, split by thin lines. */
export function Figures({ children, className }) {
  return <div className={cn('grid grid-cols-2 divide-border overflow-hidden rounded-2xl border border-border bg-card sm:flex sm:divide-x [&>*]:sm:flex-1', className)}>{children}</div>;
}

export function Modal({ open, onClose, title, about, children, footer, wide = false, ...props }) {
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent className={wide ? 'max-w-2xl' : 'max-w-md'} {...props}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className={about ? '' : 'sr-only'}>{about || title}</DialogDescription>
        </DialogHeader>
        {children}
        {footer && <DialogFooter>{footer}</DialogFooter>}
      </DialogContent>
    </Dialog>
  );
}

/** Yes/no question before something that is hard to undo. `children` can add fields. */
export function Confirm({ open, onClose, onYes, title, about, yes = 'Yes', danger = false, busy = false, disabled = false, children }) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      about={about}
      footer={(
        <>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant={danger ? 'destructive' : 'default'} onClick={onYes} disabled={busy || disabled} data-testid="confirm-yes">
            {busy && <Loader2 className="animate-spin" />}{yes}
          </Button>
        </>
      )}
    >
      {children}
    </Modal>
  );
}

export function Warnings({ items, tone = 'wait' }) {
  if (!items?.length) return null;
  return (
    <ul className="space-y-1">
      {items.map((text) => (
        <li key={text} className={cn('flex items-start gap-2 text-sm', tone === 'bad' ? 'text-[#B42318] dark:text-[#FDA29B]' : 'text-[#B54708] dark:text-[#FEC84B]')}>
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" /> <span>{text}</span>
        </li>
      ))}
    </ul>
  );
}

/** Table that scrolls sideways inside its own box on a small screen. */
export function Table({ children, className }) {
  return (
    <div className="relative overflow-x-auto">
      <table className={cn('w-full text-left text-sm [&_td]:px-4 [&_td]:py-3 [&_th]:whitespace-nowrap [&_th]:px-4 [&_th]:py-2.5 [&_th]:text-xs [&_th]:font-medium [&_th]:text-muted-foreground [&_thead]:border-b [&_thead]:border-border [&_thead]:bg-muted/40 [&_tbody_tr]:border-b [&_tbody_tr]:border-border [&_tbody_tr:last-child]:border-0', className)}>
        {children}
      </table>
    </div>
  );
}

/** Links that look like tabs. `items`: [value, label, count] */
export function Segments({ items, value, onChange, className }) {
  return (
    <div className={cn('scrollbar-hide flex gap-1 overflow-x-auto rounded-xl bg-muted p-1', className)} role="tablist">
      {items.map(([key, label, count]) => (
        <button
          key={key}
          type="button"
          role="tab"
          aria-selected={value === key}
          data-testid={`tab-${key}`}
          onClick={() => onChange(key)}
          className={cn('whitespace-nowrap rounded-lg px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', value === key && 'bg-card text-foreground shadow-sm')}
        >
          {label}{count ? <span className="ml-1.5 text-xs text-primary-strong">{count}</span> : null}
        </button>
      ))}
    </div>
  );
}

// ==================== Attendance and leave words ====================

export const DAY_KINDS = {
  present: { name: 'Present', short: 'P', tone: 'good' },
  wfh: { name: 'Work from home', short: 'W', tone: 'good' },
  half_day: { name: 'Half day', short: '½', tone: 'wait' },
  leave: { name: 'Leave', short: 'L', tone: 'info' },
  unpaid_leave: { name: 'Unpaid leave', short: 'U', tone: 'info' },
  absent: { name: 'Absent', short: 'A', tone: 'bad' },
  weekly_off: { name: 'Weekly off', short: '–', tone: 'quiet' },
  holiday: { name: 'Holiday', short: 'H', tone: 'quiet' },
  unmarked: { name: 'Not marked', short: '?', tone: 'wait' },
  upcoming: { name: 'Still to come', short: '', tone: null },
  not_employed: { name: 'Not working here', short: '', tone: null },
};
const RECORD_KINDS = { paid_leave: 'leave', sick_leave: 'leave', casual_leave: 'leave', yet_to_login: 'unmarked' };
export const dayKind = (status) => DAY_KINDS[RECORD_KINDS[status] || status] || { name: status, short: '', tone: 'quiet' };
export const toneClass = (tone) => TONES[tone] || 'border-transparent text-muted-foreground';

export const LEAVE_TONES = { pending: 'wait', approved: 'good', rejected: 'bad', cancelled: 'quiet' };
export const leaveDates = (leave, dateText) => (leave.start_date === leave.end_date ? dateText(leave.start_date) : `${dateText(leave.start_date)} to ${dateText(leave.end_date)}`);
