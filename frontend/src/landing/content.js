/** Words of the public site. Prices come from the server (/api/pre-sale/plans); PLANS is only the fallback. */
import {
  BarChart3, CalendarClock, ClipboardList, Contact, FileSignature, Layers3, MapPin, ShieldCheck, Sparkles, Users, Wand2, Workflow,
} from 'lucide-react';

const local = ['localhost', '127.0.0.1'].includes(window.location.hostname);
/** The Sales product. Its own sign-up and sign-in pages are used: the site has no login of its own. */
export const APP = process.env.REACT_APP_PRESALE_URL || (local ? '/pre-sale' : 'https://construction.drawlead.com/pre-sale');
export const signupUrl = (plan) => `${APP}/signup${plan ? `?plan=${encodeURIComponent(plan)}` : ''}`;
export const LOGIN_URL = `${APP}/login`;

export const PLANS = [
  { key: 'starter', name: 'Starter', price: 999, users: 3, about: 'For a small team starting with leads and quotations.' },
  { key: 'growth', name: 'Growth', price: 2499, users: 10, about: 'For a growing sales team with estimators and managers.' },
  { key: 'business', name: 'Business', price: 4999, users: null, about: 'For larger companies: as many logins as you need.' },
];
export const POPULAR = 'growth';
export const PLAN_FEATURES = {
  starter: ['Pre-sale and Sale pipelines', 'Follow-ups and site visits', 'Custom lead fields', 'Creation workspace builder', 'Reports and audit log'],
  growth: ['Everything in Starter', 'Roles and permissions for each team', 'Custom pipeline stages and colours', 'Estimates, proposals and quotations', 'Priority email support'],
  business: ['Everything in Growth', 'Unlimited logins', 'Workspace versions and restore', 'Onboarding call with our team', 'Phone support'],
};

export const FEATURES = [
  [ClipboardList, 'Two pipelines, one lead', 'Pre-sale calls run until the appointment; the Sale pipeline takes it to Deal Close and accountant approval.'],
  [CalendarClock, 'Follow-ups that happen', 'Every call, WhatsApp and meeting is planned with a time and an owner, and overdue ones stand out.'],
  [MapPin, 'Site and office visits', 'Plan land visits and project visits, record what the client saw and what they want next.'],
  [FileSignature, 'Estimates to quotations', 'Turn requirements into a BOQ, then send proposals and quotations as branded PDFs.'],
  [BarChart3, 'Reports that show what wins', 'Funnel, sources, lost reasons and each person’s numbers, for any period.'],
  [Wand2, 'Creation: your own workspace', 'Rename sections, design your pipeline stages, add fields and switch modules on or off, without code.'],
];

export const STEPS = [
  [Sparkles, 'Start your free trial', 'Choose a plan and open your company account with your phone number. No card needed.'],
  [Layers3, 'Shape it in Creation', 'Pick the sections you need, rename them, set your stages and fields, preview and generate.'],
  [Users, 'Bring your team', 'Add telecallers, sales managers and accountants. Each sees only what their role allows.'],
  [Workflow, 'Close more projects', 'Every enquiry moves stage by stage, with follow-ups on time, until the project is onboarded.'],
];

export const BENEFITS = [
  ['No enquiry is lost', 'Leads from calls, walk-ins, Facebook and referrals land in one list, with an owner and a next step.'],
  ['Made for how builders sell', 'RNR, package details, land visits, our-projects visits, RE planning and accountant approval are built in.'],
  ['Your words, your stages', 'Every company sells differently. Creation lets you rename and reorder everything without losing data.'],
  ['Data that stays yours', 'Each company has its own database. Switching a section off hides it; nothing is deleted.'],
];

