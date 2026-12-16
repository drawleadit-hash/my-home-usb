"""
PF, ESI and professional tax numbers.

The platform admin can change them, because the government does. Every payslip keeps
a copy of the numbers it used, so an old payslip never changes.

Checked in December 2026. The accountant must confirm them before real salaries:
  PF  ceiling Rs 15,000, raised to Rs 25,000 from 17 September 2026 (S.O. 5109(E)).
  ESI ceiling Rs 21,000; 0.75% employee, 3.25% employer.
  PT  Chennai, per half-year (April to September, October to March).
"""
import calendar
import copy
from datetime import date
from typing import List, Optional, Tuple

DEFAULT_STATUTORY = {
    "pf": {
        "employee_percent": 12,
        "employer_percent": 12,
        "eps_percent": 8.33,
        "eps_age_limit": 58,
        # The newest entry that has started is used.
        "ceilings": [{"from": "2014-09-01", "amount": 15000}, {"from": "2026-09-17", "amount": 25000}],
    },
    "esi": {"employee_percent": 0.75, "employer_percent": 3.25, "ceiling": 21000},
    # upto = half-year income; None = no upper limit
    "pt": {
        "tn_chennai": {
            "name": "Tamil Nadu (Chennai)",
            "slabs": [
                {"upto": 21000, "amount": 0}, {"upto": 30000, "amount": 180}, {"upto": 45000, "amount": 425},
                {"upto": 60000, "amount": 930}, {"upto": 75000, "amount": 1025}, {"upto": None, "amount": 1250},
            ],
        },
    },
}


def _number(value, low, high, label) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def clean_statutory(values: dict) -> dict:
    """Check numbers typed by the platform admin. Raises ValueError with the reason."""
    pf, esi = values["pf"], values["esi"]
    ceilings = []
    for item in pf["ceilings"]:
        ceilings.append({"from": date.fromisoformat(item["from"]).isoformat(),
                         "amount": _number(item["amount"], 1000, 1_000_000, "PF ceiling")})
    if not ceilings:
        raise ValueError("add at least one PF ceiling")
    ceilings.sort(key=lambda c: c["from"])
    states = {}
    for key, state in values["pt"].items():
        slabs = []
        last = 0
        for i, slab in enumerate(state["slabs"]):
            final = i == len(state["slabs"]) - 1
            upto = slab.get("upto")
            if final != (upto is None):
                raise ValueError("only the last professional tax row has no upper limit")
            if upto is not None:
                upto = _number(upto, last + 1, 100_000_000, "Professional tax limit")
                last = upto
            slabs.append({"upto": upto, "amount": _number(slab["amount"], 0, 2500, "Professional tax")})
        if not slabs:
            raise ValueError("add professional tax rows")
        states[str(key)[:40]] = {"name": str(state["name"])[:60], "slabs": slabs}
    return {
        "pf": {
            "employee_percent": _number(pf["employee_percent"], 0, 30, "PF employee %"),
            "employer_percent": _number(pf["employer_percent"], 0, 30, "PF employer %"),
            "eps_percent": _number(pf["eps_percent"], 0, 30, "Pension %"),
            "eps_age_limit": int(_number(pf["eps_age_limit"], 40, 80, "Pension age limit")),
            "ceilings": ceilings,
        },
        "esi": {
            "employee_percent": _number(esi["employee_percent"], 0, 20, "ESI employee %"),
            "employer_percent": _number(esi["employer_percent"], 0, 20, "ESI employer %"),
            "ceiling": _number(esi["ceiling"], 1000, 1_000_000, "ESI ceiling"),
        },
        "pt": states,
    }


async def load_statutory() -> dict:
    from core.database import platform_db
    if platform_db is not None:
        doc = await platform_db.settings.find_one({"key": "statutory"}, {"_id": 0, "values": 1})
        if doc:
            return doc["values"]
    return copy.deepcopy(DEFAULT_STATUTORY)


def pf_ceiling_parts(statutory: dict, year: int, month: int) -> List[Tuple[int, float]]:
    """[(days, ceiling)] for the month. Two parts when the ceiling changes mid-month."""
    ceilings = sorted(statutory["pf"]["ceilings"], key=lambda c: c["from"])
    parts: List[Tuple[int, float]] = []
    for day in range(1, calendar.monthrange(year, month)[1] + 1):
        today = date(year, month, day).isoformat()
        amount = ceilings[0]["amount"]
        for item in ceilings:
            if item["from"] <= today:
                amount = item["amount"]
        if parts and parts[-1][1] == amount:
            parts[-1] = (parts[-1][0] + 1, amount)
        else:
            parts.append((1, amount))
    return parts


def half_year(year: int, month: int) -> Tuple[Tuple[int, int], ...]:
    """The six (year, month) of the April-September or October-March half. ESI
    contribution periods and Tamil Nadu professional tax both use these halves."""
    if 4 <= month <= 9:
        return tuple((year, m) for m in range(4, 10))
    start = year if month >= 10 else year - 1
    return ((start, 10), (start, 11), (start, 12), (start + 1, 1), (start + 1, 2), (start + 1, 3))


def professional_tax(statutory: dict, state: str, half_year_income: float) -> Optional[float]:
    table = statutory["pt"].get(state)
    if not table:
        return None
    for slab in table["slabs"]:
        if slab["upto"] is None or half_year_income <= slab["upto"]:
            return slab["amount"]
    return 0
