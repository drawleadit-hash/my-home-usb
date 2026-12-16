"""
The HR product from the first employee to a paid salary, and who may do what.
"""
import io
from datetime import datetime, timedelta, timezone

import pytest

from hr_engine.workdays import IST, month_dates
from tests_saas.conftest import PASSWORD

TODAY = datetime.now(IST).date()
LAST_MONTH = (TODAY.replace(day=1) - timedelta(days=1))
Y, M = LAST_MONTH.year, LAST_MONTH.month
DAYS = month_dates(Y, M)
RUN = f"/hr/runs/{Y}/{M}"


def fill_attendance(company, staff, status="present", skip=()):
    company.db.attendance.insert_many([
        {"attendance_id": f"a{staff['staff_id']}{d}", "staff_id": staff["staff_id"], "date": d, "status": status, "staff_name": staff["name"]}
        for d in DAYS if d not in skip])


def next_working_days(count, start_in=3):
    """Dates from now on that are not Sundays, all in one year."""
    day, result = TODAY + timedelta(days=start_in), []
    if (day + timedelta(days=count + 3)).year != day.year:
        day = day.replace(year=day.year + 1, month=1, day=4)
    while len(result) < count:
        if day.weekday() != 6:
            result.append(day.isoformat())
        day += timedelta(days=1)
    return result


@pytest.fixture()
def co(world):
    return world.company()


# ---------- employees ----------

def test_employee_codes_are_never_used_twice(co):
    a, b = co.employee("A")[0], co.employee("B")[0]
    assert (a["employee_code"], b["employee_code"]) == ("EMP0001", "EMP0002")
    co.owner.ok("DELETE", f"/hr/staff/{a['staff_id']}")
    co.owner.ok("DELETE", f"/hr/staff/{a['staff_id']}/permanent")
    assert co.employee("C")[0]["employee_code"] == "EMP0003"
    assert co.owner.post("/hr/staff", {"name": "D", "employee_code": "EMP0002"}).status_code == 400


def test_employee_details_are_checked(co):
    for bad in ({"aadhar_number": "123"}, {"pan_number": "x"}, {"ifsc_code": "bad"}, {"uan_number": "12"}, {"email": "nope"},
                {"basic_salary": -5}, {"date_of_joining": "soon"}, {"shift_id": "moon"}, {"reporting_manager_id": "nobody"},
                {"status": "terminated"}, {"linked_user_id": "user_1"}, {"name": ""}):
        assert co.owner.post("/hr/staff", {"name": "X", **bad}).status_code == 400, bad
    s = co.employee("Good", aadhar_number="1234 5678 9012", pan_number="abcde1234f", basic_salary=10000, hra=5000)[0]
    assert s["aadhar_number"] == "123456789012" and s["pan_number"] == "ABCDE1234F" and s["gross_salary"] == 15000


def test_managers_cannot_form_a_circle(co):
    a = co.employee("A")[0]["staff_id"]
    b = co.employee("B", reporting_manager_id=a)[0]["staff_id"]
    assert co.owner.patch(f"/hr/staff/{a}", {"reporting_manager_id": b}).status_code == 400
    assert co.owner.patch(f"/hr/staff/{a}", {"reporting_manager_id": a}).status_code == 400


def test_import_adds_updates_and_explains_errors(co):
    rows = [{"name": "One", "employee_code": "X1", "basic_salary": "12,000", "date_of_joining": "01-04-2025"},
            {"name": "Two", "employee_code": "X2", "basic_salary": "abc"}, {"name": ""},
            {"name": "Three", "aadhar_number": "6.06602E+11"}]
    r = co.owner.ok("POST", "/hr/staff/bulk-import", {"employees": rows})
    assert (r["imported"], r["skipped_invalid"]) == (1, 3) and len(r["errors"]) == 3
    r = co.owner.ok("POST", "/hr/staff/bulk-import", {"employees": [{"employee_code": "X1", "name": "One New", "hra": "500"}]})
    assert r["updated"] == 1
    staff = co.owner.ok("GET", "/hr/staff")
    assert len(staff) == 1 and staff[0]["name"] == "One New" and staff[0]["gross_salary"] == 12500 and staff[0]["date_of_joining"] == "2025-04-01"


