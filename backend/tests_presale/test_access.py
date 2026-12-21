"""Roles, tenant isolation, separation from the ERP and its Super Admin, and sign-in safety."""
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests_presale.conftest import ERP_DB, GOOD, NEED, PASSWORD, ROLES, Person, lead_body

X = "does_not_exist"
SOON = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

# method, path, body, and the roles that may do it. With an id that does not exist, an
# allowed role gets 404 (or works); every other role must get 403.
EDIT = {"presales_executive", "presales_manager", "sales_executive", "sales_manager"}
CLOSE = {"presales_manager", "sales_executive", "sales_manager"}
ACTIONS = [
    ("POST", "/leads", {}, {"presales_executive", "presales_manager", "sales_manager"}),
    ("GET", "/leads/export", None, {"presales_manager", "sales_manager"}),
    ("PUT", f"/leads/{X}", lead_body(), EDIT),
    ("POST", f"/leads/{X}/assign", {}, {"presales_manager", "sales_manager"}),
    ("POST", f"/leads/{X}/archive", {"archived": True}, {"presales_manager"}),
    ("POST", f"/leads/{X}/qualification", {"answers": GOOD, "decision": "qualified"}, EDIT),
    ("PUT", f"/leads/{X}/requirements", NEED, EDIT | {"estimation_engineer"}),
    ("POST", f"/leads/{X}/stage", {"stage": "rnr"}, EDIT),
    ("POST", f"/leads/{X}/to-sale", {}, EDIT),
    ("POST", f"/leads/{X}/close-deal", {"amount": 100}, CLOSE),
    ("POST", f"/leads/{X}/to-accountant", None, CLOSE),
    ("POST", f"/leads/{X}/accountant", {"approve": True}, {"accountant"}),
    ("POST", f"/leads/{X}/visits", {"scheduled_at": SOON, "assigned_to": X}, EDIT),
    ("PUT", f"/visits/{X}/report", {"visited_at": "2026-01-01T10:00:00Z", "findings": "All good"}, {"presales_executive", "presales_manager", "estimation_engineer"}),
    ("GET", "/estimates", None, {"presales_executive", "presales_manager", "estimation_engineer", "sales_manager"}),
    ("POST", f"/leads/{X}/estimates", {"mode": "smart"}, {"estimation_engineer"}),
    ("POST", f"/estimates/{X}/decision", {"approve": True}, {"presales_manager"}),
    ("GET", f"/estimates/{X}/pdf?kind=cost", None, {"presales_manager", "estimation_engineer", "sales_manager"}),
    ("GET", "/rates", None, {"presales_manager", "estimation_engineer"}),
    ("PUT", f"/rates/{X}", {"code": "A1", "category": "Work", "description": "Wall", "unit": "cum"}, {"estimation_engineer"}),
    ("GET", "/proposals", None, {"presales_executive", "presales_manager", "estimation_engineer", "sales_manager"}),
    ("POST", f"/leads/{X}/proposals", {}, {"presales_executive", "presales_manager", "sales_manager"}),
    ("POST", f"/proposals/{X}/decision", {"approve": True}, {"presales_manager", "sales_manager"}),
    ("GET", "/quotations", None, {"presales_executive", "presales_manager", "sales_manager"}),
    ("POST", f"/leads/{X}/quotations", {}, {"presales_manager", "sales_manager"}),
    ("POST", f"/quotations/{X}/decision", {"approve": True}, {"sales_manager"}),
    ("POST", f"/leads/{X}/followups", {"kind": "call", "due_at": SOON}, EDIT),
    ("POST", f"/leads/{X}/lost", {"reason": "No budget"}, EDIT),
    ("POST", f"/leads/{X}/reopen", {"reason": "Mistake"}, {"sales_manager"}),
    ("GET", "/reports", None, {"presales_manager", "sales_manager", "accountant"}),
    ("GET", "/settings", None, set()),
    ("GET", "/users", None, set()),
    ("POST", "/users", {"name": "Ann", "email": "bad", "role": "sales_manager"}, set()),
    ("PUT", "/permissions", {"allowed": {}}, set()),
    ("POST", "/roles", {"name": "Helper", "allowed": ["everything"]}, set()),
    ("GET", "/audit", None, {"presales_manager"}),
]


