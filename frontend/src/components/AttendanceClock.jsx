import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { LogIn, LogOut, Coffee, Play, Loader2, MapPin, CheckCircle2 } from 'lucide-react';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// Login accounts that are not company employees — no attendance clock.
const NON_EMPLOYEE_ROLES = new Set(['vendor', 'client', 'prospect', 'super_admin', 'drawlead_marketing']);

// Explicit colours: the theme re-maps green/emerald to the brick brand scale.
const PILL = {
  working: 'border-[#ABEFC6] bg-[#ECFDF3] text-[#067647] dark:border-[#067647]/50 dark:bg-[#067647]/15 dark:text-[#75E0A7]',
  break: 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708] dark:border-[#B54708]/50 dark:bg-[#B54708]/15 dark:text-[#FEC84B]',
  done: 'border-border bg-muted text-muted-foreground',
};
const BTN = 'inline-flex h-9 shrink-0 items-center gap-1.5 rounded-xl border px-1.5 text-[13px] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60 min-[375px]:px-2 sm:px-3';

const fmtClock = (iso) => (iso ? new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true, timeZone: 'Asia/Kolkata' }).toUpperCase() : '');
const fmtDur = (mins) => {
  const m = Math.max(0, Math.floor(mins || 0));
  const h = Math.floor(m / 60);
  return h ? `${h}h ${m % 60}m` : `${m}m`;
};

function breakMinutes(breaks, untilMs) {
  return (breaks || []).reduce((sum, b) => {
    const s = b.start ? new Date(b.start).getTime() : null;
    const e = b.end ? new Date(b.end).getTime() : untilMs;
    return s ? sum + Math.max(0, (e - s) / 60000) : sum;
  }, 0);
}

function getPosition() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error('This browser does not support GPS location.'));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ latitude: pos.coords.latitude, longitude: pos.coords.longitude, accuracy: pos.coords.accuracy }),
      (err) => {
        if (err.code === 1) reject(new Error('Location permission denied. Allow location access for this site in your browser settings, then try again.'));
        else if (err.code === 3) reject(new Error('Getting your location timed out. Move to an open area or turn on GPS and try again.'));
        else reject(new Error('Could not get your location. Turn on GPS / location services and try again.'));
      },
      { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 },
    );
  });
}

