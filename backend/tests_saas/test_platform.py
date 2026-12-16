"""
Products, sign-up, plans, payments and the platform admin panel.
"""
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from core.modules import MODULE_KEYS, ROUTE_MODULES, company_has_path, module_for_path
from tests_saas.conftest import PASSWORD, WATCH, Site
from tests_saas.test_isolation import all_routes, fill


def set_plan(company, **fields):
    company.world.pdb.companies.update_one({"company_id": company.record["company_id"]},
                                           {"$set": {f"subscription.{k}": v for k, v in fields.items()}})


def days(n):
    return (datetime.now(timezone.utc) + timedelta(days=n)).isoformat()


# ---------- products ----------

def test_every_endpoint_of_other_products_gives_403(acme):
    """HR-only company, owner's login: every endpoint outside HR and the shared ones."""
    wrong, blocked = [], 0
    for method, path in all_routes():
        if path.startswith("/platform/") or module_for_path(path) is not None:
            continue
        kw = {} if method == "GET" else {"json": {}}
        WATCH.names.clear()
        r = acme.owner.request(method, fill(path), **kw)
        blocked += 1
        # Refused before any of the company's data was read
        if r.status_code != 403 or acme.record["db_name"] in WATCH.names:
            wrong.append((method, path, r.status_code))
    assert not wrong
    assert blocked > 900


def test_company_without_hr_gets_403_from_hr(world):
    company = world.company(["sales_crm"])
    for method, path in all_routes():
        if module_for_path(path) == "hr":
            kw = {} if method == "GET" else {"json": {}}
            assert company.owner.request(method, fill(path), **kw).status_code == 403, path


def test_unlisted_paths_need_every_product():
    assert module_for_path("/api/some/new/endpoint") is None
    assert not company_has_path(frozenset(MODULE_KEYS[:-1]), "/api/some/new/endpoint")
    assert company_has_path(frozenset(MODULE_KEYS), "/api/some/new/endpoint")
    assert module_for_path("/api/hrx") is None and module_for_path("/api/hr/staff") == "hr"
    assert set(ROUTE_MODULES.values()) <= {"core", *MODULE_KEYS}


def test_roles_follow_the_products(acme):
    body = {"email": "pm@acme.example.com", "password": PASSWORD, "confirm_password": PASSWORD, "name": "P"}
    for role in ("project_manager", "site_engineer", "nonsense", "client"):
        assert acme.owner.post("/hr/users/create", {**body, "role": role}).status_code == 400, role
        assert acme.owner.post("/auth/invite-user", {"email": "z@acme.example.com", "role": role}).status_code in (400, 422)


# ---------- sign-up ----------

def test_sign_up_checks(world, acme):
    good = {"company_name": "New Co", "slug": "new-co-1", "owner_name": "Nila", "email": "nila@newco.example.com", "password": PASSWORD}

    def status(**change):
        from tests_saas.conftest import reset_limits
        reset_limits()
        return world.platform.post("/platform/signup", {**good, **change}).status_code

    assert status(slug="ab") == 400 and status(slug="Bad Name") == 400 and status(slug="admin") == 400
    assert status(slug=acme.slug) == 409
    assert status(email="not-an-email") == 400 and status(password="short1") == 400 and status(password="onlyletters") == 400
    assert world.platform.post("/platform/signup/verify", {"token": "wrong"}).status_code == 400
    assert world.pdb.companies.count_documents({"slug": "new-co-1"}) == 0


def test_sign_up_does_not_tell_who_is_a_customer(world, acme):
    body = {"company_name": "Second", "slug": "second-co", "owner_name": "Xavier", "email": acme.record["owner_email"], "password": PASSWORD}
    assert world.platform.ok("POST", "/platform/signup", body) == {"sent": True}
    assert "already have an account" in world.mail_to(acme.record["owner_email"])
    assert world.platform.ok("POST", "/platform/find-company", {"email": "stranger@example.com"}) == {"sent": True}