@pytest.mark.parametrize("method,path,body,allowed", ACTIONS, ids=[f"{a[0]} {a[1]}" for a in ACTIONS])
def test_each_role_can_do_only_its_work(acme, method, path, body, allowed):
    for role, person in acme.people().items():
        r = person.call(method, path, body)
        if role == "business_owner" or role in allowed:
            assert r.status_code in (200, 400, 404, 422), f"{role}: {r.status_code} {r.text[:200]}"
        else:
            assert r.status_code == 403, f"{role} must be refused, got {r.status_code} {r.text[:200]}"


def test_every_address_needs_a_login(world):
    """Walks over the real list of routes, so a new one cannot be forgotten."""
    from server import app
    public = {"/context", "/signup", "/plans", "/company/{slug}", "/auth/login", "/auth/logout", "/auth/forgot", "/auth/reset"}
    seen = 0
    for route in app.routes:
        if not getattr(route, "path", "").startswith("/api/pre-sale"):
            continue
        path = route.path[len("/api/pre-sale"):]
        if path in public:
            continue
        for method in route.methods - {"HEAD"}:
            r = world.nobody.call(method, re.sub(r"{\w+}", X, path), {} if method != "GET" else None)
            assert r.status_code == 401, f"{method} {path}: {r.status_code}"
            seen += 1
    assert seen > 70


def test_people_see_only_their_own_leads(acme, flow):
    other = acme.add("presales_executive", "Other Executive")
    lead = flow.lead()
    followup = acme.executive.ok("POST", f"/leads/{lead}/followups", {"kind": "call", "due_at": SOON})["followup_id"]
    other.refused(404, "GET", f"/leads/{lead}")
    other.refused(404, "GET", f"/leads/{lead}/timeline")
    other.refused(404, "PUT", f"/leads/{lead}", lead_body())
    other.refused(404, "PATCH", f"/followups/{followup}", {"cancel": True})
    assert other.ok("GET", "/leads")["total"] == 0 and other.ok("GET", "/followups")["total"] == 0
    other.refused(403, "POST", "/leads", lead_body(owner_id=acme.executive.id))
    # A manager gives the lead away: the first person cannot open it any more
    acme.manager.ok("POST", f"/leads/{lead}/assign", {"owner_id": other.id})
    assert other.ok("GET", f"/leads/{lead}")["owner_name"] == "Other Executive"
    acme.executive.refused(404, "GET", f"/leads/{lead}")


def test_visit_access_ends_when_the_visit_is_cancelled(acme, flow):
    lead = flow.lead()
    acme.executive.ok("POST", f"/leads/{lead}/qualification", {"answers": GOOD, "decision": "qualified"})
    visit = acme.executive.ok("POST", f"/leads/{lead}/visits", {"scheduled_at": SOON, "assigned_to": acme.engineer.id})["visit_id"]
    acme.engineer.ok("GET", f"/leads/{lead}")
    acme.executive.ok("POST", f"/visits/{visit}/cancel", {"reason": "Customer is away"})
    acme.engineer.refused(404, "GET", f"/leads/{lead}")


COST_WORDS = ("material_rate", "labour_rate", "equipment_rate", "wastage_pct", "cost_amount", "cost_total", "profit", "margin_pct",
              "overhead", "contingency", "cost_per_sqft", "warnings", "rate_override")


