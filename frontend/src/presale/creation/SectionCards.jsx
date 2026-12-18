/** The sections of the product as cards: switch on or off, drag to reorder, open to configure or preview. */
import { Eye, Lock, SlidersHorizontal } from 'lucide-react';
import { Switch } from '@/components/ui/switch';
import { cn } from '@/lib/utils';
import { iconOf } from '../menu';
import { SortableItem, SortableList } from './Sortable';

export default function SectionCards({ sections, catalog, chosen, onChoose, onPreview, onChange }) {
  const about = Object.fromEntries(catalog.map((c) => [c.key, c]));
  const put = (key, change) => onChange(sections.map((s) => (s.key === key ? { ...s, ...change } : s)));
  return (
    <SortableList items={sections} idOf={(s) => s.key} onMove={onChange} grid>
      <div className="grid gap-3 sm:grid-cols-2" data-testid="section-cards">
        {sections.map((s) => {
          const info = about[s.key] || {};
          const Icon = iconOf(s.icon, info.icon);
          const selected = chosen === s.key;
          return (
            <SortableItem key={s.key} id={s.key} label={s.label}>
              {(handle) => (
                <article
                  data-testid={`section-${s.key}`}
                  className={cn(
                    'group relative flex h-full flex-col rounded-2xl border bg-card p-4 transition duration-200',
                    selected ? 'border-primary shadow-brand ring-2 ring-primary/30' : 'border-border hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-md',
                    !s.enabled && 'bg-muted/40',
                  )}
                >
                  <div className="flex items-start gap-2">
                    {handle}
                    <button type="button" onClick={() => onChoose(s.key)} className="flex min-w-0 flex-1 items-start gap-3 text-left focus-visible:outline-none">
                      <span className={cn('flex h-11 w-11 shrink-0 items-center justify-center rounded-xl transition',
                        s.enabled ? 'bg-ink-950 text-white group-hover:bg-[#B14E2F]' : 'bg-muted text-muted-foreground')}>
                        <Icon className="h-5 w-5" />
                      </span>
                      <span className="min-w-0">
                        <span className={cn('block truncate font-semibold', !s.enabled && 'text-muted-foreground line-through decoration-1')}>{s.label}</span>
                        <span className="line-clamp-2 text-xs text-muted-foreground">{info.about}</span>
                      </span>
                    </button>
                    {info.can_switch_off ? (
                      <Switch checked={s.enabled} onCheckedChange={(on) => put(s.key, { enabled: on })} aria-label={`${s.label} on`} data-testid={`toggle-${s.key}`} />
                    ) : (
                      <span title="Always on" className="flex h-6 w-6 items-center justify-center text-muted-foreground"><Lock className="h-3.5 w-3.5" /></span>
                    )}
                  </div>
                  <div className="mt-4 flex items-center gap-2 pl-8">
                    <button type="button" onClick={() => onChoose(s.key)} data-testid={`configure-${s.key}`}
                      className={cn('inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition',
                        selected ? 'bg-primary text-primary-foreground' : 'bg-muted text-foreground hover:bg-primary/10')}>
                      <SlidersHorizontal className="h-3.5 w-3.5" /> Configure
                    </button>
                    <button type="button" onClick={() => onPreview(s.key)} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-muted-foreground transition hover:bg-muted hover:text-foreground">
                      <Eye className="h-3.5 w-3.5" /> Preview
                    </button>
                    <span className={cn('ml-auto rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                      s.enabled ? 'bg-[#ecfdf3] text-[#067647] dark:bg-[#0b2a1d] dark:text-[#75e0a7]' : 'bg-muted text-muted-foreground')}>
                      {s.enabled ? 'On' : 'Off'}
                    </span>
                  </div>
                </article>
              )}
            </SortableItem>
          );
        })}
      </div>
    </SortableList>
  );
}
