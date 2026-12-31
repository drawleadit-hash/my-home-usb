"""Drawlead Super Admin: its own login, the companies of every product, and what it may change for them."""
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
    rows = admin.ok("GET", "/companies", params={"search": name})["rows"]
    return next(r for r in rows if r["name"] == name)


def address(row):
    return f"/companies/{row['product']}/{row['company_id']}"


def test_every_admin_address_needs_an_admin_login(world, acme):
    from server import app
    nobody, owner = Admin(world.client), Admin(world.client, acme.owner.token)
    seen = 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/saas-admin") or path in ("/api/saas-admin/auth/login", "/api/saas-admin/auth/logout"):
            continue
        for method in route.methods - {"HEAD"}:
            url = path[len("/api/saas-admin"):].replace("{company_id}", acme.record["company_id"]).replace("{product}", "pre-sale")
            for who in (nobody, owner):
                assert who.call(method, url, {} if method != "GET" else None).status_code == 401, f"{method} {path}"
            seen += 1
    assert seen >= 14
    # A Pre-Sales login sent as an admin cookie means nothing, and the reverse
    world.client.cookies.clear()
    assert world.client.get("/api/saas-admin/companies", headers={"cookie": f"saas_admin_session={acme.owner.token}"}).status_code == 401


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
        assert world.client.get("/api/saas-admin/companies", headers=headers).status_code == 401
    reset_limits()
    assert Admin(world.client).call("POST", "/auth/login", {"email": "erp.boss@erp.example.com", "password": PASSWORD}).status_code == 401


def test_companies_of_every_product_are_in_one_list(world, admin, acme):
    world.signup(plan=None)
    listed = admin.ok("GET", "/companies")
    assert [p["key"] for p in listed["products"]] == ["erp", "pre-sale", "cre"]
    assert listed["counts"]["choose"] >= 1 and listed["counts"]["trial"] >= 1
    assert listed["counts"]["all"] == sum(n for k, n in listed["counts"].items() if k != "all") == listed["total"]
    only = admin.ok("GET", "/companies", params={"product": "pre-sale"})
    assert only["counts"]["all"] == world.pdb.companies.count_documents({}) and {r["product"] for r in only["rows"]} == {"pre-sale"}
    assert {r["state"] for r in admin.ok("GET", "/companies", params={"state": "choose"})["rows"]} == {"choose"}

    row = find(admin, acme.record["name"])
    assert row["owner"] == {"name": "Olivia Owner", "phone": acme.owner.user["phone"], "email": None}
    assert row["plan"]["key"] == "business" and row["plan"]["status"] == "trial" and row["plan"]["days_left"] == 30
    users = world.pdb.users.count_documents({"company_id": acme.record["company_id"]})
    assert row["address"] == f"/pre-sale/{acme.record['slug']}" and row["users"] == users and row["items"] is not None
    # Found by the owner's phone number too, however it is written
    phone = acme.owner.user["phone"]
    for text in (phone, f"+91 {phone[:5]} {phone[5:]}"):
        assert [r["company_id"] for r in admin.ok("GET", "/companies", params={"search": text})["rows"]] == [acme.record["company_id"]]
    assert "password_hash" not in admin.call("GET", "/companies").text
    assert admin.call("GET", "/companies/pre-sale/cmp_nothere").status_code == 404
    assert admin.call("GET", f"/companies/erp/{row['company_id']}").status_code == 404  # another product's company


def test_admin_changes_a_company(world, admin):
    owner, business, phone = world.signup(plan=None)
    row = find(admin, business)
    assert row["state"] == "choose"
    url = address(row)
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
    assert admin.call("PATCH", "/companies/pre-sale/cmp_nothere", {"active": True}).status_code == 404


def test_notes_and_history_of_a_company(world, admin):
    _, business, _ = world.signup()
    url = address(find(admin, business))
    admin.ok("POST", f"{url}/notes", {"text": "Called: will pay on Monday"})
    admin.ok("PATCH", url, {"extend_days": 3})
    d = admin.ok("GET", url)
    assert [(n["text"], n["admin_name"]) for n in d["notes"]] == [("Called: will pay on Monday", "Drawlead Boss")]
    assert len(d["activity"]) == 1 and "trial ends on" in d["activity"][0]["text"] and d["payments"] == []
    assert [p["key"] for p in d["plans"]] == ["starter", "growth", "business"]
    assert admin.call("POST", f"{url}/notes", {"text": "  "}).status_code == 422


# ---------- the users of a company ----------

