"""
The old ERP's lead workflow: lead -> Pre-Sales -> Sales -> estimate -> Deal Close -> Accountant.

    cd backend
    venv/Scripts/python -m pytest tests_leads -q

Needs a MongoDB on this computer (TEST_MONGO_URL, default port 27018). It only uses a new
database that it creates and deletes itself.
"""
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
MONGO = os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27018")
if not re.match(r"^mongodb://(127\.0\.0\.1|localhost)(:\d+)?/?$", MONGO):
    raise SystemExit("These tests only run on a MongoDB on this computer")
DB = f"leads_test_{uuid.uuid4().hex[:8]}"
os.environ.update({"MONGO_URL": MONGO, "DB_NAME": DB, "SECRET_KEY": "test-only-key-" + "x" * 40, "JWT_SECRET": "",
                   "APP_ENV": "development", "RESEND_API_KEY": "", "DEMO_MODE": "false"})

import pymongo  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

ROLES = ("super_admin", "pre_sales", "sales", "planning", "general_manager", "accountant", "sr_site_engineer")
TODAY = datetime.now(timezone.utc).date()


class Erp:
    def __init__(self, client, db):
        self.client, self.db = client, db
        now = datetime.now(timezone.utc)
        for role in ROLES:
            db.users.insert_one({"user_id": f"u_{role}", "email": f"{role}@example.com", "name": role, "role": role,
                                 "is_active": True, "created_at": now})
            db.user_sessions.insert_one({"session_token": f"token-of-{role}", "user_id": f"u_{role}",
                                         "expires_at": (now + timedelta(hours=1)).isoformat()})

    def call(self, role, method, path, json=None):
        headers = {"Authorization": f"Bearer token-of-{role}"} if role else {}
        return self.client.request(method, f"/api{path}", json=json, headers=headers)

    def ok(self, role, method, path, json=None):
        r = self.call(role, method, path, json)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:500]}"
        return r.json()

    def refused(self, role, method, path, json=None):
        r = self.call(role, method, path, json)
        assert r.status_code == 400, f"{method} {path}: {r.status_code} {r.text[:500]}"
        return r.json()["detail"]

    # ---- short ways to bring a lead to a stage
    def lead(self, stage_type="sales"):
        return self.ok("super_admin", "POST", "/crm/leads", {"name": "Ravi", "phone": "9000000001", "city": "Chennai",
                                                             "stage_type": stage_type})["lead_id"]

    def get(self, lead):
        return self.db.leads.find_one({"lead_id": lead})

    def stage(self, lead):
        return self.get(lead)["current_stage_id"]

    def re_requested(self):
        lead = self.lead()
        re_id = self.ok("sales", "PATCH", f"/crm/leads/{lead}/stage",
                        {"stage_id": "stg_re_requested", "rough_requirement": "2 floors"})["re_project_id"]
        return lead, re_id

    def gm_approved(self):
        lead, re_id = self.re_requested()
        self.ok("planning", "POST", f"/crm/re-projects/{re_id}/start-work")
        self.ok("planning", "POST", f"/crm/re-projects/{re_id}/submit-for-approval")
        self.ok("general_manager", "PATCH", f"/crm/re-projects/{re_id}/approve", {"approved": True})
        assert self.stage(lead) == "stg_re_from_planning"
        return lead, re_id

    @staticmethod
    def money(*amounts, date=None):
        return {"project_name": "Ravi house", "client_name": "Ravi", "location": "Chennai", "accountant_confirmed": True,
                "advance_amount": sum(amounts),
                "payment_entries": [{"amount": a, "payment_mode": "savings_account", "reference": "T1",
                                     "payment_date": date or TODAY.isoformat()} for a in amounts]}

    def deal(self, with_re, *amounts):
        """A closed deal that waits for the Accountant."""
        if with_re:
            lead, re_id = self.gm_approved()
            self.ok("sales", "POST", f"/cre/convert-re-project/{re_id}", self.money(*amounts))
        else:
            lead = self.lead()
            self.ok("sales", "POST", f"/cre/convert-deal/{lead}", self.money(*amounts))
        assert self.stage(lead) == "stg_accountant_approval"
        return lead

    def income(self, lead):
        project = self.get(lead)["project_id"]
        return list(self.db.income.find({"project_id": project}).sort("created_at", 1))


