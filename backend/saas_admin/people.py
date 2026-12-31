"""
The users of a company, in any product.

The work itself is done by each product's own code (routes/auth.py, presale/accounts.py,
cre/accounts.py), so its rules hold here too: one login per email, the login limit of a plan,
and a line in the company's own audit log. Passwords are made here, shown once and never kept.
A company always keeps at least one active owner.
"""
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

import cre.access
import cre.accounts
import presale.access
import presale.accounts
from core.companies import company_scope
from core.database import db as company_data
from core.models import UserRole
from core.roles import clean_extra_roles
from presale.accounts import easy_password
from presale.fields import Key, Name, Phone
from presale.mailer import clean_email
from saas_admin.auth import current_admin
from saas_admin.companies import Body
from saas_admin.places import PLACES, Place, Product, erp_company_db, find_companies, get_company, in_batches, pattern
from saas_admin.store import audit

router = APIRouter()

FOUND = 200  # people in one answer of the search over all companies

# The same names as in the ERP's HR Portal (frontend/src/components/UsersTab.jsx)
ERP_ROLES = {
    "super_admin": "Super Admin", "general_manager": "General Manager", "cre": "CRE", "accountant": "Accountant",
    "project_manager": "Project Manager", "associate_pm": "Associate PM", "planning": "Planning Head",
    "planning_person": "Planning Person", "procurement": "Procurement", "sr_site_engineer": "Sr. Site Engineer",
    "site_engineer": "Site Engineer", "quality_check": "Quality Check", "pre_sales": "Pre-Sales", "sales": "Sales",
    "marketing_head": "Marketing Head", "drawlead_marketing": "Drawlead Marketing", "architect": "Architect",
    "super_architect": "Super Architect", "hr": "HR", "vendor": "Vendor", "client": "Client",
}

# Only these leave the database: never a password or a two-factor secret.
FIELDS = {"_id": 0, **{k: 1 for k in ("user_id", "company_id", "name", "email", "phone", "login_phone", "role", "extra_roles",
                                      "is_active", "status", "created_at", "last_login_at", "two_factor_enabled")}}


def roles_of(place: Place, company: dict) -> dict:
    if place.is_erp:
        return ERP_ROLES
    return presale.access.role_names(company) if place.key == "pre-sale" else cre.access.ROLES


def shown(place: Place, company: dict, user: dict, last_login: Optional[str] = None) -> dict:
    names = roles_of(place, company)
    name_of = lambda role: names.get(role, (role or "").replace("_", " ").title())  # noqa: E731
    return {
        "user_id": user["user_id"], "name": user.get("name") or "", "email": user.get("email"), "phone": user.get("phone"),
        "login": user.get("login_phone") or user.get("email") or user.get("phone"),
        "role": user.get("role"), "role_name": name_of(user.get("role")),
        "extra_roles": [name_of(r) for r in user.get("extra_roles") or []],
        "owner": user.get("role") == place.owner_role, "active": user.get("is_active") is not False,
        "invited": user.get("status") == "invited", "two_factor": bool(user.get("two_factor_enabled")),
        "created_at": user.get("created_at"), "last_login_at": last_login or user.get("last_login_at"),
    }


async def _person(place: Place, company: dict, user_id: str) -> dict:
    users, mine = place.users(company)
    user = await users.find_one({**mine, "user_id": user_id}, FIELDS)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _drawlead(place: Place, company: dict, admin: dict):
    """Who the company sees in its own audit log. In Pre-Sales and Client Relations it may do what the owner may."""
    if place.is_erp:
        return SimpleNamespace(user_id=admin["admin_id"], name="Drawlead")
    access = presale.access if place.key == "pre-sale" else cre.access
    return access.Ctx(user={"user_id": admin["admin_id"], "name": "Drawlead", "role": access.OWNER}, company=company,
                      db=place.company_db(company))


def _accounts(place: Place):
    return presale.accounts if place.key == "pre-sale" else cre.accounts


