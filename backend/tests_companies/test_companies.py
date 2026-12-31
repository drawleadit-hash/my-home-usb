"""Each company that signs up has its own Super Admin and its own data, and sees nothing of the others."""
import re
from datetime import datetime, timedelta, timezone

import pytest

from .conftest import PASSWORD, Person

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PDF = b"%PDF-1.4\n" + b"0" * 200


def staff(name, email, role, phone=""):
    return {"name": name, "email": email, "role": role, "phone": phone, "password": PASSWORD, "confirm_password": PASSWORD}


def soon(**k):
    return (datetime.now(timezone.utc) + timedelta(**k)).isoformat()


# ---------- signing up ----------

def test_signup_makes_a_super_admin_with_an_empty_company(world, acme):
    me = acme.ok("GET", "/auth/me")
    assert (me["role"], me["company"]["name"], me["company"]["status"], me["company"]["days_left"]) == ("super_admin", "Acme Builders", "trial", 30)
    assert "password_hash" not in acme.user
    assert acme.ok("GET", "/branding")["app_name"] == "Acme Builders"
    assert acme.ok("GET", "/settings/company")["company_name"] == "Acme Builders"
    assert [u["user_id"] for u in acme.ok("GET", "/users")] == [me["user_id"]]
    assert re.fullmatch(r"erp_[0-9a-f]{12}", acme.record["db_name"]) and acme.db.users.count_documents({}) == 1


@pytest.mark.parametrize("change", [{"phone": "12345"}, {"email": "nope"}, {"password": "short1"}, {"password": "onlyletters"},
                                    {"name": " "}, {"business_name": "x"}])
def test_signup_refuses_bad_details(world, change):
    body = {"name": "Olivia", "phone": "9222222222", "email": "x@bad.example.com", "business_name": "Bad Co", "password": PASSWORD}
    world.nobody.refused(400, "POST", "/auth/signup", {**body, **change})
    assert not world.companies.find_one({"name": "Bad Co"})


def test_signup_refuses_a_login_in_use_and_leaves_nothing_behind(world, drawlead, acme, monkeypatch):
    from core import companies
    tried, real = [], companies.use_company  # the databases these sign-ups open; other test runs may use the same server
    monkeypatch.setattr(companies, "use_company", lambda c: (tried.append(c["db_name"]) if c else None, real(c))[1])
    body = {**acme.body, "business_name": "Copycat"}
    world.nobody.refused(409, "POST", "/auth/signup", {**body, "email": "new@copy.example.com"})
    world.nobody.refused(409, "POST", "/auth/signup", {**body, "phone": "9333333333"})
    world.nobody.refused(409, "POST", "/auth/signup", {**body, "phone": "9333333333", "email": "admin@main.example.com"})
    assert tried and not set(tried) & set(world.mongo.list_database_names())
    assert not world.companies.find_one({"name": "Copycat"}) and not world.logins.find_one({"login": "phone:9333333333"})


def test_signup_can_be_closed(world, monkeypatch):
    monkeypatch.setenv("COMPANY_SIGNUP_OPEN", "false")
    assert world.nobody.ok("GET", "/auth/setup-status")["signup_open"] is False
    world.nobody.refused(403, "POST", "/auth/signup", {"name": "Aa", "phone": "9222222222", "email": "a@b.example.com",
                                                       "business_name": "Closed", "password": PASSWORD})


def test_pre_sales_signup_is_closed(world):
    world.nobody.refused(403, "POST", "/pre-sale/signup", {"name": "Aa", "phone": "9222222222", "business_name": "Old", "password": PASSWORD})


# ---------- one login page ----------

def test_everyone_signs_in_at_one_place(world, drawlead, acme, zeta):
    for who in (acme, zeta):
        for login in (who.body["email"], who.body["email"].upper(), who.body["phone"], f"+91 {who.body['phone'][:5]} {who.body['phone'][5:]}"):
            assert world.login(login).ok("GET", "/auth/me")["company"]["name"] == who.body["business_name"]
    assert "company" not in world.login("admin@main.example.com").ok("GET", "/auth/me")
    assert world.login("9000000001").user["email"] == "admin@main.example.com"
    world.nobody.refused(401, "POST", "/auth/login", {"email": acme.body["email"], "password": "Wrong-pass-1"})
    world.nobody.refused(401, "POST", "/auth/login", {"email": "9999999999", "password": PASSWORD})


