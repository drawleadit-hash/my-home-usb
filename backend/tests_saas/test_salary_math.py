"""
Salary rules, with the expected amounts worked out by hand in the comments.
No database is used here.
"""
import copy
from datetime import datetime

import pytest

from hr_engine.exports import bank_file, esi_file, pf_file, register_file
from hr_engine.leave import balances
from hr_engine.payslip import calculate
from hr_engine.settings import RulesIn, new_company_settings
from hr_engine.statutory import DEFAULT_STATUTORY, clean_statutory, pf_ceiling_parts
from hr_engine.workdays import IST, late_minutes, month_dates, summarise_month, work_date, worked_minutes


def rules(**changes):
    r = copy.deepcopy(new_company_settings("Test"))
    for key, value in changes.items():
        target = r
        *parents, last = key.split("__")
        for p in parents:
            target = target[p]
        target[last] = value
    return r


def present(year, month, skip=(), **extra):
    return [{"date": d, "status": "present", **extra} for d in month_dates(year, month) if d not in skip]


def person(**fields):
    return {"staff_id": "s1", "name": "Asha", "status": "active", "date_of_joining": "2020-01-01",
            "account_number": "12345678", "ifsc_code": "HDFC0001234", "uan_number": "1" * 12, "esi_number": "2" * 10, **fields}


def slip(staff, r, year=2026, month=11, records=None, today="2027-12-31", **kw):
    records = present(year, month) if records is None else records
    return calculate(staff, summarise_month(staff, records, r, year, month, today), r, DEFAULT_STATUTORY, year, month, **kw)


def amount(result, key):
    return next((x["amount"] for x in result["earnings"] + result["deductions"] if x["key"] == key), 0)


# ---------- days ----------

def test_full_month_is_full_salary():
    s = slip(person(basic_salary=20000, hra=8000, other_allowances=2000), rules())
    assert (s["gross_earnings"], s["total_deductions"], s["net_pay"]) == (30000, 0, 30000)


def test_sundays_and_holidays_are_paid_without_attendance():
    r = rules(holidays=[{"date": "2026-11-09", "name": "Holiday"}])
    off = {"2026-11-01", "2026-11-08", "2026-11-15", "2026-11-22", "2026-11-29", "2026-11-09"}
    s = slip(person(basic_salary=30000), r, records=present(2026, 11, skip=off))
    assert s["days"]["lop"] == 0 and s["net_pay"] == 30000
    assert s["days"]["weekly_off"] == 5 and s["days"]["holiday"] == 1


def test_absent_calendar_basis():
    # 30000 / 30 days = 1000 a day; 2 absent days = 28000
    records = present(2026, 11, skip={"2026-11-03", "2026-11-04"}) + [
        {"date": "2026-11-03", "status": "absent"}, {"date": "2026-11-04", "status": "absent"}]
    s = slip(person(basic_salary=30000), rules(), records=records)
    assert s["days"]["lop"] == 2 and s["net_pay"] == 28000


def test_absent_working_day_basis():
    # November 2026 has 25 working days. 25000 / 25 = 1000 a day; 2 absent = 23000
    off = {"2026-11-01", "2026-11-08", "2026-11-15", "2026-11-22", "2026-11-29"}
    records = present(2026, 11, skip=off | {"2026-11-03", "2026-11-04"})
    s = slip(person(basic_salary=25000), rules(payroll__days_basis="working"), records=records)
    assert s["days"]["total"] == 25 and s["days"]["lop"] == 2 and s["net_pay"] == 23000


def test_unmarked_days_follow_the_company_rule_and_warn():
    records = present(2026, 11, skip={"2026-11-03"})
    unpaid = slip(person(basic_salary=30000), rules(), records=records)
    paid = slip(person(basic_salary=30000), rules(payroll__unmarked_days="paid"), records=records)
    assert unpaid["net_pay"] == 29000 and paid["net_pay"] == 30000
    assert "Days without attendance: 1 (not paid)." in unpaid["warnings"]
    assert "Days without attendance: 1 (paid)." in paid["warnings"]


def test_half_day_paid_leave_and_unpaid_leave():
    skip = {"2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"}
    records = present(2026, 11, skip=skip) + [
        {"date": "2026-11-03", "status": "half_day"},                               # half pay
        {"date": "2026-11-04", "status": "half_day", "leave_type": "CL"},           # other half is paid leave
        {"date": "2026-11-05", "status": "sick_leave", "leave_type": "SL"},         # paid
        {"date": "2026-11-06", "status": "unpaid_leave", "leave_type": "LWP"}]      # not paid
    s = slip(person(basic_salary=30000), rules(), records=records)
    assert s["days"]["lop"] == 1.5 and s["net_pay"] == 28500


