"""Sign-up, sign-in, passwords, and the people of a company."""
import os
import secrets
from datetime import timedelta
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, StringConstraints
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from presale.mailer import clean_email, email_page, email_ready, send_email
from presale.access import (COOKIE, COOKIE_PATH, OWNER, SESSION_HOURS, Ctx, allow, audit, client_ip, current,
                            hash_token, role_names, role_permissions, signed_in)
from presale.engine import STANDARD_RATES
from presale.fields import Body, Key, Name, Phone, phone_key
from presale.plans import check_room, new_slug, plan_state
from presale.settings import default_settings
from presale.store import company_db, new_db_name, new_id, now, now_iso, platform, prepare_company, client
from presale.upgrade import LEADS_VERSION
from security import rate_limiter

router = APIRouter()

PRODUCT = "Drawlead Pre-Sales"
RESET_MINUTES = 60

Password = Annotated[str, Field(max_length=72)]
Token = Annotated[str, StringConstraints(min_length=20, max_length=200)]


def site_url() -> str:
    """Never taken from the request, so nobody can send our emails with their own link."""
    return os.environ.get("PRESALE_PUBLIC_URL", "https://construction.drawlead.com/pre-sale").rstrip("/")


def signup_open() -> bool:
    """Closed: new companies open an ERP account at /login/signup. Companies that signed up before keep working."""
    return os.environ.get("PRESALE_SIGNUP_OPEN", "false").strip().lower() == "true"


def limit(key: str, times: int, seconds: int):
    if not rate_limiter.check_rate_limit(f"presale:{key}", times, seconds):
        raise HTTPException(status_code=429, detail="Too many tries. Please wait a few minutes.")


def check_password(password: str):
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise HTTPException(status_code=400, detail="Use 8 or more characters, with letters and numbers.")


async def hashed(password: str) -> str:
    from routes.auth import hash_password
    return await run_in_threadpool(hash_password, password)


async def matches(password: str, saved: str) -> bool:
    from routes.auth import verify_password
    return await run_in_threadpool(verify_password, password, saved)


_nobody: Optional[str] = None


async def _wasted_check(password: str):
    """Takes as long as a real check, so the answer time does not show which emails exist."""
    global _nobody
    _nobody = _nobody or await hashed(secrets.token_hex(8))
    await matches(password, _nobody)


def easy_password() -> str:
    letters, digits = "abcdefghjkmnpqrstuvwxyz", "23456789"
    part = lambda chars: "".join(secrets.choice(chars) for _ in range(4))  # noqa: E731
    return f"{part(letters)}-{part(letters)}-{part(digits)}"


# ==================== A new company ====================

async def create_company(name: str, owner_name: str, email: str, phone: str, password_hash: str,
                         must_change: bool = False, login_phone: str = "") -> dict:
    """The company, its own database, and the Business Owner's login.

    With login_phone the owner signed up on the website: they sign in with their phone
    number, may have no email, and the company must choose a plan before it can work."""
    company = {"company_id": new_id("cmp"), "name": name, "db_name": new_db_name(), "slug": await new_slug(name),
               "status": "active", "role_permissions": {}, "leads_version": LEADS_VERSION, "created_at": now_iso(),
               "source": "signup" if login_phone else "manual", "plan": None}
    owner = {"user_id": new_id("usr"), "company_id": company["company_id"], "name": owner_name, "phone": phone,
             "role": OWNER, "password_hash": password_hash, "is_active": True, "must_change_password": must_change,
             "created_at": now_iso()}
    if email:
        owner["email"] = email
    if login_phone:
        owner["login_phone"] = login_phone
    db = company_db(company)
    try:
        await prepare_company(db)
        await db.settings.insert_one(default_settings(name, email or "", phone))
        await db.rates.insert_many([{
            "rate_id": new_id("rate"), "code": code, "category": category, "description": text, "unit": unit,
            "material_rate": m, "labour_rate": lab, "equipment_rate": eq, "wastage_pct": waste, "active": True,
            "updated_at": now_iso()} for code, category, text, unit, m, lab, eq, waste in STANDARD_RATES])
        await platform.companies.insert_one(dict(company))
        await platform.users.insert_one(owner)
    except Exception:
        # Undo only what this call made: a random, brand-new database name.
        await platform.companies.delete_one({"company_id": company["company_id"]})
        await client.drop_database(db.name)
        raise
    return company


