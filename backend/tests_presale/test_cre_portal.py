"""The Client Portal of Client Relations (backend/cre/portal.py): invitations, client logins kept
apart from team logins, what a client may see, and the answers a client gives."""
import re
import uuid

import pytest

from tests_presale.conftest import PASSWORD, reset_limits

CRE = "/api/client-relations"
_phone = iter(range(7000000001, 7999999999))


class Caller:
    """Calls Client Relations as a team member (cookie cre_session) or a client (cookie cre_client)."""

    def __init__(self, client, cookie=None, token=None):
        self.client, self.cookie, self.token = client, cookie, token

    def call(self, method, path, json=None):
        self.client.cookies.clear()
        headers = {"cookie": f"{self.cookie}={self.token}"} if self.token else {}
        return self.client.request(method, f"{CRE}{path}", json=json, headers=headers)

    def ok(self, method, path, json=None):
        r = self.call(method, path, json)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:500]}"
        return r.json()

    def refused(self, status, method, path, json=None):
        r = self.call(method, path, json)
        assert r.status_code == status, f"{method} {path}: expected {status}, got {r.status_code} {r.text[:300]}"
        return r.json().get("detail")


class CreCompany:
    """A Client Relations company through the real sign-up, with a CRE executive, a planner and a manager."""

    def __init__(self, world):
        self.world, self.http = world, world.client
        reset_limits()
        self.name = f"Builder {uuid.uuid4().hex[:8]}"
        r = self.http.post(f"{CRE}/signup", json={"name": "Owen Owner", "phone": str(next(_phone)), "business_name": self.name,
                                                  "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.owner = Caller(self.http, "cre_session", r.cookies["cre_session"])
        self.owner.ok("POST", "/plan", {"plan": "business"})
        self.executive = self.add("cre_executive", "Cara Executive")
        self.planner = self.add("planning", "Pia Planner")
        self.manager = self.add("cre_manager", "Mani Manager")
        record = world.mongo[self._platform()].companies.find_one({"name": self.name})
        self.db = world.mongo[record["db_name"]]

    @staticmethod
    def _platform():
        from tests_presale.conftest import CRE_DB
        return CRE_DB

    def add(self, role, name):
        email = f"{role}.{uuid.uuid4().hex[:6]}@example.com"
        made = self.owner.ok("POST", "/users", {"name": name, "email": email, "role": role})
        first = self.login(email, made["password"])
        first.ok("POST", "/auth/password", {"current_password": made["password"], "new_password": PASSWORD})
        return self.login(email)

    def login(self, email, password=PASSWORD):
        reset_limits()
        r = self.http.post(f"{CRE}/auth/login", json={"login": email, "password": password})
        assert r.status_code == 200, r.text
        return Caller(self.http, "cre_session", r.cookies["cre_session"])

    def project(self, email=None, value=5000000):
        email = email or f"client.{uuid.uuid4().hex[:6]}@example.com"
        made = self.executive.ok("POST", "/projects", {
            "name": "Villa at Adyar", "client_name": "Kavya Client", "client_phone": "9840012345", "client_email": email,
            "location": "Chennai", "total_value": value, "notes": "Internal: client negotiates hard"})
        return made["project_id"], email

    def invite(self, project_id, by=None):
        """Gives access, then chooses the client's password from the invitation link: the signed-in client."""
        data = (by or self.executive).ok("POST", f"/projects/{project_id}/portal", {})
        token = re.search(r"token=([\w-]+)", data["invite_url"]).group(1)
        reset_limits()
        r = self.http.post(f"{CRE}/portal/auth/set-password", json={"token": token, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return Caller(self.http, "cre_client", r.cookies["cre_client"]), data


def client_login(world, email, password=PASSWORD):
    reset_limits()
    r = world.client.post(f"{CRE}/portal/auth/login", json={"email": email, "password": password})
    return r, (Caller(world.client, "cre_client", r.cookies.get("cre_client")) if r.status_code == 200 else None)


@pytest.fixture(scope="module")
def builder(world):
    return CreCompany(world)


@pytest.fixture(scope="module")
def other_builder(world):
    return CreCompany(world)


def test_invitation_by_email_and_sign_in(world, builder):
    project_id, email = builder.project()
    first = builder.executive.ok("POST", f"/projects/{project_id}/portal", {})
    assert first["has_access"] and not first["client"]["activated"] and first["emailed"]
    assert first["invite_url"].startswith("http://testserver/client-relations/portal/set-password?token=")
    assert first["invite_url"] in world.mail(email)

    token = re.search(r"token=([\w-]+)", first["invite_url"]).group(1)
    link = world.nobody.client.get(f"{CRE}/portal/auth/link", params={"token": token}).json()
    assert link == {"name": "Kavya Client", "email": email, "company": builder.name, "kind": "invite"}

    # Sending it again replaces the first link.
    again = builder.executive.ok("POST", f"/projects/{project_id}/portal", {})
    new_token = re.search(r"token=([\w-]+)", again["invite_url"]).group(1)
    assert world.client.post(f"{CRE}/portal/auth/set-password", json={"token": token, "password": PASSWORD}).status_code == 400
    assert world.client.post(f"{CRE}/portal/auth/set-password", json={"token": new_token, "password": "short"}).status_code == 400
    r = world.client.post(f"{CRE}/portal/auth/set-password", json={"token": new_token, "password": PASSWORD})
    assert r.status_code == 200 and r.cookies.get("cre_client")
    # A link works once.
    assert world.client.post(f"{CRE}/portal/auth/set-password", json={"token": new_token, "password": PASSWORD}).status_code == 400

    r, me = client_login(world, email)
    assert r.status_code == 200
    data = me.ok("GET", "/portal/auth/me")
    assert data["client"]["email"] == email and data["company"]["name"] == builder.name
    assert [p["project_id"] for p in data["projects"]] == [project_id]
    assert client_login(world, email, "Wrong-pass-123")[0].status_code == 401
    assert client_login(world, "nobody@example.com")[0].status_code == 401

    status = builder.executive.ok("GET", f"/projects/{project_id}/portal")
    assert status["client"]["activated"] and status["client"]["last_login_at"]
    # A client who already has a password gets no new link.
    assert builder.executive.ok("POST", f"/projects/{project_id}/portal", {})["invite_url"] is None


def test_client_and_team_logins_are_kept_apart(world, builder):
    project_id, _ = builder.project()
    client, _ = builder.invite(project_id)
    as_team = Caller(world.client, "cre_session", client.token)
    as_team.refused(401, "GET", "/auth/me")
    as_team.refused(401, "GET", "/projects")
    team_as_client = Caller(world.client, "cre_client", builder.owner.token)
    team_as_client.refused(401, "GET", "/portal/auth/me")
    # Only people who may change projects give access.
    accountant = builder.add("accountant", "Anu Accounts")
    accountant.refused(403, "POST", f"/projects/{project_id}/portal", {})
    Caller(world.client).refused(401, "GET", f"/portal/projects/{project_id}")


def test_client_sees_only_their_own_projects_and_no_internal_notes(builder, other_builder):
    mine, email = builder.project()
    client, _ = builder.invite(mine)
    someone_else, _ = builder.project()
    elsewhere, _ = other_builder.project(email=email)  # same email, another company
    client.refused(404, "GET", f"/portal/projects/{someone_else}")
    client.refused(404, "GET", f"/portal/projects/{elsewhere}")

    data = client.ok("GET", f"/portal/projects/{mine}")
    assert data["project"]["name"] == "Villa at Adyar"
    assert "notes" not in data["project"] and "cre_id" not in data["project"]
    assert "client negotiates" not in str(data)
    assert data["contact"]["name"] == "Cara Executive"
    assert data["money"]["value"] == 5000000 and data["money"]["paid"] == 0
    assert len(data["stages"]) == 7 and data["money"]["next"]["name"] == "Booking advance"
    assert data["estimate"] is None  # nothing sent yet


def test_same_email_with_two_builders_signs_in_to_the_matching_one(world, builder, other_builder):
    email = f"two.{uuid.uuid4().hex[:6]}@example.com"
    first, _ = builder.project(email=email)
    second, _ = other_builder.project(email=email)
    builder.invite(first)
    data = other_builder.executive.ok("POST", f"/projects/{second}/portal", {})
    token = re.search(r"token=([\w-]+)", data["invite_url"]).group(1)
    assert world.client.post(f"{CRE}/portal/auth/set-password", json={"token": token, "password": "Other-pass-456"}).status_code == 200
    _, one = client_login(world, email)
    _, two = client_login(world, email, "Other-pass-456")
    assert [p["project_id"] for p in one.ok("GET", "/portal/auth/me")["projects"]] == [first]
    assert [p["project_id"] for p in two.ok("GET", "/portal/auth/me")["projects"]] == [second]


def test_client_answers_an_additional_cost(builder):
    project_id, _ = builder.project()
    client, _ = builder.invite(project_id)
    agree = builder.executive.ok("POST", f"/projects/{project_id}/additions", {"title": "Extra balcony", "amount": 150000})
    decline = builder.executive.ok("POST", f"/projects/{project_id}/additions", {"title": "Granite flooring", "amount": 90000})
    assert client.ok("GET", "/portal/auth/me")["projects"][0]["waiting"] == 2

    assert client.ok("POST", f"/portal/additions/{agree['addition_id']}/answer", {"approved": True})["status"] == "client_approved"
    client.refused(409, "POST", f"/portal/additions/{agree['addition_id']}/answer", {"approved": False})
    client.ok("POST", f"/portal/additions/{decline['addition_id']}/answer", {"approved": False, "note": "Too costly"})
    rows = {a["addition_id"]: a["status"] for a in client.ok("GET", f"/portal/projects/{project_id}")["additions"]}
    assert rows == {agree["addition_id"]: "client_approved", decline["addition_id"]: "declined"}

    # CRE is reminded, approves it, and it becomes a payment stage the client sees.
    reminders = builder.manager.ok("GET", "/reminders")["additions"]
    assert agree["addition_id"] in [a["addition_id"] for a in reminders]
    builder.manager.ok("POST", f"/additions/{agree['addition_id']}/approve", {})
    stages = client.ok("GET", f"/portal/projects/{project_id}")["stages"]
    assert [s["name"] for s in stages if s["extra"]] == ["Additional: Extra balcony"]
    timeline = builder.executive.ok("GET", f"/projects/{project_id}")["activity"]
    assert any(a["text"].startswith("Client agreed to") and a["user_name"] == "Kavya Client (client)" for a in timeline)

    other, _ = builder.project()
    stranger = builder.executive.ok("POST", f"/projects/{other}/additions", {"title": "Not yours", "amount": 1000})
    client.refused(404, "POST", f"/portal/additions/{stranger['addition_id']}/answer", {"approved": True})


def test_client_answers_the_final_estimate(builder):
    project_id, _ = builder.project()
    client, _ = builder.invite(project_id)
    builder.planner.ok("PUT", f"/estimates/{project_id}", {"gst_pct": 18, "items": [
        {"kind": "scope", "description": "Structure", "unit": "sqft", "qty": 2000, "rate": 2000},
        {"kind": "deduction", "description": "Client supplies tiles", "qty": 1, "rate": 100000}]})
    builder.planner.ok("POST", f"/estimates/{project_id}/send", {})
    assert client.ok("GET", f"/portal/projects/{project_id}")["estimate"] == {"status": "in_progress"}
    builder.executive.ok("POST", f"/estimates/{project_id}/send-to-client")

    estimate = client.ok("GET", f"/portal/projects/{project_id}")["estimate"]
    assert estimate["can_answer"] and estimate["totals"]["grand"] == 4602000.0 and len(estimate["items"]) == 2
    assert "reviews" not in estimate and "history" not in estimate
    path = f"/portal/projects/{project_id}/estimate/answer"
    client.refused(409, "POST", path, {"revision": estimate["revision"] + 1, "accept": True})
    client.refused(400, "POST", path, {"revision": estimate["revision"], "accept": False, "text": " "})
    client.ok("POST", path, {"revision": estimate["revision"], "accept": False, "text": "Please add a sump"})
    client.refused(409, "POST", path, {"revision": estimate["revision"], "accept": True})
    assert builder.executive.ok("GET", f"/estimates/{project_id}")["fe"]["status"] == "feedback_received"
    assert any(p["project_id"] == project_id for p in builder.executive.ok("GET", "/reminders")["estimates"])

    # Sent again, the client accepts, and CRE approves it as before.
    builder.executive.ok("POST", f"/estimates/{project_id}/send-to-client")
    client.ok("POST", path, {"revision": estimate["revision"], "accept": True})
    seen = client.ok("GET", f"/portal/projects/{project_id}")["estimate"]
    assert [a["accepted"] for a in seen["answers"]] == [False, True] and not seen["can_answer"]
    builder.executive.ok("POST", f"/estimates/{project_id}/approve")
    after = client.ok("GET", f"/portal/projects/{project_id}")
    assert after["estimate"]["status"] == "approved" and after["money"]["value"] == 4602000.0


def test_sections_switched_off_are_not_shared(world, builder):
    other = CreCompany(world)
    project_id, _ = other.project()
    client, _ = other.invite(project_id)
    addition = other.executive.ok("POST", f"/projects/{project_id}/additions", {"title": "Extra room", "amount": 50000})
    other.db.settings.insert_one({"_id": "workspace", "version": 1, "sections": [
        {"key": "additions", "label": "Additional Costs", "icon": "ClipboardList", "enabled": False},
        {"key": "estimates", "label": "Final Estimate", "icon": "FileText", "enabled": False}]})
    data = client.ok("GET", f"/portal/projects/{project_id}")
    assert "additions" not in data and "estimate" not in data and "additions" not in data["sections"]
    client.refused(403, "POST", f"/portal/additions/{addition['addition_id']}/answer", {"approved": True})
    assert client.ok("GET", "/portal/auth/me")["projects"][0]["waiting"] == 0


def test_taking_access_away_signs_the_client_out(builder):
    project_id, email = builder.project()
    client, _ = builder.invite(project_id)
    builder.executive.ok("DELETE", f"/projects/{project_id}/portal")
    client.refused(401, "GET", "/portal/auth/me")
    assert builder.executive.ok("GET", f"/projects/{project_id}/portal")["has_access"] is False
    # Given back, the same login works again with its password.
    assert builder.executive.ok("POST", f"/projects/{project_id}/portal", {})["invite_url"] is None


def test_forgot_password_sends_a_reset_link(world, builder):
    project_id, email = builder.project()
    builder.invite(project_id)
    reset_limits()
    assert world.client.post(f"{CRE}/portal/auth/forgot", json={"email": email}).json() == {"sent": True}
    token = re.search(r"set-password\?token=([\w-]+)", world.mail(email)).group(1)
    assert world.client.get(f"{CRE}/portal/auth/link", params={"token": token}).json()["kind"] == "reset"
    assert world.client.post(f"{CRE}/portal/auth/set-password", json={"token": token, "password": "New-pass-789"}).status_code == 200
    assert client_login(world, email)[0].status_code == 401
    assert client_login(world, email, "New-pass-789")[0].status_code == 200
    # Unknown emails get the same answer.
    assert world.client.post(f"{CRE}/portal/auth/forgot", json={"email": "nobody@example.com"}).json() == {"sent": True}