def test_joining_and_leaving_inside_the_month():
    # Joined 16 November: 15 of 30 days. Left 10 November: 10 of 30 days.
    joined = slip(person(basic_salary=30000, date_of_joining="2026-11-16"), rules())
    left = slip(person(basic_salary=30000, last_working_day="2026-11-10"), rules())
    assert joined["net_pay"] == 15000 and left["net_pay"] == 10000


def test_no_work_all_month_means_no_sunday_pay():
    assert slip(person(basic_salary=30000), rules(), records=[])["net_pay"] == 0


def test_days_still_to_come_count_as_worked_with_a_warning():
    s = slip(person(basic_salary=30000), rules(), records=present(2026, 11)[:20], today="2026-11-20")
    assert s["net_pay"] == 30000 and any("still to come" in w for w in s["warnings"])


def test_certain_saturdays_off():
    r = rules(saturday_off_weeks=[2, 4])
    days = summarise_month(person(), [], r, 2026, 11, "2026-11-30")["days"]
    assert days["2026-11-14"]["kind"] == "weekly_off" and days["2026-11-28"]["kind"] == "weekly_off"
    assert days["2026-11-07"]["kind"] == "unmarked"


# ---------- PF ----------

def test_pf_after_the_new_limit():
    # Basic 30000, limit 25000: employee 12% = 3000; pension 8.33% = 2082.5 -> 2083; rest 917
    pf = slip(person(basic_salary=30000), rules(pf__enabled=True))["pf"]
    assert (pf["epf_wages"], pf["employee"], pf["eps"], pf["epf_employer"]) == (25000, 3000, 2083, 917)


def test_pf_before_the_new_limit():
    # Limit 15000: 1800; pension 1249.5 -> 1250; rest 550
    pf = slip(person(basic_salary=30000), rules(pf__enabled=True), month=8)["pf"]
    assert (pf["epf_wages"], pf["employee"], pf["eps"], pf["epf_employer"]) == (15000, 1800, 1250, 550)


def test_pf_in_the_month_the_limit_changed():
    # 1-16 September at 15000, 17-30 at 25000: 15000*16/30 + 25000*14/30 = 8000 + 11666.67 = 19667
    assert pf_ceiling_parts(DEFAULT_STATUTORY, 2026, 9) == [(16, 15000), (14, 25000)]
    assert slip(person(basic_salary=30000), rules(pf__enabled=True), month=9)["pf"]["epf_wages"] == 19667
    # 20000 a month: 8000 + 20000*14/30 = 8000 + 9333.33 = 17333
    assert slip(person(basic_salary=20000), rules(pf__enabled=True), month=9)["pf"]["epf_wages"] == 17333


def test_pf_on_low_wages_full_wages_and_after_absence():
    assert slip(person(basic_salary=10000), rules(pf__enabled=True))["pf"]["employee"] == 1200
    full = slip(person(basic_salary=30000), rules(pf__enabled=True, pf__limit_to_ceiling=False))["pf"]
    assert (full["employee"], full["eps"], full["epf_employer"]) == (3600, 2083, 1517)
    # 15 of 30 days: wages 5000 -> 600
    assert slip(person(basic_salary=10000, date_of_joining="2026-11-16"), rules(pf__enabled=True))["pf"]["employee"] == 600


def test_pf_wage_choices():
    staff = person(basic_salary=8000, hra=6000, other_allowances=6000)
    assert slip(staff, rules(pf__enabled=True))["pf"]["wages"] == 8000
    assert slip(staff, rules(pf__enabled=True, pf__wage_base="labour_code"))["pf"]["wages"] == 10000
    assert slip(staff, rules(pf__enabled=True, pf__wage_base="gross_less_hra"))["pf"]["wages"] == 14000


def test_pf_without_pension():
    for staff in (person(basic_salary=10000, eps_member=False), person(basic_salary=10000, date_of_birth="1968-10-15")):
        pf = slip(staff, rules(pf__enabled=True))["pf"]
        assert (pf["eps"], pf["epf_employer"]) == (0, 1200)
    assert slip(person(basic_salary=10000, pf_applicable=False), rules(pf__enabled=True))["pf"] is None


# ---------- ESI ----------

def test_esi_rounds_up():
    # 18001 * 0.75% = 135.0075 -> 136; 3.25% = 585.03 -> 586
    esi = slip(person(basic_salary=18001), rules(esi__enabled=True))["esi"]
    assert (esi["employee"], esi["employer"]) == (136, 586)