def test_sign_up_link_used_twice_makes_one_company(world):
    company = world.sign_up("twice-co")
    token = re.search(r"verify\?token=([\w-]+)", next(
        f.read_text(encoding="utf-8") for f in sorted(__import__("tests_saas.conftest").conftest.WORK.glob("mail/*twice-co*"))
        if "verify?token=" in f.read_text(encoding="utf-8"))).group(1)
    again = world.platform.ok("POST", "/platform/signup/verify", {"token": token})
    assert again["company_url"] == "http://twice-co.hr.test"
    assert world.pdb.companies.count_documents({"slug": "twice-co"}) == 1
    assert company.db.users.count_documents({}) == 1
    signup = world.pdb.signups.find_one({"slug": "twice-co"})
    assert "password_hash" not in signup and token not in json.dumps(signup, default=str)


def test_first_setup_page_is_closed(acme):
    body = {"company_name": "Hack", "admin_name": "Hacker", "admin_email": "h@example.com", "admin_password": "Hack-1234"}
    assert acme.site.post("/auth/initial-setup", body).status_code == 403
    acme.db.users.update_one({"role": "super_admin"}, {"$set": {"role": "x"}})
    try:
        assert acme.site.post("/auth/initial-setup", body).status_code == 403
    finally:
        acme.db.users.update_one({"role": "x"}, {"$set": {"role": "super_admin"}})


def test_too_many_wrong_passwords(zeta):
    codes = [zeta.site.post("/auth/login", {"email": "who@example.com", "password": "bad"},
                            headers={"x-forwarded-for": f"1.2.3.{i}", "x-real-ip": f"1.2.3.{i}"}).status_code for i in range(35)]
    assert codes[0] == 401 and codes[-1] == 429


# ---------- trial, view only, locked ----------

def test_trial_then_view_only_then_locked_then_paid(world):
    c = world.company()
    summary = c.owner.ok("GET", "/company/subscription")
    assert (summary["kind"], summary["access"], summary["days_left"]) == ("trial", "full", 30)

    set_plan(c, trial_ends_at=days(-1))
    assert c.owner.get("/hr/staff").status_code == 200
    r = c.owner.post("/hr/staff", {"name": "New"})
    assert r.status_code == 402 and r.json()["code"] == "view_only"
    assert c.owner.ok("GET", "/company/subscription")["access"] == "view_only"

    set_plan(c, trial_ends_at=days(-8))
    assert c.owner.get("/hr/staff").json()["code"] == "locked"
    assert c.site.login(c.record["owner_email"]).get("/auth/me").status_code == 200
    assert c.owner.get("/company/billing").status_code == 200
    assert c.site.ok("GET", "/company/context")["access"] == "locked"

    order = c.owner.ok("POST", "/company/billing/checkout", {"cycle": "monthly"})
    assert c.owner.post("/company/billing/confirm", {"invoice_id": order["invoice_id"], "payload": {"outcome": "failed"}}).status_code == 402
    assert c.owner.get("/hr/staff").status_code == 402
    c.owner.ok("POST", "/company/billing/confirm", {"invoice_id": order["invoice_id"], "payload": {"outcome": "success", "order_id": order["order_id"]}})
    assert c.owner.get("/hr/staff").status_code == 200
    assert c.owner.ok("GET", "/company/subscription")["kind"] == "paid"


def test_price_and_gst(world):
    c = world.company()
    # Up to 25 employees: 999 + 18% = 1178.82
    assert c.owner.ok("GET", "/company/billing")["monthly"]["total_paise"] == 117882
    c.db.staff.insert_many([{"staff_id": f"s{i}", "name": f"P{i}", "status": "active"} for i in range(30)])
    c.db.staff.insert_one({"staff_id": "left", "name": "Left", "status": "terminated"})
    view = c.owner.ok("GET", "/company/billing")
    # 5 more at 40: 1199 + 18% = 1414.82. Yearly: 10 months = 11990 + 18% = 14148.20
    assert view["monthly"]["total_paise"] == 141482 and view["yearly"]["total_paise"] == 1414820
    assert view["monthly"]["employees"] == 30