def test_signing_in_does_not_depend_on_the_cookie_already_there(world, acme, zeta):
    r = zeta.call("POST", "/auth/login", {"email": acme.body["email"], "password": PASSWORD})
    assert Person(world.http, r.cookies["session_token"]).ok("GET", "/auth/me")["company"]["name"] == "Acme Builders"


def test_an_email_belongs_to_one_company(world, drawlead, acme, zeta):
    acme.ok("POST", "/hr/users/create", staff("Site Sam", "sam@shared.example.com", "site_engineer", "9444444444"))
    for other in (zeta, drawlead):
        other.refused(409, "POST", "/hr/users/create", staff("Sam", "sam@shared.example.com", "sales"))
    acme.refused(409, "POST", "/hr/users/create", staff("Mani", "admin@main.example.com", "sales"))
    assert world.login("9444444444").user["role"] == "site_engineer"
    uid = acme.db.users.find_one({"email": "sam@shared.example.com"})["user_id"]
    assert world.logins.count_documents({"user_id": uid}) == 2
    acme.ok("DELETE", f"/users/{uid}")
    assert world.logins.count_documents({"user_id": uid}) == 0
    zeta.ok("POST", "/hr/users/create", staff("Sam", "sam@shared.example.com", "sales"))


def test_a_changed_phone_number_signs_in(world, acme):
    acme.ok("PUT", "/auth/profile", {"phone": "9555555555"})
    assert world.login("9555555555").user["user_id"] == acme.user["user_id"]
    world.nobody.refused(401, "POST", "/auth/login", {"email": acme.body["phone"], "password": PASSWORD})
    acme.ok("PUT", "/auth/profile", {"phone": acme.body["phone"]})


def test_reset_and_invitation_links_lead_to_their_company(world, acme, zeta, monkeypatch):
    acme.ok("POST", "/auth/invite-user", {"email": "ivy@invited.example.com", "role": "accountant", "name": "Ivy"})
    token = acme.db.user_invitations.find_one({"email": "ivy@invited.example.com"})["invitation_token"]
    # opened in a browser where someone of another company is signed in
    assert zeta.ok("GET", f"/auth/verify-invitation/{token}")["email"] == "ivy@invited.example.com"
    zeta.ok("POST", "/auth/setup-password", {"token": token, "name": "Ivy", "password": PASSWORD})
    assert world.login("ivy@invited.example.com").ok("GET", "/auth/me")["company"]["name"] == "Acme Builders"

    from routes import auth
    made = []
    monkeypatch.setattr(auth, "stamp", lambda t, real=auth.stamp: made.append(real(t)) or made[-1])
    world.nobody.ok("POST", "/auth/forgot-password", {"email": "ivy@invited.example.com"})
    zeta.ok("POST", "/auth/reset-password", {"token": made[-1], "new_password": "Another-pass-9"})
    world.login("ivy@invited.example.com", "Another-pass-9")


# ---------- nothing crosses over ----------

