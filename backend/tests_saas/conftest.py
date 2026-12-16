"""
Tests for the SaaS platform and the HR product.

    cd backend
    venv/Scripts/python -m pytest tests_saas -q

They need a MongoDB on this computer (TEST_MONGO_URL, default port 27018) and only
ever use new databases that they create and delete themselves.
"""
import os
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

MONGO = os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27018")
if not re.match(r"^mongodb://(127\.0\.0\.1|localhost)(:\d+)?/?$", MONGO):
    raise SystemExit("These tests only run on a MongoDB on this computer")

WORK = Path(tempfile.mkdtemp(prefix="saas-tests-"))
PLATFORM_DB = f"saas_test_{uuid.uuid4().hex[:8]}"
# Set before the app is imported. Values already set win over backend/.env.
os.environ.update({
    "MONGO_URL": MONGO, "DB_NAME": "saas_test_unused", "SAAS_MODE": "true", "APP_ENV": "development",
    "PLATFORM_DB_NAME": PLATFORM_DB, "SAAS_BASE_DOMAIN": "hr.test", "SAAS_URL_SCHEME": "http", "SAAS_URL_PORT": "",
    "SECRET_KEY": "test-only-key-" + "x" * 40, "LOCAL_UPLOAD_DIR": str(WORK / "uploads"),
    "MAIL_OUTBOX_DIR": str(WORK / "mail"), "PAYMENT_PROVIDER": "fake", "RESEND_API_KEY": "", "WEB_BUILD_DIR": "",
    "DEMO_MODE": "false", "RAZORPAY_WEBHOOK_SECRET": "", "JWT_SECRET": "",
})

import socket  # noqa: E402

import pymongo  # noqa: E402
import pymongo.monitoring  # noqa: E402
import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

# Nothing in a test may reach the internet.
_connect = socket.socket.connect


def _local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"Tests may not connect to {address[0]}")
    return _connect(self, address)


socket.socket.connect = _local_only


class DatabaseWatch(pymongo.monitoring.CommandListener):
    """Writes down which databases the app really used."""

    def __init__(self):
        self.names = set()

    def started(self, event):
        self.names.add(event.database_name)

    def succeeded(self, event):
        pass

    def failed(self, event):
        pass


WATCH = DatabaseWatch()
pymongo.monitoring.register(WATCH)  # before the app makes its connection

PASSWORD = "Test-pass-123"


class Site:
    """Calls the API on one web address, as one signed-in person (or nobody)."""

    def __init__(self, client, host, token=None):
        self.client, self.host, self.token = client, host, token

    def request(self, method, path, **kw):
        headers = {"host": self.host, **kw.pop("headers", {})}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        self.client.cookies.clear()
        return self.client.request(method, f"http://{self.host}/api{path}", headers=headers, **kw)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.request("POST", path, json=json, **kw)

    def put(self, path, json=None, **kw):
        return self.request("PUT", path, json=json, **kw)

    def patch(self, path, json=None, **kw):
        return self.request("PATCH", path, json=json, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)

    def ok(self, method, path, json=None, **kw):
        if json is not None:
            kw["json"] = json
        r = self.request(method, path, **kw)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:400]}"
        return r.json()

    def login(self, email, password=PASSWORD):
        r = self.post("/auth/login", {"email": email, "password": password})
        assert r.status_code == 200, r.text
        token = r.cookies.get("session_token")
        assert token
        return Site(self.client, self.host, token)


