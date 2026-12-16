"""
Monthly salary: calculate, check, approve, pay.

    draft     can be calculated again as often as HR wants
    approved  fixed; employees can see their payslip and loans go down
    paid      the bank transfer is done

The owner can reopen an approved month. That puts the loan amounts back.
"""
import calendar
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from core.database import db
from core.deps import create_notification
from hr_engine.attendance import records_by_staff, staff_in_month
from hr_engine.payslip import calculate, totals
from hr_engine.statutory import half_year, load_statutory
from hr_engine.workdays import now_ist, summarise_month

COPIED = ("employee_code", "department", "designation", "bank_name", "account_number", "ifsc_code", "payment_method",
          "uan_number", "esi_number", "pan_number", "date_of_joining", "last_working_day")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def month_name(year: int, month: int) -> str:
    return f"{calendar.month_name[month]} {year}"


async def get_run(year: int, month: int) -> Optional[dict]:
    return await db.payroll_runs.find_one({"year": year, "month": month}, {"_id": 0})


async def get_slips(year: int, month: int) -> list:
    return await db.payroll_v2.find({"year": year, "month": month}, {"_id": 0}).sort("staff_name", 1).to_list(None)


async def _claim(year: int, month: int, user) -> dict:
    """Make sure only one calculation runs for a month, and never on an approved one."""
    today = now_ist().date()
    if not (2020 <= year <= 2100 and 1 <= month <= 12) or (year, month) > (today.year, today.month):
        raise HTTPException(status_code=400, detail="Choose this month or an earlier one")
    start = {"status": "calculating", "started_at": now_iso(), "calculated_by": user.user_id}
    try:
        await db.payroll_runs.insert_one({"run_id": f"run_{uuid.uuid4().hex[:12]}", "year": year, "month": month,
                                          "created_at": now_iso(), **start})
    except DuplicateKeyError:
        stuck = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        done = await db.payroll_runs.update_one(
            {"year": year, "month": month,
             "$or": [{"status": "draft"}, {"status": "calculating", "started_at": {"$lt": stuck}}]}, {"$set": start})
        if not done.modified_count:
            run = await get_run(year, month)
            if run["status"] == "calculating":
                raise HTTPException(status_code=409, detail="Salary is being calculated. Please wait a moment.")
            raise HTTPException(status_code=409, detail=f"Salary for {month_name(year, month)} is already {run['status']}.")
    return await get_run(year, month)


async def _history(year: int, month: int):
    """Who already had ESI or professional tax taken earlier in this half-year."""
    earlier = [{"year": y, "month": m} for y, m in half_year(year, month) if (y, m) < (year, month)]
    esi, pt = set(), set()
    if earlier:
        async for s in db.payroll_v2.find({"$or": earlier}, {"_id": 0, "staff_id": 1, "esi": 1, "pt": 1}):
            if s.get("esi"):
                esi.add(s["staff_id"])
            if s.get("pt"):
                pt.add(s["staff_id"])
    return esi, pt


async def calculate_run(year: int, month: int, rules: dict, user, only_staff: Optional[str] = None) -> dict:
    run = await _claim(year, month, user)
    today = now_ist().date().isoformat()
    last_day = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
    try:
        statutory = await load_statutory()
        people = await staff_in_month(year, month)
        records = await records_by_staff(year, month, only_staff)
        before = {s["staff_id"]: s for s in await get_slips(year, month)}
        esi_before, pt_before = await _history(year, month)
        for staff in people:
            sid = staff["staff_id"]
            if only_staff and sid != only_staff:
                continue
            old = before.get(sid) or {}
            summary = summarise_month(staff, records.get(sid, []), rules, year, month, today)
            slip = calculate(staff, summary, rules, statutory, year, month, esi_covered_before=sid in esi_before,
                             pt_deducted_before=sid in pt_before, adjustments=old.get("adjustments"))
            slip.update({k: staff.get(k) for k in COPIED})
            slip.update(payroll_id=old.get("payroll_id") or f"pay_{uuid.uuid4().hex[:12]}", run_id=run["run_id"],
                        staff_id=sid, staff_name=staff["name"], engine="standard", status="draft",
                        rates={"pf": statutory["pf"], "esi": statutory["esi"], "pf_rule": rules["pf"], "payroll_rule": rules["payroll"]},
                        created_at=old.get("created_at") or now_iso(), updated_at=now_iso())
            await db.payroll_v2.replace_one({"staff_id": sid, "year": year, "month": month}, slip, upsert=True)
        if not only_staff:
            await db.payroll_v2.delete_many({"year": year, "month": month, "staff_id": {"$nin": [s["staff_id"] for s in people]}})
        slips = await get_slips(year, month)
        result = {"totals": totals(slips), "counted_until": min(today, last_day), "calculated_at": now_iso()}
    finally:
        await db.payroll_runs.update_one({"run_id": run["run_id"], "status": "calculating"}, {"$set": {"status": "draft"}})
    await db.payroll_runs.update_one({"run_id": run["run_id"]}, {"$set": result})
    return await get_run(year, month)


