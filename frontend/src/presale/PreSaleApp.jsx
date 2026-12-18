/**
 * The Pre-Sales product at /pre-sale. It has its own login, menu and data, and uses
 * nothing of the ERP: src/index.js opens either this app or the ERP, never both.
 */
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { Toaster } from '@/components/ui/sonner';
import { Button } from '@/components/ui/button';
import { Empty, Loading } from './ui';
import './presale.css';
import { BASE, sectionLabel, sectionOn } from './lib';
import { SessionProvider, useSession } from './session';
import { FirstPassword, Forgot, Plans, Reset, SignIn, SignUp, TrialOver } from './Welcome';
import Shell from './Shell';
import Dashboard from './Dashboard';
import Leads, { LeadsHome } from './Leads';
import Lead from './Lead';
import { FollowUps, VisitPage, Visits } from './Schedule';
import { DocsPage } from './LeadDocs';
import EstimatePage from './Estimate';
import Rates from './Rates';
import ProposalPage, { ProposalCompare } from './Proposal';
import QuotationPage, { QuotationCompare } from './Quotation';
import Creation from './creation/Creation';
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
  const allow = (permission, page) => (!permission || can(permission) ? page : <NoAccess />);
  // A section switched off in Creation: its data is kept, its pages wait until it is on again.
  const open = (section, standard, permission, page) => (sectionOn(section) ? allow(permission, page) : (
    <Empty title={`${sectionLabel(section, standard)} is switched off`}>
      {can('workspace.design') ? 'Switch it on in Creation. Everything in it is kept.' : 'Ask your Business Owner to switch it on in Creation.'}
    </Empty>
  ));
  return (
    <Routes>
      {/* Links from an email work for a signed-in person too. */}
      <Route path="/reset" element={<Reset />} />
      {['/login', '/signup', '/forgot', '/plans', '/trial-ended'].map((path) => <Route key={path} path={path} element={<Navigate to="/" replace />} />)}
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        {/* Every section can be switched on or off in Creation (BOQ, rates, proposals and
            quotations start off). */}
        <Route path="/leads" element={<LeadsHome />} />
        <Route path="/leads/pre-sale" element={open('presale', 'Pre-sale', 'presale.view', <Leads key="presale" track="presale" />)} />
        <Route path="/leads/sale" element={open('sale', 'Sale', 'sale.view', <Leads key="sale" track="sale" />)} />
        <Route path="/leads/:leadId" element={<Lead />} />
        <Route path="/follow-ups" element={open('followups', 'Follow-ups', null, <FollowUps />)} />
        <Route path="/visits" element={open('visits', 'Site visits', null, <Visits />)} />
        <Route path="/visits/:visitId" element={open('visits', 'Site visits', null, <VisitPage />)} />
        <Route path="/estimates" element={open('estimates', 'BOQ and estimates', 'boq.view', <DocsPage key="estimates" kind="estimates" />)} />
        <Route path="/estimates/:estimateId" element={open('estimates', 'BOQ and estimates', 'boq.view', <EstimatePage />)} />
        <Route path="/rates" element={open('rates', 'Rate library', 'rates.manage', <Rates />)} />
        <Route path="/proposals" element={open('proposals', 'Proposals', 'proposals.view', <DocsPage key="proposals" kind="proposals" />)} />
        <Route path="/proposals/compare" element={open('proposals', 'Proposals', 'proposals.view', <ProposalCompare />)} />
        <Route path="/proposals/:proposalId" element={open('proposals', 'Proposals', 'proposals.view', <ProposalPage />)} />
        <Route path="/quotations" element={open('quotations', 'Quotations', 'quotations.view', <DocsPage key="quotations" kind="quotations" />)} />
        <Route path="/quotations/compare" element={open('quotations', 'Quotations', 'quotations.view', <QuotationCompare />)} />
        <Route path="/quotations/:quotationId" element={open('quotations', 'Quotations', 'quotations.view', <QuotationPage />)} />
        <Route path="/reports" element={open('reports', 'Reports', 'reports.view', <Reports />)} />
        <Route path="/people" element={allow('users.manage', <People />)} />
        <Route path="/audit" element={open('audit', 'Audit log', 'audit.view', <Audit />)} />
        <Route path="/creation" element={allow('workspace.design', <Creation />)} />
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
