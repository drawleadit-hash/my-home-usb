"""
A company's own HR rules, kept in hr_settings {"settings_id": "hr_global"}.
"""
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from core.database import db

STANDARD = "standard"
BUILT_IN_LEAVE = ("PL", "SL", "CL", "WFH", "LWP")


def new_company_settings(company_name: str) -> dict:
    """Starting rules for a new company. PF, ESI and professional tax are off until
    HR turns them on, because not every company is registered for them."""
    now = datetime.now(timezone.utc).isoformat()
    return {
        "settings_id": "hr_global",
        "payroll_engine": STANDARD,
        "company_name": company_name,
        "company_address": "",
        "departments": ["Management", "HR", "Accounts", "Sales", "Marketing", "Operations", "IT", "Support"],
        "designations": ["Manager", "Team Lead", "Executive", "Senior Executive", "Accountant", "Assistant", "Intern"],
        "shifts": [{"shift_id": "general", "name": "General", "start": "09:30", "end": "18:30", "grace_minutes": 15,
                    "break_minutes": 60, "min_half_day_hours": 0, "min_full_day_hours": 0}],
        "default_shift_id": "general",
        "weekly_offs": [6],
        "saturday_off_weeks": [],
        "holidays": [],
        "leave_limits": {
            "PL": {"name": "Paid leave", "annual_limit": 12, "carry_forward": True, "max_carry": 12, "paid": True},
            "SL": {"name": "Sick leave", "annual_limit": 12, "carry_forward": False, "max_carry": 0, "paid": True},
            "CL": {"name": "Casual leave", "annual_limit": 6, "carry_forward": False, "max_carry": 0, "paid": True},
            "WFH": {"name": "Work from home", "annual_limit": 24, "carry_forward": False, "max_carry": 0, "paid": True},
            "LWP": {"name": "Unpaid leave", "annual_limit": None, "carry_forward": False, "max_carry": 0, "paid": False},
        },
        "leave_start_year": datetime.now(timezone.utc).year,
        "require_gps": False,
        "payroll": {
            "days_basis": "calendar",
            "unmarked_days": "unpaid",
            "overtime": {"enabled": False, "rate": 2, "min_minutes": 30},
            "late_rule": {"enabled": False, "days": 3},
        },
        "pf": {"enabled": False, "establishment_code": "", "limit_to_ceiling": True, "wage_base": "basic_da"},
        "esi": {"enabled": False, "establishment_code": ""},
        "pt": {"enabled": False, "state": "tn_chennai", "deduct_months": [8, 1]},
        "rules_saved": False,
        "created_at": now,
        "updated_at": now,
    }


async def hr_settings() -> Optional[dict]:
    return await db.hr_settings.find_one({"settings_id": "hr_global"}, {"_id": 0})


async def standard_rules() -> Optional[dict]:
    """The company's rules when it uses the standard engine, else None."""
    rules = await hr_settings()
    return rules if rules and rules.get("payroll_engine") == STANDARD else None


async def require_standard() -> dict:
    """FastAPI dependency for endpoints that only the standard engine has."""
    rules = await standard_rules()
    if not rules:
        raise HTTPException(status_code=404, detail="Not used by this company")
    return rules


async def require_legacy() -> None:
    """FastAPI dependency for the older salary endpoints, so that one company can
    never have two different salary results for the same month."""
    if await standard_rules():
        raise HTTPException(status_code=404, detail="Not used by this company")


# ==================== Checking what HR types ====================

TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _names(values: List[str], what: str) -> List[str]:
    seen, result = set(), []
    for value in values:
        value = value.strip()
        if value and value.lower() not in seen:
            if len(value) > 60:
                raise ValueError(f"{what} names can have up to 60 letters")
            seen.add(value.lower())
            result.append(value)
    if not result:
        raise ValueError(f"Add at least one {what}")
    return result


class ShiftIn(BaseModel):
    shift_id: str = Field(..., pattern=r"^[a-z0-9_-]{1,40}$")
    name: str = Field(..., min_length=1, max_length=60)
    start: str
    end: str
    grace_minutes: int = Field(0, ge=0, le=240)
    break_minutes: int = Field(0, ge=0, le=240)
    min_half_day_hours: float = Field(0, ge=0, le=24)
    min_full_day_hours: float = Field(0, ge=0, le=24)

    @field_validator("start", "end")
    @classmethod
    def _time(cls, value):
        if not TIME.match(value):
            raise ValueError("Use a time like 09:30")
        return value

    @model_validator(mode="after")
    def _different(self):
        if self.start == self.end:
            raise ValueError("Shift start and end cannot be the same")
        return self


class HolidayIn(BaseModel):
    date: date
    name: str = Field(..., min_length=1, max_length=80)


class LeaveTypeIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=40)
    annual_limit: Optional[float] = Field(None, ge=0, le=366)
    carry_forward: bool = False
    max_carry: float = Field(0, ge=0, le=366)
    paid: bool = True


class OvertimeIn(BaseModel):
    enabled: bool = False
    rate: float = Field(2, ge=1, le=5)
    min_minutes: int = Field(30, ge=0, le=600)


class LateIn(BaseModel):
    enabled: bool = False
    days: int = Field(3, ge=1, le=31)


class PayrollIn(BaseModel):
    days_basis: Literal["calendar", "working"] = "calendar"
    unmarked_days: Literal["unpaid", "paid"] = "unpaid"
    overtime: OvertimeIn = OvertimeIn()
    late_rule: LateIn = LateIn()


class PfIn(BaseModel):
    enabled: bool = False
    establishment_code: str = Field("", max_length=40)
    limit_to_ceiling: bool = True
    wage_base: Literal["basic_da", "labour_code", "gross_less_hra"] = "basic_da"


class EsiIn(BaseModel):
    enabled: bool = False
    establishment_code: str = Field("", max_length=40)


class PtIn(BaseModel):
    enabled: bool = False
    state: str = Field("tn_chennai", max_length=40)
    deduct_months: List[int] = [8, 1]

    @field_validator("deduct_months")
    @classmethod
    def _months(cls, value):
        # One month in each half: April-September and October-March.
        if len(value) != 2 or any(not 1 <= m <= 12 for m in value) or sum(4 <= m <= 9 for m in value) != 1:
            raise ValueError("Choose one month from April to September and one from October to March")
        return value


class RulesIn(BaseModel):
    departments: List[str] = Field(..., max_length=100)
    designations: List[str] = Field(..., max_length=200)
    shifts: List[ShiftIn] = Field(..., min_length=1, max_length=30)
    default_shift_id: str
    weekly_offs: List[int] = Field(..., max_length=6)
    saturday_off_weeks: List[int] = Field([], max_length=5)
    holidays: List[HolidayIn] = Field([], max_length=400)
    leave_limits: Dict[str, LeaveTypeIn]
    require_gps: bool = False
    payroll: PayrollIn
    pf: PfIn
    esi: EsiIn
    pt: PtIn

    @model_validator(mode="after")
    def _together(self):
        self.departments = _names(self.departments, "department")
        self.designations = _names(self.designations, "designation")
        ids = [s.shift_id for s in self.shifts]
        if len(set(ids)) != len(ids):
            raise ValueError("Two shifts have the same id")
        if self.default_shift_id not in ids:
            raise ValueError("Choose the normal shift")
        if any(not 0 <= d <= 6 for d in self.weekly_offs) or any(not 1 <= w <= 5 for w in self.saturday_off_weeks):
            raise ValueError("Please check the weekly offs")
        self.weekly_offs, self.saturday_off_weeks = sorted(set(self.weekly_offs)), sorted(set(self.saturday_off_weeks))
        if len({h.date for h in self.holidays}) != len(self.holidays):
            raise ValueError("The same holiday date is added twice")
        self.holidays.sort(key=lambda h: h.date)
        if not 1 <= len(self.leave_limits) <= 20:
            raise ValueError("Add 1 to 20 leave types")
        for code in self.leave_limits:
            if not re.match(r"^[A-Z][A-Z0-9]{0,9}$", code):
                raise ValueError("A leave code is up to 10 capital letters or numbers, like PL")
        if "WFH" in self.leave_limits:
            self.leave_limits["WFH"].paid = True  # work from home is a working day
        return self


async def save_rules(data: RulesIn, rules: dict) -> dict:
    """Save checked rules. Shifts and leave types that are in use cannot be removed."""
    removed_shifts = {s["shift_id"] for s in rules["shifts"]} - {s.shift_id for s in data.shifts}
    if removed_shifts:
        user = await db.staff.find_one({"shift_id": {"$in": list(removed_shifts)}, "status": "active"}, {"_id": 0, "name": 1})
        if user:
            raise HTTPException(status_code=400, detail=f"{user['name']} still uses a shift you removed. Change their shift first.")
    removed_leave = set(rules["leave_limits"]) - set(data.leave_limits)
    if removed_leave and await db.leave_requests.find_one({"leave_type": {"$in": list(removed_leave)}}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="A leave type you removed is already used in leave requests. Set its limit to 0 instead.")
    from hr_engine.statutory import load_statutory
    if data.pt.enabled and data.pt.state not in (await load_statutory())["pt"]:
        raise HTTPException(status_code=400, detail="Choose a state for professional tax")
    update = data.model_dump(mode="json")
    update.update(rules_saved=True, updated_at=datetime.now(timezone.utc).isoformat())
    await db.hr_settings.update_one({"settings_id": "hr_global"}, {"$set": update})
    return {**rules, **update}
