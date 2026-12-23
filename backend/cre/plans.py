"""
Plans, the free trial and each company's own address: the same plans, prices and trial as
Pre-Sales (presale/plans.py), for the companies of Client Relations.
"""
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

from presale.fields import Body
from presale.plans import PLANS, TRIAL_DAYS, PlanKey, plan_state, public_plans, user_limit  # noqa: F401
from cre.store import now, platform

router = APIRouter()

# First parts of addresses the web app uses itself (frontend/src/cre/lib.js has the same list).
RESERVED = frozenset({
    "login", "signup", "forgot", "reset", "plans", "trial-ended", "projects", "payments", "estimates", "pre-construction",
    "cheques", "transfers", "additional-costs", "collections", "people", "audit", "settings", "account", "creation",
    "estimate", "api", "static", "admin", "saas-admin", "pre-sale", "client-relations", "company", "help", "app", "www", "portal",
})
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?$")


async def check_room(company: dict, adding: int = 1):
    """Refuses one more active login than the plan allows."""
    limit = user_limit(company)
    if limit is None:
        return
    active = await platform.users.count_documents({"company_id": company["company_id"], "is_active": True})
    if active + adding > limit:
        raise HTTPException(status_code=403, detail=f"The {PLANS[company['plan']]['name']} plan allows {limit} active logins. "
                                                    "Switch a login off, or ask Drawlead for a bigger plan.")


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
    return f"{base}-{secrets.token_hex(3)}"


# ==================== Endpoints ====================

@router.get("/plans")
async def plans():
    return {"plans": public_plans(), "trial_days": TRIAL_DAYS}


@router.get("/company/{slug}")
async def company_by_address(slug: str):
    """The business name for the sign-in page at /client-relations/<address>."""
    company = await platform.companies.find_one({"slug": slug.lower(), "status": "active"}, {"_id": 0, "name": 1, "slug": 1}) \
        if SLUG.match(slug.lower()) else None
    if not company:
        raise HTTPException(status_code=404, detail="No company has this address")
    return company


class Choice(Body):
    plan: PlanKey


async def _owner(request: Request):
    from cre.access import signed_in
    return await signed_in(request)


@router.post("/plan")
async def choose_plan(body: Choice, ctx=Depends(_owner)):
    """The Business Owner chooses a plan once, after sign-up. That starts the free trial."""
    from cre.access import audit
    if not ctx.is_owner:
        raise HTTPException(status_code=403, detail="Only the Business Owner can choose the plan")
    taken = HTTPException(status_code=409, detail="Your plan is already chosen. Contact Drawlead to change it.")
    if plan_state(ctx.company)["status"] != "choose":
        raise taken
    ends = (now() + timedelta(days=TRIAL_DAYS)).isoformat()
    done = await platform.companies.update_one(
        {"company_id": ctx.company["company_id"], "plan": {"$in": [None, ""]}},
        {"$set": {"plan": body.plan, "plan_status": "trial", "trial_started_at": now().isoformat(), "trial_ends_at": ends}})
    if not done.modified_count:
        raise taken
    await audit(ctx, "plan.chosen", "company", ctx.company["company_id"],
                f"Started the {TRIAL_DAYS}-day free trial of the {PLANS[body.plan]['name']} plan")
    return {"slug": ctx.company["slug"], "plan": body.plan, "trial_ends_at": ends}