# ==================== Lists ====================

@router.get("/companies/{product}/{company_id}/users")
async def company_users(product: Product, company_id: str, admin: dict = Depends(current_admin)):
    place = PLACES[product]
    company = await get_company(place, company_id)
    users, mine = place.users(company)
    rows = await users.find(mine, FIELDS).sort("created_at", 1).to_list(5000)
    last = {}
    if place.is_erp:
        async for r in erp_company_db(company).audit_logs.aggregate([
                {"$match": {"action": "login"}}, {"$group": {"_id": "$user_id", "at": {"$max": "$timestamp"}}}]):
            last[r["_id"]] = r["at"]
    return {"rows": [shown(place, company, u, last.get(u["user_id"])) for u in rows],
            "roles": [{"key": k, "name": n} for k, n in roles_of(place, company).items()],
            "limit": place.plan(company)["users"]}


@router.get("/users")
async def find_users(search: Annotated[str, Query(max_length=80)] = "", admin: dict = Depends(current_admin)):
    """People of every company by name, email or phone number, newest first."""
    match = {"$regex": pattern(search), "$options": "i"}
    query = {"$or": [{f: match} for f in ("name", "email", "phone")]} if search.strip() else {}
    out = []

    def add(place, company, users):
        out.extend({**shown(place, company, u), "company": {"company_id": company["company_id"], "name": company["name"],
                                                            "product": place.key, "product_name": place.name}} for u in users)

    for place in PLACES.values():
        companies = await find_companies(place)
        if place.is_erp:
            async def look(company):
                return await erp_company_db(company).users.find(query, FIELDS).sort("created_at", -1).limit(FOUND + 1).to_list(None)
            for company, users in zip(companies, await in_batches(look, companies)):
                add(place, company, users)
        else:
            by_id = {c["company_id"]: c for c in companies}
            async for user in place.platform.users.find(query, FIELDS).sort("created_at", -1).limit(FOUND + 1):
                if user["company_id"] in by_id:
                    add(place, by_id[user["company_id"]], [user])
    out.sort(key=lambda u: str(u["created_at"] or ""), reverse=True)
    return {"rows": out[:FOUND], "more": len(out) > FOUND}


# ==================== Changes ====================

class NewUser(Body):
    name: Name
    email: Annotated[str, Field(max_length=200)]
    phone: Phone = ""
    role: Key


@router.post("/companies/{product}/{company_id}/users")
async def add_user(product: Product, company_id: str, body: NewUser, admin: dict = Depends(current_admin)):
    place = PLACES[product]
    company = await get_company(place, company_id)
    _known(place, company, body.role)
    email, by = clean_email(body.email), _drawlead(place, company, admin)
    if place.is_erp:
        from routes.auth import add_login
        password = easy_password()
        with company_scope(company):
            made = await add_login(by, email, UserRole(body.role), name=body.name, password=password, phone=body.phone)
    else:
        accounts = _accounts(place)
        made = await accounts.add_user(accounts.NewUser(name=body.name, email=email, phone=body.phone, role=body.role), by)
        password = made["password"]
    user = shown(place, company, await _person(place, company, made["user"]["user_id"]))
    await audit(admin, "user.added", product, company_id, f"{company['name']}: added {user['name']} as {user['role_name']}",
                {"user_id": user["user_id"]})
    return {"user": user, "password": password}


class UserChange(Body):
    name: Optional[Name] = None
    phone: Optional[Phone] = None
    role: Optional[Key] = None
    active: Optional[bool] = None


def _known(place: Place, company: dict, role: str):
    if role not in roles_of(place, company):
        raise HTTPException(status_code=400, detail="Choose a role from the list")


async def _keep_an_owner(place: Place, company: dict, user: dict):
    """Refuses to take away the last active owner: nobody in the company could manage it any more."""
    users, mine = place.users(company)
    if not await users.find_one({**mine, "user_id": {"$ne": user["user_id"]}, "role": place.owner_role, "is_active": {"$ne": False}},
                                {"_id": 1}):
        title = roles_of(place, company)[place.owner_role]
        raise HTTPException(status_code=409, detail=f"{user['name']} is the only active {title} of {company['name']}. "
                                                    f"Make someone else {title} first.")


