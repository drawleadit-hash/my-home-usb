"""
Check-in, breaks, HR marking and imports for companies on the standard engine.

One record per person per day. The day is the day the shift began, so a night shift
is one record even though it ends the next morning.
"""
import calendar
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from core.database import db
from hr_engine.workdays import (
    IST, classify_day, day_of, employed_on, is_overnight, late_minutes, now_ist, parse_time, shift_for,
    status_for_hours, summarise_month, work_date, worked_minutes)

# A check-out must come within this time of the check-in. After that the day stays
# without a check-out and HR fills it in.
OPEN_HOURS = 20
MARKS = {"P": ("present", None), "A": ("absent", None), "Halfday": ("half_day", None), "WFH": ("wfh", "WFH")}
STAFF_LIST = {"_id": 0, "staff_id": 1, "name": 1, "department": 1, "designation": 1, "employee_code": 1, "phone": 1,
              "shift_id": 1, "weekly_offs": 1, "date_of_joining": 1, "last_working_day": 1}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def locked_until(year: int, month: int) -> Optional[str]:
    """Last day HR can no longer change, because that month's salary is approved."""
    run = await db.payroll_runs.find_one({"year": year, "month": month, "status": {"$in": ["approved", "paid"]}},
                                         {"_id": 0, "counted_until": 1})
    return run["counted_until"] if run else None


async def check_not_locked(days: List[str]):
    for prefix in sorted({d[:7] for d in days}):
        limit = await locked_until(int(prefix[:4]), int(prefix[5:]))
        if limit and any(d[:7] == prefix and d <= limit for d in days):
            name = f"{calendar.month_name[int(prefix[5:])]} {prefix[:4]}"
            raise HTTPException(status_code=409, detail=f"Salary for {name} is already approved. The owner must reopen it first.")


# ==================== Check-in, break, check-out ====================

async def _open_record(staff_id: str, now: datetime) -> Optional[dict]:
    """The record still waiting for a check-out: today's, or last night's."""
    since = (now.astimezone(IST).date() - timedelta(days=1)).isoformat()
    async for record in db.attendance.find({"staff_id": staff_id, "date": {"$gte": since}}, {"_id": 0}).sort("date", -1):
        start = parse_time(record.get("check_in"))
        if start and not record.get("check_out") and timedelta(0) <= now - start <= timedelta(hours=OPEN_HOURS):
            return record
    return None


async def current_record(staff: dict, rules: dict, now: Optional[datetime] = None) -> Optional[dict]:
    now = now or datetime.now(timezone.utc)
    record = await _open_record(staff["staff_id"], now)
    return record or await db.attendance.find_one(
        {"staff_id": staff["staff_id"], "date": work_date(shift_for(staff, rules), now)}, {"_id": 0})


