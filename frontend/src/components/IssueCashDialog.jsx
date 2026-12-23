// Reusable Issue Cash / Approve Expense dialog with payment-mode capture.
// Used by Accountant Approvals → Petty Cash for both:
//   • Req Petty Cash → Issue Cash (calls PATCH /accountant/petty-cash/{id}/issue)
//   • Record Expense → Approve     (calls PATCH /accountant/recorded-expenses/{id}/approve)
import { useEffect, useState } from 'react';
import axios from 'axios';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from './ui/dialog';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { Textarea } from './ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select';
import { Wallet, CheckCircle, AlertTriangle } from 'lucide-react';
import { accountLabel } from '../lib/paymentModes';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// 6 payment modes the user asked for.
export const PAYMENT_MODES = [
  { value: 'cash',            label: 'Cash' },
  { value: 'hdfc_current',    label: 'HDFC Current' },
  { value: 'hdfc_savings',    label: 'HDFC Savings' },
  { value: 'cheque',          label: 'Cheque' },
  { value: 'direct_transfer', label: 'Direct Transfer (Cash DT)' },
  { value: 'suspense',        label: 'Suspense' },
];

const isBank   = (m) => m === 'hdfc_current' || m === 'hdfc_savings' || m === 'direct_transfer';
const isCheque = (m) => m === 'cheque';

/**
 * Props:
 *  open: bool
 *  onOpenChange(open): void
 *  variant: 'issue' | 'approve'      // changes title/CTA + intent
 *  defaultAmount: number
 *  amountEditable?: boolean = true
 *  title?: string
 *  subtitle?: string                 // e.g., "Harish Kumar M • Site expenses"
 *  onSubmit({ amount, payment_mode, reference_number, bank_name, cheque_date, payment_date, remarks }): Promise
 */
