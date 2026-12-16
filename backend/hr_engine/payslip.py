"""
One person's salary for one month. No database: the same input always gives the
same payslip.

All amounts on a payslip are whole rupees, so the lines always add up to the total.
"""
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Iterable, List, Optional

from hr_engine.statutory import half_year, pf_ceiling_parts, professional_tax
from hr_engine.workdays import day_of, month_dates, pay_days

EARNINGS = (
    ("basic_salary", "Basic"),
    ("da", "Dearness allowance"),
    ("hra", "House rent allowance"),
    ("ta", "Travel allowance"),
    ("other_allowances", "Other allowances"),
)
# HR can type these for one month on one payslip.
ADJUSTMENTS = ("incentive", "reimbursement", "tds", "other_deduction")


def dec(value) -> Decimal:
    return Decimal(str(value or 0))


def rupees(value) -> int:
    return int(dec(value).quantize(Decimal(1), ROUND_HALF_UP))


def rupees_up(value) -> int:
    """ESI is always rounded up to the next rupee."""
    return int(dec(value).quantize(Decimal(1), ROUND_CEILING))


def full_gross(staff: dict) -> Decimal:
    return sum((dec(staff.get(key)) for key, _ in EARNINGS), Decimal(0))


def provident_fund(staff: dict, earned: dict, gross: int, rules: dict, statutory: dict, year: int, month: int) -> Optional[dict]:
    pf_rules, pf = rules["pf"], statutory["pf"]
    if not pf_rules["enabled"] or staff.get("pf_applicable") is False:
        return None
    wages = earned.get("basic_salary", 0) + earned.get("da", 0)
    if pf_rules["wage_base"] == "labour_code":
        # At least half of the total pay counts as wages.
        wages = max(wages, rupees(Decimal(gross) / 2))
    elif pf_rules["wage_base"] == "gross_less_hra":
        wages = gross - earned.get("hra", 0)

    # Each part of the month has its own limit when the government changes it mid-month.
    parts = pf_ceiling_parts(statutory, year, month)
    days = sum(d for d, _ in parts)
    capped = rupees(sum(min(Decimal(wages), dec(limit)) * d / days for d, limit in parts))
    epf_wages = capped if pf_rules["limit_to_ceiling"] else wages

    born = day_of(staff.get("date_of_birth"))
    age = year - int(born[:4]) - ((month, 1) < (int(born[5:7]), int(born[8:10]))) if born else 0
    in_pension = staff.get("eps_member") is not False and age < pf["eps_age_limit"]
    eps_wages = capped if in_pension else 0

    employee = rupees(epf_wages * dec(pf["employee_percent"]) / 100)
    employer_total = rupees(epf_wages * dec(pf["employer_percent"]) / 100)
    eps = min(employer_total, rupees(eps_wages * dec(pf["eps_percent"]) / 100))
    return {"wages": wages, "epf_wages": epf_wages, "eps_wages": eps_wages, "edli_wages": capped,
            "employee": employee, "employer_total": employer_total, "eps": eps, "epf_employer": employer_total - eps}


def state_insurance(staff: dict, wages: int, rules: dict, statutory: dict, covered_before: bool) -> Optional[dict]:
    """`covered_before`: ESI was already deducted in this April-September or
    October-March period. Then it continues to the end of the period, even after a raise."""
    esi = statutory["esi"]
    if not rules["esi"]["enabled"] or staff.get("esi_applicable") is False:
        return None
    if full_gross(staff) > dec(esi["ceiling"]) and not covered_before:
        return None
    return {"wages": wages, "employee": rupees_up(wages * dec(esi["employee_percent"]) / 100),
            "employer": rupees_up(wages * dec(esi["employer_percent"]) / 100)}


def months_worked_in_half(staff: dict, year: int, month: int) -> int:
    joined, left = day_of(staff.get("date_of_joining")), day_of(staff.get("last_working_day"))
    total = 0
    for y, m in half_year(year, month):
        days = month_dates(y, m)
        if (not joined or joined <= days[-1]) and (not left or left >= days[0]):
            total += 1
    return total


