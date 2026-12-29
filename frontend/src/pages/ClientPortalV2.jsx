import { useEffect, useState } from 'react';
import { Navigate, useNavigate, useParams } from 'react-router-dom';
import axios from 'axios';
import { clientSignInUrl } from '@/lib/clientSignIn';
import {
  LogOut,
  Home,
  FileText,
  Banknote,
  Receipt,
  ListChecks,
  Building2,
  MapPin,
  ChevronRight,
  ChevronLeft,
  Calendar,
  IndianRupee,
  FolderOpen,
  Download,
  Eye,
  Hammer,
  CheckCircle2,
  Clock,
  CalendarClock,
  ClipboardCheck,
  XCircle
} from 'lucide-react';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const fmt = (n) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(n || 0);
const fmtDate = (s) => { try { return new Date(s).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }); } catch { return s || '—'; } };

const FOOTER_TABS = [
  { id: 'estimates', label: 'Estimates', icon: FileText },
  { id: 'approvals', label: 'Approvals', icon: ClipboardCheck },
  { id: 'pre',       label: 'Pre-Const', icon: Hammer },
  { id: 'stages',    label: 'Stages',    icon: ListChecks },
  { id: 'schedule',  label: 'Schedule',  icon: Calendar },
  { id: 'income',    label: 'Payments',  icon: Receipt },
  { id: 'documents', label: 'Documents', icon: FolderOpen },
];

// =========================================================
// Top-level: handles auth gate + project list + selected project
// =========================================================
export default function ClientPortalV2() {
  const { projectId } = useParams();
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [projects, setProjects] = useState([]);
  const [selected, setSelected] = useState(null);

  useEffect(() => {
    (async () => {
      try {
        const res = await axios.get(`${API}/auth/me`);
        if (res.data?.role !== 'client') {
          toast.error('This portal is for clients only');
          window.location.href = '/login';
          return;
        }
        setUser(res.data);
        const p = await axios.get(`${API}/client-portal/my-projects`);
        const list = p.data || [];
        setProjects(list);
        if (projectId) {
          setSelected(list.find(x => x.project_id === projectId) || null);
        } else if (list.length === 1) {
          setSelected(list[0]);
        }
      } catch {
        // not logged in → show login screen
      } finally {
        setAuthChecking(false);
      }
    })();
  }, [projectId]);

  const handleLogout = async () => {
    try { await axios.post(`${API}/auth/logout`); } catch { /* */ }
    setUser(null);
    setProjects([]);
    setSelected(null);
    navigate('/client');
  };

  if (authChecking) {
    return <div className="min-h-screen bg-gray-50 flex items-center justify-center text-xs text-gray-500">Loading…</div>;
  }

  if (!user) {
    // Clients sign in at /login, then come back to this page.
    return <Navigate to={clientSignInUrl(window.location.pathname)} replace />;
  }

  if (!selected) {
    return <ProjectListScreen user={user} projects={projects} onPick={(p) => navigate(`/client/${p.project_id}`)} onLogout={handleLogout} />;
  }

  return (
    <ProjectDetailScreen
      user={user}
      project={selected}
      onBack={projects.length > 1 ? () => navigate('/client') : null}
      onLogout={handleLogout}
    />
  );
}

