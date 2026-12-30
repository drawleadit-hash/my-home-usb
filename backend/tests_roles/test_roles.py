"""
One login, several roles (core/roles.py).

    cd backend
    pip install mongomock-motor httpx pytest
    python -m pytest tests_roles -q

Runs the real routes on an in-memory database; needs no server and no MongoDB.
"""
import ast
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.environ.update({"MONGO_URL": "mongodb://127.0.0.1:1", "DB_NAME": "roles_test", "RESEND_API_KEY": "", "SECRET_KEY": "x" * 40})

import motor.motor_asyncio as motor_asyncio  # noqa: E402
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

motor_asyncio.AsyncIOMotorClient = AsyncMongoMockClient
motor_asyncio.AsyncIOMotorGridFSBucket = lambda *a, **k: None

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core.database import db  # noqa: E402
from core.models import User, UserRole  # noqa: E402
from core.roles import clean_extra_roles, holding, roles_of  # noqa: E402
from routes import auth, crm, financial, operations, procurement, projects, site_ops, slots  # noqa: E402

app = FastAPI()
# Same order as server.py matters only for duplicate paths, which these tests avoid.
for module in (auth, projects, crm, financial, operations, procurement, site_ops, slots):
    app.include_router(module.router, prefix="/api")
http = TestClient(app)

NOW = datetime.now(timezone.utc)


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def make_user(role, *extras, uid=None):
    uid = uid or "u_" + "_".join([role, *extras])
    run(db.users.insert_one({
        "user_id": uid, "email": f"{uid}@example.com", "name": uid, "role": role,
        "extra_roles": list(extras), "is_active": True, "created_at": NOW.isoformat(),
    }))
    run(db.user_sessions.insert_one({
        "session_token": f"session-token-{uid}", "user_id": uid, "expires_at": (NOW + timedelta(days=1)).isoformat(),
    }))
    return {"Authorization": f"Bearer session-token-{uid}"}


@pytest.fixture(autouse=True)
def clean_db():
    for name in ("users", "user_sessions", "projects", "leads", "petty_cash", "project_work_orders", "user_invitations"):
        run(db[name].delete_many({}))


def user(role, *extras):
    return User(user_id="u", email="u@example.com", name="U", role=role, extra_roles=extras, created_at=NOW)


# ---------- how a role compares ----------

def test_one_role_is_still_the_plain_enum():
    u = user("planning")
    assert type(u.role) is UserRole and u.role == UserRole.PLANNING
    assert u.model_dump()["role"] == "planning" and u.extra_roles == []


def test_extra_roles_pass_every_kind_of_check():
    u = user("planning", "procurement")
    for held in ("planning", "procurement", UserRole.PLANNING, UserRole.PROCUREMENT):
        assert u.role == held and held == u.role and not u.role != held
        assert u.role in [held] and u.role in (held, "sales") and u.role not in ["sales", UserRole.CRE]
    assert u.role != UserRole.SUPER_ADMIN and u.role not in [UserRole.SUPER_ADMIN, "hr"]
    assert u.role.value == "planning"


def test_single_roles_never_combine_even_if_stored():
    assert user("general_manager", "accountant").extra_roles == []
    assert user("planning", "super_admin", "client", "sales").extra_roles == ["sales"]
    assert clean_extra_roles("planning", ["planning", "sales", "sales"]) == ["sales"]


def test_limited_to():
    assert user("sales").limited_to("sales", wider=["cre"])
    assert not user("sales", "cre").limited_to("sales", wider=["cre"])
    assert user("sales", "hr").limited_to("sales", wider=["cre"])  # HR shows no more leads
    assert not user("site_engineer", "hr").limited_to("site_engineer")
    assert not user("hr").limited_to("sales")


