/**
 * The public site at construction.drawlead.com/landingpage.
 * It has no login of its own: plan-specific trial buttons open the Sales product with
 * the chosen plan, while general trial links jump to pricing on this page.
 */
import { useEffect, useState } from 'react';
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation, useParams } from 'react-router-dom';
import axios from 'axios';
import {
  ArrowRight, Check, ChevronRight, CircleCheck, ClipboardList, GripVertical, LayoutDashboard, Menu, Wand2, X,
} from 'lucide-react';
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from '@/components/ui/accordion';
import { AuthBackdrop } from '@/components/AuthLayout';
import { AppMark } from '@/components/BrandMark';
import { useBranding } from '@/hooks/useBranding';
import { cn } from '@/lib/utils';
import {
  BENEFITS, FAQ, FEATURES, HOW_TO, LOGIN_URL, PLAN_FEATURES, PLANS, POPULAR, POSTS, STEPS, signupUrl,
} from './content';
import './landing.css';

export const LANDING_BASE = '/landingpage';
const server = process.env.NODE_ENV === 'production' ? '' : process.env.REACT_APP_BACKEND_URL || '';
const rupees = (n) => `₹${Number(n).toLocaleString('en-IN')}`;
const day = (iso) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });
const WRAP = 'mx-auto w-full max-w-6xl px-5 sm:px-8';
const BRICK_BTN = 'inline-flex items-center justify-center gap-2 rounded-xl bg-[#B14E2F] px-5 py-3 text-sm font-semibold text-white shadow-brand transition hover:bg-[#93402a] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B14E2F] focus-visible:ring-offset-2';
const GHOST_BTN = 'inline-flex items-center justify-center gap-2 rounded-xl border border-white/15 bg-white/[0.04] px-5 py-3 text-sm font-semibold text-white transition hover:bg-white/[0.09] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/60';

function usePageTitle(title) {
  useEffect(() => { document.title = title ? `${title} | Drawlead Construction Sales` : 'Drawlead Construction Sales: CRM for builders'; }, [title]);
}

/** Prices from the server, so the site and the product never disagree. */
function usePlans() {
  const [state, setState] = useState({ plans: PLANS, days: 30 });
  useEffect(() => {
    let live = true;
    axios.get(`${server}/api/pre-sale/plans`).then(({ data }) => {
      if (live && data?.plans?.length) setState({ plans: data.plans, days: data.trial_days || 30 });
    }).catch(() => {});
    return () => { live = false; };
  }, []);
  return state;
}

function Logo({ dark }) {
  const branding = useBranding();
  return (
    <Link to="/" className="flex items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B14E2F]">
      <AppMark branding={branding} className="h-9 w-9 shrink-0" />
      <span className="leading-tight">
        <span className={cn('block text-base font-bold tracking-tight', dark ? 'text-white' : 'text-foreground')}>Drawlead</span>
        <span className={cn('block text-xs', dark ? 'text-white/50' : 'text-muted-foreground')}>Construction Sales</span>
      </span>
    </Link>
  );
}

const NAV = [['/', 'Home'], ['/how-to-use', 'How to Use'], ['/#pricing', 'Pricing'], ['/blog', 'Blog']];

