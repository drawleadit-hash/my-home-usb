"""The companies of every product in one list: open one, change its trial, plan or access, and keep notes about it."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from core.companies import company_scope, open_company, phone_login
from presale.accounts import easy_password, hashed
from presale.fields import Name, Phone
from presale.mailer import clean_email
from presale.plans import PLANS, TRIAL_DAYS
from presale.store import IST
from saas_admin.auth import current_admin
from saas_admin.places import PLACES, STATES, Product, erp_company_db, find_companies, get_company, in_batches, row
from saas_admin.store import audit, db, new_id, now

router = APIRouter()

SHOWN = 300  # rows in one answer; the counts are of every company


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


@router.get("/companies")
async def list_companies(search: Annotated[str, Query(max_length=80)] = "", product: Optional[Product] = None,
                         state: Optional[Literal[STATES]] = None, admin: dict = Depends(current_admin)):
    found = [(place, company) for place in PLACES.values() if product in (None, place.key)
             for company in await find_companies(place, search)]
    counts = {s: 0 for s in STATES}
    for place, company in found:
        counts[place.state(company)] += 1
    wanted = [(p, c) for p, c in found if not state or p.state(c) == state]
    wanted.sort(key=lambda pc: pc[1].get("created_at") or "", reverse=True)
    return {"rows": await in_batches(lambda pc: row(*pc), wanted[:SHOWN]), "total": len(wanted),
            "counts": {"all": len(found), **counts}, "products": [{"key": p.key, "name": p.name} for p in PLACES.values()]}


class NewCompany(Body):
    business_name: Name
    owner_name: Name
    phone: Phone
    email: Annotated[str, Field(max_length=100)]


@router.post("/companies")
async def add_company(body: NewCompany, admin: dict = Depends(current_admin)):
    """Opens an ERP company for someone: the same as signing up at /login/signup. The first password is shown once."""
    if not phone_login(body.phone):
        raise HTTPException(status_code=400, detail="Enter a 10-digit mobile number")
    email, password = clean_email(body.email), easy_password()
    with company_scope(None):  # open_company goes on inside the new company; this brings the request back
        company = (await open_company(body.business_name, {"name": body.owner_name, "email": email, "phone": body.phone,
                                                           "password_hash": await hashed(password)}, source="manual"))["company"]
    await audit(admin, "company.opened", "erp", company["company_id"], f"{company['name']}: opened for {body.owner_name}")
    return {"company": await row(PLACES["erp"], company), "login": email, "password": password}


@router.get("/companies/{product}/{company_id}")
async def one_company(product: Product, company_id: str, admin: dict = Depends(current_admin)):
    """All about one company, except its users (people.py)."""
    place = PLACES[product]
    company = await get_company(place, company_id)
    mine = {"company_id": company_id}
    return {
        "company": await row(place, company), "plans": place.plans, "trial_days": TRIAL_DAYS,
        "payments": await db.payments.find(mine, {"_id": 0}).sort([("paid_on", -1), ("at", -1)]).to_list(1000),
        "notes": await db.notes.find(mine, {"_id": 0}).sort("at", -1).to_list(500),
        "activity": await db.audit.find(mine, {"_id": 0}).sort("at", -1).to_list(200),
    }


class Change(Body):
    plan: Optional[Literal["starter", "growth", "business"]] = None
    paid: Optional[bool] = None
    extend_days: Optional[Annotated[int, Field(ge=1, le=365)]] = None
    trial_ends_on: Optional[date] = None
    active: Optional[bool] = None


@router.patch("/companies/{product}/{company_id}")
async def change_company(product: Product, company_id: str, body: Change, admin: dict = Depends(current_admin)):
    place = PLACES[product]
    company = await get_company(place, company_id)
    change, words = {}, []
    if place.is_erp and body.plan:
        raise HTTPException(status_code=400, detail="The ERP has no plans. Mark the company as paid.")
    if body.plan and body.plan != company.get("plan"):
        change["plan"] = body.plan
        words.append(f"plan is now {PLANS[body.plan]['name']}")
        if not company.get("trial_ends_at"):  # it had not chosen yet: this starts its trial
            change |= {"plan_status": "trial", "trial_started_at": now().isoformat(),
                       "trial_ends_at": (now() + timedelta(days=TRIAL_DAYS)).isoformat()}
    if not (place.is_erp or body.plan or company.get("plan")) and (body.paid is not None or body.extend_days or body.trial_ends_on):
        raise HTTPException(status_code=400, detail="Choose a plan first")
    if body.paid is not None:
        change["plan_status"] = "paid" if body.paid else "trial"
        if body.paid and not company.get("paid_at"):
            change["paid_at"] = now().isoformat()  # the day it became a paying customer
        words.append("marked as paid" if body.paid else "back on the trial")
    if body.extend_days or body.trial_ends_on:
        if body.trial_ends_on:
            ends = datetime.combine(body.trial_ends_on, time(23, 59, 59), IST)
        else:
            old = change.get("trial_ends_at") or company.get("trial_ends_at")
            ends = (max(now(), datetime.fromisoformat(old)) if old else now()) + timedelta(days=body.extend_days)
        change["trial_ends_at"] = ends.astimezone(timezone.utc).isoformat()
        change.setdefault("plan_status", company.get("plan_status") or "trial")
        words.append(f"trial ends on {ends.astimezone(IST).date().isoformat()}")
    if body.active is not None and body.active != (company.get("status") == "active"):
        change["status"] = "active" if body.active else "off"
        words.append("switched on" if body.active else "switched off")
    if not change:
        return await row(place, company)
    await place.platform.companies.update_one({"company_id": company_id}, {"$set": change})
    if change.get("status") == "off":  # everyone is signed out
        if place.is_erp:
            await erp_company_db(company).user_sessions.delete_many({})
        else:
            ids = await place.platform.users.distinct("user_id", {"company_id": company_id})
            await place.platform.sessions.delete_many({"user_id": {"$in": ids}})
    await audit(admin, "company.changed", product, company_id, f"{company['name']}: " + ", ".join(words),
                body.model_dump(mode="json", exclude_none=True))
    return await row(place, await get_company(place, company_id))


class Note(Body):
    text: Annotated[str, Field(min_length=1, max_length=1000)]


@router.post("/companies/{product}/{company_id}/notes")
async def add_note(product: Product, company_id: str, body: Note, admin: dict = Depends(current_admin)):
    """What was said on a call, for the next person. The company never sees it."""
    await get_company(PLACES[product], company_id)
    note = {"note_id": new_id("note"), "at": now().isoformat(), "product": product, "company_id": company_id, "text": body.text,
            "admin_id": admin["admin_id"], "admin_name": admin["name"]}
    await db.notes.insert_one(dict(note))
    return note


@router.get("/audit")
async def activity(admin: dict = Depends(current_admin)):
    return await db.audit.find({}, {"_id": 0}).sort("at", -1).limit(200).to_list(200)
