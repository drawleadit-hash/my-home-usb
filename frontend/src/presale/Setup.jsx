/**
 * The first setup: the owner of a new company answers a few questions before the first page of
 * work opens. Pre-sale, Sale or both; the stages of each; the lead form; then which other parts
 * they want. It uses the same design as Creation, where everything can be changed later.
 */
import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, ArrowRight, Check, Lock, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { Confirm, Loaded, Notice } from './ui';
import { BusyButton } from './kit';
import { api, errorText, useAction, useLoad } from './lib';
import { iconOf } from './menu';
import { useSession } from './session';
import { Mark } from './Welcome';
import { payload } from './creation/Creation';
import { FieldsBlock, ListBlock, StagesBlock } from './creation/Configure';
import { Board, LeadFormPreview } from './creation/Preview';

const TRACK_INFO = {
  presale: ['Pre-sale', 'First calls, follow-ups and package details, until the appointment is booked.'],
  sale: ['Sale', 'From the appointment and site visits to closing the deal and the accountant’s approval.'],
};
// Asked one by one. `after`: only asked when that one is a yes, because it is useless without it.
const QUESTIONS = [
  ['followups', 'Do you plan follow-ups?', 'Calls, WhatsApp and meetings, each with a time and an owner.'],
  ['visits', 'Do you make site visits?', 'Plan visits and keep their reports and photos.'],
  ['estimates', 'Do you make BOQs and estimates?', 'Build the BOQ and the price from the customer’s requirements.'],
  ['rates', 'Do you want a rate library?', 'Your own rates for materials and work, used by the estimates.', 'estimates'],
  ['proposals', 'Do you send proposals?', 'Scope, inclusions and timeline, as a PDF.'],
  ['quotations', 'Do you send quotations?', 'Prices, discounts and payment stages, as a PDF.'],
  ['reports', 'Do you want reports?', 'How many leads you win, which sources work, and each person’s numbers.'],
  ['audit', 'Do you want an audit log?', 'Who changed what, and when.'],
];

const isOn = (design, key) => !!design.sections.find((s) => s.key === key)?.enabled;
const twice = (names) => names.map((n) => n.trim().toLowerCase()).find((n, i, all) => all.indexOf(n) !== i);

/** What must be corrected before the next step, or ''. The server checks everything again. */
function problemOf(step, design) {
  if (step === 'start') return isOn(design, 'presale') || isOn(design, 'sale') ? '' : 'Choose Pre-sale, Sale or both.';
  if (step === 'presale' || step === 'sale') {
    const names = [...design.stages[step], ...(step === 'sale' ? design.stages.closed : [])].filter((r) => r.enabled).map((r) => r.label);
    if (names.some((n) => !n.trim())) return 'Give every stage a name.';
    return twice(names) ? 'Two stages have the same name.' : '';
  }
  if (step === 'form') {
    const fields = design.lead_fields;
    if (fields.some((f) => !f.label.trim())) return 'Give every field a name.';
    if (twice(fields.map((f) => f.label))) return 'Two fields have the same name.';
    const empty = fields.find((f) => f.field_type === 'dropdown' && !f.builtin && !f.options.some((o) => o.trim()));
    if (empty) return `${empty.label}: add at least one choice.`;
    return design.sources.some((s) => s.trim()) ? '' : 'Add at least one source.';
  }
  return '';
}

/** Where the answers start: what was kept from an earlier try, else nothing chosen yet. */
function firstDesign(data) {
  const start = data.draft || data.applied;
  const builtin = new Set(data.applied.lead_fields.filter((f) => f.builtin).map((f) => f.field_id));
  const fresh = !data.draft && !Object.keys(data.stage_counts).length;
  return {
    ...start,
    lead_fields: start.lead_fields.map((f) => ({ ...f, builtin: builtin.has(f.field_id) ? true : undefined })),
    sections: start.sections.map((s) => (fresh && TRACK_INFO[s.key] ? { ...s, enabled: false } : s)),
  };
}

export default function Setup() {
  const state = useLoad('/workspace');
  const { company, signOut } = useSession();
  useEffect(() => { document.title = `Set up ${company.name}`; }, [company.name]);
  return (
    <div className="presale-frame min-h-screen" data-testid="setup">
      <header className="mx-auto flex max-w-6xl items-center gap-3 px-4 pt-6 sm:px-6">
        <Mark className="h-9 w-9 shrink-0" />
        <span className="min-w-0 flex-1 truncate font-semibold">{company.name}</span>
        <Button variant="ghost" onClick={signOut}>Sign out</Button>
      </header>
      <Loaded state={state}>{(data) => <Steps data={data} />}</Loaded>
    </div>
  );
}