class Company:
    def __init__(self, world, slug, record):
        self.world, self.slug, self.record = world, slug, record
        self.host = f"{slug}.hr.test"
        self.site = Site(world.client, self.host)
        self.owner = self.site.login(record["owner_email"])
        self.db = world.mongo[record["db_name"]]

    def employee(self, name, role=None, **fields):
        """A new employee, and their login when `role` is given."""
        staff = self.owner.ok("POST", "/hr/staff", {"name": name, **fields})
        if not role:
            return staff, None
        email = f"{uuid.uuid4().hex[:8]}@{self.slug}.example.com"
        self.owner.ok("POST", "/hr/users/create", {"email": email, "password": PASSWORD, "confirm_password": PASSWORD,
                                                  "role": role, "staff_id": staff["staff_id"]})
        login = self.site.login(email)
        login.email = email
        return staff, login

    def rules(self, **changes):
        """Change some HR rules."""
        rules = self.owner.ok("GET", "/hr/rules")["rules"]
        fields = ("departments", "designations", "shifts", "default_shift_id", "weekly_offs", "saturday_off_weeks",
                  "holidays", "leave_limits", "require_gps", "payroll", "pf", "esi", "pt")
        return self.owner.ok("PUT", "/hr/rules", {**{k: rules[k] for k in fields}, **changes})["rules"]


class World:
    def __init__(self, client):
        self.client = client
        self.mongo = pymongo.MongoClient(MONGO)
        self.platform = Site(client, "hr.test")
        self.pdb = self.mongo[PLATFORM_DB]

    def mail_to(self, email):
        files = sorted((WORK / "mail").glob(f"*_{email}.html"))
        return files[-1].read_text(encoding="utf-8") if files else ""

    def sign_up(self, slug, email=None, name=None):
        email = email or f"owner@{slug}.example.com"
        reset_limits()
        self.platform.ok("POST", "/platform/signup", {
            "company_name": name or f"{slug.title()} Ltd", "slug": slug, "owner_name": f"Owner {slug}", "email": email,
            "phone": "9000000000", "password": PASSWORD})
        token = re.search(r"verify\?token=([\w-]+)", self.mail_to(email)).group(1)
        self.platform.ok("POST", "/platform/signup/verify", {"token": token})
        return Company(self, slug, self.pdb.companies.find_one({"slug": slug}))

    def company(self, modules=("hr",)):
        company = self.sign_up(f"co-{uuid.uuid4().hex[:8]}")
        if set(modules) != {"hr"}:
            self.admin().ok("PUT", f"/platform/admin/companies/{company.record['company_id']}/modules", {"modules": list(modules)})
            company.record = self.pdb.companies.find_one({"slug": company.slug})
        return company

    def admin(self):
        if not hasattr(self, "_admin"):
            from routes.auth import hash_password
            self.pdb.admins.insert_one({"admin_id": "adm_test", "email": "admin@platform.test", "name": "Admin",
                                        "password_hash": hash_password(PASSWORD), "is_active": True})
            r = self.platform.post("/platform/admin/login", {"email": "admin@platform.test", "password": PASSWORD})
            assert r.status_code == 200, r.text
            self._admin = AdminSite(self.client, "hr.test", r.cookies["platform_session"])
        return self._admin


class AdminSite(Site):
    """The admin panel only accepts its own cookie."""

    def request(self, method, path, **kw):
        headers = {"host": self.host, "cookie": f"platform_session={self.token}", **kw.pop("headers", {})}
        self.client.cookies.clear()
        return self.client.request(method, f"http://{self.host}/api{path}", headers=headers, **kw)


def reset_limits():
    from security import rate_limiter
    rate_limiter.requests.clear()
    rate_limiter.login_attempts.clear()


@pytest.fixture(scope="session")
def world():
    from server import app
    with TestClient(app, base_url="http://hr.test") as client:
        w = World(client)
        yield w
        for company in w.pdb.companies.find({}, {"db_name": 1}):
            if company["db_name"].startswith("co_"):
                w.mongo.drop_database(company["db_name"])
        w.mongo.drop_database(PLATFORM_DB)
    shutil.rmtree(WORK, ignore_errors=True)


@pytest.fixture(autouse=True)
def _fresh_limits():
    if "security" in sys.modules:
        reset_limits()


@pytest.fixture(scope="session")
def full_pair(world):
    """Two companies that bought every product."""
    from core.modules import MODULE_KEYS
    return world.company(MODULE_KEYS), world.company(MODULE_KEYS)


@pytest.fixture(scope="module")
def acme(world):
    return world.company()


@pytest.fixture(scope="module")
def zeta(world):
    return world.company()