def login_phone_of(phone: str) -> str:
    """The number a person signs in with: its last ten digits, so +91 98765 43210 and 9876543210 match."""
    key = phone_key(phone)
    if len(key) != 10:
        raise HTTPException(status_code=400, detail="Enter a 10-digit mobile number")
    return key


class Signup(Body):
    name: Name
    phone: Phone
    business_name: Name
    password: Password


@router.get("/context")
async def context():
    return {"product": PRODUCT, "signup_open": signup_open(), "email": email_ready()}


@router.post("/signup")
async def signup(body: Signup, request: Request, response: Response):
    """Opens the company at once, with its own database, and signs its owner in. Next: choose a plan."""
    if not signup_open():
        raise HTTPException(status_code=403, detail="Sign-up for Pre-Sales is closed. Open a company account at /login/signup.")
    limit(f"signup:{client_ip(request)}", 10, 3600)
    key = login_phone_of(body.phone)
    check_password(body.password)
    taken = HTTPException(status_code=409, detail="This phone number already has an account. Please sign in.")
    if await platform.users.find_one({"login_phone": key}, {"_id": 1}):
        raise taken
    try:
        company = await create_company(body.business_name, body.name, "", body.phone, await hashed(body.password),
                                       login_phone=key)
    except DuplicateKeyError:  # the same number, sent twice at the same moment
        raise taken
    user = await platform.users.find_one({"company_id": company["company_id"], "role": OWNER})
    await _start_session(user, request, response)
    await audit(Ctx(user=user, company=company, db=company_db(company), ip=client_ip(request)),
                "company.opened", "company", company["company_id"], f"Signed up {company['name']}")
    return {"slug": company["slug"], "next": "choose_plan"}


# ==================== Sign in and out ====================

class Login(Body):
    login: Annotated[str, Field(max_length=200)] = ""
    email: Annotated[str, Field(max_length=200)] = ""  # older pages and tools send this
    password: Password


def _set_cookie(request: Request, response: Response, token: str):
    host = (request.url.hostname or "").lower()
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, path=COOKIE_PATH, httponly=True, samesite="strict",
                        secure=host not in ("localhost", "127.0.0.1"))


async def _start_session(user: dict, request: Request, response: Response):
    token = secrets.token_urlsafe(40)
    await platform.sessions.insert_one({"token_hash": hash_token(token), "user_id": user["user_id"],
                                        "company_id": user["company_id"], "created_at": now_iso(),
                                        "expires_at": now() + timedelta(hours=SESSION_HOURS)})
    _set_cookie(request, response, token)


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response):
    given = (body.login or body.email).strip().lower()
    # An email, or the phone number the owner signed up with
    query = {"email": given} if "@" in given else {"login_phone": phone_key(given) or "-"}
    limit(f"login-ip:{client_ip(request)}", 200, 300)
    limit(f"login:{next(iter(query.values()))}", 10, 300)
    user = await platform.users.find_one(query)
    if not user:
        await _wasted_check(body.password)
    if not user or not await matches(body.password, user["password_hash"]) or not user.get("is_active"):
        raise HTTPException(status_code=401, detail="The email or password is not correct")
    company = await platform.companies.find_one({"company_id": user["company_id"]})
    if not company or company.get("status") != "active":
        raise HTTPException(status_code=403, detail="This company account is not active.")
    await _start_session(user, request, response)
    await platform.users.update_one({"user_id": user["user_id"]}, {"$set": {"last_login_at": now_iso()}})
    await audit(Ctx(user=user, company=company, db=company_db(company), ip=client_ip(request)),
                "auth.login", "user", user["user_id"], "Signed in")
    return {"signed_in": True}


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await platform.sessions.delete_one({"token_hash": hash_token(token)})
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"signed_out": True}


@router.delete("/auth/account")
async def delete_account(response: Response, ctx: Ctx = Depends(signed_in)):
    """Remove a person's login without removing the company's work or its owner."""
    if ctx.is_owner:
        raise HTTPException(status_code=403, detail="The Business Owner cannot delete their own login")
    deleted = await platform.users.find_one_and_delete(
        {"user_id": ctx.uid, "company_id": ctx.company["company_id"], "role": {"$ne": OWNER}})
    if not deleted:
        raise HTTPException(status_code=404, detail="Account not found")
    await platform.sessions.delete_many({"user_id": ctx.uid})
    await platform.resets.delete_many({"user_id": ctx.uid})
    await audit(ctx, "auth.account_deleted", "user", ctx.uid, f"Deleted their own login: {ctx.user['name']}")
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"deleted": True}


