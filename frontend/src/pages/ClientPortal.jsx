import { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { clientSignInUrl } from '@/lib/clientSignIn';
import { AppMark } from '@/components/BrandMark';
import { useBranding } from '@/hooks/useBranding';
import {
  Building2,
  LogOut,
  Home,
  IndianRupee,
  Image,
  FileText,
  Clock,
  Printer,
  ChevronLeft,
  CheckCircle2,
  Circle,
  ArrowRight,
  Wallet,
  TrendingUp,
  Package,
  MapPin,
  Calendar,
  CalendarCheck,
  User,
  Receipt,
  Layers,
  TrendingDown,
  AlertCircle,
  XCircle,
  AlertTriangle,
  MessageSquare,
  LayoutDashboard,
  FileCheck,
  PlusCircle,
  MinusCircle,
  ListChecks,
  X
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { toast } from 'sonner';
import MobileBottomNav from '../components/MobileBottomNav';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from '../components/ui/dialog';
import { Textarea } from '../components/ui/textarea';
import { Label } from '../components/ui/label';
const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

// Construction stage definitions
const CONSTRUCTION_STAGES = [
  { id: 'drawing', label: 'Drawing', order: 1 },
  { id: 'foundation', label: 'Foundation', order: 2 },
  { id: 'basement', label: 'Basement', order: 3 },
  { id: 'superstructure', label: 'Superstructure', order: 4 },
  { id: 'brick_work', label: 'Brick Work', order: 5 },
  { id: 'plastering', label: 'Plastering', order: 6 },
  { id: 'flooring', label: 'Flooring', order: 7 },
  { id: 'finishing', label: 'Finishing', order: 8 }
];

// Derive the high-level Phase the project is in based on the planning
// `current_stage` value. Mirrors the reverse mapping used by Planning's Phase
// dropdown in ProjectDetail.jsx — keep these two in lock-step so the badge
// the client sees always matches the option Planning picked.
const PHASE_STYLES = {
  pre_construction: { label: 'Pre-Construction', cls: 'bg-blue-100 text-blue-700 border-blue-200' },
  substructure:     { label: 'Substructure',     cls: 'bg-amber-100 text-amber-700 border-amber-200' },
  superstructure:   { label: 'Superstructure',   cls: 'bg-violet-100 text-violet-700 border-violet-200' },
  finishing:        { label: 'Finishing',        cls: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
};
function getProjectPhase(project) {
  const id = (project?.current_stage || project?.construction_stage || 'yet_to_start');
  if (id === 'yet_to_start') return 'pre_construction';
  if (['foundation', 'plinth'].includes(id)) return 'substructure';
  if (['ground_floor', 'first_floor', 'slab', 'superstructure', 'brick_work', 'basement'].includes(id)) return 'superstructure';
  if (['plastering', 'flooring', 'painting', 'handover', 'completed', 'finishing'].includes(id)) return 'finishing';
  return 'pre_construction';
}

// Is this Additional Work row waiting for the client? An item the client already
// approved is not asked again when Planning later requests its payment (the
// company side does not ask again either).
function isAwaitingClient(c) {
  const amount = c.estimated_amount || c.actual_amount || 0;
  if (amount > 0 && (c.income_received || 0) >= amount) return false; // paid
  if (c.client_approval_status === 'pending_client') return true;
  return !!c.payment_requested && !c.client_approved && !c.client_rejected
    && !['client_approved', 'client_rejected'].includes(c.client_approval_status);
}

export default function ClientPortal() {
  const { projectId } = useParams();
  const navigate = useNavigate();
  const branding = useBranding();
  const appName = branding.app_name;
  const printRef = useRef();
  const [user, setUser] = useState(null);
  const [projects, setProjects] = useState([]);
  const [selectedProject, setSelectedProject] = useState(null);
  const [projectData, setProjectData] = useState(null);
  // Aug 6 2026 — Client bottom nav (Overview/Income/Payments/Additional/More)
  // now drives this same page's tabs via ?tab=, same URL-sync pattern used
  // for the Sr Site Engineer dashboard's bottom nav.
  const [searchParams, setSearchParams] = useSearchParams();
  const [activeTab, setActiveTabState] = useState(searchParams.get('tab') || 'overview');
  const setActiveTab = (tab) => {
    setActiveTabState(tab);
    setSearchParams(tab === 'overview' ? {} : { tab }, { replace: true });
  };
  useEffect(() => {
    const urlTab = searchParams.get('tab') || 'overview';
    if (urlTab !== activeTab) setActiveTabState(urlTab);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);
  const [loading, setLoading] = useState(true);
  // Decision dialog state — proper modal instead of window.prompt
  // `kind` distinguishes the entity ('addition' is default for back-compat; 'deduction' for deductions).
  const [decisionDialog, setDecisionDialog] = useState({ open: false, mode: null, kind: 'addition', costId: null, name: '', text: '', submitting: false });
  // Pending Dues drill-down modal — opens when client clicks the "Pending Dues"
  // section on the top financial strip. Lists every payment stage whose
  // expected_payment_date is in the past and still carries a balance.
  const [pendingDuesDialog, setPendingDuesDialog] = useState({ open: false });

  useEffect(() => {
    fetchUserAndProjects();
  }, []);

  useEffect(() => {
    if (projectId && user) {
      fetchProjectData(projectId);
    }
  }, [projectId, user]);

  // Coming back to this browser tab picks up what the company changed meanwhile.
  useEffect(() => {
    if (!projectId || !user) return undefined;
    const refresh = () => {
      if (document.visibilityState !== 'visible') return;
      axios.get(`${API}/client-portal/project/${projectId}`)
        .then((res) => { setProjectData(res.data); setSelectedProject(res.data.project); })
        .catch(() => { /* keep showing what is already loaded */ });
    };
    document.addEventListener('visibilitychange', refresh);
    return () => document.removeEventListener('visibilitychange', refresh);
  }, [projectId, user]);

  const fetchUserAndProjects = async () => {
    try {
      const userRes = await axios.get(`${API}/auth/me`);
      setUser(userRes.data);

      // Get all projects for this client
      const projRes = await axios.get(`${API}/client-portal/my-projects`);
      const all = projRes.data || [];
      setProjects(all);

      // If we have a projectId in URL, select it
      if (projectId) {
        const proj = all.find(p => p.project_id === projectId);
        if (proj) {
          setSelectedProject(proj);
        }
      } else if (all.length === 1) {
        // Single-project clients (the common case) skip the "My Projects"
        // list and land straight on their project dashboard. The dashboard
        // IS the main view in the client portal.
        // Feb 19 2026 — Bug fix: we used to `return;` here which skipped the
        // `setLoading(false)` below, leaving the page stuck on the spinner
        // forever until the user hit Ctrl+Shift+R. The second useEffect
        // `fetchProjectData` triggers immediately after the URL change so
        // it's safe to clear loading right away.
        navigate(`/client-portal/${all[0].project_id}`, { replace: true });
      }
      setLoading(false);
    } catch (error) {
      console.error('Failed to fetch data:', error);
      setLoading(false);
    }
  };

  const fetchProjectData = async (pid) => {
    try {
      const res = await axios.get(`${API}/client-portal/project/${pid}`);
      setProjectData(res.data);
      setSelectedProject(res.data.project);
    } catch (error) {
      console.error('Failed to fetch project data:', error);
      toast.error('Failed to load project details');
    } finally {
      // Defensive — clear any lingering loading state regardless of outcome.
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await axios.post(`${API}/auth/logout`);
      window.location.href = clientSignInUrl();
    } catch (error) {
      console.error('Logout failed');
    }
  };

  const handlePrintPDF = () => {
    window.print();
  };

  const selectProject = (proj) => {
    setSelectedProject(proj);
    navigate(`/client-portal/${proj.project_id}`);
    fetchProjectData(proj.project_id);
  };

  // Approve / reject Additional Work line items
  const handleClientApproveAddition = async (costId) => {
    try {
      const res = await axios.post(`${API}/client-portal/additional-costs/${costId}/approve`);
      toast.success(res.data?.message || 'Approved');
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to approve');
    }
  };
  const handleClientRejectAddition = async (costId) => {
    const reason = window.prompt('Please share a brief reason for rejecting this work:', '');
    if (reason === null) return;
    try {
      const res = await axios.post(`${API}/client-portal/additional-costs/${costId}/reject`, { reason });
      toast.success(res.data?.message || 'Rejection recorded');
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to reject');
    }
  };

  // Pre-payment client approval (the new "Send to Client" flow). Decision made
  // BEFORE Planning hits Req Payment. Reason mandatory on reject.
  const handlePreApproveAddition = async (costId) => {
    try {
      await axios.post(`${API}/additional-costs/${costId}/client-decision`, { decision: 'approve' });
      toast.success('Approved — Planning can now request payment');
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to approve');
    }
  };
  const handlePreRejectAddition = (cost) => {
    setDecisionDialog({ open: true, mode: 'reject', costId: cost.cost_id, name: cost.name || cost.description || 'this item', text: '', submitting: false });
  };
  // Client asks Planning for a review/clarification before approving.
  // Opens a proper styled dialog instead of native window.prompt.
  const handleClientRequestReview = (cost) => {
    setDecisionDialog({ open: true, mode: 'review', costId: cost.cost_id, name: cost.name || cost.description || 'this item', text: '', submitting: false });
  };

  const submitDecisionDialog = async () => {
    const { mode, kind, costId, text } = decisionDialog;
    const value = (text || '').trim();
    if (!value) {
      toast.error(mode === 'reject' ? 'Reason is required to reject' : 'Please share a short note so Planning knows what to clarify');
      return;
    }
    setDecisionDialog(d => ({ ...d, submitting: true }));
    try {
      if (kind === 'deduction') {
        // Deductions only support reject from the client portal (approve is one-click).
        await axios.post(`${API}/deductions/${costId}/client-reject`, { reason: value });
        toast.success('Rejection recorded');
      } else if (mode === 'reject') {
        await axios.post(`${API}/additional-costs/${costId}/client-decision`, { decision: 'reject', reason: value });
        toast.success('Rejection recorded');
      } else {
        await axios.post(`${API}/client-portal/additional-costs/${costId}/request-review`, { note: value });
        toast.success('Review request sent to Planning');
      }
      setDecisionDialog({ open: false, mode: null, kind: 'addition', costId: null, name: '', text: '', submitting: false });
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || (mode === 'reject' ? 'Failed to reject' : 'Failed to send review request'));
      setDecisionDialog(d => ({ ...d, submitting: false }));
    }
  };

  // ── Deduction Approve / Reject (client portal) ──────────────────────
  // Approve: one-click POST to backend client-approve endpoint.
  // Reject:  opens the styled decision dialog (kind='deduction') so the
  // client must enter a reason, mirroring the Additional Work flow.
  const handleClientApproveDeduction = async (ded) => {
    try {
      await axios.post(`${API}/deductions/${ded.deduction_id}/client-approve`);
      toast.success('Deduction approved');
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to approve');
    }
  };
  const handleClientRejectDeduction = (ded) => {
    setDecisionDialog({
      open: true,
      mode: 'reject',
      kind: 'deduction',
      costId: ded.deduction_id,
      name: ded.description || ded.name || 'this deduction',
      text: '',
      submitting: false,
    });
  };
  // Section batch decision (one click approves every addition inside).
  const handleSectionDecision = async (sectionId, decision) => {
    let reason = null;
    if (decision === 'reject') {
      reason = window.prompt('Please share a brief reason for rejecting the entire section:', '');
      if (reason === null) return;
      if (!reason.trim()) { toast.error('Reason is required to reject'); return; }
    }
    try {
      await axios.post(`${API}/projects/${projectId}/addition-sections/${sectionId}/client-decision`, { decision, reason });
      toast.success(decision === 'approve' ? 'Section approved' : 'Section rejected');
      if (projectId) fetchProjectData(projectId);
    } catch (e) {
      toast.error(e.response?.data?.detail || `Failed to ${decision}`);
    }
  };

  // Section-batch decision for INDIVIDUAL rows in a section (Feb 2026).
  // The Client portal historically had per-row Approve / Reject / Review
  // buttons. After this change the section header drives the batch — this
  // helper loops the pending rows and applies the chosen action to each.
  // Reject + Review prompt for a single reason that's applied to all rows.
  const handleSectionRowBatch = async (rows, decision) => {
    const pending = rows.filter(isAwaitingClient);
    if (pending.length === 0) { toast.info('No rows awaiting your decision.'); return; }
    let reason = null;
    if (decision === 'reject' || decision === 'review') {
      reason = window.prompt(
        decision === 'reject'
          ? `Reject all ${pending.length} row(s) in this section.\n\nReason (will be shown to Planning):`
          : `Request a review for all ${pending.length} row(s) in this section.\n\nNote (visible to Planning):`,
        ''
      );
      if (reason === null) return;
      if (!reason.trim()) { toast.error('Reason is required'); return; }
    }
    let failed = 0;
    for (const c of pending) {
      const preIsPending = c.client_approval_status === 'pending_client';
      try {
        if (decision === 'approve') {
          if (preIsPending) await axios.post(`${API}/additional-costs/${c.cost_id}/client-decision`, { decision: 'approve' });
          else await axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/approve`);
        } else if (decision === 'reject') {
          if (preIsPending) await axios.post(`${API}/additional-costs/${c.cost_id}/client-decision`, { decision: 'reject', reason: reason.trim() });
          else await axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/reject`, { reason: reason.trim() });
        } else if (decision === 'review') {
          await axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/request-review`, { note: reason.trim() });
        }
      } catch { failed += 1; }
    }
    if (failed) toast.error(`${failed}/${pending.length} row(s) failed`);
    else toast.success(`${decision === 'approve' ? 'Approved' : decision === 'reject' ? 'Rejected' : 'Review requested for'} ${pending.length} row(s)`);
    if (projectId) fetchProjectData(projectId);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen bg-gray-50">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary mx-auto mb-4"></div>
          <p className="text-gray-600">Loading your projects...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="flex items-center justify-center min-h-screen bg-gray-50">
        <Card className="p-8 text-center">
          <p className="text-gray-600 mb-4">Please login to access your project portal</p>
          <Button onClick={() => navigate(clientSignInUrl())}>Go to Login</Button>
        </Card>
      </div>
    );
  }

  // Project list view if no project selected
  if (!projectId || !projectData) {
    return (
      <div className="min-h-screen bg-gray-50">
        <nav className="bg-white border-b border-gray-200 px-4 py-3 sm:px-6 sm:py-4 print:hidden">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 sm:gap-3">
              <AppMark branding={branding} className="h-9 w-9 shrink-0" />
              <div>
                <h1 className="text-base sm:text-xl font-bold text-gray-900">{appName}</h1>
                <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-primary-strong">Client Portal</p>
              </div>
            </div>
            
            <div className="flex items-center gap-2 sm:gap-4">
              <div className="text-right hidden sm:block">
                <p className="text-sm font-semibold text-gray-900">{user.name}</p>
                <p className="text-xs text-gray-500">Client</p>
              </div>
              <Button variant="ghost" size="icon" onClick={handleLogout} className="h-8 w-8 sm:h-10 sm:w-10">
                <LogOut className="h-4 w-4 sm:h-5 sm:w-5" />
              </Button>
            </div>
          </div>
        </nav>

        <div className="max-w-4xl mx-auto px-6 py-8">
          <h2 className="text-2xl font-bold mb-6">My Projects</h2>

          {projects.length === 0 ? (
            <Card className="p-8 text-center">
              <Home className="h-12 w-12 mx-auto text-gray-300 mb-4" />
              <p className="text-gray-500">No projects linked to your account yet.</p>
              <p className="text-sm text-gray-400 mt-2">Contact your project manager to get access.</p>
            </Card>
          ) : (
            <div className="space-y-4">
              {projects.map((proj) => (
                <Card 
                  key={proj.project_id} 
                  className="cursor-pointer hover:shadow-lg transition-shadow"
                  onClick={() => selectProject(proj)}
                  data-testid={`project-card-${proj.project_id}`}
                >
                  <CardContent className="p-6">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-lg font-bold">{proj.name}</h3>
                        <p className="text-sm text-gray-500">{proj.location}</p>
                        <Badge className="mt-2" variant={proj.status === 'active' ? 'default' : 'secondary'}>
                          {proj.construction_stage || proj.status}
                        </Badge>
                      </div>
                      <div className="text-right">
                        <p className="text-sm text-gray-500">Project Value</p>
                        {proj.value_confirmed
                          ? <p className="text-xl font-bold text-violet-700">₹{((proj.total_value || 0) / 100000).toFixed(2)}L</p>
                          : <p className="text-sm font-medium text-gray-500">Estimate not approved yet</p>}
                        <ArrowRight className="h-5 w-5 text-gray-400 ml-auto mt-2" />
                      </div>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  const project = projectData.project;
  const paymentStages = projectData.payment_stages || [];
  const scopeItems = projectData.scope_items || [];
  const additionalCosts = projectData.additional_costs || [];
  const deductions = projectData.deductions || [];
  const awaitingCount = {
    final_estimate: projectData.final_estimate?.status === 'pending_client_review' ? 1 : 0,
    additional: additionalCosts.filter(isAwaitingClient).length,
    deductions: deductions.filter(d => d.client_approval_status === 'pending_client').length,
  };
  const photos = projectData.photos || [];
  const documents = projectData.documents || [];

  // Calculate totals
  const totalScheduled = paymentStages.reduce((sum, s) => sum + (s.amount || 0), 0);
  const totalReceived = paymentStages.reduce((sum, s) => sum + (s.amount_received || 0), 0);
  const balance = totalScheduled - totalReceived;
  const progressPercent = totalScheduled > 0 ? Math.min(100, Math.round((totalReceived / totalScheduled) * 100)) : 0;
  // Only approved work counts, as in the cards at the top.
  const approvedAdditions = additionalCosts.filter(c => c.client_approval_status === 'client_approved' || c.client_approved === true);
  const totalAdditional = approvedAdditions.reduce((sum, c) => sum + (c.estimated_amount || 0), 0);
  const totalAdditionalReceived = approvedAdditions.reduce((sum, c) => sum + (c.income_received || 0), 0);
  const totalDeductions = deductions.filter(d => d.client_approval_status === 'client_approved').reduce((sum, d) => sum + (d.amount || 0), 0);

  // Pending payment dues — stages with remaining balance > 0 (i.e. not fully paid)
  const pendingDueStages = paymentStages.filter(s => ((s.amount || 0) - (s.amount_received || 0)) > 0);
  const pendingDueCount = pendingDueStages.length;
  // Nearest upcoming due date among pending stages
  const nearestDueDate = pendingDueStages
    .filter(s => s.due_date)
    .map(s => new Date(s.due_date))
    .filter(d => !isNaN(d.getTime()))
    .sort((a, b) => a.getTime() - b.getTime())[0];

  // Get current construction stage
  const currentStageIndex = CONSTRUCTION_STAGES.findIndex(s => s.id === project.construction_stage);

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Print styles */}
      <style>{`
        @media print {
          body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
          .print\\:hidden { display: none !important; }
          .print\\:block { display: block !important; }
          .print\\:break-inside-avoid { break-inside: avoid; }
        }
      `}</style>

      {/* Navigation - hidden in print */}
      <nav className="bg-white border-b border-gray-200 px-4 py-3 sm:px-6 sm:py-4 print:hidden">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 sm:gap-3">
            {projects.length > 1 && (
              <Button variant="ghost" size="icon" onClick={() => navigate('/client-portal')} className="h-8 w-8 sm:h-10 sm:w-10">
                <ChevronLeft className="h-4 w-4 sm:h-5 sm:w-5" />
              </Button>
            )}
            <AppMark branding={branding} className="h-9 w-9 shrink-0" />
            <div>
              <h1 className="text-base sm:text-xl font-bold text-gray-900">{appName}</h1>
              <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-primary-strong hidden sm:block">Client Portal</p>
            </div>
          </div>
          
          <div className="flex items-center gap-2 sm:gap-4">
            <Button 
              variant="outline" 
              className="gap-1 sm:gap-2 text-xs sm:text-sm h-8 sm:h-10 px-2 sm:px-4"
              onClick={handlePrintPDF}
              data-testid="print-pdf-btn"
            >
              <Printer className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
              <span className="hidden sm:inline">Share as</span> PDF
            </Button>
            <div className="text-right hidden sm:block">
              <p className="text-sm font-semibold text-gray-900">{user.name}</p>
              <p className="text-xs text-gray-500">Client</p>
            </div>
            <Button variant="ghost" size="icon" onClick={handleLogout} className="h-8 w-8 sm:h-10 sm:w-10">
              <LogOut className="h-4 w-4 sm:h-5 sm:w-5" />
            </Button>
          </div>
        </div>
      </nav>

      {/* Print Header - only visible in print */}
      <div className="hidden print:block p-6 border-b">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold">{appName}</h1>
            <p className="text-gray-500">Project Report</p>
          </div>
          <div className="text-right">
            <p className="text-sm text-gray-500">Generated: {new Date().toLocaleDateString('en-IN')}</p>
          </div>
        </div>
      </div>

      <div className="max-w-[1400px] mx-auto px-4 py-4 sm:px-6 sm:py-8" ref={printRef}>
        {/* Project Header */}
        <div className="mb-6 sm:mb-8 print:break-inside-avoid">
          <h2 data-testid="client-portal-title" className="text-xl sm:text-3xl font-bold text-gray-900">{project.name}</h2>
          <div className="flex items-center gap-2 sm:gap-4 mt-2 flex-wrap">
            <span className="text-gray-600">{project.location}</span>
            {/* Status badge now mirrors the Planning Phase — so when Planning
                changes the project Phase to e.g. Pre-Construction, the client
                immediately sees the same label here. Falls back to project.status
                only if no current_stage / construction_stage is set yet. */}
            {(() => {
              const phaseKey = getProjectPhase(project);
              const phase = PHASE_STYLES[phaseKey];
              return (
                <Badge
                  className={`font-semibold border ${phase.cls}`}
                  data-testid="client-portal-phase-badge"
                >
                  {phase.label}
                </Badge>
              );
            })()}
            {project.construction_stage && (
              <Badge className="bg-amber-50 text-amber-700">
                Stage: {CONSTRUCTION_STAGES.find(s => s.id === project.construction_stage)?.label || project.construction_stage}
              </Badge>
            )}
          </div>
        </div>

        {/* Top-level Cheque Bounce Alert — visible across all tabs so the
            client never misses a returned-cheque notification. Sourced from
            db.cheques (Cheque Management module) — these are the real bounce
            records, not just db.income status flags. */}
        {(() => {
          const bouncedCheques = projectData?.bounced_cheques || [];
          if (bouncedCheques.length === 0) return null;
          const bouncedTotal = bouncedCheques.reduce((s, c) => s + (c.amount || 0), 0);
          return (
            <button
              type="button"
              onClick={() => setActiveTab('income')}
              className="w-full mb-6 group rounded-xl border border-red-300 bg-gradient-to-r from-red-50 to-red-100/50 px-4 py-3 sm:px-5 sm:py-4 flex items-center gap-3 sm:gap-4 hover:shadow-md transition-all text-left"
              data-testid="cp-global-bounce-alert"
            >
              <div className="w-10 h-10 sm:w-11 sm:h-11 rounded-lg bg-red-200 flex items-center justify-center shrink-0 animate-pulse">
                <AlertTriangle className="h-5 w-5 sm:h-6 sm:w-6 text-red-700" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm sm:text-base font-bold text-red-900">
                  {bouncedCheques.length} Cheque{bouncedCheques.length > 1 ? 's' : ''} Bounced — Action Required
                </p>
                <p className="text-xs sm:text-sm text-red-700 mt-0.5">
                  Total bounced: ₹{bouncedTotal.toLocaleString('en-IN', { maximumFractionDigits: 0 })}. Please arrange an alternate payment.
                </p>
              </div>
              <div className="shrink-0 text-red-700 font-medium text-xs sm:text-sm flex items-center gap-1 group-hover:translate-x-0.5 transition-transform">
                View details
                <ArrowRight className="h-4 w-4" />
              </div>
            </button>
          );
        })()}

        <PortalSummary summary={projectData.summary || {}} onOpen={setActiveTab} />

        {/* Summary Cards removed per client request — keep the top financial
            strip (Total Project Value / Total Income / Receivable / Pending Dues)
            and drop the duplicated 4 gradient tiles below it. */}

        {/* Construction Stage Progress */}
        {project.construction_stage && (
          <Card className="mb-8 print:break-inside-avoid">
            <CardHeader>
              <CardTitle className="text-lg">Construction Progress</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="flex items-center justify-between overflow-x-auto pb-4">
                {CONSTRUCTION_STAGES.map((stage, index) => {
                  const isCompleted = index < currentStageIndex;
                  const isCurrent = index === currentStageIndex;
                  return (
                    <div key={stage.id} className="flex items-center">
                      <div className="flex flex-col items-center min-w-[80px]">
                        <div className={`
                          w-10 h-10 rounded-full flex items-center justify-center
                          ${isCompleted ? 'bg-green-500 text-white' : 
                            isCurrent ? 'bg-primary text-white' : 
                            'bg-gray-200 text-gray-500'}
                        `}>
                          {isCompleted ? (
                            <CheckCircle2 className="h-5 w-5" />
                          ) : (
                            <span className="text-sm font-bold">{index + 1}</span>
                          )}
                        </div>
                        <span className={`text-xs mt-2 text-center ${isCurrent ? 'font-bold text-amber-600' : 'text-gray-500'}`}>
                          {stage.label}
                        </span>
                      </div>
                      {index < CONSTRUCTION_STAGES.length - 1 && (
                        <div className={`w-8 h-1 mx-1 ${isCompleted ? 'bg-green-500' : 'bg-gray-200'}`} />
                      )}
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>
        )}

        {/* Tabs */}
        <Card className="print:shadow-none print:border-0">
          <Tabs value={activeTab} onValueChange={setActiveTab}>
            {/* Aug 6 2026 — Below `lg` the bottom nav (Overview/Income/
                Payments/Additional/More) now drives these same tabs via
                ?tab=, so this top strip is desktop-only. */}
            <CardHeader className="hidden lg:block border-b print:hidden bg-gradient-to-r from-gray-50 via-white to-gray-50 py-3 sm:py-4 px-3 sm:px-4">
              <div className="overflow-x-auto -mx-3 sm:-mx-4 px-3 sm:px-4 scrollbar-thin">
                <TabsList className="w-max flex flex-nowrap justify-start pt-1">
                  {[
                    { v: 'overview',       label: 'Overview',         Icon: LayoutDashboard, show: true,                                tid: 'cp-tab-overview' },
                    { v: 'final_estimate', label: 'Final Estimate',   Icon: FileCheck,       show: !!projectData?.final_estimate,       tid: 'cp-tab-final-estimate' },
                    { v: 'payments',       label: 'Payment Schedule', Icon: Calendar,        show: true,                                tid: 'cp-tab-payments' },
                    { v: 'additional',     label: 'Additional Work',  Icon: PlusCircle,      show: true,                                tid: 'cp-tab-additional' },
                    { v: 'deductions',     label: 'Deductions',       Icon: MinusCircle,     show: true,                                tid: 'cp-tab-deductions' },
                    { v: 'income',         label: 'Income Status',    Icon: Receipt,         show: true,                                tid: 'cp-tab-income' },
                    { v: 'scope',          label: 'Scope of Work',    Icon: ListChecks,      show: true,                                tid: 'cp-tab-scope' },
                    { v: 'photos',         label: 'Photos',           Icon: Image,           show: true,                                tid: 'cp-tab-photos' },
                    { v: 'documents',      label: 'Documents',        Icon: FileText,        show: true,                                tid: 'cp-tab-documents' },
                  ].filter(t => t.show).map(({ v, label, Icon, tid }) => (
                    <TabsTrigger
                      key={v}
                      value={v}
                      data-testid={tid}
                      className="relative gap-1.5 rounded-md border-transparent bg-transparent px-2.5 lg:px-3 text-[11px] lg:text-xs text-gray-600 whitespace-nowrap transition-all hover:border-violet-100 hover:bg-violet-50 hover:text-violet-700 data-[state=active]:border-violet-700 data-[state=active]:bg-violet-600 data-[state=active]:text-white data-[state=active]:shadow-md"
                    >
                      <Icon className="h-3.5 w-3.5 shrink-0" />
                      <span>{label}</span>
                      {awaitingCount[v] > 0 && (
                        <span className="absolute -top-1 -right-1 h-2.5 w-2.5 rounded-full bg-amber-500 ring-2 ring-white animate-pulse" />
                      )}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </div>
            </CardHeader>

            {/* Overview Tab */}
            <TabsContent value="overview" className="p-4 sm:p-6 print:break-inside-avoid">
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 sm:gap-6">
                {/* Project Details Card */}
                <div className="rounded-2xl border bg-white p-5 sm:p-6 shadow-sm">
                  <div className="flex items-center gap-3 mb-5 pb-4 border-b border-blue-100">
                    <div className="w-10 h-10 rounded-xl bg-blue-100 flex items-center justify-center">
                      <Building2 className="h-5 w-5 text-blue-600" />
                    </div>
                    <div>
                      <h3 className="text-base sm:text-lg font-bold text-gray-900">Project Details</h3>
                      <p className="text-xs text-gray-500">Site & timeline information</p>
                    </div>
                  </div>
                  <dl className="space-y-2">
                    {[
                      { label: 'Project Name', value: project.name || '—', Icon: Home, accent: { bg: 'bg-blue-100', text: 'text-blue-600' } },
                      { label: 'Client',       value: project.client_name || '—', Icon: User, accent: { bg: 'bg-indigo-100', text: 'text-indigo-600' } },
                      { label: 'Location',     value: project.location || '—', Icon: MapPin, accent: { bg: 'bg-rose-100', text: 'text-rose-600' } },
                      project.start_date && {
                        label: 'Start Date',
                        value: new Date(project.start_date).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }),
                        Icon: Calendar,
                        accent: { bg: 'bg-emerald-100', text: 'text-emerald-600' },
                      },
                      project.expected_completion && {
                        label: 'Expected Completion',
                        value: new Date(project.expected_completion).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }),
                        Icon: CalendarCheck,
                        accent: { bg: 'bg-amber-100', text: 'text-amber-600' },
                      },
                    ].filter(Boolean).map(({ label, value, Icon, accent }) => (
                      <div
                        key={label}
                        className="flex items-center gap-3 p-2.5 rounded-lg hover:bg-gray-50/80 transition-colors"
                      >
                        <div className={`w-9 h-9 rounded-lg ${accent.bg} flex items-center justify-center shrink-0`}>
                          <Icon className={`h-4 w-4 ${accent.text}`} />
                        </div>
                        <div className="flex-1 min-w-0">
                          <dt className="text-[10px] uppercase tracking-wide text-gray-500 font-semibold">{label}</dt>
                          <dd className="text-sm font-semibold text-gray-900 truncate mt-0.5">{value}</dd>
                        </div>
                      </div>
                    ))}
                    <div className="flex items-center gap-3 p-2.5 mt-2 rounded-lg bg-violet-50 border border-violet-100">
                      <div className="w-9 h-9 rounded-lg bg-violet-100 flex items-center justify-center shrink-0">
                        <AlertCircle className="h-4 w-4 text-violet-600" />
                      </div>
                      <div className="flex-1 flex items-center justify-between gap-2 min-w-0">
                        <dt className="text-[10px] uppercase tracking-wide text-gray-500 font-semibold">Status</dt>
                        <dd>
                          {(() => {
                            const phaseKey = getProjectPhase(project);
                            const phase = PHASE_STYLES[phaseKey];
                            return (
                              <Badge
                                className={`font-semibold px-2.5 py-1 border ${phase.cls}`}
                                data-testid="client-details-phase-badge"
                              >
                                {phase.label}
                              </Badge>
                            );
                          })()}
                        </dd>
                      </div>
                    </div>
                  </dl>
                </div>

                {/* Financial Summary Card */}
                <div className="rounded-2xl border bg-white p-5 sm:p-6 shadow-sm">
                  <div className="flex items-center gap-3 mb-5 pb-4 border-b border-emerald-100">
                    <div className="w-10 h-10 rounded-xl bg-emerald-100 flex items-center justify-center">
                      <IndianRupee className="h-5 w-5 text-emerald-600" />
                    </div>
                    <div>
                      <h3 className="text-base sm:text-lg font-bold text-gray-900">Financial Summary</h3>
                      <p className="text-xs text-gray-500">Payments at a glance</p>
                    </div>
                  </div>

                  {/* 4-tile mini KPI grid removed per client request — the
                      Total Project Value / Payment Scheduled / Received / Balance
                      Due numbers already live in the top financial strip above. */}

                  {/* Progress bar */}
                  <div className="rounded-xl bg-white border border-gray-200 px-3 py-3 mb-3">
                    <div className="flex items-center justify-between mb-2">
                      <p className="text-xs font-medium text-gray-700">Payment Progress</p>
                      <p className="text-sm font-bold text-gray-900">{progressPercent}%</p>
                    </div>
                    <div className="w-full h-2 rounded-full bg-gray-100 overflow-hidden">
                      <div
                        className="h-full bg-primary transition-all duration-500"
                        style={{ width: `${progressPercent}%` }}
                      />
                    </div>
                  </div>

                  {/* Pending Dues — click to open the overdue list dialog. */}
                  {(() => {
                    const todayIso = new Date().toISOString().slice(0, 10);
                    const overdueStages = (paymentStages || []).filter(st => {
                      const bal = (st.amount || 0) - (st.amount_received || 0);
                      if (bal <= 0.5) return false;
                      const d = st.expected_payment_date || st.due_date;
                      return d && d < todayIso;
                    });
                    const overdueAmt = overdueStages.reduce(
                      (s, st) => s + ((st.amount || 0) - (st.amount_received || 0)),
                      0
                    );
                    const overdueCount = overdueStages.length;
                    return (
                      <button
                        type="button"
                        onClick={() => setPendingDuesDialog({ open: true })}
                        className="w-full text-left flex items-center justify-between rounded-xl bg-white border border-red-200 hover:border-red-400 hover:shadow-md transition-all px-3 py-3 mb-3 group"
                        data-testid="financial-summary-pending-dues"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <div className="w-8 h-8 rounded-lg bg-red-100 flex items-center justify-center shrink-0">
                            <Clock className="h-4 w-4 text-red-600" />
                          </div>
                          <div className="min-w-0">
                            <p className="text-xs text-gray-500 flex items-center gap-1">
                              Pending Dues
                              <span className="text-red-500 group-hover:translate-x-0.5 transition-transform">→</span>
                            </p>
                            <p className="text-sm font-bold text-red-700 truncate">
                              ₹{(overdueAmt || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
                              {overdueCount > 0 && (
                                <span className="ml-1 text-[11px] font-normal text-gray-500">
                                  · {overdueCount} overdue
                                </span>
                              )}
                            </p>
                          </div>
                        </div>
                        <Badge className={`shrink-0 font-semibold ${overdueCount > 0 ? 'bg-red-100 text-red-700 border-red-200' : 'bg-emerald-100 text-emerald-700 border-emerald-200'}`}>
                          {overdueCount > 0 ? `${overdueCount}` : 'All clear'}
                        </Badge>
                      </button>
                    );
                  })()}

                  {/* Milestones summary */}
                  <div className="flex items-center justify-between rounded-xl bg-white border border-gray-200 px-3 py-3">
                    <div className="flex items-center gap-2">
                      <div className="w-8 h-8 rounded-lg bg-purple-100 flex items-center justify-center">
                        <Layers className="h-4 w-4 text-purple-600" />
                      </div>
                      <div>
                        <p className="text-xs text-gray-500">Payment Milestones</p>
                        <p className="text-sm font-bold text-gray-900">{paymentStages.length} stages</p>
                      </div>
                    </div>
                    <Badge className="bg-purple-100 text-purple-700 border-purple-200 font-semibold">{paymentStages.length}</Badge>
                  </div>
                </div>
              </div>
              <PreConstructionCard items={projectData.pre_construction || []} />
            </TabsContent>

            {/* Final Estimate Tab — visible only AFTER GM approval */}
            {projectData?.final_estimate && (
              <TabsContent value="final_estimate" className="p-4 sm:p-6 print:break-inside-avoid" data-testid="cp-final-estimate-tab">
                <ClientFinalEstimateView
                  data={projectData}
                  onAction={async () => { await fetchProjectData(projectId); setActiveTab('final_estimate'); }}
                  projectId={projectId}
                />
              </TabsContent>
            )}

            {/* Payment Schedule Tab */}
            <TabsContent value="payments" className="p-0 print:break-inside-avoid">
              <div className="hidden print:block p-4 border-b">
                <h3 className="text-lg font-bold">Payment Schedule</h3>
              </div>
              {/* Aug 6 2026 — A 7-column table with long stage names (e.g.
                  "Advance payment for Super Structure - Ground Floor- Brick
                  work and Slab casting") was unusable on mobile: the Stage
                  cell wrapped to 4-5 lines while Amount/Received/Balance sat
                  scrolled off-screen with no visible affordance to reach
                  them. Stacked cards below `sm`; the original table stays
                  for `sm` and up (and print). */}
              {paymentStages.length === 0 ? (
                <p className="sm:hidden px-6 py-8 text-center text-gray-500 text-sm">Payment schedule not yet defined</p>
              ) : (
              <div className="sm:hidden divide-y divide-gray-200" data-testid="cp-payments-cards">
                {paymentStages.map((stage, idx) => {
                  const stageBalance = (stage.amount || 0) - (stage.amount_received || 0);
                  const isPaid = (stage.amount || 0) > 0 && stageBalance <= 0;
                  const isPartial = (stage.amount_received || 0) > 0 && stageBalance > 0;
                  return (
                    <div key={stage.stage_id} className={`p-3 ${isPaid ? 'bg-green-50/60' : ''}`}>
                      <div className="flex items-start justify-between gap-2 mb-1.5">
                        <div className="min-w-0">
                          <p className="text-[10px] text-gray-400 font-medium">#{idx + 1}</p>
                          <p className="font-medium text-sm leading-snug">{stage.stage_name}</p>
                          {stage.due_date && (
                            <p className="text-xs text-gray-500 mt-0.5">Due: {new Date(stage.due_date).toLocaleDateString('en-IN')}</p>
                          )}
                        </div>
                        {isPaid ? (
                          <span className="shrink-0 px-2 py-1 rounded-full text-[10px] font-medium bg-green-100 text-green-700">Paid</span>
                        ) : isPartial ? (
                          <span className="shrink-0 px-2 py-1 rounded-full text-[10px] font-medium bg-yellow-100 text-yellow-700">Partial</span>
                        ) : (
                          <span className="shrink-0 px-2 py-1 rounded-full text-[10px] font-medium bg-gray-100 text-gray-700">Pending</span>
                        )}
                      </div>
                      <div className="grid grid-cols-4 gap-1.5 text-center mt-2">
                        <div className="bg-gray-50 rounded p-1.5">
                          <p className="text-[9px] text-gray-400 uppercase">%</p>
                          <p className="text-xs font-semibold">{stage.percentage || 0}%</p>
                        </div>
                        <div className="bg-gray-50 rounded p-1.5">
                          <p className="text-[9px] text-gray-400 uppercase">Amount</p>
                          <p className="text-xs font-semibold">₹{(stage.amount || 0).toLocaleString('en-IN')}</p>
                        </div>
                        <div className="bg-green-50 rounded p-1.5">
                          <p className="text-[9px] text-gray-400 uppercase">Received</p>
                          <p className="text-xs font-semibold text-green-700">₹{(stage.amount_received || 0).toLocaleString('en-IN')}</p>
                        </div>
                        <div className={`rounded p-1.5 ${stageBalance > 0 ? 'bg-orange-50' : 'bg-green-50'}`}>
                          <p className="text-[9px] text-gray-400 uppercase">Balance</p>
                          <p className={`text-xs font-semibold ${stageBalance > 0 ? 'text-orange-600' : 'text-green-600'}`}>₹{stageBalance.toLocaleString('en-IN')}</p>
                        </div>
                      </div>
                    </div>
                  );
                })}
                <div className="p-3 bg-amber-50">
                  <div className="flex items-center justify-between text-xs font-bold mb-1">
                    <span>Total Amount</span><span>₹{totalScheduled.toLocaleString('en-IN')}</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-bold text-green-600 mb-1">
                    <span>Total Received</span><span>₹{totalReceived.toLocaleString('en-IN')}</span>
                  </div>
                  <div className="flex items-center justify-between text-xs font-bold text-orange-600">
                    <span>Balance</span><span>₹{balance.toLocaleString('en-IN')}</span>
                  </div>
                </div>
              </div>
              )}
              <div className="hidden sm:block overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-gray-50 border-b border-gray-200">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">S.No</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Stage</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">%</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Amount</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Received</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Balance</th>
                      <th className="px-4 py-3 text-center text-xs font-semibold text-gray-600 uppercase">Status</th>
                    </tr>
                  </thead>
                  <tbody className="bg-white divide-y divide-gray-200">
                    {paymentStages.length === 0 ? (
                      <tr>
                        <td colSpan="7" className="px-6 py-8 text-center text-gray-500">
                          Payment schedule not yet defined
                        </td>
                      </tr>
                    ) : (
                      paymentStages.map((stage, idx) => {
                        const stageBalance = (stage.amount || 0) - (stage.amount_received || 0);
                        // Same fix as ProjectDetail.jsx — 0-amount placeholder
                        // rows should not be flagged "Collected". They appear
                        // as Pending until a real amount is configured.
                        const isPaid = (stage.amount || 0) > 0 && stageBalance <= 0;
                        const isPartial = (stage.amount_received || 0) > 0 && stageBalance > 0;

                        return (
                          <tr key={stage.stage_id} className={`hover:bg-gray-50 ${isPaid ? 'bg-green-50' : ''}`}>
                            <td className="px-4 py-3 text-sm">{idx + 1}</td>
                            <td className="px-4 py-3">
                              <p className="font-medium">{stage.stage_name}</p>
                              {stage.due_date && (
                                <p className="text-xs text-gray-500">Due: {new Date(stage.due_date).toLocaleDateString('en-IN')}</p>
                              )}
                            </td>
                            <td className="px-4 py-3 text-right">{stage.percentage || 0}%</td>
                            <td className="px-4 py-3 text-right font-semibold">₹{(stage.amount || 0).toLocaleString('en-IN')}</td>
                            <td className="px-4 py-3 text-right text-green-600 font-semibold">₹{(stage.amount_received || 0).toLocaleString('en-IN')}</td>
                            <td className="px-4 py-3 text-right">
                              <span className={stageBalance > 0 ? 'text-orange-600 font-semibold' : 'text-green-600 font-semibold'}>
                                ₹{stageBalance.toLocaleString('en-IN')}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-center">
                              {isPaid ? (
                                <span className="px-2 py-1 rounded-full text-xs font-medium bg-green-100 text-green-700">Paid</span>
                              ) : isPartial ? (
                                <span className="px-2 py-1 rounded-full text-xs font-medium bg-yellow-100 text-yellow-700">Partial</span>
                              ) : (
                                <span className="px-2 py-1 rounded-full text-xs font-medium bg-gray-100 text-gray-700">Pending</span>
                              )}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                  {paymentStages.length > 0 && (
                    <tfoot className="bg-amber-50 border-t-2">
                      <tr>
                        <td colSpan="3" className="px-4 py-3 text-right font-bold">Totals:</td>
                        <td className="px-4 py-3 text-right font-bold">₹{totalScheduled.toLocaleString('en-IN')}</td>
                        <td className="px-4 py-3 text-right font-bold text-green-600">₹{totalReceived.toLocaleString('en-IN')}</td>
                        <td className="px-4 py-3 text-right font-bold text-orange-600">₹{balance.toLocaleString('en-IN')}</td>
                        <td></td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </TabsContent>

            {/* Additional Work Tab */}
            <TabsContent value="additional" className="p-0 print:break-inside-avoid">
              <div className="hidden print:block p-4 border-b">
                <h3 className="text-lg font-bold">Additional Work</h3>
              </div>
              {(() => {
                // Group additions by section (matches the Planning view layout).
                const sections = projectData.addition_sections || [];
                const ungrouped = additionalCosts.filter(c => !c.section_id);
                const pendingAll = additionalCosts.filter(isAwaitingClient);
                const handleApproveAll = async () => {
                  if (!pendingAll.length) return;
                  if (!window.confirm(`Approve all ${pendingAll.length} pending additions worth ₹${pendingAll.reduce((s,c)=>s+(c.estimated_amount||0),0).toLocaleString('en-IN')}?`)) return;
                  let failed = 0;
                  for (const c of pendingAll) {
                    const pre = c.client_approval_status === 'pending_client';
                    try {
                      if (pre) await axios.post(`${API}/additional-costs/${c.cost_id}/client-decision`, { decision: 'approve' });
                      else await axios.post(`${API}/client-portal/additional-costs/${c.cost_id}/approve`);
                    } catch { failed += 1; }
                  }
                  // Section-level approvals too
                  for (const s of sections.filter(x => x.client_approval_status === 'pending_client')) {
                    try { await axios.post(`${API}/projects/${projectId}/addition-sections/${s.section_id}/client-decision`, { decision: 'approve' }); } catch { failed += 1; }
                  }
                  if (failed) toast.error(`${failed} item(s) could not be approved. Please try again.`);
                  else toast.success('Approved all pending');
                  fetchProjectData(projectId);
                };

                // Render helper for a table of additions (shared by ungrouped + each section).
                const renderRows = (rows, startSerial = 1) => rows.map((cost, i) => {
                  const idx = startSerial + i - 1;
                  const amt = cost.estimated_amount || cost.actual_amount || 0;
                  const rcv = cost.income_received || 0;
                  const bal = amt - rcv;
                  const qty = cost.qty || 1;
                  const unit = cost.unit || '';
                  const unitRate = cost.price != null ? cost.price : (qty > 0 ? amt / qty : 0);
                  const isPaid = bal <= 0 && amt > 0;
                  const isPartial = rcv > 0 && bal > 0;
                  const requested = cost.payment_requested;
                  const clientApproved = cost.client_approved;
                  const clientRejected = cost.client_rejected;
                  const creApproved = cost.cre_approved;
                  const preStatus = cost.client_approval_status;
                  const reviewRequested = cost.client_review_requested;
                  const preIsPending = preStatus === 'pending_client';
                  const preIsApproved = preStatus === 'client_approved';
                  const preIsRejected = preStatus === 'client_rejected';
                  let statusBadge;
                  if (isPaid) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-green-100 text-green-700">Paid</span>;
                  else if (isPartial) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-yellow-100 text-yellow-700">Partial Received</span>;
                  else if (clientRejected || preIsRejected) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-rose-100 text-rose-700">Rejected</span>;
                  else if (reviewRequested) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-sky-100 text-sky-700" title={cost.client_review_note || ''}>Review Requested</span>;
                  else if (creApproved) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-blue-100 text-blue-700">Approved · Pending Payment</span>;
                  else if (clientApproved || preIsApproved) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700">You Approved</span>;
                  else if (requested) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-amber-100 text-amber-700">Awaiting Your Approval</span>;
                  else if (preIsPending) statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-violet-100 text-violet-700">Awaiting Your Approval</span>;
                  else statusBadge = <span className="px-2 py-1 rounded-full text-xs font-medium bg-gray-100 text-gray-700">Pending</span>;
                  const showActions = isAwaitingClient(cost);
                  return (
                    <tr key={cost.cost_id} data-testid={`addn-row-${cost.cost_id}`}>
                      <td className="px-3 py-3 text-sm text-gray-700 align-top">{idx + 1}</td>
                      <td className="px-3 py-3 align-top">
                        <p className="text-sm text-gray-900 font-medium break-words">{cost.name || cost.description}</p>
                      </td>
                      <td className="px-3 py-3 text-right text-sm text-gray-700 align-top whitespace-nowrap">{qty}</td>
                      <td className="px-3 py-3 text-sm text-gray-600 align-top whitespace-nowrap">{unit || '—'}</td>
                      <td className="px-3 py-3 text-right text-sm text-gray-700 align-top whitespace-nowrap">₹{unitRate.toLocaleString('en-IN', { maximumFractionDigits: 2 })}</td>
                      <td className="px-3 py-3 text-right text-sm font-semibold text-gray-900 align-top whitespace-nowrap">₹{amt.toLocaleString('en-IN')}</td>
                      <td className="px-3 py-3 text-sm text-gray-600 align-top truncate max-w-[160px]" title={cost.remarks || ''}>{cost.remarks || '—'}</td>
                      <td className="px-3 py-3 text-center align-top whitespace-nowrap">{statusBadge}</td>
                      <td className="px-3 py-3 text-center align-top print:hidden whitespace-nowrap">
                        {/* Per-row Approve / Reject / Review buttons removed (Feb 2026).
                            Client now uses the SECTION header Approve / Reject / Review
                            buttons that act on every pending row in the section at once.
                            The status badge above keeps each row's state visible. */}
                        {showActions
                          ? <span className="text-[11px] px-2 py-1 rounded-full bg-violet-50 text-violet-700 font-medium">Awaiting</span>
                          : <span className="text-xs text-gray-400">—</span>}
                      </td>
                    </tr>
                  );
                });

                const headerRow = (
                  <thead className="bg-gray-50 border-b border-gray-200">
                    <tr>
                      <th className="px-3 py-3 text-left text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">S.No</th>
                      <th className="px-3 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Work Description</th>
                      <th className="px-3 py-3 text-right text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Qty</th>
                      <th className="px-3 py-3 text-left text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Unit</th>
                      <th className="px-3 py-3 text-right text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Unit Rate</th>
                      <th className="px-3 py-3 text-right text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Total</th>
                      <th className="px-3 py-3 text-left text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Remarks</th>
                      <th className="px-3 py-3 text-center text-xs font-semibold text-gray-600 uppercase whitespace-nowrap">Status</th>
                      <th className="px-3 py-3 text-center text-xs font-semibold text-gray-600 uppercase print:hidden whitespace-nowrap">Action</th>
                    </tr>
                  </thead>
                );

                return (
                  <>
                    {/* Master "Approve All Pending" — appears when there's anything to act on */}
                    {pendingAll.length > 0 && (
                      <div className="mx-4 mt-3 mb-2 p-3 rounded-lg bg-emerald-50 border border-emerald-200 flex items-center justify-between gap-3 flex-wrap print:hidden" data-testid="client-approve-all-banner">
                        <div className="text-sm text-emerald-800">
                          <span className="font-bold">{pendingAll.length}</span> addition{pendingAll.length === 1 ? '' : 's'} awaiting your approval &middot; <span className="font-bold">₹{pendingAll.reduce((s,c)=>s+(c.estimated_amount||0),0).toLocaleString('en-IN')}</span>
                        </div>
                        <Button size="sm" className="bg-primary hover:bg-primary-hover h-8" onClick={handleApproveAll} data-testid="client-approve-all-btn">
                          <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Approve All Pending
                        </Button>
                      </div>
                    )}

                    {/* Section blocks — each has its own header, attachments, table, and Approve Section button */}
                    {sections.map((s, sIdx) => {
                      const items = additionalCosts.filter(c => c.section_id === s.section_id);
                      if (items.length === 0) return null;
                      const subtotal = items.reduce((sum, c) => sum + (c.estimated_amount || 0), 0);
                      const recvSubtotal = items.reduce((sum, c) => sum + (c.income_received || 0), 0);
                      return (
                        <div key={s.section_id} className="mx-4 mt-4 rounded-xl border-2 border-violet-100 bg-violet-50/30 overflow-hidden" data-testid={`client-section-${s.section_id}`}>
                          <div className="flex items-center justify-between gap-3 flex-wrap p-3 bg-violet-50">
                            <div className="min-w-0 flex-1">
                              <p className="text-sm font-bold text-violet-700">{s.title}</p>
                              <p className="text-[11px] text-gray-600 mt-0.5">
                                {items.length} addition{items.length === 1 ? '' : 's'} &middot; ₹{subtotal.toLocaleString('en-IN')}
                              </p>
                              {(s.attachments || []).length > 0 && (
                                <div className="flex items-center gap-1.5 mt-1.5 flex-wrap">
                                  {s.attachments.map(att => (
                                    <a key={att.file_id} href={`${API}/files/${att.file_id}/download`} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-white border border-violet-200 text-[10px] text-violet-700">
                                      {att.filename}
                                    </a>
                                  ))}
                                </div>
                              )}
                            </div>
                            {(() => {
                              // Show Approve / Reject / Review section buttons whenever
                              // there's anything pending — either the section itself is
                              // pending OR any individual row is awaiting client decision.
                              // Paid rows (received >= estimated) are NEVER pending.
                              const sectionPending = s.client_approval_status === 'pending_client';
                              const pendingRows = items.filter(isAwaitingClient);
                              const anyPending = sectionPending || pendingRows.length > 0;
                              // Auto-hide buttons if section balance is zero (all paid)
                              const sectionBalance = subtotal - recvSubtotal;
                              if (sectionBalance <= 0 && subtotal > 0) {
                                return <span className="text-[11px] px-2 py-1 rounded-full bg-emerald-100 text-emerald-700 font-semibold">Section Paid</span>;
                              }
                              if (!anyPending) {
                                return s.client_approval_status === 'client_approved' ? (
                                  <span className="text-[11px] px-2 py-1 rounded-full bg-emerald-100 text-emerald-700 font-semibold">Section Approved</span>
                                ) : null;
                              }
                              const onApprove = () => sectionPending ? handleSectionDecision(s.section_id, 'approve') : handleSectionRowBatch(items, 'approve');
                              const onReject  = () => sectionPending ? handleSectionDecision(s.section_id, 'reject')  : handleSectionRowBatch(items, 'reject');
                              const onReview  = () => handleSectionRowBatch(items, 'review');
                              return (
                                <div className="flex items-center gap-2 print:hidden">
                                  <Button size="sm" className="bg-primary hover:bg-primary-hover h-8" onClick={onApprove} data-testid={`client-section-approve-${s.section_id}`}>
                                    <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Approve
                                  </Button>
                                  <Button size="sm" variant="outline" className="h-8 border-rose-300 text-rose-700 hover:bg-rose-50" onClick={onReject} data-testid={`client-section-reject-${s.section_id}`}>
                                    <X className="h-3.5 w-3.5 mr-1" /> Reject
                                  </Button>
                                  <Button size="sm" variant="outline" className="h-8 border-sky-300 text-sky-700 hover:bg-sky-50" onClick={onReview} data-testid={`client-section-review-${s.section_id}`}>
                                    <MessageSquare className="h-3.5 w-3.5 mr-1" /> Review
                                  </Button>
                                </div>
                              );
                            })()}
                          </div>
                          <div className="overflow-x-auto">
                            <table className="w-full">
                              {headerRow}
                              <tbody className="bg-white divide-y divide-gray-200">
                                {renderRows(items, 1)}
                                <tr className="bg-gray-50/50">
                                  <td colSpan="5" className="px-3 py-2 text-right text-xs font-bold text-gray-600">Section Total</td>
                                  <td className="px-3 py-2 text-right text-sm font-bold text-gray-800">₹{subtotal.toLocaleString('en-IN')}</td>
                                  <td colSpan="3" className="px-3 py-2 text-right text-[11px] text-gray-600">
                                    <span className="text-emerald-700">Received ₹{recvSubtotal.toLocaleString('en-IN')}</span>
                                    <span className="mx-1 text-gray-300">·</span>
                                    <span className="text-orange-600">Balance ₹{(subtotal-recvSubtotal).toLocaleString('en-IN')}</span>
                                  </td>
                                </tr>
                              </tbody>
                            </table>
                          </div>
                        </div>
                      );
                    })}

                    {/* Ungrouped (legacy) additions table */}
                    <div className="overflow-x-auto mt-4">
                      <table className="w-full">
                        {headerRow}
                        <tbody className="bg-white divide-y divide-gray-200">
                          {ungrouped.length === 0 ? (
                            <tr>
                              <td colSpan="9" className="px-6 py-8 text-center text-gray-500">{sections.length > 0 ? 'No ungrouped additions.' : 'No additional work recorded'}</td>
                            </tr>
                          ) : renderRows(ungrouped, 1)}
                        </tbody>
                        {additionalCosts.length > 0 && (
                          <tfoot className="bg-amber-50">
                            <tr>
                              <td colSpan="5" className="px-3 py-3 text-right text-sm font-bold text-gray-700">Approved total:</td>
                              <td className="px-3 py-3 text-right text-sm font-bold text-gray-900">₹{totalAdditional.toLocaleString('en-IN')}</td>
                              <td colSpan="3" className="px-3 py-3 text-right text-[11px] text-gray-600">
                                <span className="text-emerald-600">Received ₹{totalAdditionalReceived.toLocaleString('en-IN')}</span>
                                <span className="mx-1 text-gray-300">·</span>
                                <span className="text-orange-600">Balance ₹{(totalAdditional - totalAdditionalReceived).toLocaleString('en-IN')}</span>
                              </td>
                            </tr>
                          </tfoot>
                        )}
                      </table>
                    </div>
                  </>
                );
              })()}
            </TabsContent>

            {/* Deductions Tab */}
            <TabsContent value="deductions" className="p-0 print:break-inside-avoid">
              <div className="hidden print:block p-4 border-b">
                <h3 className="text-lg font-bold">Deductions</h3>
              </div>
              {(() => {
                // Group deductions by `deduction_sections` (mirrors Additional
                // Work tab). Section title = "Round Title" the user sees on
                // Planning. Rows without a `section_id` (legacy) bucket into
                // an "Ungrouped" block so nothing disappears.
                const ded_sections = projectData?.deduction_sections || [];
                const ungroupedDeds = deductions.filter(d => !d.section_id);

                const dedRowStatus = (ded) => {
                  const isPending = ded.client_approval_status === 'pending_client';
                  const isApproved = ded.client_approval_status === 'client_approved';
                  const isRejected = ded.client_approval_status === 'client_rejected';
                  return { isPending, isApproved, isRejected };
                };

                const renderDedRows = (rows, startSerial = 1) => rows.map((ded, i) => {
                  const idx = startSerial + i - 1;
                  const { isPending, isApproved, isRejected } = dedRowStatus(ded);
                  return (
                    <tr key={ded.deduction_id} className="hover:bg-gray-50" data-testid={`client-ded-row-${ded.deduction_id}`}>
                      <td className="px-4 py-3 text-sm">{idx + 1}</td>
                      <td className="px-4 py-3 font-medium">{ded.description || ded.name || 'Deduction'}</td>
                      <td className="px-4 py-3 text-sm text-gray-600">{ded.remarks || '-'}</td>
                      <td className="px-4 py-3 text-right font-semibold text-rose-600">- ₹{(ded.amount || 0).toLocaleString('en-IN')}</td>
                      <td className="px-4 py-3 text-center print:hidden">
                        <div className="flex items-center justify-center gap-2 flex-wrap">
                          {isPending && (
                            <>
                              <Button size="sm" className="bg-primary hover:bg-primary-hover text-white h-8 px-3" onClick={() => handleClientApproveDeduction(ded)} data-testid={`client-ded-approve-${ded.deduction_id}`}>
                                <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Approve
                              </Button>
                              <Button size="sm" variant="outline" className="border-rose-300 text-rose-700 hover:bg-rose-50 h-8 px-3" onClick={() => handleClientRejectDeduction(ded)} data-testid={`client-ded-reject-${ded.deduction_id}`}>
                                <XCircle className="h-3.5 w-3.5 mr-1" /> Reject
                              </Button>
                            </>
                          )}
                          {isApproved && (
                            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold bg-emerald-100 text-emerald-700">
                              <CheckCircle2 className="h-3 w-3 mr-1" /> Approved
                            </span>
                          )}
                          {isRejected && (
                            <span className="inline-flex items-center px-2.5 py-1 rounded-full text-[11px] font-semibold bg-rose-100 text-rose-700" title={ded.client_rejection_reason || ''}>
                              <XCircle className="h-3 w-3 mr-1" /> Rejected
                            </span>
                          )}
                          {!isPending && !isApproved && !isRejected && (
                            <span className="text-[11px] text-gray-400 italic">Awaiting GM approval</span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                });

                const headerRow = (
                  <thead className="bg-gray-50 border-b border-gray-200">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">S.No</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Description</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Remarks</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Amount</th>
                      <th className="px-4 py-3 text-center text-xs font-semibold text-gray-600 uppercase print:hidden">Status</th>
                    </tr>
                  </thead>
                );

                if (deductions.length === 0) {
                  return (
                    <div className="overflow-x-auto">
                      <table className="w-full">
                        {headerRow}
                        <tbody className="bg-white divide-y divide-gray-200">
                          <tr>
                            <td colSpan="5" className="px-6 py-8 text-center text-gray-500">No deductions applied</td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  );
                }

                return (
                  <div data-testid="client-deductions-grouped">
                    {/* Section blocks — each has its own header + table + subtotal */}
                    {ded_sections.map((s, sIdx) => {
                      const items = deductions.filter(d => d.section_id === s.section_id);
                      if (items.length === 0) return null;
                      const subtotal = items.reduce((sum, d) => sum + (d.amount || 0), 0);
                      return (
                        <div key={s.section_id} className="mx-4 mt-4 rounded-xl border-2 border-rose-100 bg-rose-50/30 overflow-hidden" data-testid={`client-ded-section-${s.section_id}`}>
                          <div className="flex items-center justify-between gap-3 flex-wrap p-3 bg-rose-50">
                            <div>
                              <p className="text-xs font-semibold text-rose-700 uppercase tracking-wider">Round Title #{sIdx + 1}</p>
                              <h4 className="text-base font-bold text-rose-900">{s.title || s.name || 'Deduction Group'}</h4>
                            </div>
                            <div className="text-right">
                              <p className="text-[11px] text-rose-700 uppercase">Subtotal</p>
                              <p className="text-base font-bold text-rose-700">- ₹{subtotal.toLocaleString('en-IN')}</p>
                            </div>
                          </div>
                          <div className="overflow-x-auto bg-white">
                            <table className="w-full">
                              {headerRow}
                              <tbody className="divide-y divide-gray-200">
                                {renderDedRows(items, 1)}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      );
                    })}

                    {/* Ungrouped block — only shown when there are legacy
                        deductions without a section_id (older data). */}
                    {ungroupedDeds.length > 0 && (
                      <div className="mx-4 mt-4 mb-2 rounded-xl border border-gray-200 bg-white overflow-hidden" data-testid="client-ded-ungrouped">
                        <div className="p-3 bg-gray-50 border-b">
                          <h4 className="text-sm font-semibold text-gray-700">Other Deductions</h4>
                        </div>
                        <div className="overflow-x-auto">
                          <table className="w-full">
                            {headerRow}
                            <tbody className="divide-y divide-gray-200">
                              {renderDedRows(ungroupedDeds, 1)}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {/* Grand total footer */}
                    <div className="mx-4 mt-3 mb-4 px-4 py-3 bg-rose-50 border-t-2 border-rose-200 rounded-lg flex items-center justify-between" data-testid="client-ded-grand-total">
                      <span className="font-bold text-rose-900">Total Approved Deductions</span>
                      <span className="font-bold text-rose-700 text-lg">- ₹{totalDeductions.toLocaleString('en-IN')}</span>
                    </div>
                  </div>
                );
              })()}
            </TabsContent>

            {/* Income Status Tab — every recorded incoming payment, with status */}
            <TabsContent value="income" className="p-0 print:break-inside-avoid" data-testid="cp-income-tab">
              <div className="hidden print:block p-4 border-b">
                <h3 className="text-lg font-bold">Income Status</h3>
              </div>
              {(() => {
                const entries = projectData?.income_entries || [];
                if (entries.length === 0 && !(projectData?.bounced_cheques || []).length && !projectData?.total_income) {
                  return (
                    <div className="text-center py-16">
                      <Receipt className="h-12 w-12 mx-auto text-gray-300 mb-3" />
                      <p className="text-gray-500 font-medium">No income recorded yet</p>
                      <p className="text-sm text-gray-400 mt-1">Payments you make will be listed here once recorded.</p>
                    </div>
                  );
                }
                const STATUS_STYLES = {
                  approved:           { label: 'Approved',         cls: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
                  received:           { label: 'Received',         cls: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
                  verified:           { label: 'Verified',         cls: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
                  pending_approval:   { label: 'Pending Approval', cls: 'bg-amber-100 text-amber-700 border-amber-200' },
                  under_correction:   { label: 'Under Review',     cls: 'bg-amber-100 text-amber-700 border-amber-200' },
                  cheque_bounced:     { label: 'Cheque Bounced',   cls: 'bg-red-100 text-red-700 border-red-200' },
                  rejected:           { label: 'Rejected',         cls: 'bg-red-100 text-red-700 border-red-200' },
                  accountant_rejected:{ label: 'Rejected',         cls: 'bg-red-100 text-red-700 border-red-200' },
                };
                const REJECTED = new Set(['rejected', 'accountant_rejected']);
                // Rejected payment attempts are an internal accounting matter — the client
                // portal should only ever show amounts that are pending or successfully in.
                const visibleEntries = entries.filter((e) => !REJECTED.has(e.status));
                // Same figure as the Total Income card. Money received before this
                // system was in use has no entry of its own, so it gets its own line.
                const approvedSum = projectData?.total_income ?? 0;
                const carriedForward = projectData?.summary?.income_carried_forward || 0;
                const bouncedCheques = projectData?.bounced_cheques || [];
                const bouncedTotal = bouncedCheques.reduce((s, c) => s + (c.amount || 0), 0);
                return (
                  <Tabs defaultValue={bouncedCheques.length > 0 ? 'cheque_bounced' : 'amount'} className="w-full">
                    <div className="px-4 sm:px-6 pt-4 border-b bg-white">
                      <TabsList className="mb-3">
                        <TabsTrigger
                          value="amount"
                          data-testid="cp-income-subtab-amount"
                          className="gap-2 px-4 text-xs sm:text-sm transition-all"
                        >
                          <Receipt className="h-4 w-4" />
                          Amount
                          <Badge className="ml-1 bg-white/20 text-current border-0 text-[10px]">{visibleEntries.length}</Badge>
                        </TabsTrigger>
                        <TabsTrigger
                          value="cheque_bounced"
                          data-testid="cp-income-subtab-bounced"
                          className="gap-2 px-4 text-xs sm:text-sm transition-all"
                        >
                          <AlertTriangle className="h-4 w-4" />
                          Cheque Bounced
                          <Badge className={`ml-1 border-0 text-[10px] ${bouncedCheques.length > 0 ? 'bg-red-100 text-red-700' : 'bg-white/20 text-current'}`}>{bouncedCheques.length}</Badge>
                        </TabsTrigger>
                      </TabsList>
                    </div>

                    {/* Amount sub-tab — full income ledger */}
                    <TabsContent value="amount" className="m-0">
                      <div className="px-4 sm:px-6 py-4 border-b bg-white flex flex-wrap items-center justify-between gap-3">
                        <div>
                          <p className="text-xs text-emerald-700 font-semibold uppercase tracking-wide">Total Approved Income</p>
                          <p className="text-2xl font-bold text-emerald-700 mt-0.5">₹{approvedSum.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</p>
                          {carriedForward !== 0 && (
                            <p className="text-xs text-gray-500 mt-0.5">Includes ₹{carriedForward.toLocaleString('en-IN', { maximumFractionDigits: 0 })} carried forward from earlier records</p>
                          )}
                        </div>
                        <div className="text-right">
                          <p className="text-xs text-gray-500 font-semibold uppercase tracking-wide">Entries</p>
                          <p className="text-2xl font-bold text-gray-900 mt-0.5">{visibleEntries.length}</p>
                        </div>
                      </div>
                      {/* Aug 6 2026 — even with Type/Mode already hidden below
                          md/sm, S.No + Date + a 200px-min Description +
                          Amount + Status was still wider than a phone
                          screen, so Description (and Amount, past it) sat
                          scrolled off-screen with no visible affordance to
                          reach them. Stacked cards below sm. */}
                      <div className="sm:hidden divide-y divide-gray-100" data-testid="cp-income-cards">
                        {visibleEntries.map((inc, idx) => {
                          const st = STATUS_STYLES[inc.status] || { label: (inc.status || 'Unknown').replace(/_/g, ' '), cls: 'bg-gray-100 text-gray-700 border-gray-200' };
                          const d = inc.payment_date ? new Date(inc.payment_date) : null;
                          const isBounce = inc.status === 'cheque_bounced';
                          return (
                            <div
                              key={inc.income_id || idx}
                              className={`p-3 ${isBounce ? 'bg-red-50/30' : ''}`}
                              data-testid={`cp-income-card-${inc.income_id || idx}`}
                            >
                              <div className="flex items-start justify-between gap-2 mb-1">
                                <p className="text-[10px] text-gray-400">
                                  #{idx + 1} · {d ? d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}
                                </p>
                                <Badge className={`text-[10px] font-medium border shrink-0 ${st.cls}`}>{st.label}</Badge>
                              </div>
                              <p className="text-sm text-gray-900 font-medium leading-snug">{inc.description || inc.category || 'Payment'}</p>
                              {inc.reference && <p className="text-[11px] text-gray-400 mt-0.5">Ref: {inc.reference}</p>}
                              <div className="flex items-center justify-between mt-1.5">
                                <span className="text-xs text-gray-500 capitalize">{(inc.payment_mode || '—').replace(/_/g, ' ')}</span>
                                <span className="text-sm font-semibold text-gray-900">₹{(inc.amount || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}</span>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                      <div className="hidden sm:block overflow-x-auto" data-testid="cp-income-table-all">
                        <table className="w-full text-sm">
                          <thead className="bg-gray-50 border-b border-gray-200">
                            <tr>
                              <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">S.No</th>
                              <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Date</th>
                              <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Description</th>
                              <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase hidden md:table-cell">Type</th>
                              <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase hidden sm:table-cell">Mode</th>
                              <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Amount</th>
                              <th className="px-4 py-3 text-center text-xs font-semibold text-gray-600 uppercase">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100">
                            {visibleEntries.map((inc, idx) => {
                              const st = STATUS_STYLES[inc.status] || { label: (inc.status || 'Unknown').replace(/_/g, ' '), cls: 'bg-gray-100 text-gray-700 border-gray-200' };
                              const d = inc.payment_date ? new Date(inc.payment_date) : null;
                              const isBounce = inc.status === 'cheque_bounced';
                              return (
                                <tr
                                  key={inc.income_id || idx}
                                  className={`hover:bg-gray-50/60 ${isBounce ? 'bg-red-50/30' : ''}`}
                                  data-testid={`cp-income-row-${inc.income_id || idx}`}
                                >
                                  <td className="px-4 py-3 text-gray-500">{idx + 1}</td>
                                  <td className="px-4 py-3 whitespace-nowrap text-gray-900">
                                    {d ? d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}
                                  </td>
                                  <td className="px-4 py-3 text-gray-700 min-w-[200px]">
                                    <p className="truncate max-w-[360px]">{inc.description || inc.category || 'Payment'}</p>
                                    {inc.reference && (
                                      <p className="text-[11px] text-gray-400 mt-0.5 truncate">Ref: {inc.reference}</p>
                                    )}
                                  </td>
                                  <td className="px-4 py-3 hidden md:table-cell">
                                    <Badge className={`text-[10px] font-medium border ${inc.is_additional ? 'bg-cyan-50 text-cyan-700 border-cyan-200' : 'bg-emerald-50 text-emerald-700 border-emerald-200'}`}>
                                      {inc.is_additional ? 'Direct Transfer' : 'Main Income'}
                                    </Badge>
                                  </td>
                                  <td className="px-4 py-3 text-gray-600 hidden sm:table-cell capitalize">{(inc.payment_mode || '—').replace(/_/g, ' ')}</td>
                                  <td className="px-4 py-3 text-right font-semibold text-gray-900 whitespace-nowrap">₹{(inc.amount || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}</td>
                                  <td className="px-4 py-3 text-center">
                                    <Badge className={`text-xs font-medium border ${st.cls}`}>{st.label}</Badge>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </TabsContent>

                    {/* Cheque Bounced sub-tab — pulled from Cheque Management */}
                    <TabsContent value="cheque_bounced" className="m-0">
                      {bouncedCheques.length === 0 ? (
                        <div className="text-center py-16">
                          <CheckCircle2 className="h-12 w-12 mx-auto text-emerald-500 mb-3" />
                          <p className="text-emerald-700 font-semibold">No bounced cheques</p>
                          <p className="text-sm text-gray-500 mt-1">All cheque payments have cleared successfully.</p>
                        </div>
                      ) : (
                        <>
                          <div className="px-4 sm:px-6 py-4 border-b bg-red-50 flex flex-wrap items-center justify-between gap-3">
                            <div className="flex items-center gap-3">
                              <div className="w-10 h-10 rounded-lg bg-red-200 flex items-center justify-center shrink-0">
                                <AlertTriangle className="h-5 w-5 text-red-700" />
                              </div>
                              <div>
                                <p className="text-xs text-red-700 font-semibold uppercase tracking-wide">Total Bounced</p>
                                <p className="text-2xl font-bold text-red-700 mt-0.5">₹{bouncedTotal.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</p>
                              </div>
                            </div>
                            <div className="text-right">
                              <p className="text-xs text-gray-500 font-semibold uppercase tracking-wide">Cheques</p>
                              <p className="text-2xl font-bold text-gray-900 mt-0.5">{bouncedCheques.length}</p>
                            </div>
                          </div>
                          <div className="px-4 sm:px-6 py-3 bg-red-50/40 border-b border-red-100 text-xs sm:text-sm text-red-700">
                            Please arrange an alternate payment for the bounced cheques listed below.
                          </div>
                          <div className="overflow-x-auto" data-testid="cp-bounced-table">
                            <table className="w-full text-sm">
                              <thead className="bg-gray-50 border-b border-gray-200">
                                <tr>
                                  <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Cheque No</th>
                                  <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Bank</th>
                                  <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase hidden md:table-cell">Cheque Date</th>
                                  <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Bounced On</th>
                                  <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Reason</th>
                                  <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Amount</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-gray-100">
                                {bouncedCheques.map((ch, idx) => {
                                  const cd = ch.cheque_date ? new Date(ch.cheque_date) : null;
                                  const bd = ch.bounced_at ? new Date(ch.bounced_at) : null;
                                  return (
                                    <tr
                                      key={ch.cheque_id || idx}
                                      className="hover:bg-red-50/30"
                                      data-testid={`cp-bounced-row-${ch.cheque_id || idx}`}
                                    >
                                      <td className="px-4 py-3 font-semibold text-red-900 whitespace-nowrap">#{ch.cheque_number || '—'}</td>
                                      <td className="px-4 py-3 text-gray-700">{ch.bank_name || '—'}</td>
                                      <td className="px-4 py-3 text-gray-600 whitespace-nowrap hidden md:table-cell">
                                        {cd ? cd.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}
                                      </td>
                                      <td className="px-4 py-3 text-red-700 whitespace-nowrap font-medium">
                                        {bd ? bd.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}
                                      </td>
                                      <td className="px-4 py-3 text-gray-700 max-w-[260px] truncate" title={ch.bounce_reason}>{ch.bounce_reason}</td>
                                      <td className="px-4 py-3 text-right font-bold text-red-700 whitespace-nowrap">
                                        ₹{(ch.amount || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
                                        {ch.bounce_charges > 0 && (
                                          <div className="text-[10px] font-normal text-red-500 mt-0.5">+ ₹{ch.bounce_charges.toLocaleString('en-IN')} charges</div>
                                        )}
                                      </td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                        </>
                      )}
                    </TabsContent>
                  </Tabs>
                );
              })()}
            </TabsContent>

            {/* Scope of Work Tab */}
            <TabsContent value="scope" className="p-0 print:break-inside-avoid">
              <div className="hidden print:block p-4 border-b">
                <h3 className="text-lg font-bold">Scope of Work</h3>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-gray-50 border-b border-gray-200">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">S.No</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Item Description</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Qty</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Unit</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Rate</th>
                      <th className="px-4 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Amount</th>
                    </tr>
                  </thead>
                  <tbody className="bg-white divide-y divide-gray-200">
                    {scopeItems.length === 0 ? (
                      <tr>
                        <td colSpan="6" className="px-6 py-8 text-center text-gray-500">
                          Scope items not yet defined
                        </td>
                      </tr>
                    ) : (
                      scopeItems.map((item, idx) => (
                        <tr key={item.scope_id} className="hover:bg-gray-50">
                          <td className="px-4 py-3 text-sm">{idx + 1}</td>
                          <td className="px-4 py-3 font-medium">{item.item_name}</td>
                          <td className="px-4 py-3 text-right">{item.quantity}</td>
                          <td className="px-4 py-3">{item.unit}</td>
                          <td className="px-4 py-3 text-right">₹{(item.unit_rate || 0).toLocaleString('en-IN')}</td>
                          <td className="px-4 py-3 text-right font-semibold">₹{(item.total_amount || 0).toLocaleString('en-IN')}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                  {scopeItems.length > 0 && (
                    <tfoot className="bg-amber-50 border-t-2">
                      <tr>
                        <td colSpan="5" className="px-4 py-3 text-right font-bold">Total Scope Value:</td>
                        <td className="px-4 py-3 text-right font-bold">
                          ₹{scopeItems.reduce((sum, item) => sum + (item.total_amount || 0), 0).toLocaleString('en-IN')}
                        </td>
                      </tr>
                    </tfoot>
                  )}
                </table>
              </div>
            </TabsContent>

            {/* Photos Tab */}
            <TabsContent value="photos" className="p-6 print:hidden">
              {photos.length === 0 ? (
                <div className="text-center py-12">
                  <Image className="h-12 w-12 mx-auto text-gray-300 mb-4" />
                  <p className="text-gray-500">No photos uploaded yet</p>
                </div>
              ) : (
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
                  {photos.map((photo) => (
                    <div key={photo.photo_id} className="rounded-lg overflow-hidden bg-gray-100">
                      <img
                        src={`${API}/files/${photo.file_id}`}
                        alt={photo.caption || 'Site photo'}
                        className="w-full h-40 object-cover"
                      />
                      {photo.caption && (
                        <p className="p-2 text-sm text-gray-600">{photo.caption}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </TabsContent>

            {/* Documents Tab */}
            <TabsContent value="documents" className="p-6 print:hidden">
              {documents.length === 0 ? (
                <div className="text-center py-12">
                  <FileText className="h-12 w-12 mx-auto text-gray-300 mb-4" />
                  <p className="text-gray-500">No documents uploaded yet</p>
                </div>
              ) : (
                <div className="space-y-3" data-testid="client-documents-list">
                  {documents.map((doc) => {
                    const sizeKb = doc.size ? `${Math.round(doc.size / 1024).toLocaleString('en-IN')} KB` : null;
                    // db.files-backed rows expose a `source: 'files'` flag and use the
                    // /files/{id}/download endpoint; legacy db.documents rows use /files/{id}.
                    const href = doc.source === 'files'
                      ? `${API}/files/${doc.file_id}/download`
                      : `${API}/files/${doc.file_id}`;
                    return (
                      <div
                        key={doc.document_id || doc.file_id}
                        className="flex items-center justify-between p-4 bg-white border rounded-xl hover:shadow-md transition-shadow"
                        data-testid={`client-doc-${doc.document_id || doc.file_id}`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="w-10 h-10 rounded-lg bg-amber-50 border border-amber-200 flex items-center justify-center shrink-0">
                            <FileText className="h-5 w-5 text-amber-600" />
                          </div>
                          <div className="min-w-0">
                            <p className="font-semibold text-gray-900 truncate">{doc.title}</p>
                            <div className="flex flex-wrap gap-x-3 gap-y-0.5 mt-0.5 text-xs text-gray-500">
                              <span className="capitalize">{(doc.category || '').replace(/-/g, ' ')}</span>
                              {sizeKb && <span>{sizeKb}</span>}
                              {doc.uploaded_by_name && <span>by {doc.uploaded_by_name}</span>}
                              {doc.created_at && (
                                <span>{new Date(doc.created_at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}</span>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => window.open(href, '_blank', 'noopener,noreferrer')}
                            data-testid={`client-doc-view-${doc.document_id || doc.file_id}`}
                          >
                            View
                          </Button>
                          <Button
                            size="sm"
                            className="bg-primary hover:bg-primary-hover text-white"
                            onClick={async (e) => {
                              e.preventDefault();
                              try {
                                const res = await fetch(href, { credentials: 'include' });
                                if (!res.ok) throw new Error('Download failed');
                                const blob = await res.blob();
                                const url = URL.createObjectURL(blob);
                                const a = document.createElement('a');
                                a.href = url;
                                a.download = doc.title || 'document';
                                document.body.appendChild(a);
                                a.click();
                                a.remove();
                                URL.revokeObjectURL(url);
                              } catch {
                                window.open(href, '_blank');
                              }
                            }}
                            data-testid={`client-doc-download-${doc.document_id || doc.file_id}`}
                          >
                            Download
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </TabsContent>
          </Tabs>
        </Card>

        {/* Print Footer */}
        <div className="hidden print:block mt-8 pt-4 border-t text-center text-sm text-gray-500">
          <p>Generated from {appName} Client Portal • {new Date().toLocaleDateString('en-IN')}</p>
        </div>
      </div>
      <MobileBottomNav user={user} />

      {/* Pending Dues drill-down dialog — opens from the top "Pending Dues" tile */}
      <Dialog open={pendingDuesDialog.open} onOpenChange={(o) => setPendingDuesDialog({ open: o })}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Clock className="h-5 w-5 text-red-600" /> Pending Dues
            </DialogTitle>
            <DialogDescription>
              Payment stages whose expected payment date has passed and still carry an outstanding balance.
            </DialogDescription>
          </DialogHeader>
          {(() => {
            const todayIso = new Date().toISOString().slice(0, 10);
            const overdue = (paymentStages || []).filter(st => {
              const bal = (st.amount || 0) - (st.amount_received || 0);
              if (bal <= 0.5) return false;
              const d = st.expected_payment_date || st.due_date;
              return d && d < todayIso;
            }).sort((a, b) => {
              const da = a.expected_payment_date || a.due_date || '';
              const db = b.expected_payment_date || b.due_date || '';
              return da.localeCompare(db);
            });
            const totalOverdue = overdue.reduce((s, st) => s + ((st.amount || 0) - (st.amount_received || 0)), 0);
            if (overdue.length === 0) {
              return (
                <div className="py-10 text-center" data-testid="pending-dues-empty">
                  <CheckCircle2 className="h-10 w-10 mx-auto text-emerald-500 mb-2" />
                  <p className="font-semibold text-emerald-700">No overdue payments</p>
                  <p className="text-sm text-gray-500 mt-1">All payment milestones are up to date.</p>
                </div>
              );
            }
            return (
              <div className="max-h-[60vh] overflow-y-auto pr-1" data-testid="pending-dues-list">
                <div className="flex items-center justify-between mb-3 px-1">
                  <span className="text-xs text-gray-500 font-medium">{overdue.length} overdue stage{overdue.length > 1 ? 's' : ''}</span>
                  <span className="text-sm font-bold text-red-700">Total: ₹{totalOverdue.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</span>
                </div>
                <div className="space-y-2">
                  {overdue.map((st) => {
                    const bal = (st.amount || 0) - (st.amount_received || 0);
                    const expDate = st.expected_payment_date || st.due_date;
                    const daysOverdue = expDate ? Math.floor((new Date(todayIso) - new Date(expDate)) / 86400000) : 0;
                    return (
                      <div
                        key={st.stage_id}
                        className="rounded-lg border border-red-200 bg-red-50/40 p-3 flex items-start justify-between gap-3"
                        data-testid={`pending-dues-row-${st.stage_id}`}
                      >
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-semibold text-gray-900 truncate">{st.stage_name || st.stage_label || 'Payment Stage'}</p>
                          <div className="flex flex-wrap gap-x-3 gap-y-1 mt-1 text-[11px] text-gray-600">
                            {expDate && (
                              <span className="flex items-center gap-1">
                                <Clock className="h-3 w-3" />
                                Due {new Date(expDate).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}
                              </span>
                            )}
                            {daysOverdue > 0 && (
                              <span className="text-red-700 font-medium">{daysOverdue} day{daysOverdue > 1 ? 's' : ''} overdue</span>
                            )}
                            <span>Scheduled: ₹{(st.amount || 0).toLocaleString('en-IN')}</span>
                            {(st.amount_received || 0) > 0 && (
                              <span className="text-emerald-700">Paid: ₹{(st.amount_received || 0).toLocaleString('en-IN')}</span>
                            )}
                          </div>
                        </div>
                        <div className="text-right shrink-0">
                          <p className="text-[10px] uppercase tracking-wide text-red-500 font-semibold">Balance</p>
                          <p className="text-base font-bold text-red-700">₹{bal.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })()}
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => { setPendingDuesDialog({ open: false }); setActiveTab('payments'); }}
              data-testid="pending-dues-view-schedule"
            >
              View Full Schedule
            </Button>
            <Button
              onClick={() => setPendingDuesDialog({ open: false })}
              data-testid="pending-dues-close"
            >
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Reject / Review decision dialog — replaces native window.prompt */}
      <Dialog open={decisionDialog.open} onOpenChange={(o) => !decisionDialog.submitting && setDecisionDialog(d => ({ ...d, open: o }))}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {decisionDialog.mode === 'reject' ? (
                <><XCircle className="h-5 w-5 text-rose-600" /> Reject {decisionDialog.kind === 'deduction' ? 'Deduction' : 'Additional Work'}</>
              ) : (
                <><MessageSquare className="h-5 w-5 text-sky-600" /> Request a Review</>
              )}
            </DialogTitle>
            <DialogDescription>
              {decisionDialog.mode === 'reject' ? (
                <>Tell Planning why you're rejecting <span className="font-semibold text-gray-800">"{decisionDialog.name}"</span>. They will see your reason and can resend after addressing it.</>
              ) : (
                <>Tell Planning what you'd like to clarify about <span className="font-semibold text-gray-800">"{decisionDialog.name}"</span> before approving. They will be notified.</>
              )}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 py-2">
            <Label htmlFor="decision-note" className="text-sm font-medium">
              {decisionDialog.mode === 'reject' ? 'Reason' : 'Note for Planning'}
              <span className="text-rose-500 ml-0.5">*</span>
            </Label>
            <Textarea
              id="decision-note"
              data-testid="decision-dialog-input"
              autoFocus
              rows={4}
              placeholder={decisionDialog.mode === 'reject'
                ? 'e.g., This was already covered in the original scope...'
                : 'e.g., Can you confirm what material this covers?'}
              value={decisionDialog.text}
              onChange={(e) => setDecisionDialog(d => ({ ...d, text: e.target.value }))}
              className="resize-none"
            />
            <p className="text-[11px] text-gray-500">
              {(decisionDialog.text || '').length} characters
            </p>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDecisionDialog({ open: false, mode: null, kind: 'addition', costId: null, name: '', text: '', submitting: false })}
              disabled={decisionDialog.submitting}
              data-testid="decision-dialog-cancel"
            >
              Cancel
            </Button>
            <Button
              onClick={submitDecisionDialog}
              disabled={decisionDialog.submitting || !decisionDialog.text.trim()}
              className={decisionDialog.mode === 'reject'
                ? 'bg-rose-600 hover:bg-rose-700 text-white'
                : 'bg-sky-600 hover:bg-sky-700 text-white'}
              data-testid="decision-dialog-submit"
            >
              {decisionDialog.submitting
                ? 'Sending…'
                : decisionDialog.mode === 'reject' ? 'Submit Rejection' : 'Send Review Request'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

const rupees = (n) => `₹${(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;

// The figures at the top of the portal. They come ready-made from the server, which
// takes them from the company's own project page: never add them up here.
function PortalSummary({ summary, onOpen }) {
  const card = (label, value, testid, tone, valueTone, labelTone = 'text-gray-500') => (
    <div className={`rounded border p-2.5 sm:p-3 ${tone}`} data-testid={testid}>
      <p className={`truncate text-[10px] font-medium uppercase tracking-wide ${labelTone}`}>{label}</p>
      <p className={`mt-1 text-sm font-bold tabular-nums sm:text-base lg:text-lg ${valueTone}`}>{rupees(value)}</p>
    </div>
  );
  const waiting = [
    { key: 'final_estimate', label: 'Final Estimate', amount: summary.scope_value_pending },
    { key: 'additional', label: 'Additional Work', amount: summary.additions_pending },
    { key: 'deductions', label: 'Deductions', amount: summary.deductions_pending },
  ].filter((w) => w.amount > 0);
  return (
    <div className="mb-6 space-y-3 print:break-inside-avoid">
      <div className="grid grid-cols-1 items-stretch gap-3 lg:grid-cols-6" data-testid="client-project-summary">
        <div className="rounded-xl border border-blue-200 bg-gradient-to-br from-blue-50/60 to-blue-50/20 p-3 sm:p-4 lg:col-span-4" data-testid="client-section-project-value">
          <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-blue-700 sm:text-xs">Project Value Calculation</h3>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {card('Scope Value', summary.scope_value, 'client-proj-scope', 'border-blue-200 bg-white', 'text-blue-700')}
            {card('Additions', summary.additions_total, 'client-proj-additions', 'border-cyan-200 bg-white', 'text-cyan-700')}
            {card('Deductions', summary.deductions_total, 'client-proj-deductions', 'border-orange-200 bg-white', 'text-orange-700')}
            {card('Grand Total', summary.grand_total, 'client-proj-grandtotal', 'border-violet-700 bg-gradient-to-br from-violet-600 to-violet-700 shadow-md', 'text-white', 'text-white/80')}
          </div>
        </div>
        <div className="rounded-xl border border-emerald-200 bg-gradient-to-br from-emerald-50/60 to-emerald-50/20 p-3 sm:p-4 lg:col-span-2" data-testid="client-section-financial-performance">
          <h3 className="mb-2.5 text-[11px] font-semibold uppercase tracking-wider text-emerald-700 sm:text-xs">Financial Performance</h3>
          <div className="grid grid-cols-2 gap-2">
            {card('Total Income', summary.total_income, 'client-proj-income', 'border-emerald-200 bg-white', 'text-emerald-700')}
            {summary.excess_received > 0
              ? card('Excess Received', summary.excess_received, 'client-proj-excess', 'border-blue-200 bg-white', 'text-blue-700')
              : card('Yet to Receive', summary.yet_to_receive, 'client-proj-receivable', 'border-orange-200 bg-white', 'text-orange-700')}
          </div>
        </div>
      </div>
      {waiting.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900 sm:px-4 sm:text-sm print:hidden" data-testid="client-awaiting-approval">
          <Clock className="h-4 w-4 shrink-0 text-amber-600" />
          <span>Waiting for your approval, not yet in the totals above:</span>
          {waiting.map((w) => (
            <button key={w.key} type="button" onClick={() => onOpen(w.key)} data-testid={`client-awaiting-${w.key}`}
              className="rounded-md border border-amber-300 bg-white px-2 py-1 font-semibold hover:bg-amber-100">
              {w.label} · {rupees(w.amount)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// The steps before construction, as the CRE records them on the company side.
function PreConstructionCard({ items }) {
  if (items.length === 0) return null;
  const day = (d) => (d ? new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '');
  const LOOK = {
    completed: { label: 'Completed', Icon: CheckCircle2, cls: 'text-emerald-600' },
    scheduled: { label: 'Scheduled', Icon: CalendarCheck, cls: 'text-blue-600' },
  };
  return (
    <div className="mt-4 rounded-2xl border bg-white p-5 shadow-sm sm:mt-6 sm:p-6 print:break-inside-avoid" data-testid="cp-pre-construction">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="text-base font-bold text-gray-900 sm:text-lg">Pre-Construction</h3>
        <span className="text-xs text-gray-500">{items.filter((i) => i.status === 'completed').length} of {items.length} done</span>
      </div>
      <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {items.map((it) => {
          const look = LOOK[it.status] || { label: 'Pending', Icon: Circle, cls: 'text-gray-400' };
          return (
            <li key={it.key} className="flex items-start gap-2.5 rounded-lg border border-gray-200 p-3">
              <look.Icon className={`mt-0.5 h-4 w-4 shrink-0 ${look.cls}`} />
              <div className="min-w-0">
                <p className="text-sm font-medium text-gray-900">{it.label}</p>
                <p className="text-xs text-gray-500">{look.label} {day(it.status === 'completed' ? it.completed_at : it.status === 'scheduled' ? it.scheduled_at : null)}</p>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// ─── Client Final Estimate View ──────────────────────────────────────────────
// Surfaces the GM-approved Final Estimate to the client with Approve / Reject CTAs.
// Talks to /client-portal/final-estimate/{id}/approve and /reject.
function ClientFinalEstimateView({ data, onAction, projectId }) {
  const fe = data?.final_estimate || {};
  const scope = data?.scope_items || [];
  const total = scope.reduce((s, item) => s + (item.total_amount || 0), 0);
  const [decision, setDecision] = useState({ open: false, mode: null, reason: '', submitting: false });

  const submit = async () => {
    setDecision(d => ({ ...d, submitting: true }));
    try {
      const url = decision.mode === 'approve'
        ? `${API}/client-portal/final-estimate/${projectId}/approve`
        : `${API}/client-portal/final-estimate/${projectId}/reject`;
      const body = decision.mode === 'reject' ? { reason: decision.reason.trim() } : {};
      await axios.post(url, body);
      toast.success(decision.mode === 'approve' ? 'Final Estimate approved — thank you!' : 'Sent back to our team for revision');
      setDecision({ open: false, mode: null, reason: '', submitting: false });
      onAction();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Action failed. Please try again.');
      setDecision(d => ({ ...d, submitting: false }));
    }
  };

  const isPendingClient = fe.status === 'pending_client_review' || fe.status === 'feedback_received';
  // Every state before the estimate is shared with the client is internal.
  const isPreparing = !isPendingClient && fe.status !== 'approved';
  const statusLabel = fe.status === 'approved' ? 'Approved by You'
    : fe.status === 'feedback_received' ? 'Awaiting Revised Estimate'
    : fe.status === 'pending_client_review' ? 'Awaiting Your Decision'
    : 'Being Prepared';
  const statusTone = fe.status === 'approved'
    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
    : fe.status === 'feedback_received'
    ? 'bg-rose-50 text-rose-700 border-rose-200'
    : isPreparing
    ? 'bg-slate-50 text-slate-600 border-slate-200'
    : 'bg-amber-50 text-amber-700 border-amber-200';

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="rounded-2xl border border-blue-100 bg-white p-5 sm:p-6 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
          <div>
            <h2 className="text-lg sm:text-xl font-bold text-gray-900 flex items-center gap-2">
              <FileText className="h-5 w-5 text-primary" /> Final Estimate
            </h2>
            <p className="text-xs text-gray-500 mt-0.5">
              {isPreparing
                ? 'Our team is preparing your Final Estimate'
                : <>GM-approved on {fe.gm_approved_at ? new Date(fe.gm_approved_at).toLocaleDateString('en-IN', { day:'2-digit', month:'short', year:'numeric' }) : '—'} · Revision {fe.revision ?? 0}</>
              }
            </p>
          </div>
          <Badge variant="outline" className={`text-xs px-2.5 py-1 ${statusTone}`} data-testid="cp-fe-status-badge">{statusLabel}</Badge>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mt-4">
          <div className="bg-white rounded-lg border p-3">
            <p className="text-[10px] uppercase tracking-wide text-gray-500">Estimated Total</p>
            <p className="text-base sm:text-lg font-bold text-blue-700">₹{(total || 0).toLocaleString('en-IN')}</p>
          </div>
          <div className="bg-white rounded-lg border p-3">
            <p className="text-[10px] uppercase tracking-wide text-gray-500">Scope Items</p>
            <p className="text-base sm:text-lg font-bold text-gray-900">{scope.length}</p>
          </div>
          <div className="bg-white rounded-lg border p-3">
            <p className="text-[10px] uppercase tracking-wide text-gray-500">Shared With You</p>
            <p className="text-xs sm:text-sm font-medium text-gray-700">
              {fe.sent_to_client_at ? new Date(fe.sent_to_client_at).toLocaleDateString('en-IN', { day:'2-digit', month:'short', year:'numeric' }) : '—'}
            </p>
          </div>
        </div>
      </div>

      {/* Approval-state messages */}
      {isPreparing && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 flex items-start gap-3" data-testid="cp-fe-preparing-banner">
          <FileText className="h-5 w-5 text-slate-500 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-semibold text-slate-800">Your Final Estimate is being prepared</p>
            <p className="text-xs text-slate-600 mt-0.5">
              Our planning team is putting together the detailed final estimate for your project. You'll be notified here as soon as it's ready for your review and approval.
            </p>
          </div>
        </div>
      )}

      {fe.status === 'approved' && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 flex items-start gap-3" data-testid="cp-fe-approved-banner">
          <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-semibold text-emerald-800">You approved this Final Estimate</p>
            <p className="text-xs text-emerald-700 mt-0.5">
              {fe.client_approved_at ? `Approved on ${new Date(fe.client_approved_at).toLocaleString('en-IN')}` : ''} — your construction can now move forward.
            </p>
          </div>
        </div>
      )}

      {fe.status === 'feedback_received' && (fe.client_rejection_reason || (fe.client_feedback && fe.client_feedback.length > 0)) && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4" data-testid="cp-fe-feedback-banner">
          <p className="text-sm font-semibold text-rose-800 flex items-center gap-1">
            <AlertTriangle className="h-4 w-4" /> You requested a revision
          </p>
          <p className="text-xs text-rose-700 mt-1 italic">
            "{fe.client_rejection_reason || (fe.client_feedback?.[fe.client_feedback.length - 1]?.reason)}"
          </p>
          <p className="text-[11px] text-rose-600 mt-1">Our team will share an updated estimate soon. You can also approve the current version if you've changed your mind.</p>
        </div>
      )}

      {/* Scope items list */}
      <div className="rounded-2xl border bg-white overflow-hidden">
        <div className="px-4 py-3 border-b bg-gray-50">
          <h3 className="text-sm font-semibold text-gray-900">Scope of Work</h3>
        </div>
        {scope.length === 0 ? (
          <p className="text-center text-xs text-gray-400 py-8">No scope items yet</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs sm:text-sm">
              <thead className="bg-gray-50/50 text-[11px] text-gray-600 uppercase">
                <tr>
                  <th className="text-left px-3 py-2">#</th>
                  <th className="text-left px-3 py-2">Item</th>
                  <th className="text-right px-3 py-2">Qty</th>
                  <th className="text-right px-3 py-2">Unit Rate</th>
                  <th className="text-right px-3 py-2">Total</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {scope.map((item, idx) => (
                  <tr key={item.scope_id || idx}>
                    <td className="px-3 py-2 text-gray-400">{idx + 1}</td>
                    <td className="px-3 py-2 font-medium text-gray-900">{item.item_name}</td>
                    <td className="px-3 py-2 text-right text-gray-700">{item.quantity ?? '—'} {item.unit || ''}</td>
                    <td className="px-3 py-2 text-right text-gray-700">{item.unit_rate ? `₹${item.unit_rate.toLocaleString('en-IN')}` : '—'}</td>
                    <td className="px-3 py-2 text-right font-semibold text-gray-900">₹{(item.total_amount || 0).toLocaleString('en-IN')}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="bg-blue-50">
                <tr>
                  <td colSpan={4} className="px-3 py-2.5 text-right font-semibold">Estimated Total</td>
                  <td className="px-3 py-2.5 text-right font-bold text-blue-700">₹{(total || 0).toLocaleString('en-IN')}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </div>

      {/* Approve / Reject actions */}
      {isPendingClient && (
        <div className="rounded-xl border-2 border-blue-200 bg-blue-50/40 p-4 sm:p-5" data-testid="cp-fe-actions">
          <h4 className="text-sm font-semibold text-foreground mb-1">Your Decision</h4>
          <p className="text-xs text-blue-700 mb-3">Approve to confirm the estimate or request a revision with your feedback.</p>
          <div className="flex flex-col sm:flex-row gap-2">
            <Button
              className="bg-primary hover:bg-primary-hover text-white gap-2"
              onClick={() => setDecision({ open: true, mode: 'approve', reason: '', submitting: false })}
              data-testid="cp-fe-approve-btn"
            >
              <CheckCircle2 className="h-4 w-4" /> Approve Final Estimate
            </Button>
            <Button
              variant="outline"
              className="border-rose-300 text-rose-700 hover:bg-rose-50 gap-2"
              onClick={() => setDecision({ open: true, mode: 'reject', reason: '', submitting: false })}
              data-testid="cp-fe-reject-btn"
            >
              <XCircle className="h-4 w-4" /> Reject & Request Revision
            </Button>
          </div>
        </div>
      )}

      {/* Decision dialog */}
      <Dialog open={decision.open} onOpenChange={(o) => !o && !decision.submitting && setDecision({ open: false, mode: null, reason: '', submitting: false })}>
        <DialogContent className="max-w-md" data-testid="cp-fe-decision-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {decision.mode === 'approve' ? (
                <><CheckCircle2 className="h-5 w-5 text-emerald-600" /> Confirm Approval</>
              ) : (
                <><XCircle className="h-5 w-5 text-rose-600" /> Request Revision</>
              )}
            </DialogTitle>
            <DialogDescription>
              {decision.mode === 'approve'
                ? 'Once you approve, our team will move your project to the next phase. This action cannot be undone from the portal.'
                : 'Tell us what you would like to change. Our team will revise the Final Estimate and resend it to you.'}
            </DialogDescription>
          </DialogHeader>
          {decision.mode === 'reject' && (
            <Textarea
              autoFocus
              rows={4}
              value={decision.reason}
              onChange={(e) => setDecision(d => ({ ...d, reason: e.target.value }))}
              placeholder="What needs to change? Be as specific as possible."
              disabled={decision.submitting}
              data-testid="cp-fe-reason-input"
            />
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setDecision({ open: false, mode: null, reason: '', submitting: false })} disabled={decision.submitting}>Cancel</Button>
            <Button
              className={decision.mode === 'approve' ? 'bg-primary hover:bg-primary-hover text-white' : 'bg-rose-600 hover:bg-rose-700 text-white'}
              onClick={submit}
              disabled={decision.submitting || (decision.mode === 'reject' && !decision.reason.trim())}
              data-testid="cp-fe-decision-confirm"
            >
              {decision.submitting ? 'Submitting…' : (decision.mode === 'approve' ? 'Yes, Approve' : 'Send to Team')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