def test_no_route_looks_up_user_role_in_a_set_or_dict():
    """Those compare by hash and would only find the main role."""
    bad = []
    for path in [*(BACKEND / "routes").glob("*.py"), *(BACKEND / "core").glob("*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for scope in [tree, *[n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]]:
            sets = {
                n.targets[0].id for n in ast.walk(scope)
                if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and isinstance(n.value, (ast.Set, ast.Dict))
            } if scope is not tree else {
                n.targets[0].id for n in tree.body
                if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and isinstance(n.value, (ast.Set, ast.Dict))
            }
            for n in ast.walk(scope):
                is_role = lambda x: isinstance(x, ast.Attribute) and x.attr == "role" and getattr(x.value, "id", "") in ("user", "current_user")
                if isinstance(n, ast.Compare) and is_role(n.left) and isinstance(n.ops[0], (ast.In, ast.NotIn)):
                    c = n.comparators[0]
                    if isinstance(c, (ast.Set, ast.Dict)) or getattr(c, "id", None) in sets:
                        bad.append(f"{path.name}:{n.lineno}")
                if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "get" and n.args and is_role(n.args[0]):
                    bad.append(f"{path.name}:{n.lineno}")
    assert not bad


# ---------- giving roles ----------

def test_super_admin_gives_and_removes_extra_roles():
    admin, person = make_user("super_admin"), make_user("planning", uid="amit")
    five = ["procurement", "site_engineer", "hr", "sales", "accountant"]
    r = http.patch("/api/users/amit", headers=admin, json={"role": "planning", "extra_roles": five})
    assert r.status_code == 200 and r.json()["extra_roles"] == five
    me = http.get("/api/auth/me", headers=person).json()
    assert me["role"] == "planning" and me["extra_roles"] == five
    r = http.patch("/api/users/amit", headers=admin, json={"role": "planning", "extra_roles": []})
    assert r.json()["extra_roles"] == []


@pytest.mark.parametrize("role, extras", [
    ("planning", ["super_admin"]), ("planning", ["client"]), ("general_manager", ["sales"]), ("vendor", ["sales"]),
    ("planning", ["not_a_role"]),
    ("planning", ["procurement", "site_engineer", "hr", "sales", "accountant", "cre"]),  # six
])
def test_choices_that_are_refused(role, extras):
    admin = make_user("super_admin")
    make_user("planning", uid="amit")
    r = http.patch("/api/users/amit", headers=admin, json={"role": role, "extra_roles": extras})
    assert r.status_code == 400, r.text
    assert run(db.users.find_one({"user_id": "amit"}))["extra_roles"] == []


def test_nobody_can_give_themselves_roles():
    person = make_user("hr", uid="hr1")
    http.patch("/api/users/hr1", headers=person, json={"name": "New", "extra_roles": ["accountant"]})
    http.patch("/api/hr/users/hr1/update-role", headers=person, json={"name": "New", "extra_roles": ["accountant"]})
    assert run(db.users.find_one({"user_id": "hr1"}))["extra_roles"] == []


def test_moving_to_a_single_role_drops_the_extras():
    admin = make_user("super_admin")
    make_user("planning", "sales", uid="amit")
    http.patch("/api/users/amit", headers=admin, json={"role": "general_manager"})
    assert run(db.users.find_one({"user_id": "amit"}))["extra_roles"] == []


def test_invite_with_extra_roles():
    admin = make_user("super_admin")
    r = http.post("/api/auth/invite-user", headers=admin, json={"email": "n@example.com", "role": "sales", "extra_roles": ["pre_sales"]})
    assert r.status_code == 200, r.text
    assert run(db.users.find_one({"email": "n@example.com"}))["extra_roles"] == ["pre_sales"]


# ---------- using them together ----------

def test_both_roles_open_their_own_boards():
    both, one = make_user("planning", "procurement"), make_user("planning")
    assert http.get("/api/procurement/transit", headers=both).status_code == 200
    assert http.get("/api/procurement/transit", headers=one).status_code == 403
    assert http.get("/api/planning/dlr-dpr-summary", headers=both).status_code == 200


def test_project_list_is_the_two_roles_together():
    run(db.projects.insert_many([
        {"project_id": "p1", "name": "CRE one", "team": {"cre": "u_cre_planning_person"}},
        {"project_id": "p2", "name": "Planning one", "assigned_planning_person_id": "u_cre_planning_person"},
        {"project_id": "p3", "name": "Someone else's"},
        {"project_id": "p4", "name": "CRE only", "team": {"cre": "u_cre"}},
    ]))
    def ids(headers):
        r = http.get("/api/projects", headers=headers)
        assert r.status_code == 200, r.text
        return {p["project_id"] for p in r.json()}
    assert ids(make_user("cre", "planning_person")) == {"p1", "p2"}
    assert ids(make_user("cre")) == {"p4"}
    assert ids(make_user("cre", "planning")) == {"p1", "p2", "p3", "p4"}


def test_opening_a_project_needs_only_one_role_to_allow_it():
    doc = {"project_id": "p", "assigned_planning_person_id": "u"}
    run(projects._assert_can_view_project(doc, user("cre", "planning_person")))
    run(projects._assert_can_view_project(doc, user("cre", "accountant")))
    for blocked in (user("cre"), user("site_engineer", "cre")):
        with pytest.raises(Exception) as e:
            run(projects._assert_can_view_project(doc, blocked))
        assert e.value.status_code == 403


def test_sales_sees_own_leads_unless_a_wider_role_is_held():
    run(db.leads.insert_many([{"lead_id": f"l{i}", "stage_type": "sales", "assigned_to": who} for i, who in enumerate(["u_sales", "x", "x"])]))
    def total(headers):
        return http.get("/api/crm/sales/dashboard", headers=headers).json()["total_leads"]
    assert total(make_user("sales")) == 1
    assert total(make_user("hr", "sales", uid="x")) == 2
    assert total(make_user("sales", "cre")) == 3


def test_lookups_find_people_by_extra_role():
    make_user("planning", "accountant")
    make_user("accountant")
    found = run(db.users.find(holding("accountant")).to_list(10))
    assert {u["user_id"] for u in found} == {"u_planning_accountant", "u_accountant"}
    assert roles_of(found[0]) == "accountant" and roles_of(found[1]) == "accountant"
    admin = make_user("super_admin")
    r = http.get("/api/users/by-role/accountant", headers=admin)
    assert len(r.json()) == 2


def test_work_order_stage_is_approved_with_the_role_that_fits():
    run(db.project_work_orders.insert_one({
        "work_order_id": "w", "project_id": "p", "stages": [
            {"stage_id": "s", "amount": 100, "payment_requests": [{"request_id": "r", "status": "requested", "amount": 100}]},
        ],
    }))
    url = "/api/projects/p/work-orders/w/stages/s/approve"
    status = lambda: run(db.project_work_orders.find_one({}))["stages"][0]["payment_requests"][0]["status"]
    assert http.patch(url, headers=make_user("hr", "sales"), json={"action": "approve"}).status_code == 403
    r = http.patch(url, headers=make_user("hr", "project_manager"), json={"action": "approve"})
    assert r.status_code == 200, r.text
    assert status() == "pm_approved"


def test_associate_pm_still_cannot_review_own_petty_cash():
    run(db.petty_cash.insert_one({"petty_cash_id": "pc", "requested_by": "me", "status": "requested"}))
    me = make_user("site_engineer", "associate_pm", uid="me")
    assert http.patch("/api/pm/petty-cash/pc/approve", headers=me, json={}).status_code == 403


def test_audit_rows_store_a_plain_role():
    """MongoDB cannot store a HeldRoles, so routes save `user.role.value`."""
    for path in (BACKEND / "routes").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Dict):
                for v in n.values:
                    if isinstance(v, ast.Attribute) and v.attr == "role" and getattr(v.value, "id", "") in ("user", "current_user"):
                        pytest.fail(f"{path.name}:{v.lineno} stores user.role")


# ---------- an admin sets the password ----------

def sign_in(email, password):
    from security import rate_limiter
    rate_limiter.login_attempts.clear()
    return http.post("/api/auth/login", json={"email": email, "password": password})


def test_admin_sets_a_password_and_the_person_signs_in():
    boss, person = make_user("super_admin", uid="pw_boss"), make_user("pre_sales", "sales", uid="pw_person")
    listed = lambda: next(u for u in http.get("/api/users", headers=boss).json() if u["user_id"] == "pw_person")
    assert listed()["has_password"] is False
    assert sign_in("pw_person@example.com", "Site-pass-1").status_code == 401

    patch = lambda who, **body: http.patch("/api/users/pw_person", headers=who, json=body)
    assert patch(boss, password="short").status_code == 400
    saved = patch(boss, name="Santhosh", password="Site-pass-1")
    assert saved.status_code == 200 and "password_hash" not in saved.json()
    assert listed()["has_password"] is True and "password_hash" not in listed()
    assert http.get("/api/auth/me", headers=person).status_code == 401  # signed out by the new password
    assert sign_in("pw_person@example.com", "Site-pass-1").json()["name"] == "Santhosh"

    patch(boss, name="Santhosh K")  # no password sent: it stays
    assert sign_in("PW_Person@example.com", "Site-pass-1").status_code == 200
    assert "Site-pass-1" not in str(run(db.audit_logs.find({}).to_list(None)))
    assert "$2b$" not in str(run(db.audit_logs.find({}).to_list(None)))


def test_only_the_admin_sets_a_password_this_way():
    make_user("super_admin", uid="pw_boss2")
    person = make_user("sales", uid="pw_self")
    assert http.patch("/api/users/pw_boss2", headers=person, json={"password": "Taken-over-1"}).status_code == 403
    http.patch("/api/users/pw_self", headers=person, json={"password": "Without-old-1"})
    assert not run(db.users.find_one({"user_id": "pw_self"})).get("password_hash")


def test_a_new_user_with_a_password_needs_no_invitation():
    boss = make_user("super_admin", uid="pw_boss3")
    add = lambda **body: http.post("/api/auth/invite-user", headers=boss, json={"role": "sales", "name": "New", **body})
    assert add(email="weak@example.com", password="short").status_code == 400
    assert not run(db.users.find_one({"email": "weak@example.com"}))
    assert add(email="New.One@example.com", password="Site-pass-2").json()["password_set"] is True
    assert sign_in("new.one@example.com", "Site-pass-2").status_code == 200
    assert not run(db.user_invitations.find_one({"email": "new.one@example.com"}))

    add(email="later@example.com")  # invited first, then the admin sets the password
    uid = run(db.users.find_one({"email": "later@example.com"}))["user_id"]
    assert http.patch(f"/api/users/{uid}", headers=boss, json={"password": "Site-pass-3"}).status_code == 200
    assert run(db.users.find_one({"user_id": uid}))["status"] == "active"
    assert run(db.user_invitations.find_one({"email": "later@example.com"}))["status"] == "accepted"
    assert sign_in("later@example.com", "Site-pass-3").status_code == 200


# ---------- HR Portal > Users ----------

def hr_edit(who, uid, **body):
    return http.patch(f"/api/hr/users/{uid}/update-role", headers=who, json=body)


def hr_add(who, **body):
    return http.post("/api/hr/users/create", headers=who, json={"name": "New", "role": "sales", **body})


def test_hr_adds_a_user_with_everything_the_form_asks():
    hr = make_user("hr", uid="hr1")
    r = hr_add(hr, email="Full.User@example.com", role="planning", extra_roles=["sales"], phone="9876543210", department="Planning",
               password="Site-pass-1", confirm_password="Site-pass-1")
    assert r.status_code == 200, r.text
    assert r.json()["password_set"] is True and "password_hash" not in r.json()
    saved = run(db.users.find_one({"email": "full.user@example.com"}))
    assert (saved["role"], saved["extra_roles"], saved["phone"], saved["department"]) == ("planning", ["sales"], "9876543210", "Planning")
    assert sign_in("full.user@example.com", "Site-pass-1").status_code == 200


def test_hr_adds_a_user_without_a_password_and_they_are_invited():
    hr = make_user("hr", uid="hr1")
    r = hr_add(hr, email="later@example.com", phone="9876543211")
    assert r.status_code == 200 and r.json()["password_set"] is False and r.json()["email_sent"] is False
    token = run(db.user_invitations.find_one({"email": "later@example.com"}))["invitation_token"]
    r = http.post("/api/auth/setup-password", json={"token": token, "name": "Later", "password": "Site-pass-2", "confirm_password": "Site-pass-2"})
    assert r.status_code == 200, r.text
    assert run(db.users.find_one({"email": "later@example.com"}))["phone"] == "9876543211"
    assert sign_in("later@example.com", "Site-pass-2").status_code == 200


def test_what_the_add_form_refuses():
    hr = make_user("hr", uid="hr1")
    for body in ({"password": "Site-pass-1"}, {"password": "Site-pass-1", "confirm_password": "other"}, {"password": "short", "confirm_password": "short"},
                 {"role": "not_a_role"}, {"role": ""}, {"extra_roles": ["client"]}, {"email": "hr1@example.com"}):
        r = hr_add(hr, **{"email": "bad@example.com", **body})
        assert r.status_code == 400, (body, r.text)
    assert not run(db.users.find_one({"email": "bad@example.com"}))


@pytest.mark.parametrize("role", ["super_admin", "general_manager", "hr"])
def test_hr_cannot_give_the_protected_roles(role):
    hr, boss = make_user("hr", uid="hr1"), make_user("super_admin", uid="boss")
    make_user("sales", uid="amit")
    assert hr_add(hr, email="x@example.com", role=role).status_code == 403
    assert hr_edit(hr, "amit", role=role).status_code == 403
    if role == "hr":  # as an extra role either
        assert hr_add(hr, email="x@example.com", extra_roles=["hr"]).status_code == 403
        assert hr_edit(hr, "amit", role="sales", extra_roles=["hr"]).status_code == 403
        assert hr_edit(hr, "amit", extra_roles=["hr"]).status_code == 403
    assert run(db.users.find_one({"user_id": "amit"}))["role"] == "sales"
    assert hr_add(boss, email="x@example.com", role=role).status_code == 200


@pytest.mark.parametrize("role", ["super_admin", "general_manager"])
def test_hr_cannot_touch_the_top_logins(role):
    make_user(role, uid="top")
    for hr in (make_user("hr", uid="hr1"), make_user("sales", "hr", uid="hr2")):  # HR as main or extra role
        assert hr_edit(hr, "top", name="Changed").status_code == 403
        assert hr_edit(hr, "top", email="mine@example.com").status_code == 403
        assert http.post("/api/hr/users/top/reset-password", headers=hr, json={"new_password": "Taken-over-1"}).status_code == 403
    assert run(db.users.find_one({"user_id": "top"}))["name"] == "top"


def test_hr_edits_roles_and_details_of_others_but_not_their_own_roles():
    hr = make_user("hr", uid="hr1")
    make_user("sales", uid="amit")
    r = hr_edit(hr, "amit", role="planning", extra_roles=["sales", "cre"], name="Amit", department="Planning", phone="9000000001", is_active=True)
    assert r.status_code == 200, r.text
    saved = run(db.users.find_one({"user_id": "amit"}))
    assert (saved["role"], saved["extra_roles"], saved["department"]) == ("planning", ["sales", "cre"], "Planning")
    assert hr_edit(hr, "amit", role="planning", extra_roles=["client"]).status_code == 400

    assert hr_edit(hr, "hr1", role="hr", extra_roles=["accountant"]).status_code == 403
    assert hr_edit(hr, "hr1", role="accountant").status_code == 403
    assert hr_edit(hr, "hr1", role="hr", extra_roles=[], name="Hema").status_code == 200
    assert run(db.users.find_one({"user_id": "hr1"}))["name"] == "Hema"


def test_hr_edits_someone_who_already_has_the_hr_role():
    hr = make_user("hr", uid="hr1")
    make_user("sales", "hr", uid="amit")
    assert hr_edit(hr, "amit", role="sales", extra_roles=["hr", "cre"]).status_code == 200


def test_password_set_in_the_hr_portal_signs_the_person_out():
    hr, person = make_user("hr", uid="hr1"), make_user("sales", uid="amit")
    reset = lambda pw: http.post("/api/hr/users/amit/reset-password", headers=hr, json={"new_password": pw})
    assert reset("seven77").status_code == 400
    assert http.get("/api/auth/me", headers=person).status_code == 200
    assert reset("Site-pass-9").status_code == 200
    assert http.get("/api/auth/me", headers=person).status_code == 401
    assert sign_in("amit@example.com", "Site-pass-9").status_code == 200
    listed = next(u for u in http.get("/api/hr/users", headers=hr).json() if u["user_id"] == "amit")
    assert listed["has_password"] is True and "password_hash" not in listed


def test_hr_user_list_has_no_secrets_and_only_the_admin_deletes():
    hr, boss = make_user("hr", uid="hr1"), make_user("super_admin", uid="boss")
    make_user("sales", uid="amit")
    run(db.users.update_one({"user_id": "boss"}, {"$set": {"totp_secret": "SECRET", "totp_secret_pending": "SECRET"}}))
    assert "SECRET" not in http.get("/api/hr/users", headers=hr).text
    assert http.delete("/api/hr/users/amit", headers=hr).status_code == 403
    assert http.delete("/api/hr/users/amit", headers=boss).status_code == 200
    assert not run(db.users.find_one({"user_id": "amit"}))


def test_other_roles_stay_out_of_the_hr_users():
    sales = make_user("sales", uid="s1")
    make_user("cre", uid="amit")
    assert http.get("/api/hr/users", headers=sales).status_code == 403
    assert hr_add(sales, email="x@example.com").status_code == 403
    assert hr_edit(sales, "amit", name="X").status_code == 403
