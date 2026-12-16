"""
Platform admin panel (for Drawlead, not for customers).

Shows companies, products, plans and payments. It has no way to read a company's
staff, salaries or ID numbers; the only figure taken from a company's database is
how many active employees it has.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from core.database import platform_db
from core.modules import MODULES, MODULE_KEYS
from core.platform import audit, count_active_employees, now_iso, set_company_modules
from core.subscriptions import access_end, subscription_summary
from core.tenancy import company_url, cookie_options
from hr_engine.statutory import DEFAULT_STATUTORY, clean_statutory
from routes.auth import _real_client_ip as client_ip, verify_password
from routes.platform_signup import limit

router = APIRouter()

COOKIE = "platform_session"
SESSION_HOURS = 12


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def current_admin(request: Request) -> dict:
    token = request.cookies.get(COOKIE) or ""
    session = await platform_db.admin_sessions.find_one({"token_hash": _hash(token)}, {"_id": 0}) if token else None
    if not session or session["expires_at"] < now_iso():
        raise HTTPException(status_code=401, detail="Please sign in")
    admin = await platform_db.admins.find_one({"admin_id": session["admin_id"], "is_active": True},
                                              {"_id": 0, "password_hash": 0})
    if not admin:
        raise HTTPException(status_code=401, detail="Please sign in")
    return admin


class AdminLogin(BaseModel):
    email: str = Field(..., max_length=200)
    password: str = Field(..., max_length=200)


@router.post("/platform/admin/login")
async def admin_login(data: AdminLogin, request: Request, response: Response):
    email = data.email.strip().lower()
    limit(f"padmin:{client_ip(request)}", 10, 300)
    limit(f"padmin-mail:{email}", 10, 300)
    admin = await platform_db.admins.find_one({"email": email, "is_active": True}, {"_id": 0})
    if not admin or not verify_password(data.password, admin["password_hash"]):
        await audit("admin_login_failed", email[:200])
        raise HTTPException(status_code=401, detail="Wrong email or password")
    token = secrets.token_urlsafe(32)
    await platform_db.admin_sessions.insert_one({
        "token_hash": _hash(token), "admin_id": admin["admin_id"], "created_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).isoformat()})
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, **cookie_options())
    await audit("admin_login", admin["email"])
    return {"email": admin["email"], "name": admin["name"]}


@router.post("/platform/admin/logout")
async def admin_logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await platform_db.admin_sessions.delete_one({"token_hash": _hash(token)})
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/platform/admin/me")
async def admin_me(admin: dict = Depends(current_admin)):
    return {"email": admin["email"], "name": admin["name"]}


# ==================== Companies ====================

async def _view(company: dict) -> dict:
    return {
        "company_id": company["company_id"], "name": company["name"], "slug": company["slug"],
        "url": company_url(company["slug"]), "status": company["status"], "modules": company.get("modules") or [],
        "owner_name": company.get("owner_name"), "owner_email": company.get("owner_email"),
        "owner_phone": company.get("owner_phone"), "created_at": company.get("created_at"),
        "suspend_reason": company.get("suspend_reason"),
        "active_employees": await count_active_employees(company),
        "subscription": subscription_summary(company),
    }


async def _get(company_id: str) -> dict:
    company = await platform_db.companies.find_one({"company_id": company_id}, {"_id": 0})
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


@router.get("/platform/admin/companies")
async def list_companies(admin: dict = Depends(current_admin)):
    companies = await platform_db.companies.find({}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    return {"companies": [await _view(c) for c in companies], "modules": MODULES}


@router.get("/platform/admin/companies/{company_id}")
async def company_detail(company_id: str, admin: dict = Depends(current_admin)):
    company = await _get(company_id)
    invoices = await platform_db.invoices.find(
        {"company_id": company_id}, {"_id": 0, "invoice_id": 1, "number": 1, "status": 1, "total_paise": 1, "cycle": 1,
                                     "test": 1, "provider": 1, "created_at": 1, "paid_at": 1}
    ).sort("created_at", -1).to_list(100)
    log = await platform_db.audit.find({"company_id": company_id}, {"_id": 0}).sort("at", -1).to_list(50)
    return {"company": await _view(company), "invoices": invoices, "log": log}


class ModulesUpdate(BaseModel):
    modules: List[str]


@router.put("/platform/admin/companies/{company_id}/modules")
async def change_modules(company_id: str, data: ModulesUpdate, admin: dict = Depends(current_admin)):
    await _get(company_id)
    unknown = set(data.modules) - set(MODULE_KEYS)
    if unknown:
        raise HTTPException(status_code=400, detail="Unknown product")
    return await _view(await set_company_modules(company_id, data.modules, admin["email"]))


class StatusUpdate(BaseModel):
    status: str
    reason: Optional[str] = Field("", max_length=300)


@router.put("/platform/admin/companies/{company_id}/status")
async def change_status(company_id: str, data: StatusUpdate, admin: dict = Depends(current_admin)):
    """Suspend or bring back. It works from the next click; nobody needs to sign out."""
    if data.status not in ("active", "suspended"):
        raise HTTPException(status_code=400, detail="Choose active or suspended")
    await _get(company_id)
    await platform_db.companies.update_one({"company_id": company_id}, {"$set": {
        "status": data.status, "suspend_reason": (data.reason or "") if data.status == "suspended" else None,
        "updated_at": now_iso()}})
    await audit(f"company_{data.status}", admin["email"], company_id, {"reason": data.reason})
    return await _view(await _get(company_id))


class ExtendRequest(BaseModel):
    days: int = Field(..., ge=1, le=400)
    note: str = Field(..., min_length=3, max_length=300)


@router.post("/platform/admin/companies/{company_id}/extend")
async def extend_plan(company_id: str, data: ExtendRequest, admin: dict = Depends(current_admin)):
    """Give more days: a longer trial, or a payment received outside the app."""
    company = await _get(company_id)
    now = datetime.now(timezone.utc)
    end = access_end(company)
    until = (end if end and end > now else now) + timedelta(days=data.days)
    paid = bool((company.get("subscription") or {}).get("paid_until"))
    field = "subscription.paid_until" if paid else "subscription.trial_ends_at"
    await platform_db.companies.update_one({"company_id": company_id}, {"$set": {field: until.isoformat(), "updated_at": now_iso()}})
    await audit("plan_extended", admin["email"], company_id, {"days": data.days, "note": data.note})
    return await _view(await _get(company_id))


# ==================== Prices and payroll limits ====================

class PlanUpdate(BaseModel):
    base_price: int = Field(..., ge=0, le=1_000_000)
    included_employees: int = Field(..., ge=0, le=100_000)
    extra_employee_price: int = Field(..., ge=0, le=100_000)
    yearly_pay_months: int = Field(..., ge=1, le=12)
    active: bool = True


@router.get("/platform/admin/plans")
async def get_plans(admin: dict = Depends(current_admin)):
    return await platform_db.plans.find({}, {"_id": 0}).to_list(50)


@router.put("/platform/admin/plans/{module}")
async def update_plan(module: str, data: PlanUpdate, admin: dict = Depends(current_admin)):
    if module not in MODULE_KEYS:
        raise HTTPException(status_code=404, detail="Unknown product")
    await platform_db.plans.update_one({"module": module}, {"$set": {**data.model_dump(), "updated_at": now_iso()}}, upsert=True)
    await audit("plan_changed", admin["email"], None, {"module": module, **data.model_dump()})
    return await platform_db.plans.find_one({"module": module}, {"_id": 0})


@router.get("/platform/admin/statutory")
async def get_statutory(admin: dict = Depends(current_admin)):
    doc = await platform_db.settings.find_one({"key": "statutory"}, {"_id": 0})
    return {"values": (doc or {}).get("values") or DEFAULT_STATUTORY, "updated_at": (doc or {}).get("updated_at")}


@router.put("/platform/admin/statutory")
async def update_statutory(values: dict, admin: dict = Depends(current_admin)):
    """PF, ESI and professional tax numbers used by every company from the next
    salary calculation. Approved salaries do not change."""
    try:
        values = clean_statutory(values)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(status_code=400, detail=f"Please check the numbers: {e}")
    await platform_db.settings.update_one({"key": "statutory"}, {"$set": {
        "values": values, "updated_at": now_iso(), "updated_by": admin["email"]}}, upsert=True)
    await audit("statutory_changed", admin["email"], None, values)
    return {"values": values}