@pytest.fixture(scope="module")
def erp():
    from core import database
    from routes import auth, crm, financial, home_packages, operations, quote_links
    app = FastAPI()
    for module in (auth, financial, operations, crm, quote_links, home_packages):
        app.include_router(module.router, prefix="/api")
    database.client._io_loop = None  # made outside the test client's loop
    mongo = pymongo.MongoClient(MONGO)
    try:
        with TestClient(app) as client:
            yield Erp(client, mongo[DB])
    finally:
        mongo.drop_database(DB)


# ---------- 1: Regenerate RE
def test_regenerate_re_keeps_the_lead_in_a_column(erp):
    lead, _ = erp.gm_approved()
    erp.ok("sales", "POST", f"/leads/{lead}/regenerate-re", {"remarks": "Add a floor"})
    columns = {s["stage_id"] for s in erp.ok("sales", "GET", "/crm/stages?stage_type=sales")}
    assert erp.stage(lead) == "stg_re_requested" and "stg_re_requested" in columns


def test_leads_hidden_before_the_fix_come_back(erp):
    lead = erp.lead()
    erp.db.leads.update_one({"lead_id": lead}, {"$set": {"current_stage_id": "stg_re_request"}})
    erp.ok("sales", "GET", "/crm/sales/dashboard")
    assert erp.stage(lead) == "stg_re_requested"


# ---------- 2: package link bookings
def visit():
    day = TODAY + timedelta(days=2)
    day += timedelta(days=1 if day.weekday() == 6 else 0)
    return {"appointment_date": day.isoformat(), "appointment_time": "11:00", "name": "Ravi", "phone": "9000000001"}


def test_booking_from_a_package_link_reaches_sales(erp):
    lead = erp.lead("pre_sales")
    link = erp.ok("pre_sales", "POST", f"/leads/{lead}/generate-package-link")
    erp.ok(None, "POST", f"/public/package/{link['token']}/book-office-visit", visit())
    sales = list(erp.db.leads.find({"transferred_from_lead_id": lead}))
    assert len(sales) == 1
    assert (sales[0]["stage_type"], sales[0]["current_stage_id"], sales[0]["assigned_to"]) == ("sales", "stg_new_appt", "u_sales")
    assert sales[0]["appointment"]["appointment_time"] == "11:00"
    assert erp.get(lead)["transferred_to_lead_id"] == sales[0]["lead_id"]
    assert erp.db.notifications.count_documents({"reference_id": sales[0]["lead_id"], "user_id": "u_sales"}) == 1
    # Booking again makes no second copy
    assert erp.ok(None, "POST", f"/public/package/{link['token']}/book-office-visit", visit())["already_booked"]
    assert erp.db.leads.count_documents({"transferred_from_lead_id": lead}) == 1


def test_booking_again_updates_the_sales_lead_that_exists(erp):
    lead = erp.lead("pre_sales")
    moved = erp.ok("pre_sales", "PATCH", f"/crm/leads/{lead}/stage", {
        "stage_id": "stg_appointment", "appointment_date": TODAY.isoformat(), "appointment_time": "10:00", "appointment_type": "online"})
    assert moved["transferred_to_sales"] and moved["assigned_to"] == "sales"
    link = erp.ok("pre_sales", "POST", f"/leads/{lead}/generate-package-link")
    erp.ok(None, "POST", f"/public/package/{link['token']}/book-office-visit", visit())
    assert erp.db.leads.count_documents({"transferred_from_lead_id": lead}) == 1
    assert erp.get(moved["new_lead_id"])["appointment"]["appointment_time"] == "11:00"


def test_booking_from_the_general_link_reaches_sales(erp):
    link = erp.ok("pre_sales", "GET", "/home-packages/generic-link")
    lead = erp.ok(None, "POST", f"/public/package/{link['token']}/book-office-visit", visit())["lead_id"]
    assert erp.db.leads.count_documents({"transferred_from_lead_id": lead, "stage_type": "sales"}) == 1


# ---------- 3: finished site visit
@pytest.mark.parametrize("state, expected", [
    ("none", "stg_re_requested"), ("requested", "stg_re_requested"), ("approved", "stg_re_from_planning"),
    ("link sent", "stg_re_to_client"), ("lost", "stg_lost")])
def test_finished_visit_keeps_the_estimates_progress(erp, state, expected):
    if state in ("approved", "link sent"):
        lead, _ = erp.gm_approved()
        if state == "link sent":
            erp.ok("sales", "POST", f"/leads/{lead}/generate-quote-link", {})
    else:
        lead = erp.re_requested()[0] if state == "requested" else erp.lead()
    erp.ok("sales", "POST", f"/crm/leads/{lead}/assign-site-visit", {"visit_type": "client_land", "sr_engineer_id": "u_sr_site_engineer"})
    if state == "lost":
        erp.ok("sales", "PATCH", f"/crm/leads/{lead}/stage", {"stage_id": "stg_lost", "lost_reason": "Too far"})
    erp.ok("sr_site_engineer", "POST", f"/crm/leads/{lead}/complete-site-visit")
    assert erp.stage(lead) == expected
    assert erp.get(lead)["site_visit_data"]["visit_status"] == "completed"


