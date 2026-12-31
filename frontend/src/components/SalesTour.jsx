import {
  BadgeCheck, CalendarCheck, FileText, IndianRupee, MapPin, MousePointerClick, MoveRight, PartyPopper, Rocket, Trophy, UserPlus, Users,
} from 'lucide-react';
import GuidedTour from './GuidedTour';

const chip = (stageId) => `[data-testid="stage-chip-${stageId}"]`;

/**
 * The tutorial of the Sales CRM: from Add Lead to Project Onboarded.
 *
 * The person adds and opens a lead for real. The later stages are only shown, because they
 * create real estimates, visits, payments and projects.
 */
export default function SalesTour({
  onClose, userName, stages, savedName, hasLead,
  addOpen, onAddOpen, leadOpen, onOpenLead, onCloseLead,
}) {
  const first = stages[0];
  // Super Admin can rename stages and switch them off
  const named = (id) => stages.find((s) => s.stage_id === id)?.name;
  const stageStep = (ids, step) => {
    const shown = ids.filter(named);
    return shown.length > 0 && { ...step, title: `${shown.map(named).join(' · ')}`, target: shown.map(chip) };
  };

  const steps = [
    {
      id: 'welcome', icon: Rocket, next: 'Start',
      title: `Welcome${userName ? `, ${userName.split(' ')[0]}` : ''}!`,
      text: 'Your mission: take a customer from a new lead to Project Onboarded. This short tour of your own page shows you how. It takes about 2 minutes.',
    },
    {
      id: 'add', icon: UserPlus, target: '[data-testid="add-sales-lead-btn"]', done: addOpen, act: () => onAddOpen(true),
      title: 'Add your first lead',
      text: 'A lead is a customer who may build with you. Click the glowing Add Lead button.',
    },
    {
      id: 'form', inside: '[data-tour="add-lead-form"]', done: !addOpen, act: () => onAddOpen(false), next: 'Go on without adding',
      title: 'Fill in the customer',
      text: 'Name and phone are enough. Then press Add Lead below: this saves a real lead. No customer now? Go on without adding.',
    },
    first && {
      id: 'new', icon: Users, target: chip(first.stage_id),
      title: savedName ? `${savedName} is in ${first.name}` : `Every lead starts in ${first.name}`,
      text: 'These boxes are the stages, and the number shows how many leads are in each. Appointments booked by Pre-Sales arrive here too. Click a box any time to see only its leads.',
    },
    ...(hasLead ? [
      {
        id: 'open', icon: MousePointerClick, target: '[data-tour="first-lead"]', done: leadOpen, act: onOpenLead,
        title: 'Open a lead',
        text: 'Click the glowing lead to see everything about this customer.',
      },
      {
        id: 'move', icon: MoveRight, target: '[data-tour="move-to-stage"]', done: !leadOpen, act: onCloseLead,
        look: true, // these buttons move a real customer
        title: 'This is how you move a lead',
        text: 'After each talk with the customer, press the next stage here. In the Kanban view you can also drag the card. Now see what each stage is for.',
      },
    ] : [
      {
        id: 'move-later', icon: MoveRight, target: '[data-testid="sales-leads-list"]',
        title: 'Your leads are listed here',
        text: 'Open a lead and press "Move to Stage" at the bottom to move it on. In the Kanban view you can also drag the card. Now see what each stage is for.',
      },
    ]),
    stageStep(['stg_sales_office_visit', 'stg_sales_followup'], {
      id: 'meet', icon: CalendarCheck,
      text: 'Give the date when the customer comes to the office, or when you will call again. When a follow-up is due, a lead that is still in the first stages moves to Followup by itself.',
    }),
    stageStep(['stg_re_requested', 'stg_re_from_planning', 'stg_re_to_client'], {
      id: 'estimate', icon: FileText,
      text: 'RE is the Rough Estimate. Write what the customer needs in RE - Request. Planning prepares the price and the GM approves it, then the lead moves on by itself. Send the link to the customer and record the answer: Approved or Revision.',
    }),
    stageStep(['stg_sv_client_land', 'stg_sv_our_projects'], {
      id: 'visits', icon: MapPin,
      text: 'Book a Sr. Engineer to see the customer\'s land, and take the customer to a project you are building now.',
    }),
    stageStep(['stg_payment_collect'], {
      id: 'close', icon: IndianRupee,
      text: 'The customer said yes! Enter the project details and the advance payment. This creates the project and sends the payment to the Accountant, so do it only when the money is received.',
    }),
    stageStep(['stg_accountant_approval'], {
      id: 'accountant', icon: BadgeCheck,
      text: 'Nothing to do here: the Accountant checks the advance. If it is rejected, the lead comes back to you with the reason in red, and you enter the advance again.',
    }),
    stageStep(['stg_project_onboarded'], {
      id: 'onboarded', icon: Trophy,
      text: 'You win! When the Accountant approves, the lead comes here by itself and Planning starts on the project.',
    }),
    {
      id: 'finish', icon: PartyPopper, next: 'Start selling',
      title: 'Mission complete!',
      text: 'You know the way from a new lead to Project Onboarded. Press the Tutorial button on this page to see it again.',
    },
  ].filter(Boolean);

  return <GuidedTour steps={steps} onClose={onClose} />;
}