export default function IssueCashDialog({
  open,
  onOpenChange,
  variant = 'issue',
  defaultAmount = 0,
  amountEditable = true,
  title,
  subtitle,
  inheritedPaymentMode,  // approve variant: SE's original bucket mode, shown read-only
  onSubmit,
}) {
  const [amount, setAmount] = useState(defaultAmount);
  const [paymentMode, setPaymentMode] = useState('cash');
  const [refNum, setRefNum] = useState('');
  const [bankName, setBankName] = useState('');
  const [chequeDate, setChequeDate] = useState('');
  const [paymentDate, setPaymentDate] = useState(new Date().toISOString().slice(0, 10));
  const [remarks, setRemarks] = useState('');
  const [busy, setBusy] = useState(false);
  // Open cheques (status: issued/post_dated) — surfaced as a picker when
  // mode=cheque so the accountant doesn't have to type the cheque number.
  const [openCheques, setOpenCheques] = useState([]);
  const [chequesLoading, setChequesLoading] = useState(false);

  useEffect(() => {
    if (open) {
      setAmount(defaultAmount);
      setPaymentMode('cash');
      setRefNum(''); setBankName(''); setChequeDate('');
      setPaymentDate(new Date().toISOString().slice(0, 10));
      setRemarks(''); setBusy(false);
    }
  }, [open, defaultAmount]);

  // Lazy-load the open cheque list the first time the user selects Cheque mode
  useEffect(() => {
    if (!open || paymentMode !== 'cheque' || openCheques.length || chequesLoading) return;
    setChequesLoading(true);
    axios.get(`${API}/accountant/uncleared-cheques`)
      .then(r => setOpenCheques(Array.isArray(r.data) ? r.data : []))
      .catch(() => setOpenCheques([]))
      .finally(() => setChequesLoading(false));
  }, [open, paymentMode, openCheques.length, chequesLoading]);

  // When user picks a cheque from the list, auto-fill bank + cheque date
  const onPickCheque = (chequeId) => {
    const c = openCheques.find(x => (x.cheque_id || x.id) === chequeId);
    if (!c) return;
    setRefNum(c.cheque_number || '');
    if (c.bank_name) setBankName(c.bank_name);
    if (c.cheque_date) {
      try { setChequeDate(new Date(c.cheque_date).toISOString().slice(0, 10)); } catch { /* ignore */ }
    }
  };

  const refLabel = isCheque(paymentMode) ? 'Cheque Number *'
    : isBank(paymentMode) ? 'Transaction / UTR / Reference *'
    : paymentMode === 'suspense' ? 'Suspense Reference (optional)'
    : 'Reference (optional)';
  // When Mode of Payment is hidden (approve variant) the reference fields
  // are also hidden, so they're never required.
  const refRequired = (variant !== 'approve') && (isCheque(paymentMode) || isBank(paymentMode));

  const handleSubmit = async () => {
    if (!amount || amount <= 0) { return; }
    if (refRequired && !refNum.trim()) { return; }
    setBusy(true);
    try {
      await onSubmit({
        amount: Number(amount),
        // Feb 28 2026 — In the "approve" variant when the SE explicitly
        // picked a non-cash bucket, we send null so the backend keeps the
        // recorded_expense's original payment_mode (e.g., HDFC CURRENT).
        // When the SE did NOT pick a bucket, the dropdown is shown and we
        // send the accountant's picked mode.
        payment_mode: (variant === 'approve') ? null : paymentMode,
        reference_number: refNum || null,
        bank_name: bankName || null,
        cheque_date: chequeDate || null,
        payment_date: paymentDate ? new Date(paymentDate).toISOString() : null,
        remarks: remarks || null,
      });
      onOpenChange(false);
    } finally {
      setBusy(false);
    }
  };

  const isApprove = variant === 'approve';
  // Feb 28 2026 — In the approve variant we ALWAYS display the payment mode
  // as read-only text (no dropdown). If the SE didn't pick a bucket the mode
  // will be 'cash' by default, which is displayed as "Mode: CASH". Going
  // forward SE Record Expense enforces mandatory bucket picking so this
  // fallback is temporary for legacy pending rows.
  const showPaymentMode = !isApprove;
  // Fall back to 'cash' when the recorded_expense has no payment_mode at all
  // so we always show something meaningful in the approve dialog.
  const displayInheritedMode = isApprove ? (inheritedPaymentMode || 'cash') : null;
  const headerIcon = isApprove ? <CheckCircle className="h-5 w-5 text-emerald-700" /> : <Wallet className="h-5 w-5 text-emerald-700" />;
  const cta = isApprove ? 'Approve & Record' : 'Issue Cash';

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="max-w-md" data-testid="issue-cash-dialog">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {headerIcon} {title || (isApprove ? 'Approve Recorded Expense' : 'Issue Petty Cash')}
          </DialogTitle>
          {subtitle && <DialogDescription className="text-xs">{subtitle}</DialogDescription>}
        </DialogHeader>

        <div className="space-y-3">
          <div>
            <Label className="text-xs">Amount *</Label>
            <Input
              type="number"
              min={1}
              value={amount}
              disabled={!amountEditable}
              onChange={(e) => setAmount(e.target.value)}
              className="mt-1"
              data-testid="issue-cash-amount"
            />
            {/* Approve variant — always show the mode as read-only text
                (no dropdown). Falls back to 'CASH' when the recorded_expense
                has no explicit bucket link. */}
            {isApprove && (
              <p className="mt-1.5 text-[11px] text-gray-600 flex items-center gap-1.5" data-testid="approve-inherited-mode">
                <span className="text-gray-400">Mode:</span>
                <span className="font-semibold text-emerald-700 uppercase">
                  {accountLabel(displayInheritedMode, PAYMENT_MODES.find(m => m.value === displayInheritedMode)?.label) || String(displayInheritedMode).replace(/_/g, ' ')}
                </span>
              </p>
            )}
          </div>

          {showPaymentMode && (
            <div>
              <Label className="text-xs">Mode of Payment *</Label>
              <Select value={paymentMode} onValueChange={setPaymentMode}>
                <SelectTrigger className="mt-1" data-testid="issue-cash-mode"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {PAYMENT_MODES.map(m => (
                    <SelectItem key={m.value} value={m.value} data-testid={`issue-cash-mode-${m.value}`}>{accountLabel(m.value, m.label)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {showPaymentMode && paymentMode !== 'cash' && (
            <div>
              <Label className="text-xs">{refLabel}</Label>
              {isCheque(paymentMode) ? (
                <>
                  <Select
                    value={refNum && openCheques.find(c => c.cheque_number === refNum) ? (openCheques.find(c => c.cheque_number === refNum).cheque_id || openCheques.find(c => c.cheque_number === refNum).id) : ''}
                    onValueChange={onPickCheque}
                  >
                    <SelectTrigger className="mt-1" data-testid="issue-cash-cheque-picker">
                      <SelectValue placeholder={chequesLoading ? 'Loading open cheques…' : (openCheques.length === 0 ? 'No open cheques available' : 'Select an open cheque')} />
                    </SelectTrigger>
                    <SelectContent className="max-h-80">
                      {openCheques.map(c => {
                        const cid = c.cheque_id || c.id;
                        const dt = c.cheque_date ? new Date(c.cheque_date).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '';
                        return (
                          <SelectItem key={cid} value={cid} data-testid={`issue-cash-cheque-opt-${c.cheque_number}`}>
                            #{c.cheque_number} · {c.bank_name || 'Bank'}{dt ? ` · ${dt}` : ''}{c.amount ? ` · ₹${Number(c.amount).toLocaleString('en-IN')}` : ''}
                          </SelectItem>
                        );
                      })}
                    </SelectContent>
                  </Select>
                  <div className="mt-1 flex items-center gap-2">
                    <Input
                      value={refNum}
                      onChange={(e) => setRefNum(e.target.value)}
                      placeholder="Or type cheque number manually"
                      className="text-xs"
                      data-testid="issue-cash-reference"
                    />
                  </div>
                </>
              ) : (
                <Input
                  value={refNum}
                  onChange={(e) => setRefNum(e.target.value)}
                  placeholder={isBank(paymentMode) ? 'e.g., UTR2026123456' : ''}
                  className="mt-1"
                  data-testid="issue-cash-reference"
                />
              )}
              {refRequired && !refNum.trim() && (
                <p className="text-[10px] text-red-600 mt-0.5 flex items-center gap-1"><AlertTriangle className="h-3 w-3" /> Reference is required for {accountLabel(paymentMode, PAYMENT_MODES.find(m => m.value === paymentMode)?.label)}</p>
              )}
            </div>
          )}

          {showPaymentMode && (isBank(paymentMode) || isCheque(paymentMode)) && (
            <div>
              <Label className="text-xs">Bank Name {isCheque(paymentMode) ? '*' : '(optional)'}</Label>
              <Input value={bankName} onChange={(e) => setBankName(e.target.value)} placeholder="e.g., HDFC Bank" className="mt-1" data-testid="issue-cash-bank" />
            </div>
          )}

          {showPaymentMode && isCheque(paymentMode) && (
            <div>
              <Label className="text-xs">Cheque Date *</Label>
              <Input type="date" value={chequeDate} onChange={(e) => setChequeDate(e.target.value)} className="mt-1" data-testid="issue-cash-cheque-date" />
            </div>
          )}

          <div>
            <Label className="text-xs">Payment Date</Label>
            <Input type="date" value={paymentDate} onChange={(e) => setPaymentDate(e.target.value)} className="mt-1" data-testid="issue-cash-payment-date" />
          </div>

          <div>
            <Label className="text-xs">Remarks</Label>
            <Textarea rows={2} value={remarks} onChange={(e) => setRemarks(e.target.value)} placeholder="Any notes for the audit trail…" className="mt-1 text-sm" data-testid="issue-cash-remarks" />
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)} disabled={busy} data-testid="issue-cash-cancel">Cancel</Button>
          <Button size="sm" className="bg-primary hover:bg-primary-hover gap-1" onClick={handleSubmit} disabled={busy || (refRequired && !refNum.trim()) || !amount || amount <= 0} data-testid="issue-cash-submit">
            {headerIcon} {busy ? '…' : cta}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
