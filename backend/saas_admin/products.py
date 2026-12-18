"""
The SaaS products and the companies of each. Today Pre-Sales is live; Sale and HR are planned
and listed so the admin can see them, with no companies yet.

When a product opens, it gets live=True here, with its own counts and company list, like Pre-Sales.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from presale.accounts import easy_password, hashed
from presale.plans import PLANS, TRIAL_DAYS, plan_state, public_plans
from presale.store import IST, company_db, platform
from saas_admin.auth import current_admin
from saas_admin.store import audit, db, now

router = APIRouter()

PRODUCTS = [
    {"key": "pre-sale", "name": "Pre-Sales", "live": True, "address": "/pre-sale", "signup": "/pre-sale/signup",
     "about": "Enquiry to signed deal for construction companies: leads, site visits, BOQ, proposals and quotations.",
     "steps": [
         "The owner opens the sign-up page, /pre-sale/signup.",
         "They enter their name, a 10-digit mobile number, the business name and a password. One account per mobile number.",
         "The company opens at once, with its own database, and the owner is signed in as its Business Owner.",
         f"The owner chooses a plan: Starter, Growth or Business. That starts the {TRIAL_DAYS}-day free trial.",
         "The owner adds their team under Users. The plan sets how many logins the company can have.",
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
]
STATUSES = ("choose", "trial", "trial_over", "paid", "none")


def _state(company: dict) -> str:
    return "off" if company.get("status") != "active" else plan_state(company)["status"]


async def _presale_counts() -> dict:
    counts = {s: 0 for s in (*STATUSES, "off")}
    async for company in platform.companies.find({}, {"_id": 0, "status": 1, "plan": 1, "plan_status": 1,
                                                      "trial_ends_at": 1, "source": 1}):
        counts[_state(company)] += 1
    return {"companies": sum(counts.values()), **counts}


@router.get("/products")
async def products(admin: dict = Depends(current_admin)):
    """Every product. Only a live product has companies, counts and plans; the others are planned."""
    presale = {"counts": await _presale_counts(), "plans": public_plans(), "trial_days": TRIAL_DAYS}
    return [{**p, **(presale if p["key"] == "pre-sale" else {"counts": None, "plans": [], "trial_days": TRIAL_DAYS})}
            for p in PRODUCTS]


# ==================== Pre-Sales companies ====================

async def _row(company: dict) -> dict:
    users = await platform.users.find({"company_id": company["company_id"]},
                                      {"_id": 0, "name": 1, "email": 1, "phone": 1, "role": 1, "is_active": 1,
                                       "last_login_at": 1, "created_at": 1}).to_list(1000)
    owner = next((u for u in sorted(users, key=lambda u: u.get("created_at", "")) if u["role"] == "business_owner"), {})
    try:
        leads = await company_db(company).leads.estimated_document_count()
    except Exception:
        leads = None
    return {
        "company_id": company["company_id"], "name": company["name"], "slug": company.get("slug", ""),
        "address": f"/pre-sale/{company['slug']}" if company.get("slug") else "/pre-sale",
        "owner": {k: owner.get(k) for k in ("name", "phone", "email")}, "plan": plan_state(company),
        "state": _state(company), "active": company.get("status") == "active", "source": company.get("source", "manual"),
        "created_at": company.get("created_at"), "logins": sum(1 for u in users if u.get("is_active")),
        "last_login_at": max((u.get("last_login_at") or "" for u in users), default="") or None, "leads": leads,
        "paid_at": company.get("paid_at"), "paid_until": company.get("paid_until"),
    }


@router.get("/products/pre-sale/companies")
async def presale_companies(search: Annotated[str, Query(max_length=80)] = "",
                            state: Optional[Literal["choose", "trial", "trial_over", "paid", "none", "off"]] = None,
                            admin: dict = Depends(current_admin)):
    query = {}
    text = search.strip()
    if text:
        pattern = {"$regex": re.escape(text), "$options": "i"}
        owners = await platform.users.distinct("company_id", {"$or": [{"name": pattern}, {"phone": pattern}, {"email": pattern}]})
        query = {"$or": [{"name": pattern}, {"slug": pattern}, {"company_id": {"$in": owners}}]}
    rows = [await _row(c) async for c in platform.companies.find(query, {"_id": 0}).sort("created_at", -1).limit(500)]
    if state:
        rows = [r for r in rows if r["state"] == state]
    return {"rows": rows, "plans": public_plans()}


async def _company(company_id: str) -> dict:
    company = await platform.companies.find_one({"company_id": company_id}, {"_id": 0})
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


@router.patch("/products/pre-sale/companies/{company_id}")
async def change_company(company_id: str, body: Change, admin: dict = Depends(current_admin)):
    company = await _company(company_id)
    change, words = {}, []
    plan = body.plan or company.get("plan")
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
        return await _row(company)
    await platform.companies.update_one({"company_id": company_id}, {"$set": change})
    if change.get("status") == "off":
        ids = await platform.users.distinct("user_id", {"company_id": company_id})
        await platform.sessions.delete_many({"user_id": {"$in": ids}})
    await audit(admin, "company.changed", "pre-sale", company_id, f"{company['name']}: " + ", ".join(words),
                {k: v for k, v in body.model_dump().items() if v is not None and k != "trial_ends_on"}
                | ({"trial_ends_on": body.trial_ends_on.isoformat()} if body.trial_ends_on else {}))
    return await _row(await _company(company_id))


@router.post("/products/pre-sale/companies/{company_id}/owner-password")
async def owner_password(company_id: str, admin: dict = Depends(current_admin)):
    """A new first password for the Business Owner, shown once. They choose their own at the next sign-in."""
    company = await _company(company_id)
    owner = await platform.users.find_one({"company_id": company_id, "role": "business_owner", "is_active": True},
                                          sort=[("created_at", 1)])
    if not owner:
        raise HTTPException(status_code=404, detail="This company has no active Business Owner")
    password = easy_password()
    await platform.users.update_one({"user_id": owner["user_id"]},
                                    {"$set": {"password_hash": await hashed(password), "must_change_password": True}})
    await platform.sessions.delete_many({"user_id": owner["user_id"]})
    await audit(admin, "owner.password", "pre-sale", company_id, f"{company['name']}: new password for {owner['name']}")
    return {"name": owner["name"], "login": owner.get("phone") if owner.get("login_phone") else owner.get("email"),
            "password": password}


@router.get("/audit")
async def recent(admin: dict = Depends(current_admin)):
    return await db.audit.find({}, {"_id": 0}).sort("at", -1).limit(200).to_list(200)
