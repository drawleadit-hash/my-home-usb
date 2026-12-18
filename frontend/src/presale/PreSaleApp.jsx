/**
 * The Pre-Sales product at /pre-sale. It has its own login, menu and data, and uses
 * nothing of the ERP: src/index.js opens either this app or the ERP, never both.
 */
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { Empty, Loading } from './ui';
import './presale.css';
import { BASE } from './lib';
import { SessionProvider, useSession } from './session';
import { FirstPassword, Forgot, Plans, Reset, SignIn, SignUp, TrialOver } from './Welcome';
import Shell from './Shell';
import Dashboard from './Dashboard';
import Leads from './Leads';
import Lead from './Lead';
import { FollowUps, VisitPage, Visits } from './Schedule';
import { DocsPage } from './LeadDocs';
import EstimatePage from './Estimate';
import Rates from './Rates';
import ProposalPage, { ProposalCompare } from './Proposal';
import QuotationPage, { QuotationCompare } from './Quotation';
import { Account, Audit, NoAccess, People, Reports } from './Manage';
import Settings from './Settings';

// public/index.html records screens and clicks of the ERP. The customers of this product
// must not be recorded, so that is switched off here (only for this page load).
window.posthog?.set_config?.({ autocapture: false, disable_session_recording: true, capture_pageleave: false });

function Pages() {
  const { status, can, refresh } = useSession();
  if (status === 'loading') return <Loading />;
  if (status === 'offline') return <Empty title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>Check your internet and try again.</Empty>;
  if (status === 'new_password') return <FirstPassword />;
  // After sign-up the owner chooses a plan; after the trial only this page shows.
  if (status === 'choose_plan') return <Routes><Route path="/plans" element={<Plans />} /><Route path="*" element={<Navigate to="/plans" replace />} /></Routes>;
  if (status === 'trial_over') return <Routes><Route path="/trial-ended" element={<TrialOver />} /><Route path="*" element={<Navigate to="/trial-ended" replace />} /></Routes>;
  if (status === 'out') {
    return (
      <Routes>
        <Route path="/login" element={<SignIn />} />
        <Route path="/signup" element={<SignUp />} />
        <Route path="/forgot" element={<Forgot />} />
        <Route path="/reset" element={<Reset />} />
        {/* The address stays, so signing in opens the page that was asked for. */}
        <Route path="*" element={<SignIn />} />
      </Routes>
    );
  }
  const allow = (permission, page) => (can(permission) ? page : <NoAccess />);
  return (
    <Routes>
      {/* Links from an email work for a signed-in person too. */}
      <Route path="/reset" element={<Reset />} />
      {['/login', '/signup', '/forgot', '/plans', '/trial-ended'].map((path) => <Route key={path} path={path} element={<Navigate to="/" replace />} />)}
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        <Route path="/leads" element={<Leads />} />
        <Route path="/leads/:leadId" element={<Lead />} />
        <Route path="/follow-ups" element={<FollowUps />} />
        <Route path="/visits" element={<Visits />} />
        <Route path="/visits/:visitId" element={<VisitPage />} />
        <Route path="/estimates" element={allow('boq.view', <DocsPage key="estimates" kind="estimates" />)} />
        <Route path="/estimates/:estimateId" element={allow('boq.view', <EstimatePage />)} />
        <Route path="/rates" element={allow('rates.manage', <Rates />)} />
        <Route path="/proposals" element={allow('proposals.view', <DocsPage key="proposals" kind="proposals" />)} />
        <Route path="/proposals/compare" element={allow('proposals.view', <ProposalCompare />)} />
        <Route path="/proposals/:proposalId" element={allow('proposals.view', <ProposalPage />)} />
        <Route path="/quotations" element={allow('quotations.view', <DocsPage key="quotations" kind="quotations" />)} />
        <Route path="/quotations/compare" element={allow('quotations.view', <QuotationCompare />)} />
        <Route path="/quotations/:quotationId" element={allow('quotations.view', <QuotationPage />)} />
        <Route path="/reports" element={allow('reports.view', <Reports />)} />
        <Route path="/people" element={allow('users.manage', <People />)} />
        <Route path="/audit" element={allow('audit.view', <Audit />)} />
        <Route path="/settings" element={allow('settings.manage', <Settings />)} />
        <Route path="/account" element={<Account />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function PreSaleApp() {
  return (
    <BrowserRouter basename={BASE}>
      <SessionProvider>
        <Pages />
        <Toaster position="top-center" richColors closeButton />
      </SessionProvider>
    </BrowserRouter>
  );
}
