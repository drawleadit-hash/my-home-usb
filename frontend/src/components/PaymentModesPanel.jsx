// Finance Board → Payment Modes: how much money came in through each payment
// mode (Cash, G Pay, Cheque, …), and which modes the payment forms offer.
// Opened from the header button next to Cashflow Engine.
import { useEffect, useState, useCallback, useRef } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Plus, Trash2, Loader2, RotateCcw, Pencil, Check, X } from 'lucide-react';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from '@/components/ui/sheet';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { MODE_DOT, loadPaymentModes, usePaymentModes } from '../lib/paymentModes';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const inr = (n) => `₹${Math.round(Number(n) || 0).toLocaleString('en-IN')}`;
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function periodRange(period) {
  const now = new Date();
  if (period === 'month') return { start_date: iso(new Date(now.getFullYear(), now.getMonth(), 1)), end_date: iso(now) };
  if (period === 'last_month') {
    return {
      start_date: iso(new Date(now.getFullYear(), now.getMonth() - 1, 1)),
      end_date: iso(new Date(now.getFullYear(), now.getMonth(), 0)),
    };
  }
  if (period === 'fy') {
    // Indian financial year, April–March (as in the header).
    const startYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
    return { start_date: `${startYear}-04-01`, end_date: iso(now) };
  }
  return {};
}

// Where a mode's money goes, when that isn't obvious from its name.
const where = (r) => {
  if (r.key === 'other') return r.settles_to_label;
  return r.settles_to && r.settles_to !== r.key ? `Lands in ${r.settles_to_label}` : '';
};