def test_paying_twice_for_one_invoice_adds_one_month_and_numbers_have_no_gaps(world):
    c = world.company()
    c.owner.ok("POST", "/company/billing/checkout", {"cycle": "monthly"})  # never paid: gets no number
    order = c.owner.ok("POST", "/company/billing/checkout", {"cycle": "yearly"})
    pay = {"invoice_id": order["invoice_id"], "payload": {"outcome": "success", "order_id": order["order_id"]}}
    first = c.owner.ok("POST", "/company/billing/confirm", pay)
    second = c.owner.ok("POST", "/company/billing/confirm", pay)
    assert first["subscription"]["ends_at"] == second["subscription"]["ends_at"]
    # 30 trial days are kept, then 12 months
    ends = datetime.fromisoformat(first["subscription"]["ends_at"])
    assert 390 <= (ends - datetime.now(timezone.utc)).days <= 397
    assert first["invoice"]["number"].startswith("TEST/") and second["invoice"]["number"] == first["invoice"]["number"]
    numbers = sorted(int(i["number"].split("/")[-1]) for i in world.pdb.invoices.find({"status": "paid"}))
    assert numbers == list(range(1, len(numbers) + 1))


def test_only_the_owner_sees_billing(world):
    c = world.company()
    _, hr = c.employee("Hema", role="hr")
    _, emp = c.employee("Ezhil", role="employee")
    for person in (hr, emp):
        assert person.get("/company/billing").status_code == 403
        assert person.post("/company/billing/checkout", {"cycle": "monthly"}).status_code == 403
        assert person.put("/company/profile", {"name": "Hacked"}).status_code == 403
        assert person.ok("GET", "/company/subscription") == {"access": "full"}


def test_payment_settings_are_safe(monkeypatch):
    from core import billing
    monkeypatch.setattr(billing, "IS_PRODUCTION", True)
    assert billing.get_provider() is None  # the fake payment never works on a real server
    monkeypatch.setenv("PAYMENT_PROVIDER", "razorpay")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "s")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_123")
    assert billing.get_provider() is None  # live keys need ALLOW_LIVE_PAYMENTS too
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_123")
    provider = billing.get_provider()
    good = hmac.new(b"s", b"order_1|pay_1", hashlib.sha256).hexdigest()
    invoice = {"provider_order_id": "order_1"}
    assert provider.verify(invoice, {"razorpay_payment_id": "pay_1", "razorpay_signature": good}) == "pay_1"
    assert provider.verify(invoice, {"razorpay_payment_id": "pay_2", "razorpay_signature": good}) is None
    assert provider.verify(invoice, {}) is None


def test_razorpay_message_needs_a_correct_signature(world, monkeypatch):
    c = world.company()
    order = c.owner.ok("POST", "/company/billing/checkout", {"cycle": "monthly"})
    world.pdb.invoices.update_one({"invoice_id": order["invoice_id"]}, {"$set": {"provider": "razorpay", "provider_order_id": "order_w"}})
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_w", "order_id": "order_w", "amount": order["total_paise"]}}}}).encode()

    def send(secret):
        signature = hmac.new(secret, body, hashlib.sha256).hexdigest()
        return world.platform.request("POST", "/platform/webhooks/razorpay", content=body, headers={"x-razorpay-signature": signature}).status_code

    assert send(b"") == 400  # no secret set on the server: always refused
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "hook")
    assert send(b"guess") == 400
    assert world.pdb.invoices.find_one({"invoice_id": order["invoice_id"]})["status"] == "pending"
    assert send(b"hook") == 200 and send(b"hook") == 200
    assert world.pdb.invoices.find_one({"invoice_id": order["invoice_id"]})["status"] == "paid"
    assert len(world.pdb.companies.find_one({"company_id": c.record["company_id"]})["applied_invoices"]) == 1


# ---------- company name and logo ----------

def test_company_name_is_used_everywhere(world):
    c = world.company()
    c.owner.ok("PUT", "/company/profile", {"name": "Sunrise & Sons", "address": "12 Main Road", "gst_number": "33abcde1234f1z5"})
    assert c.site.ok("GET", "/branding")["app_name"] == "Sunrise & Sons"
    assert c.site.ok("GET", "/company/context")["name"] == "Sunrise & Sons"
    assert c.owner.ok("GET", "/hr/settings")["company_name"] == "Sunrise & Sons"
    assert c.owner.put("/company/profile", {"name": "X Y", "gst_number": "short"}).status_code == 400


