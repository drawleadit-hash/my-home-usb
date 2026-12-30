"""
Tests for the Pre-Sales SaaS, inside the ERP server.

    cd backend
    venv/Scripts/python -m pytest tests_presale -q

They need a MongoDB on this computer (TEST_MONGO_URL, default port 27018) and only
use new databases that they create and delete themselves.
"""
import os
import re
import socket
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

MONGO = os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27018")
if not re.match(r"^mongodb://(127\.0\.0\.1|localhost)(:\d+)?/?$", MONGO):
    raise SystemExit("These tests only run on a MongoDB on this computer")

WORK = Path(tempfile.mkdtemp(prefix="presale-tests-"))
RUN = uuid.uuid4().hex[:8]
ERP_DB, PLATFORM_DB, ADMIN_DB = f"presale_test_erp_{RUN}", f"presale_test_{RUN}", f"saas_admin_test_{RUN}"
COMPANIES_DB = f"erp_test_companies_{RUN}"  # companies of the ERP (core/companies.py); each gets an erp_<hex> database
CRE_DB = f"cre_test_platform_{RUN}"  # Client Relations (backend/cre): its accounts; each company gets a cre_<hex> database
# Set before the app is imported. Values already set win over backend/.env.
os.environ.update({
    "MONGO_URL": MONGO, "DB_NAME": ERP_DB, "PRESALE_DB_NAME": PLATFORM_DB, "SAAS_ADMIN_DB_NAME": ADMIN_DB, "APP_ENV": "development",
    "SECRET_KEY": "test-only-key-" + "x" * 40, "JWT_SECRET": "", "LOCAL_UPLOAD_DIR": str(WORK / "uploads"),
    "MAIL_OUTBOX_DIR": str(WORK / "mail"), "RESEND_API_KEY": "", "DEMO_MODE": "false", "CORS_ORIGINS": "http://testserver",
    "PRESALE_PUBLIC_URL": "http://testserver/pre-sale",
    "PRESALE_SIGNUP_OPEN": "true", "ERP_COMPANIES_DB_NAME": COMPANIES_DB, "COMPANY_SIGNUP_OPEN": "true",
    "CRE_DB_NAME": CRE_DB, "CRE_PUBLIC_URL": "http://testserver/client-relations",
})

_connect = socket.socket.connect


def _local_only(self, address):
    if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        raise OSError(f"Tests may not connect to {address[0]}")
    return _connect(self, address)


socket.socket.connect = _local_only

import pymongo  # noqa: E402
import pytest  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

PASSWORD = "Test-pass-123"
ROLES = ("presales_executive", "presales_manager", "estimation_engineer", "sales_executive", "sales_manager", "accountant",
         "business_owner")


def reset_limits():
    from security import rate_limiter
    rate_limiter.requests.clear()
    rate_limiter.login_attempts.clear()


class Person:
    """Calls the Pre-Sales API as one signed-in person (or nobody)."""

    def __init__(self, client, token=None, user=None):
        self.client, self.token, self.user = client, token, user or {}

    @property
    def id(self):
        return self.user["user_id"]

    def call(self, method, path, json=None, **kw):
        self.client.cookies.clear()
        headers = kw.pop("headers", {})
        if self.token:
            headers["cookie"] = f"presale_session={self.token}"
        return self.client.request(method, f"/api/pre-sale{path}", json=json, headers=headers, **kw)

    def ok(self, method, path, json=None, **kw):
        r = self.call(method, path, json, **kw)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:500]}"
        return r.json()

    def refused(self, status, method, path, json=None, **kw):
        r = self.call(method, path, json, **kw)
        assert r.status_code == status, f"{method} {path}: expected {status}, got {r.status_code} {r.text[:300]}"
        detail = r.json()["detail"]
        return detail if isinstance(detail, str) else detail.get("message", "") if isinstance(detail, dict) else str(detail)


