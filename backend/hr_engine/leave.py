"""
Leave for companies on the standard engine.

Only working days are counted: weekly offs and holidays inside a leave cost nothing.
The leave year is January to December.
"""
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException

from core.database import db
from core.deps import create_notification
from hr_engine.attendance import check_not_locked
from hr_engine.workdays import dates_between, day_of, employed_on, is_working_day, now_ist

ACTIVE = ["pending", "approved"]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def half_up(days: float) -> float:
    return round(days * 2) / 2


def year_limit(info: dict, staff: dict, year: int) -> Optional[float]:
    """A year's leave. Someone who joins during the year gets a share of it."""
    if info.get("annual_limit") is None:
        return None
    joined = day_of(staff.get("date_of_joining"))
    if joined and int(joined[:4]) > year:
        return 0
    if joined and int(joined[:4]) == year:
        return half_up(info["annual_limit"] * (13 - int(joined[5:7])) / 12)
    return info["annual_limit"]


def balances(staff: dict, rules: dict, used: dict, year: int) -> dict:
    """`used`: {(year, leave code, status): days}. Unused days are carried forward up
    to the company's limit, year by year from the first year on this system."""
    joined = day_of(staff.get("date_of_joining"))
    first = max(rules.get("leave_start_year") or year, int(joined[:4]) if joined else 0)
    result = {}
    for code, info in rules["leave_limits"].items():
        taken = used.get((year, code, "approved"), 0)
        waiting = used.get((year, code, "pending"), 0)
        limit = year_limit(info, staff, year)
        carried = 0
        if limit is not None:
            carried = (staff.get("leave_opening") or {}).get(code, 0)
            for y in range(first, year):
                left = year_limit(info, staff, y) + carried - used.get((y, code, "approved"), 0)
                carried = min(max(0, left), info.get("max_carry") or 0) if info.get("carry_forward") else 0
        result[code] = {
            "name": info["name"], "paid": info.get("paid", True), "annual_limit": limit, "carried": carried,
            "used": taken, "pending": waiting,
            "available": None if limit is None else max(0, limit + carried - taken - waiting)}
    return result


async def used_days(staff_id: str) -> dict:
    used: dict = {}
    async for r in db.leave_requests.find({"staff_id": staff_id, "status": {"$in": ACTIVE}},
                                          {"_id": 0, "leave_type": 1, "days": 1, "status": 1, "start_date": 1}):
        key = (int(r["start_date"][:4]), r["leave_type"], r["status"])
        used[key] = used.get(key, 0) + (r.get("days") or 0)
    # Leave that HR marked directly on the attendance page counts too.
    async for r in db.attendance.find({"staff_id": staff_id, "leave_type": {"$ne": None}, "leave_id": None},
                                      {"_id": 0, "date": 1, "leave_type": 1}):
        key = (int(r["date"][:4]), r["leave_type"], "approved")
        used[key] = used.get(key, 0) + 1
    return used


async def balance_for(staff: dict, rules: dict, year: Optional[int] = None) -> dict:
    return balances(staff, rules, await used_days(staff["staff_id"]), year or now_ist().year)


async def approvers(staff: dict) -> list:
    """Login ids to tell about a new request: the manager, or else HR and the owner."""
    if staff.get("reporting_manager_id"):
        manager = await db.staff.find_one({"staff_id": staff["reporting_manager_id"], "status": "active"},
                                          {"_id": 0, "linked_user_id": 1})
        if manager and manager.get("linked_user_id"):
            return [manager["linked_user_id"]]
    users = await db.users.find({"role": {"$in": ["hr", "super_admin"]}, "is_active": {"$ne": False}},
                                {"_id": 0, "user_id": 1}).to_list(50)
    return [u["user_id"] for u in users if u["user_id"] != staff.get("linked_user_id")]


def date_text(day: str) -> str:
    """2026-12-22 -> 22 Dec 2026"""
    d = date.fromisoformat(day)
    return f"{d.day} {d:%b %Y}"


