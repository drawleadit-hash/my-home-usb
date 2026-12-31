"""
The companies that signed up for the ERP, each with its own database and Super Admin.

  companies database   one record per company, and `logins`: which company an email or
                       phone number belongs to
  erp_<key>            one database per company, with everything the ERP keeps: users,
                       sessions, leads, projects, accounts, files

How a request finds its company: every session token and public link of a company starts
with a stamp, c<key>-. CompanyMiddleware reads it and points `db` at that database. The
stamp only chooses where to look: the token itself must still exist there, so changing it
opens nothing. Tokens without a stamp belong to the ERP's own database.
"""
import os
import re
import secrets
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError
from starlette.requests import Request
from starlette.responses import JSONResponse

from core.database import client, current_company, main_db

COMPANIES_DB = os.environ.get("ERP_COMPANIES_DB_NAME", "").strip() or "drawlead_erp_companies"
if COMPANIES_DB == os.environ.get("DB_NAME"):
    raise RuntimeError("ERP_COMPANIES_DB_NAME must not be the ERP's own database (DB_NAME)")

platform = client[COMPANIES_DB]

TRIAL_DAYS = 30
COMPANY_DB = re.compile(r"^erp_[0-9a-f]{12}$")
STAMP = re.compile(r"^c([0-9a-f]{12})-")

EMAIL_TAKEN = "This email already has an account with another company. Use a different email."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def signup_open() -> bool:
    """New companies can sign up on Drawlead's own site, not on a customer's own copy of the ERP."""
    return (os.environ.get("COMPANY_SIGNUP_OPEN") or os.environ.get("DEMO_MODE", "false")).strip().lower() == "true"


# ==================== Which company ====================

def use_company(company: Optional[dict]):
    """From here on, this request works in the database of `company` (None: the ERP's own)."""
    if company and not COMPANY_DB.match(company["db_name"]):
        raise RuntimeError("Not a company database")
    return current_company.set(company)


@contextmanager
def company_scope(company: Optional[dict]):
    token = use_company(company)
    try:
        yield
    finally:
        current_company.reset(token)


def stamp(token: str) -> str:
    """A token that leads back to the current company. Use it for every link that works without a login."""
    company = current_company.get()
    return f"c{company['key']}-{token}" if company else token


def key_in(token: Optional[str]) -> Optional[str]:
    found = STAMP.match(token or "")
    return found.group(1) if found else None


async def company_of(token: Optional[str]) -> Optional[dict]:
    key = key_in(token)
    return await platform.companies.find_one({"key": key}, {"_id": 0}) if key else None


def company_name() -> str:
    """The business name for messages and documents a customer sees."""
    company = current_company.get()
    return company["name"] if company else "Drawlead"


async def all_companies() -> list:
    return await platform.companies.find({"status": "active"}, {"_id": 0}).to_list(None)


# ==================== Trial and access ====================

def _moment(text: Optional[str]) -> Optional[datetime]:
    moment = datetime.fromisoformat(text) if text else None
    return moment.replace(tzinfo=timezone.utc) if moment and not moment.tzinfo else moment


