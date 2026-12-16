"""
What a signed-in company sees about itself: name, products, plan and billing.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.billing import confirm_payment, get_provider, quote, start_payment
from core.database import db, platform_db
from core.deps import get_current_user
from core.models import User, UserRole
from core.modules import MODULES, MODULE_KEYS, assignable_roles
from core.platform import audit, now_iso
from core.subscriptions import subscription_summary
from core.tenancy import BASE_DOMAIN, SAAS_MODE, get_tenant, platform_url, require_tenant

router = APIRouter()


async def _company() -> dict:
    return await platform_db.companies.find_one({"company_id": require_tenant().company_id}, {"_id": 0})


async def require_owner(user: User = Depends(get_current_user)) -> User:
    if not SAAS_MODE:
        raise HTTPException(status_code=404, detail="Not found")
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only the owner can do this")
    return user


@router.get("/company/context")
async def company_context():
    """Public. Tells the web app which site this is and which products to show."""
    if not SAAS_MODE:
        return {"saas": False, "platform": False, "modules": list(MODULE_KEYS), "access": "full"}
    tenant = get_tenant()
    if tenant is None:
        return {"saas": True, "platform": True, "base_domain": BASE_DOMAIN, "modules": [], "access": "full"}
    return {
        "saas": True,
        "platform": False,
        "name": tenant.name,
        "slug": tenant.slug,
        "modules": [m for m in MODULE_KEYS if m in tenant.modules],
        "access": tenant.access,
        "roles": sorted(assignable_roles()),
        "platform_url": platform_url(),
    }


@router.get("/company/subscription")
async def company_subscription(user: User = Depends(get_current_user)):
    """Plan state for the notice at the top of the page. Dates only for the owner."""
    if not SAAS_MODE:
        return {"access": "full"}
    summary = subscription_summary(await _company())
    if user.role != UserRole.SUPER_ADMIN:
        return {"access": summary["access"]}
    return summary


class CompanyProfile(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    address: Optional[str] = Field("", max_length=400)
    gst_number: Optional[str] = Field("", max_length=15)


@router.get("/company/profile")
async def get_company_profile(user: User = Depends(require_owner)):
    company = await _company()
    return {"name": company["name"], "slug": company["slug"], "address": company.get("address") or "",
            "gst_number": company.get("gst_number") or ""}


@router.put("/company/profile")
async def update_company_profile(data: CompanyProfile, user: User = Depends(require_owner)):
    name = data.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Enter the company name")
    company_id = require_tenant().company_id
    address, gst = (data.address or "").strip(), (data.gst_number or "").strip().upper()
    if gst and (len(gst) != 15 or not gst.isalnum()):
        raise HTTPException(status_code=400, detail="A GST number has 15 letters and numbers")
    await platform_db.companies.update_one({"company_id": company_id}, {"$set": {
        "name": name, "address": address, "gst_number": gst, "updated_at": now_iso()}})
    # The same name is used on the login page, in the menu and on payslips.
    await db.branding_settings.update_one({"_id": "branding_settings_singleton"}, {"$set": {"app_name": name}}, upsert=True)
    await db.hr_settings.update_one({"settings_id": "hr_global"}, {"$set": {"company_name": name, "company_address": address}})
    await audit("profile_changed", user.user_id, company_id)
    return {"name": name, "address": address, "gst_number": gst}


# ==================== Billing ====================

def _invoice_view(invoice: dict) -> dict:
    keys = ("invoice_id", "number", "status", "test", "cycle", "employees", "lines", "subtotal_paise", "gst_percent",
            "gst_paise", "total_paise", "created_at", "paid_at", "period_start", "period_end", "company_name", "gst_number")
    return {k: invoice.get(k) for k in keys}


@router.get("/company/billing")
async def billing_overview(user: User = Depends(require_owner)):
    company = await _company()
    invoices = await platform_db.invoices.find(
        {"company_id": company["company_id"], "status": "paid"}, {"_id": 0}).sort("created_at", -1).to_list(100)
    provider = get_provider()
    return {
        "subscription": subscription_summary(company),
        "products": [m for m in MODULES if m["key"] in (company.get("modules") or [])],
        "monthly": await quote(company, "monthly"),
        "yearly": await quote(company, "yearly"),
        "payment": provider.name if provider else None,
        "invoices": [_invoice_view(i) for i in invoices],
    }


class CheckoutRequest(BaseModel):
    cycle: str


@router.post("/company/billing/checkout")
async def billing_checkout(data: CheckoutRequest, user: User = Depends(require_owner)):
    return await start_payment(await _company(), data.cycle, user.user_id)


class ConfirmRequest(BaseModel):
    invoice_id: str
    payload: dict = {}


@router.post("/company/billing/confirm")
async def billing_confirm(data: ConfirmRequest, user: User = Depends(require_owner)):
    company = await _company()
    invoice = await confirm_payment(company, data.invoice_id, data.payload)
    return {"invoice": _invoice_view(invoice), "subscription": subscription_summary(await _company())}