def test_leaving_closes_the_login(co):
    s, login = co.employee("Leaver", role="employee", date_of_joining="2020-01-01")
    r = co.owner.ok("DELETE", f"/hr/staff/{s['staff_id']}?last_working_day={TODAY.isoformat()}&exit_reason=New+job")
    assert r["last_working_day"] == TODAY.isoformat()
    assert login.get("/hr/me").status_code == 401
    assert co.site.post("/auth/login", {"email": login.email, "password": PASSWORD}).status_code == 403


# ---------- who may do what ----------

def test_an_employee_sees_only_their_own_records(co):
    other, _ = co.employee("Other", role="employee", basic_salary=99999)
    mine, me = co.employee("Me", role="employee", basic_salary=11111)
    for method, path, body in (
            ("GET", "/hr/staff", None), ("GET", f"/hr/staff/{other['staff_id']}", None), ("GET", "/hr/users", None),
            ("GET", "/hr/rules", None), ("GET", "/hr/settings", None), ("GET", "/hr/dashboard", None), ("GET", "/hr/runs", None), ("GET", RUN, None),
            ("POST", "/hr/runs", {"year": Y, "month": M}), ("POST", f"{RUN}/approve", {"checked": True}), ("GET", f"{RUN}/file/register", None),
            ("GET", "/hr/attendance/daily", None), ("GET", f"/hr/attendance/monthly?month={M}&year={Y}", None),
            ("POST", "/hr/attendance/mark", {"staff_id": mine["staff_id"], "date": DAYS[0], "status": "P"}),
            ("POST", "/hr/attendance/times", {"staff_id": mine["staff_id"], "date": DAYS[0], "check_in": "09:00"}),
            ("POST", "/hr/attendance/essl-sync", {"records": [1]}), ("GET", "/hr/leave/requests", None), ("GET", "/hr/terminated-staff", None),
            ("GET", f"/hr/leave/balance/{other['staff_id']}", None), ("GET", f"/hr/staff/{other['staff_id']}/documents", None),
            ("GET", f"/hr/payslip/{other['staff_id']}?month={M}&year={Y}", None), ("POST", "/hr/attendance/generate-sync-key", {}),
            ("PATCH", f"/hr/staff/{mine['staff_id']}", {"basic_salary": 900000}), ("POST", "/hr/users/create", {"email": "a@b.com"})):
        kw = {"json": body} if body is not None else {}
        assert me.request(method, path, **kw).status_code == 403, (method, path)
    assert "99999" not in me.get("/hr/me").text


def test_hr_cannot_take_over_the_owner(co):
    _, hr = co.employee("Hema", role="hr")
    _, hr2 = co.employee("Hari", role="hr")
    users = {u["email"]: u["user_id"] for u in co.owner.ok("GET", "/hr/users")}
    owner, second = users[co.record["owner_email"]], users[hr2.email]
    for target in (owner, second):
        assert hr.post(f"/hr/users/{target}/reset-password", {"new_password": "Hacked-pass-1"}).status_code == 403
        assert hr.patch(f"/hr/users/{target}/update-role", {"email": "new@example.com"}).status_code == 403
    for role in ("super_admin", "hr", "general_manager"):
        r = hr.post("/hr/users/create", {"email": "x@example.com", "password": PASSWORD, "confirm_password": PASSWORD, "role": role, "name": "X"})
        assert r.status_code in (400, 403)
    assert hr.patch(f"/hr/users/{users[hr.email]}/update-role", {"role": "super_admin"}).status_code in (400, 403)
    # HR links the owner's employee record to their own login? Not possible either.
    s, _ = co.employee("Linked", role="employee")
    assert hr.post(f"/hr/users/{users[hr.email]}/link-staff", {"staff_id": s["staff_id"]}).status_code == 400