def test_cost_and_profit_stay_hidden(acme, flow):
    lead, est = flow.estimated()
    one, many = acme.executive.call("GET", f"/estimates/{est}"), acme.executive.call("GET", f"/estimates?lead_id={lead}")
    assert one.status_code == many.status_code == 200 and many.json()["total"] == 1
    for r in (one, many):
        for word in COST_WORDS:
            assert word not in r.text, word
    assert one.json()["sections"][0]["items"][0]["rate"] > 0
    acme.executive.refused(403, "GET", f"/estimates/{est}/pdf?kind=cost")
    pro = acme.executive.ok("POST", f"/leads/{lead}/proposals", {})["proposal_id"]
    texts = [acme.executive.ok("GET", f"/proposals/{pro}")]
    quo = flow.quotation(lead, est, send=False)  # in Sale now: a quotation never carries the cost, for anybody
    texts.append(acme.sales.ok("GET", f"/quotations/{quo}"))
    for text in map(str, texts):
        for word in ("material_rate", "cost_total", "margin_pct", "cost_amount", "'profit'"):
            assert word not in text


def test_owner_changes_what_a_role_may_do(world):
    company = world.company()
    allowed = company.owner.ok("GET", "/permissions")["allowed"]
    company.executive.refused(403, "GET", "/reports")
    company.owner.ok("PUT", "/permissions", {"allowed": {"presales_executive": [*allowed["presales_executive"], "reports.view"]}})
    company.executive.ok("GET", "/reports")
    company.owner.refused(400, "PUT", "/permissions", {"allowed": {"presales_executive": ["boq.edit"]}})  # needs cost.view
    company.owner.refused(400, "PUT", "/permissions", {"allowed": {"presales_executive": ["everything"]}})
    company.owner.ok("PUT", "/permissions", {"allowed": {"business_owner": []}})  # ignored: the owner keeps everything
    company.owner.ok("GET", "/settings")


def test_nobody_can_give_more_than_they_have(world):
    company = world.company()
    allowed = company.owner.ok("GET", "/permissions")["allowed"]
    company.owner.ok("PUT", "/permissions", {"allowed": {"presales_manager": [*allowed["presales_manager"], "users.manage"]}})
    boss = company.manager
    person = {"name": "New Person", "email": f"{uuid.uuid4().hex[:8]}@example.com"}
    boss.refused(403, "POST", "/users", {**person, "role": "business_owner"})
    boss.refused(403, "POST", "/users", {**person, "role": "sales_manager"})  # can approve quotations, a manager cannot
    boss.ok("POST", "/users", {**person, "role": "presales_executive"})
    boss.refused(403, "POST", f"/users/{company.owner.id}/password")
    boss.refused(403, "PATCH", f"/users/{company.owner.id}", {"is_active": False})
    boss.refused(403, "PATCH", f"/users/{company.executive.id}", {"role": "business_owner"})
    boss.refused(400, "PATCH", f"/users/{boss.id}", {"role": "presales_executive"})
    boss.refused(403, "PUT", "/permissions", {"allowed": {}})
    company.owner.refused(400, "PATCH", f"/users/{company.owner.id}", {"is_active": False})


