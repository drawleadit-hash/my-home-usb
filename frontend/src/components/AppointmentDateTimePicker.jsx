import React, { useMemo, useState } from 'react';
import { Calendar as CalendarIcon, Clock, Sun, Sunrise, Moon, CheckCircle } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Calendar } from './ui/calendar';

// Values stay in the same shape the old <input type="date|time"> produced:
// date "YYYY-MM-DD" (local) and time "HH:mm" (24h).

const ymd = (d) => d.toLocaleDateString('en-CA');
const parseYmd = (s) => (s ? new Date(`${s}T00:00:00`) : null);

const toMinutes = (t) => {
  const [h, m] = t.split(':').map(Number);
  return h * 60 + m;
};

const fmtTime = (t) => {
  const [h, m] = t.split(':').map(Number);
  const suffix = h >= 12 ? 'PM' : 'AM';
  const h12 = h % 12 === 0 ? 12 : h % 12;
  return `${h12}:${String(m).padStart(2, '0')} ${suffix}`;
};

// 30-minute slots from 9:00 AM to 7:00 PM
const SLOTS = [];
for (let min = 9 * 60; min <= 19 * 60; min += 30) {
  SLOTS.push(`${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`);
}

const GROUPS = [
  { key: 'morning', label: 'Morning', icon: Sunrise, test: (m) => m < 12 * 60 },
  { key: 'afternoon', label: 'Afternoon', icon: Sun, test: (m) => m >= 12 * 60 && m < 16 * 60 },
  { key: 'evening', label: 'Evening', icon: Moon, test: (m) => m >= 16 * 60 },
];

const DAYS_SHOWN = 14;