def test_the_company_keeps_an_owner(co):
    me = co.owner.ok("GET", "/auth/me")["user_id"]
    assert co.owner.patch(f"/hr/users/{me}/update-role", {"role": "employee"}).status_code == 400
    assert co.owner.patch(f"/hr/users/{me}/update-role", {"is_active": False}).status_code == 400
    assert co.owner.delete(f"/hr/users/{me}").status_code == 400


def test_new_password_signs_out_the_old_sessions(co):
    _, login = co.employee("P", role="employee")
    uid = login.ok("GET", "/auth/me")["user_id"]
    co.owner.ok("POST", f"/hr/users/{uid}/reset-password", {"new_password": "Fresh-pass-9"})
    assert login.get("/auth/me").status_code == 401
    assert co.site.login(login.email, "Fresh-pass-9")


def test_old_salary_screens_are_closed(co):
    """One company never has two salary results for the same month."""
    for method, path, body in (("POST", "/hr/salary/calculate", {"month": M, "year": Y}), ("GET", f"/hr/salary/list?month={M}&year={Y}", None),
                               ("GET", "/hr/payroll", None), ("POST", "/hr/payroll/generate", {"month": M, "year": Y}), ("GET", "/hr/attendance", None)):
        kw = {"json": body} if body is not None else {}
        assert co.owner.request(method, path, **kw).status_code == 404, path


# ---------- check-in ----------

def test_check_in_break_and_out(co):
    _, me = co.employee("Asha", role="employee")
    assert me.ok("GET", "/hr/my-status")["checked_in"] is False
    assert me.post("/hr/check-out", {}).status_code == 400
    me.ok("POST", "/hr/check-in", {})
    assert me.post("/hr/check-in", {}).status_code == 400
    me.ok("POST", "/hr/break-start", {})
    assert me.ok("GET", "/hr/my-status")["on_break"] is True
    me.ok("POST", "/hr/break-end", {})
    me.ok("POST", "/hr/check-out", {})
    status = me.ok("GET", "/hr/my-status")
    assert status["checked_out"] and len(status["breaks"]) == 1
    assert me.post("/hr/check-in", {}).status_code == 400


def test_location_is_needed_only_when_the_company_says_so(co):
    _, me = co.employee("Asha", role="employee")
    co.rules(require_gps=True)
    assert me.post("/hr/check-in", {}).status_code == 400
    me.ok("POST", "/hr/check-in", {"latitude": 13.0, "longitude": 80.2})
    assert co.db.attendance.find_one({})["check_in_location"]["latitude"] == 13.0


def test_check_in_twice_at_the_same_moment_makes_one_record(world, co):
    from concurrent.futures import ThreadPoolExecutor
    _, me = co.employee("Asha", role="employee")
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: world.client.post(
            f"http://{co.host}/api/hr/check-in", json={}, headers={"host": co.host, "authorization": f"Bearer {me.token}"}).status_code, range(4)))
    assert sorted(codes) == [200, 400, 400, 400] and co.db.attendance.count_documents({}) == 1


def test_night_shift_is_one_record(world, co):
    from core.platform import tenant_for
    from core.tenancy import tenant_context
    from hr_engine import attendance
    from hr_engine.settings import hr_settings
    night = {"shift_id": "night", "name": "Night", "start": "22:00", "end": "06:00", "grace_minutes": 10}
    co.rules(shifts=[{"shift_id": "general", "name": "General", "start": "09:30", "end": "18:30"}, night])
    staff, _ = co.employee("Nila", shift_id="night")
    yesterday = TODAY - timedelta(days=1)
    start = datetime.combine(yesterday, datetime.min.time(), IST).replace(hour=22, minute=5)

    async def work():
        with tenant_context(tenant_for(co.record)):
            rules = await hr_settings()
            record = await attendance.check_in(staff, rules, None, "u", start.astimezone(timezone.utc))
            return await attendance.check_out(record, staff, rules, None, (start + timedelta(hours=8)).astimezone(timezone.utc))

    record = world.client.portal.call(work)
    assert record["date"] == yesterday.isoformat() and record["work_hours"] == 8 and record["is_late"] is False
    assert co.db.attendance.count_documents({}) == 1


# ---------- HR marking and imports ----------