def test_owner_adds_a_role(world):
    company = world.company()
    owner = company.owner
    role = owner.ok("POST", "/roles", {"name": "  Site   Coordinator ", "allowed": ["presale.view", "leads.view_all"]})
    assert role["name"] == "Site Coordinator"
    key = role["key"]
    # It is in every list, and a person with it may do exactly what was chosen
    assert owner.ok("GET", "/options")["roles"][key] == "Site Coordinator"
    access = owner.ok("GET", "/permissions")
    assert {"key": key, "name": "Site Coordinator", "locked": False, "custom": True} in access["roles"]
    assert access["allowed"][key] == ["leads.view_all", "presale.view"] and access["standard"][key] == []
    person = company.add(key, "Cora Coordinator")
    me = person.ok("GET", "/auth/me")
    assert me["user"]["role_name"] == "Site Coordinator" and me["permissions"] == ["leads.view_all", "presale.view"]
    person.ok("GET", "/leads")
    person.refused(403, "POST", "/leads", lead_body())
    assert "Site Coordinator" in {p["role_name"] for p in owner.ok("GET", "/users")} & {p["role_name"] for p in owner.ok("GET", "/team")}
    # Work the role may not do cannot be given to its people, and the message names the role
    lead = company.executive.ok("POST", "/leads", lead_body())["lead_id"]
    assert "Site Coordinator" in owner.refused(400, "POST", f"/leads/{lead}/assign", {"estimator_id": person.id})
    # Its access can be changed later, and it can be given to someone who is already there
    owner.ok("PUT", "/permissions", {"allowed": {key: ["presale.view", "leads.create"]}})
    person.ok("POST", "/leads", lead_body())
    assert owner.ok("PATCH", f"/users/{company.seller.id}", {"role": key})["role_name"] == "Site Coordinator"


def test_a_new_role_is_checked(world, acme):
    company = world.company()
    owner = company.owner
    owner.refused(409, "POST", "/roles", {"name": "sales executive", "allowed": ["sale.view"]})
    key = owner.ok("POST", "/roles", {"name": "Trainee", "allowed": ["sale.view"]})["key"]
    owner.refused(409, "POST", "/roles", {"name": "TRAINEE", "allowed": ["sale.view"]})
    owner.refused(400, "POST", "/roles", {"name": "Builder", "allowed": ["boq.edit"]})  # needs cost.view
    owner.refused(422, "POST", "/roles", {"name": "Nothing", "allowed": []})
    # Another company neither sees nor can give it
    person = {"name": "New Person", "email": f"{uuid.uuid4().hex[:8]}@example.com"}
    assert key not in acme.owner.ok("GET", "/options")["roles"]
    acme.owner.refused(400, "POST", "/users", {**person, "role": key})
    acme.owner.refused(400, "PUT", "/permissions", {"allowed": {key: ["sale.view"]}})
    # Someone who manages people can give it only when they may do all of it themselves
    allowed = owner.ok("GET", "/permissions")["allowed"]
    owner.ok("PUT", "/permissions", {"allowed": {"presales_manager": [*allowed["presales_manager"], "users.manage"]}})
    company.manager.refused(403, "POST", "/users", {**person, "role": key})  # a Pre-Sales Manager has no Sale


def test_people_can_delete_only_their_own_login(acme):
    person = acme.executive
    company_id = acme.record["company_id"]
    acme.world.pdb.resets.insert_one({"user_id": person.id, "token_hash": f"reset-{person.id}"})

    result = person.call("DELETE", "/auth/account")

    assert result.status_code == 200 and result.json() == {"deleted": True}
    assert acme.world.pdb.users.find_one({"user_id": person.id}) is None
    assert acme.world.pdb.sessions.count_documents({"user_id": person.id}) == 0
    assert acme.world.pdb.resets.count_documents({"user_id": person.id}) == 0
    assert acme.world.pdb.companies.find_one({"company_id": company_id}) is not None
    assert acme.db.audit.find_one({"action": "auth.account_deleted", "user_id": person.id})
    assert person.call("GET", "/auth/me").status_code == 401
    assert acme.owner.ok("GET", "/auth/me")["user"]["user_id"] == acme.owner.id


def test_business_owner_cannot_delete_their_own_login(acme):
    owner_id = acme.owner.id

    detail = acme.owner.refused(403, "DELETE", "/auth/account")

    assert "Business Owner" in detail
    assert acme.world.pdb.users.find_one({"user_id": owner_id}) is not None


# ==================== One company never sees another ====================