# ---------- client approval -> Client Land Visit -> Our Projects Visit -> Deal Close
def book(erp, lead, visit_type):
    erp.db.projects.update_one({"project_id": "p_show"}, {"$set": {"project_name": "Show house", "location": "Chennai"}}, upsert=True)
    erp.ok("sales", "POST", f"/crm/leads/{lead}/assign-site-visit",
           {"visit_type": visit_type, "sr_engineer_id": "u_sr_site_engineer", "project_id": "p_show"})


def finish(erp, lead):
    erp.ok("sr_site_engineer", "POST", f"/crm/leads/{lead}/complete-site-visit")
    return erp.stage(lead)


@pytest.mark.parametrize("button", ["lead", "estimate"])
def test_approved_lead_goes_through_both_visits(erp, button):
    lead, re_id = erp.gm_approved()
    erp.ok("sales", "POST", f"/crm/re-projects/{re_id}/send-to-client")
    path = f"/crm/leads/{lead}/re-client-approve" if button == "lead" else f"/crm/re-projects/{re_id}/client-approve"
    assert erp.ok("sales", "POST", path)["stage"] == erp.stage(lead) == "stg_sv_client_land"
    book(erp, lead, "client_land")
    assert finish(erp, lead) == "stg_sv_our_projects"
    assert finish(erp, lead) == "stg_sv_our_projects"  # clicked twice
    book(erp, lead, "ongoing_project")
    assert finish(erp, lead) == "stg_payment_collect"
    assert "already at Deal Close" in erp.refused("sales", "POST", f"/crm/leads/{lead}/re-client-approve")
    erp.ok("sales", "POST", f"/cre/convert-re-project/{re_id}", erp.money(50000))
    assert erp.stage(lead) == "stg_accountant_approval"


@pytest.mark.parametrize("before, after_approval", [
    (["client_land"], "stg_sv_our_projects"), (["ongoing_project"], "stg_sv_client_land"),
    (["client_land", "ongoing_project"], "stg_payment_collect")])
def test_visits_done_before_the_approval_are_not_asked_again(erp, before, after_approval):
    lead, _ = erp.gm_approved()
    for visit_type in before:
        book(erp, lead, visit_type)
        assert finish(erp, lead) == "stg_re_from_planning"
    assert erp.ok("sales", "POST", f"/crm/leads/{lead}/re-client-approve")["stage"] == after_approval
    if before == ["ongoing_project"]:
        book(erp, lead, "client_land")
        assert finish(erp, lead) == "stg_payment_collect"


def test_land_visit_can_be_left_out(erp):
    lead, _ = erp.gm_approved()
    erp.ok("sales", "POST", f"/crm/leads/{lead}/re-client-approve")
    book(erp, lead, "ongoing_project")
    assert finish(erp, lead) == "stg_payment_collect"


def test_due_follow_up_does_not_undo_the_approval(erp):
    lead, _ = erp.gm_approved()
    erp.ok("sales", "POST", f"/crm/leads/{lead}/follow-ups", {"scheduled_date": TODAY.isoformat()})
    erp.ok("sales", "POST", f"/crm/leads/{lead}/re-client-approve")
    from routes import crm
    crm._DASHBOARD_SCAN_CACHE.clear()
    erp.ok("super_admin", "GET", "/crm/sales/leads")
    assert erp.stage(lead) == "stg_sv_client_land"


# ---------- 4: due follow-ups
@pytest.mark.parametrize("stage, expected", [
    ("stg_rnr", "stg_follow_up"), ("stg_pre_lost", "stg_pre_lost"), ("stg_appointment", "stg_appointment"),
    ("stg_office_visit", "stg_office_visit")])
def test_due_follow_up_leaves_finished_leads_alone(erp, stage, expected):
    lead = erp.lead("pre_sales")
    erp.ok("pre_sales", "POST", f"/crm/leads/{lead}/follow-ups", {"scheduled_date": TODAY.isoformat()})
    erp.db.leads.update_one({"lead_id": lead}, {"$set": {"current_stage_id": stage, "last_rnr_at": datetime.now(timezone.utc).isoformat()}})
    erp.ok("super_admin", "GET", "/crm/pre-sales/leads")
    assert erp.stage(lead) == expected


