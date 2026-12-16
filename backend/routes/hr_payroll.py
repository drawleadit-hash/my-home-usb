"""
HR rules and monthly salary for companies on the standard engine.
The rules themselves are in hr_engine/.
"""
import re
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from core.database import db
from core.deps import create_audit_log, get_current_user
from core.models import User, UserRole
from core.tenancy import app_url
from hr_engine import attendance, runs
from hr_engine.exports import bank_file, esi_file, pf_file, register_file
from hr_engine.settings import RulesIn, require_standard, save_rules
from hr_engine.statutory import load_statutory

router = APIRouter()


async def require_hr(user: User = Depends(get_current_user)) -> User:
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.HR):
        raise HTTPException(status_code=403, detail="Permission denied")
    return user


# ==================== Rules ====================

async def _rules_view(rules: dict) -> dict:
    statutory = await load_statutory()
    active = {"status": "active"}
    return {
        "rules": rules,
        "statutory": statutory,
        "setup": {
            "rules_saved": bool(rules.get("rules_saved")),
            "holidays": bool(rules["holidays"]),
            "employees": await db.staff.count_documents(active),
            "without_salary": await db.staff.count_documents({**active, "gross_salary": {"$in": [0, None]}}),
            "without_login": await db.staff.count_documents({**active, "linked_user_id": None}),
        },
    }


@router.get("/hr/rules")
async def get_rules(user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    return await _rules_view(rules)


@router.put("/hr/rules")
async def put_rules(data: RulesIn, user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    after = await save_rules(data, rules)
    await create_audit_log(user.user_id, "hr_rules_changed", "hr_settings")
    return await _rules_view(after)


# ==================== Attendance corrections ====================

class TimesIn(BaseModel):
    staff_id: str
    date: str
    check_in: str = Field(..., max_length=20)
    check_out: Optional[str] = Field("", max_length=20)


@router.post("/hr/attendance/times")
async def correct_times(data: TimesIn, user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    return await attendance.set_times(data.staff_id, data.date, data.check_in, data.check_out or "", rules, user.user_id)


@router.get("/hr/attendance/sync-script")
async def sync_script(user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    """The small program for the office computer that reads the eSSL fingerprint
    machine. It already has this company's own address; the key is added by hand."""
    text = (Path(__file__).parent.parent / "essl_sync.py").read_text(encoding="utf-8")
    text = text.replace("https://construction.drawlead.com/api", f"{app_url()}/api")
    text = text.replace("ConstructionOS CRM", "Drawlead HR").replace("CRM", "Drawlead HR").replace("Drawlead HR_API_URL", "CRM_API_URL")
    return Response(content=text, media_type="text/x-python",
                    headers={"Content-Disposition": 'attachment; filename="essl_sync.py"'})


# ==================== Monthly salary ====================

class MonthIn(BaseModel):
    year: int = Field(..., ge=2020, le=2100)
    month: int = Field(..., ge=1, le=12)


@router.get("/hr/runs")
async def list_runs(user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    return await db.payroll_runs.find({}, {"_id": 0}).sort([("year", -1), ("month", -1)]).to_list(240)


@router.post("/hr/runs")
async def calculate_month(data: MonthIn, user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    run = await runs.calculate_run(data.year, data.month, rules, user)
    return {"run": run, "slips": await runs.get_slips(data.year, data.month)}


@router.get("/hr/runs/{year}/{month}")
async def get_month(year: int, month: int, user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    run = await runs.get_run(year, month)
    return {"run": run, "slips": await runs.get_slips(year, month) if run else []}


class AdjustIn(BaseModel):
    incentive: Optional[float] = Field(None, ge=0, le=10_000_000)
    reimbursement: Optional[float] = Field(None, ge=0, le=10_000_000)
    tds: Optional[float] = Field(None, ge=0, le=10_000_000)
    other_deduction: Optional[float] = Field(None, ge=0, le=10_000_000)
    note: Optional[str] = Field("", max_length=300)


@router.put("/hr/runs/{year}/{month}/staff/{staff_id}")
async def adjust_slip(year: int, month: int, staff_id: str, data: AdjustIn,
                      user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    slip = await runs.set_adjustments(year, month, staff_id, data.model_dump(), rules, user)
    return {"run": await runs.get_run(year, month), "slip": slip}


class ApproveIn(BaseModel):
    checked: bool = False
    calculated_at: Optional[str] = None


@router.post("/hr/runs/{year}/{month}/approve")
async def approve_month(year: int, month: int, data: ApproveIn,
                        user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    run = await runs.approve(year, month, data.checked, data.calculated_at, user)
    await create_audit_log(user.user_id, "salary_approved", "payroll_run", run["run_id"], {"year": year, "month": month})
    return run


class ReopenIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


@router.post("/hr/runs/{year}/{month}/reopen")
async def reopen_month(year: int, month: int, data: ReopenIn,
                       user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the owner can reopen an approved salary")
    run = await runs.reopen(year, month, data.reason, user)
    await create_audit_log(user.user_id, "salary_reopened", "payroll_run", run["run_id"], {"reason": data.reason})
    return run


class PaidIn(BaseModel):
    paid_on: date
    note: str = Field("", max_length=200)


@router.post("/hr/runs/{year}/{month}/paid")
async def month_paid(year: int, month: int, data: PaidIn,
                     user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    run = await runs.mark_paid(year, month, data.paid_on.isoformat(), data.note, user)
    await create_audit_log(user.user_id, "salary_paid", "payroll_run", run["run_id"], {"paid_on": data.paid_on.isoformat()})
    return run


@router.get("/hr/runs/{year}/{month}/file/{kind}")
async def download_file(year: int, month: int, kind: str,
                        user: User = Depends(require_hr), rules: dict = Depends(require_standard)):
    run = await runs.get_run(year, month)
    if kind != "register" and (not run or run["status"] not in ("approved", "paid")):
        raise HTTPException(status_code=409, detail="Approve the salary first")
    slips = await runs.get_slips(year, month)
    label, missing = f"{year}-{month:02d}", []
    if kind == "register":
        content, name, media = register_file(slips), f"salary-register-{label}.csv", "text/csv"
    elif kind == "bank":
        content, missing = bank_file(slips, runs.month_name(year, month))
        name, media = f"bank-{label}.csv", "text/csv"
    elif kind == "pf":
        text, missing = pf_file(slips)
        content, name, media = text.encode("ascii", "ignore"), f"pf-ecr-{label}.txt", "text/plain"
    elif kind == "esi":
        content, missing = esi_file(slips)
        name, media = f"esi-{label}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raise HTTPException(status_code=404, detail="Unknown file")
    await create_audit_log(user.user_id, f"salary_file_{kind}", "payroll_run", run["run_id"] if run else None)
    # People left out of the file, for the screen to show. Headers carry plain letters only.
    left_out = "|".join(re.sub(r"[^A-Za-z0-9 .]", "", n)[:60] for n in missing)[:3000]
    return Response(content=content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Left-Out": left_out, "X-Left-Out-Count": str(len(missing))})
