"""
Shifts, days off, and what each day of a month counts as.

No database here: everything is passed in, so it is easy to test.
Dates are "YYYY-MM-DD" strings in Indian time.
"""
import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

IST = timezone(timedelta(hours=5, minutes=30))

# What one day counts as
PRESENT, WFH, HALF, LEAVE, UNPAID_LEAVE, ABSENT, OFF, HOLIDAY, UNMARKED, UPCOMING, NOT_EMPLOYED = (
    "present", "wfh", "half_day", "leave", "unpaid_leave", "absent", "weekly_off", "holiday",
    "unmarked", "upcoming", "not_employed")

LEAVE_STATUSES = {"paid_leave": "PL", "sick_leave": "SL", "casual_leave": "CL"}


def now_ist() -> datetime:
    return datetime.now(IST)


def parse_time(value) -> Optional[datetime]:
    """Stored time as an aware datetime. Times without a zone are Indian time."""
    if not value:
        return None
    if not isinstance(value, datetime):
        try:
            value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return value if value.tzinfo else value.replace(tzinfo=IST)


def month_dates(year: int, month: int) -> List[str]:
    return [date(year, month, d).isoformat() for d in range(1, calendar.monthrange(year, month)[1] + 1)]


def dates_between(start: str, end: str) -> List[str]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def day_of(value) -> Optional[str]:
    """'2026-04-01T00:00:00' or a date -> '2026-04-01'; None when empty or not a date."""
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


# ==================== Shifts ====================

def _clock(text: str):
    hour, minute = text.split(":")
    return int(hour), int(minute)


def shift_for(staff: dict, rules: dict) -> dict:
    shifts = {s["shift_id"]: s for s in rules["shifts"]}
    return shifts.get(staff.get("shift_id")) or shifts.get(rules.get("default_shift_id")) or rules["shifts"][0]


def is_overnight(shift: dict) -> bool:
    return _clock(shift["end"]) <= _clock(shift["start"])


def shift_start(shift: dict, day: str) -> datetime:
    hour, minute = _clock(shift["start"])
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), IST).replace(hour=hour, minute=minute)


def shift_minutes(shift: dict) -> int:
    """Working minutes in the shift, without the break."""
    (sh, sm), (eh, em) = _clock(shift["start"]), _clock(shift["end"])
    total = (eh * 60 + em) - (sh * 60 + sm)
    if total <= 0:
        total += 24 * 60
    return max(60, total - int(shift.get("break_minutes") or 0))


def work_date(shift: dict, moment: datetime) -> str:
    """The day a check-in belongs to. Someone on a 22:00-06:00 shift who comes in at
    00:20 is working the shift that began yesterday."""
    local = moment.astimezone(IST)
    today = local.date()
    if not is_overnight(shift):
        return today.isoformat()
    options = [(today + timedelta(days=d)).isoformat() for d in (-1, 0)]
    return min(options, key=lambda d: abs((local - shift_start(shift, d)).total_seconds()))