def test_marking_and_correcting_a_day(co):
    s, _ = co.employee("Asha", date_of_joining=DAYS[4])
    sid, day = s["staff_id"], DAYS[10]

    def mark(code, date=day):
        return co.owner.post("/hr/attendance/mark", {"staff_id": sid, "date": date, "status": code}).status_code

    assert mark("P") == 200 and mark("SL") == 200 and mark("LWP") == 200 and mark("BAD") == 400
    assert co.db.attendance.find_one({"date": day})["status"] == "unpaid_leave"
    assert mark("P", DAYS[0]) == 400  # before joining
    assert mark("P", (TODAY + timedelta(days=2)).isoformat()) == 400  # in the future
    assert mark("CLEAR") == 200 and co.db.attendance.count_documents({}) == 0
    r = co.owner.ok("POST", "/hr/attendance/times", {"staff_id": sid, "date": day, "check_in": "10:00", "check_out": "18:30"})
    assert (r["late_minutes"], r["work_hours"], r["status"]) == (30, 8.5, "present")
    assert co.owner.post("/hr/attendance/times", {"staff_id": sid, "date": day, "check_in": "18:00", "check_out": "09:00"}).status_code == 400


def test_sheet_upload(co):
    s, _ = co.employee("Asha")
    d = datetime.fromisoformat(DAYS[10])
    sheet = ("EmployeeCode,Date,InTime,OutTime,Status\n"
             f"{s['employee_code']},{d:%d-%m-%Y},09:50 AM,06:30 PM,Present\n"
             f"{s['employee_code']},{DAYS[11]},,,Absent\n"
             f"NOBODY,{DAYS[11]},09:30,18:30,Present\n{s['employee_code']},{DAYS[12]},25:99,18:30,Present\n")
    r = co.owner.ok("POST", "/hr/attendance/csv-upload", files={"file": ("a.csv", io.BytesIO(sheet.encode()), "text/csv")})
    assert r["synced"] == 2 and len(r["errors"]) == 2
    assert co.db.attendance.find_one({"date": DAYS[10]})["late_minutes"] == 20
    assert co.db.attendance.find_one({"date": DAYS[11]})["status"] == "absent"


def test_machine_does_not_undo_what_hr_decided(co):
    s, _ = co.employee("Asha")
    co.owner.ok("POST", "/hr/attendance/mark", {"staff_id": s["staff_id"], "date": DAYS[10], "status": "Halfday"})
    row = {"employee_code": s["employee_code"], "date": DAYS[10], "check_in": f"{DAYS[10]}T09:30:00", "check_out": f"{DAYS[10]}T18:30:00"}
    co.owner.ok("POST", "/hr/attendance/essl-sync", {"records": [row]})
    record = co.db.attendance.find_one({"date": DAYS[10]})
    assert record["status"] == "half_day" and record["check_in"]


def test_dashboard_and_calendar(co):
    s, me = co.employee("Asha", role="employee", department="Sales", date_of_joining="2020-01-01")
    co.employee("Bala", department="Sales", date_of_joining="2020-01-01")
    me.ok("POST", "/hr/check-in", {})
    board = co.owner.ok("GET", "/hr/dashboard")
    assert (board["total_staff"], board["today_present"], board["department_counts"]) == (2, 1, {"Sales": 2})
    daily = co.owner.ok("GET", "/hr/attendance/daily")
    assert daily["summary"]["total"] == 2 and daily["summary"]["working"] == 1
    month = co.owner.ok("GET", f"/hr/attendance/monthly?month={M}&year={Y}")
    assert month["days_in_month"] == len(DAYS) and all(len(p["days"]) == len(DAYS) for p in month["staff"])


# ---------- leave ----------