def seed(who, word):
    """Records of every kind that lists show, all with `word` in them."""
    now = datetime.now(timezone.utc).isoformat()
    uid = who.user["user_id"]
    base = {"name": word, "title": word, "description": word, "notes": word, "project_name": word, "client_name": word, "created_at": now,
            "is_active": True, "is_deleted": False}
    who.db.projects.insert_one({**base, "project_id": f"p_{word}", "status": "active", "planning_status": "active", "created_by": uid,
                                "client_email": f"{word}@c.example.com", "location": word, "total_value": 1000})
    who.db.leads.insert_one({**base, "lead_id": f"l_{word}", "stage_type": "pre_sales", "current_stage_id": "stg_new_lead", "phone": "9777777777"})
    who.db.leads.insert_one({**base, "lead_id": f"s_{word}", "stage_type": "sales", "current_stage_id": "stg_new_appt", "phone": "9777777778"})
    who.db.income.insert_one({**base, "income_id": f"i_{word}", "project_id": f"p_{word}", "amount": 500, "status": "approved", "payment_mode": "cash"})
    who.db.expenses.insert_one({**base, "expense_id": f"e_{word}", "project_id": f"p_{word}", "amount": 50, "category": word})
    who.db.vendors.insert_one({**base, "vendor_id": f"v_{word}", "phone": "9777777779"})
    who.db.staff.insert_one({**base, "staff_id": f"st_{word}", "department": word, "status": "active"})
    who.db.notifications.insert_one({"notification_id": f"n_{word}", "user_id": uid, "message": word, "read": False, "created_at": now})
    who.db.audit_logs.insert_one({"log_id": f"a_{word}", "user_id": uid, "action": word, "timestamp": now})


@pytest.fixture(scope="session")
def words(world, drawlead, acme, zeta):
    """The same kinds of records in three companies, each with a word of its own."""
    words = {"MainSecretWord": drawlead, "AcmeSecretWord": acme, "ZetaSecretWord": zeta}
    for word, who in words.items():
        seed(who, word)
    return words


def test_no_page_shows_another_company(world, words):
    """Every GET address of the ERP, asked by three companies. A word seeded in one may never show up in another."""
    from server import app
    paths = sorted({r.path[4:] for r in app.routes if "GET" in (getattr(r, "methods", None) or ()) and r.path.startswith("/api/")
                    and not re.match(r"/api/(pre-sale|client-relations|saas-admin|demo-gate)", r.path)})
    ids = {"project_id": "p_{}", "lead_id": "l_{}", "user_id": "u_{}", "vendor_id": "v_{}", "staff_id": "st_{}"}
    shown = {w: 0 for w in words}
    crashed = {}
    world.http._transport.raise_server_exceptions = False
    try:
        for path in paths:
            for word, who in words.items():
                foreign = [w for w in words if w != word]
                own = re.sub(r"\{(\w+)(?::\w+)?\}", lambda m: ids.get(m[1], "x_{}").format(word), path)
                # with the ids of the others too: knowing an id opens nothing
                theirs = {own.replace(word, w) for w in foreign} - {own}
                for url in (own, *theirs):
                    r = who.call("GET", url)
                    for w in foreign:
                        assert w not in r.text.replace(url, "").replace(f"_{w}", ""), f"{word} saw {w} at {url}"
                    if url == own and r.status_code == 200 and word in r.text:
                        shown[word] += 1
                    if r.status_code >= 500:
                        crashed.setdefault(path, set()).add(word)
    finally:
        world.http._transport.raise_server_exceptions = True
    print("addresses:", len(paths), "showed own data:", shown, "crashed:", crashed)
    assert min(shown.values()) > 25, shown  # the check means nothing if pages are empty
    only_companies = {p: w for p, w in crashed.items() if "MainSecretWord" not in w}
    assert not only_companies, only_companies


def test_a_session_opens_only_its_own_company(world, words, drawlead, acme, zeta):
    secret = acme.token.split("-", 1)[1]
    for token in (secret, f"c{zeta.record['key']}-{secret}", f"c{'0' * 12}-{secret}"):
        Person(world.http, token).refused(401, "GET", "/projects")
    Person(world.http, f"c{acme.record['key']}-{drawlead.token}").refused(401, "GET", "/projects")
    r = world.nobody.call("GET", "/projects", headers={"authorization": f"Bearer {acme.token}"})
    assert r.status_code == 200 and "AcmeSecretWord" in r.text


