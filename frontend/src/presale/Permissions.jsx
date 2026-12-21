/**
 * What each role may do, in the style of Creation: choose a role, switch whole sections on or
 * off for it, and open a section to choose its permissions one by one. The server checks the
 * same rules again when it is saved.
 */
import { useRef, useState } from 'react';
import { Lock, SlidersHorizontal } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import { iconOf } from './menu';
import { Loaded, Notice, Segments } from './ui';
import { SaveBar } from './kit';
import { api, sectionLabel, sectionOf, sectionOn, useAction, useLoad } from './lib';
import { useSession } from './session';

// The key of the section in Creation, name, icon, what it is, first parts of its permission keys.
const SECTIONS = [
  ['presale', 'Pre-sale', 'Headset', 'Open and work on Pre-sale leads.', ['presale']],
  ['sale', 'Sale', 'BriefcaseBusiness', 'Open and work on Sale leads.', ['sale']],
  ['leads', 'Leads', 'ClipboardList', 'Add, change, assign and download leads, and record requirements.', ['leads', 'requirements']],
  ['followups', 'Follow-ups', 'CalendarClock', 'Add and finish calls, messages and meetings.', ['followups']],
  ['visits', 'Site visits', 'MapPin', 'Schedule visits and write their reports.', ['visits']],
  ['deals', 'Deals', 'Handshake', 'Close, approve and reopen deals.', ['deals']],
  ['estimates', 'BOQ and estimates', 'Calculator', 'Build and approve BOQs, and see our cost.', ['boq', 'cost']],
  ['rates', 'Rate library', 'LibraryBig', 'Change the rates used by estimates.', ['rates']],
  ['proposals', 'Proposals', 'FileText', 'See, write and approve proposals.', ['proposals']],
  ['quotations', 'Quotations', 'ReceiptText', 'See, make and approve quotations.', ['quotations']],
  ['reports', 'Reports', 'ChartColumn', 'See reports and analytics.', ['reports']],
  ['people', 'People', 'Users', 'Create users and change their roles.', ['users']],
  ['audit', 'Audit log', 'ShieldCheck', 'See who changed what, and when.', ['audit']],
  ['settings', 'Settings', 'Settings2', 'Change company details, scoring and defaults.', ['settings']],
  ['creation', 'Creation', 'Wand2', 'Design the workspace.', ['workspace']],
];

/** The sections with their permissions. A permission without a section here still gets a card. */
function sectionsOf(permissions) {
  const first = (p) => p.key.split('.')[0];
  const known = new Set(SECTIONS.flatMap(([, , , , parts]) => parts));
  const list = SECTIONS.map(([key, name, icon, about, parts]) => ({
    key, about, label: sectionLabel(key, name), icon: iconOf(sectionOf(key)?.icon, icon), off: !sectionOn(key), items: permissions.filter((p) => parts.includes(first(p))),
  }));
  const rest = permissions.filter((p) => !known.has(first(p)));
  if (rest.length) list.push({ key: 'other', about: 'Other permissions.', label: 'Other', icon: iconOf('Star'), off: false, items: rest });
  return list.filter((s) => s.items.length);
}

/** Adds permissions, with everything they need. */
function give(have, keys, needs) {
  const set = new Set(have);
  keys.forEach((key) => { for (let k = key; k; k = needs[k]) set.add(k); });
  return [...set];
}

/** Takes permissions away, with everything that cannot work without them. */
function take(have, keys, needs) {
  const set = new Set(have);
  const drop = [...keys];
  while (drop.length) {
    const gone = drop.pop();
    set.delete(gone);
    set.forEach((k) => { if (needs[k] === gone) drop.push(k); });
  }
  return [...set];
}

const sorted = (map) => JSON.stringify(Object.fromEntries(Object.entries(map).map(([k, v]) => [k, [...v].sort()])));

/** `role`: the role to open first; `onRole`: another one was chosen. */
export default function Permissions({ role, onRole }) {
  const state = useLoad('/permissions');
  const [chosen, setChosen] = useState('presale');
  return (
    <Loaded state={state}>
      {(data) => <Editor key={sorted(data.allowed)} data={data} reload={state.reload} role={data.roles.some((r) => r.key === role) ? role : data.roles[0].key} onRole={onRole} chosen={chosen} setChosen={setChosen} />}
    </Loaded>
  );
}

