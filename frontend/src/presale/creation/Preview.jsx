/** A live picture of the workspace as the design stands: the menu, and the page of one section. */
import { useState } from 'react';
import { EyeOff, Monitor, Smartphone } from 'lucide-react';
import { cn } from '@/lib/utils';
import { buildMenu, iconOf } from '../menu';

const bar = 'rounded-full bg-muted-foreground/15';

function Skeleton({ rows = 4 }) {
  return (
    <div className="space-y-2">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-lg border border-border bg-card p-2.5">
          <span className="h-7 w-7 shrink-0 rounded-full bg-muted" />
          <span className="flex-1 space-y-1.5"><span className={cn(bar, 'block h-2 w-1/2')} /><span className={cn(bar, 'block h-2 w-1/3 opacity-60')} /></span>
        </div>
      ))}
    </div>
  );
}

export function Board({ rows, counts }) {
  const on = rows.filter((r) => r.enabled);
  return (
    <div className="flex gap-2 overflow-x-auto pb-1" data-testid="preview-board">
      {on.map((r) => (
        <div key={r.key} className="w-32 shrink-0 rounded-lg bg-muted/60 p-1.5">
          <p className="mb-1.5 flex items-center gap-1.5 truncate text-[10px] font-semibold">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: r.color }} />
            <span className="truncate">{r.label}</span>
            <span className="ml-auto text-muted-foreground">{counts[r.key] || 0}</span>
          </p>
          {Array.from({ length: Math.min(counts[r.key] || 0, 2) || 1 }, (_, i) => (
            <div key={i} className={cn('mb-1 rounded-md border-l-2 bg-card p-1.5', !(counts[r.key]) && 'opacity-40')} style={{ borderLeftColor: r.color }}>
              <span className={cn(bar, 'block h-1.5 w-3/4')} /><span className={cn(bar, 'mt-1 block h-1.5 w-1/2 opacity-60')} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function LeadFormPreview({ fields }) {
  const shown = fields.filter((f) => !f.hidden);
  return (
    <div className="rounded-xl border border-border bg-card p-3">
      <p className="mb-2 text-xs font-semibold">New lead</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {[['Name', true], ['Phone', true], ['Source', true]].map(([n]) => (
          <div key={n}><p className="text-[10px] font-medium">{n} <span className="text-[#B14E2F]">*</span></p><div className="mt-0.5 h-6 rounded-md border border-border bg-background" /></div>
        ))}
        {shown.map((f) => (
          <div key={f.field_id || f.tmp || f.label} className={f.field_type === 'textarea' ? 'sm:col-span-2' : ''}>
            <p className="truncate text-[10px] font-medium">{f.label} {f.required && <span className="text-[#B14E2F]">*</span>}</p>
            <div className={cn('mt-0.5 rounded-md border border-border bg-background px-1.5 text-[9px] leading-6 text-muted-foreground', f.field_type === 'textarea' ? 'h-10' : 'h-6')}>
              {f.field_type === 'dropdown' ? (f.options[0] || 'Choose…') : f.field_type === 'date' ? 'dd-mm-yyyy' : ''}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Page({ focus, design, counts }) {
  const section = design.sections.find((s) => s.key === focus);
  if (!section) return null;
  const Icon = iconOf(section.icon);
  const title = <p className="mb-3 flex items-center gap-2 text-sm font-semibold"><Icon className="h-4 w-4 text-[#B14E2F]" />{section.label}</p>;
  if (!section.enabled) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 py-10 text-center" data-testid="preview-off">
        <EyeOff className="h-6 w-6 text-muted-foreground" />
        <p className="text-sm font-semibold">{section.label} is off</p>
        <p className="max-w-[16rem] text-xs text-muted-foreground">Hidden from the menu. Its data is kept and comes back when you switch it on.</p>
      </div>
    );
  }
  if (focus === 'presale' || focus === 'sale') {
    return <div className="space-y-3">{title}<Board rows={design.stages[focus]} counts={counts} />{focus === 'presale' && <LeadFormPreview fields={design.lead_fields} />}</div>;
  }
  if (focus === 'dashboard') {
    const tracks = ['presale', 'sale'].filter((t) => design.sections.find((s) => s.key === t)?.enabled);
    return (
      <div className="space-y-3">
        {title}
        <div className="grid grid-cols-3 gap-2">
          {['Open leads', 'Due today', 'Won'].map((k) => <div key={k} className="rounded-lg border border-border bg-card p-2"><p className="text-[9px] text-muted-foreground">{k}</p><span className={cn(bar, 'mt-1.5 block h-3 w-1/2 bg-foreground/20')} /></div>)}
        </div>
        {tracks.map((t) => (
          <div key={t} className="rounded-lg border border-border bg-card p-2">
            <p className="mb-1.5 text-[10px] font-semibold">{design.sections.find((s) => s.key === t).label}</p>
            <div className="flex h-12 items-end gap-1">
              {design.stages[t].filter((r) => r.enabled).map((r, i) => (
                <span key={r.key} title={r.label} className="flex-1 rounded-t" style={{ background: r.color, height: `${30 + ((i * 37) % 70)}%`, opacity: 0.85 }} />
              ))}
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (focus === 'followups') {
    return (
      <div className="space-y-3">
        {title}
        <div className="flex flex-wrap gap-1.5">
          {design.followup_kinds.filter((k) => k.enabled).map((k) => <span key={k.key} className="rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium">{k.label}</span>)}
        </div>
        <Skeleton rows={4} />
      </div>
    );
  }
  return <div>{title}<Skeleton rows={5} /></div>;
}

export default function Preview({ design, focus, onFocus, counts, company, can }) {
  const [device, setDevice] = useState('desktop');
  const groups = buildMenu(design.sections, can);
  const phone = device === 'phone';
  return (
    <div className="rounded-3xl border border-border bg-gradient-to-br from-muted/60 to-background p-3 sm:p-4" data-testid="live-preview">
      <div className="mb-3 flex items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold"><span className="relative flex h-2 w-2"><span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#B14E2F] opacity-60" /><span className="relative inline-flex h-2 w-2 rounded-full bg-[#B14E2F]" /></span> Live preview</p>
        <div className="flex rounded-lg bg-muted p-0.5">
          {[['desktop', Monitor], ['phone', Smartphone]].map(([key, Icon]) => (
            <button key={key} type="button" onClick={() => setDevice(key)} aria-pressed={device === key} aria-label={key === 'phone' ? 'Phone' : 'Computer'}
              className={cn('rounded-md p-1.5 transition', device === key ? 'bg-background shadow-sm' : 'text-muted-foreground hover:text-foreground')}><Icon className="h-3.5 w-3.5" /></button>
          ))}
        </div>
      </div>
      <div className={cn('mx-auto overflow-hidden rounded-2xl border border-border bg-background shadow-xl transition-all duration-300', phone ? 'max-w-[18rem]' : 'max-w-none')}>
        <div className="flex items-center gap-1.5 border-b border-border px-3 py-2">
          {['#ef4444', '#f59e0b', '#22c55e'].map((c) => <span key={c} className="h-2 w-2 rounded-full opacity-70" style={{ background: c }} />)}
          <span className="ml-1 truncate text-[10px] text-muted-foreground">{company}</span>
        </div>
        <div className={cn('flex min-h-[22rem]', phone && 'flex-col')}>
          <nav className={cn('shrink-0 space-y-3 border-border bg-card p-2', phone ? 'flex gap-1 overflow-x-auto border-b' : 'w-40 border-r')} aria-label="Preview menu">
            {groups.map((g) => (
              <div key={g.title} className={cn(phone ? 'flex gap-1' : 'space-y-0.5')}>
                {!phone && <p className="px-2 text-[9px] font-medium uppercase tracking-wider text-muted-foreground">{g.title}</p>}
                {g.items.flatMap((i) => i.items || [i]).map((i) => (
                  <button key={i.id} type="button" onClick={() => onFocus(i.id)}
                    className={cn('flex w-full items-center gap-2 whitespace-nowrap rounded-lg px-2 py-1.5 text-left text-[11px] font-medium transition',
                      focus === i.id ? 'bg-ink-950 text-white' : 'text-muted-foreground hover:bg-muted hover:text-foreground')}>
                    <i.icon className="h-3.5 w-3.5 shrink-0" /><span className="truncate">{i.label}</span>
                  </button>
                ))}
              </div>
            ))}
          </nav>
          <div className="min-w-0 flex-1 p-3"><Page focus={focus} design={design} counts={counts} /></div>
        </div>
      </div>
    </div>
  );
}
