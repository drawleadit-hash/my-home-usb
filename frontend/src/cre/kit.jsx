/** Pieces used by many Client Relations pages, on top of Pre-Sales' ui.jsx and kit.jsx. */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { SummaryCard } from '@/components/SummaryCard';
import { Choice, Field, Modal, NumberBox, Pill } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import { modesOn, rupees, todayIst } from './lib';

/** A row of filter cards, as on the ERP's CRE board. `items`: [key, label, count, icon, tone] */
export function StatusCards({ items, value, onChange, className = 'lg:grid-cols-5' }) {
  return (
    <div className={`grid grid-cols-2 gap-3 ${className}`}>
      {items.map(([key, label, count, icon, tone]) => (
        <SummaryCard key={key} compact label={label} icon={icon} tone={tone} value={count ?? 0} testId={`card-${key}`}
          active={value === key} onClick={() => onChange(key)} />
      ))}
    </div>
  );
}

export const Status = ({ map, value }) => <Pill tone={map[value]?.[1]}>{map[value]?.[0] || value}</Pill>;

export function ProjectCell({ project, sub }) {
  if (!project?.project_id) return <span className="text-muted-foreground">{project?.name || '–'}</span>;
  return (
    <Link to={`/projects/${project.project_id}`} className="block min-w-0 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <span className="flex items-center gap-2">
        {project.code && <span className="shrink-0 rounded bg-primary-soft px-1.5 py-0.5 font-mono text-[11px] text-primary-strong">{project.code}</span>}
        <span className="truncate font-medium hover:underline">{project.name}</span>
      </span>
      <span className="block truncate text-xs text-muted-foreground">{sub ?? project.client_name}</span>
    </Link>
  );
}

export const emptyEntry = (amount = null) => ({ amount, mode: modesOn()[0]?.[0] || 'cash', reference: '', paid_on: todayIst(), cheque: { number: '', bank: '', branch: '', date: todayIst() } });

/** Ready for the server: only what it takes, and a cheque only for cheque payments. */
export const cleanEntries = (rows) => rows.filter((e) => Number(e.amount) > 0).map((e) => ({
  amount: Number(e.amount), mode: e.mode, reference: e.reference.trim(), paid_on: e.paid_on || '',
  ...(e.mode === 'cheque' ? { cheque: { number: e.cheque.number.trim(), bank: e.cheque.bank.trim(), branch: e.cheque.branch.trim(), date: e.cheque.date } } : {}),
}));

/** One or more ways the client paid: cash, cheque (with its number, bank and date), bank transfer, UPI, card. */
export function PaymentEntries({ value, onChange, balance }) {
  const put = (i, change) => onChange(value.map((e, n) => (n === i ? { ...e, ...change } : e)));
  const total = value.reduce((s, e) => s + (Number(e.amount) || 0), 0);
  const modes = modesOn();
  return (
    <div className="space-y-3">
      {value.map((e, i) => (
        <div key={i} className="space-y-3 rounded-xl border border-border p-3" data-testid={`entry-${i}`}>
          <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto]">
            <Field label="Amount" htmlFor={`amount-${i}`} required><NumberBox id={`amount-${i}`} prefix="₹" value={e.amount} onChange={(v) => put(i, { amount: v })} /></Field>
            <Field label="Mode" htmlFor={`mode-${i}`}><Choice id={`mode-${i}`} value={e.mode} onChange={(v) => put(i, { mode: v })} options={modes} /></Field>
            {value.length > 1 && <Button variant="ghost" size="icon" className="self-end" onClick={() => onChange(value.filter((_, n) => n !== i))} aria-label="Remove this payment"><Trash2 /></Button>}
          </div>
          {e.mode === 'cheque' ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Cheque number" htmlFor={`cno-${i}`} required><Input id={`cno-${i}`} maxLength={30} value={e.cheque.number} onChange={(x) => put(i, { cheque: { ...e.cheque, number: x.target.value } })} /></Field>
              <Field label="Cheque date" htmlFor={`cdate-${i}`} required hint="A later date makes it post-dated."><Input id={`cdate-${i}`} type="date" value={e.cheque.date} onChange={(x) => put(i, { cheque: { ...e.cheque, date: x.target.value } })} /></Field>
              <Field label="Bank" htmlFor={`cbank-${i}`} required><Input id={`cbank-${i}`} maxLength={100} value={e.cheque.bank} onChange={(x) => put(i, { cheque: { ...e.cheque, bank: x.target.value } })} /></Field>
              <Field label="Branch" htmlFor={`cbranch-${i}`}><Input id={`cbranch-${i}`} maxLength={200} value={e.cheque.branch} onChange={(x) => put(i, { cheque: { ...e.cheque, branch: x.target.value } })} /></Field>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Reference" htmlFor={`ref-${i}`} hint="Transaction id, UTR or receipt number"><Input id={`ref-${i}`} maxLength={200} value={e.reference} onChange={(x) => put(i, { reference: x.target.value })} /></Field>
              <Field label="Paid on" htmlFor={`paid-${i}`}><Input id={`paid-${i}`} type="date" max={todayIst()} value={e.paid_on} onChange={(x) => put(i, { paid_on: x.target.value })} /></Field>
            </div>
          )}
        </div>
      ))}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="outline" size="sm" disabled={value.length >= 10} onClick={() => onChange([...value, emptyEntry()])}><Plus /> Another mode</Button>
        <span className={`text-sm ${balance !== undefined && total > balance + 1 ? 'font-medium text-[#B42318] dark:text-[#FDA29B]' : 'text-muted-foreground'}`}>
          Total {rupees(total)}{balance !== undefined ? ` of ${rupees(balance)} due` : ''}
        </span>
      </div>
    </div>
  );
}

/** A question with a text box: a reason, a review, the client's feedback. */
export function TextDialog({ open, onClose, onSave, title, about, label, yes = 'Send', busy, danger = false, required = true }) {
  const [text, setText] = useState('');
  return (
    <Modal open={open} onClose={() => { setText(''); onClose(); }} title={title} about={about}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton variant={danger ? 'destructive' : 'default'} busy={busy} disabled={required && !text.trim()} onClick={async () => { if (await onSave(text.trim())) setText(''); }} data-testid="dialog-yes">{yes}</BusyButton></>}>
      <Field label={label} htmlFor="dialog-text" required={required}><Textarea id="dialog-text" rows={4} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} autoFocus /></Field>
    </Modal>
  );
}