def test_esi_limit_and_continuing_after_a_raise():
    r = rules(esi__enabled=True)
    assert slip(person(basic_salary=21000), r)["esi"]["employee"] == 158   # 157.5
    assert slip(person(basic_salary=21001), r)["esi"] is None
    assert slip(person(basic_salary=25000), r, esi_covered_before=True)["esi"]["employee"] == 188  # 187.5


# ---------- professional tax (Chennai) ----------

@pytest.mark.parametrize("monthly,tax", [(3500, 0), (5000, 180), (7500, 425), (10000, 930), (12500, 1025), (12501, 1250)])
def test_professional_tax_slabs(monthly, tax):
    # Half-year income = monthly x 6; taken in January by default
    r = rules(pt__enabled=True)
    assert slip(person(basic_salary=monthly), r, year=2027, month=1)["pt"] == tax
    assert slip(person(basic_salary=monthly), r, year=2026, month=11)["pt"] == 0


def test_professional_tax_once_and_when_leaving():
    r = rules(pt__enabled=True)
    assert slip(person(basic_salary=20000), r, year=2027, month=1, pt_deducted_before=True)["pt"] == 0
    # Missed in January (for example joined in February): taken in March. 2 months x 20000 = 40000 -> 425
    assert slip(person(basic_salary=20000, date_of_joining="2027-02-01"), r, year=2027, month=3)["pt"] == 425
    # Leaves in November: 2 months x 20000 = 40000 -> 425
    assert slip(person(basic_salary=20000, last_working_day="2026-11-30"), r)["pt"] == 425


# ---------- other lines ----------

def test_overtime():
    # 30 x 8 h: 24000 / 30 / 8 = 100 an hour, double = 200. 2 extra hours = 400.
    r = rules(payroll__overtime={"enabled": True, "rate": 2, "min_minutes": 30})
    records = present(2026, 11)
    records[2] = {"date": "2026-11-03", "status": "present", "check_in": "2026-11-03T09:30:00+05:30", "check_out": "2026-11-03T20:30:00+05:30"}
    s = slip(person(basic_salary=24000), r, records=records)
    assert amount(s, "overtime") == 400 and s["net_pay"] == 24400
    assert amount(slip(person(basic_salary=24000), rules(), records=records), "overtime") == 0


def test_late_rule():
    # 7 late days, half a day for every 3 = 1 day = 1000
    records = [{**r, "is_late": True, "late_minutes": 20} if i in (1, 2, 3, 4, 5, 6, 8) else r for i, r in enumerate(present(2026, 11))]
    on = slip(person(basic_salary=30000), rules(payroll__late_rule={"enabled": True, "days": 3}), records=records)
    off = slip(person(basic_salary=30000), rules(), records=records)
    assert on["net_pay"] == 29000 and off["net_pay"] == 30000


def test_loan_is_taken_in_instalments_and_never_more_than_owed():
    assert amount(slip(person(basic_salary=30000, loan_balance=10000, loan_instalment=2000), rules()), "loan") == 2000
    assert amount(slip(person(basic_salary=30000, loan_balance=500, loan_instalment=2000), rules()), "loan") == 500
    none = slip(person(basic_salary=30000, loan_balance=10000), rules())
    assert amount(none, "loan") == 0 and any("loan" in w for w in none["warnings"])
    # never takes the salary below zero
    assert slip(person(basic_salary=1000, loan_balance=10000, loan_instalment=2000), rules())["net_pay"] == 0


def test_one_month_changes():
    s = slip(person(basic_salary=30000, tds=1500), rules(),
             adjustments={"incentive": 2000, "reimbursement": 500, "tds": None, "other_deduction": 100})
    assert s["net_pay"] == 30000 + 2000 + 500 - 1500 - 100
    assert slip(person(basic_salary=30000, tds=1500), rules(), adjustments={"tds": 0})["net_pay"] == 30000


def test_problems_stop_approval():
    assert slip(person(), rules())["problems"]
    assert slip(person(basic_salary=1000, tds=5000), rules())["problems"]


def test_everything_together_adds_up():
    r = rules(pf__enabled=True, esi__enabled=True, pt__enabled=True)
    s = slip(person(basic_salary=12000, hra=5000, ta=1001.5, other_allowances=1999, tds=100, loan_balance=900, loan_instalment=300),
             r, year=2027, month=1)
    assert s["gross_earnings"] == sum(e["amount"] for e in s["earnings"]) == 12000 + 5000 + 1002 + 1999
    assert s["net_pay"] == s["gross_earnings"] - sum(d["amount"] for d in s["deductions"])
    assert all(isinstance(x["amount"], int) for x in s["earnings"] + s["deductions"])


# ---------- shifts ----------