# ---------- 5 and 7: Deal Close needs the GM's approval, and says why not
def test_deal_close_waits_for_the_gm(erp):
    lead, re_id = erp.re_requested()

    def blocked(words):
        assert words in erp.refused("sales", "POST", f"/cre/convert-re-project/{re_id}", erp.money(50000))
        assert words in erp.refused("sales", "POST", f"/cre/convert-deal/{lead}", erp.money(50000))
        assert words in erp.refused("sales", "POST", f"/crm/leads/{lead}/collect-advance", {"advance_amount": 1, "payment_mode": "cash"})
        assert words in erp.ok("sales", "GET", f"/crm/re-projects/{re_id}")["deal_block_reason"]

    blocked("has not started")
    assert "has not started" in erp.refused("sales", "POST", f"/crm/leads/{lead}/re-client-approve")
    erp.ok("planning", "POST", f"/crm/re-projects/{re_id}/start-work")
    blocked("still preparing")
    erp.ok("planning", "POST", f"/crm/re-projects/{re_id}/submit-for-approval")
    blocked("waiting for GM approval")
    erp.ok("general_manager", "PATCH", f"/crm/re-projects/{re_id}/approve", {"approved": False, "rejection_reason": "High"})
    blocked("GM rejected")
    erp.ok("planning", "POST", f"/crm/re-projects/{re_id}/submit-for-approval")
    erp.ok("general_manager", "PATCH", f"/crm/re-projects/{re_id}/approve", {"approved": True})
    assert erp.ok("sales", "GET", f"/crm/re-projects/{re_id}")["deal_block_reason"] is None
    erp.ok("sales", "POST", f"/crm/re-projects/{re_id}/send-to-client")
    blocked("answer to this Rough Estimate is not recorded")
    erp.ok("sales", "POST", f"/crm/leads/{lead}/re-client-approve")
    assert erp.stage(lead) == "stg_sv_client_land"
    assert erp.db.projects.count_documents({"lead_id": lead}) == 0
    erp.ok("sales", "POST", f"/cre/convert-re-project/{re_id}", erp.money(50000))
    assert "already created" in erp.refused("sales", "POST", f"/cre/convert-re-project/{re_id}", erp.money(50000))


# ---------- 6: wrong years
@pytest.mark.parametrize("date", ["0026-12-21", f"{TODAY.year + 2}-01-01", "tomorrow"])
def test_wrong_payment_dates_are_refused(erp, date):
    lead = erp.lead()
    assert "date" in erp.refused("sales", "POST", f"/cre/convert-deal/{lead}", erp.money(50000, date=date)).lower()
    assert erp.db.projects.count_documents({"lead_id": lead}) == 0
    body = erp.money(50000)
    body["payment_entries"][0]["cheque_details"] = [{"cheque_number": "1", "amount": 50000, "cheque_date": date}]
    assert "Cheque date" in erp.refused("sales", "POST", f"/cre/convert-deal/{lead}", body)


# ---------- 8: Verify on the Sales board
@pytest.mark.parametrize("with_re", [True, False])
def test_verify_on_the_sales_board_puts_the_money_in_the_cashbook(erp, with_re):
    lead = erp.deal(with_re, 30000, 20000)
    erp.ok("accountant", "POST", f"/crm/leads/{lead}/accountant-verify")
    assert [i["status"] for i in erp.income(lead)] == ["approved", "approved"]
    assert erp.stage(lead) == "stg_project_onboarded"
    assert erp.get(lead)["onboarding_status"] == "accountant_verified"
    project = erp.db.projects.find_one({"lead_id": lead})
    assert (project["status"], project["planning_status"]) == ("in_planning", "new")


def test_verify_on_the_sales_board_leaves_other_deals_alone(erp):
    first, other = erp.deal(False, 30000), erp.deal(False, 40000)
    erp.ok("accountant", "POST", f"/crm/leads/{first}/accountant-verify")
    assert [i["status"] for i in erp.income(other)] == ["pending_approval"]


