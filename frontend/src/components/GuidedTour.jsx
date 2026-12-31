import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowLeft, ArrowRight, Hand } from 'lucide-react';
import { Button } from './ui/button';

/**
 * A game-style tutorial on the real page: the screen goes dark, one thing glows, and a
 * card says what it is for. "Skip tutorial" is on every step.
 *
 * steps: [{
 *   id, title, text,
 *   icon,     shown above the title
 *   target,   CSS selector (or a list of them) of what glows. Without it the card is in the middle.
 *   inside,   CSS selector: the card goes into this element and nothing is darkened, for a
 *             step where the person fills in a form.
 *   done,     true once the person did what the step asks; the tutorial then goes on by itself.
 *             Only the glowing part of such a step can be clicked, on other steps nothing can.
 *   look,     true: the glowing part of a step with `done` is only shown and cannot be clicked
 *   act,      what "Next" does on a step with `done` (it does the step for the person)
 *   next,     words of the button, instead of "Next"
 * }]
 * The steps may change while the tutorial runs, so the place is kept by `id`.
 * onClose('done' | 'skipped')
 */

const GAP = 14;
const PAD = 6;
const EDGE = 12;
const CARD = 340;

const find = (selectors) => [].concat(selectors || []).map((s) => document.querySelector(s)).filter(Boolean);

function areaOf(selectors) {
  const boxes = find(selectors).map((el) => el.getBoundingClientRect()).filter((b) => b.width && b.height);
  if (!boxes.length) return null;
  const top = Math.max(0, Math.min(...boxes.map((b) => b.top)) - PAD);
  const left = Math.max(0, Math.min(...boxes.map((b) => b.left)) - PAD);
  const bottom = Math.min(window.innerHeight, Math.max(...boxes.map((b) => b.bottom)) + PAD);
  const right = Math.min(window.innerWidth, Math.max(...boxes.map((b) => b.right)) + PAD);
  return bottom > top && right > left ? { top, left, width: right - left, height: bottom - top } : null;
}

const same = (a, b) => a === b
  || (!!a && !!b && ['top', 'left', 'width', 'height'].every((k) => Math.abs(a[k] - b[k]) < 0.5));

/** Below the glowing area, else above it, else beside it, else at the bottom of the screen. */
function placeCard(area, card) {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const { offsetWidth: w, offsetHeight: h } = card;
  if (!area) return { left: (vw - w) / 2, top: Math.max(EDGE, (vh - h) / 2) };
  const within = (value, size, max) => Math.min(Math.max(EDGE, value), Math.max(EDGE, max - size - EDGE));
  const left = within(area.left + area.width / 2 - w / 2, w, vw);
  const below = area.top + area.height + GAP;
  if (below + h + EDGE <= vh) return { left, top: below };
  if (area.top - GAP - h >= EDGE) return { left, top: area.top - GAP - h };
  const top = within(area.top, h, vh);
  if (area.left + area.width + GAP + w + EDGE <= vw) return { left: area.left + area.width + GAP, top };
  if (area.left - GAP - w >= EDGE) return { left: area.left - GAP - w, top };
  return { left, top: vh - h - EDGE };
}