def days_text(days: float) -> str:
    return f"{days:g} day" + ("" if days == 1 else "s")


async def apply(staff: dict, rules: dict, data, user_id: str) -> dict:
    start, end = day_of(data.start_date), day_of(data.end_date)
    info = rules["leave_limits"].get(data.leave_type)
    if not info:
        raise HTTPException(status_code=400, detail="Choose a leave type from the list")
    if not start or not end or end < start:
        raise HTTPException(status_code=400, detail="Check the dates")
    if start[:4] != end[:4]:
        raise HTTPException(status_code=400, detail="Please apply separately for each year")
    if data.is_half_day and start != end:
        raise HTTPException(status_code=400, detail="A half day is for one date only")
    if not employed_on(start, staff) or not employed_on(end, staff):
        raise HTTPException(status_code=400, detail="These dates are outside your employment")
    today = now_ist().date()
    if (today - datetime.fromisoformat(start).date()).days > 60 or int(start[:4]) > today.year + 1:
        raise HTTPException(status_code=400, detail="Please ask HR to add leave for these dates")
    days = [d for d in dates_between(start, end) if is_working_day(d, staff, rules)]
    if not days:
        raise HTTPException(status_code=400, detail="These dates are already days off")
    await check_not_locked(days)
    clash = await db.leave_requests.find_one({"staff_id": staff["staff_id"], "status": {"$in": ACTIVE},
                                              "start_date": {"$lte": end}, "end_date": {"$gte": start}}, {"_id": 1})
    if clash:
        raise HTTPException(status_code=400, detail="You already have a leave request for these dates")
    total = 0.5 if data.is_half_day else float(len(days))
    left = (await balance_for(staff, rules, int(start[:4])))[data.leave_type]["available"]
    if left is not None and total > left:
        raise HTTPException(status_code=400, detail=f"{info['name']}: you have {days_text(left)} left, and this request needs {days_text(total)}.")

    leave = {
        "leave_id": f"lv_{uuid.uuid4().hex[:12]}", "staff_id": staff["staff_id"], "staff_name": staff["name"],
        "department": staff.get("department"), "leave_type": data.leave_type, "start_date": start, "end_date": end,
        "is_half_day": data.is_half_day, "days": total, "reason": (data.reason or "").strip()[:500], "status": "pending",
        "applied_by": user_id, "approved_by": None, "approved_at": None, "remarks": None, "created_at": now_iso()}
    await db.leave_requests.insert_one(dict(leave))
    for uid in await approvers(staff):
        await create_notification(uid, f"{staff['name']} asked for leave. {info['name']}: {days_text(total)} from {date_text(start)}.")
    return leave


async def may_decide(leave: dict, user) -> bool:
    """HR, the owner, or the employee's own manager. Nobody decides their own leave,
    except the owner."""
    if user.role == "super_admin":
        return True
    me = await db.staff.find_one({"linked_user_id": user.user_id}, {"_id": 0, "staff_id": 1})
    if me and me["staff_id"] == leave["staff_id"]:
        return False
    if user.role == "hr":
        return True
    staff = await db.staff.find_one({"staff_id": leave["staff_id"]}, {"_id": 0, "reporting_manager_id": 1})
    return bool(me and staff and staff.get("reporting_manager_id") == me["staff_id"])


async def _get(leave_id: str) -> dict:
    leave = await db.leave_requests.find_one({"leave_id": leave_id}, {"_id": 0})
    if not leave:
        raise HTTPException(status_code=404, detail="Leave request not found")
    return leave


def attendance_status(leave: dict, rules: dict) -> str:
    code = leave["leave_type"]
    if leave["is_half_day"]:
        return "half_day"
    if code == "WFH":
        return "wfh"
    if not (rules["leave_limits"].get(code) or {}).get("paid", True):
        return "unpaid_leave"
    return {"SL": "sick_leave", "CL": "casual_leave"}.get(code, "paid_leave")


