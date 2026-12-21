"""Settings of one company: lists, scoring, default rates, texts, logo, permissions."""
from typing import Annotated, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from presale.access import (ALL, DEFAULTS, NEEDS, OWNER, PERMISSIONS, PERMISSIONS_VERSION, Ctx, allow, audit, current,
                            role_names, role_permissions)
from presale.fields import Amount, Body, Email, Key, Line, Lines, Milestone, Name, Percent, Phase, Phone, Short, Text, \
    check_schedule, page_of, search_filter
from presale.store import day_end, day_start, new_id, now_iso, platform

router = APIRouter()

PROJECT_TYPES = {
    "new_house": "New house", "villa": "Villa", "apartment": "Apartment building", "commercial": "Commercial building",
    "renovation": "Renovation", "interior": "Interior work", "other": "Other",
}
BUILDINGS = ("new_house", "villa", "apartment", "commercial")


def _options(*pairs):
    return [{"key": f"o{i}", "label": label, "points": points} for i, (label, points) in enumerate(pairs, 1)]


DEFAULT_SCORING = {
    "hot": 70, "warm": 40,
    "criteria": [
        {"key": "budget", "label": "Budget", "options": _options(
            ("Matches our price", 25), ("A little low", 15), ("Not decided", 8), ("Too low", 0))},
        {"key": "timeline", "label": "When they want to start", "options": _options(
            ("Within 1 month", 20), ("1 to 3 months", 15), ("3 to 6 months", 8), ("Later or not sure", 2))},
        {"key": "decision", "label": "Who decides", "options": _options(
            ("We speak to the decision maker", 20), ("Family decides together", 12), ("We speak to someone else", 4))},
        {"key": "site", "label": "Plot or site", "options": _options(
            ("Owned and ready", 20), ("Owned, approval pending", 12), ("Still looking", 2))},
        {"key": "location", "label": "Location", "options": _options(
            ("In our service area", 15), ("Near our service area", 8), ("Outside our service area", 0))},
    ],
}


def default_settings(name: str, email: str = "", phone: str = "") -> dict:
    return {
        "_id": "settings",
        "company": {"name": name, "address": "", "phone": phone, "email": email, "gst_number": "", "website": ""},
        "sources": ["Website", "Phone call", "Walk-in", "Referral", "Facebook", "Instagram", "Google Ads", "Exhibition", "Other"],
        "lost_reasons": ["Price too high", "Chose a competitor", "Project postponed", "No budget", "No reply", "Outside our area", "Other"],
        "require_site_visit": False,
        "scoring": DEFAULT_SCORING,
        "estimate": {"overhead_pct": 5, "contingency_pct": 3, "profit_pct": 15, "gst_pct": 18,
                     "min_per_sqft": 1600, "max_per_sqft": 4500},
        "quotation": {
            "discount_limit_pct": 5, "validity_days": 15,
            "payment_schedule": [
                {"name": "Advance with the work order", "percent": 10}, {"name": "Foundation complete", "percent": 20},
                {"name": "Roof slab complete", "percent": 25}, {"name": "Masonry and plaster complete", "percent": 20},
                {"name": "Flooring and painting", "percent": 15}, {"name": "Handover", "percent": 10}],
            "terms": ["Prices are valid until the date shown on this quotation.",
                      "Work outside this quotation is charged separately after written approval.",
                      "Government fees, approvals and deposits are paid by the customer unless listed here."],
        },
        "proposal": {
            "intro": "Thank you for considering us for your project. This proposal explains how we understood your "
                     "requirements, what we will build, and how we will work with you from start to handover.",
            "scope": ["Design coordination and working drawings", "Civil and structural work as per the approved drawings",
                      "Finishing, electrical and plumbing work as listed in the BOQ", "Site supervision and quality checks at every stage"],
            "inclusions": ["All materials and labour listed in the BOQ", "Full-time site supervisor", "Weekly progress updates with photos"],
            "exclusions": ["Government approval fees and deposits", "Loose furniture and appliances", "Borewell and external road work"],
            "deliverables": ["Finished building ready for use", "As-built drawings", "Warranty papers for fittings and waterproofing"],
            "timeline": [{"name": "Design and approvals", "duration": "4 weeks"}, {"name": "Foundation and structure", "duration": "14 weeks"},
                         {"name": "Masonry and plaster", "duration": "8 weeks"}, {"name": "Finishing and handover", "duration": "10 weeks"}],
            "terms": ["The work starts after the agreement is signed and the advance is received.",
                      "The timeline depends on weather, approvals and timely payments."],
            "validity_days": 30,
        },
        "updated_at": now_iso(),
    }