def test_leave_from_request_to_attendance(co):
    boss, manager = co.employee("Manager", role="employee", date_of_joining="2020-01-01")
    staff, me = co.employee("Asha", role="employee", reporting_manager_id=boss["staff_id"], date_of_joining="2020-01-01")
    _, stranger = co.employee("Stranger", role="employee")
    day1, day2 = next_working_days(2)

    body = {"leave_type": "CL", "start_date": day1, "end_date": day2, "reason": "Family"}
    leave = me.ok("POST", "/hr/leave/apply", body)
    assert leave["days"] == 2 and leave["status"] == "pending"
    assert me.post("/hr/leave/apply", body).status_code == 400  # same dates again
    assert any("Asha" in n["message"] for n in manager.ok("GET", "/notifications"))

    action = f"/hr/leave/{leave['leave_id']}/action"
    assert me.patch(action, {"action": "approve"}).status_code == 403
    assert stranger.patch(action, {"action": "approve"}).status_code == 403
    assert [r["leave_id"] for r in manager.ok("GET", "/hr/team/leave")] == [leave["leave_id"]]
    assert stranger.ok("GET", "/hr/team/leave") == []
    manager.ok("PATCH", action, {"action": "approve"})
    assert manager.patch(action, {"action": "reject"}).status_code == 409

    year = int(day1[:4])
    marked = list(co.db.attendance.find({"staff_id": staff["staff_id"]}))
    assert {r["date"] for r in marked} == {day1, day2} and {r["status"] for r in marked} == {"casual_leave"}
    if year == TODAY.year:
        assert me.ok("GET", "/hr/leave/my-balance")["CL"]["available"] == 4

    assert me.post(f"/hr/leave/{leave['leave_id']}/cancel").status_code == 403
    co.owner.ok("POST", f"/hr/leave/{leave['leave_id']}/cancel")
    assert co.db.attendance.count_documents({"staff_id": staff["staff_id"]}) == 0


def test_leave_rules(co):
    _, me = co.employee("Asha", role="employee", date_of_joining="2020-01-01")
    days = next_working_days(10)
    sunday = TODAY + timedelta(days=(6 - TODAY.weekday()) % 7 + 7)

    def apply(**kw):
        return me.post("/hr/leave/apply", {"leave_type": "CL", "start_date": days[0], "end_date": days[0], **kw})

    assert apply(leave_type="XX").status_code == 400
    assert apply(end_date="2020-01-01").status_code == 400 and apply(start_date="soon").status_code == 400
    assert apply(start_date=sunday.isoformat(), end_date=sunday.isoformat()).status_code == 400
    assert "left" in apply(end_date=days[9]).json()["detail"]  # 10 days asked, 6 allowed
    assert apply(end_date=days[1], is_half_day=True).status_code == 400
    assert apply(is_half_day=True).json()["days"] == 0.5
    assert apply(leave_type="LWP", start_date=days[1], end_date=days[9]).json()["days"] == 9  # no limit on unpaid leave


def test_hr_cannot_approve_their_own_leave(co):
    _, hr = co.employee("Hema", role="hr", date_of_joining="2020-01-01")
    day = next_working_days(1)[0]
    leave = hr.ok("POST", "/hr/leave/apply", {"leave_type": "PL", "start_date": day, "end_date": day})
    assert hr.patch(f"/hr/leave/{leave['leave_id']}/action", {"action": "approve"}).status_code == 403
    co.owner.ok("PATCH", f"/hr/leave/{leave['leave_id']}/action", {"action": "approve"})


# ---------- salary ----------