@router.patch("/companies/{product}/{company_id}/users/{user_id}")
async def change_user(product: Product, company_id: str, user_id: str, body: UserChange, admin: dict = Depends(current_admin)):
    place = PLACES[product]
    company = await get_company(place, company_id)
    user = await _person(place, company, user_id)
    active = user.get("is_active") is not False
    change = {k: v for k, v in body.model_dump(exclude={"active"}).items() if v is not None and v != (user.get(k) or "")}
    if body.active is not None and body.active != active:
        change["is_active"] = body.active
    if not change:
        return shown(place, company, user)
    if "role" in change:
        _known(place, company, change["role"])
    if user["role"] == place.owner_role and active and ("role" in change or change.get("is_active") is False):
        await _keep_an_owner(place, company, user)
    by = _drawlead(place, company, admin)
    if place.is_erp:
        from routes.auth import create_audit_log
        saved = {**change, "updated_at": datetime.now(timezone.utc).isoformat()}
        if "role" in change:
            saved["extra_roles"] = clean_extra_roles(change["role"], user.get("extra_roles"))
        with company_scope(company):
            await company_data.users.update_one({"user_id": user_id}, {"$set": saved})
            if change.get("is_active") is False:
                await company_data.user_sessions.delete_many({"user_id": user_id})
            await create_audit_log(by.user_id, "update", "user", user_id, {**change, "by": by.name})
    else:
        accounts = _accounts(place)
        await accounts.change_user(user_id, accounts.UserChange(**change), by)
    fresh = shown(place, company, await _person(place, company, user_id))
    words = {"name": f"name was {user.get('name')}", "phone": "phone number changed", "role": f"role is now {fresh['role_name']}",
             "is_active": "switched " + ("on" if fresh["active"] else "off")}
    await audit(admin, "user.changed", product, company_id, f"{company['name']}: {fresh['name']}: " + ", ".join(words[k] for k in change),
                {"user_id": user_id})
    return fresh


@router.post("/companies/{product}/{company_id}/users/{user_id}/password")
async def new_password(product: Product, company_id: str, user_id: str, admin: dict = Depends(current_admin)):
    """A new password, shown once. The person is signed out everywhere."""
    place = PLACES[product]
    company = await get_company(place, company_id)
    user = shown(place, company, await _person(place, company, user_id))
    by = _drawlead(place, company, admin)
    if place.is_erp:
        from routes.auth import close_other_ways_in, create_audit_log, password_fields
        password = easy_password()
        with company_scope(company):
            await company_data.users.update_one({"user_id": user_id}, {"$set": await password_fields(password)})
            await close_other_ways_in(user, by)
            await create_audit_log(by.user_id, "update", "user", user_id, {"password_set": True, "by": by.name})
    else:
        password = (await _accounts(place).reset_user_password(user_id, by))["password"]
    await audit(admin, "user.password", product, company_id, f"{company['name']}: new password for {user['name']}", {"user_id": user_id})
    return {"user": user, "password": password}


@router.post("/companies/{product}/{company_id}/users/{user_id}/sign-out")
async def sign_out(product: Product, company_id: str, user_id: str, admin: dict = Depends(current_admin)):
    """Ends every session of the person, for a lost phone or a shared computer. They can sign in again."""
    place = PLACES[product]
    company = await get_company(place, company_id)
    user = await _person(place, company, user_id)
    sessions = erp_company_db(company).user_sessions if place.is_erp else place.platform.sessions
    ended = (await sessions.delete_many({"user_id": user_id})).deleted_count
    await audit(admin, "user.signed_out", product, company_id, f"{company['name']}: signed {user['name']} out everywhere", {"user_id": user_id})
    return {"ended": ended}