function Header() {
  const [open, setOpen] = useState(false);
  const [solid, setSolid] = useState(false);
  const { pathname, hash } = useLocation();
  useEffect(() => setOpen(false), [pathname, hash]);
  useEffect(() => {
    const on = () => setSolid(window.scrollY > 24);
    on();
    window.addEventListener('scroll', on, { passive: true });
    return () => window.removeEventListener('scroll', on);
  }, []);
  const link = ({ isActive }) => cn('rounded-lg px-3 py-2 text-sm font-medium transition', isActive ? 'text-white' : 'text-white/65 hover:text-white');
  return (
    <header className={cn('fixed inset-x-0 top-0 z-40 transition', solid || open ? 'border-b border-white/10 bg-ink-950/85 backdrop-blur-xl' : 'bg-transparent')}>
      <div className={cn(WRAP, 'flex h-16 items-center justify-between gap-4')}>
        <Logo dark />
        <nav className="hidden items-center gap-1 md:flex" aria-label="Main">
          {NAV.map(([to, label]) => <NavLink key={to} to={to} end={to === '/' || to === '/#pricing'} className={link}>{label}</NavLink>)}
        </nav>
        <div className="hidden items-center gap-2 md:flex">
          <a href={LOGIN_URL} className="rounded-lg px-3 py-2 text-sm font-medium text-white/80 hover:text-white" data-testid="landing-login">Login</a>
          <Link to="/#pricing" className={cn(BRICK_BTN, 'py-2.5')} data-testid="landing-trial">Start Free Trial</Link>
        </div>
        <button type="button" className="rounded-lg p-2 text-white md:hidden" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label={open ? 'Close menu' : 'Open menu'}>
          {open ? <X className="h-6 w-6" /> : <Menu className="h-6 w-6" />}
        </button>
      </div>
      {open && (
        <nav className={cn(WRAP, 'space-y-1 pb-5 md:hidden')} aria-label="Main">
          {NAV.map(([to, label]) => <NavLink key={to} to={to} end={to === '/' || to === '/#pricing'} className={({ isActive }) => cn(link({ isActive }), 'block text-base')}>{label}</NavLink>)}
          <a href={LOGIN_URL} className="block rounded-lg px-3 py-2 text-base font-medium text-white/80">Login</a>
          <Link to="/#pricing" className={cn(BRICK_BTN, 'mt-2 w-full')}>Start Free Trial</Link>
        </nav>
      )}
    </header>
  );
}

function Footer() {
  return (
    <footer className="relative overflow-hidden bg-ink-950 text-white">
      <div className={cn(WRAP, 'grid gap-10 py-14 md:grid-cols-[1.4fr_1fr_1fr]')}>
        <div className="max-w-sm space-y-4">
          <Logo dark />
          <p className="text-sm text-white/55">The sales CRM made for builders: from the first call to the onboarded project.</p>
        </div>
        <div>
          <p className="text-sm font-semibold">Product</p>
          <ul className="mt-3 space-y-2 text-sm text-white/60">
            {NAV.map(([to, label]) => <li key={to}><Link to={to} className="hover:text-white">{label}</Link></li>)}
          </ul>
        </div>
        <div>
          <p className="text-sm font-semibold">Account</p>
          <ul className="mt-3 space-y-2 text-sm text-white/60">
            <li><a href={LOGIN_URL} className="hover:text-white">Login</a></li>
            <li><Link to="/#pricing" className="hover:text-white">Start Free Trial</Link></li>
          </ul>
        </div>
      </div>
      <div className="border-t border-white/10">
        <p className={cn(WRAP, 'py-6 text-xs text-white/40')}>© {new Date().getFullYear()} Drawlead</p>
      </div>
    </footer>
  );
}

/** The dark band at the top of every page, in the look of the sign-in screen. */
function DarkBand({ children, className }) {
  return (
    <section className={cn('relative overflow-hidden bg-ink-950 pt-16 text-white', className)}>
      <AuthBackdrop />
      <div className="relative">{children}</div>
    </section>
  );
}

function Pill({ children, dark = true }) {
  return (
    <p className={cn('inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium',
      dark ? 'border border-white/10 bg-white/[0.04] text-brand-300' : 'bg-brand-50 text-primary-strong ring-1 ring-inset ring-brand-200/70')}>
      <span className="h-1.5 w-1.5 rounded-full bg-primary" /> {children}
    </p>
  );
}

function Heading({ pill, title, about, center = true }) {
  return (
    <div className={cn('max-w-2xl', center && 'mx-auto text-center')}>
      {pill && <Pill dark={false}>{pill}</Pill>}
      <h2 className="mt-4 text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h2>
      {about && <p className="mt-3 text-base text-muted-foreground">{about}</p>}
    </div>
  );
}

// ==================== Product pictures, drawn in HTML ====================