def test_salary_from_draft_to_paid(co):
    s, me = co.employee("Asha", role="employee", basic_salary=30000, date_of_joining="2020-01-01", loan_balance=5000,
                        loan_instalment=2000, account_number="123456789", ifsc_code="HDFC0001234", uan_number="1" * 12)
    sid = s["staff_id"]
    co.rules(pf={"enabled": True})
    fill_attendance(co, s, skip=DAYS[:1])
    co.owner.ok("POST", "/hr/attendance/mark", {"staff_id": sid, "date": DAYS[0], "status": "A"})

    r = co.owner.ok("POST", "/hr/runs", {"year": Y, "month": M})
    slip = r["slips"][0]
    assert r["run"]["status"] == "draft" and slip["days"]["lop"] == 1 and slip["pf"]["employee"] > 0
    net = slip["net_pay"]
    assert me.ok("GET", "/hr/me/payslips") == []  # a draft is not shown
    assert me.get(f"/hr/payslip/{sid}?month={M}&year={Y}").status_code == 404
    assert co.owner.get(f"{RUN}/file/bank").status_code == 409

    changed = co.owner.ok("PUT", f"{RUN}/staff/{sid}", {"incentive": 1000, "tds": 250, "note": "Good month"})
    assert changed["slip"]["net_pay"] == net + 1000 - 250 and changed["run"]["totals"]["net"] == net + 750
    # Calculating again keeps what HR typed
    run = co.owner.ok("POST", "/hr/runs", {"year": Y, "month": M})["run"]
    assert run["totals"]["net"] == net + 750

    assert co.owner.post(f"{RUN}/approve", {"checked": True, "calculated_at": "old"}).status_code == 409
    co.owner.ok("POST", f"{RUN}/approve", {"checked": True, "calculated_at": run["calculated_at"]})
    assert co.db.staff.find_one({"staff_id": sid})["loan_balance"] == 3000
    assert co.owner.post(f"{RUN}/approve", {"checked": True}).status_code == 409
    assert co.owner.post("/hr/runs", {"year": Y, "month": M}).status_code == 409
    assert co.owner.put(f"{RUN}/staff/{sid}", {"incentive": 1}).status_code == 409

    # The month is closed for attendance changes
    assert co.owner.post("/hr/attendance/mark", {"staff_id": sid, "date": DAYS[0], "status": "P"}).status_code == 409
    assert co.owner.ok("POST", "/hr/attendance/essl-sync", {"records": [
        {"employee_code": s["employee_code"], "date": DAYS[0], "check_in": f"{DAYS[0]}T09:00:00"}]})["synced"] == 0

    assert me.ok("GET", "/hr/me/payslips")[0]["net_pay"] == net + 750
    mine = me.ok("GET", f"/hr/payslip/{sid}?month={M}&year={Y}")
    assert mine["payroll"]["net_pay"] == net + 750 and "aadhar_number" not in mine["staff"]
    assert str(net + 750) in co.owner.get(f"{RUN}/file/bank").text
    assert co.owner.get(f"{RUN}/file/pf").text.startswith("1" * 12 + "#~#ASHA#~#")

    co.owner.ok("POST", f"{RUN}/paid", {"paid_on": TODAY.isoformat()})
    assert me.ok("GET", "/hr/me/payslips")[0]["status"] == "paid"


def test_only_the_owner_reopens_and_the_loan_comes_back(co):
    s, _ = co.employee("Asha", basic_salary=30000, date_of_joining="2020-01-01", loan_balance=5000, loan_instalment=2000)
    _, hr = co.employee("Hema", role="hr", basic_salary=20000, date_of_joining="2020-01-01")
    for person in co.db.staff.find({}):
        fill_attendance(co, person)
    hr.ok("POST", "/hr/runs", {"year": Y, "month": M})
    assert hr.post(f"{RUN}/approve", {}).status_code == 409  # bank details are missing: HR must confirm
    hr.ok("POST", f"{RUN}/approve", {"checked": True})
    assert hr.post(f"{RUN}/reopen", {"reason": "Mistake"}).status_code == 403
    co.owner.ok("POST", f"{RUN}/reopen", {"reason": "Mistake"})
    assert co.db.staff.find_one({"staff_id": s["staff_id"]})["loan_balance"] == 5000
    assert co.owner.post(f"{RUN}/reopen", {"reason": "Again"}).status_code == 409
    assert co.db.staff.find_one({"staff_id": s["staff_id"]})["loan_balance"] == 5000
    hr.ok("POST", f"{RUN}/approve", {"checked": True})
    assert co.db.staff.find_one({"staff_id": s["staff_id"]})["loan_balance"] == 3000


def test_problems_block_approval(co):
    co.employee("No Salary", date_of_joining="2020-01-01")
    co.owner.ok("POST", "/hr/runs", {"year": Y, "month": M})
    r = co.owner.post(f"{RUN}/approve", {"checked": True})
    assert r.status_code == 400 and "No Salary" in r.json()["detail"]
    ahead = TODAY.replace(day=1) + timedelta(days=40)
    assert co.owner.post("/hr/runs", {"year": ahead.year, "month": ahead.month}).status_code == 400