def late_minutes(shift: dict, day: str, check_in: datetime) -> int:
    """Minutes after the shift start, or 0 when inside the allowed grace time."""
    late = int((check_in - shift_start(shift, day)).total_seconds() // 60)
    return late if late > int(shift.get("grace_minutes") or 0) else 0


def worked_minutes(record: dict, shift: dict) -> Optional[int]:
    """Time at work without breaks; None until both times are known."""
    start, end = parse_time(record.get("check_in")), parse_time(record.get("check_out"))
    if not start or not end or end <= start:
        return None
    total = int((end - start).total_seconds() // 60)
    planned_break = int(shift.get("break_minutes") or 0) if total > 5 * 60 else 0
    return max(0, total - max(int(record.get("break_minutes") or 0), planned_break))


def status_for_hours(status: str, minutes: Optional[int], shift: dict) -> str:
    """Optional company rule: too few hours makes the day a half day or absent."""
    if status not in (PRESENT, HALF) or minutes is None:
        return status
    half_from, full_from = float(shift.get("min_half_day_hours") or 0), float(shift.get("min_full_day_hours") or 0)
    if half_from and minutes < half_from * 60:
        return ABSENT
    if full_from and minutes < full_from * 60:
        return HALF
    return status


# ==================== Days off ====================

def weekly_offs_for(staff: dict, rules: dict) -> set:
    own = staff.get("weekly_offs")
    return set(own if isinstance(own, list) and own else rules.get("weekly_offs") or [])


def is_weekly_off(day: str, staff: dict, rules: dict) -> bool:
    when = date.fromisoformat(day)
    if when.weekday() in weekly_offs_for(staff, rules):
        return True
    # Some companies close only on certain Saturdays, e.g. the 2nd and 4th.
    return when.weekday() == 5 and ((when.day - 1) // 7 + 1) in (rules.get("saturday_off_weeks") or [])


def holiday_name(day: str, rules: dict) -> Optional[str]:
    return next((h["name"] for h in rules.get("holidays") or [] if h["date"] == day), None)


def is_working_day(day: str, staff: dict, rules: dict) -> bool:
    return not is_weekly_off(day, staff, rules) and holiday_name(day, rules) is None


def employed_on(day: str, staff: dict) -> bool:
    joined, left = day_of(staff.get("date_of_joining")), day_of(staff.get("last_working_day"))
    return not (joined and day < joined) and not (left and day > left)


# ==================== What each day counts as ====================

def leave_is_paid(leave_type: Optional[str], rules: dict) -> bool:
    info = (rules.get("leave_limits") or {}).get(leave_type or "")
    return bool(info.get("paid", True)) if info else True


def classify_day(day: str, staff: dict, record: Optional[dict], rules: dict, today: str) -> dict:
    """{"kind", "pay" (0, 0.5 or 1), "off", "leave_type", "holiday"}"""
    holiday = holiday_name(day, rules)
    off = is_weekly_off(day, staff, rules)
    result = {"kind": UNMARKED, "pay": 0.0, "off": bool(off or holiday), "leave_type": None, "holiday": holiday}

    if not employed_on(day, staff):
        return {**result, "kind": NOT_EMPLOYED}

    status = (record or {}).get("status")
    leave_type = (record or {}).get("leave_type")
    if status == "present":
        return {**result, "kind": PRESENT, "pay": 1.0}
    if status == "wfh":
        return {**result, "kind": WFH, "pay": 1.0, "leave_type": leave_type}
    if status == "half_day":
        # The other half may be covered by a paid half-day leave.
        covered = bool(leave_type) and leave_is_paid(leave_type, rules)
        return {**result, "kind": HALF, "pay": 1.0 if covered else 0.5, "leave_type": leave_type}
    if status in LEAVE_STATUSES or status == "unpaid_leave":
        leave_type = leave_type or LEAVE_STATUSES.get(status)
        paid = status != "unpaid_leave" and leave_is_paid(leave_type, rules)
        return {**result, "kind": LEAVE if paid else UNPAID_LEAVE, "pay": 1.0 if paid else 0.0, "leave_type": leave_type}
    if status == "absent":
        return {**result, "kind": ABSENT}

    if holiday:
        return {**result, "kind": HOLIDAY, "pay": 1.0}
    if off:
        return {**result, "kind": OFF, "pay": 1.0}
    if day > today:
        return {**result, "kind": UPCOMING, "pay": 1.0}
    paid_if_unmarked = (rules.get("payroll") or {}).get("unmarked_days") == "paid"
    return {**result, "pay": 1.0 if paid_if_unmarked else 0.0}


def summarise_month(staff: dict, records: Iterable[dict], rules: dict, year: int, month: int, today: str) -> dict:
    """Every day of the month for one person, and the totals salary needs."""
    by_day = {r["date"]: r for r in records}
    shift = shift_for(staff, rules)
    days: Dict[str, dict] = {}
    count = {k: 0 for k in (PRESENT, WFH, HALF, LEAVE, UNPAID_LEAVE, ABSENT, OFF, HOLIDAY, UNMARKED, UPCOMING, NOT_EMPLOYED)}
    late_days = late_total = no_checkout = worked_on_off = overtime = 0
    threshold = int(((rules.get("payroll") or {}).get("overtime") or {}).get("min_minutes") or 0)

    for day in month_dates(year, month):
        record = by_day.get(day)
        info = classify_day(day, staff, record, rules, today)
        days[day] = info
        count[info["kind"]] += 1
        if not record or info["kind"] == NOT_EMPLOYED:
            continue
        if record.get("is_late") and not info["off"]:
            late_days += 1
            late_total += int(record.get("late_minutes") or 0)
        if record.get("check_in") and not record.get("check_out") and day < today:
            no_checkout += 1
        if info["kind"] in (PRESENT, WFH, HALF):
            if info["off"]:
                worked_on_off += 1
            minutes = worked_minutes(record, shift)
            if minutes is not None:
                # On a day off every hour is extra; otherwise only time after the shift.
                extra = minutes if info["off"] else minutes - shift_minutes(shift)
                if extra > 0 and extra >= threshold:
                    overtime += extra

    return {
        "days": days,
        "count": count,
        "late_days": late_days,
        "late_minutes": late_total,
        "no_checkout_days": no_checkout,
        "worked_on_off_days": worked_on_off,
        "overtime_minutes": overtime,
        "shift_minutes": shift_minutes(shift),
    }


def pay_days(summary: dict, basis: str, late_cut_days: float = 0) -> dict:
    """How many of the month's days are paid.

    calendar  salary / days in the month; weekly offs and holidays are paid days
    working   salary / working days only
    """
    days = list(summary["days"].values())
    if basis == "working":
        days = [d for d in days if not d["off"]]
    total = len(days)
    employed = [d for d in days if d["kind"] != NOT_EMPLOYED]
    lost = sum(1 - d["pay"] for d in employed)

    # Someone who did not work or take paid leave all month is not paid for Sundays alone.
    came = any(d["pay"] > 0 and d["kind"] not in (OFF, HOLIDAY) for d in summary["days"].values())
    if not came:
        lost = len(employed)
    lost = min(len(employed), lost + late_cut_days)
    return {"total": total, "employed": len(employed), "lop": lost, "paid": len(employed) - lost}