export default function GuidedTour({ steps, onClose }) {
  const [place, setPlace] = useState({ id: steps[0].id, index: 0 });
  const [area, setArea] = useState(null);
  const [slot, setSlot] = useState(null);
  const [spot, setSpot] = useState(null);
  const root = useRef(null);
  const card = useRef(null);

  const found = steps.findIndex((s) => s.id === place.id);
  const index = found >= 0 ? found : Math.min(place.index, steps.length - 1);
  const step = steps[index];
  const last = index === steps.length - 1;
  const waits = step.done !== undefined;
  const clickable = waits && !step.look;

  const goTo = (i) => setPlace({ id: steps[i].id, index: i });
  const next = () => (last ? onClose('done') : goTo(index + 1));
  // Back goes to the last step that only explains: the others would go on again at once.
  let back = index - 1;
  while (back >= 0 && steps[back].done !== undefined) back -= 1;

  useEffect(() => {
    if (step.done && !last) setPlace({ id: steps[index + 1].id, index: index + 1 });
  }, [step.done, step.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Follow the glowing part: pages scroll, reload and open popups while the tutorial runs.
  const target = [].concat(step.target || []).join('\n');
  const inside = step.inside || '';
  useEffect(() => {
    const selectors = target ? target.split('\n') : [];
    let frame;
    let shown = false;
    const follow = () => {
      if (!shown) {
        const el = find(selectors)[0];
        if (el) {
          el.scrollIntoView({ block: 'center', inline: 'center' });
          shown = true;
        }
      }
      const now = areaOf(selectors);
      setArea((was) => (same(was, now) ? was : now));
      setSlot(inside ? document.querySelector(inside) : null);
      frame = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frame);
  }, [step.id, target, inside]);

  useLayoutEffect(() => {
    const put = () => { if (card.current && !slot) setSpot(placeCard(area, card.current)); };
    put();
    window.addEventListener('resize', put);
    return () => window.removeEventListener('resize', put);
  }, [area, slot, step.id, step.text]);

  // An open popup closes when it hears a click outside of it, and takes the focus back.
  // Clicks on the tutorial must not count as such.
  useEffect(() => {
    const el = root.current;
    if (!el) return undefined;
    const stop = (e) => e.stopPropagation();
    ['pointerdown', 'focusin'].forEach((name) => el.addEventListener(name, stop));
    return () => ['pointerdown', 'focusin'].forEach((name) => el.removeEventListener(name, stop));
  }, [inside]);

  useEffect(() => {
    if (!inside) card.current?.focus({ preventScroll: true });
  }, [step.id, inside]);

  const Icon = step.icon;
  const content = (
    <>
      <div className="mb-3 flex items-center gap-3">
        <div
          className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
          role="progressbar" aria-label="Tutorial progress" aria-valuemin={1} aria-valuemax={steps.length} aria-valuenow={index + 1}
        >
          <div className="h-full rounded-full bg-primary transition-all duration-500" style={{ width: `${((index + 1) / steps.length) * 100}%` }} />
        </div>
        <span className="text-[11px] font-semibold text-muted-foreground" data-testid="tour-progress">{index + 1} / {steps.length}</span>
      </div>
      {Icon && (
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-brand">
          <Icon className="h-6 w-6" />
        </div>
      )}
      <p className="text-base font-bold leading-snug text-foreground" id="tour-title" data-testid="tour-title">{step.title}</p>
      <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{step.text}</p>
      <div className="mt-4 flex items-center gap-2">
        {!last && (
          <button
            type="button" onClick={() => onClose('skipped')} data-testid="tour-skip"
            className="rounded-md py-1 text-xs font-semibold text-muted-foreground underline-offset-4 hover:text-foreground hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            Skip tutorial
          </button>
        )}
        <div className="ml-auto flex items-center gap-2">
          {back >= 0 && !last && !waits && (
            <Button type="button" variant="ghost" size="sm" className="h-8 px-2" onClick={() => goTo(back)} aria-label="Back" data-testid="tour-back">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          )}
          <Button type="button" size="sm" className="h-8" onClick={waits && step.act ? step.act : next} data-testid="tour-next">
            {step.next || 'Next'} {!last && <ArrowRight className="ml-1 h-3.5 w-3.5" />}
          </Button>
        </div>
      </div>
    </>
  );

  if (inside) {
    // The popup needs a moment to open
    return slot && createPortal(
      <div className="rounded-2xl border-2 border-primary/40 bg-brand-50 p-4 dark:bg-muted" role="status" data-testid="tour-card" data-step={step.id}>
        {content}
      </div>,
      slot
    );
  }

  const shade = 'pointer-events-auto fixed bg-transparent';
  return createPortal(
    // aria-live: popups hide everything else from screen readers, except live regions
    <div ref={root} className="pointer-events-none fixed inset-0 z-[70]" aria-live="polite" data-testid="guided-tour">
      {area ? (
        <>
          {clickable ? (
            <>
              <div className={shade} style={{ inset: 0, bottom: 'auto', height: area.top }} />
              <div className={shade} style={{ inset: 0, top: area.top + area.height }} />
              <div className={shade} style={{ left: 0, top: area.top, width: area.left, height: area.height }} />
              <div className={shade} style={{ left: area.left + area.width, right: 0, top: area.top, height: area.height }} />
            </>
          ) : <div className={`${shade} inset-0`} />}
          <div
            className="fixed rounded-2xl ring-4 ring-primary transition-all duration-300"
            style={{ ...area, boxShadow: '0 0 0 4px hsl(var(--primary)), 0 0 28px 8px hsl(var(--primary) / 0.65), 0 0 0 200vmax rgb(13 11 9 / 0.68)' }}
            data-testid="tour-spotlight"
          >
            {clickable && (
              <>
                <span className="absolute inset-0 animate-ping rounded-2xl ring-2 ring-primary" />
                <Hand className="absolute -bottom-5 left-1/2 h-8 w-8 animate-bounce fill-white text-ink-900 drop-shadow-lg" />
              </>
            )}
          </div>
        </>
      ) : <div className="pointer-events-auto fixed inset-0 bg-ink-950/70" />}
      <div
        ref={card} tabIndex={-1} role="dialog" aria-labelledby="tour-title"
        className="pointer-events-auto fixed max-h-[calc(100vh-24px)] overflow-y-auto rounded-2xl border border-border bg-background p-5 shadow-2xl outline-none transition-[left,top] duration-300"
        style={{ width: `min(${CARD}px, calc(100vw - ${EDGE * 2}px))`, ...(spot || { visibility: 'hidden', left: 0, top: 0 }) }}
        data-testid="tour-card" data-step={step.id}
      >
        {content}
      </div>
    </div>,
    document.body
  );
}