def test_companies_are_separate(acme, zeta, flow):
    lead, est = flow.estimated()
    pro = acme.executive.ok("POST", f"/leads/{lead}/proposals", {})["proposal_id"]
    visit = acme.executive.ok("POST", f"/leads/{lead}/visits", {"scheduled_at": SOON, "assigned_to": acme.executive.id})["visit_id"]
    followup = acme.executive.ok("POST", f"/leads/{lead}/followups", {"kind": "call", "due_at": SOON})["followup_id"]
    quo = flow.quotation(lead, est)
    rate = acme.engineer.ok("GET", "/rates")["rows"][0]["rate_id"]
    boss = zeta.owner  # the strongest login of the other company
    for path in (f"/leads/{lead}", f"/leads/{lead}/timeline", f"/estimates/{est}", f"/estimates/{est}/pdf", f"/quotations/{quo}",
                 f"/quotations/{quo}/pdf", f"/proposals/{pro}", f"/proposals/{pro}/pdf", f"/visits/{visit}"):
        boss.refused(404, "GET", path)
    boss.refused(404, "POST", f"/leads/{lead}/lost", {"reason": "No budget"})
    boss.refused(404, "POST", f"/quotations/{quo}/version")
    boss.refused(404, "PATCH", f"/followups/{followup}", {"cancel": True})
    boss.refused(404, "PUT", f"/rates/{rate}", {"code": "EW-01", "category": "Work", "description": "Wall", "unit": "cum"})
    boss.refused(404, "PATCH", f"/users/{acme.executive.id}", {"is_active": False})
    boss.refused(404, "POST", f"/users/{acme.executive.id}/password")
    for path in ("/leads", "/estimates", "/proposals", "/quotations", "/visits?state=all", "/followups?state=all"):
        assert boss.ok("GET", path)["total"] == 0, path
    logins = [u.get("email") or u["phone"] for u in boss.ok("GET", "/users")]
    assert len(logins) == 7 and logins[0] == zeta.owner.user["phone"]  # the owner signed up with a phone number
    assert all(e.endswith(f"@{zeta.tag}.example.com") for e in logins[1:])
    assert acme.tag not in boss.call("GET", "/audit?size=100").text
    # Work cannot be given to a person of another company
    mine = boss.ok("POST", "/leads", lead_body())["lead_id"]
    boss.refused(400, "POST", f"/leads/{mine}/assign", {"owner_id": acme.executive.id})


def test_photos_are_separate(acme, zeta, flow):
    from tests_presale.test_workflow import photo
    lead = flow.qualified()
    visit = acme.executive.ok("POST", f"/leads/{lead}/visits", {"scheduled_at": SOON, "assigned_to": acme.executive.id})["visit_id"]
    r = acme.executive.call("POST", f"/visits/{visit}/photos", files={"file": ("a.jpg", photo(), "image/jpeg")})
    file_id = r.json()["file_id"]
    zeta.owner.refused(404, "GET", f"/files/{file_id}")
    acme.add("presales_executive").refused(404, "GET", f"/files/{file_id}")  # same company, not their lead
    acme.owner.refused(404, "GET", "/files/not-an-id")
    bad = acme.executive.call("POST", f"/visits/{visit}/photos", files={"file": ("a.jpg", b"<script>alert(1)</script>", "image/jpeg")})
    assert bad.status_code == 400


def test_each_company_has_its_own_database(acme, zeta):
    assert acme.record["db_name"] != zeta.record["db_name"]
    assert acme.db.leads.count_documents({}) > 0


# ==================== The ERP and its Super Admin ====================

