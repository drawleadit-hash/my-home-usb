"""The SaaS products and the companies of each. Pre-Sales and Client Relations (CRE) are live today."""
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from presale.accounts import easy_password, hashed
from presale.plans import PLANS, TRIAL_DAYS, plan_state, public_plans
from presale.store import IST, company_db, platform
from cre.store import company_db as cre_company_db, platform as cre_platform
from core.companies import platform as erp_platform
from saas_admin import erp
from saas_admin.auth import current_admin
from saas_admin.store import audit, db, now

router = APIRouter()

PRODUCTS = [
    {"key": "erp", "name": "Construction ERP", "live": True, "address": "/login", "signup": "/login/signup", "unit": "Projects",
     "about": "The whole ERP for a construction company: CRM, projects, planning, procurement, accounts, HR and site work.",
     "steps": [
         "The owner opens the sign-up page, /login/signup.",
         "They enter their name, mobile number, email, business name and a password.",
         f"The company opens at once, with its own database, and the {TRIAL_DAYS}-day free trial starts. There is no plan to choose.",
         "The owner is signed in as the company's Super Admin and adds their team under Users.",
         "Everyone signs in at /login with their email or phone number. One email or phone number belongs to one company.",
         "When they pay, Drawlead marks the company as paid here, under Manage.",
     ]},
    {"key": "pre-sale", "name": "Pre-Sales", "live": True, "address": "/pre-sale", "signup": None, "unit": "Leads",
     "about": "Enquiry to signed deal for construction companies: leads, site visits, BOQ, proposals and quotations.",
     "steps": [
         "Sign-up is closed: new companies open a Construction ERP account instead.",
         "Companies that already signed up keep working at /pre-sale, with their own database and plan.",
         "The owner adds their team under Users. The plan sets how many logins the company can have.",
         "When they pay, Drawlead marks the company as paid here, under Manage.",
     ]},
    {"key": "cre", "name": "Client Relations (CRE)", "live": True, "address": "/client-relations",
     "signup": "/client-relations/signup", "unit": "Projects",
     "about": "Signed customer to handover for construction companies: payment schedules, collections, final estimates, "
              "pre-construction, cheques, direct transfers and additional costs.",
     "steps": [
         "The owner opens the sign-up page, /client-relations/signup.",
         "They enter their name, a 10-digit mobile number, the business name and a password. One account per mobile number.",
         "The company opens at once, with its own database, and the owner is signed in as its Business Owner.",
         f"The owner chooses a plan: Starter, Growth or Business. That starts the {TRIAL_DAYS}-day free trial.",
         "The owner adds CRE executives, planners and the accountant under People, and designs the workspace in Creation.",
         "When they pay, Drawlead marks the company as paid here, under Manage.",
     ]},
    {"key": "sale", "name": "Sale", "live": False, "address": None, "signup": None,
     "about": "Signed deal to handover: bookings, payment schedules and collections.",
     "steps": [
         "Not open yet: no company can create a Sale account today.",
         "The plan is to use the same sign-up as Pre-Sales: name, mobile number, business name and password.",
         f"The company opens with its own database, the owner chooses a plan, and the {TRIAL_DAYS}-day free trial starts.",
     ]},
    {"key": "hr", "name": "HR", "live": False, "address": None, "signup": None,
     "about": "Employees, attendance, leave and payroll for construction companies.",
     "steps": [
         "Not open yet: no company can create an HR account today.",
         "The plan is to use the same sign-up as Pre-Sales: the owner enters their name, mobile number, business name and password.",
         "The company opens with its own database, and the owner is signed in as its HR admin.",
         f"The owner chooses a plan, which starts the {TRIAL_DAYS}-day free trial.",
         "The owner adds employees, who then sign in with their own mobile numbers.",
     ]},
    {"key": "projects", "name": "Project Delivery", "live": False, "address": None, "signup": None,
     "about": "Project schedules, budgets, work orders and progress tracking for construction teams.",
     "steps": [
         "Not open yet: no company can create a Project Delivery account today.",
         "The planned product covers project setup, budgets, work orders and delivery progress.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "procurement", "name": "Procurement", "live": False, "address": None, "signup": None,
     "about": "Purchase requests, purchase orders, deliveries and supplier coordination.",
     "steps": [
         "Not open yet: no company can create a Procurement account today.",
         "The planned product covers purchasing workflows, supplier orders and delivery tracking.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "finance", "name": "Finance", "live": False, "address": None, "signup": None,
     "about": "Project costs, expenses, payments and financial reporting.",
     "steps": [
         "Not open yet: no company can create a Finance account today.",
         "The planned product covers project expenses, payment tracking and financial reports.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "inventory", "name": "Inventory", "live": False, "address": None, "signup": None,
     "about": "Construction materials, stock levels and transfers between sites.",
     "steps": [
         "Not open yet: no company can create an Inventory account today.",
         "The planned product covers material catalogs, stock movements and site-level inventory.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "vendor-management", "name": "Vendor Management", "live": False, "address": None, "signup": None,
     "about": "Supplier records, contacts, quotations and vendor performance.",
     "steps": [
         "Not open yet: no company can create a Vendor Management account today.",
         "The planned product covers supplier onboarding, records and performance tracking.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "customer-portal", "name": "Customer Portal", "live": False, "address": None, "signup": None,
     "about": "A customer-facing view of project progress, updates and payments.",
     "steps": [
         "Not open yet: no company can create a Customer Portal account today.",
         "The planned product gives customers access to project updates, documents and payment information.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
    {"key": "site-operations", "name": "Site Operations", "live": False, "address": None, "signup": None,
     "about": "On-site daily reports, material receipts, photos and field coordination.",
     "steps": [
         "Not open yet: no company can create a Site Operations account today.",
         "The planned product covers site reporting, receipts and coordination for field teams.",
         "Company sign-up and plans will be available when the product opens.",
     ]},
]
STATUSES = ("choose", "trial", "trial_over", "paid", "none")
LIVE = Literal["erp", "pre-sale", "cre"]


class Place:
    """Where the account records of a live product are kept, and what its companies count."""

    def __init__(self, key, platform, company_db, address, unit, collection):
        self.key, self.platform, self.company_db, self.address, self.unit, self.collection = \
            key, platform, company_db, address, unit, collection


PLACES = {
    "erp": Place("erp", erp_platform, None, "/login", "projects", "projects"),
    "pre-sale": Place("pre-sale", platform, company_db, "/pre-sale", "leads", "leads"),
    "cre": Place("cre", cre_platform, cre_company_db, "/client-relations", "projects", "projects"),
}


def _plan(company: dict) -> dict:
    return erp.plan(company) if erp.is_erp(company) else plan_state(company)


def _state(company: dict) -> str:
    return "off" if company.get("status") != "active" else _plan(company)["status"]


def _plans(place: Place) -> list:
    return [] if place.key == "erp" else public_plans()


async def _counts(place: Place) -> dict:
    counts = {s: 0 for s in (*STATUSES, "off")}
    async for company in place.platform.companies.find({}, {"_id": 0, "name": 1, "status": 1, "plan": 1, "plan_status": 1,
                                                            "trial_ends_at": 1, "source": 1, "db_name": 1}):
        counts[_state(company)] += 1
    return {"companies": sum(counts.values()), **counts}


@router.get("/products")
async def products(admin: dict = Depends(current_admin)):
    """Every product. Only a live product has companies, counts and plans; the others are planned."""
    out = []
    for p in PRODUCTS:
        place = PLACES.get(p["key"]) if p["live"] else None
        live = {"counts": await _counts(place), "plans": _plans(place)} if place else {"counts": None, "plans": []}
        out.append({**p, **live, "trial_days": TRIAL_DAYS})
    return out


# ==================== The companies of a live product ====================

async def _row(company: dict, place: Place = PLACES["pre-sale"]) -> dict:
    if place.key == "erp":
        return await erp.row(company)
    users = await place.platform.users.find({"company_id": company["company_id"]},
                                            {"_id": 0, "name": 1, "email": 1, "phone": 1, "role": 1, "is_active": 1,
                                             "last_login_at": 1, "created_at": 1}).to_list(1000)
    owner = next((u for u in sorted(users, key=lambda u: u.get("created_at", "")) if u["role"] == "business_owner"), {})
    try:
        items = await place.company_db(company)[place.collection].estimated_document_count()
    except Exception:
        items = None
    return {
        "company_id": company["company_id"], "name": company["name"], "slug": company.get("slug", ""), "product": place.key,
        "address": f"{place.address}/{company['slug']}" if company.get("slug") else place.address,
        "owner": {k: owner.get(k) for k in ("name", "phone", "email")}, "plan": plan_state(company),
        "state": _state(company), "active": company.get("status") == "active", "source": company.get("source", "manual"),
        "created_at": company.get("created_at"), "logins": sum(1 for u in users if u.get("is_active")),
        "last_login_at": max((u.get("last_login_at") or "" for u in users), default="") or None,
        place.unit: items, "items": items, "paid_at": company.get("paid_at"), "paid_until": company.get("paid_until"),
    }


@router.get("/products/{key}/companies")
async def product_companies(key: LIVE, search: Annotated[str, Query(max_length=80)] = "",
                            state: Optional[Literal["choose", "trial", "trial_over", "paid", "none", "off"]] = None,
                            admin: dict = Depends(current_admin)):
    place = PLACES[key]
    query = {}
    text = search.strip()
    if key == "erp":
        rows = [await erp.row(c) for c in await erp.find(text)]
        return {"rows": [r for r in rows if not state or r["state"] == state], "plans": []}
    if text:
        pattern = {"$regex": re.escape(text), "$options": "i"}
        owners = await place.platform.users.distinct("company_id", {"$or": [{"name": pattern}, {"phone": pattern}, {"email": pattern}]})
        query = {"$or": [{"name": pattern}, {"slug": pattern}, {"company_id": {"$in": owners}}]}
    rows = [await _row(c, place) async for c in place.platform.companies.find(query, {"_id": 0}).sort("created_at", -1).limit(500)]
    if state:
        rows = [r for r in rows if r["state"] == state]
    return {"rows": rows, "plans": public_plans()}


async def _company(company_id: str, place: Place = PLACES["pre-sale"]) -> dict:
    company = await place.platform.companies.find_one({"company_id": company_id}, {"_id": 0})
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Optional[Literal["starter", "growth", "business"]] = None
    paid: Optional[bool] = None
    extend_days: Optional[Annotated[int, Field(ge=1, le=365)]] = None
    trial_ends_on: Optional[date] = None
    active: Optional[bool] = None


@router.patch("/products/{key}/companies/{company_id}")
async def change_company(key: LIVE, company_id: str, body: Change, admin: dict = Depends(current_admin)):
    place = PLACES[key]
    company = await _company(company_id, place)
    change, words = {}, []
    if key == "erp" and body.plan:
        raise HTTPException(status_code=400, detail="The ERP has no plans. Mark the company as paid.")
    plan = body.plan or company.get("plan") or (key == "erp" and "erp")
    if body.plan and body.plan != company.get("plan"):
        change["plan"] = body.plan
        words.append(f"plan is now {PLANS[body.plan]['name']}")
        if not company.get("trial_ends_at"):  # it had not chosen yet: this starts its trial
            change |= {"plan_status": "trial", "trial_started_at": now().isoformat(),
                       "trial_ends_at": (now() + timedelta(days=TRIAL_DAYS)).isoformat()}
    if body.paid is not None:
        if not plan:
            raise HTTPException(status_code=400, detail="Choose a plan first")
        change["plan_status"] = "paid" if body.paid else "trial"
        if body.paid and not company.get("paid_at"):
            change["paid_at"] = now().isoformat()  # the day it became a paying customer, for Sales
        words.append("marked as paid" if body.paid else "back on the trial")
    if body.extend_days or body.trial_ends_on:
        if not plan:
            raise HTTPException(status_code=400, detail="Choose a plan first")
        if body.trial_ends_on:
            ends = datetime.combine(body.trial_ends_on, time(23, 59, 59), IST)
        else:
            old = change.get("trial_ends_at") or company.get("trial_ends_at")
            start = max(now(), datetime.fromisoformat(old)) if old else now()
            ends = start + timedelta(days=body.extend_days)
        change["trial_ends_at"] = ends.astimezone(timezone.utc).isoformat()
        change.setdefault("plan_status", company.get("plan_status") or "trial")
        words.append(f"trial ends on {ends.astimezone(IST).date().isoformat()}")
    if body.active is not None and body.active != (company.get("status") == "active"):
        change["status"] = "active" if body.active else "off"
        words.append("switched on" if body.active else "switched off")
    if not change:
        return await _row(company, place)
    await place.platform.companies.update_one({"company_id": company_id}, {"$set": change})
    if change.get("status") == "off" and key == "erp":
        await erp.sign_everyone_out(company)
    elif change.get("status") == "off":
        ids = await place.platform.users.distinct("user_id", {"company_id": company_id})
        await place.platform.sessions.delete_many({"user_id": {"$in": ids}})
    await audit(admin, "company.changed", key, company_id, f"{company['name']}: " + ", ".join(words),
                {k: v for k, v in body.model_dump().items() if v is not None and k != "trial_ends_on"}
                | ({"trial_ends_on": body.trial_ends_on.isoformat()} if body.trial_ends_on else {}))
    return await _row(await _company(company_id, place), place)


@router.post("/products/{key}/companies/{company_id}/owner-password")
async def owner_password(key: LIVE, company_id: str, admin: dict = Depends(current_admin)):
    """A new first password for the Business Owner, shown once. They choose their own at the next sign-in."""
    place = PLACES[key]
    company = await _company(company_id, place)
    if key == "erp":
        made = await erp.owner_password(company)
        await audit(admin, "owner.password", key, company_id, f"{company['name']}: new password for {made['name']}")
        return made
    owner = await place.platform.users.find_one({"company_id": company_id, "role": "business_owner", "is_active": True},
                                                sort=[("created_at", 1)])
    if not owner:
        raise HTTPException(status_code=404, detail="This company has no active Business Owner")
    password = easy_password()
    await place.platform.users.update_one({"user_id": owner["user_id"]},
                                          {"$set": {"password_hash": await hashed(password), "must_change_password": True}})
    await place.platform.sessions.delete_many({"user_id": owner["user_id"]})
    await audit(admin, "owner.password", key, company_id, f"{company['name']}: new password for {owner['name']}")
    return {"name": owner["name"], "login": owner.get("phone") if owner.get("login_phone") else owner.get("email"),
            "password": password}


@router.get("/audit")
async def recent(admin: dict = Depends(current_admin)):
    return await db.audit.find({}, {"_id": 0}).sort("at", -1).limit(200).to_list(200)
