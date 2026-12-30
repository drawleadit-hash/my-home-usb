/** The free trial of a company: a reminder while it runs, and the page people see when it has ended. */
import axios from 'axios';
import { Clock } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { AuthLayout } from '@/components/AuthLayout';
import { openApp } from '@/lib/company';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const dayText = (moment) => new Date(moment).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });

/** In the header. Only the Super Admin sees it: the trial is theirs to continue. */
export function TrialChip({ user }) {
  const company = user?.company;
  if (user?.role !== 'super_admin' || company?.status !== 'trial') return null;
  const days = company.days_left;
  return (
    <span
      className={`hidden items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset md:inline-flex ${days <= 7
        ? 'bg-amber-50 text-amber-900 ring-amber-200 dark:bg-amber-950/30 dark:text-amber-200 dark:ring-amber-900/60'
        : 'bg-muted text-muted-foreground ring-border'}`}
      title={`Your free trial ends on ${dayText(company.trial_ends_at)}. Contact Drawlead to continue after that.`}
      data-testid="trial-chip"
    >
      <Clock className="h-3.5 w-3.5" /> Trial: {days} {days === 1 ? 'day' : 'days'} left
    </span>
  );
}

/** Instead of every page, when the trial has ended or Drawlead switched the company off. */
export function CompanyLocked({ user }) {
  const { company } = user;
  const over = company.status === 'trial_over';
  const signOut = async () => {
    try { await axios.post(`${API}/auth/logout`); } catch { /* signed out here anyway */ }
    openApp('/login');
  };
  return (
    <AuthLayout>
      <div data-testid="company-locked">
        <h1 className="text-[28px] font-semibold leading-tight tracking-tight text-foreground">{over ? 'Your free trial has ended' : 'This account is not active'}</h1>
        <p className="mt-3 text-sm text-muted-foreground">
          {over && <>The free trial of {company.name} ended on {dayText(company.trial_ends_at)}. </>}
          All your data is kept.
        </p>
        <p className="mt-2 text-sm text-muted-foreground">
          {user.role === 'super_admin' ? 'Contact Drawlead to continue.' : 'Ask your Super Admin to contact Drawlead.'}
        </p>
        <Button variant="outline" onClick={signOut} className="mt-7 h-11 rounded-xl" data-testid="locked-sign-out">Sign out</Button>
      </div>
    </AuthLayout>
  );
}
