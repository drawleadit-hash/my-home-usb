"""
The three plans, the 30-day free trial, and each company's own address.

A company that signs up chooses a plan first; that starts its trial. When the trial
ends, its people can still sign in but see only the "trial ended" page until Drawlead
marks the company as paid (in Drawlead Super Admin). Companies opened by hand
(create_company.py) have no plan and no trial, as before.

Change prices and login limits here: the sign-up page and Drawlead Super Admin read them.
"""
import re
from datetime import datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from presale.fields import Body
from presale.store import now, platform

router = APIRouter()

TRIAL_DAYS = 30

PLANS = {
    "starter": {"name": "Starter", "price": 999, "users": 3,
                "about": "For a small team starting with leads and quotations."},
    "growth": {"name": "Growth", "price": 2499, "users": 10,
               "about": "For a growing sales team with estimators and managers."},
    "business": {"name": "Business", "price": 4999, "users": None,
                 "about": "For larger companies: as many logins as you need."},
}
PlanKey = Literal["starter", "growth", "business"]

# First parts of addresses the web app uses itself (frontend/src/presale/lib.js has the
# same list). A company address can never be one of them.
RESERVED = frozenset({
    "login", "signup", "verify", "forgot", "reset", "plans", "trial-ended", "leads", "follow-ups", "visits",
    "estimates", "rates", "proposals", "quotations", "reports", "people", "audit", "settings", "account",
    "api", "static", "admin", "saas-admin", "pre-sale", "company", "help", "app", "www", "creation",
})
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")


def public_plans() -> list:
    return [{"key": key, **plan} for key, plan in PLANS.items()]


def _moment(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=now().tzinfo)


def plan_state(company: dict) -> dict:
    """
    status: choose      signed up, no plan yet
            trial       in the free trial
            trial_over  the trial has ended and it is not paid
            paid        Drawlead marked it as paid
            none        opened by hand, without a plan (no limits, no trial)
    """
    key = company.get("plan")
    plan = PLANS.get(key) if key else None
    ends = _moment(company.get("trial_ends_at"))
    if not plan:
        status = "choose" if company.get("source") == "signup" else "none"
    elif company.get("plan_status") == "paid":
        status = "paid"
    elif ends and ends <= now():
        status = "trial_over"
    else:
        status = "trial"
    days_left = max(0, -(-int((ends - now()).total_seconds()) // 86400)) if ends and status == "trial" else 0
    return {"key": key, "name": plan["name"] if plan else "", "price": plan["price"] if plan else None,
            "users": plan["users"] if plan else None, "status": status,
            "trial_ends_at": company.get("trial_ends_at"), "days_left": days_left}


def user_limit(company: dict) -> Optional[int]:
    plan = PLANS.get(company.get("plan") or "")
    return plan["users"] if plan else None


async def check_room(company: dict, adding: int = 1):
    """Refuses one more active login than the plan allows."""
    limit = user_limit(company)
    if limit is None:
        return
    active = await platform.users.count_documents({"company_id": company["company_id"], "is_active": True})
    if active + adding > limit:
        name = PLANS[company["plan"]]["name"]
        raise HTTPException(status_code=403, detail=f"The {name} plan allows {limit} active logins. "
                                                    "Switch a login off, or ask Drawlead for a bigger plan.")


def gate(company: dict):
    """Called for every page of work: no work before a plan is chosen or after the trial."""
    status = plan_state(company)["status"]
    if status == "choose":
        raise HTTPException(status_code=403, detail={"code": "choose_plan", "message": "Choose a plan to start your free trial."})
    if status == "trial_over":
        raise HTTPException(status_code=403, detail={"code": "trial_over",
                                                     "message": "Your free trial has ended. Contact Drawlead to continue."})


# ==================== Company addresses ====================

def slug_base(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:36].strip("-") or "company"
    return f"{base}-co" if base in RESERVED else base


async def new_slug(name: str) -> str:
    """ram-builders, then ram-builders-2, ... for the next company with the same name."""
    base = slug_base(name)
    for n in range(1, 50):
        slug = base if n == 1 else f"{base}-{n}"
        if not await platform.companies.find_one({"slug": slug}, {"_id": 1}):
            return slug
    import secrets
    return f"{base}-{secrets.token_hex(3)}"


async def give_addresses():
    """Companies made before addresses existed get one."""
    async for company in platform.companies.find({"slug": {"$exists": False}}, {"company_id": 1, "name": 1}):
        await platform.companies.update_one({"company_id": company["company_id"]},
                                            {"$set": {"slug": await new_slug(company["name"])}})


# ==================== Endpoints ====================

@router.get("/plans")
async def plans():
    return {"plans": public_plans(), "trial_days": TRIAL_DAYS}


@router.get("/company/{slug}")
async def company_by_address(slug: str):
    """The business name for the sign-in page at /pre-sale/<address>."""
    company = await platform.companies.find_one({"slug": slug.lower(), "status": "active"}, {"_id": 0, "name": 1, "slug": 1}) \
        if SLUG.match(slug.lower()) else None
    if not company:
        raise HTTPException(status_code=404, detail="No company has this address")
    return company


class Choice(Body):
    plan: PlanKey


async def _owner(request: Request):
    from presale.access import signed_in
    return await signed_in(request)


@router.post("/plan")
async def choose_plan(body: Choice, ctx=Depends(_owner)):
    """The Business Owner chooses a plan once, after sign-up. That starts the free trial."""
    from presale.access import audit
    if not ctx.is_owner:
        raise HTTPException(status_code=403, detail="Only the Business Owner can choose the plan")
    if plan_state(ctx.company)["status"] != "choose":
        raise HTTPException(status_code=409, detail="Your plan is already chosen. Contact Drawlead to change it.")
    ends = (now() + timedelta(days=TRIAL_DAYS)).isoformat()
    done = await platform.companies.update_one(
        {"company_id": ctx.company["company_id"], "plan": {"$in": [None, ""]}},
        {"$set": {"plan": body.plan, "plan_status": "trial", "trial_started_at": now().isoformat(), "trial_ends_at": ends,
                  "setup_open": True}})  # the owner sets up the workspace next (workspace.py)
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="Your plan is already chosen. Contact Drawlead to change it.")
    await audit(ctx, "plan.chosen", "company", ctx.company["company_id"],
                f"Started the {TRIAL_DAYS}-day free trial of the {PLANS[body.plan]['name']} plan")
    return {"slug": ctx.company["slug"], "plan": body.plan, "trial_ends_at": ends}