async def get_settings(ctx: Ctx) -> dict:
    return await ctx.db.settings.find_one({"_id": "settings"}) or default_settings(ctx.company["name"])


class CompanyPart(Body):
    name: Name
    address: Short = ""
    phone: Phone = ""
    email: Email = ""
    gst_number: Annotated[str, Field(pattern=r"^([0-9A-Za-z]{15})?$")] = ""
    website: Short = ""


class ScoreOption(Body):
    key: Key
    label: Line
    points: Annotated[int, Field(ge=0, le=100)]


class Criterion(Body):
    key: Key
    label: Line
    options: Annotated[List[ScoreOption], Field(min_length=2, max_length=10)]


class ScoringPart(Body):
    hot: Annotated[int, Field(ge=1, le=100)]
    warm: Annotated[int, Field(ge=0, le=99)]
    criteria: Annotated[List[Criterion], Field(min_length=1, max_length=15)]


class EstimatePart(Body):
    overhead_pct: Percent
    contingency_pct: Percent
    profit_pct: Percent
    gst_pct: Percent
    min_per_sqft: Amount = 0
    max_per_sqft: Amount = 0


class QuotationPart(Body):
    discount_limit_pct: Percent
    validity_days: Annotated[int, Field(ge=1, le=365)]
    payment_schedule: Annotated[List[Milestone], Field(max_length=20)]
    terms: Lines


class ProposalPart(Body):
    intro: Text
    scope: Lines
    inclusions: Lines
    exclusions: Lines
    deliverables: Lines
    timeline: Annotated[List[Phase], Field(max_length=30)]
    terms: Lines
    validity_days: Annotated[int, Field(ge=1, le=365)]


class SettingsBody(Body):
    company: CompanyPart
    sources: Annotated[List[Name], Field(min_length=1, max_length=40)]
    lost_reasons: Annotated[List[Name], Field(min_length=1, max_length=40)]
    require_site_visit: bool
    scoring: ScoringPart
    estimate: EstimatePart
    quotation: QuotationPart
    proposal: ProposalPart


@router.get("/settings")
async def read_settings(ctx: Ctx = Depends(allow("settings.manage"))):
    settings = await get_settings(ctx)
    return {k: v for k, v in settings.items() if k not in ("_id", "logo")} | {"has_logo": bool(settings.get("logo"))}


