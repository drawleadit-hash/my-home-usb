import React, { useState, useEffect, useMemo } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card, CardContent } from './ui/card';
import { Button } from './ui/button';
import { Badge } from './ui/badge';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from './ui/dialog';
import { Tabs, TabsList, TabsTrigger, TabsContent } from './ui/tabs';

import { Input } from './ui/input';
import { Label } from './ui/label';
import { Textarea } from './ui/textarea';
import { CashbookDateFilter, filterByDateRange } from './CashbookDateFilter';
import ProjectSearchSelect from './ProjectSearchSelect';
import RequestStatusFilter, { mapToReqStatus } from './RequestStatusFilter';
import PhotoLightbox from './PhotoLightbox';
import { Package, Users, Wallet, ThumbsUp, ThumbsDown, Loader2, CheckCircle2, AlertCircle, FileText, Calendar, User as UserIcon, Briefcase, CreditCard, ListChecks, Send, Truck, PackageCheck, ClipboardCheck, Banknote, Trash2, Search, Archive, ArchiveRestore } from 'lucide-react';
import MetaDateFilter, { rangeForPreset } from './MetaDateFilter';
import PlanningLabourStageRequests from './PlanningLabourStageRequests';
import RABApprovalQueue from './RABApprovalQueue';
import OrderDetailDialog from './OrderDetailDialog';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const fmt = (n) => '₹' + (Number(n) || 0).toLocaleString('en-IN');
const fmtDate = (s) => { try { return new Date(s).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }); } catch { return s || '—'; } };

// Material lifecycle filter cards — Planning view.
// Order: SE → Purchase (Procurement assigns vendor, prices, Planning approves
// pricing) → Transit → Purchase Verification (SE clicks Collect Material,
// then logs full receipt; Procurement verifying) → Payment Pending →
// Completed. "Received Material" is no longer its own tab — SE marking
// collected folds straight into Purchase Verification.
// Rejected / revision statuses fold into "All" only (no dedicated tab) so they
// stay visible without cluttering the main pipeline.
const MAT_LIFECYCLE_BUCKETS = [
  { key: 'all',                   label: 'All',                   Icon: ListChecks,     cls: 'bg-violet-50 border-violet-200 text-violet-700',   active: 'bg-violet-600 text-white border-violet-600' },
  { key: 'new_request',           label: 'New Request (SE)',      Icon: ClipboardCheck, cls: 'bg-yellow-50 border-yellow-200 text-yellow-700',   active: 'bg-yellow-600 text-white border-yellow-600' },
  { key: 'purchase',              label: 'Purchase',              Icon: Send,           cls: 'bg-amber-50 border-amber-200 text-amber-700',      active: 'bg-amber-600 text-white border-amber-600' },
  { key: 'transit',               label: 'Transit',               Icon: Truck,          cls: 'bg-sky-50 border-sky-200 text-sky-700',            active: 'bg-sky-600 text-white border-sky-600' },
  { key: 'purchase_verification', label: 'Purchase Verification', Icon: CheckCircle2,   cls: 'bg-indigo-50 border-indigo-200 text-indigo-700',   active: 'bg-indigo-600 text-white border-indigo-600' },
  { key: 'payment_pending',       label: 'Payment Pending',       Icon: Wallet,         cls: 'bg-cyan-50 border-cyan-200 text-cyan-700',         active: 'bg-cyan-600 text-white border-cyan-600' },
  { key: 'completed',             label: 'Completed',             Icon: PackageCheck,   cls: 'bg-emerald-50 border-emerald-200 text-emerald-700', active: 'bg-emerald-600 text-white border-emerald-600' },
  { key: 'archive',               label: 'Archive',               Icon: Archive,        cls: 'bg-gray-100 border-gray-300 text-gray-700',        active: 'bg-gray-700 text-white border-gray-700' },
];

// Smart bucketer — credit-mode delivered items now roll into "completed"
// (vendor settlement is tracked separately in Procurement → Credit Management).
// `is_archived` is a purely organizational flag Planning can set per-request
// (Archive icon on every card) — it takes priority over every status-based
// bucket and pulls the request into its own Archive tab. It never touches
// `status`, so every other role (SE, Procurement, Accountant...) keeps
// seeing the request at its real current stage, completely unaffected.
function bucketForMaterial(req) {
  if (req.is_archived) return 'archive';
  const status = (req.status || '').toLowerCase();
  if (status === 'planning_initial_pending') return 'new_request';
  // "Purchase" covers the whole Procurement leg: awaiting vendor assignment
  // (requested/pm_approved) AND priced-awaiting-Planning's-approval
  // (procurement_priced) — no separate "Planning" tab anymore.
  if (['requested', 'pm_approved', 'procurement_priced'].includes(status)) return 'purchase';
  // SE marked collected — folds straight into Purchase Verification (no
  // separate "Received Material" tab).
  if (status === 'collected') return 'purchase_verification';
  if (status === 'procurement_verifying') return 'purchase_verification'; // SE logged receipt — Procurement verifying
  if (status === 'in_transit') return 'transit';
  if (['pending_accounts_approval', 'pending_advance_payment', 'pending_balance_payment', 'accounts_approved', 'payment_approved'].includes(status)) return 'payment_pending';
  if (['delivered', 'completed', 'closed'].includes(status)) return 'completed';
  // Rejected / revision / anything else unmapped — nothing left for Planning
  // to action, so hidden entirely rather than inflating "All" beyond the
  // sum of the visible tabs (New Request + Purchase + Transit +
  // Purchase Verification + Payment Pending + Completed + Archive).
  return null;
}

// Payment phase for a Payment Pending item — mirrors the Procurement board's
// awaitingPaymentPhase(). "Full Advance" means the advance amount covers the
// whole material amount (no balance left to pay), "Advance" means a genuine
// partial advance with a balance still due, "Post-Delivery" means the
// request isn't advance-mode at all.
function awaitingPaymentPhase(req) {
  const isAdvanceMode = (req.payment_mode || '').toLowerCase() === 'advance';
  if (!isAdvanceMode) return 'post_delivery';
  const total = Number(req.estimated_price || req.total_amount || 0);
  const advanceAmt = Number(req.advance_amount || 0);
  const balanceAmt = Number(req.balance_amount ?? (total - advanceAmt));
  return balanceAmt <= 0 ? 'full_advance' : 'advance';
}