@router.get("/auth/me")
async def me(ctx: Ctx = Depends(signed_in)):
    from presale.workspace import apply_sections
    if not ctx.user.get("must_change_password"):
        await apply_sections(ctx, "")  # no permissions of sections switched off in Creation
    return {
        "user": {k: ctx.user.get(k) for k in ("user_id", "name", "email", "phone", "role")}
        | {"role_name": role_names(ctx.company)[ctx.user["role"]], "must_change_password": bool(ctx.user.get("must_change_password"))},
        "company": {"name": ctx.company["name"], "slug": ctx.company.get("slug", ""), "plan": plan_state(ctx.company)},
        "permissions": sorted(ctx.perms),
    }


class NewPassword(Body):
    current_password: Password
    new_password: Password


@router.post("/auth/password")
async def change_password(body: NewPassword, request: Request, response: Response, ctx: Ctx = Depends(signed_in)):
    limit(f"password:{ctx.uid}", 10, 600)
    saved = await platform.users.find_one({"user_id": ctx.uid}, {"password_hash": 1})
    if not await matches(body.current_password, saved["password_hash"]):
        raise HTTPException(status_code=400, detail="Your current password is not correct")
    check_password(body.new_password)
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="Choose a password you have not used here before")
    await platform.users.update_one({"user_id": ctx.uid}, {"$set": {
        "password_hash": await hashed(body.new_password), "must_change_password": False}})
    await platform.sessions.delete_many({"user_id": ctx.uid})  # sign out everywhere else
    await _start_session(ctx.user, request, response)
    await audit(ctx, "auth.password", "user", ctx.uid, "Changed their password")
    return {"saved": True}


class Forgot(Body):
    email: Annotated[str, Field(max_length=200)]


@router.post("/auth/forgot")
async def forgot(body: Forgot, request: Request):
    if not email_ready():
        raise HTTPException(status_code=503, detail="Email is not set up. Ask your Business Owner to reset your password.")
    limit(f"forgot:{client_ip(request)}", 20, 3600)
    email = body.email.strip().lower()
    limit(f"forgot-mail:{email}", 5, 3600)
    user = await platform.users.find_one({"email": email, "is_active": True})
    if user:
        token = secrets.token_urlsafe(32)
        await platform.resets.delete_many({"email": email})
        await platform.resets.insert_one({"token_hash": hash_token(token), "email": email, "user_id": user["user_id"],
                                          "expires_at": now() + timedelta(minutes=RESET_MINUTES)})
        await send_email(email, f"Reset your {PRODUCT} password", email_page(
            PRODUCT, "Choose a new password", f"<p>The link works for {RESET_MINUTES} minutes. If you did not ask "
            "for this, ignore this email.</p>", "Choose a new password", f"{site_url()}/reset?token={token}"))
    return {"sent": True}


class Reset(Body):
    token: Token
    password: Password


@router.post("/auth/reset")
async def reset(body: Reset, request: Request):
    limit(f"reset:{client_ip(request)}", 30, 600)
    check_password(body.password)
    found = await platform.resets.find_one_and_delete({"token_hash": hash_token(body.token), "expires_at": {"$gt": now()}})
    if not found:
        raise HTTPException(status_code=400, detail="This link is not valid any more. Please ask for a new one.")
    await platform.users.update_one({"user_id": found["user_id"]}, {"$set": {
        "password_hash": await hashed(body.password), "must_change_password": False}})
    await platform.sessions.delete_many({"user_id": found["user_id"]})
    return {"saved": True}


# ==================== People ====================

PUBLIC = {"_id": 0, "password_hash": 0, "company_id": 0}


@router.get("/team")
async def team(ctx: Ctx = Depends(current)):
    """Names for the lists where work is given to a person."""
    users = await platform.users.find({"company_id": ctx.company["company_id"]}, PUBLIC).sort("name", 1).to_list(1000)
    names = role_names(ctx.company)
    return [{"user_id": u["user_id"], "name": u["name"], "role": u["role"], "role_name": names[u["role"]],
             "active": bool(u.get("is_active")), "can": sorted(
                 {"leads.edit", "boq.edit", "visits.report", "followups.manage", "presale.view", "sale.view", "deals.close"}
                 & role_permissions(ctx.company, u["role"]))}
            for u in users]


