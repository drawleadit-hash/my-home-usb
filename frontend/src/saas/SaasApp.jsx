import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { Toaster } from '@/components/ui/sonner';
import '@/App.css';
import './saas.css';
import '@/hooks/useTheme';
import ForgotPassword from '@/pages/ForgotPassword';
import ResetPassword from '@/pages/ResetPassword';
import SetupPassword from '@/pages/SetupPassword';
import { homePath, SessionProvider, useSession } from './session';
import { Loading } from './ui';
import { Locked, NotFound, Offline, Suspended, UnknownCompany } from './Stops';
import SignIn from './SignIn';

const Shell = lazy(() => import('./Shell'));
const HrHome = lazy(() => import('./hr/HrHome'));
const Employees = lazy(() => import('./hr/Employees'));
const Employee = lazy(() => import('./hr/Employee'));
const Attendance = lazy(() => import('./hr/Attendance'));
const Leave = lazy(() => import('./hr/Leave'));
const Salary = lazy(() => import('./hr/Salary'));
const HrSettings = lazy(() => import('./hr/HrSettings'));
const Logins = lazy(() => import('./hr/Logins'));
const Payslip = lazy(() => import('./hr/Payslip'));
const MySpace = lazy(() => import('./hr/MySpace'));
const Company = lazy(() => import('./Company'));
const Billing = lazy(() => import('./Billing'));
const Account = lazy(() => import('./Account'));
const Messages = lazy(() => import('./Messages'));
const PlatformSite = lazy(() => import('./platform/PlatformSite'));
// The full construction ERP, for a company that has every product.
const Erp = lazy(() => import('@/App'));
const ALL_PRODUCTS = 11;

const HR = ['super_admin', 'hr'];
const OWNER = ['super_admin'];

const FullLoading = () => <div className="flex min-h-screen items-center justify-center"><Loading /></div>;

/** Everything inside needs a login. */
function SignedIn() {
  const { user, site, isOwner } = useSession();
  const location = useLocation();
  if (!user) {
    const here = location.pathname + location.search;
    return <Navigate to={here === '/' ? '/login' : `/login?next=${encodeURIComponent(here)}`} replace />;
  }
  if (site.access === 'locked') return isOwner ? <Billing locked /> : <Locked />;
  return <Shell />;
}

/** Hides pages that the role or the company's plan does not have. The server refuses them too. */
function Allow({ product, roles }) {
  const { user, site } = useSession();
  if ((product && !site.modules.includes(product)) || (roles && !roles.includes(user.role))) return <NotFound />;
  return <Suspense fallback={<Loading />}><Outlet /></Suspense>;
}

function Home() {
  const { user, site } = useSession();
  return <Navigate to={homePath(user, site)} replace />;
}

function CompanySite() {
  return (
    <Routes>
      <Route path="/login" element={<SignIn />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/setup-password" element={<SetupPassword />} />
      <Route element={<SignedIn />}>
        <Route path="/" element={<Home />} />
        <Route element={<Allow product="hr" roles={HR} />}>
          <Route path="/hr" element={<HrHome />} />
          <Route path="/hr/employees" element={<Employees />} />
          <Route path="/hr/employees/:staffId" element={<Employee />} />
          <Route path="/hr/attendance" element={<Attendance />} />
          <Route path="/hr/leave" element={<Leave />} />
          <Route path="/hr/salary" element={<Salary />} />
          <Route path="/hr/settings" element={<HrSettings />} />
          <Route path="/hr/logins" element={<Logins />} />
        </Route>
        <Route element={<Allow product="hr" />}>
          <Route path="/me" element={<MySpace />} />
          <Route path="/me/:tab" element={<MySpace />} />
          <Route path="/payslip/:staffId/:year/:month" element={<Payslip />} />
        </Route>
        <Route element={<Allow roles={OWNER} />}>
          <Route path="/company" element={<Company />} />
          <Route path="/billing" element={<Billing />} />
        </Route>
        <Route element={<Allow />}>
          <Route path="/account" element={<Account />} />
          <Route path="/notifications" element={<Messages />} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}

function Site() {
  const { status, site } = useSession();
  if (status === 'loading') return <FullLoading />;
  if (status === 'unknown') return <UnknownCompany />;
  if (status === 'offline' || !site) return <Offline />;
  if (site.platform) return <BrowserRouter><PlatformSite /></BrowserRouter>;
  if (site.access === 'suspended') return <Suspended />;
  if (site.modules.length === ALL_PRODUCTS && site.access !== 'locked') return <Erp />;
  return <BrowserRouter><CompanySite /></BrowserRouter>;
}

export default function SaasApp() {
  return (
    <SessionProvider>
      <Suspense fallback={<FullLoading />}><Site /></Suspense>
      <Toaster position="top-center" closeButton richColors />
    </SessionProvider>
  );
}