const PAYMENT_MODE_DISPLAY = {
  pre_paid:      { label: 'Pre-paid',      cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  credit:        { label: 'Credit',        cls: 'bg-purple-50 text-purple-700 border-purple-200' },
  advance:       { label: 'Advance',       cls: 'bg-orange-50 text-orange-700 border-orange-200' },
  post_delivery: { label: 'Post-delivery', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
};

// Tab metadata. Note: `labour_stages` was previously called just "labour" — we
// renamed the *display* but keep the underlying API endpoint (`/labour-expenses`)
// because that's what currently feeds Work-Order stage approval requests.
// `labour_payments` is a new bucket for direct labour payment requests
// (currently empty placeholder until backing API ships).
const TAB_META = {
  material:        { label: 'Material',        Icon: Package,    color: 'blue',    pillActive: 'bg-blue-50 text-blue-700 border-blue-300',       badgeBg: 'bg-blue-100 text-blue-700' },
  credit:          { label: 'Credit Settlement', Icon: Banknote, color: 'purple',  pillActive: 'bg-purple-50 text-purple-700 border-purple-300', badgeBg: 'bg-purple-100 text-purple-700' },
  labour_stages:   { label: 'Labour Stages',   Icon: Users,      color: 'amber',   pillActive: 'bg-amber-50 text-amber-700 border-amber-300',    badgeBg: 'bg-amber-100 text-amber-700' },
  labour_payments: { label: 'Labour Payments', Icon: CreditCard, color: 'cyan',    pillActive: 'bg-cyan-50 text-cyan-700 border-cyan-300',       badgeBg: 'bg-cyan-100 text-cyan-700' },
};

// ---- Field accessors per type ----
const getId = (req, type) => type === 'material' ? req.request_id : type === 'labour_stages' ? (req.labour_expense_id || req.expense_id || req.request_id) : type === 'labour_payments' ? req.labour_payment_id : req.petty_cash_id;
const getAmount = (req, type) => {
  if (type === 'material') return req.estimated_price || req.estimated_cost || req.final_price || 0;
  if (type === 'labour_stages' || type === 'labour_payments') return req.total_amount || req.amount || 0;
  return req.amount_requested || req.amount || 0;
};
const getTitle = (req, type) => {
  if (type === 'material') return req.material_name || `${req.items?.length || 0} items`;
  if (type === 'labour_stages') return req.labour_type || req.contractor_name || req.description || 'Labour Stage';
  if (type === 'labour_payments') return req.contractor_name || req.description || 'Labour Payment';
  return req.purpose || req.description || 'Petty Cash';
};
const getRequester = (req) => req.requested_by_name || req.site_engineer_name || '-';

export default function PlanningRequestsTab({ projects = [], onCountChange, viewerRole = '' }) {
  // viewerRole: optional role override. When set to `general_manager` (or any
  // future read-only role), the Material card action button stays as "View"
  // even for actionable statuses (procurement_priced, planning_initial_pending).
  // This keeps GM strictly observational without removing the data from view.
  const isReadOnlyViewer = viewerRole === 'general_manager';
  // Super Admin gets a Trash icon on EVERY material card so they can purge
  // delivered / paid / rejected items that should never have made it past
  // initial review (e.g. test deliveries, mis-categorised orders).
  const isSuperAdmin = viewerRole === 'super_admin';
  const [activeType, setActiveType] = useState('material');
  // 'all' | 'new' | 'in_progress' | 'awaiting' | 'approved' | 'rejected'
  const [statusFilter, setStatusFilter] = useState('all');
  // Materials use a procurement-style lifecycle bucket filter.
  // Default = 'new_request' (the brand-new SE requests Planning needs to action first).
  const [materialBucket, setMaterialBucket] = useState('new_request');
  const [materials, setMaterials] = useState([]);
  const [labourStages, setLabourStages] = useState([]);  // Stage-open requests (mode="stages")
  const [labourPayments, setLabourPayments] = useState([]);  // SE stage payment requests (mode="payments")
  const [petty, setPetty] = useState([]);
  const [creditEntries, setCreditEntries] = useState([]);
  const [loading, setLoading] = useState(true);

  // Filters (Meta-style date + project)
  const today = new Date();
  const monthStart = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-01`;
  const monthEndDate = new Date(today.getFullYear(), today.getMonth() + 1, 0);
  const monthEnd = `${monthEndDate.getFullYear()}-${String(monthEndDate.getMonth() + 1).padStart(2, '0')}-${String(monthEndDate.getDate()).padStart(2, '0')}`;
  const [dateFrom, setDateFrom] = useState(monthStart);
  const [dateTo, setDateTo] = useState(monthEnd);
  const [dateRange, setDateRange] = useState({
    from: monthStart,
    to: monthEnd,
    label: rangeForPreset('this_month')?.label || 'This month',
    preset: 'this_month',
  });
  const [projectFilter, setProjectFilter] = useState('');
  // Free-text search across Contractor (labour) / Vendor (material) names.
  const [nameSearch, setNameSearch] = useState('');

  // Action dialogs
  const [approveDialog, setApproveDialog] = useState({ open: false, req: null, type: '' });
  const [rejectDialog, setRejectDialog] = useState({ open: false, req: null, type: '', reason: '' });
  const [processing, setProcessing] = useState(null);
  // GM-only read-only detail viewer. Used instead of approveDialog so the
  // viewer never sees Approve / Revise / Reject controls.
  const [viewDialog, setViewDialog] = useState(null);

  const loadAll = async () => {
    try {
      setLoading(true);
      // Load ALL statuses so the Req Handling status cards (New/In Progress/
      // Awaiting/Approved/Rejected) can show meaningful counts. Filter is
      // applied client-side via `statusFilter` + mapToReqStatus().
      // Labour Stages pill = pending Stage-Open requests from SE
      // Labour Payments pill = pending SE Work-Order stage payment requests
      const [m, lsOpen, lpNew, p, credit] = await Promise.allSettled([
        axios.get(`${API}/material-requests`),
        axios.get(`${API}/planning/stage-open-requests`).catch(() => ({ data: { requests: [] } })),
        axios.get(`${API}/planning/labour-stage-requests?status=new`).catch(() => ({ data: { requests: [] } })),
        axios.get(`${API}/planning/petty-cash-requests`).catch(() => ({ data: [] })),
        axios.get(`${API}/procurement-simple/credit-ledger?status=all`).catch(() => ({ data: { entries: [] } })),
      ]);
      setMaterials(m.status === 'fulfilled' ? (m.value.data || []) : []);
      setLabourStages(lsOpen.status === 'fulfilled' ? (lsOpen.value.data?.requests || []) : []);
      setLabourPayments(lpNew.status === 'fulfilled' ? (lpNew.value.data?.requests || []) : []);
      setPetty(p.status === 'fulfilled' ? (p.value.data || []) : []);
      setCreditEntries(credit.status === 'fulfilled' ? (credit.value.data?.entries || []) : []);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { loadAll(); }, []);

  // Contractor/Vendor name search matches whichever of these fields the item has.
  const matchesNameSearch = (r) => {
    const term = nameSearch.trim().toLowerCase();
    if (!term) return true;
    const hay = `${r.vendor_name || ''} ${r.contractor_name || ''}`.toLowerCase();
    return hay.includes(term);
  };

  // Apply date + project + name filters per type
  const applyFilters = (items) => {
    let res = filterByDateRange(items, dateFrom, dateTo, (r) => r.created_at);
    if (projectFilter) res = res.filter(r => r.project_id === projectFilter);
    res = res.filter(matchesNameSearch);
    return res;
  };

  // Labour stage/payment items use `requested_at` (not `created_at`); apply
  // project + name filters only — the inner PlanningLabourStageRequests component
  // handles its own list rendering and has independent filtering.
  const applyLabourFilters = (items) => items
    .filter(r => !projectFilter || r.project_id === projectFilter)
    .filter(matchesNameSearch);

  const fMaterials = useMemo(() => {
    // Show all material lifecycle stages so the Planning lifecycle cards
    // (Planning Approval / Approved / Awaiting Payment / In Transit / Delivered /
    // Revision / Rejected / All) can filter accurately. The default selected
    // bucket is "Planning Approval" (status: procurement_priced).
    return applyFilters(materials || []);
  }, [materials, dateFrom, dateTo, projectFilter, nameSearch]);
  const fLabourStages = useMemo(() => applyLabourFilters(labourStages), [labourStages, projectFilter, nameSearch]);
  const fLabourPayments = useMemo(() => applyLabourFilters(labourPayments), [labourPayments, projectFilter, nameSearch]);
  const fPetty = useMemo(() => applyFilters(petty), [petty, dateFrom, dateTo, projectFilter, nameSearch]);

  // For Petty Cash, show only items already approved by Project Manager (i.e. forwarded to Planning).
  const fPettyPMApproved = useMemo(
    () => fPetty.filter(p => ['pm_approved', 'planning_approved', 'approved'].includes((p.status || '').toLowerCase())),
    [fPetty]
  );

  // The top tab pill count for Materials = items needing Planning's action only.
  const planningPendingMaterials = useMemo(
    () => fMaterials.filter(m => {
      const s = (m.status || '').toLowerCase();
      return s === 'procurement_priced' || s === 'planning_initial_pending';
    }).length,
    [fMaterials]
  );
  // Credit settlement entries pending Planning approval
  const fCreditPending = useMemo(
    () => (creditEntries || []).filter(e => e.status === 'pending_planning_approval'),
    [creditEntries]
  );

  const counts = { material: planningPendingMaterials, credit: fCreditPending.length, labour_stages: fLabourStages.length, labour_payments: fLabourPayments.length };
  const totalRequests = counts.material + counts.credit + counts.labour_stages + counts.labour_payments;
  // Bubble the count up to PlanningBoard so the "Requests" tab badge stays in sync
  useEffect(() => {
    if (typeof onCountChange === 'function') onCountChange(totalRequests);
  }, [totalRequests, onCountChange]);
  const baseList = activeType === 'material' ? fMaterials
    : activeType === 'labour_stages' ? fLabourStages
    : activeType === 'labour_payments' ? fLabourPayments
    : fPettyPMApproved;

  // Status pipeline counts for the currently-active category (post date+project filters).
  const statusCounts = useMemo(() => {
    const acc = { new: 0, in_progress: 0, awaiting: 0, approved: 0, rejected: 0 };
    baseList.forEach(r => { acc[mapToReqStatus(r.status)] = (acc[mapToReqStatus(r.status)] || 0) + 1; });
    return acc;
  }, [baseList]);

  const activeList = statusFilter === 'all'
    ? baseList
    : baseList.filter(r => mapToReqStatus(r.status) === statusFilter);

  const submitApprove = async (extra = {}) => {
    const { req, type } = approveDialog;
    if (!req) return;
    const id = getId(req, type);
    setProcessing(id);
    try {
      if (type === 'material') {
        const reqStatus = (req.status || '').toLowerCase();
        // Initial Planning approval (before Procurement) uses a different endpoint.
        const endpoint = reqStatus === 'planning_initial_pending'
          ? 'planning-initial-approve'
          : 'planning-approve';
        // Initial-review path supports Planning Person edits (description, brand,
        // quantity, SE expected hours). Pass them straight through.
        const body = { notes: extra.notes || '' };
        if (endpoint === 'planning-initial-approve') {
          if (extra.material_name !== undefined) body.material_name = extra.material_name;
          if (extra.brand !== undefined) body.brand = extra.brand;
          if (extra.quantity !== undefined && extra.quantity !== '') body.quantity = extra.quantity;
          if (extra.se_requested_hours !== undefined && extra.se_requested_hours !== '') body.se_requested_hours = extra.se_requested_hours;
          // Feb 2026 — Steel per-diameter Rod edits
          if (extra.steel_specs) body.steel_specs = extra.steel_specs;
        }
        await axios.patch(`${API}/procurement-simple/material-requests/${id}/${endpoint}`, body);
      } else if (type === 'labour_stages') {
        await axios.patch(`${API}/labour-expenses/${id}/planning-action?action=approve`);
      } else if (type === 'labour_payments') {
        toast.error('Labour Payments backend not configured yet');
        setProcessing(null);
        return;
      } else {
        await axios.patch(`${API}/planning/petty-cash/${id}/approve`, { remarks: extra.remarks || '' });
      }
      toast.success(`${TAB_META[type].label} approved`);
      setApproveDialog({ open: false, req: null, type: '' });
      loadAll();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Approval failed');
    } finally {
      setProcessing(null);
    }
  };

  const submitReject = async () => {
    const { req, type, reason } = rejectDialog;
    if (!req) return;
    if (!reason.trim()) { toast.error('Please provide a reason'); return; }
    const id = getId(req, type);
    setProcessing(id);
    try {
      if (type === 'material') {
        const reqStatus = (req.status || '').toLowerCase();
        const endpoint = reqStatus === 'planning_initial_pending'
          ? 'planning-initial-reject'
          : 'planning-reject';
        await axios.patch(`${API}/procurement-simple/material-requests/${id}/${endpoint}`, { reason });
      } else if (type === 'labour_stages') {
        const params = new URLSearchParams({ action: 'reject', reason });
        await axios.patch(`${API}/labour-expenses/${id}/planning-action?${params}`);
      } else if (type === 'labour_payments') {
        toast.error('Labour Payments backend not configured yet');
        setProcessing(null);
        return;
      } else {
        await axios.patch(`${API}/planning/petty-cash/${id}/reject`, { reason });
      }
      toast.success(`${TAB_META[type].label} rejected`);
      setRejectDialog({ open: false, req: null, type: '', reason: '' });
      loadAll();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Rejection failed');
    } finally {
      setProcessing(null);
    }
  };

  return (
    <div className="space-y-3" data-testid="planning-requests-tab">
      {/* Header — Total Requests + 4 colourful pills with red round badges */}
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="text-xs font-semibold text-gray-700">
          Total Requests:
          <Badge className="ml-2 bg-red-500 hover:bg-red-500 text-white text-[11px] h-5 px-2 min-w-[24px] justify-center font-bold rounded-full" data-testid="planning-req-total">
            {totalRequests}
          </Badge>
        </div>
      </div>
      <div className="flex flex-wrap gap-2" data-testid="planning-req-pills">
        {Object.entries(TAB_META).map(([k, meta]) => {
          const Icon = meta.Icon;
          const active = activeType === k;
          const count = counts[k] || 0;
          return (
            <button
              key={k}
              onClick={() => setActiveType(k)}
              className={`group relative flex items-center gap-2 px-4 py-2 rounded-full border transition-all ${active ? meta.pillActive + ' shadow-sm' : 'bg-white border-gray-200 text-gray-600 hover:border-gray-300'}`}
              data-testid={`planning-pill-${k}`}
            >
              <Icon className="h-4 w-4" />
              <span className="text-sm font-medium">{meta.label}</span>
              {/* Red round badge — instantly draws the eye to pending counts */}
              <Badge
                className={`text-[11px] h-5 px-1.5 min-w-[20px] justify-center font-bold rounded-full ${
                  count > 0 ? 'bg-red-500 hover:bg-red-500 text-white' : 'bg-gray-100 text-gray-500'
                }`}
                data-testid={`planning-pill-${k}-count`}
              >
                {count}
              </Badge>
            </button>
          );
        })}
      </div>

      {/* Filters */}
      <Card>
        <CardContent className="p-3 flex flex-wrap items-center gap-2">
          <MetaDateFilter
            value={dateRange}
            onChange={(r) => {
              setDateRange(r);
              setDateFrom(r?.from || '');
              setDateTo(r?.to || '');
            }}
            defaultPreset="this_month"
          />
          <ProjectSearchSelect
            projects={projects}
            value={projectFilter}
            onChange={setProjectFilter}
            placeholder="All Projects"
            testId="planning-req-project"
            accent="indigo"
          />
          <div className="relative flex-1 min-w-[200px] max-w-xs">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-gray-400" />
            <Input
              value={nameSearch}
              onChange={(e) => setNameSearch(e.target.value)}
              placeholder="Search contractor / vendor…"
              className="pl-8 h-9 text-xs"
              data-testid="planning-req-name-search"
            />
          </div>
        </CardContent>
      </Card>

      {/* Req Handling status pipeline — for Petty Cash only.
          Materials use the lifecycle cards below. Labour uses its own component. */}
      {activeType === 'petty' && (
        <RequestStatusFilter
          counts={statusCounts}
          value={statusFilter}
          onChange={setStatusFilter}
          dataTestId="planning-req-status-filter"
        />
      )}

      {/* Labour Stages → Stage Open Requests only */}
      {activeType === 'labour_stages' && <PlanningLabourStageRequests mode="stages" />}
      {/* Labour Payments → RAB approval queue (new 4-tier chain: SE→PM→QC→Planning→Accountant) */}
      {activeType === 'labour_payments' && <RABApprovalQueue role="planning" title="Planning Review — Labour RAB" />}

      {/* MATERIAL — procurement-style card layout with lifecycle filter cards. */}
      {activeType === 'material' && (
        <MaterialLifecycleView
          items={fMaterials}
          loading={loading}
          bucket={materialBucket}
          setBucket={setMaterialBucket}
          onApprove={(req) => {
            if (isReadOnlyViewer) setViewDialog(req);
            else setApproveDialog({ open: true, req, type: 'material' });
          }}
          processing={processing}
          readOnly={isReadOnlyViewer}
          onDelete={isSuperAdmin ? async (req) => {
            if (!confirm(`Delete material request ${req.order_id || req.request_id}? This cannot be undone.`)) return;
            try {
              await axios.delete(`${API}/site-engineer/material-requests/${req.request_id}`);
              toast.success('Material request deleted');
              loadAll();
            } catch (e) {
              toast.error(e?.response?.data?.detail || 'Delete failed');
            }
          } : null}
          onArchive={!isReadOnlyViewer ? async (req) => {
            try {
              await axios.patch(`${API}/procurement-simple/material-requests/${req.request_id}/archive`);
              toast.success('Moved to Archive');
              loadAll();
            } catch (e) {
              toast.error(e?.response?.data?.detail || 'Archive failed');
            }
          } : null}
          onUnarchive={!isReadOnlyViewer ? async (req) => {
            try {
              await axios.patch(`${API}/procurement-simple/material-requests/${req.request_id}/unarchive`);
              toast.success('Restored from Archive');
              loadAll();
            } catch (e) {
              toast.error(e?.response?.data?.detail || 'Restore failed');
            }
          } : null}
        />
      )}

      {/* CREDIT SETTLEMENT — Planning approves Procurement's "Collect Payment" requests */}
      {activeType === 'credit' && (
        <CreditSettlementApprovalList
          entries={fCreditPending}
          loading={loading}
          onAction={loadAll}
        />
      )}

      {/* PETTY CASH — keep legacy row layout */}
      {activeType === 'petty' && (
      <>
      <Card>
        <CardContent className="p-0">
          {loading ? (
            <div className="py-12 text-center text-gray-400 flex items-center justify-center gap-2">
              <Loader2 className="h-5 w-5 animate-spin" /> Loading…
            </div>
          ) : activeList.length === 0 ? (
            <div className="py-12 text-center text-gray-400 text-sm">
              <CheckCircle2 className="h-8 w-8 mx-auto mb-2 text-green-300" />
              No pending {TAB_META[activeType].label.toLowerCase()} requests in this range
            </div>
          ) : (
            <div className="divide-y" data-testid={`planning-req-list-${activeType}`}>
              {activeList.map(req => {
                const id = getId(req, activeType);
                const amount = getAmount(req, activeType);
                return (
                  <div key={id} className="p-3 flex items-center justify-between gap-3 hover:bg-gray-50" data-testid={`planning-req-row-${activeType}-${id}`}>
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-sm truncate">{req.project_name || 'Unknown Project'}</p>
                      <p className="text-xs text-gray-500 truncate">
                        {getTitle(req, activeType)}
                        {' | '}
                        Requested by: {getRequester(req)}
                        {amount > 0 && <> {' | '} <span className="font-semibold text-gray-700">{fmt(amount)}</span></>}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0">
                      <Button
                        size="sm"
                        className="h-8 text-xs bg-primary hover:bg-primary-hover gap-1 px-3"
                        disabled={processing === id}
                        onClick={() => setApproveDialog({ open: true, req, type: activeType })}
                        data-testid={`approve-${activeType}-btn-${id}`}
                      >
                        <ThumbsUp className="h-3.5 w-3.5" /> Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-8 text-xs text-red-600 border-red-200 gap-1 px-3"
                        disabled={processing === id}
                        onClick={() => setRejectDialog({ open: true, req, type: activeType, reason: '' })}
                        data-testid={`reject-${activeType}-btn-${id}`}
                      >
                        <ThumbsDown className="h-3.5 w-3.5" /> Reject
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
      </>
      )}

      {/* GM (read-only) detail dialog — bypasses ApproveReviewDialog so no
          Approve / Revise / Reject controls render. Uses the shared
          OrderDetailDialog (Details + Timeline tabs + Steel breakdown). */}
      {isReadOnlyViewer && (
        <OrderDetailDialog
          open={!!viewDialog}
          order={viewDialog}
          onClose={() => setViewDialog(null)}
          onUpdate={() => setViewDialog(null)}
        />
      )}

      {/* Approve Review Dialog */}
      <ApproveReviewDialog
        state={approveDialog}
        onCancel={() => setApproveDialog({ open: false, req: null, type: '' })}
        onSubmit={submitApprove}
        onRevision={async (revRemarks) => {
          const { req } = approveDialog;
          if (!req) return;
          const id = getId(req, 'material');
          setProcessing(id);
          try {
            await axios.patch(`${API}/procurement-simple/material-requests/${id}/planning-revision`, {
              revision_remarks: revRemarks,
            });
            toast.success('Sent back to Procurement for revision');
            setApproveDialog({ open: false, req: null, type: '' });
            loadAll();
          } catch (e) {
            toast.error(e?.response?.data?.detail || 'Failed to send for revision');
          } finally { setProcessing(null); }
        }}
        onReject={async (reason) => {
          const { req } = approveDialog;
          if (!req) return;
          const id = getId(req, 'material');
          setProcessing(id);
          try {
            const reqStatus = (req.status || '').toLowerCase();
            const endpoint = reqStatus === 'planning_initial_pending'
              ? 'planning-initial-reject'
              : 'planning-reject';
            await axios.patch(`${API}/procurement-simple/material-requests/${id}/${endpoint}`, { reason });
            toast.success('Rejected');
            setApproveDialog({ open: false, req: null, type: '' });
            loadAll();
          } catch (e) {
            toast.error(e?.response?.data?.detail || 'Failed to reject');
          } finally { setProcessing(null); }
        }}
        processing={!!processing}
      />

      {/* Reject Remarks Dialog */}
      <Dialog open={rejectDialog.open} onOpenChange={(o) => !o && setRejectDialog({ open: false, req: null, type: '', reason: '' })}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-red-700">
              <ThumbsDown className="h-5 w-5" /> Reject {rejectDialog.type ? TAB_META[rejectDialog.type].label : ''} Request
            </DialogTitle>
          </DialogHeader>
          {rejectDialog.req && (
            <div className="space-y-3">
              <div className="rounded-md bg-red-50 border border-red-200 p-2 text-xs space-y-0.5">
                <p className="font-medium text-red-800">{rejectDialog.req.project_name || 'Unknown Project'}</p>
                <p className="text-red-600">{getTitle(rejectDialog.req, rejectDialog.type)} · {fmt(getAmount(rejectDialog.req, rejectDialog.type))}</p>
              </div>
              <div>
                <Label className="text-xs font-semibold mb-1 block">Reason for rejection *</Label>
                <Textarea
                  rows={3}
                  placeholder="Explain why this request is being rejected..."
                  value={rejectDialog.reason}
                  onChange={e => setRejectDialog({ ...rejectDialog, reason: e.target.value })}
                  data-testid="reject-reason-textarea"
                />
              </div>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setRejectDialog({ open: false, req: null, type: '', reason: '' })} disabled={!!processing}>Cancel</Button>
            <Button className="bg-red-600 hover:bg-red-700" onClick={submitReject} disabled={!!processing} data-testid="reject-confirm-btn">
              {processing ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Rejecting…</> : <><ThumbsDown className="h-4 w-4 mr-1" /> Confirm Reject</>}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ---- Approve Review Dialog (review then approve) ----
function ApproveReviewDialog({ state, onCancel, onSubmit, onRevision, onReject, processing }) {
  const { open, req, type } = state;
  const [approvedQty, setApprovedQty] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editBrand, setEditBrand] = useState('');
  const [editSeHours, setEditSeHours] = useState('');
  const [remarks, setRemarks] = useState('');
  // Feb 12 2026 — Planning can now correct the per-diameter Rod count on a
  // Steel request. Weight per row + total Quantity recalc live via the
  // canonical formula  W(kg) = (D² ÷ 162) × 12.192 × N.
  const [editedSteelItems, setEditedSteelItems] = useState([]);
  // Inline revision/reject prompts so Planning can act without leaving the dialog.
  const [mode, setMode] = useState('review'); // 'review' | 'revision' | 'reject'
  const [revisionRemarks, setRevisionRemarks] = useState('');
  const [rejectReason, setRejectReason] = useState('');

  // Planning Person can edit ALL material fields while the request is still in
  // initial-review (no Procurement vendor assigned yet).
  const isInitialMaterialReview = type === 'material'
    && !req?.vendor_name
    && (req?.status || '').toLowerCase() === 'planning_initial_pending';

  useEffect(() => {
    if (open && req) {
      setApprovedQty(type === 'material' ? String(req.quantity || '') : '');
      setEditDescription(req.material_name || '');
      setEditBrand(req.brand || '');
      setEditSeHours(req.se_requested_hours ? String(req.se_requested_hours) : '');
      setRemarks('');
      setMode('review');
      setRevisionRemarks('');
      setRejectReason('');
      // Seed editable steel items from the request payload.
      const items = req?.steel_specs?.items;
      if (Array.isArray(items) && items.length > 0) {
        setEditedSteelItems(items.map(it => ({
          diameter_mm: it.diameter_mm,
          rod_count: it.rod_count,
          calculated_weight_kg: it.calculated_weight_kg,
          remarks: it.remarks || '',
        })));
      } else {
        setEditedSteelItems([]);
      }
    }
  }, [open, req, type]);

  if (!req) return null;
  const meta = TAB_META[type];
  const Icon = meta?.Icon || FileText;

  // Canonical steel formula: W(kg) = (D² ÷ 162) × 12.192 × N. Returns the
  // weight rounded to 2 dp for display + storage consistency.
  const steelWeightFor = (diameter_mm, rod_count) => {
    const d = parseFloat(diameter_mm) || 0;
    const n = parseFloat(rod_count) || 0;
    if (d <= 0 || n <= 0) return 0;
    return Math.round(((d * d) / 162) * 12.192 * n * 100) / 100;
  };
  const editedSteelTotalWeight = editedSteelItems.reduce(
    (s, it) => s + (steelWeightFor(it.diameter_mm, it.rod_count) || 0), 0,
  );
  const editedSteelTotalRods = editedSteelItems.reduce(
    (s, it) => s + (parseFloat(it.rod_count) || 0), 0,
  );

  const updateSteelRod = (idx, newRodCount) => {
    const next = editedSteelItems.map((it, i) => {
      if (i !== idx) return it;
      const rc = parseFloat(newRodCount);
      return {
        ...it,
        rod_count: isNaN(rc) ? '' : rc,
        calculated_weight_kg: steelWeightFor(it.diameter_mm, rc),
      };
    });
    setEditedSteelItems(next);
    // Auto-sync Quantity input when the steel breakdown drives it.
    const newTotal = next.reduce(
      (s, it) => s + (steelWeightFor(it.diameter_mm, it.rod_count) || 0), 0,
    );
    setApprovedQty(String(Math.round(newTotal * 100) / 100));
  };

  const handle = () => {
    const extra = {};
    if (type === 'material' && approvedQty) extra.approved_qty = parseFloat(approvedQty);
    if (isInitialMaterialReview) {
      // Pass field edits only when they differ from the original values.
      if ((editDescription || '').trim() && editDescription.trim() !== (req.material_name || '')) {
        extra.material_name = editDescription.trim();
      }
      if ((editBrand || '') !== (req.brand || '')) {
        extra.brand = editBrand;
      }
      if (approvedQty && parseFloat(approvedQty) !== parseFloat(req.quantity || 0)) {
        extra.quantity = parseFloat(approvedQty);
      }
      if (editSeHours && parseInt(editSeHours, 10) !== parseInt(req.se_requested_hours || 0, 10)) {
        extra.se_requested_hours = parseInt(editSeHours, 10);
      }
      // If Planning edited rod counts on a Steel request, send the updated
      // breakdown so backend `steel_specs.items` + totals stay consistent.
      if (editedSteelItems.length > 0 && req?.steel_specs?.items) {
        const origItems = req.steel_specs.items;
        const changed = editedSteelItems.some((it, i) =>
          (parseFloat(it.rod_count) || 0) !== (parseFloat(origItems[i]?.rod_count) || 0),
        );
        if (changed) {
          const items = editedSteelItems.map(it => ({
            diameter_mm: it.diameter_mm,
            rod_count: parseFloat(it.rod_count) || 0,
            calculated_weight_kg: steelWeightFor(it.diameter_mm, it.rod_count),
            remarks: it.remarks || '',
          }));
          extra.steel_specs = {
            ...req.steel_specs,
            items,
            total_items: items.length,
            total_rods: items.reduce((s, x) => s + x.rod_count, 0),
            total_weight_kg: Math.round(items.reduce((s, x) => s + x.calculated_weight_kg, 0) * 100) / 100,
          };
        }
      }
    }
    if (type === 'petty') extra.remarks = remarks;
    onSubmit(extra);
  };
  const handleRevision = () => {
    if (!revisionRemarks.trim()) return;
    onRevision?.(revisionRemarks);
  };
  const handleReject = () => {
    if (!rejectReason.trim()) return;
    onReject?.(rejectReason);
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onCancel()}>
      <DialogContent className="max-w-[96vw] sm:max-w-4xl max-h-[92vh] overflow-y-auto" data-testid="planning-review-dialog-v2">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-green-700">
            <Icon className="h-5 w-5" /> Review &amp; Approve — {meta?.label}
            {req.request_number && (
              <Badge variant="outline" className="font-mono text-xs bg-blue-50 text-blue-700 border-blue-200 ml-2">{req.request_number}</Badge>
            )}
          </DialogTitle>
        </DialogHeader>
        <Tabs defaultValue="details" className="w-full">
          <TabsList className="grid w-full grid-cols-2 mb-3">
            <TabsTrigger value="details" data-testid="review-tab-details">Details</TabsTrigger>
            <TabsTrigger value="timeline" data-testid="review-tab-timeline">Timeline</TabsTrigger>
          </TabsList>
          <TabsContent value="details" className="space-y-3 mt-0">
          {/* Header */}
          <Card className={`border-l-4 ${type === 'material' ? 'border-l-blue-500 bg-blue-50' : (type === 'labour_stages' || type === 'labour_payments') ? 'border-l-amber-500 bg-amber-50' : 'border-l-emerald-500 bg-emerald-50'}`}>
            <CardContent className="p-3">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-[11px] uppercase text-gray-500 font-semibold">Project</p>
                  <p className="font-bold text-sm flex items-center gap-1"><Briefcase className="h-3.5 w-3.5" /> {req.project_name || 'Unknown'}</p>
                </div>
                <div className="text-right">
                  <p className="text-[11px] uppercase text-gray-500 font-semibold">Amount</p>
                  <p className="font-bold text-base">{fmt(getAmount(req, type))}</p>
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Detail grid */}
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="bg-gray-50 rounded p-2">
              <p className="text-gray-500 text-[10px] uppercase">Description</p>
              {isInitialMaterialReview ? (
                <Input
                  value={editDescription}
                  onChange={e => setEditDescription(e.target.value)}
                  className="h-7 text-xs mt-0.5"
                  data-testid="planning-edit-description"
                />
              ) : (
                <p className="font-medium">{getTitle(req, type)}</p>
              )}
            </div>
            <div className="bg-gray-50 rounded p-2">
              <p className="text-gray-500 text-[10px] uppercase flex items-center gap-1"><UserIcon className="h-3 w-3" /> Requested by</p>
              <p className="font-medium">{getRequester(req)}</p>
            </div>
            {type === 'material' && (
              <>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase">Quantity</p>
                  {isInitialMaterialReview ? (
                    <div className="flex items-center gap-1 mt-0.5">
                      <Input
                        type="number"
                        min="0"
                        value={approvedQty}
                        onChange={e => setApprovedQty(e.target.value)}
                        className="h-7 text-xs"
                        data-testid="planning-edit-quantity"
                      />
                      <span className="text-[10px] text-gray-500">{req.unit || ''}</span>
                    </div>
                  ) : (
                    <p className="font-medium">{req.quantity} {req.unit || ''}</p>
                  )}
                </div>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase">Brand</p>
                  {isInitialMaterialReview ? (
                    <Input
                      value={editBrand}
                      onChange={e => setEditBrand(e.target.value)}
                      className="h-7 text-xs mt-0.5"
                      data-testid="planning-edit-brand"
                    />
                  ) : (
                    <p className="font-medium">{req.brand || '-'}</p>
                  )}
                </div>
                {/* Steel specifications — when SE picked a Steel material the
                    request carries diameter / rod count / calculated weight
                    metadata. Shown prominently so Planning can verify the
                    bar size + count before approval. */}
                {req.steel_specs && (
                  <div className="bg-slate-50 border border-slate-300 rounded p-2 col-span-2" data-testid="planning-review-steel-specs">
                    <p className="text-slate-700 text-[10px] uppercase font-semibold flex items-center gap-1">⚙ Steel Specifications</p>
                    {req.steel_specs.items?.length > 0 ? (
                      <>
                        <p className="text-[10px] text-slate-600 mt-1">
                          {editedSteelItems.length || req.steel_specs.total_items} items · {isInitialMaterialReview ? editedSteelTotalRods : req.steel_specs.total_rods} rods · <span className="text-amber-700 font-bold">{isInitialMaterialReview ? editedSteelTotalWeight.toFixed(2) : req.steel_specs.total_weight_kg} kg</span>
                          {isInitialMaterialReview && (
                            <span className="ml-2 text-[9px] italic text-emerald-700">Rod count is editable — Weight & Quantity auto-update</span>
                          )}
                        </p>
                        <table className="w-full text-[11px] mt-1.5">
                          <thead className="text-[9px] uppercase text-gray-500 border-b border-slate-300"><tr><th className="text-left py-0.5">#</th><th className="text-left">Diameter</th><th className="text-right">Rods × 40 ft</th><th className="text-right">Weight</th><th className="text-left pl-2">Remarks</th></tr></thead>
                          <tbody>
                            {(isInitialMaterialReview ? editedSteelItems : req.steel_specs.items).map((it, ii) => (
                              <tr key={ii} className="border-b border-slate-200 last:border-0">
                                <td className="py-0.5">{ii + 1}</td>
                                <td className="font-semibold text-slate-800">Ø {it.diameter_mm} mm</td>
                                <td className="text-right">
                                  {isInitialMaterialReview ? (
                                    <Input
                                      type="number"
                                      min="0"
                                      step="1"
                                      value={it.rod_count}
                                      onChange={(e) => updateSteelRod(ii, e.target.value)}
                                      className="h-6 text-right text-[11px] w-20 ml-auto"
                                      data-testid={`planning-steel-rod-${it.diameter_mm}`}
                                    />
                                  ) : it.rod_count}
                                </td>
                                <td className="text-right font-semibold text-amber-700">{(isInitialMaterialReview ? steelWeightFor(it.diameter_mm, it.rod_count) : it.calculated_weight_kg)} kg</td>
                                <td className="pl-2 text-gray-500 italic">{it.remarks || '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    ) : (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mt-1.5">
                        <div>
                          <p className="text-[9px] uppercase text-gray-500">Diameter</p>
                          <p className="font-bold text-sm text-slate-800">Ø {req.steel_specs.diameter_mm} mm</p>
                        </div>
                        <div>
                          <p className="text-[9px] uppercase text-gray-500">No. of Rods</p>
                          <p className="font-bold text-sm text-slate-800">{req.steel_specs.rod_count} × {req.steel_specs.rod_length_ft || 40} ft</p>
                        </div>
                        <div>
                          <p className="text-[9px] uppercase text-gray-500">Weight</p>
                          <p className="font-bold text-sm text-amber-700">{req.steel_specs.calculated_weight_kg} kg</p>
                        </div>
                        <div>
                          <p className="text-[9px] uppercase text-gray-500">Formula</p>
                          <p className="text-[10px] text-gray-600">D² ÷ 162 × 12.192 × N</p>
                        </div>
                      </div>
                    )}
                  </div>
                )}
                {/* Procurement-priced fields */}
                {req.vendor_name && (
                  <div className="bg-amber-50 border border-amber-200 rounded p-2 col-span-2">
                    <p className="text-amber-700 text-[10px] uppercase font-semibold">Procurement Vendor</p>
                    <p className="font-bold text-sm">{req.vendor_name}</p>
                    <p className="text-[10px] text-gray-600 mt-0.5">
                      Unit: {fmt(req.unit_rate || req.unit_price || 0)} · Total: {fmt(req.estimated_price || req.total_amount || 0)}
                      {req.transport_cost > 0 && <> · Transport: {fmt(req.transport_cost)}</>}
                      {req.discount > 0 && <> · Discount: {fmt(req.discount)}</>}
                    </p>
                  </div>
                )}
                {req.payment_mode && (
                  <div className="bg-blue-50 border border-blue-200 rounded p-2">
                    <p className="text-blue-700 text-[10px] uppercase font-semibold">Payment Mode</p>
                    <p className="font-bold text-sm capitalize">{(req.payment_mode || '').replace(/_/g, ' ')}</p>
                    {req.payment_mode === 'credit' && req.credit_days && (
                      <p className="text-[10px] text-gray-600">Pay {req.credit_days} days after delivery</p>
                    )}
                    {req.payment_mode === 'advance' && (req.advance_amount || req.advance_percent) && (
                      <p className="text-[10px] text-gray-600">
                        Advance: {fmt(req.advance_amount || 0)}{req.advance_percent ? ` (${req.advance_percent}%)` : ''}
                        {req.balance_amount > 0 && <> · Balance: {fmt(req.balance_amount)}</>}
                      </p>
                    )}
                  </div>
                )}
                {(req.expected_delivery || req.timeline_value) && (
                  <div className="bg-emerald-50 border border-emerald-200 rounded p-2">
                    <p className="text-emerald-700 text-[10px] uppercase font-semibold">Procurement Delivery</p>
                    <p className="font-bold text-sm">
                      {req.expected_delivery
                        ? new Date(req.expected_delivery).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
                        : `${req.timeline_value} days`}
                    </p>
                  </div>
                )}
                {req.se_requested_hours && (
                  <div className={`rounded p-2 border ${req.delivery_delta_hours > 0 ? 'bg-red-50 border-red-200' : 'bg-blue-50 border-blue-200'}`}>
                    <p className={`text-[10px] uppercase font-semibold ${req.delivery_delta_hours > 0 ? 'text-red-700' : 'text-blue-700'}`}>SE Expected</p>
                    {isInitialMaterialReview ? (
                      <div className="flex items-center gap-1 mt-0.5">
                        <Input
                          type="number"
                          min="1"
                          value={editSeHours}
                          onChange={e => setEditSeHours(e.target.value)}
                          className="h-7 text-xs"
                          data-testid="planning-edit-se-hours"
                        />
                        <span className="text-[10px] text-gray-500">hrs</span>
                      </div>
                    ) : (
                      <p className="font-bold text-sm">{req.se_delivery_choice === '24h' ? '24 hours' : req.se_delivery_choice === '48h' ? '48 hours' : (req.se_expected_delivery ? new Date(req.se_expected_delivery).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }) : `${req.se_requested_hours}h`)}</p>
                    )}
                    {req.delivery_delta_hours > 0 && (
                      <p className="text-[10px] text-red-700 italic mt-0.5">⚠ +{req.delivery_delta_hours}h late vs SE</p>
                    )}
                  </div>
                )}
                {req.late_delivery_reason && (
                  <div className="bg-red-50 border border-red-200 rounded p-2 col-span-2">
                    <p className="text-red-700 text-[10px] uppercase font-semibold">Late Delivery Reason (Procurement)</p>
                    <p className="italic text-red-700">"{req.late_delivery_reason}"</p>
                  </div>
                )}
                {req.se_emergency_reason && (
                  <div className="bg-orange-50 border border-orange-200 rounded p-2 col-span-2">
                    <p className="text-orange-700 text-[10px] uppercase font-semibold">⚡ SE Emergency Reason</p>
                    <p className="italic text-orange-700">"{req.se_emergency_reason}"</p>
                  </div>
                )}
                {req.procurement_remarks && (
                  <div className="bg-gray-100 rounded p-2 col-span-2">
                    <p className="text-gray-600 text-[10px] uppercase font-semibold">Procurement Note</p>
                    <p className="italic text-gray-700">"{req.procurement_remarks}"</p>
                  </div>
                )}
              </>
            )}
            {(type === 'labour_stages' || type === 'labour_payments') && (
              <>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase">Contractor</p>
                  <p className="font-medium">{req.contractor_name || '-'}</p>
                </div>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase">Workers · Days</p>
                  <p className="font-medium">{req.num_workers || '-'} × {req.num_days || '-'}d</p>
                </div>
              </>
            )}
            {type === 'petty' && (
              <>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase">Purpose</p>
                  <p className="font-medium">{req.purpose || '-'}</p>
                </div>
                <div className="bg-gray-50 rounded p-2">
                  <p className="text-gray-500 text-[10px] uppercase flex items-center gap-1"><Calendar className="h-3 w-3" /> Requested</p>
                  <p className="font-medium">{req.created_at ? new Date(req.created_at).toLocaleDateString('en-IN') : '-'}</p>
                </div>
              </>
            )}
          </div>

          {/* Type-specific inputs */}
          {type === 'material' && !req.vendor_name && !isInitialMaterialReview && (
            <div>
              <Label className="text-xs font-semibold mb-1 block">Approved Quantity</Label>
              <Input
                type="number"
                min="0"
                value={approvedQty}
                onChange={e => setApprovedQty(e.target.value)}
                placeholder={`Original: ${req.quantity || 0}`}
                data-testid="approve-qty-input"
              />
              <p className="text-[10px] text-gray-400 mt-1">Leave blank to approve full quantity</p>
            </div>
          )}
          {isInitialMaterialReview && (
            <p className="text-[10px] text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-2 py-1">
              ✏ You can edit the description, brand, quantity and SE expected hours above before approving.
            </p>
          )}
          {type === 'petty' && (
            <div>
              <Label className="text-xs font-semibold mb-1 block">Approval Remarks (optional)</Label>
              <Textarea
                rows={2}
                value={remarks}
                onChange={e => setRemarks(e.target.value)}
                placeholder="Any notes for the accountant..."
                data-testid="approve-remarks-input"
              />
            </div>
          )}

          {req.remarks && (
            <div className="bg-amber-50 border border-amber-200 rounded p-2 text-xs">
              <p className="text-amber-700 font-semibold flex items-center gap-1 mb-0.5"><AlertCircle className="h-3 w-3" /> Requester's note</p>
              <p className="text-gray-700 italic">"{req.remarks}"</p>
            </div>
          )}

          {/* Inline revision-request box — appears when Planning clicks "Send for Revision" */}
          {mode === 'revision' && (
            <div className="bg-orange-50 border border-orange-200 rounded p-3 space-y-2" data-testid="planning-revision-box">
              <Label className="text-xs font-semibold text-orange-800">Revision remarks for Procurement *</Label>
              <Textarea
                rows={3}
                value={revisionRemarks}
                onChange={(e) => setRevisionRemarks(e.target.value)}
                placeholder="What needs to be corrected? (e.g. wrong vendor, price too high, change brand…)"
                className="text-sm"
                data-testid="planning-revision-remarks"
                autoFocus
              />
            </div>
          )}

          {/* Inline reject box */}
          {mode === 'reject' && (
            <div className="bg-red-50 border border-red-200 rounded p-3 space-y-2" data-testid="planning-reject-box">
              <Label className="text-xs font-semibold text-red-800">Rejection reason *</Label>
              <Textarea
                rows={3}
                value={rejectReason}
                onChange={(e) => setRejectReason(e.target.value)}
                placeholder="Why is this rejected entirely?"
                className="text-sm"
                data-testid="planning-reject-remarks"
                autoFocus
              />
            </div>
          )}
          </TabsContent>

          <TabsContent value="timeline" className="mt-0">
            <RequestTimeline req={req} type={type} />
          </TabsContent>
        </Tabs>
        <DialogFooter className="flex-col sm:flex-row gap-2">
          <Button variant="outline" onClick={onCancel} disabled={processing}>Cancel</Button>
          {mode === 'review' && (
            <>
              {/* Show Send-for-Revision + Reject only for material requests (Procurement-priced flow). */}
              {type === 'material' && (
                <>
                  {(req.status || '').toLowerCase() !== 'planning_initial_pending' && (
                    <Button
                      variant="outline"
                      className="text-orange-700 border-orange-300 hover:bg-orange-50"
                      onClick={() => setMode('revision')}
                      disabled={processing}
                      data-testid="planning-revision-btn"
                    >
                      <FileText className="h-4 w-4 mr-1" /> Send for Revision
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    className="text-red-700 border-red-300 hover:bg-red-50"
                    onClick={() => setMode('reject')}
                    disabled={processing}
                    data-testid="planning-reject-btn-inline"
                  >
                    <ThumbsDown className="h-4 w-4 mr-1" /> Reject
                  </Button>
                </>
              )}
              <Button className="bg-primary hover:bg-primary-hover" onClick={handle} disabled={processing} data-testid="approve-confirm-btn">
                {processing ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Approving…</> : <><ThumbsUp className="h-4 w-4 mr-1" /> Approve</>}
              </Button>
            </>
          )}
          {mode === 'revision' && (
            <>
              <Button variant="outline" onClick={() => setMode('review')} disabled={processing}>Back</Button>
              <Button
                className="bg-orange-600 hover:bg-orange-700"
                onClick={handleRevision}
                disabled={processing || !revisionRemarks.trim()}
                data-testid="planning-revision-confirm"
              >
                {processing ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Sending…</> : <>Send to Procurement</>}
              </Button>
            </>
          )}
          {mode === 'reject' && (
            <>
              <Button variant="outline" onClick={() => setMode('review')} disabled={processing}>Back</Button>
              <Button
                className="bg-red-600 hover:bg-red-700"
                onClick={handleReject}
                disabled={processing || !rejectReason.trim()}
                data-testid="planning-reject-confirm-inline"
              >
                {processing ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Rejecting…</> : <><ThumbsDown className="h-4 w-4 mr-1" /> Confirm Reject</>}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}


// =====================================================================
// Request Timeline — derives an audit trail purely from timestamps already
// stored on the request doc. Each detected event renders as a vertical
// stepper row with timestamp + actor + status colour. No new API needed.
// =====================================================================
function RequestTimeline({ req, type }) {
  if (!req) return null;
  const events = [];

  const add = (ts, label, actor, color = 'blue', meta = null) => {
    if (!ts) return;
    events.push({ ts, label, actor, color, meta });
  };

  // Material lifecycle events
  add(req.created_at || req.requested_at, 'Request Created', req.requested_by_name || req.created_by_name, 'gray');
  add(req.planning_initial_approved_at, 'Planning Head — Initial Approval', req.planning_initial_approved_by_name, 'amber');
  add(req.planning_initial_rejected_at, 'Planning Head — Rejected at Initial Review', req.planning_initial_rejected_by_name, 'red', req.planning_initial_rejection_reason);
  add(req.procurement_assigned_at || req.procurement_priced_at, 'Procurement — Vendor & Pricing Submitted', req.procurement_assigned_by_name || req.procurement_priced_by_name, 'orange', req.vendor_name ? `Vendor: ${req.vendor_name}` : null);
  add(req.revision_sent_at, 'Sent for Revision by Planning', req.revision_sent_by_name, 'orange', req.revision_remarks);
  add(req.accounts_approved_at, 'Accountant — Payment Approved', req.accounts_approved_by_name, 'cyan');
  add(req.accounts_rejected_at, 'Accountant — Rejected', req.accounts_rejected_by_name, 'red', req.accounts_rejection_reason);
  add(req.planning_final_approved_at || req.planning_approved_at, 'Planning Head — Final Approval', req.planning_final_approved_by_name || req.planning_approved_by_name, 'indigo');
  add(req.po_issued_at, 'Purchase Order Issued', req.po_issued_by_name, 'blue', req.po_number ? `PO: ${req.po_number}` : null);
  add(req.dispatched_at, 'Dispatched by Vendor', req.dispatched_by_name, 'sky');
  add(req.received_at || req.delivered_at, 'Goods Received (OTP Verified)', req.received_by_name || req.delivered_by_name, 'green');
  add(req.paid_at, 'Vendor Payment Released', req.paid_by_name, 'emerald');

  events.sort((a, b) => new Date(a.ts) - new Date(b.ts));

  if (events.length === 0) {
    return (
      <div className="text-center py-10 text-gray-400 text-sm">No timeline events recorded yet.</div>
    );
  }

  return (
    <div className="space-y-2" data-testid="planning-review-timeline">
      <p className="text-xs text-gray-500 italic mb-3">{events.length} events · derived from request audit fields</p>
      {events.map((e, i) => (
        <div key={i} className={`flex gap-3 border-l-4 border-l-${e.color}-400 bg-${e.color}-50/40 rounded p-2.5`} data-testid={`timeline-event-${i}`}>
          <div className={`mt-0.5 h-6 w-6 rounded-full bg-${e.color}-600 text-white flex items-center justify-center text-[10px] font-bold flex-shrink-0`}>{i + 1}</div>
          <div className="flex-1 min-w-0">
            <p className="text-xs sm:text-sm font-semibold text-gray-800">{e.label}</p>
            <p className="text-[11px] text-gray-500 flex flex-wrap gap-x-2 gap-y-0.5">
              {e.actor && <span><span className="font-medium">{e.actor}</span></span>}
              <span>{new Date(e.ts).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })}</span>
            </p>
            {e.meta && <p className="text-[11px] text-gray-600 italic mt-0.5">"{e.meta}"</p>}
          </div>
        </div>
      ))}
    </div>
  );
}


// =====================================================================
// Material Lifecycle View — procurement-style cards, Planning's perspective
// =====================================================================
function MaterialLifecycleView({ items, loading, bucket, setBucket, onApprove, processing, readOnly = false, onDelete = null, onArchive = null, onUnarchive = null }) {
  // Sub-filter for the "Payment Pending" bucket — mirrors the Procurement board.
  const [paymentSubTab, setPaymentSubTab] = useState('all');  // 'all' | 'post_delivery' | 'advance' | 'full_advance'

  // Current stock per project, so each card can show "already have X in
  // stock" next to the requested material — helps Planning avoid approving
  // a fresh order when the site already has enough on hand. Fetched once per
  // unique project_id present in the list (not per-card) to avoid N+1 calls.
  const [stockByProject, setStockByProject] = useState({});
  useEffect(() => {
    const projectIds = [...new Set(items.map(r => r.project_id).filter(Boolean))];
    const missing = projectIds.filter(pid => !stockByProject[pid]);
    if (missing.length === 0) return;
    (async () => {
      const entries = await Promise.all(missing.map(async (pid) => {
        try {
          const res = await axios.get(`${API}/material-inventory/latest`, { params: { project_id: pid } });
          const map = {};
          (res.data || []).forEach(e => {
            const name = (e.material_name || '').trim().toLowerCase();
            if (!name) return;
            map[name] = { stock: e.closing_stock ?? e.current_stock ?? 0, unit: e.unit || '' };
          });
          return [pid, map];
        } catch { return [pid, {}]; }
      }));
      setStockByProject(prev => ({ ...prev, ...Object.fromEntries(entries) }));
    })();
  }, [items]); // eslint-disable-line react-hooks/exhaustive-deps

  // Hide requests whose status maps to no tab (rejected/revision/unmapped) —
  // otherwise "All" would count more than the sum of the visible tabs below.
  const visible = useMemo(() => items.filter(r => bucketForMaterial(r) !== null), [items]);

  const counts = useMemo(() => {
    const c = { all: visible.length };
    MAT_LIFECYCLE_BUCKETS.forEach(b => { if (b.key !== 'all') c[b.key] = 0; });
    visible.forEach(r => {
      const b = bucketForMaterial(r);
      c[b] = (c[b] || 0) + 1;
    });
    return c;
  }, [visible]);

  // Counts for the Payment Pending sub-tabs.
  const paymentCounts = useMemo(() => {
    const scope = visible.filter(r => bucketForMaterial(r) === 'payment_pending');
    let adv = 0;
    let fullAdv = 0;
    let postDelivery = 0;
    scope.forEach(r => {
      const phase = awaitingPaymentPhase(r);
      if (phase === 'advance') adv += 1;
      else if (phase === 'full_advance') fullAdv += 1;
      else postDelivery += 1;
    });
    return { all: scope.length, post_delivery: postDelivery, advance: adv, full_advance: fullAdv };
  }, [visible]);

  const visibleItems = useMemo(() => {
    let scope = bucket === 'all' ? visible : visible.filter(r => bucketForMaterial(r) === bucket);
    if (bucket === 'payment_pending' && paymentSubTab !== 'all') {
      scope = scope.filter(r => awaitingPaymentPhase(r) === paymentSubTab);
    }
    // High Priority items float to the top of every bucket.
    return [...scope].sort((a, b) => {
      const ap = a.is_high_priority ? 1 : 0;
      const bp = b.is_high_priority ? 1 : 0;
      if (ap !== bp) return bp - ap;
      return new Date(b.created_at || 0) - new Date(a.created_at || 0);
    });
  }, [visible, bucket, paymentSubTab]);

  return (
    <div className="space-y-3">
      {/* Lifecycle filter cards — "Planning Approval" first */}
      <div className="grid grid-cols-4 sm:grid-cols-8 gap-1.5" data-testid="planning-mat-lifecycle-cards">
        {MAT_LIFECYCLE_BUCKETS.map(b => {
          const Icon = b.Icon;
          const active = bucket === b.key;
          const count = counts[b.key] || 0;
          return (
            <button
              key={b.key}
              onClick={() => setBucket(b.key)}
              className={`flex flex-col items-center justify-center gap-0.5 px-1 py-2 rounded-md border text-[10px] sm:text-[11px] font-medium transition-all min-h-[58px] ${
                active ? b.active + ' shadow-sm' : b.cls + ' hover:shadow-sm'
              }`}
              data-testid={`planning-mat-bucket-${b.key}`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span className="leading-tight text-center">{b.label}</span>
              <span className={`text-xs font-bold ${active ? 'text-white' : ''}`}>{count}</span>
            </button>
          );
        })}
      </div>

      {/* Payment Pending sub-tab — Post-Delivery / Advance / Full Advance */}
      {bucket === 'payment_pending' && (
        <div className="flex items-center gap-1.5 flex-wrap" data-testid="planning-payment-subtabs">
          {[
            { key: 'all', label: 'All', count: paymentCounts.all },
            { key: 'post_delivery', label: 'Post-Delivery', count: paymentCounts.post_delivery },
            { key: 'advance', label: 'Advance', count: paymentCounts.advance },
            { key: 'full_advance', label: 'Full Advance', count: paymentCounts.full_advance },
          ].map(t => {
            const active = paymentSubTab === t.key;
            return (
              <button
                key={t.key}
                onClick={() => setPaymentSubTab(t.key)}
                className={`px-3 py-1.5 rounded-full text-[11px] font-medium border transition ${
                  active
                    ? 'bg-cyan-600 text-white border-cyan-600 shadow-sm'
                    : 'bg-white text-cyan-700 border-cyan-200 hover:bg-cyan-50'
                }`}
                data-testid={`planning-payment-subtab-${t.key}`}
              >
                {t.label} <span className={`ml-1 px-1.5 py-0.5 rounded-full text-[10px] font-bold ${active ? 'bg-white/20' : 'bg-cyan-100 text-cyan-700'}`}>{t.count}</span>
              </button>
            );
          })}
        </div>
      )}

      {/* Card list */}
      {loading ? (
        <p className="text-center text-xs text-gray-400 py-10"><Loader2 className="h-5 w-5 animate-spin inline mr-1" /> Loading…</p>
      ) : visibleItems.length === 0 ? (
        <Card><CardContent className="p-10"><p className="text-center text-xs text-gray-400">
          {bucket === 'planning_awaiting' ? 'No requests awaiting your approval' : 'No requests in this bucket'}
        </p></CardContent></Card>
      ) : (
        <div className="space-y-2" data-testid="planning-mat-card-list">
          {visibleItems.map(req => (
            <PlanningMaterialCard key={req.request_id} req={req} onClick={() => onApprove(req)} processing={processing} readOnly={readOnly} onDelete={onDelete} onArchive={onArchive} onUnarchive={onUnarchive} stockInfo={stockByProject[req.project_id]?.[(req.material_name || '').trim().toLowerCase()]} />
          ))}
        </div>
      )}
    </div>
  );
}

// Same Advance/Balance breakdown as the Procurement board — uses
// `advance_paid_amount` (stamped once Accountant actually releases the
// advance) rather than status, since the request keeps moving through
// Transit / Collect Material / Purchase Verification with the advance
// already paid long before pending_balance_payment appears.
function MaterialAmountSummary({ req }) {
  const total = Number(req.estimated_price || req.total_amount || 0);
  const status = (req.status || '').toLowerCase();
  const isAdvanceMode = (req.payment_mode || '').toLowerCase() === 'advance';
  const isFinal = ['delivered', 'completed', 'closed'].includes(status);
  const advancePaid = Number(req.advance_paid_amount || 0) > 0;

  if (isAdvanceMode && !isFinal) {
    const advanceAmt = Number(req.advance_amount || 0);
    const balanceAmt = Number(req.balance_amount ?? (total - advanceAmt));
    if (advancePaid) {
      return (
        <div className="text-right shrink-0">
          <span className="inline-block text-[9px] px-1.5 py-0.5 rounded-full bg-green-50 text-green-700 border border-green-200 font-medium">
            ✓ Advance {fmt(advanceAmt)} Collected
          </span>
          <p className="text-sm font-semibold text-emerald-700 mt-0.5">Balance {fmt(balanceAmt)}</p>
        </div>
      );
    }
    return (
      <div className="text-right leading-tight shrink-0">
        <p className="text-[10px] font-semibold text-amber-700">Advance Pending {fmt(advanceAmt)}</p>
        <p className="text-[10px] text-gray-500">Balance on Delivery {fmt(balanceAmt)}</p>
        <p className="text-sm font-semibold text-emerald-700">Total {fmt(total)}</p>
      </div>
    );
  }

  return total ? <span className="text-sm font-semibold text-emerald-700 shrink-0">{fmt(total)}</span> : null;
}

function PlanningMaterialCard({ req, onClick, processing, readOnly = false, onDelete = null, onArchive = null, onUnarchive = null, stockInfo = null }) {
  const status = (req.status || '').toLowerCase();
  const bucket = bucketForMaterial(req);
  const cardCfg = MAT_LIFECYCLE_BUCKETS.find(b => b.key === bucket);
  // Jul 10 2026 — Once the SE has physically collected the material, every
  // downstream stage still comes from the same SE hand-off, so surface a
  // constant "SE Received" tag ahead of the stage badge as a reminder.
  // Exception: `pending_advance_payment` (Advance mode) fires BEFORE the
  // material ever moves to the SE — Accountant must release the advance
  // first — so it must not claim SE Received yet.
  const seReceived = status !== 'pending_advance_payment' && ['purchase_verification', 'payment_pending', 'completed'].includes(bucket);
  // GM (or any explicit read-only viewer) only ever sees a View button —
  // even for actionable statuses. The card click still opens the dialog
  // (read-only) so they can audit details.
  const isActionable = !readOnly && (status === 'procurement_priced' || status === 'planning_initial_pending');
  const isInitialReview = status === 'planning_initial_pending';
  const id = req.request_id;
  const isProcessing = processing === id;
  let deliveryLabel = '—';
  if (req.expected_delivery) {
    deliveryLabel = fmtDate(req.expected_delivery);
  } else if (req.timeline_type === 'days' && req.timeline_value) {
    deliveryLabel = `${req.timeline_value} days`;
  }
  const pmCfg = PAYMENT_MODE_DISPLAY[req.payment_mode];
  const totalAmt = Number(req.total_amount || req.estimated_price || req.estimated_cost || req.final_price || 0);
  // `paid_amount` is only set on simple (non-split) full payments — an
  // advance/balance-split request tracks money actually collected on the
  // parent doc as `advance_paid_amount` / `balance_paid_amount` instead, so
  // a collected advance was showing as ₹0 Paid without this.
  const paidAmt = Number(req.paid_amount || 0) + Number(req.advance_paid_amount || 0) + Number(req.balance_paid_amount || 0);
  const [photoPreview, setPhotoPreview] = useState({ open: false, index: 0 });
  const photos = [
    { id: req.vehicle_front_image_id, label: 'Vehicle Front' },
    { id: req.vehicle_side_image_id, label: 'Vehicle Side' },
    { id: req.material_image_id, label: 'Material' },
    { id: req.dp_copy_image_id, label: 'DP Copy' },
    ...(!req.vehicle_front_image_id && !req.vehicle_side_image_id && req.lorry_image_id
      ? [{ id: req.lorry_image_id, label: 'Lorry' }] : []),
  ].filter(p => p.id);
  return (
    <div className="relative">
      {req.is_high_priority && (
        <div
          className="absolute -top-2 left-3 z-10 px-2 py-0.5 rounded-full bg-red-600 text-white text-[10px] font-bold uppercase tracking-wide shadow-md flex items-center gap-1"
          data-testid={`planning-mat-priority-ribbon-${id}`}
        >
          ⚡ High Priority
        </div>
      )}
      <Card
        className={`hover:shadow-md transition-shadow cursor-pointer border-l-4 ${req.is_high_priority ? 'ring-2 ring-red-300' : ''}`}
        style={{ borderLeftColor: req.is_high_priority ? '#dc2626' : '#d97706' }}
        onClick={onClick}
        data-testid={`planning-mat-card-${id}`}
      >
      <CardContent className="p-3 sm:p-4">
        <div className="flex items-center justify-between mb-2 gap-2 flex-wrap">
          <div className="flex items-center gap-1.5 flex-wrap">
            {seReceived && (
              <Badge variant="outline" className="text-[10px] bg-lime-50 text-lime-700 border-lime-200" data-testid={`planning-mat-se-received-${id}`}>
                SE Received
              </Badge>
            )}
            <Badge variant="outline" className={`text-[10px] ${cardCfg?.cls || ''}`}>
              {cardCfg?.label || status}
            </Badge>
            {pmCfg && (
              <Badge variant="outline" className={`text-[10px] ${pmCfg.cls}`}>{pmCfg.label}</Badge>
            )}
            {(req.request_number || req.order_id) && (
              <Badge variant="outline" className="text-[10px] font-mono border-violet-300 text-violet-700 bg-violet-50">{req.request_number || req.order_id}</Badge>
            )}
          </div>
          <MaterialAmountSummary req={req} />
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 text-xs">
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400">Date</p>
            <p className="font-medium">{fmtDate(req.created_at)}</p>
          </div>
          <div className="sm:col-span-2">
            <p className="text-[10px] uppercase font-semibold text-gray-400">Material</p>
            <p className="font-medium truncate">{req.material_name}</p>
            {req.brand && <p className="text-[10px] text-gray-500">Brand: {req.brand}</p>}
            {stockInfo && stockInfo.stock > 0 && (
              <p className="text-[10px] text-amber-700 font-medium" data-testid={`planning-mat-stock-${req.request_id}`}>
                Already in stock: {stockInfo.stock} {stockInfo.unit || req.unit || ''}
              </p>
            )}
          </div>
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400">Qty</p>
            <p className="font-medium">{req.quantity} {req.unit || ''}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400 flex items-center gap-1"><Calendar className="h-2.5 w-2.5" /> Delivery</p>
            <p className="font-medium">{deliveryLabel}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400">Total / Paid</p>
            <p className="font-medium">{fmt(totalAmt)} / {fmt(paidAmt)}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400">Project</p>
            <p className="font-medium truncate">{req.project_name}</p>
          </div>
          <div className="col-span-2 sm:col-span-2">
            <p className="text-[10px] uppercase font-semibold text-gray-400">Vendor (Procurement)</p>
            <p className="font-medium truncate">{req.vendor_name || '—'}</p>
          </div>
          <div>
            <p className="text-[10px] uppercase font-semibold text-gray-400">SE</p>
            <p className="font-medium truncate">{req.site_engineer_name || '—'}</p>
          </div>
          <div className="sm:col-span-1 flex items-center gap-1.5">
            {isActionable ? (
              <Button
                size="sm"
                className={`h-8 flex-1 text-xs gap-1 mt-3 sm:mt-0 ${isInitialReview ? 'bg-yellow-600 hover:bg-yellow-700' : 'bg-primary hover:bg-primary-hover'}`}
                disabled={isProcessing}
                onClick={(e) => { e.stopPropagation(); onClick(); }}
                data-testid={`planning-mat-card-approve-${id}`}
              >
                <ThumbsUp className="h-3 w-3" /> {isInitialReview ? 'Review' : 'Approve'}
              </Button>
            ) : (
              <Button
                size="sm"
                variant="outline"
                className="h-8 flex-1 text-xs gap-1 mt-3 sm:mt-0"
                onClick={(e) => { e.stopPropagation(); onClick(); }}
                data-testid={`planning-mat-card-view-${id}`}
              >
                <FileText className="h-3 w-3" /> View
              </Button>
            )}
            {/* Archive is a purely organizational flag — it never touches
                `status`, so archiving/restoring here has zero effect on the
                SE's (or any other role's) own view of the request. */}
            {!req.is_archived && onArchive && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 w-8 p-0 mt-3 sm:mt-0 border-gray-200 text-gray-500 hover:bg-gray-50 hover:text-gray-700"
                onClick={(e) => { e.stopPropagation(); onArchive(req); }}
                data-testid={`planning-mat-card-archive-${id}`}
                title="Archive"
              >
                <Archive className="h-3.5 w-3.5" />
              </Button>
            )}
            {req.is_archived && onUnarchive && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 w-8 p-0 mt-3 sm:mt-0 border-emerald-200 text-emerald-600 hover:bg-emerald-50 hover:text-emerald-700"
                onClick={(e) => { e.stopPropagation(); onUnarchive(req); }}
                data-testid={`planning-mat-card-unarchive-${id}`}
                title="Restore from Archive"
              >
                <ArchiveRestore className="h-3.5 w-3.5" />
              </Button>
            )}
            {/* Super Admin: Trash button purges the material request via the
                DELETE endpoint (super_admin bypasses the post-approval lock
                guard). One-time `confirm()` prompt to prevent fat-finger
                deletes. Not rendered for any other role. */}
            {onDelete && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 w-8 p-0 mt-3 sm:mt-0 border-rose-200 text-rose-600 hover:bg-rose-50 hover:text-rose-700 hover:border-rose-300"
                onClick={(e) => { e.stopPropagation(); onDelete(req); }}
                data-testid={`planning-mat-card-delete-${id}`}
                title="Delete (Super Admin only)"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        </div>

        {/* SE-uploaded delivery photos — same inline-thumbnail + lightbox
            pattern as the Procurement board, so Planning can eyeball proof
            without opening the request. */}
        {photos.length > 0 && (
          <div className="mt-2 pt-2 border-t flex items-center gap-1.5 flex-wrap" data-testid={`planning-mat-photos-${id}`}>
            <span className="text-[10px] uppercase font-semibold text-gray-400">Photos:</span>
            {photos.map((p, i) => (
              <button
                key={p.label}
                type="button"
                onClick={(e) => { e.stopPropagation(); setPhotoPreview({ open: true, index: i }); }}
                title={p.label}
                className="h-9 w-9 shrink-0 rounded-md border border-gray-200 overflow-hidden hover:ring-2 hover:ring-amber-400 transition"
                data-testid={`planning-mat-photo-${id}-${p.label}`}
              >
                <img src={`${API}/files/${p.id}/download`} alt={p.label} className="h-full w-full object-cover" />
              </button>
            ))}
            <PhotoLightbox
              open={photoPreview.open}
              photos={photos.map(p => ({ src: `${API}/files/${p.id}/download`, label: p.label }))}
              index={photoPreview.index}
              onClose={() => setPhotoPreview({ open: false, index: 0 })}
              onIndexChange={(idx) => setPhotoPreview({ open: true, index: idx })}
            />
          </div>
        )}

        {req.procurement_remarks && (
          <div className="mt-2 pt-2 border-t text-[11px] italic text-gray-500 truncate">
            <span className="text-gray-400 font-medium not-italic">Procurement:</span> "{req.procurement_remarks}"
          </div>
        )}
        {status === 'procurement_revision' && req.revision_remarks && (
          <div className="mt-2 pt-2 border-t border-orange-200 text-[11px] text-orange-700 truncate">
            <span className="font-semibold">Revision sent:</span> "{req.revision_remarks}"
          </div>
        )}
        {status === 'planning_initial_pending' && req.procurement_rejected_at && (
          <div className="mt-2 pt-2 border-t border-red-200 text-[11px] text-red-700 truncate" data-testid="planning-procurement-reject-banner">
            <span className="font-semibold">Procurement rejected{req.procurement_rejected_by_name ? ` (${req.procurement_rejected_by_name})` : ''}:</span> "{req.procurement_rejection_reason}"
          </div>
        )}
      </CardContent>
    </Card>
    </div>
  );
}


// ---- Credit Settlement Approval List (Planning queue) ----
function CreditSettlementApprovalList({ entries, loading, onAction }) {
  const [processing, setProcessing] = useState(null);
  const [rejectDialog, setRejectDialog] = useState({ open: false, entry: null, reason: '' });

  const approve = async (e) => {
    setProcessing(e.ledger_id);
    try {
      await axios.post(`${API}/planning/credit-ledger/${e.ledger_id}/approve`, { notes: '' });
      toast.success('Approved — sent to Accountant');
      onAction?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Approval failed');
    } finally { setProcessing(null); }
  };

  const submitReject = async () => {
    if (!rejectDialog.reason.trim()) { toast.error('Reason required'); return; }
    setProcessing(rejectDialog.entry.ledger_id);
    try {
      await axios.post(`${API}/planning/credit-ledger/${rejectDialog.entry.ledger_id}/reject`, { reason: rejectDialog.reason });
      toast.success('Rejected — returned to Procurement');
      setRejectDialog({ open: false, entry: null, reason: '' });
      onAction?.();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Reject failed');
    } finally { setProcessing(null); }
  };

  if (loading) return <Card><CardContent className="py-12 text-center text-gray-400 flex items-center justify-center gap-2"><Loader2 className="h-5 w-5 animate-spin" /> Loading…</CardContent></Card>;
  if (!entries.length) return <Card><CardContent className="p-10"><p className="text-center text-xs text-gray-400">No credit settlement requests awaiting Planning approval</p></CardContent></Card>;

  return (
    <div className="space-y-2" data-testid="credit-approval-list">
      {entries.map(e => {
        const due = e.due_date ? new Date(e.due_date) : null;
        const daysLeft = due ? Math.round((due.getTime() - Date.now()) / 86400000) : null;
        const overdue = daysLeft !== null && daysLeft < 0;
        const dueLabel =
          daysLeft === null ? '—'
          : daysLeft < 0    ? `Overdue by ${Math.abs(daysLeft)}d`
          : daysLeft === 0  ? 'Due today'
          : `Due in ${daysLeft}d`;
        return (
          <Card key={e.ledger_id} className="hover:shadow-md transition-shadow" data-testid={`credit-approval-card-${e.ledger_id}`}>
            <CardContent className="p-3 sm:p-4">
              <div className="flex items-center justify-between mb-2 gap-2 flex-wrap">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <Badge variant="outline" className="text-[10px] bg-purple-50 text-purple-700 border-purple-200">Credit Settlement</Badge>
                  <Badge variant="outline" className={`text-[10px] ${overdue ? 'bg-red-50 text-red-700 border-red-200' : 'bg-gray-50 text-gray-600 border-gray-200'}`}>{dueLabel}</Badge>
                  <span className="text-[10px] text-gray-400 font-mono">#{e.ledger_id}</span>
                </div>
                <span className="text-sm font-semibold text-emerald-700 shrink-0">{fmt(e.amount)}</span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
                <div className="sm:col-span-2">
                  <p className="text-[10px] uppercase font-semibold text-gray-400">Material</p>
                  <p className="font-medium truncate">{e.material_name}</p>
                </div>
                <div>
                  <p className="text-[10px] uppercase font-semibold text-gray-400">Vendor</p>
                  <p className="font-medium truncate">{e.vendor_name}</p>
                </div>
                <div>
                  <p className="text-[10px] uppercase font-semibold text-gray-400">Delivered</p>
                  <p className="font-medium">{fmtDate(e.delivered_at)}</p>
                </div>
                <div>
                  <p className="text-[10px] uppercase font-semibold text-gray-400">Deadline</p>
                  <p className={`font-medium ${overdue ? 'text-red-600' : ''}`}>{fmtDate(e.due_date)}</p>
                </div>
              </div>
              {e.settlement_requested_by_name && (
                <p className="mt-2 text-[11px] text-gray-500">
                  Requested by <strong>{e.settlement_requested_by_name}</strong>
                  {e.settlement_remarks && <> · "{e.settlement_remarks}"</>}
                </p>
              )}
              <div className="mt-3 flex items-center justify-end gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8 text-xs gap-1 border-red-300 text-red-700 hover:bg-red-50"
                  onClick={() => setRejectDialog({ open: true, entry: e, reason: '' })}
                  disabled={processing === e.ledger_id}
                  data-testid={`credit-reject-btn-${e.ledger_id}`}
                >
                  <ThumbsDown className="h-3 w-3" /> Reject
                </Button>
                <Button
                  size="sm"
                  className="h-8 text-xs gap-1 bg-primary hover:bg-primary-hover"
                  onClick={() => approve(e)}
                  disabled={processing === e.ledger_id}
                  data-testid={`credit-approve-btn-${e.ledger_id}`}
                >
                  {processing === e.ledger_id ? <Loader2 className="h-3 w-3 animate-spin" /> : <ThumbsUp className="h-3 w-3" />} Approve & Send to Accountant
                </Button>
              </div>
            </CardContent>
          </Card>
        );
      })}

      <Dialog open={rejectDialog.open} onOpenChange={(o) => !o && setRejectDialog({ open: false, entry: null, reason: '' })}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-red-700"><ThumbsDown className="h-5 w-5" /> Reject Credit Settlement</DialogTitle>
          </DialogHeader>
          <div>
            <Label className="text-xs">Reason for rejection *</Label>
            <Textarea rows={3} value={rejectDialog.reason} onChange={(ev) => setRejectDialog({ ...rejectDialog, reason: ev.target.value })} placeholder="Why is this rejected?" className="mt-1 text-sm" data-testid="credit-reject-reason" />
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setRejectDialog({ open: false, entry: null, reason: '' })} disabled={!!processing}>Cancel</Button>
            <Button size="sm" className="bg-red-600 hover:bg-red-700" onClick={submitReject} disabled={!!processing} data-testid="credit-reject-confirm">
              {processing ? 'Rejecting…' : 'Confirm Reject'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