@router.get("/users")
async def list_users(ctx: Ctx = Depends(allow("users.manage"))):
    users = await platform.users.find({"company_id": ctx.company["company_id"]}, PUBLIC).sort("created_at", 1).to_list(1000)
    names = role_names(ctx.company)
    return [{**u, "role_name": names[u["role"]]} for u in users]


def _may_give(ctx: Ctx, role: str):
    """A role of this company, and nobody can hand out more than they have themselves."""
    names = role_names(ctx.company)
    if role not in names:
        raise HTTPException(status_code=400, detail="Choose a role from the list")
    if ctx.is_owner:
        return
    if role == OWNER or not role_permissions(ctx.company, role) <= ctx.perms:
        raise HTTPException(status_code=403, detail=f"Only the Business Owner can manage the {names[role]} role")


async def _person(ctx: Ctx, user_id: str) -> dict:
    user = await platform.users.find_one({"user_id": user_id, "company_id": ctx.company["company_id"]}, PUBLIC)
    if not user:
        raise HTTPException(status_code=404, detail="Person not found")
    _may_give(ctx, user["role"])
    return user


class NewUser(Body):
    name: Name
    email: Annotated[str, Field(max_length=200)]
    phone: Phone = ""
    role: Key


@router.post("/users")
async def add_user(body: NewUser, ctx: Ctx = Depends(allow("users.manage"))):
    _may_give(ctx, body.role)
    await check_room(ctx.company)
    limit(f"add-user:{ctx.company['company_id']}", 60, 3600)
    password = easy_password()
    user = {"user_id": new_id("usr"), "company_id": ctx.company["company_id"], "name": body.name, "email": clean_email(body.email),
            "phone": body.phone, "role": body.role, "is_active": True, "must_change_password": True, "created_at": now_iso()}
    try:
        await platform.users.insert_one({**user, "password_hash": await hashed(password)})
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="This email is already used for a login")
    await audit(ctx, "user.added", "user", user["user_id"], f"Added {user['name']} as {role_names(ctx.company)[user['role']]}")
    # Shown once. They must choose their own at the first sign-in.
    return {"user": {k: v for k, v in user.items() if k != "company_id"}, "password": password}


class UserChange(Body):
    name: Optional[Name] = None
    phone: Optional[Phone] = None
    role: Optional[Key] = None
    is_active: Optional[bool] = None


@router.patch("/users/{user_id}")
async def change_user(user_id: str, body: UserChange, ctx: Ctx = Depends(allow("users.manage"))):
    user = await _person(ctx, user_id)
    names = role_names(ctx.company)
    change = {k: v for k, v in body.model_dump().items() if v is not None and v != user.get(k)}
    if not change:
        return {**user, "role_name": names[user["role"]]}
    if user_id == ctx.uid and ({"role", "is_active"} & change.keys()):
        raise HTTPException(status_code=400, detail="You cannot change your own role or switch off your own login")
    if "role" in change:
        _may_give(ctx, change["role"])
    if change.get("is_active") is True:
        await check_room(ctx.company)
    saved = await platform.users.find_one_and_update(
        {"user_id": user_id, "company_id": ctx.company["company_id"]}, {"$set": change}, projection=PUBLIC,
        return_document=ReturnDocument.AFTER)
    if "role" in change or change.get("is_active") is False:
        await platform.sessions.delete_many({"user_id": user_id})
    words = {"role": f"role is now {names[saved['role']]}", "is_active": "login switched " + ("on" if saved["is_active"] else "off"),
             "name": "name changed", "phone": "phone changed"}
    await audit(ctx, "user.changed", "user", user_id, f"{saved['name']}: " + ", ".join(words[k] for k in change), change)
    return {**saved, "role_name": names[saved["role"]]}




@router.post("/users/{user_id}/password")
async def reset_user_password(user_id: Key, ctx: Ctx = Depends(allow("users.manage"))):
    user = await _person(ctx, user_id)
    if user_id == ctx.uid:
        raise HTTPException(status_code=400, detail="Change your own password under My account")
    password = easy_password()
    await platform.users.update_one({"user_id": user_id, "company_id": ctx.company["company_id"]},
                                    {"$set": {"password_hash": await hashed(password), "must_change_password": True}})
    await platform.sessions.delete_many({"user_id": user_id})
    await audit(ctx, "user.password_reset", "user", user_id, f"Made a new password for {user['name']}")
    return {"password": password}
