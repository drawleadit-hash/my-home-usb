"""SaaS Super Admin: its own login, the product list, and what it may change for a company."""
import pytest
from tests_presale.conftest import ADMIN_DB, ERP_DB, PASSWORD, reset_limits

ADMIN_PASSWORD = "Admin-pass-123"


class Admin:
    def __init__(self, client, token=None):
        self.client, self.token = client, token

    def call(self, method, path, json=None, **kw):
        self.client.cookies.clear()
        headers = {"cookie": f"saas_admin_session={self.token}"} if self.token else {}
        return self.client.request(method, f"/api/saas-admin{path}", json=json, headers=headers, **kw)

    def ok(self, method, path, json=None, **kw):
        r = self.call(method, path, json, **kw)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r.json()


@pytest.fixture(scope="module")
def admin(world):
    import argparse
    import os
    from saas_admin.create_admin import run
    os.environ["SAAS_ADMIN_PASSWORD"] = ADMIN_PASSWORD
    try:
        world.client.portal.call(run, argparse.Namespace(email="Boss@Drawlead.example.com", name="Drawlead Boss"))
    finally:
        del os.environ["SAAS_ADMIN_PASSWORD"]
    reset_limits()
    r = Admin(world.client).call("POST", "/auth/login", {"email": "boss@drawlead.example.com", "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    cookie = r.headers["set-cookie"].lower()
    assert all(f in cookie for f in ("httponly", "samesite=strict", "path=/api/saas-admin"))
    return Admin(world.client, r.cookies["saas_admin_session"])


def find(admin, name):
    rows = admin.ok("GET", "/products/pre-sale/companies", params={"search": name})["rows"]
    return next(r for r in rows if r["name"] == name)


def test_every_admin_address_needs_an_admin_login(world, acme):
    from server import app
    nobody, owner = Admin(world.client), Admin(world.client, acme.owner.token)
    seen = 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/saas-admin") or path in ("/api/saas-admin/auth/login", "/api/saas-admin/auth/logout"):
            continue
        for method in route.methods - {"HEAD"}:
            url = path[len("/api/saas-admin"):].replace("{company_id}", acme.record["company_id"])
            for who in (nobody, owner):
                assert who.call(method, url, {} if method != "GET" else None).status_code == 401, f"{method} {path}"
            seen += 1
    assert seen >= 5
    # A Pre-Sales login sent as an admin cookie means nothing, and the reverse
    world.client.cookies.clear()
    assert world.client.get("/api/saas-admin/products", headers={"cookie": f"saas_admin_session={acme.owner.token}"}).status_code == 401


def test_admin_login_opens_nothing_else(world, admin):
    world.client.cookies.clear()
    for headers in ({"cookie": f"presale_session={admin.token}"}, {"cookie": f"session_token={admin.token}"},
                    {"authorization": f"Bearer {admin.token}"}):
        assert world.client.get("/api/pre-sale/auth/me", headers=headers).status_code == 401
        assert world.client.get("/api/auth/me", headers=headers).status_code == 401


def test_erp_super_admin_cannot_open_it(world):
    from routes.auth import hash_password
    world.mongo[ERP_DB].users.update_one({"email": "erp.boss@erp.example.com"}, {"$set": {
        "user_id": "user_erp_boss", "name": "ERP Boss", "role": "super_admin", "password_hash": hash_password(PASSWORD),
        "is_active": True, "status": "active"}}, upsert=True)
    reset_limits()
    world.client.cookies.clear()
    r = world.client.post("/api/auth/login", json={"email": "erp.boss@erp.example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    token = r.cookies.get("session_token") or world.mongo[ERP_DB].user_sessions.find_one({"user_id": "user_erp_boss"})["session_token"]
    for headers in ({"authorization": f"Bearer {token}"}, {"cookie": f"session_token={token}"}, {"cookie": f"saas_admin_session={token}"}):
        world.client.cookies.clear()
        assert world.client.get("/api/saas-admin/products", headers=headers).status_code == 401
    reset_limits()
    assert Admin(world.client).call("POST", "/auth/login", {"email": "erp.boss@erp.example.com", "password": PASSWORD}).status_code == 401


def test_products_show_pre_sales_with_its_companies(world, admin, acme):
    world.signup(plan=None)
    products = admin.ok("GET", "/products")
    assert [p["key"] for p in products] == [
        "erp", "pre-sale", "cre", "sale", "hr", "projects", "procurement", "finance", "inventory",
        "vendor-management", "customer-portal", "site-operations",
    ]
    pre_sales = products[1]
    assert pre_sales["name"] == "Pre-Sales" and all(p["live"] for p in products[:3]) and all(p["steps"] for p in products)
    # Planned products stay visible without implying that sign-up or company data is available.
    assert all(not p["live"] and p["counts"] is None and p["signup"] is None and p["plans"] == []
               for p in products[3:])
    counts = pre_sales["counts"]
    assert counts["companies"] == world.pdb.companies.count_documents({}) and counts["choose"] >= 1 and counts["trial"] >= 1
    row = find(admin, acme.record["name"])
    assert row["owner"] == {"name": "Olivia Owner", "phone": acme.owner.user["phone"], "email": None}
    assert row["plan"]["key"] == "business" and row["plan"]["status"] == "trial" and row["plan"]["days_left"] == 30
    logins = world.pdb.users.count_documents({"company_id": acme.record["company_id"], "is_active": True})
    assert row["address"] == f"/pre-sale/{acme.record['slug']}" and row["logins"] == logins and row["leads"] is not None
    # Found by the owner's phone number too
    assert any(r["company_id"] == acme.record["company_id"] for r in
               admin.ok("GET", "/products/pre-sale/companies", params={"search": acme.owner.user["phone"]})["rows"])
    assert "password_hash" not in admin.call("GET", "/products/pre-sale/companies").text


def test_admin_changes_a_company(world, admin):
    owner, business, phone = world.signup(plan=None)
    row = find(admin, business)
    assert row["state"] == "choose"
    cid = row["company_id"]
    url = f"/products/pre-sale/companies/{cid}"
    assert admin.call("PATCH", url, {"paid": True}).status_code == 400  # no plan yet

    row = admin.ok("PATCH", url, {"plan": "starter"})  # choosing for them starts the trial
    assert row["plan"]["key"] == "starter" and row["state"] == "trial" and row["plan"]["days_left"] == 30
    owner.ok("GET", "/leads")

    row = admin.ok("PATCH", url, {"extend_days": 15})
    assert row["plan"]["days_left"] == 45
    row = admin.ok("PATCH", url, {"trial_ends_on": "2020-01-01"})
    assert row["state"] == "trial_over"
    assert owner.call("GET", "/leads").json()["detail"]["code"] == "trial_over"

    row = admin.ok("PATCH", url, {"paid": True, "plan": "growth"})
    assert row["state"] == "paid" and row["plan"]["key"] == "growth"
    owner.ok("GET", "/leads")

    admin.ok("PATCH", url, {"active": False})
    assert owner.call("GET", "/auth/me").status_code == 401
    reset_limits()
    assert world.nobody.call("POST", "/auth/login", {"login": phone, "password": PASSWORD}).status_code == 403
    admin.ok("PATCH", url, {"active": True})
    world.login(phone)

    texts = [a["text"] for a in admin.ok("GET", "/audit")]
    assert any(t.startswith(f"{business}: switched off") for t in texts)
    assert admin.call("PATCH", url, {"extend_days": 0}).status_code == 422
    assert admin.call("PATCH", url, {"plan": "gold"}).status_code == 422
    assert admin.call("PATCH", "/products/pre-sale/companies/cmp_nothere", {"active": True}).status_code == 404


def test_admin_gives_the_owner_a_new_password(world, admin):
    owner, business, phone = world.signup()
    made = admin.ok("POST", f"/products/pre-sale/companies/{find(admin, business)['company_id']}/owner-password")
    assert made["login"] == phone and made["name"] == "Olivia Owner"
    assert owner.call("GET", "/auth/me").status_code == 401  # old sessions end
    fresh = world.login(phone, made["password"])
    assert fresh.user["must_change_password"]


def test_admin_sign_out_and_wrong_passwords(world, admin):
    reset_limits()
    nobody = Admin(world.client)
    codes = [nobody.call("POST", "/auth/login", {"email": "boss@drawlead.example.com", "password": "wrong-1"}).status_code
             for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429
    reset_limits()
    r = nobody.call("POST", "/auth/login", {"email": "boss@drawlead.example.com", "password": ADMIN_PASSWORD})
    second = Admin(world.client, r.cookies["saas_admin_session"])
    second.ok("POST", "/auth/logout")
    assert second.call("GET", "/auth/me").status_code == 401
    assert admin.ok("GET", "/auth/me")["name"] == "Drawlead Boss"


def test_admins_live_in_their_own_database(world, admin):
    assert world.mongo[ADMIN_DB].admins.count_documents({}) == 1
    assert "admins" not in world.pdb.list_collection_names()
    assert "admins" not in world.mongo[ERP_DB].list_collection_names()