@router.put("/settings")
async def save_settings(body: SettingsBody, ctx: Ctx = Depends(allow("settings.manage"))):
    data = body.model_dump()
    if data["scoring"]["warm"] >= data["scoring"]["hot"]:
        raise HTTPException(status_code=400, detail="The score for hot must be higher than the score for warm")
    keys = [c["key"] for c in data["scoring"]["criteria"]]
    if len(set(keys)) != len(keys) or any(len({o["key"] for o in c["options"]}) != len(c["options"]) for c in data["scoring"]["criteria"]):
        raise HTTPException(status_code=400, detail="Each scoring question and answer needs its own key")
    limits = data["estimate"]
    if limits["max_per_sqft"] and limits["min_per_sqft"] > limits["max_per_sqft"]:
        raise HTTPException(status_code=400, detail="The lowest price per sqft is above the highest")
    check_schedule(data["quotation"]["payment_schedule"])
    data["company"]["gst_number"] = data["company"]["gst_number"].upper()
    for name in ("sources", "lost_reasons"):
        data[name] = list(dict.fromkeys(data[name]))
    before = await get_settings(ctx)
    await ctx.db.settings.update_one({"_id": "settings"}, {"$set": {**data, "updated_at": now_iso()}}, upsert=True)
    if data["company"]["name"] != ctx.company["name"]:
        await platform.companies.update_one({"company_id": ctx.company["company_id"]}, {"$set": {"name": data["company"]["name"]}})
    await audit(ctx, "settings.changed", "settings", None, "Changed the settings",
                {"parts": [k for k in data if data[k] != before.get(k)]})
    return {"saved": True}


@router.get("/options")
async def options(ctx: Ctx = Depends(current)):
    """Lists the pages need, for everyone who is signed in."""
    from presale.lead_fields import get_fields
    from presale.workspace import public
    settings = await get_settings(ctx)
    return {
        "workspace": public(ctx.workspace),
        "lead_fields": await get_fields(ctx),
        "sources": settings["sources"], "lost_reasons": settings["lost_reasons"], "scoring": settings["scoring"],
        "project_types": PROJECT_TYPES, "roles": role_names(ctx.company), "require_site_visit": settings["require_site_visit"],
        "discount_limit_pct": settings["quotation"]["discount_limit_pct"],
    }


# ==================== Logo (printed on every PDF) ====================

@router.post("/settings/logo")
async def save_logo(file: UploadFile = File(...), ctx: Ctx = Depends(allow("settings.manage"))):
    from presale.uploads import read_limited, small_png
    raw = await read_limited(file, 3)
    logo = await run_in_threadpool(small_png, raw)
    await ctx.db.settings.update_one({"_id": "settings"}, {"$set": {"logo": logo}})
    await audit(ctx, "settings.logo", "settings", None, "Changed the logo")
    return {"saved": True}


@router.delete("/settings/logo")
async def remove_logo(ctx: Ctx = Depends(allow("settings.manage"))):
    await ctx.db.settings.update_one({"_id": "settings"}, {"$unset": {"logo": ""}})
    await audit(ctx, "settings.logo", "settings", None, "Removed the logo")
    return {"saved": True}


@router.get("/settings/logo")
async def show_logo(ctx: Ctx = Depends(current)):
    settings = await get_settings(ctx)
    if not settings.get("logo"):
        raise HTTPException(status_code=404, detail="No logo")
    return Response(bytes(settings["logo"]), media_type="image/png", headers={"Cache-Control": "private, no-cache"})


# ==================== What each role may do ====================

@router.get("/permissions")
async def read_permissions(ctx: Ctx = Depends(allow("users.manage", "settings.manage"))):
    names = role_names(ctx.company)
    return {
        # A role the company made has no standard to go back to.
        "roles": [{"key": r, "name": n, "locked": r == OWNER, "custom": r not in DEFAULTS} for r, n in names.items()],
        "permissions": [{"key": k, "group": g, "label": label, "needs": NEEDS.get(k)} for k, g, label in PERMISSIONS],
        "allowed": {r: sorted(role_permissions(ctx.company, r)) for r in names},
        "standard": {r: sorted(DEFAULTS.get(r, ())) for r in names},
    }


class PermissionsBody(Body):
    allowed: Dict[Key, Annotated[List[Key], Field(max_length=len(ALL))]]


def _checked(chosen: list, role_name: str) -> list:
    """The permissions, when all of them exist and none misses another one it needs."""
    have = set(chosen)
    if have - ALL:
        raise HTTPException(status_code=400, detail="Unknown role or permission")
    for key in have:
        if NEEDS.get(key) and NEEDS[key] not in have:
            names = {k: label for k, _, label in PERMISSIONS}
            raise HTTPException(status_code=400, detail=f"{role_name}: “{names[key]}” also needs “{names[NEEDS[key]]}”.")
    return sorted(have)


