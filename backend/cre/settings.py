"""Settings of one company (details, the standard payment schedule, cheque reminders), the
lists every page needs, what each role may do, and the audit log."""
from typing import Annotated, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from presale.fields import Body, Email, Key, Milestone, Name, Phone, Short, check_schedule, page_of, search_filter
from cre.access import ALL, DEFAULTS, NEEDS, OWNER, PERMISSIONS, ROLES, Ctx, allow, audit, current, role_permissions
from cre.store import day_end, day_start, now_iso, platform

router = APIRouter()

STANDARD_SCHEDULE = [
    {"name": "Booking advance", "percent": 10}, {"name": "Agreement", "percent": 10}, {"name": "Foundation complete", "percent": 15},
    {"name": "Roof slab complete", "percent": 25}, {"name": "Masonry and plaster complete", "percent": 20},
    {"name": "Flooring and painting", "percent": 15}, {"name": "Handover", "percent": 5},
]


def default_settings(name: str, email: str = "", phone: str = "") -> dict:
    return {
        "_id": "settings",
        "company": {"name": name, "address": "", "phone": phone, "email": email, "gst_number": "", "website": ""},
        "payment_schedule": STANDARD_SCHEDULE,
        "cheque_reminder_days": 3,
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


class SettingsBody(Body):
    company: CompanyPart
    payment_schedule: Annotated[List[Milestone], Field(min_length=1, max_length=20)]
    cheque_reminder_days: Annotated[int, Field(ge=0, le=60)]


@router.get("/settings")
async def read_settings(ctx: Ctx = Depends(allow("settings.manage"))):
    return {k: v for k, v in (await get_settings(ctx)).items() if k != "_id"}


@router.put("/settings")
async def save_settings(body: SettingsBody, ctx: Ctx = Depends(allow("settings.manage"))):
    data = body.model_dump()
    check_schedule(data["payment_schedule"])
    data["company"]["gst_number"] = data["company"]["gst_number"].upper()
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
    from cre.workspace import public
    settings = await get_settings(ctx)
    return {"workspace": public(ctx.workspace), "roles": ROLES, "payment_schedule": settings["payment_schedule"],
            "cheque_reminder_days": settings.get("cheque_reminder_days", 3), "company": settings["company"]}


# ==================== What each role may do ====================

@router.get("/permissions")
async def read_permissions(ctx: Ctx = Depends(allow("users.manage", "settings.manage"))):
    return {
        "roles": [{"key": r, "name": n, "locked": r == OWNER} for r, n in ROLES.items()],
        "permissions": [{"key": k, "group": g, "label": label, "needs": NEEDS.get(k)} for k, g, label in PERMISSIONS],
        "allowed": {r: sorted(role_permissions(ctx.company, r)) for r in ROLES},
        "standard": {r: sorted(DEFAULTS[r]) for r in ROLES},
    }


class PermissionsBody(Body):
    allowed: Dict[Key, Annotated[List[Key], Field(max_length=len(ALL))]]


@router.put("/permissions")
async def save_permissions(body: PermissionsBody, ctx: Ctx = Depends(current)):
    if not ctx.is_owner:
        raise HTTPException(status_code=403, detail="Only the Business Owner can change permissions")
    names = {k: label for k, _, label in PERMISSIONS}
    new = {}
    for role, chosen in body.allowed.items():
        if role == OWNER:
            continue
        if role not in ROLES or set(chosen) - ALL:
            raise HTTPException(status_code=400, detail="Unknown role or permission")
        for key in chosen:
            if NEEDS.get(key) and NEEDS[key] not in chosen:
                raise HTTPException(status_code=400, detail=f"{ROLES[role]}: “{names[key]}” also needs “{names[NEEDS[key]]}”.")
        new[role] = sorted(set(chosen))
    before = {r: sorted(role_permissions(ctx.company, r)) for r in new}
    if new:
        await platform.companies.update_one({"company_id": ctx.company["company_id"]},
                                            {"$set": {f"role_permissions.{r}": p for r, p in new.items()}})
    changes = {r: {"added": sorted(set(new[r]) - set(before[r])), "removed": sorted(set(before[r]) - set(new[r]))}
               for r in new if new[r] != before[r]}
    if changes:
        await audit(ctx, "permissions.changed", "permissions", None, "Changed what roles may do", changes)
    return {"saved": True}


# ==================== Audit log ====================

@router.get("/audit")
async def audit_log(search: str = Query("", max_length=80), entity: str = Query("", max_length=40),
                    start: str = Query("", max_length=10), end: str = Query("", max_length=10),
                    page: int = Query(1, ge=1, le=100000), size: int = Query(25, ge=1, le=100),
                    ctx: Ctx = Depends(allow("audit.view"))):
    query = search_filter(search, ["text", "user_name", "action"])
    if entity:
        query["entity"] = entity
    try:
        at = {**({"$gte": day_start(start)} if start else {}), **({"$lt": day_end(end)} if end else {})}
    except ValueError:
        raise HTTPException(status_code=400, detail="Check the dates")
    if at:
        query["at"] = at
    return await page_of(ctx.db.audit, query, [("at", -1)], page, size)