export const HOW_TO = [
  { title: 'Open your account', icon: Contact, points: [
    'Choose a plan on the Pricing page and press Start Free Trial.',
    'Enter your name, phone number, business name and a password.',
    'Your company gets its own address, for example construction.drawlead.com/pre-sale/your-company.'] },
  { title: 'Design your workspace in Creation', icon: Wand2, points: [
    'Open Creation from the menu. Every section of the product appears as a card.',
    'Switch sections on or off, rename them and drag them into the order your team works.',
    'Open a section to set its fields, stages, colours or options. The preview updates as you go.',
    'Press Generate workspace. Your menu and pages change for everyone at once.'] },
  { title: 'Add your team', icon: Users, points: [
    'Go to People and add each person with their mobile number and role.',
    'Set what each role may see and do in Settings.'] },
  { title: 'Work your leads', icon: ClipboardList, points: [
    'Add a lead, or let your team add them as calls come in.',
    'Move it from stage to stage; plan follow-ups and site visits from the lead.',
    'When it is time, send it to Sale. Deal Close records the amount and the accountant approves.'] },
  { title: 'Change anything, anytime', icon: ShieldCheck, points: [
    'Come back to Creation whenever your process changes.',
    'Every generated version is saved. Restore an earlier one with one click.'] },
];

export const FAQ = [
  ['Do I need a card to start the free trial?', 'No. The trial is free for 30 days and needs no payment details. At the end of the trial, contact us to continue on your plan.'],
  ['What happens to my data when the trial ends?', 'Nothing is deleted. Your team sees a short notice until the plan is paid, then everything is exactly where you left it.'],
  ['Can I change the stages and fields?', 'Yes. In Creation you can rename and recolour stages, add your own, add custom fields and switch sections on or off.'],
  ['If I switch a section off, do I lose its data?', 'No. Switching a section off only hides it. Switch it on again and all its records are back.'],
  ['Can my team use it on their phones?', 'Yes. Every page works on a phone, so site and sales teams can update leads from anywhere.'],
  ['Can I move to a bigger plan later?', 'Yes. Contact us and we will change your plan; your data stays as it is.'],
];

export const POSTS = [
  { slug: 'why-construction-leads-go-cold', title: 'Why construction leads go cold, and how to keep them warm', date: '2026-11-28', minutes: 5,
    summary: 'Most lost enquiries are not lost on price. They are lost in the days nobody called back.',
    body: [
      'A family thinking about building a house talks to three or four builders. The one who calls back first, and keeps calling back with something useful, usually gets the site visit.',
      'The problem is rarely effort. It is memory. A telecaller with forty open enquiries cannot remember who wanted the package details on Tuesday and who said to call after Pongal.',
      'Give every lead a next step with a date and an owner. When the step is done, the next one is planned before the lead is closed for the day. A follow-up list sorted by time, with overdue ones in red, turns good intentions into calls.',
      'Track RNR (ringing, no response) as its own stage. A lead that did not pick up three times is not dead; it needs a different time of day or a WhatsApp message.',
    ] },
  { slug: 'pre-sale-vs-sale-pipeline', title: 'Pre-sale and Sale: why builders need two pipelines', date: '2026-11-12', minutes: 4,
    summary: 'The telecaller’s job ends at the appointment. The sales manager’s job starts there.',
    body: [
      'Calls, RNR, package details and appointment booking are short, high-volume steps. Office visits, land visits, RE planning and deal close are slow, high-value steps.',
      'Putting both in one long pipeline hides what each team should do today. Two pipelines, one handing over to the other, keep each team’s board short and clear.',
      'The handover itself is a moment worth recording: who booked the appointment, and who owns the lead from here.',
    ] },
  { slug: 'design-your-sales-workspace', title: 'Design your sales workspace in ten minutes', date: '2026-10-30', minutes: 3,
    summary: 'Use Creation to make the product speak your company’s language.',
    body: [
      'Open Creation and look at the cards. Switch off what your team does not use yet; you can switch it on later without losing anything.',
      'Rename stages to the words your team already says. If your team says “Plan sent” instead of “Package Details Send”, change it.',
      'Add the fields you ask every client: plot size, facing, number of floors. Mark the ones that must be filled.',
      'Preview the workspace, then generate it. Every version is saved, so trying an idea is safe.',
    ] },
];
