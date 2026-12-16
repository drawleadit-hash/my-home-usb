"""
Files HR downloads after salaries are approved.

  PF         the text file the EPFO employer site accepts (ECR, "#~#" between fields)
  ESI        the columns of ESIC's monthly contribution sheet
  bank       a list for the bank's bulk payment upload
  register   the full salary register
"""
import csv
import io
import re
from datetime import date
from typing import List, Tuple

from openpyxl import Workbook

from hr_engine.workdays import day_of


def _plain(text) -> str:
    """A cell that a spreadsheet will not run as a formula."""
    text = str(text if text is not None else "").strip()
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t") else text


def _digits(text) -> str:
    return re.sub(r"\D", "", str(text or ""))


def not_paid_days(slip: dict) -> int:
    return int(slip["days"]["lop"] + 0.5)


def pf_file(slips: List[dict]) -> Tuple[str, List[str]]:
    """(file text, names left out because the UAN is missing or wrong)"""
    lines, missing = [], []
    for s in slips:
        pf = s.get("pf")
        if not pf or not pf["epf_wages"]:
            continue
        uan = _digits(s.get("uan_number"))
        if len(uan) != 12:
            missing.append(s["staff_name"])
            continue
        name = re.sub(r"[^A-Za-z .']", " ", s["staff_name"]).strip().upper()
        lines.append("#~#".join(str(v) for v in (
            uan, name, s["gross_earnings"], pf["epf_wages"], pf["eps_wages"], pf["edli_wages"],
            pf["employee"], pf["eps"], pf["epf_employer"], not_paid_days(s), 0)))
    return "\r\n".join(lines) + ("\r\n" if lines else ""), missing


def esi_file(slips: List[dict]) -> Tuple[bytes, List[str]]:
    book = Workbook()
    sheet = book.active
    sheet.title = "Sheet1"
    sheet.append(["IP Number", "IP Name", "No of Days for which wages paid/payable during the month",
                  "Total Monthly Wages", "Reason Code for Zero workings days", "Last Working Day"])
    missing = []
    for s in slips:
        esi = s.get("esi")
        if not esi:
            continue
        number = _digits(s.get("esi_number"))
        if len(number) not in (10, 17):
            missing.append(s["staff_name"])
            continue
        days = int(s["days"]["paid"] + 0.999) if s["days"]["paid"] else 0
        left = day_of(s.get("last_working_day"))
        leaving = bool(left) and left[:7] == f"{s['year']:04d}-{s['month']:02d}"
        # ESIC reason codes: 1 = on leave (no work this month), 2 = left service.
        reason = "" if days else (2 if leaving else 1)
        sheet.append([number, _plain(s["staff_name"]), days, esi["wages"], reason,
                      date.fromisoformat(left).strftime("%d/%m/%Y") if leaving and not days else ""])
        sheet.cell(row=sheet.max_row, column=1).number_format = "@"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), missing


def _csv(rows: List[list]) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def bank_file(slips: List[dict], label: str) -> Tuple[bytes, List[str]]:
    rows, missing = [["Name", "Account number", "IFSC", "Bank", "Amount", "Note"]], []
    for s in slips:
        if s["net_pay"] <= 0:
            continue
        if not (s.get("account_number") and s.get("ifsc_code")):
            missing.append(s["staff_name"])
            continue
        # The tab keeps long account numbers as text when opened in a spreadsheet.
        rows.append([_plain(s["staff_name"]), f"{s['account_number']}\t", _plain(s["ifsc_code"]),
                     _plain(s.get("bank_name")), s["net_pay"], f"Salary {label}"])
    return _csv(rows), missing


def register_file(slips: List[dict]) -> bytes:
    earning_keys, deduction_keys = {}, {}
    for s in slips:
        earning_keys.update({e["key"]: e["label"] for e in s["earnings"]})
        deduction_keys.update({d["key"]: d["label"] for d in s["deductions"]})
    rows = [["Code", "Name", "Department", "Designation", "Days in month", "Paid days", "Unpaid days",
             *earning_keys.values(), "Gross", *deduction_keys.values(), "Total deductions", "Net pay",
             "Employer PF", "Employer ESI", "Company cost"]]
    for s in slips:
        earned = {e["key"]: e["amount"] for e in s["earnings"]}
        taken = {d["key"]: d["amount"] for d in s["deductions"]}
        rows.append([_plain(s.get("employee_code")), _plain(s["staff_name"]), _plain(s.get("department")),
                     _plain(s.get("designation")), s["days"]["total"], s["days"]["paid"], s["days"]["lop"],
                     *[earned.get(k, 0) for k in earning_keys], s["gross_earnings"],
                     *[taken.get(k, 0) for k in deduction_keys], s["total_deductions"], s["net_pay"],
                     s["employer"]["pf"], s["employer"]["esi"], s["company_cost"]])
    return _csv(rows)
