import { useState, useEffect } from 'react';
import axios from 'axios';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { AppHeader } from '../components/AppHeader';
import { LineChart, BarChart3, CalendarClock, FolderKanban, Banknote, Wallet, Zap, CreditCard } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import PaymentModesPanel from '../components/PaymentModesPanel';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// Each tab hosts the existing page in an iframe with `?embedded=1` so the
// inner page suppresses its own AppHeader (set per-page wherever supported).
// Iframe sandbox keeps cookies/auth flowing on same origin.
const TABS = [
  { value: 'accounts',  label: 'Accounts',         icon: BarChart3,    src: '/accounts-board?tab=cashbook&embedded=1&navRole=accountant' },
  { value: 'payments',  label: 'Payment Schedule', icon: CalendarClock, src: '/payment-schedule?embedded=1' },
  { value: 'labour',    label: 'Labour Payments',  icon: Banknote,      src: '/labour-payments?embedded=1' },
  { value: 'projects',  label: 'Project Wise',     icon: FolderKanban,  src: '/accounts-board?tab=projects&embedded=1&navRole=accountant' },
  { value: 'projection', label: 'Projection',      icon: LineChart,     src: null },
  { value: 'cashflow',   label: 'Cashflow Engine',  icon: Wallet,        src: '/cashflow-engine?embedded=1' },
];

export default function FinanceBoard() {
  const [user, setUser] = useState(null);
  const [active, setActive] = useState('accounts');
  const [modesOpen, setModesOpen] = useState(false);

  useEffect(() => {
    axios.get(`${API}/auth/me`)
      .then(r => setUser(r.data))
      .catch(() => { window.location.href = '/login'; });
  }, []);

  return (
    <div className="min-h-screen bg-gray-50 flex flex-col" data-testid="finance-board">
      <AppHeader user={user} headerActions={
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            className="h-10 px-3 sm:px-4"
            onClick={() => setModesOpen(true)}
            title="Payment Modes"
            aria-label="Payment Modes"
            data-testid="finance-payment-modes-btn"
          >
            <CreditCard className="h-4 w-4" /> <span className="hidden sm:inline">Payment Modes</span>
          </Button>
          <Link to="/cashflow-engine">
            <Button className="h-10 px-3 shadow-brand sm:px-4" title="Cashflow Engine" aria-label="Cashflow Engine" data-testid="finance-cashflow-engine-btn">
              <Zap className="h-4 w-4" /> <span className="hidden sm:inline">Cashflow Engine</span>
            </Button>
          </Link>
        </div>
      } />
      <PaymentModesPanel open={modesOpen} onOpenChange={setModesOpen} />

      <Tabs value={active} onValueChange={setActive} className="flex-1 flex flex-col">
        <div className="bg-background border-b border-border px-4 lg:px-8">
          <TabsList className="w-full justify-start overflow-x-auto py-2.5 scrollbar-hide" data-testid="finance-board-tabs">
            {TABS.map(t => (
              <TabsTrigger
                key={t.value}
                value={t.value}
                data-testid={`fb-tab-${t.value}`}

              >
                <t.icon className="h-4 w-4" />
                {t.label}
              </TabsTrigger>
            ))}
          </TabsList>
        </div>

        {TABS.map(t => (
          <TabsContent key={t.value} value={t.value} className="flex-1 m-0 p-0">
            {t.src ? (
              <iframe
                title={t.label}
                src={t.src}
                data-testid={`fb-frame-${t.value}`}
                className="w-full border-0 h-[calc(100vh-116px)] lg:h-[calc(100vh-136px)]"
              />
            ) : (
              <div data-testid="fb-projection-placeholder" className="h-[60vh] flex flex-col items-center justify-center text-center px-4">
                <LineChart className="h-12 w-12 text-gray-300 mb-3" />
                <h3 className="text-base font-semibold text-gray-700">Projection</h3>
                <p className="text-sm text-gray-500 mt-1 max-w-md">
                  Cash-flow projections, forecast vs. actuals, and runway analysis will appear here. Coming soon.
                </p>
              </div>
            )}
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