function Editor({ data, reload, role, onRole, chosen, setChosen }) {
  const { isOwner, refresh } = useSession();
  const [allowed, setAllowed] = useState(data.allowed);
  const [run, busy] = useAction();
  const panel = useRef(null);
  const needs = Object.fromEntries(data.permissions.map((p) => [p.key, p.needs]));
  const names = Object.fromEntries(data.permissions.map((p) => [p.key, p.label]));
  const sections = sectionsOf(data.permissions);
  const section = sections.find((s) => s.key === chosen) || sections[0];
  const { name, locked } = data.roles.find((r) => r.key === role);
  const mine = new Set(allowed[role]);
  const fixed = locked || !isOwner;
  const put = (next) => setAllowed((all) => ({ ...all, [role]: next }));
  const change = (keys, on) => put((on ? give : take)(allowed[role], keys, needs));
  // Switching a section on gives what the role normally has there, or else its first permission.
  const flip = (s, on) => {
    const keys = s.items.map((p) => p.key);
    const usual = keys.filter((k) => data.standard[role].includes(k));
    change(on ? (usual.length ? usual : keys.slice(0, 1)) : keys, on);
  };
  const open = (key) => {
    setChosen(key);
    // On a small screen the panel is under the cards.
    if (!window.matchMedia('(min-width: 1280px)').matches) requestAnimationFrame(() => panel.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  };
  const on = (s) => s.items.filter((p) => mine.has(p.key)).length;
  const save = () => run(async () => { await api.put('/permissions', { allowed }); await reload(); refresh(); }, 'Permissions saved');

  return (
    <div className="space-y-5 pb-20" data-testid="permissions">
      {!isOwner && <Notice>Only the Business Owner can change permissions.</Notice>}
      <div>
        <p className="mb-2 text-sm font-medium">Role</p>
        <Segments items={data.roles.map((r) => [r.key, r.name])} value={role} onChange={onRole} />
      </div>
      <div className="grid gap-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="role-title">
          <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 id="role-title" className="text-lg font-semibold">What a role may do: {name}</h2>
              <p className="text-sm text-muted-foreground">{locked ? 'The Business Owner can always do everything.' : 'Switch on what this role needs. It changes for everyone with this role.'}</p>
            </div>
            <div className="flex items-center gap-2">
              {!fixed && <Button variant="outline" size="sm" onClick={() => put(data.standard[role])} data-testid="use-standard">Use the standard</Button>}
              <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-xs font-medium">{sections.filter(on).length} of {sections.length} on</span>
            </div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {sections.map((s) => <Card key={s.key} section={s} count={on(s)} fixed={fixed} selected={s.key === section.key} onOpen={() => open(s.key)} onFlip={(next) => flip(s, next)} />)}
          </div>
        </section>

        <section ref={panel} className="scroll-mt-24 xl:sticky xl:top-24 xl:self-start" aria-label={`Configure ${section.label}`} data-testid="role-section">
          <div className="mb-4 flex items-center gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-brand"><section.icon className="h-5 w-5" /></span>
            <div className="min-w-0">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{name}</p>
              <h3 className="truncate text-lg font-semibold">{section.label}</h3>
            </div>
          </div>
          {section.off && <Notice tone="wait" className="mb-3">This section is switched off in Creation, so nobody can use it now.</Notice>}
          <ul className="divide-y divide-border rounded-2xl border border-border bg-card">
            {section.items.map((p) => (
              <li key={p.key} className="flex items-center gap-4 px-4 py-3.5 sm:px-5">
                <label htmlFor={`perm-${p.key}`} className={cn('min-w-0 flex-1 text-sm', !fixed && 'cursor-pointer')}>
                  <span className="block font-medium">{p.label}</span>
                  {p.needs && <span className="mt-0.5 block text-xs text-muted-foreground">Also needs: {names[p.needs]}</span>}
                </label>
                <Switch id={`perm-${p.key}`} checked={mine.has(p.key)} disabled={fixed} onCheckedChange={(next) => change([p.key], next)} data-testid={`perm-${role}-${p.key}`} />
              </li>
            ))}
          </ul>
        </section>
      </div>
      <SaveBar show={sorted(allowed) !== sorted(data.allowed)} busy={busy} onUndo={() => setAllowed(data.allowed)} onSave={save} />
    </div>
  );
}

function Card({ section: s, count, fixed, selected, onOpen, onFlip }) {
  const on = count > 0;
  return (
    <article
      data-testid={`role-card-${s.key}`}
      className={cn(
        'group flex h-full flex-col rounded-2xl border bg-card p-4 transition duration-200',
        selected ? 'border-primary shadow-brand ring-2 ring-primary/30' : 'border-border hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-md',
        !on && 'bg-muted/40',
      )}
    >
      <div className="flex items-start gap-3">
        <span className={cn('flex h-11 w-11 shrink-0 items-center justify-center rounded-xl transition', on ? 'bg-ink-950 text-white group-hover:bg-[#B14E2F]' : 'bg-muted text-muted-foreground')}><s.icon className="h-5 w-5" /></span>
        <span className="min-w-0 flex-1">
          <span className={cn('block truncate font-semibold', !on && 'text-muted-foreground')}>{s.label}</span>
          <span className="line-clamp-2 text-xs text-muted-foreground">{s.about}</span>
        </span>
        {fixed
          ? <span title="Cannot be changed" className="flex h-6 w-6 shrink-0 items-center justify-center text-muted-foreground"><Lock className="h-3.5 w-3.5" /></span>
          : <Switch checked={on} onCheckedChange={onFlip} aria-label={`${s.label} on`} data-testid={`role-toggle-${s.key}`} />}
      </div>
      <div className="mt-auto flex items-center gap-2 pl-14 pt-4">
        <button type="button" onClick={onOpen} aria-pressed={selected} data-testid={`role-configure-${s.key}`}
          className={cn('inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            selected ? 'bg-primary text-primary-foreground' : 'bg-muted text-foreground hover:bg-primary/10')}>
          <SlidersHorizontal className="h-3.5 w-3.5" /> Configure
        </button>
        <span className="ml-auto text-xs tabular-nums text-muted-foreground">{count} of {s.items.length}</span>
        <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide', on ? 'bg-[#ecfdf3] text-[#067647] dark:bg-[#0b2a1d] dark:text-[#75e0a7]' : 'bg-muted text-muted-foreground')}>{on ? 'On' : 'Off'}</span>
      </div>
    </article>
  );
}