function Steps({ data }) {
  const go = useNavigate();
  const { user, refresh } = useSession();
  const [design, setDesign] = useState(() => firstDesign(data));
  const [at, setAt] = useState(0);
  const [problem, setProblem] = useState('');
  const [skipping, setSkipping] = useState(false);
  const [run, busy] = useAction();

  const steps = useMemo(() => [
    ['start', 'Your work', `Welcome, ${user.name.split(' ')[0]}. What will you use?`, 'Choose one or both. Next, you set the stages and the lead form.'],
    isOn(design, 'presale') && ['presale', 'Pre-sale stages', 'Stages of Pre-sale', 'The steps a lead goes through before the appointment. Switch off what you do not use, or add your own.'],
    isOn(design, 'sale') && ['sale', 'Sale stages', 'Stages of Sale', 'The steps from the appointment to a closed deal. Switch off what you do not use, or add your own.'],
    ['form', 'Lead form', 'Your lead form', 'What your team fills in for every new lead. Name, phone and source are always there.'],
    ['more', 'More tools', 'What else do you need?', 'Answer yes or no. You can change every answer later in Creation.'],
  ].filter(Boolean), [design, user.name]);
  const [step, , title, about] = steps[at];
  const last = at === steps.length - 1;

  const change = (next) => { setDesign(next); setProblem(''); };
  const turn = (keys, enabled) => change({ ...design, sections: design.sections.map((s) => (keys.includes(s.key) ? { ...s, enabled } : s)) });
  const move = (to) => { setAt(to); setProblem(''); window.scrollTo(0, 0); };

  const finish = () => run(async () => {
    try {
      await api.post('/workspace/setup', payload(design));
    } catch (error) {
      setProblem(errorText(error));
      return;
    }
    go('/', { replace: true });
    await refresh();
  });
  const next = () => {
    const wrong = problemOf(step, design);
    setProblem(wrong);
    if (wrong) return;
    if (last) { finish(); return; }
    // Kept on the server, so closing the page does not lose the answers.
    api.put('/workspace/draft', payload(design), { quiet: true }).catch(() => {});
    move(at + 1);
  };
  const skip = () => run(async () => {
    await api.post('/workspace/setup/skip');
    go('/', { replace: true });
    await refresh();
  });

  return (
    <main className="mx-auto max-w-6xl px-4 pb-32 pt-8 sm:px-6">
      <ol className="flex flex-wrap gap-2" aria-label="Steps">
        {steps.map(([key, name], i) => (
          <li key={key}>
            <button type="button" disabled={i >= at || busy} onClick={() => move(i)} aria-current={i === at ? 'step' : undefined}
              className={cn('inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium',
                i === at ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-card text-muted-foreground', i < at && 'hover:text-foreground')}>
              {i < at ? <Check className="h-3.5 w-3.5" /> : <span className="tabular-nums">{i + 1}</span>} {name}
            </button>
          </li>
        ))}
      </ol>
      <h1 className="mt-8 text-2xl font-semibold tracking-tight sm:text-3xl" data-testid="setup-title">{title}</h1>
      <p className="mt-1.5 max-w-[65ch] text-sm text-muted-foreground">{about}</p>

      <div className="mt-6">
        {step === 'start' && <Start design={design} data={data} onTurn={turn} />}
        {(step === 'presale' || step === 'sale') && (
          <Split side={<div className="rounded-2xl border border-border bg-card p-4"><p className="mb-3 text-sm font-semibold">Your board</p><Board rows={design.stages[step]} counts={{}} /></div>}>
            <StagesBlock key={step} part={step} design={design} setDesign={change} data={data} />
          </Split>
        )}
        {step === 'form' && (
          <Split side={<LeadFormPreview fields={design.lead_fields} />}>
            <FieldsBlock design={design} setDesign={change} />
            <ListBlock title="Lead sources" about="Where your enquiries come from." label="Source" value={design.sources} onChange={(sources) => change({ ...design, sources })} />
          </Split>
        )}
        {step === 'more' && <Questions design={design} data={data} onTurn={turn} />}
      </div>

      <div className="fixed inset-x-0 bottom-0 z-20 border-t border-border bg-background/95 py-3 backdrop-blur">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          {problem && <Notice tone="bad" role="alert" className="mb-3" data-testid="setup-problem">{problem}</Notice>}
          <div className="flex items-center gap-2">
            {at > 0
              ? <Button variant="outline" disabled={busy} onClick={() => move(at - 1)} data-testid="setup-back"><ArrowLeft /> Back</Button>
              : <Button variant="ghost" disabled={busy} onClick={() => setSkipping(true)} data-testid="setup-skip">Use the standard setup</Button>}
            <BusyButton className="ml-auto" busy={busy} onClick={next} data-testid="setup-next">
              {last ? <><Sparkles /> Finish and open</> : <>Next <ArrowRight /></>}
            </BusyButton>
          </div>
        </div>
      </div>
      <Confirm open={skipping} onClose={() => setSkipping(false)} onYes={skip} busy={busy} title="Use the standard setup?"
        about="You start with Pre-sale and Sale and their usual stages. This setup is not shown again, but you can change everything in Creation." yes="Use the standard setup" />
    </main>
  );
}

const Split = ({ side, children }) => (
  <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
    <div className="min-w-0 space-y-6">{children}</div>
    <aside className="min-w-0 lg:sticky lg:top-6" aria-label="Preview">{side}</aside>
  </div>
);

function Start({ design, data, onTurn }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      {Object.entries(TRACK_INFO).map(([key, [name, about]]) => {
        const on = isOn(design, key);
        const Icon = iconOf(data.catalog.find((c) => c.key === key)?.icon);
        return (
          <button key={key} type="button" aria-pressed={on} onClick={() => onTurn([key], !on)} data-testid={`setup-${key}`}
            className={cn('relative flex flex-col items-start rounded-2xl border bg-card p-6 text-left transition focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-ring/30',
              on ? 'border-primary ring-2 ring-primary/30' : 'border-border hover:border-primary/50')}>
            <span className={cn('flex h-12 w-12 items-center justify-center rounded-xl', on ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground')}><Icon className="h-6 w-6" /></span>
            <span className="mt-4 block text-lg font-semibold">{name}</span>
            <span className="mt-1 block text-sm text-muted-foreground">{about}</span>
            <span className={cn('absolute right-5 top-5 flex h-6 w-6 items-center justify-center rounded-full border', on ? 'border-primary bg-primary text-primary-foreground' : 'border-border')} aria-hidden="true">{on && <Check className="h-4 w-4" />}</span>
          </button>
        );
      })}
    </div>
  );
}

function Questions({ design, data, onTurn }) {
  const always = data.catalog.filter((c) => !c.can_switch_off);
  const answer = (key, yes) => onTurn(yes ? [key] : [key, ...QUESTIONS.filter((q) => q[3] === key).map((q) => q[0])], yes);
  return (
    <div className="space-y-6">
      <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
        {QUESTIONS.filter(([, , , after]) => !after || isOn(design, after)).map(([key, question, about]) => {
          const on = isOn(design, key);
          return (
            <li key={key} className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center">
              <div className="min-w-0 flex-1"><p id={`q-${key}`} className="font-medium">{question}</p><p className="text-sm text-muted-foreground">{about}</p></div>
              <div className="flex shrink-0 gap-1 self-start rounded-xl bg-muted p-1 sm:self-center" role="group" aria-labelledby={`q-${key}`}>
                {[['Yes', true], ['No', false]].map(([word, yes]) => (
                  <button key={word} type="button" aria-pressed={on === yes} onClick={() => answer(key, yes)} data-testid={`ask-${key}-${word.toLowerCase()}`}
                    className={cn('min-w-14 rounded-lg px-4 py-1.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      on !== yes ? 'text-muted-foreground hover:text-foreground' : yes ? 'bg-primary text-primary-foreground' : 'bg-card text-foreground shadow-sm')}>{word}</button>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
      <section className="rounded-2xl border border-border bg-card px-5 py-4">
        <h2 className="flex items-center gap-2 text-sm font-semibold"><Lock className="h-4 w-4 text-muted-foreground" /> Always included</h2>
        <ul className="mt-3 grid gap-3 sm:grid-cols-2" data-testid="setup-always">
          {always.map((c) => {
            const Icon = iconOf(c.icon);
            return <li key={c.key} className="flex items-start gap-3 text-sm"><Icon className="mt-0.5 h-4 w-4 shrink-0 text-primary" /><span><span className="font-medium">{c.label}</span><span className="block text-muted-foreground">{c.about}</span></span></li>;
          })}
        </ul>
      </section>
    </div>
  );
}