# ---------- platform admin ----------

def test_admin_panel_is_closed_to_everyone_else(world, acme):
    for site in (world.platform, Site(world.client, "hr.test", acme.owner.token)):
        for method, path in all_routes():
            if path.startswith("/platform/admin/") and not path.endswith(("/login", "/logout")):
                kw = {} if method == "GET" else {"json": {}}
                assert site.request(method, fill(path), **kw).status_code == 401, path
    # Company addresses do not have the panel, and the platform address has no company API
    assert acme.owner.get("/platform/admin/companies").status_code == 404
    assert world.admin().get("/hr/staff").status_code == 404
    assert world.platform.post("/platform/admin/login", {"email": "admin@platform.test", "password": "wrong"}).status_code == 401


def test_admin_suspends_and_brings_back(world):
    c = world.company()
    path = f"/platform/admin/companies/{c.record['company_id']}/status"
    world.admin().ok("PUT", path, {"status": "suspended", "reason": "Test"})
    r = c.owner.get("/hr/staff")
    assert r.status_code == 403 and r.json()["code"] == "suspended"
    assert c.owner.get("/company/billing").status_code == 403
    assert c.site.post("/auth/login", {"email": c.record["owner_email"], "password": PASSWORD}).status_code == 403
    assert c.site.ok("GET", "/company/context")["access"] == "suspended"
    world.admin().ok("PUT", path, {"status": "active"})
    assert c.owner.get("/hr/staff").status_code == 200


def test_admin_changes_products_at_once(world):
    c = world.company()
    path = f"/platform/admin/companies/{c.record['company_id']}/modules"
    world.admin().ok("PUT", path, {"modules": []})
    assert c.owner.get("/hr/staff").status_code == 403
    world.admin().ok("PUT", path, {"modules": ["hr"]})
    assert c.owner.get("/hr/staff").status_code == 200
    assert world.admin().put(path, {"modules": ["everything"]}).status_code == 400


def test_admin_gives_more_days(world):
    c = world.company()
    set_plan(c, trial_ends_at=days(-20))
    assert c.owner.get("/hr/staff").status_code == 402
    world.admin().ok("POST", f"/platform/admin/companies/{c.record['company_id']}/extend", {"days": 10, "note": "Asked by phone"})
    assert c.owner.ok("GET", "/company/subscription")["days_left"] == 10


def test_admin_never_sees_staff_data(world):
    c = world.company()
    c.employee("Private Person", basic_salary=98765, aadhar_number="987654321098")
    text = world.admin().get("/platform/admin/companies").text + world.admin().get(f"/platform/admin/companies/{c.record['company_id']}").text
    assert '"active_employees":1' in text.replace(" ", "")
    for private in ("Private Person", "98765", "987654321098", "password", "db_name"):
        assert private not in text


def test_admin_prices_and_limits(world):
    admin = world.admin()
    plan = {"base_price": 999, "included_employees": 25, "extra_employee_price": 40, "yearly_pay_months": 10, "active": True}
    admin.ok("PUT", "/platform/admin/plans/hr", {**plan, "base_price": 1499})
    assert next(p for p in world.platform.ok("GET", "/platform/plans")["products"] if p["key"] == "hr")["plan"]["base_price"] == 1499
    admin.ok("PUT", "/platform/admin/plans/hr", plan)
    values = admin.ok("GET", "/platform/admin/statutory")["values"]
    assert admin.put("/platform/admin/statutory", {**values, "esi": {"ceiling": "x"}}).status_code == 400
    admin.ok("PUT", "/platform/admin/statutory", {**values, "esi": {**values["esi"], "ceiling": 25000}})
    c = world.company()
    assert c.owner.ok("GET", "/hr/rules")["statutory"]["esi"]["ceiling"] == 25000
    admin.ok("PUT", "/platform/admin/statutory", values)


@pytest.mark.parametrize("path", ["/api/docs", "/docs", "/openapi.json", "/redoc"])
def test_api_list_is_not_public(world, path):
    assert world.client.get(f"http://hr.test{path}", headers={"host": "hr.test"}).status_code == 404