@router.put("/permissions")
async def save_permissions(body: PermissionsBody, ctx: Ctx = Depends(current)):
    if not ctx.is_owner:
        raise HTTPException(status_code=403, detail="Only the Business Owner can change permissions")
    names = role_names(ctx.company)
    new = {}
    for role, chosen in body.allowed.items():
        if role == OWNER:
            continue
        if role not in names:
            raise HTTPException(status_code=400, detail="Unknown role or permission")
        new[role] = _checked(chosen, names[role])
    before = {r: sorted(role_permissions(ctx.company, r)) for r in new}
    if new:
        await platform.companies.update_one({"company_id": ctx.company["company_id"]},
                                            {"$set": {**{f"role_permissions.{r}": p for r, p in new.items()},
                                                      "permissions_version": PERMISSIONS_VERSION}})
    changes = {r: {"added": sorted(set(new[r]) - set(before[r])), "removed": sorted(set(before[r]) - set(new[r]))}
               for r in new if new[r] != before[r]}
    if changes:
        await audit(ctx, "permissions.changed", "permissions", None, "Changed what roles may do", changes)
    return {"saved": True}


MAX_CUSTOM_ROLES = 30


class NewRole(Body):
    name: Annotated[str, StringConstraints(min_length=2, max_length=40)]
    allowed: Annotated[List[Key], Field(min_length=1, max_length=len(ALL))]


@router.post("/roles")
async def add_role(body: NewRole, ctx: Ctx = Depends(current)):
    """A role of the company's own, next to the standard ones."""
    if not ctx.is_owner:
        raise HTTPException(status_code=403, detail="Only the Business Owner can add roles")
    name = " ".join(body.name.split())
    allowed = _checked(body.allowed, name)
    same = name.casefold()
    taken = HTTPException(status_code=409, detail=f"There is already a role called {name}")
    if same in {n.casefold() for n in role_names(ctx.company).values()}:
        raise taken
    if len(ctx.company.get("custom_roles") or []) >= MAX_CUSTOM_ROLES:
        raise HTTPException(status_code=400, detail=f"You can add up to {MAX_CUSTOM_ROLES} roles")
    key = new_id("role")
    # The filter checks again, for two requests at the same moment.
    done = await platform.companies.update_one(
        {"company_id": ctx.company["company_id"], "custom_roles.same": {"$ne": same},
         f"custom_roles.{MAX_CUSTOM_ROLES - 1}": {"$exists": False}},
        {"$push": {"custom_roles": {"key": key, "name": name, "same": same, "created_at": now_iso()}},
         "$set": {f"role_permissions.{key}": allowed}})
    if not done.modified_count:
        raise taken
    await audit(ctx, "role.added", "permissions", key, f"Added the role {name}", {"allowed": allowed})
    return {"key": key, "name": name}


# ==================== Audit log ====================

@router.get("/audit")
async def audit_log(search: str = Query("", max_length=80), entity: str = Query("", max_length=40),
                    start: str = Query("", max_length=10), end: str = Query("", max_length=10),
                    page: int = Query(1, ge=1, le=100000), size: int = Query(25, ge=1, le=100),
                    ctx: Ctx = Depends(allow("audit.view"))):
    query = search_filter(search, ["text", "user_name", "action"])
    if entity:
        query["entity"] = entity
    at = date_range(start, end)
    if at:
        query["at"] = at
    return await page_of(ctx.db.audit, query, [("at", -1)], page, size)


def date_range(start: str, end: str) -> dict:
    try:
        found = {}
        if start:
            found["$gte"] = day_start(start)
        if end:
            found["$lt"] = day_end(end)
        return found
    except ValueError:
        raise HTTPException(status_code=400, detail="Check the dates")
