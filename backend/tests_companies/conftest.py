"""
Tests for companies that sign up for the ERP (core/companies.py).

    cd backend
    venv/Scripts/python -m pytest tests_companies -q

They need a MongoDB on this computer (TEST_MONGO_URL, default port 27018) and only
use new databases that they create and delete themselves.
"""
import os
import re
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

MONGO = os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27018")
if not re.match(r"^mongodb://(127\.0\.0\.1|localhost)(:\d+)?/?$", MONGO):
    raise SystemExit("These tests only run on a MongoDB on this computer")

WORK = Path(tempfile.mkdtemp(prefix="company-tests-"))
RUN = uuid.uuid4().hex[:8]
NAMES = {k: f"company_test_{k}_{RUN}" for k in ("erp", "companies", "presale", "admin", "cre")}
os.environ.update({
    "MONGO_URL": MONGO, "DB_NAME": NAMES["erp"], "ERP_COMPANIES_DB_NAME": NAMES["companies"], "PRESALE_DB_NAME": NAMES["presale"],
    "SAAS_ADMIN_DB_NAME": NAMES["admin"], "CRE_DB_NAME": NAMES["cre"], "COMPANY_SIGNUP_OPEN": "true", "PRESALE_SIGNUP_OPEN": "false",
    "SECRET_KEY": "test-only-key-" + "x" * 40, "JWT_SECRET": "", "LOCAL_UPLOAD_DIR": str(WORK / "uploads"), "RESEND_API_KEY": "",
    "DEMO_MODE": "false", "CORS_ORIGINS": "http://testserver", "APP_ENV": "development",
})

import pymongo  # noqa: E402
import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

PASSWORD = "Test-pass-123"
_phones = iter(range(9100000001, 9199999999))


class Person:
    def __init__(self, http, token="", user=None):
        self.http, self.token, self.user = http, token, user or {}

    def call(self, method, path, json=None, **kw):
        self.http.cookies.clear()
        headers = kw.pop("headers", {})
        if self.token:
            headers["cookie"] = f"session_token={self.token}"
        return self.http.request(method, f"/api{path}", json=json, headers=headers, **kw)

    def ok(self, method, path, json=None, **kw):
        r = self.call(method, path, json, **kw)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r.json()

    def refused(self, status, method, path, json=None, **kw):
        r = self.call(method, path, json, **kw)
        assert r.status_code == status, f"{method} {path}: expected {status}, got {r.status_code} {r.text[:300]}"
        return r.json()["detail"]


class World:
    def __init__(self, http):
        self.http, self.mongo = http, pymongo.MongoClient(MONGO)
        self.nobody = Person(http)
        self.companies, self.logins = self.mongo[NAMES["companies"]].companies, self.mongo[NAMES["companies"]].logins
        self.main_db = self.mongo[NAMES["erp"]]

    def signup(self, business=None, **changes):
        tag = uuid.uuid4().hex[:8]
        body = {"name": "Olivia Owner", "phone": str(next(_phones)), "email": f"owner@{tag}.example.com",
                "business_name": business or f"Company {tag}", "password": PASSWORD, **changes}
        r = self.nobody.call("POST", "/auth/signup", body)
        assert r.status_code == 200, r.text
        person = Person(self.http, r.cookies["session_token"], r.json())
        person.body = body
        person.record = self.companies.find_one({"name": body["business_name"]})
        person.db = self.mongo[person.record["db_name"]]
        return person

    def login(self, login, password=PASSWORD):
        r = self.nobody.call("POST", "/auth/login", {"email": login, "password": password})
        assert r.status_code == 200, r.text
        return Person(self.http, r.cookies["session_token"], r.json())


@pytest.fixture(scope="session")
def world():
    from core.database import client as mongo
    from server import app
    mongo._io_loop = None  # the test client starts a loop of its own (see tests_presale/conftest.py)
    with TestClient(app) as http:
        w = World(http)
        yield w
        for company in w.companies.find({}, {"db_name": 1}):
            if re.fullmatch(r"erp_[0-9a-f]{12}", company["db_name"]):
                w.mongo.drop_database(company["db_name"])
        for name in NAMES.values():
            w.mongo.drop_database(name)


@pytest.fixture(scope="session")
def drawlead(world):
    """The Super Admin of the ERP's own database."""
    r = world.nobody.call("POST", "/auth/initial-setup", {
        "company_name": "Main Builders", "admin_name": "Mani Main", "admin_email": "admin@main.example.com",
        "admin_phone": "9000000001", "admin_password": PASSWORD})
    assert r.status_code == 200, r.text
    person = Person(world.http, r.cookies["session_token"], r.json())
    person.db = world.main_db
    return person


@pytest.fixture(autouse=True)
def _fresh_limits():
    from security import rate_limiter
    rate_limiter.requests.clear()
    rate_limiter.login_attempts.clear()


@pytest.fixture(scope="session")
def acme(world, drawlead):
    from security import rate_limiter
    rate_limiter.requests.clear()
    return world.signup("Acme Builders")


@pytest.fixture(scope="session")
def zeta(world, drawlead):
    return world.signup("Zeta Homes")