async def check_in(staff: dict, rules: dict, location: Optional[dict], user_id: str, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if await _open_record(staff["staff_id"], now):
        raise HTTPException(status_code=400, detail="You are already checked in")
    shift = shift_for(staff, rules)
    day = work_date(shift, now)
    if staff.get("status") != "active" or not employed_on(day, staff):
        raise HTTPException(status_code=400, detail="You cannot check in on this date. Please contact HR.")
    before = await db.attendance.find_one({"staff_id": staff["staff_id"], "date": day}, {"_id": 0})
    if before and before.get("check_in"):
        raise HTTPException(status_code=400, detail="You have already worked today. Ask HR if your times are wrong.")
    if before and before.get("leave_id") and before["status"] not in ("wfh", "half_day"):
        raise HTTPException(status_code=400, detail="You are on leave today. Ask HR to cancel the leave first.")

    # Half-day leave and approved work from home stay as they are.
    keeps_leave = bool(before and before.get("leave_id"))
    late = 0 if (before or {}).get("status") == "half_day" else late_minutes(shift, day, now)
    fields = {
        "staff_name": staff.get("name"), "department": staff.get("department") or "",
        "check_in": now.isoformat(), "check_in_location": location, "check_out": None, "check_out_location": None,
        "breaks": [], "break_minutes": 0, "work_hours": 0,
        "is_late": late > 0, "late_minutes": late,
        "status": before["status"] if keeps_leave else "present",
        "leave_type": before.get("leave_type") if keeps_leave else None,
        "source": "gps" if location else "app", "recorded_by": user_id, "updated_at": now_iso(),
    }
    if before:
        await db.attendance.update_one({"staff_id": staff["staff_id"], "date": day, "check_in": None}, {"$set": fields})
    else:
        try:
            await db.attendance.insert_one({"attendance_id": f"att_{uuid.uuid4().hex[:12]}", "staff_id": staff["staff_id"],
                                            "date": day, "created_at": now_iso(), **fields})
        except DuplicateKeyError:  # pressed twice quickly
            raise HTTPException(status_code=400, detail="You are already checked in")
    return await db.attendance.find_one({"staff_id": staff["staff_id"], "date": day}, {"_id": 0})


async def open_record_or_error(staff: dict) -> dict:
    record = await _open_record(staff["staff_id"], datetime.now(timezone.utc))
    if not record:
        raise HTTPException(status_code=400, detail="You are not checked in")
    return record


async def check_out(record: dict, staff: dict, rules: dict, location: Optional[dict], now: datetime) -> dict:
    """`record` already has its breaks closed."""
    shift = shift_for(staff, rules)
    update = {"check_out": now.isoformat(), "check_out_location": location, "breaks": record.get("breaks") or [],
              "break_minutes": record.get("break_minutes") or 0, "updated_at": now_iso()}
    record = {**record, **update}
    update.update(_hours(record, shift))
    await db.attendance.update_one({"staff_id": staff["staff_id"], "date": record["date"]}, {"$set": update})
    return {**record, **update}


def _hours(record: dict, shift: dict) -> dict:
    start, end = parse_time(record.get("check_in")), parse_time(record.get("check_out"))
    if not start or not end or end <= start:
        return {"gross_hours": 0, "work_hours": 0}
    gross = (end - start).total_seconds() / 3600
    result = {"gross_hours": round(gross, 2),
              "work_hours": round(max(0.0, gross - (record.get("break_minutes") or 0) / 60), 2)}
    if not record.get("leave_id"):
        result["status"] = status_for_hours(record["status"], worked_minutes(record, shift), shift)
    return result


# ==================== HR ====================

async def mark(staff_id: str, day: str, code: str, remarks: Optional[str], rules: dict, user_id: str) -> dict:
    """HR sets one day. `code`: P, A, Halfday, WFH, a leave code, or CLEAR."""
    day = day_of(day)
    staff = await db.staff.find_one({"staff_id": staff_id}, {"_id": 0})
    if not staff:
        raise HTTPException(status_code=404, detail="Employee not found")
    if not day or not employed_on(day, staff):
        raise HTTPException(status_code=400, detail="The employee was not working here on this date")
    await check_not_locked([day])
    before = await db.attendance.find_one({"staff_id": staff_id, "date": day}, {"_id": 0})
    if before and before.get("leave_id"):
        raise HTTPException(status_code=409, detail="There is an approved leave on this day. Cancel the leave first.")

    if code == "CLEAR":
        await db.attendance.delete_one({"staff_id": staff_id, "date": day})
        return {"status": "cleared"}
    if code in MARKS:
        status, leave_type = MARKS[code]
        if day > now_ist().date().isoformat():
            raise HTTPException(status_code=400, detail="This date is still to come")
    elif code in rules["leave_limits"]:
        leave_type = code
        status = {"PL": "paid_leave", "SL": "sick_leave", "CL": "casual_leave"}.get(code, "paid_leave")
        if not rules["leave_limits"][code]["paid"]:
            status = "unpaid_leave"
    else:
        raise HTTPException(status_code=400, detail="Choose a status from the list")

    fields = {"status": status, "leave_type": leave_type, "remarks": (remarks or "")[:300], "staff_name": staff["name"],
              "department": staff.get("department") or "", "marked_by": user_id, "updated_at": now_iso()}
    if status not in ("present", "wfh"):
        fields.update(is_late=False, late_minutes=0)
    new = {"attendance_id": f"att_{uuid.uuid4().hex[:12]}", "check_in": None, "check_out": None, "work_hours": 0,
           "source": "manual", "created_at": now_iso(), "is_late": False, "late_minutes": 0}
    await db.attendance.update_one(
        {"staff_id": staff_id, "date": day},
        {"$set": fields, "$setOnInsert": {k: v for k, v in new.items() if k not in fields}}, upsert=True)
    return {"status": "marked"}


async def set_times(staff_id: str, day: str, check_in_text: str, check_out_text: str, rules: dict, user_id: str) -> dict:
    """HR corrects the times of one day ("09:30", "18:10")."""
    staff = await db.staff.find_one({"staff_id": staff_id}, {"_id": 0})
    if not staff:
        raise HTTPException(status_code=404, detail="Employee not found")
    if not check_in_text:
        raise HTTPException(status_code=400, detail="Enter the check-in time")
    record, error = await save_times(staff, day, check_in_text, check_out_text, "present", "manual", user_id, rules, by_hr=True)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return record


async def staff_in_month(year: int, month: int, fields: Optional[dict] = None) -> List[dict]:
    """Everyone who worked here for at least one day of the month."""
    first = f"{year:04d}-{month:02d}-01"
    last = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
    staff = await db.staff.find({"$or": [{"status": "active"}, {"last_working_day": {"$gte": first}}]},
                                fields or {"_id": 0}).sort("name", 1).to_list(None)
    return [s for s in staff if not (day_of(s.get("date_of_joining")) or first) > last
            and not (day_of(s.get("last_working_day")) or last) < first]


async def records_by_staff(year: int, month: int, staff_id: Optional[str] = None) -> dict:
    prefix = f"{year:04d}-{month:02d}"
    query = {"date": {"$gte": f"{prefix}-01", "$lte": f"{prefix}-31"}}
    if staff_id:
        query["staff_id"] = staff_id
    result: dict = {}
    async for record in db.attendance.find(query, {"_id": 0, "check_in_location": 0, "check_out_location": 0}):
        result.setdefault(record["staff_id"], []).append(record)
    return result


def day_list(summary: dict, records: List[dict]) -> List[dict]:
    """Every day of a month in the form the screens use."""
    by_day = {r["date"]: r for r in records}
    result = []
    for day, info in summary["days"].items():
        record = (by_day.get(day) or {}) if info["kind"] != "not_employed" else {}
        result.append({
            "date": day, "status": record.get("status") or info["kind"], "kind": info["kind"], "off": info["off"],
            "holiday": info["holiday"], "leave_type": info["leave_type"],
            "check_in": record.get("check_in"), "check_out": record.get("check_out"),
            "break_minutes": record.get("break_minutes") or 0, "work_hours": record.get("work_hours") or 0,
            "is_late": record.get("is_late", False), "late_minutes": record.get("late_minutes") or 0})
    return result


def month_totals(summary: dict) -> dict:
    count = summary["count"]
    return {
        "present": count["present"] + count["wfh"] + count["half_day"] * 0.5, "absent": count["absent"],
        "half_days": count["half_day"], "leaves": count["leave"] + count["unpaid_leave"], "wfh": count["wfh"],
        "unmarked": count["unmarked"], "late_count": summary["late_days"], "total_late_minutes": summary["late_minutes"],
        "working_days": sum(1 for d in summary["days"].values() if not d["off"])}


async def monthly(year: int, month: int, rules: dict) -> dict:
    today = now_ist().date().isoformat()
    records = await records_by_staff(year, month)
    result = []
    for staff in await staff_in_month(year, month, STAFF_LIST):
        mine = records.get(staff["staff_id"], [])
        summary = summarise_month(staff, mine, rules, year, month, today)
        result.append({
            "staff_id": staff["staff_id"], "name": staff["name"], "employee_code": staff.get("employee_code"),
            "department": staff.get("department"),
            "days": {str(int(d["date"][8:])): d for d in day_list(summary, mine)},
            "summary": month_totals(summary)})
    return {"month": month, "year": year, "days_in_month": calendar.monthrange(year, month)[1], "staff": result}


async def day_states(day: str, rules: dict) -> List[tuple]:
    """[(employee, record or None, what the day counts as)] for one date."""
    today = now_ist().date().isoformat()
    records = {r["staff_id"]: r async for r in db.attendance.find({"date": day}, {"_id": 0})}
    result = []
    for staff in await staff_in_month(int(day[:4]), int(day[5:7]), STAFF_LIST):
        if employed_on(day, staff):
            record = records.get(staff["staff_id"])
            result.append((staff, record, classify_day(day, staff, record, rules, today)))
    return result


# ==================== Fingerprint machine and sheets ====================

TIME_FORMATS = ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p", "%I:%M%p")
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y")
IMPORT_STATUS = {"present": "present", "p": "present", "absent": "absent", "a": "absent", "half_day": "half_day",
                 "half day": "half_day", "halfday": "half_day", "hd": "half_day", "wfh": "wfh"}


def read_day(text) -> Optional[str]:
    text = str(text or "").strip()
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return day_of(text) if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", text) else None


def read_time(text, day: str) -> Optional[datetime]:
    """A time as "09:30", "09:30 AM" or a full date and time."""
    text = str(text or "").strip()
    if not text:
        return None
    for pattern in TIME_FORMATS:
        try:
            clock = datetime.strptime(text.upper(), pattern).time()
            return datetime.combine(datetime.fromisoformat(day).date(), clock, IST)
        except ValueError:
            continue
    return parse_time(text)


async def save_times(staff: dict, day_text: str, in_text, out_text, status: str, source: str, user_id: str,
                     rules: dict, by_hr: bool = False):
    """Save one day from a machine, a sheet or HR. Returns (record, error text)."""
    day = read_day(day_text)
    if not day:
        return None, f"'{str(day_text)[:20]}' is not a date"
    if day > now_ist().date().isoformat():
        return None, f"{day} is still to come"
    if not employed_on(day, staff):
        return None, f"{staff['name']} was not working here on {day}"
    try:
        await check_not_locked([day])
    except HTTPException as e:
        return None, e.detail

    shift = shift_for(staff, rules)
    start, end = read_time(in_text, day), read_time(out_text, day)
    if in_text and not start or out_text and not end:
        return None, f"The time for {staff['name']} on {day} is not clear"
    if start and end and end <= start:
        if not is_overnight(shift) or end.astimezone(IST).date().isoformat() != day:
            return None, f"Check-out is before check-in for {staff['name']} on {day}"
        end += timedelta(days=1)
    if start and end and end - start > timedelta(hours=24):
        return None, f"More than 24 hours for {staff['name']} on {day}"

    before = await db.attendance.find_one({"staff_id": staff["staff_id"], "date": day}, {"_id": 0}) or {}
    if before.get("leave_id") and before["status"] not in ("half_day", "wfh"):
        return None, f"{staff['name']} is on approved leave on {day}"
    # What HR decided, and approved half-day leave, stay. Only the times are added.
    if before.get("leave_id") or (before.get("marked_by") and not by_hr):
        status, leave_type = before["status"], before.get("leave_type")
    else:
        status, leave_type = "present" if (start or end) and status == "absent" else status, None
    late = late_minutes(shift, day, start) if start and status in ("present", "wfh") else 0
    record = {
        **before, "staff_id": staff["staff_id"], "staff_name": staff["name"], "department": staff.get("department") or "",
        "date": day, "status": status, "leave_type": leave_type,
        "check_in": start.isoformat() if start else None, "check_out": end.isoformat() if end else None,
        "is_late": late > 0, "late_minutes": late, "source": source, "synced_by": user_id, "synced_at": now_iso(),
        "updated_at": now_iso(),
    }
    record.setdefault("attendance_id", f"att_{uuid.uuid4().hex[:12]}")
    record.setdefault("created_at", now_iso())
    if by_hr:
        record["marked_by"] = user_id
    record.update(_hours(record, shift))
    await db.attendance.update_one({"staff_id": staff["staff_id"], "date": day}, {"$set": record}, upsert=True)
    return record, None


async def import_records(rows: List[dict], source: str, user_id: str, rules: dict) -> dict:
    """rows: employee_code, date, check_in, check_out, status"""
    if len(rows) > 20000:
        raise HTTPException(status_code=400, detail="Send up to 20,000 rows at a time")
    people = {}
    async for s in db.staff.find({}, STAFF_LIST):
        if s.get("employee_code"):
            people[str(s["employee_code"]).strip().upper()] = s
        people[s["staff_id"]] = s
    synced, errors = 0, []
    for row in rows:
        row = row if isinstance(row, dict) else {}
        code = str(row.get("employee_code") or "").strip()
        staff = people.get(code.upper()) or people.get(code)
        if not staff:
            errors.append(f"Employee not found: {code[:30] or '(empty code)'}")
            continue
        status = IMPORT_STATUS.get(str(row.get("status") or "present").strip().lower(), "present")
        _, error = await save_times(staff, row.get("date"), row.get("check_in"), row.get("check_out"), status, source, user_id, rules)
        if error:
            errors.append(error)
        else:
            synced += 1
    return {"synced": synced, "errors": errors[:200], "total": len(rows)}