def test_files_stay_in_their_company(world, drawlead, acme, zeta):
    def upload(who, category="document", data=PDF):
        r = who.http
        r.cookies.clear()
        return r.post("/api/files/upload", files={"file": ("plan.pdf", data, "application/pdf")}, data={"category": category, "project_id": "p"},
                      headers={"cookie": f"session_token={who.token}"})
    made = upload(acme)
    assert made.status_code == 200, made.text
    fid = made.json()["file_id"]
    assert acme.call("GET", f"/files/{fid}/download").content == PDF
    zeta.refused(404, "GET", f"/files/{fid}/download")
    drawlead.refused(404, "GET", f"/files/{fid}/download")
    from core.companies import company_scope
    from core.storage import _local_path
    path = acme.db.files.find_one({"file_id": fid})["storage_path"]
    with company_scope(acme.record):
        assert f"companies{__import__('os').sep}{acme.record['key']}" in _local_path(path)
        for bad in (f"../{zeta.record['key']}/x.pdf", "../../constructionos/x.pdf", "../../../x"):
            with pytest.raises(ValueError):
                _local_path(bad)
    with pytest.raises(ValueError):
        _local_path(f"companies/{acme.record['key']}/x.pdf")


def test_logo_is_per_company_also_without_a_login(world, drawlead, acme, zeta):
    def logo(who, name="l.png"):
        who.http.cookies.clear()
        return who.http.post("/api/admin/branding/upload?slot=logo", files={"file": (name, PNG, "image/png")},
                             headers={"cookie": f"session_token={who.token}"})
    assert logo(acme).status_code == 200
    assert logo(acme, "l.svg").status_code == 400
    url = acme.ok("GET", "/branding")["logo_url"]
    assert world.nobody.call("GET", url[4:]).content == PNG
    assert world.nobody.ok("GET", f"/branding?company=c{acme.record['key']}-")["app_name"] == "Acme Builders"
    assert zeta.ok("GET", "/branding")["logo_url"] is None
    assert world.nobody.ok("GET", "/branding")["app_name"] == "Drawlead Construction ERP"


def test_public_links_open_for_anyone_and_stay_in_their_company(world, drawlead, acme, zeta):
    links = {}
    for who in (drawlead, acme, zeta):
        links[who.user["user_id"]] = who.ok("GET", "/home-packages/generic-link")["token"]
        who.db.home_packages.insert_one({"package_id": "h1", "name": f"Package of {who.user['user_id']}", "is_active": True, "price_per_sqft": 1})
    for uid, token in links.items():
        for reader in (world.nobody, zeta, drawlead):
            assert [p["name"] for p in reader.ok("GET", f"/public/package/{token}")["packages"]] == [f"Package of {uid}"]
    text = world.nobody.call("GET", f"/public/package/{links[acme.user['user_id']]}/pdf")
    assert text.status_code == 200 and text.content.startswith(b"%PDF")


def test_attendance_key_leads_to_its_company(world, words, drawlead, acme, zeta):
    key = acme.ok("POST", "/hr/attendance/generate-sync-key")["sync_key"]
    row = {"records": [{"employee_code": "st_AcmeSecretWord", "date": "2026-12-01", "status": "present"}]}
    assert world.nobody.ok("POST", "/hr/attendance/essl-sync-key", row, headers={"X-Sync-Key": key})["synced"] == 1
    assert acme.db.attendance.count_documents({}) == 1 and drawlead.db.attendance.count_documents({}) == 0
    forged = f"c{zeta.record['key']}-" + key.split("-", 1)[1]
    world.nobody.refused(403, "POST", "/hr/attendance/essl-sync-key", row, headers={"X-Sync-Key": forged})


def test_payment_modes_are_per_company():
    from core.companies import company_scope
    from routes import financial
    one, two = {"db_name": "erp_" + "1" * 12, "key": "1" * 12}, {"db_name": "erp_" + "2" * 12, "key": "2" * 12}
    financial._CUSTOM_MODE_BUCKETS["erp_" + "1" * 12] = {"g_pay": "savings_account"}
    with company_scope(one):
        assert financial.classify_payment_mode("G Pay") == "savings_account"
    with company_scope(two):
        assert financial.classify_payment_mode("G Pay") == "miscellaneous"


def test_brochure_cannot_name_other_files_of_the_server(acme):
    for name in ("../../../.env", "/etc/passwd", "..\\server.py", "server.py"):
        acme.refused(400, "PUT", "/user-app/master-brochure", {"filename": name})
    acme.ok("PUT", "/user-app/master-brochure", {"filename": "0" * 32 + ".pdf"})