const PERIODS = [
  { value: 'month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
  { value: 'fy', label: 'This financial year' },
  { value: 'all', label: 'All time' },
];

export default function PaymentModesPanel({ open, onOpenChange }) {
  const [period, setPeriod] = useState('fy');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [name, setName] = useState('');
  const [settlesTo, setSettlesTo] = useState('current_account');
  const [adding, setAdding] = useState(false);
  const [toRemove, setToRemove] = useState(null);
  const [removing, setRemoving] = useState(false);
  const [restoring, setRestoring] = useState('');
  const nameRef = useRef(null);
  const modes = usePaymentModes();
  const onForms = modes?.modes || [];
  const removed = modes?.removed || [];
  const accounts = modes?.accounts || [];
  // Accounts: rename in place, add, delete (added ones only).
  const [editing, setEditing] = useState(null);       // { key, label }
  const [savingName, setSavingName] = useState(false);
  const [accountName, setAccountName] = useState('');
  const [addingAccount, setAddingAccount] = useState(false);
  const [accountToDelete, setAccountToDelete] = useState(null);
  const [deletingAccount, setDeletingAccount] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const r = await axios.get(`${API}/payment-modes/analytics`, { params: periodRange(period) });
      setData(r.data);
    } catch (e) {
      setError(e.response?.data?.detail || 'Could not load the payment mode figures.');
    } finally {
      setLoading(false);
    }
  }, [period]);

  useEffect(() => { if (open) load(); }, [open, load]);

  const addMode = async (ev) => {
    ev.preventDefault();
    if (!name.trim()) { toast.error('Enter a name for the payment mode'); return; }
    setAdding(true);
    try {
      const r = await axios.post(`${API}/payment-modes`, { label: name.trim(), settles_to: settlesTo });
      toast.success(r.data.restored
        ? `${r.data.label} is back on the payment forms (money lands in ${r.data.settles_to_label})`
        : `${r.data.label} added to the payment forms`);
      setName('');
      await Promise.all([loadPaymentModes(true), load()]);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not add the payment mode');
    } finally {
      setAdding(false);
    }
  };

  // Put a removed mode back on the payment forms, landing where it did before.
  const restoreMode = async (m) => {
    setRestoring(m.key);
    try {
      const r = await axios.post(`${API}/payment-modes`, { label: m.label, settles_to: m.settles_to });
      toast.success(`${r.data.label} is back on the payment forms`);
      await Promise.all([loadPaymentModes(true), load()]);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not add the payment mode back');
    } finally {
      setRestoring('');
    }
  };

  const refreshAll = () => Promise.all([loadPaymentModes(true), load()]);

  const saveAccountName = async (ev) => {
    ev?.preventDefault();
    if (!editing) return;
    const label = editing.label.trim();
    const current = accounts.find((a) => a.key === editing.key);
    if (!label) { toast.error('Enter a name for the account'); return; }
    if (current && label === current.label) { setEditing(null); return; }
    setSavingName(true);
    try {
      await axios.patch(`${API}/payment-accounts/${encodeURIComponent(editing.key)}`, { label });
      toast.success(`${current?.label || 'Account'} renamed to ${label}`);
      setEditing(null);
      await refreshAll();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not rename the account');
    } finally {
      setSavingName(false);
    }
  };

  const addAccount = async (ev) => {
    ev.preventDefault();
    if (!accountName.trim()) { toast.error('Enter a name for the account'); return; }
    setAddingAccount(true);
    try {
      const r = await axios.post(`${API}/payment-accounts`, { label: accountName.trim() });
      toast.success(`${r.data.label} added. It has its own tile on the Account Liquidity Matrix and is on the payment forms.`);
      setAccountName('');
      await refreshAll();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not add the account');
    } finally {
      setAddingAccount(false);
    }
  };

  const deleteAccount = async () => {
    if (!accountToDelete) return;
    setDeletingAccount(true);
    try {
      await axios.delete(`${API}/payment-accounts/${encodeURIComponent(accountToDelete.key)}`);
      toast.success(`${accountToDelete.label} deleted`);
      if (settlesTo === accountToDelete.key) setSettlesTo('current_account');
      setAccountToDelete(null);
      await refreshAll();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not delete the account');
    } finally {
      setDeletingAccount(false);
    }
  };

  const focusAddForm = () => {
    nameRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    nameRef.current?.focus({ preventScroll: true });
  };

  const removeMode = async () => {
    if (!toRemove) return;
    setRemoving(true);
    try {
      const r = await axios.delete(`${API}/payment-modes/${encodeURIComponent(toRemove.key)}`);
      toast.success(r.data.payments_on_record
        ? `${toRemove.label} removed from the payment forms. Its past payments stay on record.`
        : `${toRemove.label} removed`);
      setToRemove(null);
      await Promise.all([loadPaymentModes(true), load()]);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Could not remove the payment mode');
    } finally {
      setRemoving(false);
    }
  };

  const rows = data?.modes || [];
  const removeTarget = toRemove && rows.find((r) => r.key === toRemove.key);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl" data-testid="payment-modes-panel">
        <SheetHeader className="text-left">
          <SheetTitle className="text-xl font-bold tracking-tight">Payment Modes</SheetTitle>
          <SheetDescription>How much money came in through each payment mode, and which modes the payment forms offer.</SheetDescription>
        </SheetHeader>

        {/* Money received per mode */}
        <section className="mt-6" aria-labelledby="pm-received">
          <div className="flex items-center justify-between gap-3">
            <h3 id="pm-received" className="text-sm font-semibold text-foreground">Money received</h3>
            <Select value={period} onValueChange={setPeriod}>
              <SelectTrigger className="h-9 w-[190px] text-sm" data-testid="pm-period" aria-label="Period">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PERIODS.map((p) => <SelectItem key={p.value} value={p.value}>{p.label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>

          <div className="mt-3 grid grid-cols-2 gap-3">
            <div className="rounded-2xl bg-ink-950 p-4 text-white">
              <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-white/70">Received</p>
              <p className="mt-2 text-2xl font-bold tabular-nums" data-testid="pm-total-received">{data ? inr(data.total_received) : '—'}</p>
              <p className="mt-1 text-xs text-white/60">{data ? `${data.total_entries} approved payment${data.total_entries === 1 ? '' : 's'}` : ' '}</p>
            </div>
            <div className="rounded-2xl border border-border bg-card p-4">
              <p className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">Awaiting approval</p>
              <p className="mt-2 text-2xl font-bold tabular-nums text-foreground" data-testid="pm-total-pending">{data ? inr(data.total_pending) : '—'}</p>
              <p className="mt-1 text-xs text-muted-foreground">{data ? `${data.pending_entries} payment${data.pending_entries === 1 ? '' : 's'} not yet approved` : ' '}</p>
            </div>
          </div>

          {error && <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          {loading && !data && (
            <div className="mt-6 flex items-center justify-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>
          )}

          {data && (
            <ul className={`mt-3 divide-y divide-border/70 rounded-2xl border border-border bg-card ${loading ? 'opacity-60' : ''}`} data-testid="pm-breakdown">
              {rows.map((r) => (
                <li key={r.key} className="p-4" data-testid={`pm-row-${r.key}`}>
                  <div className="flex items-baseline justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-2">
                      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${MODE_DOT[r.color] || 'bg-slate-400'}`} />
                      <span className="truncate font-semibold text-foreground">{r.label}</span>
                      {!r.active && <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">Removed</span>}
                    </div>
                    <div className="shrink-0 text-right">
                      <span className="font-bold tabular-nums text-foreground">{inr(r.received)}</span>
                      <span className="ml-2 inline-block w-12 text-right text-xs tabular-nums text-muted-foreground">{r.share_pct}%</span>
                    </div>
                  </div>
                  <p className="mt-1 pl-[18px] text-xs text-muted-foreground">
                    {where(r) && `${where(r)} · `}
                    {r.entries} payment{r.entries === 1 ? '' : 's'}
                    {r.pending > 0 && <span className="text-amber-700"> · {inr(r.pending)} awaiting approval</span>}
                  </p>
                  <div className="mt-2 ml-[18px] h-1.5 overflow-hidden rounded-full bg-muted">
                    <div className={`h-full rounded-full ${MODE_DOT[r.color] || 'bg-slate-400'}`} style={{ width: `${Math.min(100, r.share_pct)}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-xs text-muted-foreground">Counted the same way as the Cashbook channel cards, so each mode adds up into the account it lands in.</p>
        </section>

        {/* Manage the modes on the payment forms */}
        <section className="mt-8 border-t border-border pt-6" aria-labelledby="pm-manage">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 id="pm-manage" className="text-sm font-semibold text-foreground">Modes on the payment forms</h3>
              <p className="mt-1 text-xs text-muted-foreground">These appear when CRE and Sales record a client payment, and when the accountant edits one.</p>
            </div>
            <Button type="button" variant="outline" size="sm" className="h-8 shrink-0 gap-1.5" onClick={focusAddForm} data-testid="pm-add-open">
              <Plus className="h-3.5 w-3.5" /> Add
            </Button>
          </div>

          <ul className="mt-3 space-y-2" data-testid="pm-mode-list">
            {onForms.map((m) => (
              <li key={m.key} className="flex items-center gap-3 rounded-xl border border-border bg-card px-3 py-2.5">
                <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${MODE_DOT[m.color] || 'bg-slate-400'}`} />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-foreground">
                    {m.label}
                    {m.built_in && <span className="ml-2 rounded-full bg-muted px-2 py-0.5 align-middle text-[10px] font-medium text-muted-foreground">Built-in</span>}
                  </p>
                  {m.settles_to !== m.key && <p className="text-xs text-muted-foreground">Lands in {m.settles_to_label}</p>}
                </div>
                <Button
                  type="button" variant="ghost" size="sm"
                  className="h-8 gap-1.5 px-2 text-red-600 hover:bg-red-50 hover:text-red-700"
                  onClick={() => setToRemove(m)}
                  disabled={onForms.length <= 1}
                  title={onForms.length <= 1 ? 'Keep at least one payment mode on the forms' : undefined}
                  data-testid={`pm-remove-${m.key}`}
                >
                  <Trash2 className="h-3.5 w-3.5" /> Remove
                </Button>
              </li>
            ))}
          </ul>

          {removed.length > 0 && (
            <div className="mt-4" data-testid="pm-removed-list">
              <p className="text-xs font-medium text-muted-foreground">Removed from the forms</p>
              <ul className="mt-2 space-y-2">
                {removed.map((m) => (
                  <li key={m.key} className="flex items-center gap-3 rounded-xl border border-dashed border-border px-3 py-2">
                    <span className={`h-2.5 w-2.5 shrink-0 rounded-full opacity-50 ${MODE_DOT[m.color] || 'bg-slate-400'}`} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm text-muted-foreground">{m.label}</p>
                      <p className="text-xs text-muted-foreground">Past payments still count under {m.settles_to_label}</p>
                    </div>
                    <Button
                      type="button" variant="ghost" size="sm" className="h-8 gap-1.5 px-2"
                      onClick={() => restoreMode(m)}
                      disabled={!!restoring}
                      data-testid={`pm-restore-${m.key}`}
                    >
                      {restoring === m.key ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />} Add back
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <form onSubmit={addMode} className="mt-4 rounded-2xl border border-dashed border-border p-4" data-testid="pm-add-form">
            <p className="text-sm font-medium text-foreground">Add a payment mode</p>
            <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_180px]">
              <div>
                <label htmlFor="pm-name" className="mb-1 block text-xs text-muted-foreground">Name</label>
                <Input id="pm-name" ref={nameRef} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. G Pay" maxLength={30} data-testid="pm-name" />
              </div>
              <div>
                <label htmlFor="pm-settles" className="mb-1 block text-xs text-muted-foreground">Money lands in</label>
                <Select value={settlesTo} onValueChange={setSettlesTo}>
                  <SelectTrigger id="pm-settles" data-testid="pm-settles"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {(modes?.accounts || []).map((a) => <SelectItem key={a.key} value={a.key}>{a.label}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">Its money is added to this account on the Account Liquidity Matrix.</p>
            <Button type="submit" className="mt-3 gap-1.5" disabled={adding} data-testid="pm-add-btn">
              {adding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add payment mode
            </Button>
          </form>
        </section>

        {/* The accounts money lands in: the Account Liquidity Matrix channels */}
        <section className="mt-8 border-t border-border pt-6" aria-labelledby="pm-accounts">
          <h3 id="pm-accounts" className="text-sm font-semibold text-foreground">Accounts money lands in</h3>
          <p className="mt-1 text-xs text-muted-foreground">Each account is a tile on the Account Liquidity Matrix. Renaming one keeps every payment already in it.</p>

          <ul className="mt-3 space-y-2" data-testid="pm-account-list">
            {accounts.map((a) => (
              <li key={a.key} className="flex items-center gap-3 rounded-xl border border-border bg-card px-3 py-2" data-testid={`pm-account-${a.key}`}>
                <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${MODE_DOT[a.color] || 'bg-slate-400'}`} />
                {editing?.key === a.key ? (
                  <form onSubmit={saveAccountName} className="flex min-w-0 flex-1 items-center gap-2">
                    <Input
                      autoFocus
                      value={editing.label}
                      onChange={(e) => setEditing({ ...editing, label: e.target.value })}
                      onKeyDown={(e) => { if (e.key === 'Escape') setEditing(null); }}
                      maxLength={30}
                      className="h-8 text-sm"
                      aria-label={`New name for ${a.label}`}
                      data-testid={`pm-account-name-${a.key}`}
                    />
                    <Button type="submit" size="sm" className="h-8 w-8 shrink-0 p-0" disabled={savingName} aria-label="Save name" data-testid={`pm-account-save-${a.key}`}>
                      {savingName ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                    </Button>
                    <Button type="button" variant="ghost" size="sm" className="h-8 w-8 shrink-0 p-0" onClick={() => setEditing(null)} disabled={savingName} aria-label="Cancel">
                      <X className="h-3.5 w-3.5" />
                    </Button>
                  </form>
                ) : (
                  <>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-foreground">
                        {a.label}
                        {a.built_in && <span className="ml-2 rounded-full bg-muted px-2 py-0.5 align-middle text-[10px] font-medium text-muted-foreground">Built-in</span>}
                      </p>
                      {a.renamed && <p className="text-xs text-muted-foreground">Was {a.default_label}</p>}
                    </div>
                    <Button
                      type="button" variant="ghost" size="sm" className="h-8 gap-1.5 px-2"
                      onClick={() => setEditing({ key: a.key, label: a.label })}
                      data-testid={`pm-account-rename-${a.key}`}
                    >
                      <Pencil className="h-3.5 w-3.5" /> Rename
                    </Button>
                    {!a.built_in && (
                      <Button
                        type="button" variant="ghost" size="sm"
                        className="h-8 gap-1.5 px-2 text-red-600 hover:bg-red-50 hover:text-red-700"
                        onClick={() => setAccountToDelete(a)}
                        data-testid={`pm-account-delete-${a.key}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Delete
                      </Button>
                    )}
                  </>
                )}
              </li>
            ))}
          </ul>

          <form onSubmit={addAccount} className="mt-4 rounded-2xl border border-dashed border-border p-4" data-testid="pm-add-account-form">
            <p className="text-sm font-medium text-foreground">Add an account</p>
            <div className="mt-3">
              <label htmlFor="pm-account-name" className="mb-1 block text-xs text-muted-foreground">Name</label>
              <Input id="pm-account-name" value={accountName} onChange={(e) => setAccountName(e.target.value)} placeholder="e.g. SBI Current" maxLength={30} data-testid="pm-account-name" />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">Gets its own tile on the Account Liquidity Matrix, and a payment mode of the same name on the payment forms.</p>
            <Button type="submit" className="mt-3 gap-1.5" disabled={addingAccount} data-testid="pm-add-account-btn">
              {addingAccount ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add account
            </Button>
          </form>
        </section>

        <AlertDialog open={!!toRemove} onOpenChange={(o) => { if (!o) setToRemove(null); }}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Remove {toRemove?.label}?</AlertDialogTitle>
              <AlertDialogDescription>
                {toRemove?.label} will no longer appear on the payment forms.
                {removeTarget && (removeTarget.entries > 0 || removeTarget.pending > 0)
                  ? ` Payments already recorded with it stay on record and keep counting under ${toRemove?.settles_to_label}.`
                  : ' Any payments already recorded with it stay on record.'}
                {' '}You can add it back later from this panel.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={removing}>Keep it</AlertDialogCancel>
              <AlertDialogAction
                onClick={(e) => { e.preventDefault(); removeMode(); }}
                disabled={removing}
                className="bg-red-600 hover:bg-red-700"
                data-testid="pm-remove-confirm"
              >
                {removing ? 'Removing…' : `Remove ${toRemove?.label}`}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>

        <AlertDialog open={!!accountToDelete} onOpenChange={(o) => { if (!o) setAccountToDelete(null); }}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete {accountToDelete?.label}?</AlertDialogTitle>
              <AlertDialogDescription>
                {accountToDelete?.label} and its payment mode will be removed from the Account Liquidity Matrix and the payment forms.
                An account can only be deleted while no payments are recorded in it.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={deletingAccount}>Keep it</AlertDialogCancel>
              <AlertDialogAction
                onClick={(e) => { e.preventDefault(); deleteAccount(); }}
                disabled={deletingAccount}
                className="bg-red-600 hover:bg-red-700"
                data-testid="pm-account-delete-confirm"
              >
                {deletingAccount ? 'Deleting…' : `Delete ${accountToDelete?.label}`}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </SheetContent>
    </Sheet>
  );
}
