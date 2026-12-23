"""ERP CRE Board → Client Logins (routes/projects.py): a CRE creates, resets and switches off the
portal login of any project's client, and the client signs in at /client with it."""
import uuid

import pytest

from tests_presale.conftest import ERP_DB, PASSWORD, reset_limits


def _user(world, role, name):
    from routes.auth import hash_password
    user = {"user_id": f"u_{uuid.uuid4().hex[:8]}", "name": name, "email": f"{role}.{uuid.uuid4().hex[:6]}@example.com",
            "role": role, "password_hash": hash_password(PASSWORD), "is_active": True, "created_at": "2026-12-01T00:00:00+00:00"}
    world.mongo[ERP_DB].users.insert_one(dict(user))
    return user


def _login(world, email, password=PASSWORD, portal=None):
    reset_limits()
    world.client.cookies.clear()
    body = {"email": email, "password": password, **({"portal": portal} if portal else {})}
    return world.client.post("/api/auth/login", json=body)


def _session(world, email, password=PASSWORD):
    """A staff member signed in at /login."""
    r = _login(world, email, password)
    return r.cookies.get("session_token") if r.status_code == 200 else None


def _client_session(world, email, password=PASSWORD):
    """A client signed in at /clientlogin."""
    r = _login(world, email, password, portal="client")
    return r.cookies.get("session_token") if r.status_code == 200 else None


def _call(world, token, method, path, json=None):
    world.client.cookies.clear()
    return world.client.request(method, f"/api{path}", json=json, headers={"cookie": f"session_token={token}"})


def _project(world, cre):
    project = {"project_id": f"p_{uuid.uuid4().hex[:8]}", "name": "Green Villa", "project_code": "PRJ-9", "client_name": "Ravi Client",
               "client_phone": "9840011111", "client_email": "", "status": "active", "team": {"cre": cre["user_id"]},
               "created_by": "someone", "created_at": "2026-12-02T00:00:00+00:00"}
    world.mongo[ERP_DB].projects.insert_one(dict(project))
    return project


@pytest.fixture(scope="module")
def people(world):
    cre = _user(world, "cre", "Anita CRE")
    other_cre = _user(world, "cre", "Bala CRE")
    accountant = _user(world, "accountant", "Asha Accounts")
    return {"cre": (cre, _session(world, cre["email"])), "other": (other_cre, _session(world, other_cre["email"])),
            "accountant": (accountant, _session(world, accountant["email"]))}


def test_cre_creates_resets_and_switches_off_a_client_login(world, people):
    cre, token = people["cre"]
    project = _project(world, cre)
    rows = _call(world, token, "GET", "/cre/client-logins").json()["rows"]
    row = next(r for r in rows if r["project_id"] == project["project_id"])
    assert row["login"] is None and row["client_name"] == "Ravi Client"

    email = f"ravi.{uuid.uuid4().hex[:6]}@example.com"
    r = _call(world, token, "POST", f"/projects/{project['project_id']}/create-client-portal", {"email": email, "password": "first1"})
    assert r.status_code == 200, r.text
    row = next(r for r in _call(world, token, "GET", "/cre/client-logins").json()["rows"] if r["project_id"] == project["project_id"])
    assert row["login"]["email"] == email and row["login"]["is_active"] and row["login"]["created_by_name"] == "Anita CRE"

    client = _client_session(world, email, "first1")
    assert client and _call(world, client, "GET", "/client-portal/my-projects").status_code == 200

    # Reset: the old password stops working.
    assert _call(world, token, "POST", f"/projects/{project['project_id']}/create-client-portal",
                 {"email": email, "password": "second2"}).status_code == 200
    assert _client_session(world, email, "first1") is None
    client = _client_session(world, email, "second2")
    assert client

    # Switched off: signed out at once and cannot sign in; switched on: works again.
    r = _call(world, token, "POST", f"/projects/{project['project_id']}/client-login/active", {"active": False})
    assert r.status_code == 200 and r.json() == {"is_active": False}
    assert _call(world, client, "GET", "/client-portal/my-projects").status_code == 401
    assert _client_session(world, email, "second2") is None
    row = next(r for r in _call(world, token, "GET", "/cre/client-logins").json()["rows"] if r["project_id"] == project["project_id"])
    assert row["login"]["is_active"] is False
    assert _call(world, token, "POST", f"/projects/{project['project_id']}/client-login/active", {"active": True}).status_code == 200
    assert _client_session(world, email, "second2")


def test_every_cre_sees_the_full_project_pool(world, people):
    """As on every CRE Board screen: projects of another CRE, or with no CRE on the team, are listed too."""
    cre, _ = people["cre"]
    _, other_token = people["other"]
    project = _project(world, cre)
    unassigned = {**_project(world, {"user_id": ""}), "team": {}}
    world.mongo[ERP_DB].projects.update_one({"project_id": unassigned["project_id"]}, {"$set": {"team": {}}})
    deleted = _project(world, cre)
    world.mongo[ERP_DB].projects.update_one({"project_id": deleted["project_id"]}, {"$set": {"is_deleted": True}})
    listed = [r["project_id"] for r in _call(world, other_token, "GET", "/cre/client-logins").json()["rows"]]
    assert project["project_id"] in listed and unassigned["project_id"] in listed and deleted["project_id"] not in listed
    r = _call(world, other_token, "POST", f"/projects/{project['project_id']}/create-client-portal",
              {"email": f"x.{uuid.uuid4().hex[:6]}@example.com", "password": "secret1"})
    assert r.status_code == 200, r.text


def test_other_roles_and_bad_requests_are_refused(world, people):
    cre, token = people["cre"]
    _, accountant = people["accountant"]
    project = _project(world, cre)
    assert _call(world, accountant, "GET", "/cre/client-logins").status_code == 403
    assert _call(world, token, "POST", f"/projects/{project['project_id']}/client-login/active", {"active": False}).status_code == 404
    assert _call(world, token, "POST", f"/projects/{project['project_id']}/client-login/active", {"active": "no"}).status_code == 400
    # A team member's email cannot be turned into a client login.
    r = _call(world, token, "POST", f"/projects/{project['project_id']}/create-client-portal", {"email": cre["email"], "password": "secret1"})
    assert r.status_code == 400


def test_client_logins_is_a_cre_menu(world, people):
    _, token = people["cre"]
    keys = [m["key"] for m in _call(world, token, "GET", "/admin/workflow-master/me").json()["menus"]]
    assert "client_logins" in keys


def test_clients_sign_in_only_at_clientlogin_and_staff_only_at_login(world, people):
    cre, token = people["cre"]
    project = _project(world, cre)
    email = f"only.{uuid.uuid4().hex[:6]}@example.com"
    assert _call(world, token, "POST", f"/projects/{project['project_id']}/create-client-portal",
                 {"email": email, "password": "client1"}).status_code == 200
    # /login (no portal, or "staff") refuses a client, and says where to go; no session is made.
    for portal in (None, "staff"):
        r = _login(world, email, "client1", portal=portal)
        assert r.status_code == 403 and "clientlogin" in r.json()["detail"] and not r.cookies.get("session_token")
    assert _login(world, email, "client1", portal="client").status_code == 200
    # /clientlogin refuses staff.
    r = _login(world, cre["email"], portal="client")
    assert r.status_code == 403 and "clients only" in r.json()["detail"] and not r.cookies.get("session_token")
    assert _login(world, cre["email"], portal="staff").status_code == 200
    # A wrong password says nothing about which page the account belongs to.
    assert _login(world, email, "wrong-pass").status_code == 401
    assert _login(world, cre["email"], "wrong-pass", portal="client").status_code == 401