async def set_adjustments(year: int, month: int, staff_id: str, values: dict, rules: dict, user) -> dict:
    run = await get_run(year, month)
    if not run or run["status"] != "draft":
        raise HTTPException(status_code=409, detail="Only a salary that is not approved yet can be changed")
    done = await db.payroll_v2.update_one({"year": year, "month": month, "staff_id": staff_id}, {"$set": {"adjustments": values}})
    if not done.matched_count:
        raise HTTPException(status_code=404, detail="Calculate the salary first")
    await calculate_run(year, month, rules, user, only_staff=staff_id)
    return await db.payroll_v2.find_one({"year": year, "month": month, "staff_id": staff_id}, {"_id": 0})


async def _move(year: int, month: int, from_status: list, to_status: str, fields: dict, error: str, match: Optional[dict] = None) -> dict:
    """Change the status once, even when two people press the button together."""
    done = await db.payroll_runs.update_one({"year": year, "month": month, "status": {"$in": from_status}, **(match or {})},
                                            {"$set": {"status": to_status, "updated_at": now_iso(), **fields}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail=error)
    return await get_run(year, month)


async def _loans(year: int, month: int, take: bool):
    """Take the instalments from the loans, or put them back. Each payslip is marked on
    the employee's record, so doing this twice changes nothing."""
    for slip in await get_slips(year, month):
        amount = next((d["amount"] for d in slip["deductions"] if d["key"] == "loan"), 0)
        if not amount:
            continue
        marker = slip["payroll_id"]
        if take:
            await db.staff.update_one({"staff_id": slip["staff_id"], "loan_slips": {"$ne": marker}},
                                      {"$inc": {"loan_balance": -amount}, "$push": {"loan_slips": marker}})
        else:
            await db.staff.update_one({"staff_id": slip["staff_id"], "loan_slips": marker},
                                      {"$inc": {"loan_balance": amount}, "$pull": {"loan_slips": marker}})


async def approve(year: int, month: int, checked: bool, seen: Optional[str], user) -> dict:
    run = await get_run(year, month)
    if not run or run["status"] != "draft":
        raise HTTPException(status_code=409, detail="Calculate the salary first" if not run else f"Salary is already {run['status']}")
    slips = await get_slips(year, month)
    if not slips:
        raise HTTPException(status_code=400, detail="There are no employees in this month")
    bad = [s["staff_name"] for s in slips if s["problems"]]
    if bad:
        raise HTTPException(status_code=400, detail="Fix these first: " + ", ".join(bad[:10]) + (" and others" if len(bad) > 10 else ""))
    if run["totals"]["with_warnings"] and not checked:
        raise HTTPException(status_code=409, detail="Please check the warnings first")
    # `seen` is the calculation on the person's screen, so nobody approves other numbers.
    if seen and seen != run["calculated_at"]:
        raise HTTPException(status_code=409, detail="The salary has just changed. Please check it again.")
    run = await _move(year, month, ["draft"], "approved",
                      {"approved_by": user.user_id, "approved_by_name": user.name, "approved_at": now_iso()},
                      "The salary has just changed. Please check it again.", {"calculated_at": run["calculated_at"]})
    await _loans(year, month, take=True)
    await db.payroll_v2.update_many({"year": year, "month": month}, {"$set": {"status": "approved"}})
    people = await db.staff.find({"staff_id": {"$in": [s["staff_id"] for s in slips]}, "linked_user_id": {"$ne": None}},
                                 {"_id": 0, "linked_user_id": 1}).to_list(None)
    for person in people:
        await create_notification(person["linked_user_id"], f"Your payslip for {month_name(year, month)} is ready.")
    return run


async def reopen(year: int, month: int, reason: str, user) -> dict:
    run = await _move(year, month, ["approved", "paid"], "draft",
                      {"reopened_by": user.user_id, "reopened_at": now_iso(), "reopen_reason": reason,
                       "approved_at": None, "approved_by": None, "approved_by_name": None, "paid_on": None, "payment_note": None},
                      "This salary is not approved")
    await _loans(year, month, take=False)
    await db.payroll_v2.update_many({"year": year, "month": month}, {"$set": {"status": "draft"}})
    return run


async def mark_paid(year: int, month: int, paid_on: str, note: str, user) -> dict:
    run = await _move(year, month, ["approved"], "paid",
                      {"paid_on": paid_on, "payment_note": note, "paid_by": user.user_id},
                      "Approve the salary first")
    await db.payroll_v2.update_many({"year": year, "month": month}, {"$set": {"status": "paid", "paid_on": paid_on}})
    return run