def test_people_who_left_and_joined(co):
    old, _ = co.employee("Left Before", basic_salary=10000, date_of_joining="2020-01-01")
    part, _ = co.employee("Left During", basic_salary=len(DAYS) * 100, date_of_joining="2020-01-01")
    co.employee("Joined After", basic_salary=10000, date_of_joining=TODAY.isoformat())
    before = (LAST_MONTH.replace(day=1) - timedelta(days=1)).isoformat()
    co.owner.ok("DELETE", f"/hr/staff/{old['staff_id']}?last_working_day={before}")
    co.owner.ok("DELETE", f"/hr/staff/{part['staff_id']}?last_working_day={DAYS[9]}")
    fill_attendance(co, part)
    slips = co.owner.ok("POST", "/hr/runs", {"year": Y, "month": M})["slips"]
    assert [(s["staff_name"], s["net_pay"]) for s in slips] == [("Left During", 1000)]
    # People with a salary record cannot be deleted
    assert co.owner.delete(f"/hr/staff/{part['staff_id']}/permanent").status_code == 400


def test_six_hundred_employees(co):
    """The old code stopped at 500 people and 5,000 attendance rows."""
    people = [{"staff_id": f"s{i}", "name": f"P{i:03}", "employee_code": f"B{i}", "status": "active", "basic_salary": 10000,
               "date_of_joining": "2020-01-01", "gross_salary": 10000, "account_number": "12345678", "ifsc_code": "HDFC0001234"} for i in range(600)]
    co.db.staff.insert_many(people)
    co.db.attendance.insert_many([{"attendance_id": f"{p['staff_id']}{d}", "staff_id": p["staff_id"], "date": d, "status": "present"} for p in people for d in DAYS])
    run = co.owner.ok("POST", "/hr/runs", {"year": Y, "month": M})["run"]
    assert run["totals"]["employees"] == 600 and run["totals"]["net"] == 6_000_000
    assert len(co.owner.ok("GET", "/hr/staff")) == 600


# ---------- rules ----------

def test_changing_rules(co):
    r = co.rules(weekly_offs=[5, 6], holidays=[{"date": f"{TODAY.year}-08-15", "name": "Independence Day"}], departments=["A", "a ", "B"])
    assert r["weekly_offs"] == [5, 6] and r["departments"] == ["A", "B"]
    rules = co.owner.ok("GET", "/hr/rules")["rules"]
    assert co.owner.put("/hr/rules", {**rules, "weekly_offs": [1, 1, 99]}).status_code == 422
    co.rules(shifts=[*rules["shifts"], {"shift_id": "late", "name": "Late", "start": "12:00", "end": "21:00"}])
    co.employee("Asha", shift_id="late")
    good = co.owner.ok("GET", "/hr/rules")["rules"]
    fields = {k: good[k] for k in ("departments", "designations", "default_shift_id", "weekly_offs", "saturday_off_weeks", "holidays",
                                   "leave_limits", "require_gps", "payroll", "pf", "esi", "pt")}
    assert co.owner.put("/hr/rules", {**fields, "shifts": rules["shifts"]}).status_code == 400  # shift in use


def test_documents_must_be_safe_types(co):
    s, _ = co.employee("Asha")
    path = f"/hr/staff/{s['staff_id']}/upload-document"
    r = co.owner.post(path, files={"file": ("x.html", b"<script>1</script>", "text/html")}, data={"doc_type": "other"})
    assert r.status_code == 400
    r = co.owner.ok("POST", path, files={"file": ("x.pdf", b"%PDF-1.4 <script>", "text/html")}, data={"doc_type": "../../up"})
    opened = co.owner.get(f"/hr/documents/{r['file_id']}")
    assert opened.headers["content-type"] == "application/pdf" and opened.headers["x-content-type-options"] == "nosniff"
    co.owner.ok("DELETE", f"/hr/documents/{r['file_id']}")
    assert co.owner.get(f"/hr/documents/{r['file_id']}").status_code == 404