# ---------- 9: Reject on the Sales board, then enter the advance again
@pytest.mark.parametrize("with_re", [True, False])
@pytest.mark.parametrize("mode", ["savings_account", "cheque"])
def test_rejected_advance_is_never_counted_twice(erp, with_re, mode):
    lead = erp.deal(with_re, 30000, 20000)
    erp.ok("accountant", "POST", f"/crm/leads/{lead}/accountant-reject", {"reason": "Not in the bank"})
    assert erp.stage(lead) == "stg_payment_collect"
    assert {i["status"] for i in erp.income(lead)} == {"rejected"}
    entry = {"amount": 50000, "payment_mode": mode, "payment_date": "0026-12-21"}
    if mode == "cheque":
        entry["cheque_details"] = [{"cheque_number": "7", "bank_name": "HDFC", "amount": "50000", "cheque_date": TODAY.isoformat()}]
    body = {"advance_amount": 50000, "payment_entries": [entry]}
    assert "wrong year" in erp.refused("sales", "POST", f"/crm/leads/{lead}/resubmit-advance", body)
    entry["payment_date"] = TODAY.isoformat()
    erp.ok("sales", "POST", f"/crm/leads/{lead}/resubmit-advance", body)
    erp.ok("accountant", "POST", f"/crm/leads/{lead}/accountant-verify")
    assert sum(i["amount"] for i in erp.income(lead) if i["status"] == "approved") == 50000


# ---------- 10: Reject in Approvals
@pytest.mark.parametrize("old_record", [False, True])
@pytest.mark.parametrize("with_re", [True, False])
def test_reject_in_approvals_sends_the_lead_back(erp, with_re, old_record):
    lead = erp.deal(with_re, 50000)
    income = erp.income(lead)[0]["income_id"]
    if old_record:
        erp.db.income.update_one({"income_id": income}, {"$unset": {"lead_id": ""}})
    assert erp.ok("accountant", "POST", f"/approvals/income/{income}/reject?reason=Wrong")["lead_bounced"]
    assert erp.stage(lead) == "stg_payment_collect"
    assert erp.get(lead)["onboarding_status"] == "accountant_rejected"


# ---------- 11: Add Lead and the tutorial on the Sales page
def test_sales_adds_a_lead_of_their_own(erp):
    lead = erp.ok("sales", "POST", "/crm/leads", {"name": "Meena", "phone": "9000000002", "sqft": 1200, "stage_type": "sales"})["lead_id"]
    saved = erp.get(lead)
    assert (saved["stage_type"], saved["current_stage_id"], saved["assigned_to"]) == ("sales", "stg_new_appt", "u_sales")
    assert lead in [x["lead_id"] for x in erp.ok("sales", "GET", "/crm/sales/leads")]


def test_tutorial_is_remembered_for_each_login(erp):
    assert "tours" not in erp.ok("sales", "GET", "/auth/profile")
    erp.ok("sales", "PUT", "/auth/tours/sales_crm", {"status": "skipped"})
    assert erp.ok("sales", "GET", "/auth/profile")["tours"]["sales_crm"]["status"] == "skipped"
    assert "tours" not in erp.ok("pre_sales", "GET", "/auth/profile")
    assert erp.call("sales", "PUT", "/auth/tours/role", {"status": "done"}).status_code == 404
    assert erp.call("sales", "PUT", "/auth/tours/sales_crm", {"status": "later"}).status_code == 422
    assert erp.call(None, "PUT", "/auth/tours/sales_crm", {"status": "done"}).status_code == 401


@pytest.mark.parametrize("how", ["demo", "password"])
def test_demo_account_sees_the_tutorial_at_every_sign_in(erp, monkeypatch, how):
    from routes import auth, demo_gate

    async def gate_open(request):
        return None

    monkeypatch.setattr(auth, "DEMO_MODE", True)
    monkeypatch.setattr(demo_gate, "require_gate_session", gate_open)
    seen = {"tours": {"sales_crm": {"status": "done"}}, "password_hash": auth.pwd_context.hash("Test-pass-123")}
    for name, email in (("demo", "sales@constructionos.com"), ("real", "real.sales@example.com")):
        erp.db.users.replace_one({"user_id": f"u_{name}_sales"}, {
            "user_id": f"u_{name}_sales", "email": email, "name": name, "role": "sales", "is_active": True,
            "created_at": datetime.now(timezone.utc), **seen}, upsert=True)
    if how == "demo":
        assert "tours" not in erp.ok(None, "POST", "/auth/demo-login", {"email": "sales@constructionos.com"})
    else:
        erp.ok(None, "POST", "/auth/login", {"email": "sales@constructionos.com", "password": "Test-pass-123"})
    assert "tours" not in erp.db.users.find_one({"user_id": "u_demo_sales"})
    erp.ok(None, "POST", "/auth/login", {"email": "real.sales@example.com", "password": "Test-pass-123"})
    assert erp.db.users.find_one({"user_id": "u_real_sales"})["tours"]["sales_crm"]["status"] == "done"