class World:
    def __init__(self, client):
        self.client = client
        self.mongo = pymongo.MongoClient(MONGO)
        self.pdb = self.mongo[PLATFORM_DB]
        self.nobody = Person(client)

    def mail(self, email):
        files = sorted((WORK / "mail").glob(f"*_{email}.html"))
        return files[-1].read_text(encoding="utf-8") if files else ""

    def login(self, login, password=PASSWORD):
        """`login` is an email, or the phone number an owner signed up with."""
        reset_limits()
        r = self.nobody.call("POST", "/auth/login", {"login": login, "password": password})
        assert r.status_code == 200, r.text
        person = Person(self.client, r.cookies["presale_session"])
        person.user = person.ok("GET", "/auth/me")["user"]
        return person

    def signup(self, business=None, phone=None, plan="business"):
        """A company through the real sign-up page: (owner signed in, business name, phone)."""
        reset_limits()
        business = business or f"Company {uuid.uuid4().hex[:8]}"
        phone = phone or str(next(_owner_phone))
        r = self.nobody.call("POST", "/signup", {"name": "Olivia Owner", "phone": phone, "business_name": business,
                                                 "password": PASSWORD})
        assert r.status_code == 200, r.text
        owner = Person(self.client, r.cookies["presale_session"])
        if plan:
            owner.ok("POST", "/plan", {"plan": plan})
        owner.user = owner.ok("GET", "/auth/me")["user"]
        return owner, business, phone

    def company(self, manual=False):
        """A new company with one person in each role. Through the real sign-up (Business
        plan, in its trial), or `manual`: opened by hand with an email, as create_company.py does."""
        reset_limits()
        tag = uuid.uuid4().hex[:8]
        if manual:
            from presale.accounts import create_company, hashed
            email = f"owner@{tag}.example.com"
            portal = self.client.portal
            portal.call(create_company, f"Company {tag}", "Olivia Owner", email, "", portal.call(hashed, PASSWORD))
            return Company(self, tag, self.login(email))
        owner, _, _ = self.signup(f"Company {tag}")
        return Company(self, tag, owner)


_owner_phone = iter(range(8000000001, 8999999999))


class Company:
    def __init__(self, world, tag, owner):
        self.world, self.tag = world, tag
        self.owner = owner
        self.record = world.pdb.companies.find_one({"name": f"Company {tag}"})
        self.db = world.mongo[self.record["db_name"]]
        self.executive = self.add("presales_executive", "Esha Executive")
        self.manager = self.add("presales_manager", "Manu Manager")
        self.engineer = self.add("estimation_engineer", "Elan Engineer")
        self.sales = self.add("sales_manager", "Sara Sales")
        self.seller = self.add("sales_executive", "Sami Seller")
        self.accountant = self.add("accountant", "Asha Accounts")

    def add(self, role, name="Another Person"):
        email = f"{role[:6]}.{uuid.uuid4().hex[:6]}@{self.tag}.example.com"
        made = self.owner.ok("POST", "/users", {"name": name, "email": email, "role": role})
        person = self.world.login(email, made["password"])
        r = person.call("POST", "/auth/password", {"current_password": made["password"], "new_password": PASSWORD})
        assert r.status_code == 200, r.text
        return self.world.login(email)

    def people(self):
        return {"presales_executive": self.executive, "presales_manager": self.manager, "estimation_engineer": self.engineer,
                "sales_executive": self.seller, "sales_manager": self.sales, "accountant": self.accountant, "business_owner": self.owner}


_phone = iter(range(9000000001, 9999999999))


def lead_body(**changes):
    return {"name": "Ravi Kumar", "phone": str(next(_phone)), "source": "Website", "project_type": "new_house", "location": "Chennai",
            "area_sqft": 1800, "budget_min": 3000000, "budget_max": 4500000, **changes}


GOOD = {"budget": "o1", "timeline": "o1", "decision": "o1", "site": "o1", "location": "o1"}
NEED = {"built_up_area": 1800, "plot_area": 2400, "floors": 2, "bedrooms": 3, "bathrooms": 3, "kitchens": 1, "parking": 1,
        "quality": "standard", "must_have": ["Pooja room"], "vastu": True}