def state_tax(staff: dict, rules: dict, statutory: dict, year: int, month: int, deducted_before: bool) -> int:
    """Professional tax for the half-year, taken once: in the company's chosen month,
    or in the last month of the half or the person's last month if it was missed."""
    pt = rules["pt"]
    if not pt["enabled"] or staff.get("pt_applicable") is False or deducted_before:
        return 0
    left = day_of(staff.get("last_working_day"))
    leaving_now = bool(left) and left[:7] == f"{year:04d}-{month:02d}"
    if month not in pt["deduct_months"] and month not in (9, 3) and not leaving_now:
        return 0
    income = full_gross(staff) * months_worked_in_half(staff, year, month)
    return rupees(professional_tax(statutory, pt["state"], float(income)) or 0)


def calculate(staff: dict, summary: dict, rules: dict, statutory: dict, year: int, month: int, *,
              esi_covered_before: bool = False, pt_deducted_before: bool = False,
              adjustments: Optional[dict] = None) -> dict:
    """`summary` comes from workdays.summarise_month, `rules` is the company's hr_settings."""
    pay = rules["payroll"]
    extra = {k: rupees((adjustments or {}).get(k)) for k in ADJUSTMENTS}

    late = pay["late_rule"]
    late_cut = (summary["late_days"] // late["days"]) * 0.5 if late["enabled"] and late["days"] else 0
    days = pay_days(summary, pay["days_basis"], late_cut)
    share = dec(days["paid"]) / dec(days["total"]) if days["total"] else Decimal(0)

    earned = {key: rupees(dec(staff.get(key)) * share) for key, _ in EARNINGS}
    monthly = full_gross(staff)
    earnings: List[dict] = [
        {"key": key, "label": label, "full": rupees(staff.get(key)), "amount": earned[key]}
        for key, label in EARNINGS if dec(staff.get(key))]
    salary = sum(e["amount"] for e in earnings)

    overtime = 0
    if pay["overtime"]["enabled"] and summary["overtime_minutes"] and days["total"]:
        hourly = monthly / dec(days["total"]) / (dec(summary["shift_minutes"]) / 60)
        overtime = rupees(hourly * dec(summary["overtime_minutes"]) / 60 * dec(pay["overtime"]["rate"]))
        earnings.append({"key": "overtime", "label": "Overtime", "full": None, "amount": overtime})
    if extra["incentive"]:
        earnings.append({"key": "incentive", "label": "Incentive", "full": None, "amount": extra["incentive"]})
    if extra["reimbursement"]:
        earnings.append({"key": "reimbursement", "label": "Reimbursement", "full": None, "amount": extra["reimbursement"]})
    gross = sum(e["amount"] for e in earnings)

    deductions: List[dict] = []

    def deduct(key, label, amount):
        if amount:
            deductions.append({"key": key, "label": label, "amount": amount})

    pf = provident_fund(staff, earned, salary, rules, statutory, year, month)
    esi = state_insurance(staff, salary + overtime + extra["incentive"], rules, statutory, esi_covered_before)
    pt = state_tax(staff, rules, statutory, year, month, pt_deducted_before) if salary else 0
    tds = extra["tds"] if (adjustments or {}).get("tds") is not None else rupees(staff.get("tds"))
    deduct("pf", "PF", pf["employee"] if pf else 0)
    deduct("esi", "ESI", esi["employee"] if esi else 0)
    deduct("pt", "Professional tax", pt)
    deduct("tds", "TDS", tds)
    deduct("other_deduction", "Other deductions", rupees(staff.get("other_deductions")) + extra["other_deduction"])
    left = gross - sum(d["amount"] for d in deductions)

    owed, instalment = dec(staff.get("loan_balance")), dec(staff.get("loan_instalment"))
    loan = int(min(owed, instalment, max(Decimal(left), Decimal(0))).quantize(Decimal(1), ROUND_FLOOR)) if owed > 0 else 0
    deduct("loan", "Loan instalment", loan)

    total_deductions = sum(d["amount"] for d in deductions)
    employer = {"pf": pf["employer_total"] if pf else 0, "esi": esi["employer"] if esi else 0}
    result = {
        "year": year,
        "month": month,
        "monthly_gross": rupees(monthly),
        "days": {
            "total": days["total"], "employed": days["employed"], "paid": days["paid"], "lop": days["lop"],
            "late_cut": late_cut, "late_days": summary["late_days"], "basis": pay["days_basis"],
            "overtime_hours": round(summary["overtime_minutes"] / 60, 2),
            **{k: summary["count"][k] for k in ("present", "wfh", "half_day", "leave", "unpaid_leave", "absent",
                                                "weekly_off", "holiday", "unmarked", "upcoming", "not_employed")},
        },
        "lop_days": days["lop"],
        "earnings": earnings,
        "deductions": deductions,
        "gross_earnings": gross,
        "total_deductions": total_deductions,
        "net_pay": gross - total_deductions,
        "lop_amount": rupees(monthly * dec(days["lop"]) / dec(days["total"])) if days["total"] else 0,
        "pf": pf,
        "esi": esi,
        "pt": pt,
        "employer": employer,
        "company_cost": gross + employer["pf"] + employer["esi"],
        "adjustments": {k: (adjustments or {}).get(k) for k in (*ADJUSTMENTS, "note")},
    }
    result["problems"], result["warnings"] = check(staff, summary, result)
    return result


def check(staff: dict, summary: dict, slip: dict):
    """(problems that stop approval, things HR should look at)"""
    problems, warnings = [], []
    count = summary["count"]
    if not slip["monthly_gross"]:
        problems.append("No salary is set for this employee.")
    if slip["net_pay"] < 0:
        problems.append("Deductions are more than the salary.")
    if count["unmarked"]:
        effect = "paid" if any(d["kind"] == "unmarked" and d["pay"] for d in summary["days"].values()) else "not paid"
        warnings.append(f"Days without attendance: {count['unmarked']:g} ({effect}).")
    if count["upcoming"]:
        warnings.append(f"Days still to come: {count['upcoming']:g} (counted as worked).")
    if summary["no_checkout_days"]:
        warnings.append(f"Days without a check-out time: {summary['no_checkout_days']}.")
    if summary["worked_on_off_days"] and not slip["days"]["overtime_hours"]:
        warnings.append(f"Days off worked: {summary['worked_on_off_days']}.")
    if not (staff.get("account_number") and staff.get("ifsc_code")):
        warnings.append("Bank details are missing.")
    if slip["pf"] and not staff.get("uan_number"):
        warnings.append("PF number (UAN) is missing.")
    if slip["esi"] and not staff.get("esi_number"):
        warnings.append("ESI number is missing.")
    if dec(staff.get("loan_balance")) > 0 and not dec(staff.get("loan_instalment")):
        warnings.append("There is a loan but no monthly instalment.")
    if not day_of(staff.get("date_of_joining")):
        warnings.append("Joining date is missing, so the full month is counted.")
    return problems, warnings


def totals(slips: Iterable[dict]) -> dict:
    slips = list(slips)

    def add(get):
        return sum(get(s) or 0 for s in slips)

    return {
        "employees": len(slips),
        "gross": add(lambda s: s["gross_earnings"]),
        "deductions": add(lambda s: s["total_deductions"]),
        "net": add(lambda s: s["net_pay"]),
        "pf_employee": add(lambda s: (s["pf"] or {}).get("employee")),
        "pf_employer": add(lambda s: (s["pf"] or {}).get("employer_total")),
        "esi_employee": add(lambda s: (s["esi"] or {}).get("employee")),
        "esi_employer": add(lambda s: (s["esi"] or {}).get("employer")),
        "pt": add(lambda s: s["pt"]),
        "tds": add(lambda s: next((d["amount"] for d in s["deductions"] if d["key"] == "tds"), 0)),
        "loan": add(lambda s: next((d["amount"] for d in s["deductions"] if d["key"] == "loan"), 0)),
        "company_cost": add(lambda s: s["company_cost"]),
        "with_problems": sum(1 for s in slips if s["problems"]),
        "with_warnings": sum(1 for s in slips if s["warnings"]),
    }