def test_super_admin_of_the_erp_has_no_access(world, acme):
    from routes.auth import hash_password
    erp = world.mongo[ERP_DB]
    erp.users.insert_one({"user_id": "user_super", "email": "super@erp.example.com", "name": "Super Admin", "role": "super_admin",
                          "password_hash": hash_password(PASSWORD), "is_active": True, "status": "active",
                          "created_at": datetime.now(timezone.utc).isoformat()})
    world.client.cookies.clear()
    r = world.client.post("/api/auth/login", json={"email": "super@erp.example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    token = r.cookies.get("session_token") or erp.user_sessions.find_one({"user_id": "user_super"})["session_token"]
    world.client.cookies.clear()
    assert world.client.get("/api/auth/me", headers={"authorization": f"Bearer {token}"}).status_code == 200  # works in the ERP

    for headers in ({"authorization": f"Bearer {token}"}, {"cookie": f"session_token={token}"}, {"cookie": f"presale_session={token}"}):
        world.client.cookies.clear()
        assert world.client.get("/api/pre-sale/leads", headers=headers).status_code == 401
    world.nobody.refused(401, "POST", "/auth/login", {"email": "super@erp.example.com", "password": PASSWORD})

    # And the other way round: the owner of a Pre-Sales company means nothing in the ERP
    for headers in ({"authorization": f"Bearer {acme.owner.token}"}, {"cookie": f"session_token={acme.owner.token}"},
                    {"cookie": f"presale_session={acme.owner.token}"}):
        world.client.cookies.clear()
        assert world.client.get("/api/auth/me", headers=headers).status_code == 401
        assert world.client.get("/api/projects", headers=headers).status_code == 401


def test_the_erp_database_is_not_touched(world, acme, flow):
    """Counts every ERP collection before and after real Pre-Sales work."""
    erp = world.mongo[ERP_DB]
    count = lambda: {n: erp[n].count_documents({}) for n in erp.list_collection_names()}  # noqa: E731
    before = count()
    lead, est = flow.estimated()
    flow.quotation(lead, est)
    assert count() == before
    assert not [n for n in erp.list_collection_names() if n in ("estimates_presale", "quotations", "followups", "visits")]


def test_erp_routes_are_all_still_there():
    from server import app
    paths = {r.path for r in app.routes if hasattr(r, "path")}
    assert {"/api/auth/login", "/api/projects", "/api/users"} <= paths
    assert len([p for p in paths if not p.startswith("/api/pre-sale")]) > 500


# ==================== Signing in ====================

def test_first_password_must_be_changed(acme, world):
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    made = acme.owner.ok("POST", "/users", {"name": "Fresh Person", "email": email, "role": "presales_executive"})
    person = world.login(email, made["password"])
    assert person.user["must_change_password"]
    assert "own password" in person.refused(403, "GET", "/leads")
    assert "password_hash" not in acme.owner.call("GET", "/users").text
    acme.owner.refused(409, "POST", "/users", {"name": "Same Email", "email": email, "role": "presales_executive"})


def test_switching_a_login_off_ends_it_at_once(acme):
    person = acme.add("presales_executive")
    person.ok("GET", "/leads")
    acme.owner.ok("PATCH", f"/users/{person.id}", {"is_active": False})
    person.refused(401, "GET", "/leads")


def test_sign_out_and_password_change_end_old_sessions(acme, world):
    person = acme.add("presales_executive")
    second = world.login(person.user["email"])
    second.ok("POST", "/auth/password", {"current_password": PASSWORD, "new_password": "Another-pass-9"})
    person.refused(401, "GET", "/leads")
    third = world.login(person.user["email"], "Another-pass-9")
    third.ok("POST", "/auth/logout")
    third.refused(401, "GET", "/auth/me")


def test_forgotten_password(acme, world):
    person = acme.add("presales_executive")
    email = person.user["email"]
    world.nobody.ok("POST", "/auth/forgot", {"email": email})
    token = re.search(r"reset\?token=([\w-]+)", world.mail(email)).group(1)
    world.nobody.refused(400, "POST", "/auth/reset", {"token": token, "password": "short"})
    world.nobody.ok("POST", "/auth/reset", {"token": token, "password": "Brand-new-77"})
    world.nobody.refused(400, "POST", "/auth/reset", {"token": token, "password": "Brand-new-88"})  # works once
    person.refused(401, "GET", "/leads")
    world.login(email, "Brand-new-77")
    assert world.nobody.ok("POST", "/auth/forgot", {"email": "nobody@example.com"}) == {"sent": True}  # same answer


def test_many_wrong_passwords_are_stopped(acme, world):
    body = {"login": acme.owner.user["phone"], "password": "wrong-pass-1"}
    codes = [world.nobody.call("POST", "/auth/login", body).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429


def test_cookie_flags_and_other_websites(acme, world):
    r = world.nobody.call("POST", "/auth/login", {"login": acme.owner.user["phone"], "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    for flag in ("httponly", "samesite=strict", "secure", "path=/api/pre-sale"):
        assert flag in cookie
    r = acme.owner.call("POST", "/leads", lead_body(), headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403


def test_sign_up_twice_with_one_phone(world, acme):
    before = world.pdb.companies.count_documents({})
    detail = world.nobody.refused(409, "POST", "/signup", {"name": "Copy Cat", "phone": "+91 " + acme.owner.user["phone"],
                                                           "business_name": "Copy", "password": PASSWORD})
    assert "already has an account" in detail and world.pdb.companies.count_documents({}) == before


# ==================== Bad input ====================

def test_bad_input_is_refused(acme, flow):
    ex = acme.executive
    for change in ({"phone": ""}, {"phone": "abc"}, {"email": "not-an-email"}, {"area_sqft": -1}, {"budget_min": 9, "budget_max": 5},
                   {"source": "Made up"}, {"project_type": "castle"}, {"name": ""}, {"role": "business_owner"}, {"stage": "won"},
                   {"name": {"$ne": ""}}, {"expected_start": "2026-13-45"}):
        assert ex.call("POST", "/leads", lead_body(**change)).status_code in (400, 422), change
    assert Person(ex.client, ex.token).call("POST", "/auth/login", {"email": {"$ne": ""}, "password": "x"}).status_code == 422
    lead, est = flow.estimated(approve=False)
    e = acme.engineer.ok("GET", f"/estimates/{est}")
    body = {k: e[k] for k in ("revision", "title", "quality", "area_sqft", "overhead_pct", "contingency_pct", "profit_pct", "gst_pct")}
    for item in ({"quantity": -5}, {"material_rate": -1}, {"unit": "bananas"}, {"wastage_pct": 300}):
        bad = {**body, "sections": [{"name": "Work", "items": [{"description": "Wall", "unit": "cum", **item}]}]}
        acme.engineer.refused(422, "PUT", f"/estimates/{est}", bad)


def test_payment_stages_must_be_100_percent(acme, flow):
    lead, est = flow.estimated()
    quo = flow.quotation(lead, est, send=False)
    with pytest.raises(AssertionError, match="add up to 90%"):
        flow.save_quotation(quo, payment_schedule=[{"name": "Advance", "percent": 90}])
    with pytest.raises(AssertionError, match="larger than the price"):
        flow.save_quotation(quo, discount_type="amount", discount_value=10**10)


def test_lead_sheet_cannot_carry_formulas(acme, flow):
    flow.lead(acme.manager, name="=HYPERLINK(1)")
    assert "'=HYPERLINK(1)" in acme.manager.call("GET", "/leads/export").text


def test_roles_in_the_matrix_are_the_ones_asked_for():
    from presale.access import DEFAULTS, NEEDS, ROLES as NAMES
    assert set(NAMES) == set(ROLES) == set(DEFAULTS)
    for role, allowed in DEFAULTS.items():
        assert all(NEEDS.get(p) is None or NEEDS[p] in allowed for p in allowed), role


def test_a_broken_pre_sales_does_not_stop_the_erp(monkeypatch):
    import presale
    from fastapi import FastAPI

    def broken():
        raise RuntimeError("cannot load")

    monkeypatch.setattr(presale, "build_router", broken)
    app = FastAPI()
    before = len(app.routes)
    presale.install(app)
    assert len(app.routes) == before