/** Check In · Break Out / Break In · Clock Out, with GPS on every punch. */
export default function AttendanceClock({ role, compact = false }) {
  // `compact` = the page adds its own header buttons, so wait for a wider screen before showing words.
  const detailCls = compact ? 'hidden xl:inline' : 'hidden sm:inline';
  const labelCls = compact ? 'hidden xl:inline' : 'hidden md:inline';
  const enabled = !!role && !NON_EMPLOYEE_ROLES.has(role);
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(null); // 'check-in' | 'break-start' | 'break-end' | 'check-out'
  const [confirmOut, setConfirmOut] = useState(false);
  const [now, setNow] = useState(Date.now());

  const load = useCallback(async () => {
    try {
      const res = await axios.get(`${API}/hr/my-status`, { withCredentials: true });
      setStatus(res.data);
    } catch { /* keep the last known state */ }
  }, []);

  useEffect(() => {
    if (!enabled) return undefined;
    load();
    const poll = setInterval(load, 120000);
    const onFocus = () => load();
    window.addEventListener('focus', onFocus);
    return () => { clearInterval(poll); window.removeEventListener('focus', onFocus); };
  }, [enabled, load]);

  useEffect(() => {
    if (!status?.checked_in || status?.checked_out) return undefined;
    const t = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(t);
  }, [status?.checked_in, status?.checked_out]);

  if (!enabled || !status?.has_staff_profile) return null;

  const punch = async (action, okMsg) => {
    setBusy(action);
    try {
      const loc = await getPosition();
      const res = await axios.post(`${API}/hr/${action}`, loc, { withCredentials: true });
      if (res.data?.attendance) setStatus(res.data.attendance); else await load();
      setNow(Date.now());
      const late = action === 'check-in' && res.data?.is_late ? ` (late by ${fmtDur(res.data.late_minutes)})` : '';
      toast.success(`${okMsg}${late}`, { description: `GPS location recorded (±${Math.round(loc.accuracy || 0)} m)` });
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Something went wrong');
      load();
    } finally {
      setBusy(null);
    }
  };

  const endMs = status.checked_out && status.check_out_time ? new Date(status.check_out_time).getTime() : now;
  const brkMins = breakMinutes(status.breaks, endMs);
  const workedMins = status.check_in_time ? (endMs - new Date(status.check_in_time).getTime()) / 60000 - brkMins : 0;
  const currentBreakMins = status.on_break && status.current_break_start ? (now - new Date(status.current_break_start).getTime()) / 60000 : 0;
  const spin = <Loader2 className="h-4 w-4 animate-spin" />;

  // ── Not checked in yet ──
  if (!status.checked_in) {
    return (
      <button
        type="button"
        onClick={() => punch('check-in', 'Checked in')}
        disabled={!!busy}
        className={`${BTN} border-[#067647] bg-[#079455] text-white shadow-sm hover:bg-[#067647]`}
        data-testid="attendance-check-in"
        title="Check in — your GPS location will be recorded"
      >
        {busy ? spin : <LogIn className="h-4 w-4" />}
        <span className="hidden sm:inline">{busy ? 'Locating…' : 'Check In'}</span>
        <MapPin className="hidden h-3.5 w-3.5 opacity-80 md:inline" />
      </button>
    );
  }

  // ── Day finished ──
  if (status.checked_out) {
    return (
      <span className={`${BTN} cursor-default ${PILL.done}`} data-testid="attendance-done" title={`In ${fmtClock(status.check_in_time)} · Out ${fmtClock(status.check_out_time)} · Break ${fmtDur(brkMins)}`}>
        <CheckCircle2 className="h-4 w-4" />
        <span className={detailCls}>Out {fmtClock(status.check_out_time)} ·</span>
        <span>{fmtDur(workedMins)}</span>
      </span>
    );
  }

  // ── Working / on break ──
  return (
    <div className="flex items-center gap-1 sm:gap-2" data-testid="attendance-clock">
      {status.on_break ? (
        <span className={`${BTN} cursor-default ${PILL.break}`} data-testid="attendance-status" title={`Checked in ${fmtClock(status.check_in_time)} · worked ${fmtDur(workedMins)}`}>
          <Coffee className="hidden h-4 w-4 sm:block" />
          <span className={detailCls}>On Break ·</span>
          <span>{fmtDur(currentBreakMins)}</span>
        </span>
      ) : (
        <span className={`${BTN} cursor-default ${PILL.working}`} data-testid="attendance-status" title={brkMins ? `Breaks today: ${fmtDur(brkMins)}` : 'Worked time excludes breaks'}>
          <LogIn className="hidden h-4 w-4 sm:block" />
          <span className={detailCls}>In {fmtClock(status.check_in_time)} ·</span>
          <span>{fmtDur(workedMins)}</span>
        </span>
      )}

      {status.on_break ? (
        <button
          type="button"
          onClick={() => punch('break-end', 'Break ended — back to work')}
          disabled={!!busy}
          className={`${BTN} ${PILL.working} hover:brightness-95`}
          data-testid="attendance-break-end"
          title="End break"
          aria-label="End break"
        >
          {busy === 'break-end' ? spin : <Play className="h-4 w-4" />}
          <span className={labelCls}>Break In</span>
        </button>
      ) : (
        <button
          type="button"
          onClick={() => punch('break-start', 'Break started')}
          disabled={!!busy}
          className={`${BTN} border-[#FEDF89] bg-card text-[#B54708] hover:bg-[#FFFAEB] dark:border-[#B54708]/50 dark:text-[#FEC84B] dark:hover:bg-[#B54708]/15`}
          data-testid="attendance-break-start"
          title="Start a break"
          aria-label="Start a break"
        >
          {busy === 'break-start' ? spin : <Coffee className="h-4 w-4" />}
          <span className={labelCls}>Break Out</span>
        </button>
      )}

      <button
        type="button"
        onClick={() => setConfirmOut(true)}
        disabled={!!busy}
        className={`${BTN} border-border bg-card text-muted-foreground hover:border-red-200 hover:bg-red-50 hover:text-red-600`}
        data-testid="attendance-check-out"
        title="Clock out for the day"
        aria-label="Clock out for the day"
      >
        {busy === 'check-out' ? spin : <LogOut className="h-4 w-4" />}
        <span className={labelCls}>Clock Out</span>
      </button>

      <AlertDialog open={confirmOut} onOpenChange={setConfirmOut}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Clock out for today?</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3">
                <div className="grid grid-cols-3 gap-2 rounded-xl border border-border bg-muted/40 p-3 text-center">
                  <div><p className="text-[11px] uppercase tracking-wide text-muted-foreground">Checked in</p><p className="text-sm font-semibold text-foreground">{fmtClock(status.check_in_time)}</p></div>
                  <div><p className="text-[11px] uppercase tracking-wide text-muted-foreground">Breaks</p><p className="text-sm font-semibold text-foreground">{fmtDur(brkMins)}</p></div>
                  <div><p className="text-[11px] uppercase tracking-wide text-muted-foreground">Worked</p><p className="text-sm font-semibold text-foreground">{fmtDur(workedMins)}</p></div>
                </div>
                <p className="flex items-center gap-1.5 text-xs"><MapPin className="h-3.5 w-3.5" /> Your current GPS location will be recorded with the check-out.{status.on_break ? ' Your open break will be ended.' : ''}</p>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => punch('check-out', 'Clocked out — have a good evening')} className="bg-red-600 hover:bg-red-700" data-testid="attendance-check-out-confirm">
              Clock Out
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