export function AppointmentDateTimePicker({ date, time, onChange, testIdPrefix = 'appointment' }) {
  const [calendarOpen, setCalendarOpen] = useState(false);

  const today = useMemo(() => {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    return d;
  }, []);
  const todayStr = ymd(today);

  const days = useMemo(() => {
    const list = [];
    for (let i = 0; i < DAYS_SHOWN; i++) {
      const d = new Date(today);
      d.setDate(today.getDate() + i);
      list.push(d);
    }
    return list;
  }, [today]);

  const dateInStrip = days.some((d) => ymd(d) === date);
  const selectedDate = parseYmd(date);

  // Keep an existing off-grid time (e.g. 10:15 when editing) visible and selected.
  const slots = useMemo(() => {
    const all = time && !SLOTS.includes(time) ? [...SLOTS, time] : SLOTS;
    return all.slice().sort((a, b) => toMinutes(a) - toMinutes(b));
  }, [time]);

  const now = new Date();
  const nowMinutes = now.getHours() * 60 + now.getMinutes();
  const isPastSlot = (t) => date === todayStr && toMinutes(t) <= nowMinutes;

  const setDate = (newDate) => {
    // Drop a time that is already past when switching to today.
    const keepTime = time && !(newDate === todayStr && toMinutes(time) <= nowMinutes);
    onChange({ date: newDate, time: keepTime ? time : '' });
  };

  const chipBase =
    'flex flex-col items-center justify-center rounded-xl border transition-all shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40';
  const chipOn = 'border-primary bg-primary text-primary-foreground shadow-sm';
  const chipOff = 'border-gray-200 bg-white text-gray-700 hover:border-primary/50 hover:bg-primary-soft';

  return (
    <div className="space-y-4">
      {/* Date */}
      <div>
        <div className="flex items-center justify-between mb-2">
          <span className="text-sm font-medium">Appointment Date *</span>
          <Popover open={calendarOpen} onOpenChange={setCalendarOpen}>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:text-primary-hover"
                data-testid={`${testIdPrefix}-date-calendar-btn`}
              >
                <CalendarIcon className="h-3.5 w-3.5" />
                Pick from calendar
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-auto p-0 rounded-xl" align="end">
              <Calendar
                mode="single"
                selected={selectedDate || undefined}
                defaultMonth={selectedDate || today}
                disabled={{ before: today }}
                onSelect={(d) => {
                  if (d) {
                    setDate(ymd(d));
                    setCalendarOpen(false);
                  }
                }}
                initialFocus
              />
            </PopoverContent>
          </Popover>
        </div>

        <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1 scrollbar-thin" data-testid={`${testIdPrefix}-date`}>
          {!dateInStrip && selectedDate && (
            <button
              type="button"
              className={`${chipBase} ${chipOn} w-[58px] h-[68px]`}
              onClick={() => setCalendarOpen(true)}
            >
              <span className="text-[10px] uppercase tracking-wide opacity-90">
                {selectedDate.toLocaleDateString('en-IN', { weekday: 'short' })}
              </span>
              <span className="text-lg font-semibold leading-tight">{selectedDate.getDate()}</span>
              <span className="text-[10px] opacity-90">
                {selectedDate.toLocaleDateString('en-IN', { month: 'short' })}
              </span>
            </button>
          )}
          {days.map((d, i) => {
            const value = ymd(d);
            const active = value === date;
            const top = i === 0 ? 'Today' : i === 1 ? 'Tmrw' : d.toLocaleDateString('en-IN', { weekday: 'short' });
            return (
              <button
                key={value}
                type="button"
                data-testid={`${testIdPrefix}-date-${value}`}
                className={`${chipBase} ${active ? chipOn : chipOff} w-[58px] h-[68px]`}
                onClick={() => setDate(value)}
              >
                <span className={`text-[10px] uppercase tracking-wide ${active ? 'opacity-90' : 'text-gray-500'}`}>{top}</span>
                <span className="text-lg font-semibold leading-tight">{d.getDate()}</span>
                <span className={`text-[10px] ${active ? 'opacity-90' : 'text-gray-400'}`}>
                  {d.toLocaleDateString('en-IN', { month: 'short' })}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Time */}
      <div>
        <span className="text-sm font-medium block mb-2">Appointment Time *</span>
        {!date ? (
          <div className="flex items-center gap-2 rounded-xl border border-dashed border-gray-200 bg-gray-50 px-3 py-4 text-xs text-gray-500">
            <Clock className="h-4 w-4" />
            Choose a date first to see the time slots
          </div>
        ) : (
          <div className="space-y-2.5 max-h-56 overflow-y-auto pr-1" data-testid={`${testIdPrefix}-time`}>
            {GROUPS.map((g) => {
              const groupSlots = slots.filter((t) => g.test(toMinutes(t)));
              if (!groupSlots.length) return null;
              const Icon = g.icon;
              return (
                <div key={g.key}>
                  <div className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-gray-400 mb-1.5">
                    <Icon className="h-3.5 w-3.5" />
                    {g.label}
                  </div>
                  <div className="grid grid-cols-4 gap-1.5">
                    {groupSlots.map((t) => {
                      const active = t === time;
                      const past = isPastSlot(t) && !active;
                      return (
                        <button
                          key={t}
                          type="button"
                          disabled={past}
                          data-testid={`${testIdPrefix}-time-${t}`}
                          className={`h-9 rounded-lg border text-xs font-medium transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${
                            active
                              ? chipOn
                              : past
                                ? 'border-gray-100 bg-gray-50 text-gray-300 line-through cursor-not-allowed'
                                : chipOff
                          }`}
                          onClick={() => onChange({ date, time: t })}
                        >
                          {fmtTime(t)}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Summary */}
      {date && time && selectedDate && (
        <div className="flex items-center gap-2 rounded-xl bg-primary-soft px-3 py-2.5 text-sm text-primary-strong">
          <CheckCircle className="h-4 w-4 shrink-0" />
          <span>
            {selectedDate.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'short', year: 'numeric' })}
            <span className="mx-1.5 opacity-50">•</span>
            {fmtTime(time)}
          </span>
        </div>
      )}
    </div>
  );
}

export default AppointmentDateTimePicker;