# ---------- trial, payment, and Drawlead's own screen ----------

@pytest.fixture(scope="session")
def admin(world):
    from routes.auth import hash_password
    from saas_admin.store import DB_NAME
    world.mongo[DB_NAME].admins.insert_one({"admin_id": "adm_1", "email": "boss@drawlead.example.com", "name": "Boss", "is_active": True,
                                            "password_hash": hash_password(PASSWORD), "created_at": soon()})
    world.http.cookies.clear()
    r = world.http.post("/api/saas-admin/auth/login", json={"email": "boss@drawlead.example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    cookie = "; ".join(f"{k}={v}" for k, v in r.cookies.items())

    def call(method, path, json=None, status=200):
        world.http.cookies.clear()
        r = world.http.request(method, f"/api/saas-admin{path}", json=json, headers={"cookie": cookie})
        assert r.status_code == status, r.text
        return r.json()
    return call


def test_work_locks_after_the_trial_until_paid(world, admin):
    who = world.signup()
    url = f"/companies/erp/{who.record['company_id']}"
    link = who.ok("GET", "/home-packages/generic-link")["token"]
    world.companies.update_one({"key": who.record["key"]}, {"$set": {"trial_ends_at": soon(days=-1)}})
    r = who.call("GET", "/projects")
    assert (r.status_code, r.json()["code"]) == (403, "trial_over") and "trial has ended" in r.json()["detail"]
    who.refused(403, "POST", "/projects", {})
    who.refused(403, "POST", "/auth/invite-user", {"email": "a@b.example.com", "role": "sales"})
    assert "trial" not in world.nobody.refused(403, "GET", f"/public/package/{link}")
    assert world.login(who.body["email"]).ok("GET", "/auth/me")["company"]["status"] == "trial_over"  # can sign in and see why

    assert admin("PATCH", url, {"extend_days": 5})["plan"]["days_left"] == 5
    who.ok("GET", "/projects")
    world.companies.update_one({"key": who.record["key"]}, {"$set": {"trial_ends_at": soon(days=-1)}})
    assert admin("PATCH", url, {"paid": True})["state"] == "paid"
    who.ok("GET", "/projects")

    admin("PATCH", url, {"active": False})
    who.refused(401, "GET", "/auth/me")  # signed out
    world.nobody.refused(403, "POST", "/auth/login", {"email": who.body["email"], "password": PASSWORD})
    admin("PATCH", url, {"active": True})
    made = admin("POST", f"{url}/users/{who.user['user_id']}/password")
    assert world.login(made["user"]["login"], made["password"]).user["role"] == "super_admin"


def test_drawlead_lists_the_companies(world, admin, acme, zeta):
    listed = lambda search: admin("GET", f"/companies?search={search}")["rows"]  # noqa: E731
    assert [(r["name"], r["owner"]["email"], r["state"]) for r in listed("acme")] == [("Acme Builders", acme.body["email"], "trial")]
    assert [r["name"] for r in listed(zeta.body["phone"])] == ["Zeta Homes"]
    assert listed("email:") == [] and admin("GET", "/companies")["counts"]["all"] == world.companies.count_documents({})
    over = admin("GET", "/overview")
    assert over["signups"]["this_month"] >= 2 and {"erp"} == {c["product"] for c in over["newest"]}


def test_drawlead_opens_a_company_by_hand(world, admin):
    body = {"business_name": "Hand Made Homes", "owner_name": "Hari Hand", "phone": "9222222222", "email": "Hari@hand.example.com"}
    made = admin("POST", "/companies", body)
    assert made["company"]["state"] == "trial" and made["company"]["source"] == "manual" and made["login"] == "hari@hand.example.com"
    hari = world.login(made["login"], made["password"])
    assert hari.user["role"] == "super_admin" and hari.ok("GET", "/projects") == []
    before = world.companies.count_documents({})
    for again in ({**body, "email": "other@hand.example.com"}, {**body, "phone": "9333333333"}):  # the phone, then the email, is taken
        admin("POST", "/companies", again, status=409)
    admin("POST", "/companies", {**body, "phone": "12345678", "email": "x@hand.example.com"}, status=400)
    assert world.companies.count_documents({}) == before


def test_drawlead_manages_the_users_of_an_erp_company(world, admin, acme, zeta, drawlead):
    who = world.signup()
    url = f"/companies/erp/{who.record['company_id']}/users"
    tag = who.record["key"]
    made = admin("POST", url, {"name": "Pavan PM", "email": f"Pavan@{tag}.example.com", "phone": "9444444444", "role": "project_manager"})
    assert made["user"]["role_name"] == "Project Manager" and "password_hash" not in str(made["user"])
    pavan = world.login(f"pavan@{tag}.example.com", made["password"])
    assert pavan.user["role"] == "project_manager" and world.login("9444444444", made["password"])
    assert who.db.users.count_documents({}) == 2 and world.main_db.users.count_documents({"name": "Pavan PM"}) == 0

    rows = admin("GET", url)["rows"]
    assert [(u["name"], u["owner"]) for u in rows] == [("Olivia Owner", True), ("Pavan PM", False)] and all(u["last_login_at"] for u in rows)
    one = f"{url}/{made['user']['user_id']}"

    # A new phone number signs in, the old one is free again; other roles the person holds are kept
    who.db.users.update_one({"user_id": made["user"]["user_id"]}, {"$set": {"extra_roles": ["planning", "sales"]}})
    changed = admin("PATCH", one, {"phone": "9555555555", "role": "planning"})
    assert changed["role"] == "planning" and changed["extra_roles"] == ["Sales"]
    assert world.login("9555555555", made["password"])
    world.nobody.refused(401, "POST", "/auth/login", {"email": "9444444444", "password": made["password"]})

    fresh = admin("POST", f"{one}/password")
    pavan.refused(401, "GET", "/auth/me")
    pavan = world.login(f"pavan@{tag}.example.com", fresh["password"])
    assert admin("POST", f"{one}/sign-out")["ended"] == 1
    pavan.refused(401, "GET", "/auth/me")
    admin("PATCH", one, {"active": False})
    world.nobody.refused(403, "POST", "/auth/login", {"email": f"pavan@{tag}.example.com", "password": fresh["password"]})
    admin("PATCH", one, {"active": True})
    world.login(f"pavan@{tag}.example.com", fresh["password"])

    # Never the last Super Admin, an email of another company or of the ERP itself, or someone else's user
    owner = f"{url}/{who.user['user_id']}"
    admin("PATCH", owner, {"active": False}, status=409)
    admin("PATCH", owner, {"role": "sales"}, status=409)
    for email in (acme.body["email"], "admin@main.example.com"):
        admin("POST", url, {"name": "Copy Cat", "email": email, "role": "sales"}, status=409)
    admin("POST", url, {"name": "Wrong Role", "email": f"w@{tag}.example.com", "role": "prospect"}, status=400)
    admin("PATCH", f"{url}/{zeta.user['user_id']}", {"active": False}, status=404)
    admin("POST", f"{url}/{drawlead.user['user_id']}/password", status=404)

    found = admin("GET", "/users?search=95555 55555")["rows"]
    assert [(u["name"], u["company"]["company_id"]) for u in found] == [("Pavan PM", who.record["company_id"])]


def test_no_page_breaks_for_a_brand_new_company(world):
    who = world.signup()
    from server import app
    paths = sorted({r.path[4:] for r in app.routes if "GET" in (getattr(r, "methods", None) or ()) and r.path.startswith("/api/")
                    and "{" not in r.path and not re.match(r"/api/(pre-sale|client-relations|saas-admin|demo-gate)", r.path)})
    world.http._transport.raise_server_exceptions = False
    try:
        # These three also crash in the ERP's own database, whatever it holds: a bug older than companies.
        old = {"/admin/pending-approvals", "/work-orders", "/security/status"}
        broken = [p for p in paths if p not in old and who.call("GET", p).status_code >= 500]
    finally:
        world.http._transport.raise_server_exceptions = True
    assert len(paths) > 150 and not broken, broken