async def decide(leave_id: str, action: str, remarks: Optional[str], rules: dict, user) -> dict:
    leave = await _get(leave_id)
    if not await may_decide(leave, user):
        raise HTTPException(status_code=403, detail="You cannot approve or reject this leave")
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Choose approve or reject")
    if leave["status"] != "pending":
        raise HTTPException(status_code=409, detail=f"This request is already {leave['status']}")
    staff = await db.staff.find_one({"staff_id": leave["staff_id"]}, {"_id": 0}) or {}
    new_status = "approved" if action == "approve" else "rejected"
    remarks = (remarks or "").strip()[:300]

    days = []
    if action == "approve":
        days = [d for d in dates_between(leave["start_date"], leave["end_date"]) if is_working_day(d, staff, rules)]
        await check_not_locked(days)
        if not leave["is_half_day"] and leave["leave_type"] != "WFH":
            worked = await db.attendance.find({"staff_id": leave["staff_id"], "date": {"$in": days}, "check_in": {"$ne": None}},
                                              {"_id": 0, "date": 1}).to_list(400)
            if worked:
                raise HTTPException(status_code=409, detail="The employee worked on " + ", ".join(sorted(w["date"] for w in worked)[:5]))
    done = await db.leave_requests.update_one(
        {"leave_id": leave_id, "status": "pending"},
        {"$set": {"status": new_status, "approved_by": user.user_id, "approved_by_name": user.name,
                  "approved_at": now_iso(), "remarks": remarks or None}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="Someone else has just decided this request")

    status = attendance_status(leave, rules)
    for day in days:
        await db.attendance.update_one(
            {"staff_id": leave["staff_id"], "date": day},
            {"$set": {"status": status, "leave_type": leave["leave_type"], "leave_id": leave_id,
                      "staff_name": leave["staff_name"], "is_late": False, "late_minutes": 0, "updated_at": now_iso()},
             "$setOnInsert": {"attendance_id": f"att_{uuid.uuid4().hex[:12]}", "check_in": None, "check_out": None,
                              "work_hours": 0, "source": "leave", "recorded_by": user.user_id, "created_at": now_iso()}},
            upsert=True)
    if staff.get("linked_user_id"):
        await create_notification(staff["linked_user_id"], f"Your leave from {date_text(leave['start_date'])} was {new_status}. {remarks}".strip())
    return {"status": new_status}


async def cancel(leave_id: str, user) -> dict:
    """The employee can take back a request that is still waiting. HR can also cancel
    an approved one, which frees the days again."""
    leave = await _get(leave_id)
    me = await db.staff.find_one({"linked_user_id": user.user_id}, {"_id": 0, "staff_id": 1})
    own = bool(me and me["staff_id"] == leave["staff_id"])
    is_hr = user.role in ("super_admin", "hr")
    if not (own or is_hr):
        raise HTTPException(status_code=403, detail="Permission denied")
    if leave["status"] not in ACTIVE:
        raise HTTPException(status_code=409, detail=f"This request is already {leave['status']}")
    if leave["status"] == "approved":
        if not is_hr or (own and user.role != "super_admin"):
            raise HTTPException(status_code=403, detail="This leave is approved. Ask HR or the owner to cancel it.")
        await check_not_locked(dates_between(leave["start_date"], leave["end_date"]))
    done = await db.leave_requests.update_one({"leave_id": leave_id, "status": leave["status"]}, {"$set": {
        "status": "cancelled", "cancelled_by": user.user_id, "cancelled_at": now_iso()}})
    if done.modified_count and leave["status"] == "approved":
        query = {"staff_id": leave["staff_id"], "leave_id": leave_id}
        # Days with a check-in stay as worked days; empty days are removed.
        await db.attendance.update_many(
            {**query, "check_in": {"$ne": None}},
            {"$set": {"status": "present", "leave_type": None, "updated_at": now_iso()}, "$unset": {"leave_id": ""}})
        await db.attendance.delete_many({**query, "check_in": None})
    return {"status": "cancelled"}