NIGHT = {"shift_id": "n", "start": "22:00", "end": "06:00", "grace_minutes": 10, "break_minutes": 0}
DAY = {"shift_id": "d", "start": "09:30", "end": "18:30", "grace_minutes": 15, "break_minutes": 60}


@pytest.mark.parametrize("shift,moment,day", [
    (DAY, "2026-11-03T09:20", "2026-11-03"), (DAY, "2026-11-03T23:50", "2026-11-03"),
    (NIGHT, "2026-11-03T21:50", "2026-11-03"), (NIGHT, "2026-11-04T00:20", "2026-11-03"), (NIGHT, "2026-11-04T18:00", "2026-11-04")])
def test_which_day_a_check_in_belongs_to(shift, moment, day):
    assert work_date(shift, datetime.fromisoformat(moment).replace(tzinfo=IST)) == day


def test_late_and_worked_time():
    def at(text):
        return datetime.fromisoformat(text).replace(tzinfo=IST)
    assert late_minutes(DAY, "2026-11-03", at("2026-11-03T09:45")) == 0
    assert late_minutes(DAY, "2026-11-03", at("2026-11-03T09:46")) == 16
    assert late_minutes(NIGHT, "2026-11-03", at("2026-11-04T00:20")) == 140
    night = {"check_in": "2026-11-03T22:00:00+05:30", "check_out": "2026-11-04T06:00:00+05:30"}
    assert worked_minutes(night, NIGHT) == 480


# ---------- leave balance ----------

def test_leave_balance_carry_and_joining_share():
    r = rules(leave_start_year=2026)
    long_ago = person(date_of_joining="2020-01-01", leave_opening={"PL": 3})
    # 2026: 12 + 3 opening - 5 used = 10 carried (limit 12). 2027: 12 + 10 - 2 = 20
    used = {(2026, "PL", "approved"): 5, (2027, "PL", "approved"): 2}
    assert balances(long_ago, r, used, 2027)["PL"]["available"] == 20
    assert balances(long_ago, r, used, 2027)["SL"]["carried"] == 0
    # Joined in July: 6 of 12 months
    assert balances(person(date_of_joining="2027-07-10"), r, {}, 2027)["PL"]["available"] == 6
    assert balances(long_ago, r, {}, 2027)["LWP"]["available"] is None


# ---------- files ----------

def test_pf_file_line():
    s = slip(person(basic_salary=30000), rules(pf__enabled=True))
    s.update(staff_name="Asha R.", uan_number="100200300400")
    text, missing = pf_file([s, {**s, "staff_name": "No Number", "uan_number": ""}])
    assert text == "100200300400#~#ASHA R.#~#30000#~#25000#~#25000#~#25000#~#3000#~#2083#~#917#~#0#~#0\r\n"
    assert missing == ["No Number"]


def test_other_files_and_formula_safety():
    s = slip(person(basic_salary=18000), rules(esi__enabled=True))
    s.update(staff_name="=cmd()", esi_number="1234567890", account_number="00123456", ifsc_code="HDFC0001234", bank_name="HDFC")
    from io import BytesIO
    from openpyxl import load_workbook
    content, _ = esi_file([s])
    row = [c.value for c in list(load_workbook(BytesIO(content)).active.rows)[1]]
    assert row[0] == "1234567890" and row[1] == "'=cmd()" and row[2] == 30 and row[3] == 18000
    text = bank_file([s], "November 2026")[0].decode("utf-8-sig")
    assert "'=cmd()" in text and "00123456\t" in text and "17865" in text  # 18000 - 135
    assert "Basic" in register_file([s]).decode("utf-8-sig")


# ---------- checking typed rules ----------

def test_rules_are_checked():
    good = new_company_settings("T")
    fields = {k: good[k] for k in RulesIn.model_fields}
    RulesIn(**fields)
    for change in ({"default_shift_id": "none"}, {"weekly_offs": [9]}, {"departments": []},
                   {"pt": {"enabled": True, "deduct_months": [8, 9]}}, {"leave_limits": {"bad code": {"name": "x"}}},
                   {"shifts": [{"shift_id": "general", "name": "x", "start": "25:00", "end": "18:00"}]}):
        with pytest.raises(ValueError):
            RulesIn(**{**fields, **change})


def test_statutory_numbers_are_checked():
    assert clean_statutory(copy.deepcopy(DEFAULT_STATUTORY)) == DEFAULT_STATUTORY
    for path, value in ((("esi", "ceiling"), -1), (("pf", "ceilings"), []), (("pf", "employee_percent"), "12")):
        bad = copy.deepcopy(DEFAULT_STATUTORY)
        bad[path[0]][path[1]] = value
        with pytest.raises(ValueError):
            clean_statutory(bad)