def test_admin_manages_the_users_of_a_company(world, admin):
    owner, business, phone = world.signup(plan="starter")  # 3 active logins
    url = f"{address(find(admin, business))}/users"
    before = admin.ok("GET", url)
    assert before["limit"] == 3 and [(u["login"], u["owner"], u["active"]) for u in before["rows"]] == [(phone, True, True)]
    assert "password_hash" not in admin.call("GET", url).text

    made = admin.ok("POST", url, {"name": "Priya Sales", "email": f"Priya@{phone}.example.com", "phone": "9876543210",
                                  "role": "sales_executive"})
    assert made["user"]["role_name"] == "Sales Executive" and made["user"]["login"] == f"priya@{phone}.example.com"
    priya = world.login(made["user"]["login"], made["password"])
    assert priya.user["must_change_password"]
    assert any(a["user_name"] == "Drawlead" for a in owner.ok("GET", "/audit")["rows"])  # the company sees who did it

    one = f"{url}/{made['user']['user_id']}"
    changed = admin.ok("PATCH", one, {"name": "Priya S", "role": "sales_manager"})
    assert (changed["name"], changed["role"]) == ("Priya S", "sales_manager")
    assert priya.call("GET", "/auth/me").status_code == 401  # a new role: sign in again

    again = admin.ok("POST", f"{one}/password")
    reset_limits()
    assert world.nobody.call("POST", "/auth/login", {"login": made["user"]["login"], "password": made["password"]}).status_code == 401
    priya = world.login(made["user"]["login"], again["password"])
    assert admin.ok("POST", f"{one}/sign-out")["ended"] >= 1
    assert priya.call("GET", "/auth/me").status_code == 401

    assert admin.ok("PATCH", one, {"active": False})["active"] is False
    reset_limits()
    assert world.nobody.call("POST", "/auth/login", {"login": made["user"]["login"], "password": again["password"]}).status_code == 401
    assert owner.call("GET", "/auth/me").status_code == 200

    # The plan's limit, one login per email, and real roles hold here too
    body = lambda n, **more: {"name": f"Person {n}", "email": f"p{n}@{phone}.example.com", "role": "accountant", **more}  # noqa: E731
    admin.ok("POST", url, body(1))
    assert admin.call("POST", url, body(1)).status_code in (403, 409)
    admin.ok("POST", url, body(2))
    refused = admin.call("POST", url, body(3))
    assert refused.status_code == 403 and "3 active logins" in refused.json()["detail"]
    assert admin.call("PATCH", one, {"active": True}).status_code == 403
    assert admin.call("PATCH", one, {"role": "super_admin"}).status_code == 400
    assert admin.call("POST", url, body(4, email="not an email")).status_code == 400
    assert admin.call("PATCH", f"{url}/usr_nothere", {"name": "Nobody"}).status_code == 404


def test_a_company_keeps_its_last_owner(world, admin):
    _, business, _ = world.signup()
    url = f"{address(find(admin, business))}/users"
    owner = admin.ok("GET", url)["rows"][0]
    for change in ({"active": False}, {"role": "accountant"}):
        r = admin.call("PATCH", f"{url}/{owner['user_id']}", change)
        assert r.status_code == 409 and "only active Business Owner" in r.json()["detail"]
    admin.ok("POST", url, {"name": "Second Owner", "email": f"second@{owner['phone']}.example.com", "role": "business_owner"})
    assert admin.ok("PATCH", f"{url}/{owner['user_id']}", {"active": False})["active"] is False


def test_a_user_is_only_found_in_their_own_company(world, admin, acme, zeta):
    other = f"/companies/pre-sale/{zeta.record['company_id']}/users/{acme.seller.id}"
    assert admin.call("PATCH", other, {"active": False}).status_code == 404
    for action in ("password", "sign-out"):
        assert admin.call("POST", f"{other}/{action}").status_code == 404
    acme.seller.ok("GET", "/auth/me")


def test_search_people_of_all_companies(world, admin, acme):
    found = admin.ok("GET", "/users", params={"search": acme.seller.user["email"]})
    assert [(u["user_id"], u["company"]["company_id"], u["company"]["product"]) for u in found["rows"]] == \
        [(acme.seller.id, acme.record["company_id"], "pre-sale")] and not found["more"]
    everyone = admin.call("GET", "/users")
    assert everyone.status_code == 200 and "password_hash" not in everyone.text and len(everyone.json()["rows"]) > 5


def test_client_relations_companies_work_the_same_way(world, admin):
    reset_limits()
    world.client.cookies.clear()
    r = world.client.post("/api/client-relations/signup", json={"name": "Carl Client", "phone": "8111111111",
                                                                "business_name": "Carl Homes", "password": PASSWORD})
    assert r.status_code == 200, r.text
    row = find(admin, "Carl Homes")
    assert row["product"] == "cre" and row["state"] == "choose"
    url = address(row)
    admin.ok("PATCH", url, {"plan": "growth"})
    made = admin.ok("POST", f"{url}/users", {"name": "Cara Executive", "email": "cara@carl.example.com", "role": "cre_executive"})
    one = f"{url}/users/{made['user']['user_id']}"
    assert admin.ok("PATCH", one, {"role": "cre_manager", "phone": "9000011111"})["role_name"] == "CRE Manager"
    assert admin.ok("POST", f"{one}/password")["password"] != made["password"]
    assert admin.call("PATCH", one, {"role": "sales_executive"}).status_code == 400  # a role of another product
    paid = admin.ok("POST", f"{url}/payments", {"amount": 2499})
    assert find(admin, "Carl Homes")["state"] == "paid" and find(admin, "Carl Homes")["paid_until"] == paid["paid_until"]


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