// =========================================================
// Project list (only when client has multiple projects)
// =========================================================
function ProjectListScreen({ user, projects, onPick, onLogout }) {
  return (
    <div className="min-h-screen bg-gray-50">
      <header className="bg-white border-b sticky top-0 z-30">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 lg:px-8 py-3 md:py-4 flex items-center justify-between">
          <div>
            <p className="text-[10px] md:text-xs text-gray-500 uppercase tracking-wide">Welcome</p>
            <p className="text-sm md:text-lg font-bold">{user?.name || 'Client'}</p>
          </div>
          <Button variant="ghost" size="sm" className="h-9 gap-2" onClick={onLogout} data-testid="cp-logout">
            <LogOut className="h-4 w-4" /> <span className="hidden sm:inline">Log out</span>
          </Button>
        </div>
      </header>
      <div className="mx-auto max-w-6xl px-3 sm:px-6 lg:px-8 py-3 md:py-6 space-y-2 md:space-y-4">
        <h2 className="text-xs md:text-sm font-semibold text-gray-700 px-1 uppercase md:normal-case">Your Projects</h2>
        {projects.length === 0 ? (
          <Card><CardContent className="p-8 text-center text-xs md:text-sm text-gray-400">No projects assigned to your account yet</CardContent></Card>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 sm:gap-4">
            {projects.map(p => (
              <Card key={p.project_id} className="hover:shadow-md transition-shadow cursor-pointer" onClick={() => onPick(p)} data-testid={`cp-project-${p.project_id}`}>
                <CardContent className="p-3 md:p-4 flex items-center gap-3">
                  <div className="w-10 h-10 md:w-12 md:h-12 rounded-lg bg-amber-100 flex items-center justify-center shrink-0">
                    <Building2 className="h-5 w-5 md:h-6 md:w-6 text-amber-600" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="font-semibold text-sm md:text-base truncate">{p.name}</p>
                    <p className="text-[11px] md:text-xs text-gray-500 truncate flex items-center gap-1"><MapPin className="h-3 w-3" /> {p.location || '—'}</p>
                    <p className="text-[10px] md:text-xs font-semibold text-amber-700 mt-0.5">{p.value_confirmed ? fmt(p.total_value) : 'Estimate not approved yet'}</p>
                  </div>
                  <ChevronRight className="h-4 w-4 text-gray-400" />
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function CountBadge({ n, className = '' }) {
  if (!(n > 0)) return null;
  return (
    <span className={`min-w-[18px] h-[18px] px-1 rounded-full bg-rose-600 text-white text-[10px] font-bold leading-[18px] text-center ${className}`}>
      {n}
    </span>
  );
}

// =========================================================
// Project detail screen.
// Phone: header + content + bottom tab bar.
// Tablet (md): header with a tab strip under it.
// Desktop (lg): left sidebar with the tabs, wider content.
// =========================================================
function ProjectDetailScreen({ user, project, onBack, onLogout }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState('estimates');

  const load = async ({ quiet = false } = {}) => {
    if (!quiet) setLoading(true);
    try {
      const res = await axios.get(`${API}/client-portal/project/${project.project_id}`);
      setData(res.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load project');
    } finally { if (!quiet) setLoading(false); }
  };

  useEffect(() => { load(); }, [project.project_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const pending = getPendingApprovals(data);
  // Ready-made by the server from the company's own project page.
  const summary = data?.summary || {};
  const badgeFor = (id) => (id === 'approvals' ? pending.count : 0);
  const activeTab = FOOTER_TABS.find(t => t.id === tab);

  const selectTab = (id) => {
    setTab(id);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <div className="min-h-screen bg-gray-50 lg:flex">
      {/* Desktop sidebar */}
      <aside className="hidden lg:flex lg:flex-col w-64 xl:w-72 shrink-0 h-screen sticky top-0 bg-white border-r" data-testid="cp-sidebar">
        <div className="px-5 py-5 border-b">
          {onBack && (
            <button type="button" onClick={onBack} className="mb-3 flex items-center gap-1 text-xs font-medium text-gray-500 hover:text-gray-800" data-testid="cp-side-back">
              <ChevronLeft className="h-3.5 w-3.5" /> All projects
            </button>
          )}
          <p className="text-[11px] text-gray-500 uppercase tracking-wide">Project</p>
          <p className="text-base font-bold text-gray-900 leading-snug break-words">{project.name}</p>
          {project.location && (
            <p className="mt-1 text-xs text-gray-500 flex items-center gap-1"><MapPin className="h-3 w-3 shrink-0" /> <span className="truncate">{project.location}</span></p>
          )}
        </div>
        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {FOOTER_TABS.map(t => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => selectTab(t.id)}
                className={`w-full flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${active ? 'bg-amber-50 text-amber-700' : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'}`}
                aria-current={active ? 'page' : undefined}
                data-testid={`cp-side-${t.id}`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${active ? 'stroke-[2.5]' : ''}`} />
                <span className="truncate">{t.id === 'pre' ? 'Pre-Construction' : t.label}</span>
                <CountBadge n={badgeFor(t.id)} className="ml-auto" />
              </button>
            );
          })}
        </nav>
        <div className="border-t p-3 flex items-center gap-3">
          <div className="h-9 w-9 rounded-full bg-amber-100 text-amber-700 flex items-center justify-center text-sm font-bold shrink-0">
            {(user?.name || 'C').trim().charAt(0).toUpperCase()}
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-gray-900 truncate">{user?.name || 'Client'}</p>
            <p className="text-[11px] text-gray-500 truncate">Client</p>
          </div>
          <Button variant="ghost" size="icon" className="h-9 w-9 shrink-0" onClick={onLogout} title="Log out" data-testid="cp-side-logout">
            <LogOut className="h-4 w-4" />
          </Button>
        </div>
      </aside>

      <div className="flex-1 min-w-0 pb-20 md:pb-10">
        {/* Phone / tablet header (the sidebar replaces it on desktop) */}
        <header className="lg:hidden bg-white border-b sticky top-0 z-30">
          <div className="mx-auto max-w-4xl px-4 sm:px-6 py-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1 min-w-0">
              {onBack && (
                <Button variant="ghost" size="icon" className="h-9 w-9 -ml-2 shrink-0" onClick={onBack} title="All projects" data-testid="cp-back">
                  <ChevronLeft className="h-5 w-5" />
                </Button>
              )}
              <div className="min-w-0">
                <p className="text-[10px] md:text-xs text-gray-500 uppercase tracking-wide truncate">Project</p>
                <p className="text-sm md:text-base font-bold truncate">{project.name}</p>
              </div>
            </div>
            <Button variant="ghost" size="sm" className="h-9 gap-2 shrink-0" onClick={onLogout} data-testid="cp-logout">
              <LogOut className="h-4 w-4" /> <span className="hidden md:inline">Log out</span>
            </Button>
          </div>
          {/* Tablet tab strip */}
          <div className="hidden md:block border-t">
            <div className="mx-auto max-w-4xl px-4 sm:px-6 flex gap-1 overflow-x-auto">
              {FOOTER_TABS.map(t => {
                const Icon = t.icon;
                const active = tab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => selectTab(t.id)}
                    className={`relative flex items-center gap-1.5 whitespace-nowrap px-3 py-2.5 text-sm font-medium border-b-2 transition-colors ${active ? 'border-amber-600 text-amber-700' : 'border-transparent text-gray-500 hover:text-gray-800'}`}
                    data-testid={`cp-strip-${t.id}`}
                  >
                    <Icon className="h-4 w-4" />
                    {t.label}
                    <CountBadge n={badgeFor(t.id)} />
                  </button>
                );
              })}
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-4xl lg:max-w-6xl px-3 sm:px-6 lg:px-8 py-3 md:py-6 space-y-3 md:space-y-5">
          {/* Desktop page title */}
          <div className="hidden lg:flex items-end justify-between gap-4">
            <div>
              <p className="text-xs text-gray-500">{project.name}</p>
              <h1 className="text-2xl font-bold text-gray-900">{tab === 'pre' ? 'Pre-Construction' : activeTab?.label}</h1>
            </div>
          </div>

          {/* Summary card */}
          <Card className="bg-primary text-white border-0">
            <CardContent className="p-4 md:p-5 sm:grid sm:grid-cols-3 sm:gap-4 sm:items-center">
              <div className="mb-2 sm:mb-0">
                <p className="text-[10px] md:text-xs uppercase opacity-80">Project Value</p>
                <p className="text-2xl md:text-3xl font-bold">{fmt(summary.grand_total)}</p>
              </div>
              <div className="grid grid-cols-2 gap-2 sm:col-span-2 sm:gap-4 text-[11px] md:text-sm">
                <div className="bg-white/15 rounded-lg px-3 py-2 md:py-3 backdrop-blur-sm">
                  <p className="opacity-80">Received</p>
                  <p className="font-bold md:text-lg">{fmt(summary.total_income)}</p>
                </div>
                <div className="bg-white/15 rounded-lg px-3 py-2 md:py-3 backdrop-blur-sm">
                  <p className="opacity-80">Balance</p>
                  <p className="font-bold md:text-lg">{fmt(summary.yet_to_receive)}</p>
                </div>
              </div>
            </CardContent>
          </Card>

          {!loading && tab !== 'approvals' && <PendingApprovalsBanner pending={pending} onOpen={() => selectTab('approvals')} />}

          {/* Tab content */}
          {loading ? (
            <Card><CardContent className="p-8 text-center text-xs md:text-sm text-gray-400">Loading…</CardContent></Card>
          ) : (
            <>
              {tab === 'estimates' && <EstimatesTab data={data} onOpenApprovals={() => selectTab('approvals')} />}
              {tab === 'approvals' && <ApprovalsTab data={data} pending={pending} projectId={project.project_id} onChanged={() => load({ quiet: true })} />}
              {tab === 'pre' && <PreConstructionTab data={data} />}
              {tab === 'stages' && <StagesTab data={data} />}
              {tab === 'schedule' && <ScheduleTab data={data} />}
              {tab === 'income' && <IncomeTab data={data} />}
              {tab === 'documents' && <DocumentsTab data={data} />}
            </>
          )}
        </main>
      </div>

      {/* Phone bottom nav */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-white border-t shadow-lg z-30 pb-[env(safe-area-inset-bottom)]">
        <div className="grid grid-cols-7">
          {FOOTER_TABS.map(t => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => selectTab(t.id)}
                className={`relative flex flex-col items-center justify-center gap-0.5 py-2 transition-colors ${active ? 'text-amber-600' : 'text-gray-500 hover:text-gray-700'}`}
                data-testid={`cp-tab-${t.id}`}
              >
                <span className="relative">
                  <Icon className={`h-4 w-4 ${active ? 'stroke-[2.5]' : ''}`} />
                  {badgeFor(t.id) > 0 && (
                    <span className="absolute -top-1.5 -right-2.5 min-w-[16px] h-4 px-1 rounded-full bg-rose-600 text-white text-[9px] font-bold leading-4 text-center" data-testid="cp-approvals-count">
                      {badgeFor(t.id)}
                    </span>
                  )}
                </span>
                <span className="text-[9px] font-medium">{t.label}</span>
                {active && <div className="absolute top-0 w-8 h-0.5 bg-amber-600 rounded-b" />}
              </button>
            );
          })}
        </div>
      </nav>
    </div>
  );
}

// ----- APPROVALS -----
const FE_PENDING = ['pending_client_review', 'feedback_received'];
const additionAmount = (c) => ((c.qty || 0) * (c.price || 0)) || c.estimated_amount || c.actual_amount || 0;
const deductionAmount = (d) => d.amount || d.estimated_amount || d.actual_amount || 0;
// "Pre-approval" (Planning sent the item before raising a payment request) vs
// the older "payment requested" flow — each has its own approve/reject endpoint.
const isPreApprovalPending = (c) => c.client_approval_status === 'pending_client';
const isPaymentApprovalPending = (c) =>
  c.payment_requested && !c.client_approved && !c.client_rejected
  && !['client_approved', 'client_rejected'].includes(c.client_approval_status) && !((c.income_received || 0) >= (c.estimated_amount || 0));

// Everything currently waiting on the client, in the shape the Approvals tab renders.
function getPendingApprovals(data) {
  const fe = data?.final_estimate || {};
  const fePending = FE_PENDING.includes(fe.status);
  const sections = data?.addition_sections || [];
  const pendingSectionIds = new Set(sections.filter(s => s.client_approval_status === 'pending_client').map(s => s.section_id));
  const additions = (data?.additional_costs || []).filter(c => isPreApprovalPending(c) || isPaymentApprovalPending(c));
  // A section sent as a whole is decided as a whole (same as the full portal).
  const sectionGroups = sections
    .filter(s => pendingSectionIds.has(s.section_id))
    .map(s => ({ section: s, items: (data?.additional_costs || []).filter(c => c.section_id === s.section_id) }))
    .filter(g => g.items.length > 0);
  const looseAdditions = additions.filter(c => !pendingSectionIds.has(c.section_id));
  const deductions = (data?.deductions || []).filter(d => d.client_approval_status === 'pending_client');
  const additionCount = looseAdditions.length + sectionGroups.reduce((n, g) => n + g.items.length, 0);
  return {
    fePending,
    sectionGroups,
    looseAdditions,
    deductions,
    additionCount,
    additionTotal: looseAdditions.reduce((s, c) => s + additionAmount(c), 0)
      + sectionGroups.reduce((s, g) => s + g.items.reduce((t, c) => t + additionAmount(c), 0), 0),
    deductionTotal: deductions.reduce((s, d) => s + deductionAmount(d), 0),
    count: (fePending ? 1 : 0) + additionCount + deductions.length,
  };
}

function PendingApprovalsBanner({ pending, onOpen }) {
  if (!pending.count) return null;
  const parts = [];
  if (pending.fePending) parts.push('Final Estimate');
  if (pending.additionCount) parts.push(`${pending.additionCount} Additional Work`);
  if (pending.deductions.length) parts.push(`${pending.deductions.length} Deduction${pending.deductions.length === 1 ? '' : 's'}`);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="w-full text-left flex items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 md:px-4 md:py-3 hover:bg-amber-100 transition-colors"
      data-testid="cp-pending-banner"
    >
      <Clock className="h-5 w-5 text-amber-600 shrink-0" />
      <div className="flex-1 min-w-0">
        <p className="text-sm md:text-base font-semibold text-amber-900">{pending.count} item{pending.count === 1 ? '' : 's'} awaiting your approval</p>
        <p className="text-[11px] md:text-xs text-amber-700 truncate">{parts.join(' · ')}</p>
      </div>
      <span className="hidden sm:inline text-xs font-semibold text-amber-700 shrink-0">Review</span>
      <ChevronRight className="h-4 w-4 text-amber-600 shrink-0" />
    </button>
  );
}

function ApprovalsTab({ data, pending, projectId, onChanged }) {
  const [busy, setBusy] = useState(null); // key of the item being submitted
  const [rejecting, setRejecting] = useState(null); // { key, title, run(reason) }
  const [reason, setReason] = useState('');

  const act = async (key, fn, okMsg) => {
    setBusy(key);
    try {
      await fn();
      toast.success(okMsg);
      setRejecting(null);
      setReason('');
      await onChanged();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Action failed. Please try again.');
    } finally { setBusy(null); }
  };

  const approveAddition = (c) => isPreApprovalPending(c)
    ? axios.post(`${API}/additional-costs/${c.cost_id}/client-decision`, { decision: 'approve' })
    : axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/approve`);
  const rejectAddition = (c, r) => isPreApprovalPending(c)
    ? axios.post(`${API}/additional-costs/${c.cost_id}/client-decision`, { decision: 'reject', reason: r })
    : axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/reject`, { reason: r });

  const fe = data?.final_estimate || {};
  const scope = data?.scope_items || [];
  const feTotal = scope.reduce((s, it) => s + (Number(it.total ?? it.total_amount) || 0), 0);

  const askReject = (key, title, run) => { setReason(''); setRejecting({ key, title, run }); };

  const DecisionButtons = ({ k, onApprove, onReject, approveLabel = 'Approve', rejectLabel = 'Reject' }) => (
    <div className="grid grid-cols-2 gap-2 mt-3">
      <Button size="sm" variant="outline" className="h-9 border-rose-300 text-rose-700 hover:bg-rose-50" disabled={!!busy} onClick={onReject} data-testid={`cp-reject-${k}`}>
        <XCircle className="h-4 w-4 mr-1" /> {rejectLabel}
      </Button>
      <Button size="sm" className="h-9 bg-emerald-600 hover:bg-emerald-700 text-white" disabled={!!busy} onClick={onApprove} data-testid={`cp-approve-${k}`}>
        <CheckCircle2 className="h-4 w-4 mr-1" /> {busy === k ? 'Saving…' : approveLabel}
      </Button>
    </div>
  );

  return (
    <div className="space-y-4" data-testid="cp-approvals-tab">
      <h3 className="text-xs font-bold text-gray-700 px-1 uppercase">Approvals</h3>

      {pending.count === 0 && (
        <Card>
          <CardContent className="p-6 md:p-12 text-center">
            <CheckCircle2 className="h-8 w-8 md:h-10 md:w-10 text-emerald-500 mx-auto mb-2" />
            <p className="text-sm font-semibold text-gray-800">Nothing waiting for your approval</p>
            <p className="text-[11px] text-gray-500 mt-1">We'll show items here when our team sends something for you to approve.</p>
          </CardContent>
        </Card>
      )}

      {/* Final Estimate */}
      {pending.fePending && (
        <Card className="border-amber-300 lg:max-w-2xl" data-testid="cp-approval-fe">
          <CardContent className="p-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="text-[10px] uppercase tracking-wide text-gray-500">Final Estimate · Revision {fe.revision ?? 0}</p>
                <p className="text-lg font-bold text-gray-900">{fmt(feTotal)}</p>
                <p className="text-[11px] text-gray-500">{scope.length} item{scope.length === 1 ? '' : 's'}{fe.sent_to_client_at ? ` · Shared ${fmtDate(fe.sent_to_client_at)}` : ''}</p>
              </div>
              <Badge variant="outline" className={`text-[10px] shrink-0 ${fe.status === 'feedback_received' ? 'bg-rose-50 text-rose-700 border-rose-200' : 'bg-amber-50 text-amber-700 border-amber-200'}`}>
                {fe.status === 'feedback_received' ? 'Changes requested' : 'Awaiting you'}
              </Badge>
            </div>
            {fe.status === 'feedback_received' && fe.client_rejection_reason && (
              <p className="text-[11px] text-rose-700 bg-rose-50 rounded px-2 py-1.5 mt-2 italic">You asked: "{fe.client_rejection_reason}"</p>
            )}
            <p className="text-[11px] text-gray-500 mt-2">Check the line items in the Estimates tab before you decide.</p>
            <DecisionButtons
              k="fe"
              rejectLabel="Request changes"
              onApprove={() => act('fe', () => axios.post(`${API}/client-portal/final-estimate/${projectId}/approve`), 'Final Estimate approved — thank you!')}
              onReject={() => askReject('fe', 'Final Estimate', (r) => axios.post(`${API}/client-portal/final-estimate/${projectId}/reject`, { reason: r }))}
            />
          </CardContent>
        </Card>
      )}

      {/* Additional Work */}
      {pending.additionCount > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between px-1">
            <p className="text-[11px] font-semibold text-gray-600 uppercase">Additional Work</p>
            <p className="text-[11px] font-bold text-amber-700">{fmt(pending.additionTotal)}</p>
          </div>
          <div className="grid gap-2 lg:grid-cols-2 lg:gap-4 items-start">
          {pending.sectionGroups.map(({ section, items }) => {
            const k = `sec-${section.section_id}`;
            const total = items.reduce((s, c) => s + additionAmount(c), 0);
            return (
              <Card key={k} data-testid={`cp-approval-${k}`}>
                <CardContent className="p-3">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-gray-900 truncate">{section.title || 'Additional Work'}</p>
                    <p className="text-sm font-bold text-amber-700 shrink-0">{fmt(total)}</p>
                  </div>
                  <div className="mt-2 divide-y border rounded">
                    {items.map(c => (
                      <div key={c.cost_id} className="px-2 py-1.5 flex items-center justify-between gap-2 text-[11px]">
                        <span className="text-gray-700 min-w-0 truncate">{c.name || c.description || '—'}{c.qty ? ` · ${c.qty} ${c.unit || ''}` : ''}</span>
                        <span className="font-semibold text-gray-900 shrink-0">{fmt(additionAmount(c))}</span>
                      </div>
                    ))}
                  </div>
                  <DecisionButtons
                    k={k}
                    approveLabel="Approve all"
                    onApprove={() => act(k, () => axios.post(`${API}/projects/${projectId}/addition-sections/${section.section_id}/client-decision`, { decision: 'approve' }), 'Additional work approved')}
                    onReject={() => askReject(k, section.title || 'Additional Work', (r) => axios.post(`${API}/projects/${projectId}/addition-sections/${section.section_id}/client-decision`, { decision: 'reject', reason: r }))}
                  />
                </CardContent>
              </Card>
            );
          })}
          {pending.looseAdditions.map(c => {
            const k = `add-${c.cost_id}`;
            return (
              <Card key={k} data-testid={`cp-approval-${k}`}>
                <CardContent className="p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-gray-900">{c.name || c.description || '—'}</p>
                      {(c.qty || c.price) ? <p className="text-[11px] text-gray-500">{c.qty} {c.unit || ''}{c.price ? ` · @ ${fmt(c.price)}` : ''}</p> : null}
                      {c.remarks && <p className="text-[11px] text-gray-500 mt-0.5">{c.remarks}</p>}
                    </div>
                    <p className="text-sm font-bold text-amber-700 shrink-0">{fmt(additionAmount(c))}</p>
                  </div>
                  <DecisionButtons
                    k={k}
                    onApprove={() => act(k, () => approveAddition(c), 'Additional work approved')}
                    onReject={() => askReject(k, c.name || c.description || 'this item', (r) => rejectAddition(c, r))}
                  />
                </CardContent>
              </Card>
            );
          })}
          </div>
        </div>
      )}

      {/* Deductions */}
      {pending.deductions.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between px-1">
            <p className="text-[11px] font-semibold text-gray-600 uppercase">Deductions</p>
            <p className="text-[11px] font-bold text-emerald-700">− {fmt(pending.deductionTotal)}</p>
          </div>
          <div className="grid gap-2 lg:grid-cols-2 lg:gap-4 items-start">
          {pending.deductions.map(d => {
            const k = `ded-${d.deduction_id}`;
            return (
              <Card key={k} data-testid={`cp-approval-${k}`}>
                <CardContent className="p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-gray-900">{d.name || d.description || '—'}</p>
                      {d.remarks && <p className="text-[11px] text-gray-500 mt-0.5">{d.remarks}</p>}
                    </div>
                    <p className="text-sm font-bold text-emerald-700 shrink-0">− {fmt(deductionAmount(d))}</p>
                  </div>
                  <DecisionButtons
                    k={k}
                    onApprove={() => act(k, () => axios.post(`${API}/deductions/${d.deduction_id}/client-approve`), 'Deduction approved')}
                    onReject={() => askReject(k, d.name || d.description || 'this deduction', (r) => axios.post(`${API}/deductions/${d.deduction_id}/client-reject`, { reason: r }))}
                  />
                </CardContent>
              </Card>
            );
          })}
          </div>
        </div>
      )}

      <Dialog open={!!rejecting} onOpenChange={(o) => { if (!o && !busy) setRejecting(null); }}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>{rejecting?.key === 'fe' ? 'Request changes' : 'Reject'}</DialogTitle>
            <DialogDescription>
              Tell our team why you're not approving "{rejecting?.title}". They'll see your note and send it back after making changes.
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Your reason"
            rows={4}
            autoFocus
            data-testid="cp-reject-reason"
          />
          <DialogFooter className="gap-2">
            <Button variant="outline" disabled={!!busy} onClick={() => setRejecting(null)}>Cancel</Button>
            <Button
              className="bg-rose-600 hover:bg-rose-700 text-white"
              disabled={!!busy || !reason.trim()}
              onClick={() => act(rejecting.key, () => rejecting.run(reason.trim()), 'Sent back to our team')}
              data-testid="cp-reject-submit"
            >
              {busy ? 'Sending…' : 'Send'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ----- TABS -----
function EstimatesTab({ data, onOpenApprovals }) {
  const items = data?.scope_items || [];
  // Sub-total for the footer
  const subTotal = items.reduce((s, it) => s + (Number(it.total) || 0), 0);
  const fe = data?.final_estimate || {};
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 px-1">
        <h3 className="text-xs font-bold text-gray-700 uppercase">Final Estimates</h3>
        {fe.status === 'approved' && (
          <Badge variant="outline" className="text-[10px] bg-emerald-50 text-emerald-700 border-emerald-200" data-testid="cp-fe-approved">
            <CheckCircle2 className="h-3 w-3 mr-1" /> Approved{fe.client_approved_at ? ` ${fmtDate(fe.client_approved_at)}` : ''}
          </Badge>
        )}
      </div>
      {FE_PENDING.includes(fe.status) && (
        <button
          type="button"
          onClick={onOpenApprovals}
          className="w-full flex items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-left"
          data-testid="cp-fe-review"
        >
          <span className="text-xs font-semibold text-amber-900">{fe.status === 'feedback_received' ? 'Waiting for the revised estimate — you can still approve' : 'This estimate needs your approval'}</span>
          <span className="text-xs font-bold text-amber-700 shrink-0 flex items-center">Review <ChevronRight className="h-3.5 w-3.5" /></span>
        </button>
      )}
      {items.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">No estimate items yet</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            {/* Tablet / desktop: table */}
            <div className="hidden md:block overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500">
                  <tr>
                    <th className="px-4 py-3 text-left font-semibold w-12">#</th>
                    <th className="px-4 py-3 text-left font-semibold">Item</th>
                    <th className="px-4 py-3 text-right font-semibold">Qty</th>
                    <th className="px-4 py-3 text-right font-semibold">Rate</th>
                    <th className="px-4 py-3 text-right font-semibold">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {items.map((it, i) => (
                    <tr key={i} className="hover:bg-gray-50/60">
                      <td className="px-4 py-3 text-gray-400">{i + 1}</td>
                      <td className="px-4 py-3 font-medium text-gray-900">{it.name || it.item_name || it.description || '—'}</td>
                      <td className="px-4 py-3 text-right text-gray-600 whitespace-nowrap">{it.quantity} {it.unit}</td>
                      <td className="px-4 py-3 text-right text-gray-600 whitespace-nowrap">{(it.rate || it.unit_rate) ? fmt(it.rate || it.unit_rate) : '—'}</td>
                      <td className="px-4 py-3 text-right font-bold text-amber-700 whitespace-nowrap">{fmt(it.total ?? it.total_amount ?? 0)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="bg-amber-50">
                    <td colSpan={4} className="px-4 py-3 text-xs font-semibold text-gray-700 uppercase">Estimate Total</td>
                    <td className="px-4 py-3 text-right text-lg font-bold text-amber-800 whitespace-nowrap">{fmt(subTotal)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
            {/* Phone: list */}
            <div className="divide-y md:hidden">
              {items.map((it, i) => (
                <div key={i} className="px-3 py-2.5">
                  <p className="text-sm font-medium text-gray-900">{it.name || it.item_name || it.description || '—'}</p>
                  <div className="flex items-center justify-between mt-1 text-[11px] text-gray-500">
                    <span>{it.quantity} {it.unit}{(it.rate || it.unit_rate) ? ` · @ ${fmt(it.rate || it.unit_rate)}` : ''}</span>
                    <span className="font-bold text-amber-700">{fmt(it.total ?? it.total_amount ?? 0)}</span>
                  </div>
                </div>
              ))}
              <div className="px-3 py-2.5 bg-amber-50 flex items-center justify-between">
                <span className="text-xs font-semibold text-gray-700 uppercase">Estimate Total</span>
                <span className="text-base font-bold text-amber-800">{fmt(subTotal)}</span>
              </div>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function PreConstructionTab({ data }) {
  const items = data?.pre_construction || [];
  const completed = items.filter(it => it.status === 'completed').length;
  return (
    <div className="space-y-2" data-testid="pre-construction-tab">
      <div className="flex items-center justify-between px-1">
        <h3 className="text-xs font-bold text-gray-700 uppercase">Pre-Construction</h3>
        <span className="text-[11px] text-gray-500">{completed} of {items.length} done</span>
      </div>
      {items.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">Pre-construction tracking will appear here once your CRE starts updates.</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="divide-y">
              {items.map(it => {
                const Icon = it.status === 'completed' ? CheckCircle2 : (it.status === 'scheduled' ? CalendarClock : Clock);
                const accent = it.status === 'completed' ? 'text-emerald-600' : (it.status === 'scheduled' ? 'text-blue-600' : 'text-gray-400');
                const badgeCls = it.status === 'completed' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : (it.status === 'scheduled' ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-gray-50 text-gray-600 border-gray-200');
                return (
                  <div key={it.key} className="px-3 py-3 flex items-start gap-3" data-testid={`pre-construction-item-${it.key}`}>
                    <Icon className={`h-5 w-5 flex-shrink-0 mt-0.5 ${accent}`} />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <p className="text-sm font-medium text-gray-900">{it.label}</p>
                        <Badge variant="outline" className={`text-[10px] ${badgeCls}`}>{it.status === 'completed' ? 'Completed' : (it.status === 'scheduled' ? 'Scheduled' : 'Pending')}</Badge>
                      </div>
                      {it.scheduled_at && it.status === 'scheduled' && (
                        <p className="text-[11px] text-gray-500 mt-0.5">Scheduled for {fmtDate(it.scheduled_at)}</p>
                      )}
                      {it.completed_at && it.status === 'completed' && (
                        <p className="text-[11px] text-gray-500 mt-0.5">Completed on {fmtDate(it.completed_at)}</p>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function StagesTab({ data }) {
  const stages = data?.stages || [];
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-bold text-gray-700 px-1 uppercase">Construction Stages</h3>
      {stages.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">No stage updates yet</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="divide-y">
              {stages.map((s, i) => (
                <div key={i} className="px-3 py-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-sm font-medium">{s.name || s.stage_name || `Stage ${i + 1}`}</p>
                    <Badge variant="outline" className={`text-[9px] ${s.status === 'completed' ? 'bg-green-50 text-green-700 border-green-200' : 'bg-blue-50 text-blue-700 border-blue-200'}`}>{s.status || 'pending'}</Badge>
                  </div>
                  {s.completed_at && <p className="text-[10px] text-gray-500 mt-0.5">Completed {fmtDate(s.completed_at)}</p>}
                  {s.description && <p className="text-[11px] text-gray-600 mt-1">{s.description}</p>}
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function ScheduleTab({ data }) {
  const stages = data?.payment_stages || [];
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-bold text-gray-700 px-1 uppercase">Payment Schedule</h3>
      {stages.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">No payment schedule</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            {/* Tablet / desktop: table */}
            <div className="hidden md:block overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500">
                  <tr>
                    <th className="px-4 py-3 text-left font-semibold">Stage</th>
                    <th className="px-4 py-3 text-left font-semibold">Due</th>
                    <th className="px-4 py-3 text-right font-semibold">Amount</th>
                    <th className="px-4 py-3 text-right font-semibold">Received</th>
                    <th className="px-4 py-3 text-center font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {stages.map((s, i) => {
                    const recv = s.amount_received || 0;
                    const paid = recv >= (s.amount || 0) && (s.amount || 0) > 0;
                    return (
                      <tr key={i} className="hover:bg-gray-50/60">
                        <td className="px-4 py-3 font-medium text-gray-900">{i + 1}. {s.stage_name || s.name || s.stage}</td>
                        <td className="px-4 py-3 text-gray-600 whitespace-nowrap">{s.due_date ? fmtDate(s.due_date) : '—'}</td>
                        <td className="px-4 py-3 text-right font-semibold text-gray-900 whitespace-nowrap">{fmt(s.amount)}</td>
                        <td className="px-4 py-3 text-right font-semibold text-green-700 whitespace-nowrap">{fmt(recv)}</td>
                        <td className="px-4 py-3 text-center">
                          <Badge variant="outline" className={`text-[10px] ${paid ? 'bg-green-50 text-green-700 border-green-200' : 'bg-amber-50 text-amber-700 border-amber-200'}`}>
                            {paid ? 'Paid' : 'Pending'}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {/* Phone: list */}
            <div className="divide-y md:hidden">
              {stages.map((s, i) => {
                const recv = s.amount_received || 0;
                const paid = recv >= (s.amount || 0) && (s.amount || 0) > 0;
                return (
                  <div key={i} className="px-3 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm font-medium">{i + 1}. {s.stage_name || s.name || s.stage}</p>
                      <Badge variant="outline" className={`text-[9px] ${paid ? 'bg-green-50 text-green-700 border-green-200' : 'bg-amber-50 text-amber-700 border-amber-200'}`}>
                        {paid ? 'Paid' : 'Pending'}
                      </Badge>
                    </div>
                    <div className="grid grid-cols-2 gap-2 mt-1.5 text-[11px]">
                      <div><p className="text-gray-500">Amount</p><p className="font-bold text-gray-900">{fmt(s.amount)}</p></div>
                      <div><p className="text-gray-500">Received</p><p className="font-bold text-green-700">{fmt(recv)}</p></div>
                    </div>
                    {s.due_date && <p className="text-[10px] text-gray-500 mt-1">Due {fmtDate(s.due_date)}</p>}
                  </div>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function IncomeTab({ data }) {
  const entries = data?.income_entries || [];
  const total = data?.total_income || 0;
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-bold text-gray-700 px-1 uppercase">Payment Summary</h3>
      <Card className="border-green-200 bg-green-50/40">
        <CardContent className="p-3 flex items-center justify-between">
          <div>
            <p className="text-[10px] text-green-700 uppercase">Total Received</p>
            <p className="text-xl font-bold text-green-800">{fmt(total)}</p>
          </div>
          <IndianRupee className="h-7 w-7 text-green-500" />
        </CardContent>
      </Card>
      {entries.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">No payments received yet</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            {/* Tablet / desktop: table */}
            <div className="hidden md:block overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-xs uppercase text-gray-500">
                  <tr>
                    <th className="px-4 py-3 text-left font-semibold">Date</th>
                    <th className="px-4 py-3 text-left font-semibold">Description</th>
                    <th className="px-4 py-3 text-left font-semibold">Mode</th>
                    <th className="px-4 py-3 text-right font-semibold">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {entries.map((e, i) => (
                    <tr key={i} className="hover:bg-gray-50/60">
                      <td className="px-4 py-3 font-medium text-gray-900 whitespace-nowrap">{fmtDate(e.payment_date)}</td>
                      <td className="px-4 py-3 text-gray-600">{e.description || '—'}</td>
                      <td className="px-4 py-3 text-gray-600 capitalize">{e.payment_mode ? e.payment_mode.replace('_', ' ') : '—'}</td>
                      <td className="px-4 py-3 text-right font-bold text-green-700 whitespace-nowrap">{fmt(e.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {/* Phone: list */}
            <div className="divide-y md:hidden">
              {entries.map((e, i) => (
                <div key={i} className="px-3 py-2.5 flex items-center justify-between gap-2" data-testid={`cp-income-${i}`}>
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-gray-900">{fmtDate(e.payment_date)}</p>
                    {e.description && <p className="text-[11px] text-gray-500 truncate">{e.description}</p>}
                    {e.payment_mode && <Badge variant="outline" className="text-[9px] mt-0.5 capitalize">{e.payment_mode.replace('_', ' ')}</Badge>}
                  </div>
                  <p className="font-bold text-green-700 text-sm shrink-0">{fmt(e.amount)}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function DocumentsTab({ data }) {
  const docs = data?.documents || [];
  return (
    <div className="space-y-2">
      <h3 className="text-xs font-bold text-gray-700 px-1 uppercase">Documents</h3>
      {docs.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-xs text-gray-400">No documents shared yet</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="divide-y md:divide-y-0 md:grid md:grid-cols-2 xl:grid-cols-3 md:gap-px md:bg-gray-100">
              {docs.map((d, i) => {
                const url = d.url || (d.file_id ? `${API}/files/${d.file_id}/download` : null);
                return (
                  <a
                    key={i}
                    href={url || '#'}
                    target="_blank"
                    rel="noreferrer"
                    className="px-3 py-2.5 md:px-4 md:py-3.5 flex items-center gap-3 bg-white hover:bg-gray-50 transition-colors"
                    data-testid={`cp-doc-${i}`}
                  >
                    <div className="w-9 h-9 rounded-lg bg-amber-100 flex items-center justify-center shrink-0">
                      <FileText className="h-4 w-4 text-amber-700" />
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium text-gray-900 truncate">{d.title || d.name || d.filename}</p>
                      <p className="text-[10px] text-gray-500">{d.created_at ? fmtDate(d.created_at) : ''}</p>
                    </div>
                    <Download className="h-4 w-4 text-gray-400" />
                  </a>
                );
              })}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