const BOARD = [
  ['New Lead', '#64748b', [['Karthik R.', 'Villa · 2,400 sq ft', 'Hot'], ['Meena S.', 'New house · 1,600 sq ft', 'Warm']]],
  ['Follow-up', '#d97706', [['Arun P.', 'Renovation', 'Warm']]],
  ['Appointment Booked', '#B14E2F', [['Divya K.', 'Apartment · G+3', 'Hot'], ['Rahul M.', 'Villa · 3,100 sq ft', 'Hot']]],
];
const TONE = { Hot: 'bg-[#B14E2F]/15 text-[#e08a6c]', Warm: 'bg-amber-500/15 text-amber-300' };

function PipelinePicture() {
  return (
    <div className="grid grid-cols-3 gap-3">
      {BOARD.map(([stage, color, cards]) => (
        <div key={stage} className="rounded-xl bg-white/[0.04] p-2.5 ring-1 ring-inset ring-white/10">
          <p className="mb-2 flex items-center gap-1.5 truncate text-[11px] font-semibold text-white/80"><span className="h-2 w-2 shrink-0 rounded-full" style={{ background: color }} />{stage}</p>
          <div className="space-y-2">
            {cards.map(([name, what, tone]) => (
              <div key={name} className="rounded-lg bg-white/[0.07] p-2.5">
                <p className="truncate text-xs font-semibold text-white">{name}</p>
                <p className="truncate text-[10px] text-white/50">{what}</p>
                <span className={cn('mt-1.5 inline-block rounded-full px-1.5 py-0.5 text-[9px] font-semibold', TONE[tone])}>{tone}</span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function DashboardPicture({ light }) {
  const tile = light ? 'bg-white ring-border' : 'bg-white/[0.05] ring-white/10';
  const muted = light ? 'text-muted-foreground' : 'text-white/50';
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-3 gap-3">
        {[['Open leads', '128'], ['Visits this week', '14'], ['Won this month', '₹2.4 Cr']].map(([k, v]) => (
          <div key={k} className={cn('rounded-xl p-3 ring-1 ring-inset', tile)}>
            <p className={cn('text-[10px] font-medium', muted)}>{k}</p>
            <p className="mt-1 text-lg font-semibold tracking-tight">{v}</p>
          </div>
        ))}
      </div>
      <div className={cn('rounded-xl p-3 ring-1 ring-inset', tile)}>
        <p className={cn('text-[10px] font-medium', muted)}>Leads by stage</p>
        <div className="mt-3 flex h-24 items-end gap-2">
          {[78, 54, 66, 40, 30, 22, 14].map((h, i) => (
            <div key={i} className="flex-1 rounded-t-md" style={{ height: `${h}%`, background: `rgba(177,78,47,${0.35 + i * 0.09})` }} />
          ))}
        </div>
      </div>
    </div>
  );
}

const SECTIONS = [['Dashboard', true], ['Pre-sale leads', true], ['Sale leads', true], ['Follow-ups', true], ['Site visits', false], ['Quotations', false]];

function CreationPicture({ light }) {
  const card = light ? 'bg-white ring-border' : 'bg-white/[0.05] ring-white/10';
  return (
    <div className="grid grid-cols-2 gap-2.5">
      {SECTIONS.map(([name, on], i) => (
        <div key={name} className={cn('flex items-center gap-2 rounded-xl p-2.5 ring-1 ring-inset', card, i === 1 && 'ring-2 ring-[#B14E2F]')}>
          <GripVertical className={cn('h-3.5 w-3.5 shrink-0', light ? 'text-muted-foreground' : 'text-white/30')} />
          <span className="min-w-0 flex-1 truncate text-xs font-semibold">{name}</span>
          <span className={cn('flex h-4 w-7 shrink-0 items-center rounded-full p-0.5 transition', on ? 'justify-end bg-[#B14E2F]' : light ? 'bg-ink-200' : 'bg-white/15')}>
            <span className="h-3 w-3 rounded-full bg-white" />
          </span>
        </div>
      ))}
    </div>
  );
}

function Window({ title, children, className }) {
  return (
    <div className={cn('overflow-hidden rounded-2xl bg-ink-900/90 shadow-2xl ring-1 ring-white/10 backdrop-blur', className)}>
      <div className="flex items-center gap-1.5 border-b border-white/10 px-4 py-2.5">
        {['#ef4444', '#f59e0b', '#22c55e'].map((c) => <span key={c} className="h-2.5 w-2.5 rounded-full opacity-70" style={{ background: c }} />)}
        <span className="ml-2 truncate text-[11px] text-white/45">{title}</span>
      </div>
      <div className="p-4 text-white">{children}</div>
    </div>
  );
}

// ==================== Parts of the pages ====================

function PlanCards() {
  const { plans, days } = usePlans();
  return (
    <div className="grid gap-5 md:grid-cols-3">
      {plans.map((plan) => {
        const popular = plan.key === POPULAR;
        return (
          <section key={plan.key} data-testid={`landing-plan-${plan.key}`}
            className={cn('relative flex flex-col rounded-2xl p-7 transition hover:-translate-y-1',
              popular ? 'bg-ink-950 text-white shadow-2xl ring-1 ring-[#B14E2F]/60' : 'bg-card shadow-sm ring-1 ring-border hover:shadow-lg')}>
            {popular && <span className="absolute -top-3 left-7 rounded-full bg-[#B14E2F] px-3 py-1 text-xs font-semibold text-white">Most popular</span>}
            <h3 className="text-lg font-semibold">{plan.name}</h3>
            <p className={cn('mt-1 text-sm', popular ? 'text-white/60' : 'text-muted-foreground')}>{plan.about}</p>
            <p className="mt-6"><span className="text-4xl font-semibold tracking-tight">{rupees(plan.price)}</span><span className={cn('text-sm', popular ? 'text-white/60' : 'text-muted-foreground')}> / month</span></p>
            <p className={cn('mt-1 text-xs', popular ? 'text-white/50' : 'text-muted-foreground')}>Billed monthly · plus GST</p>
            <p className={cn('mt-5 rounded-lg px-3 py-2 text-sm font-medium', popular ? 'bg-white/[0.06]' : 'bg-muted')}>
              {plan.users ? `Up to ${plan.users} active logins` : 'Unlimited logins'}
            </p>
            <ul className="mt-5 flex-1 space-y-2.5 text-sm">
              {(PLAN_FEATURES[plan.key] || []).map((f) => (
                <li key={f} className="flex gap-2.5"><Check className={cn('mt-0.5 h-4 w-4 shrink-0', popular ? 'text-brand-300' : 'text-primary-strong')} aria-hidden="true" />{f}</li>
              ))}
            </ul>
            <a href={`${LOGIN_URL}?plan=${encodeURIComponent(plan.key)}`} className={cn(BRICK_BTN, 'mt-7 w-full', !popular && 'bg-ink-950 shadow-none hover:bg-ink-800')} data-testid={`landing-try-${plan.key}`}>
              Start {days}-day free trial <ArrowRight className="h-4 w-4" />
            </a>
          </section>
        );
      })}
    </div>
  );
}

function Faq() {
  return (
    <Accordion type="single" collapsible className="mx-auto max-w-3xl">
      {FAQ.map(([q, a]) => (
        <AccordionItem key={q} value={q}>
          <AccordionTrigger className="text-left text-base font-semibold">{q}</AccordionTrigger>
          <AccordionContent className="text-base text-muted-foreground">{a}</AccordionContent>
        </AccordionItem>
      ))}
    </Accordion>
  );
}

function PostCard({ post }) {
  return (
    <Link to={`/blog/${post.slug}`} className="group flex flex-col rounded-2xl bg-card p-6 ring-1 ring-border transition hover:-translate-y-1 hover:shadow-lg">
      <p className="text-xs font-medium text-muted-foreground">{day(post.date)} · {post.minutes} min read</p>
      <h3 className="mt-3 text-lg font-semibold leading-snug group-hover:text-primary-strong">{post.title}</h3>
      <p className="mt-2 flex-1 text-sm text-muted-foreground">{post.summary}</p>
      <span className="mt-5 inline-flex items-center gap-1 text-sm font-semibold text-primary-strong">Read <ChevronRight className="h-4 w-4 transition group-hover:translate-x-0.5" /></span>
    </Link>
  );
}

function TrialBand() {
  return (
    <section className="px-5 pb-20 sm:px-8">
      <div className="relative mx-auto max-w-6xl overflow-hidden rounded-3xl bg-ink-950 px-8 py-14 text-white sm:px-14">
        <AuthBackdrop />
        <div className="relative flex flex-col items-start justify-between gap-8 md:flex-row md:items-center">
          <div className="max-w-xl">
            <h2 className="text-3xl font-semibold tracking-tight">Your next project is in today’s enquiries.</h2>
            <p className="mt-3 text-white/60">Try every feature free for 30 days. No card, no setup fee.</p>
          </div>
          <Link to="/#pricing" className={BRICK_BTN}>Start Free Trial <ArrowRight className="h-4 w-4" /></Link>
        </div>
      </div>
    </section>
  );
}

// ==================== Pages ====================

function Home() {
  usePageTitle('');
  const [view, setView] = useState('pipeline');
  const VIEWS = { pipeline: ['Pipeline', ClipboardList, <PipelinePicture key="p" />], dashboard: ['Dashboard', LayoutDashboard, <DashboardPicture key="d" />], creation: ['Creation', Wand2, <CreationPicture key="c" />] };
  return (
    <>
      <DarkBand>
        <div className={cn(WRAP, 'grid items-center gap-14 pb-24 pt-16 lg:grid-cols-[1.05fr_1fr] lg:pt-24')}>
          <div>
            <div className="landing-rise"><Pill>Construction sales, end to end</Pill></div>
            <h1 className="landing-rise landing-rise-2 mt-6 text-4xl font-semibold leading-[1.08] tracking-tight sm:text-5xl xl:text-[56px]">
              Every enquiry, site visit and deal — <span className="text-brand-400">in one place.</span>
            </h1>
            <p className="landing-rise landing-rise-3 mt-6 max-w-lg text-lg text-white/60">
              The sales CRM made for builders. Track leads from the first call to the onboarded project, and shape the whole workspace to the way your team sells.
            </p>
            <div className="landing-rise landing-rise-3 mt-9 flex flex-wrap gap-3">
              <Link to="/#pricing" className={BRICK_BTN}>Start Free Trial <ArrowRight className="h-4 w-4" /></Link>
              <Link to="/how-to-use" className={GHOST_BTN}>See how it works</Link>
            </div>
            <p className="mt-5 flex items-center gap-2 text-sm text-white/45"><CircleCheck className="h-4 w-4 text-brand-300" /> 30 days free · no card needed</p>
          </div>
          <div className="relative">
            <Window title="Pre-sale pipeline" className="landing-float"><PipelinePicture /></Window>
            <Window title="Creation" className="landing-float-slow absolute -bottom-14 -left-6 hidden w-72 sm:block"><CreationPicture /></Window>
          </div>
        </div>
      </DarkBand>

      <section className={cn(WRAP, 'py-24')} id="features">
        <Heading pill="Features" title="Built around how builders sell" about="Everything from the telecaller’s first call to the accountant’s approval." />
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(([Icon, title, text]) => (
            <div key={title} className="group rounded-2xl bg-card p-6 ring-1 ring-border transition hover:-translate-y-1 hover:shadow-lg">
              <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand-50 text-primary-strong ring-1 ring-inset ring-brand-200/70 transition group-hover:bg-[#B14E2F] group-hover:text-white"><Icon className="h-5 w-5" /></span>
              <h3 className="mt-5 font-semibold">{title}</h3>
              <p className="mt-2 text-sm text-muted-foreground">{text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="bg-muted/50 py-24">
        <div className={WRAP}>
          <Heading pill="How it works" title="Up and running in one afternoon" />
          <ol className="mt-14 grid gap-6 md:grid-cols-4">
            {STEPS.map(([Icon, title, text], i) => (
              <li key={title} className="relative rounded-2xl bg-card p-6 ring-1 ring-border">
                <span className="text-xs font-semibold text-primary-strong">Step {i + 1}</span>
                <Icon className="mt-4 h-6 w-6 text-foreground" />
                <h3 className="mt-3 font-semibold">{title}</h3>
                <p className="mt-2 text-sm text-muted-foreground">{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <DarkBand className="pt-0">
        <div className={cn(WRAP, 'grid gap-14 py-24 lg:grid-cols-2 lg:items-center')}>
          <div>
            <Pill>Why builders switch</Pill>
            <h2 className="mt-5 text-3xl font-semibold tracking-tight sm:text-4xl">Fewer lost enquiries. <span className="text-brand-400">More onboarded projects.</span></h2>
            <dl className="mt-10 space-y-7">
              {BENEFITS.map(([title, text]) => (
                <div key={title} className="flex gap-4">
                  <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/[0.06] ring-1 ring-inset ring-white/10"><Check className="h-4 w-4 text-brand-300" /></span>
                  <div><dt className="font-semibold">{title}</dt><dd className="mt-1 text-sm text-white/55">{text}</dd></div>
                </div>
              ))}
            </dl>
          </div>
          <Window title="Dashboard"><DashboardPicture /></Window>
        </div>
      </DarkBand>

      <section className={cn(WRAP, 'py-24')}>
        <Heading pill="Product tour" title="See the product" about="The same screens your team will use every day." />
        <div className="mt-10 flex justify-center gap-2" role="tablist" aria-label="Screens">
          {Object.entries(VIEWS).map(([key, [label, Icon]]) => (
            <button key={key} type="button" role="tab" aria-selected={view === key} onClick={() => setView(key)}
              className={cn('inline-flex items-center gap-2 rounded-full px-4 py-2 text-sm font-semibold transition',
                view === key ? 'bg-ink-950 text-white shadow-lg' : 'bg-muted text-muted-foreground hover:text-foreground')}>
              <Icon className="h-4 w-4" /> {label}
            </button>
          ))}
        </div>
        <div className="relative mx-auto mt-8 max-w-3xl overflow-hidden rounded-3xl bg-ink-950 p-6 sm:p-10">
          <AuthBackdrop />
          <Window title={VIEWS[view][0]} className="relative">{VIEWS[view][2]}</Window>
        </div>
      </section>

      <section className="scroll-mt-20 bg-muted/50 py-24" id="pricing">
        <div className={WRAP}>
          <Heading pill="Pricing" title="Simple plans. Every feature in each." about="Start free for 30 days, then pay monthly. Plans differ only in how many people can sign in." />
          <div className="mt-14"><PlanCards /></div>
        </div>
      </section>

      <section className={cn(WRAP, 'py-24')}>
        <Heading pill="FAQ" title="Questions builders ask us" />
        <div className="mt-10"><Faq /></div>
      </section>

      <section className={cn(WRAP, 'pb-24')}>
        <div className="flex items-end justify-between gap-4">
          <Heading pill="Blog" title="Latest from the blog" center={false} />
          <Link to="/blog" className="hidden shrink-0 items-center gap-1 text-sm font-semibold text-primary-strong sm:inline-flex">All posts <ChevronRight className="h-4 w-4" /></Link>
        </div>
        <div className="mt-10 grid gap-5 md:grid-cols-3">{POSTS.map((p) => <PostCard key={p.slug} post={p} />)}</div>
      </section>
      <TrialBand />
    </>
  );
}

function PageTop({ pill, title, about }) {
  return (
    <DarkBand>
      <div className={cn(WRAP, 'pb-20 pt-16 text-center')}>
        <Pill>{pill}</Pill>
        <h1 className="mx-auto mt-5 max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">{title}</h1>
        {about && <p className="mx-auto mt-4 max-w-xl text-lg text-white/60">{about}</p>}
      </div>
    </DarkBand>
  );
}

function HowToUse() {
  usePageTitle('How to Use');
  return (
    <>
      <PageTop pill="How to Use" title={<>From sign-up to your first deal, <span className="text-brand-400">step by step.</span></>} about="Five short steps. Most teams finish the first three on day one." />
      <section className={cn(WRAP, 'max-w-4xl py-20')}>
        <ol className="relative space-y-6 border-l border-border pl-8 sm:pl-12">
          {HOW_TO.map(({ title, icon: Icon, points }, i) => (
            <li key={title} className="relative">
              <span className="absolute -left-[3.05rem] flex h-10 w-10 items-center justify-center rounded-xl bg-ink-950 text-white ring-4 ring-background sm:-left-[4.3rem]"><Icon className="h-5 w-5" /></span>
              <div className="rounded-2xl bg-card p-6 ring-1 ring-border">
                <p className="text-xs font-semibold text-primary-strong">Step {i + 1}</p>
                <h2 className="mt-1 text-xl font-semibold">{title}</h2>
                <ul className="mt-4 space-y-2.5">
                  {points.map((p) => <li key={p} className="flex gap-2.5 text-muted-foreground"><Check className="mt-1 h-4 w-4 shrink-0 text-primary-strong" />{p}</li>)}
                </ul>
                {i === 1 && <div className="mt-6 rounded-xl bg-muted/60 p-4"><CreationPicture light /></div>}
              </div>
            </li>
          ))}
        </ol>
      </section>
      <TrialBand />
    </>
  );
}

function Pricing() {
  usePageTitle('Pricing');
  return (
    <>
      <PageTop pill="Pricing" title={<>Start free. <span className="text-brand-400">Grow when you are ready.</span></>} about="30 days free on any plan. No card needed to start." />
      <section className={cn(WRAP, '-mt-10 pb-20')}><PlanCards /></section>
      <section className={cn(WRAP, 'pb-24')}>
        <Heading title="Pricing questions" />
        <div className="mt-8"><Faq /></div>
      </section>
      <TrialBand />
    </>
  );
}

function Blog() {
  usePageTitle('Blog');
  return (
    <>
      <PageTop pill="Blog" title="Ideas for construction sales teams" about="Short, practical notes on leads, follow-ups and closing projects." />
      <section className={cn(WRAP, 'py-20')}><div className="grid gap-5 md:grid-cols-3">{POSTS.map((p) => <PostCard key={p.slug} post={p} />)}</div></section>
      <TrialBand />
    </>
  );
}

function Post() {
  const { slug } = useParams();
  const post = POSTS.find((p) => p.slug === slug);
  usePageTitle(post?.title || 'Post not found');
  if (!post) {
    return <PageTop pill="Blog" title="This post was not found" about={<Link to="/blog" className="underline">See all posts</Link>} />;
  }
  return (
    <>
      <PageTop pill={`${day(post.date)} · ${post.minutes} min read`} title={post.title} about={post.summary} />
      <article className={cn(WRAP, 'landing-prose max-w-2xl py-16 text-lg text-foreground/85')}>
        {post.body.map((p) => <p key={p.slice(0, 40)}>{p}</p>)}
        <p><Link to="/blog" className="font-semibold text-primary-strong">← All posts</Link></p>
      </article>
      <TrialBand />
    </>
  );
}

function ToTop() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      if (hash) {
        document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      } else {
        window.scrollTo(0, 0);
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pathname, hash]);
  return null;
}

export default function LandingApp() {
  return (
    <BrowserRouter basename={LANDING_BASE}>
      <ToTop />
      <div className="landing min-h-screen bg-background text-foreground">
        <Header />
        <main>
          <Routes>
            <Route index element={<Home />} />
            <Route path="/how-to-use" element={<HowToUse />} />
            <Route path="/pricing" element={<Pricing />} />
            <Route path="/blog" element={<Blog />} />
            <Route path="/blog/:slug" element={<Post />} />
            <Route path="*" element={<Home />} />
          </Routes>
        </main>
        <Footer />
      </div>
    </BrowserRouter>
  );
}