def company_state(company: dict) -> dict:
    """status: trial, trial_over (the trial ended and it is not paid), paid, or off (switched off by Drawlead)."""
    ends = _moment(company.get("trial_ends_at"))
    if company.get("status") != "active":
        status = "off"
    elif company.get("plan_status") == "paid":
        status = "paid"
    else:
        status = "trial" if ends and ends > _now() else "trial_over"
    days = max(0, -(-int((ends - _now()).total_seconds()) // 86400)) if status == "trial" else 0
    return {"name": company["name"], "status": status, "trial_ends_at": company.get("trial_ends_at"), "days_left": days}


LOCKED = {"trial_over": "Your free trial has ended. Contact Drawlead to continue.",
          "off": "This company account is not active. Contact Drawlead."}


# ==================== Middleware ====================

LINK_PAGES = re.compile(r"^/api/(?:public/[^/]+|auth/verify-invitation)/([^/]+)")
# Products with logins and databases of their own (presale/, cre/, saas_admin/)
OTHER_PRODUCTS = re.compile(r"^/api/(?:pre-sale|client-relations|saas-admin)(?:/|$)")
# Work is locked after the trial, but people can still sign in, see why, and sign out.
ALWAYS_OPEN = re.compile(r"^/api/(?:auth/(?:me|login|logout|signup|setup-status|forgot-password|reset-password|demo-login)$"
                         r"|(?:branding|demo-gate)(?:/|$))")


def token_of(request: Request) -> Optional[str]:
    """The token that says whose data this request is about."""
    path, query = request.url.path, request.query_params
    # A public link is about the company that sent it, whoever opens it.
    link = LINK_PAGES.match(path)
    if link:
        return link.group(1)
    if path == "/api/oauth/sheets/callback":
        return query.get("state")
    if path == "/api/hr/attendance/essl-sync-key":
        return request.headers.get("x-sync-key")
    if path.startswith("/api/branding") and "company" in query:
        return query["company"]
    # Then the login, in the order get_current_user reads it.
    if request.cookies.get("session_token"):
        return request.cookies["session_token"]
    bearer = request.headers.get("authorization", "")
    return bearer[7:] if bearer.startswith("Bearer ") else query.get("auth")


class CompanyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or OTHER_PRODUCTS.match(path):
            return await self.app(scope, receive, send)
        company = await company_of(token_of(Request(scope)))
        if company and not ALWAYS_OPEN.match(path):
            status = company_state(company)["status"]
            if status in LOCKED:
                # Someone else's client opening a link does not need to know why
                text = "This page is not available right now." if LINK_PAGES.match(path) else LOCKED[status]
                return await JSONResponse({"detail": text, "code": status}, status_code=403)(scope, receive, send)
        with company_scope(company):
            await self.app(scope, receive, send)


# ==================== Who signs in where ====================

def phone_login(phone) -> str:
    """The number a person signs in with: its last ten digits, or "" when it is not a full number."""
    digits = re.sub(r"\D", "", str(phone or ""))
    return digits[-10:] if len(digits) >= 10 else ""


# A company's customers and suppliers sign in with their email only. Their phone number
# stays free, so they can open a company of their own with it.
OUTSIDERS = ("client", "vendor", "prospect")


async def _claim(user: dict):
    """Reserves the user's email, and their phone number when it is free, for the current company."""
    company = current_company.get()
    email = (user.get("email") or "").strip().lower()
    if not company:
        # The ERP's own users are not in the list; they only may not take a listed email.
        if email and await platform.logins.find_one({"login": f"email:{email}"}, {"_id": 1}):
            raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
        return
    owner = {"key": company["key"], "user_id": user["user_id"]}
    if email:
        if await main_db.users.find_one({"email": email}, {"_id": 1}):
            raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
        try:
            await platform.logins.insert_one({"login": f"email:{email}", **owner})
        except DuplicateKeyError:
            if not await platform.logins.find_one({"login": f"email:{email}", **owner}, {"_id": 1}):
                raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
    phone = phone_login(user.get("phone"))
    if phone and user.get("role") not in OUTSIDERS:
        try:
            await platform.logins.insert_one({"login": f"phone:{phone}", **owner})
        except DuplicateKeyError:
            pass  # someone else signs in with this number; this person uses their email


async def _release(user_id: str, keep: Optional[dict] = None):
    """Frees the person's logins, except the ones they still have in `keep`."""
    company = current_company.get()
    if company:
        kept = [f"email:{(keep.get('email') or '').strip().lower()}", f"phone:{phone_login(keep.get('phone'))}"] if keep else []
        await platform.logins.delete_many({"key": company["key"], "user_id": user_id, "login": {"$nin": kept}})


_LOGIN_FIELDS = {"_id": 0, "user_id": 1, "email": 1, "phone": 1, "role": 1}


class Users:
    """The `users` collection of the current company. Writes also keep `logins` up to date, so
    no route can add a person who cannot sign in, or an email that another company uses."""

    def __init__(self, collection):
        self._users = collection

    def __getattr__(self, name):
        return getattr(self._users, name)

    async def insert_one(self, user, *args, **kwargs):
        await _claim(user)
        try:
            return await self._users.insert_one(user, *args, **kwargs)
        except Exception:
            if not await self._users.find_one({"user_id": user["user_id"]}, {"_id": 1}):
                await _release(user["user_id"])
            raise

    async def insert_many(self, users, *args, **kwargs):
        for user in users:
            await _claim(user)
        return await self._users.insert_many(users, *args, **kwargs)

    async def _changing(self, query, update, write):
        """Runs `write`, a change of one person, and moves their logins along."""
        new = {**update.get("$set", {}), **update.get("$unset", {})} if isinstance(update, dict) else {}
        if not {"email", "phone", "role"} & new.keys():
            return await write()
        before = await self._users.find_one(query, _LOGIN_FIELDS)
        if not before:
            return await write()
        after = {**before, **{k: v for k, v in update.get("$set", {}).items() if k in _LOGIN_FIELDS}}
        if (after.get("email") or "").strip().lower() == (before.get("email") or "").strip().lower():
            await _claim({**after, "email": ""})
        else:
            await _claim(after)
        try:
            return await write()
        finally:
            await _release(before["user_id"], keep=await self._users.find_one({"user_id": before["user_id"]}, _LOGIN_FIELDS))

    async def update_one(self, query, update, *args, **kwargs):
        return await self._changing(query, update, lambda: self._users.update_one(query, update, *args, **kwargs))

    async def find_one_and_update(self, query, update, *args, **kwargs):
        return await self._changing(query, update, lambda: self._users.find_one_and_update(query, update, *args, **kwargs))

    async def delete_one(self, query, *args, **kwargs):
        user = await self._users.find_one(query, _LOGIN_FIELDS)
        result = await self._users.delete_one(query, *args, **kwargs)
        if user and result.deleted_count:
            await _release(user["user_id"])
        return result

    async def delete_many(self, query, *args, **kwargs):
        users = await self._users.find(query, _LOGIN_FIELDS).to_list(None)
        result = await self._users.delete_many(query, *args, **kwargs)
        for user in users:
            await _release(user["user_id"])
        return result


async def find_login(given: str) -> tuple:
    """(company, user_id) for what a person typed: an email or a phone number.
    (None, None): not in any signed-up company, so look in the ERP's own users."""
    given = (given or "").strip().lower()
    login = f"email:{given}" if "@" in given else f"phone:{phone_login(given)}"
    found = await platform.logins.find_one({"login": login}, {"_id": 0})
    company = await platform.companies.find_one({"key": found["key"]}, {"_id": 0}) if found else None
    return (company, found["user_id"]) if company else (None, None)


# ==================== A new company ====================

async def open_company(name: str, admin: dict, source: str = "signup") -> dict:
    """The company, its own database, and its Super Admin. `admin`: name, email, phone, password_hash.
    `source`: "signup", or "manual" when Drawlead opened it. Leaves the request working in the new company."""
    from core.prepare import prepare_database

    phone = phone_login(admin["phone"])
    if await platform.logins.find_one({"login": f"phone:{phone}"}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="This phone number already has an account. Please sign in.")
    key, now = secrets.token_hex(6), _now()
    company = {
        "company_id": f"cmp_{uuid.uuid4().hex[:16]}", "key": key, "db_name": f"erp_{key}", "name": name, "status": "active",
        "source": source, "plan_status": "trial", "trial_started_at": now.isoformat(),
        "trial_ends_at": (now + timedelta(days=TRIAL_DAYS)).isoformat(), "created_at": now.isoformat(),
    }
    user = {
        "user_id": f"user_{uuid.uuid4().hex[:12]}", "email": admin["email"], "name": admin["name"], "role": "super_admin",
        "phone": admin["phone"], "password_hash": admin["password_hash"], "is_active": True, "status": "active",
        "created_at": now.isoformat(),
    }
    use_company(company)
    from core.database import db
    try:
        await db.users.insert_one(user)  # first: refuses an email or phone number that is taken
        if not await platform.logins.find_one({"login": f"phone:{phone}", "key": key}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This phone number already has an account. Please sign in.")
        await prepare_database()
        await db.app_settings.insert_one({"setting_key": "company_info", "company_name": name, "admin_email": admin["email"],
                                          "setup_at": now.isoformat()})
        from core.models import CompanySettings
        settings = CompanySettings(company_name=name, contact_number=admin["phone"], email=admin["email"]).model_dump(mode="json")
        await db.company_settings.insert_one(settings)
        from routes.branding import BRANDING_DOC_ID
        await db.branding_settings.insert_one({"_id": BRANDING_DOC_ID, "app_name": name, "logo_version": 0, "favicon_version": 0,
                                               "updated_at": now.isoformat()})
        await platform.companies.insert_one(dict(company))
    except Exception:
        # Undo only what this call made: a random, brand-new database name.
        await platform.companies.delete_one({"key": key})
        await platform.logins.delete_many({"key": key})
        await client.drop_database(company["db_name"])
        use_company(None)
        raise
    return {"company": company, "user": {k: v for k, v in user.items() if k != "_id"}}


async def prepare_platform():
    await platform.companies.create_index("key", unique=True)
    await platform.companies.create_index("company_id", unique=True)
    await platform.logins.create_index("login", unique=True)
    await platform.logins.create_index([("key", 1), ("user_id", 1)])