class Flow:
    """Short ways to bring a lead to a stage, each step done by the right role."""

    def __init__(self, company):
        self.c = company

    def lead(self, person=None, **changes):
        return (person or self.c.executive).ok("POST", "/leads", lead_body(**changes))["lead_id"]

    def qualified(self, **changes):
        lead = self.lead(**changes)
        self.c.executive.ok("POST", f"/leads/{lead}/qualification", {"answers": GOOD, "decision": "qualified"})
        self.c.executive.ok("PUT", f"/leads/{lead}/requirements", NEED)
        self.c.manager.ok("POST", f"/leads/{lead}/assign", {"estimator_id": self.c.engineer.id})
        return lead

    def estimated(self, approve=True, **changes):
        lead = self.qualified(**changes)
        return lead, self.estimate(lead, approve)

    def estimate(self, lead, approve=True):
        est = self.c.engineer.ok("POST", f"/leads/{lead}/estimates", {"mode": "smart"})["estimate_id"]
        if approve:
            self.c.engineer.ok("POST", f"/estimates/{est}/submit")
            self.c.manager.ok("POST", f"/estimates/{est}/decision", {"approve": True})
        return est

    def to_sale(self, lead, owner=None):
        """Pre-sale hands the lead to Sale, to the sales manager unless someone else is named."""
        self.c.owner.ok("POST", f"/leads/{lead}/to-sale", {"owner_id": (owner or self.c.sales).id})
        return lead

    def onboarded(self, lead, amount=4000000):
        """From Pre-sale to an approved deal."""
        self.to_sale(lead)
        self.c.sales.ok("POST", f"/leads/{lead}/close-deal", {"amount": amount})
        self.c.sales.ok("POST", f"/leads/{lead}/to-accountant")
        self.c.accountant.ok("POST", f"/leads/{lead}/accountant", {"approve": True})
        return lead

    def quotation(self, lead, est=None, send=True, **changes):
        sales = self.c.sales
        if self.c.owner.ok("GET", f"/leads/{lead}")["track"] == "presale":
            self.to_sale(lead)
        quo = sales.ok("POST", f"/leads/{lead}/quotations", {"estimate_id": est})["quotation_id"]
        if changes:
            self.save_quotation(quo, **changes)
        if send:
            sales.ok("POST", f"/quotations/{quo}/submit")
            self.c.owner.ok("POST", f"/quotations/{quo}/decision", {"approve": True})
            sales.ok("POST", f"/quotations/{quo}/sent", {"channel": "email"})
        return quo

    def save_quotation(self, quo, person=None, **changes):
        person = person or self.c.sales
        old = person.ok("GET", f"/quotations/{quo}")
        keys = ("revision", "title", "option", "detail", "extras", "discount_type", "discount_value", "gst_pct", "valid_until",
                "payment_schedule", "terms", "notes")
        return person.ok("PUT", f"/quotations/{quo}", {**{k: old[k] for k in keys}, **changes})


@pytest.fixture(scope="session")
def world():
    from core.database import client as mongo
    from server import app
    # The ERP ties its connection to the loop it is imported in. A real server imports
    # inside its loop; the test client starts a new one.
    mongo._io_loop = None
    with TestClient(app) as client:
        w = World(client)
        yield w
        for company in w.pdb.companies.find({}, {"db_name": 1}):
            if re.fullmatch(r"ps_[0-9a-f]{16}", company["db_name"]):
                w.mongo.drop_database(company["db_name"])
        for company in w.mongo[CRE_DB].companies.find({}, {"db_name": 1}):
            if re.fullmatch(r"cre_[0-9a-f]{16}", company["db_name"]):
                w.mongo.drop_database(company["db_name"])
        for company in w.mongo[COMPANIES_DB].companies.find({}, {"db_name": 1}):
            if re.fullmatch(r"erp_[0-9a-f]{12}", company["db_name"]):
                w.mongo.drop_database(company["db_name"])
        w.mongo.drop_database(COMPANIES_DB)
        w.mongo.drop_database(CRE_DB)
        w.mongo.drop_database(PLATFORM_DB)
        w.mongo.drop_database(ADMIN_DB)
        w.mongo.drop_database(ERP_DB)


@pytest.fixture(autouse=True)
def _fresh_limits():
    if "security" in sys.modules:
        reset_limits()


@pytest.fixture(scope="session")
def acme(world):
    return world.company()


@pytest.fixture(scope="session")
def zeta(world):
    return world.company()


@pytest.fixture(scope="session")
def flow(acme):
    return Flow(acme)
