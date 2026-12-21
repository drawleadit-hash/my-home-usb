"""
Creation: each company designs its own workspace.

A design names the sections of the menu (on or off, their names and order), the stages of the
two pipelines (names, colours, order, on or off, and the company's own stages), the lead form
(custom fields: names, choices, required, hidden, order), lead sources, lost reasons and the
kinds of follow-up.

    GET  /workspace                  what is applied, the saved draft, and what can be chosen
    PUT  /workspace/draft            keeps a draft; nothing changes for the team
    POST /workspace/apply            checks the design and makes it the company's workspace
    GET  /workspace/versions         every applied version
    POST /workspace/versions/{n}/restore   applies an earlier version again
    GET  /workspace/setup            is the first setup still open (only for a new company)
    POST /workspace/setup            the first setup: applies the design as version 1
    POST /workspace/setup/skip       starts with the standard workspace instead

Applying writes the lead fields, sources and lost reasons to where they always lived (settings),
so every page and check keeps reading them from there. Every version is kept, and each apply
is in the audit log.

A section that is off is hidden and its server pages answer "switched off"; nothing is deleted,
and switching it on brings everything back. A company that never applied a design works as before.

A new company (its `setup_open` is set when its trial starts, or by create_company.py) is asked
for its design at the owner's first sign-in. Companies from before are never asked.
"""
import re
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError
from pydantic import Field, StringConstraints

from presale.access import Ctx, allow, audit, current
from presale.fields import Body
from presale.store import new_id, now_iso, platform
from presale.stages import CLOSED, CUSTOM_KEY, LOCKED, PRESALE, SALE, Book, default_stages

router = APIRouter()

# key, name, icon (lucide name, drawn by the web app), what it is, can it be switched off,
# permissions it takes away when off, first parts of the API paths it closes when off.
SECTIONS = [
    ("dashboard", "Dashboard", "LayoutDashboard", "Numbers, the pipeline and today's work at a glance.", False, (), ()),
    ("presale", "Pre-sale", "Headset", "First calls, RNR, package details and appointments.", True, ("presale.view",), ()),
    ("sale", "Sale", "BriefcaseBusiness", "From the appointment to Deal Close and the accountant's approval.", True, ("sale.view",), ()),
    ("followups", "Follow-ups", "CalendarClock", "Calls, WhatsApp, emails and meetings, each with a time and an owner.", True,
     ("followups.manage",), ("followups",)),
    ("visits", "Site visits", "MapPin", "Site, land and office visits with their reports and photos.", True,
     ("visits.schedule", "visits.report"), ("visits",)),
    ("estimates", "BOQ and estimates", "Calculator", "Build the BOQ and the estimate from the requirements.", True,
     ("boq.view", "boq.edit", "boq.approve"), ("estimates",)),
    ("rates", "Rate library", "LibraryBig", "Your rates for materials and work, used by estimates.", True, ("rates.manage",), ("rates",)),
    ("proposals", "Proposals", "FileText", "Proposals with scope, inclusions and timeline, as PDF.", True,
     ("proposals.view", "proposals.edit", "proposals.approve"), ("proposals",)),
    ("quotations", "Quotations", "ReceiptText", "Quotations with payment stages and discounts, as PDF.", True,
     ("quotations.view", "quotations.edit", "quotations.approve"), ("quotations",)),
    ("reports", "Reports", "ChartColumn", "Funnel, sources, lost reasons and each person's numbers.", True, ("reports.view",), ("reports",)),
    ("people", "People", "Users", "The logins of your team and their roles.", False, (), ()),
    ("audit", "Audit log", "ShieldCheck", "Who changed what, and when.", True, ("audit.view",), ("audit",)),
    ("settings", "Settings", "Settings2", "Company details, scoring, defaults and permissions.", False, (), ()),
    ("creation", "Creation", "Wand2", "Design this workspace.", False, (), ()),
]
CATALOG = {s[0]: s for s in SECTIONS}
# Sections hidden from the menu before Creation existed: a new design starts with them off.
STARTS_OFF = {"estimates", "rates", "proposals", "quotations"}
ICONS = frozenset({
    "LayoutDashboard", "Headset", "BriefcaseBusiness", "CalendarClock", "MapPin", "Calculator", "LibraryBig", "FileText",
    "ReceiptText", "ChartColumn", "Users", "ShieldCheck", "Settings2", "Wand2", "ClipboardList", "Phone", "Building2",
    "HardHat", "Handshake", "Home", "Target", "Star", "Briefcase", "CalendarDays", "Map", "Calendar", "BarChart3",
})
FOLLOW_KINDS = {"call": "Call", "whatsapp": "WhatsApp", "email": "Email", "meeting": "Meeting", "other": "Other"}
LEAD_PATH = re.compile(r"^/leads/[^/]+/(estimates|proposals|quotations|visits|followups)(/|$)")
MAX_VERSIONS_SHOWN = 50


def default_design(settings: dict = None, lead_fields: list = None) -> dict:
    """The design a company has before it applies one: everything as it was."""
    settings = settings or {}
    return {
        "sections": [{"key": k, "label": n, "icon": i, "enabled": k not in STARTS_OFF} for k, n, i, *_ in SECTIONS],
        "stages": default_stages(),
        "lead_fields": [{"required": False, "hidden": False, **f} for f in lead_fields or []],
        "sources": settings.get("sources", []), "lost_reasons": settings.get("lost_reasons", []),
        "followup_kinds": [{"key": k, "label": v, "enabled": True} for k, v in FOLLOW_KINDS.items()],
    }


# ==================== Used by every request ====================

async def load(ctx: Ctx) -> Optional[dict]:
    return await ctx.db.settings.find_one({"_id": "workspace"}, {"_id": 0})


def sections_off(workspace: Optional[dict]) -> set:
    if not workspace:
        return set()
    return {s["key"] for s in workspace.get("sections", []) if not s.get("enabled", True) and CATALOG.get(s["key"], (0,) * 5)[4]}


async def apply_sections(ctx: Ctx, path: str):
    """Called with every signed-in request: takes away what belongs to sections that are off,
    and refuses their pages. `path` is the request's path ('' only takes permissions away)."""
    ctx.workspace = await load(ctx)
    off = sections_off(ctx.workspace)
    if not off:
        return
    ctx.perms = ctx.perms - {p for key in off for p in CATALOG[key][5]}
    inner = path.split("/api/pre-sale", 1)[-1] if path else ""
    first = inner.strip("/").split("/", 1)[0]
    lead_part = LEAD_PATH.match(inner)
    for key in off:
        places = CATALOG[key][6]
        if first in places or (lead_part and lead_part.group(1) in places):
            raise HTTPException(status_code=403, detail={"code": "section_off",
                                                         "message": f"{CATALOG[key][1]} is switched off for this company. "
                                                                    "The Business Owner can switch it on in Creation."})


def public(workspace: Optional[dict]) -> dict:
    """What the web app needs to draw the menu and the pages: sent with /options."""
    design = workspace or default_design()
    names = {s["key"]: s for s in design["sections"]}
    sections = [{"key": key, "label": names.get(key, {}).get("label") or name, "icon": names.get(key, {}).get("icon") or icon,
                 "enabled": key not in sections_off(workspace) if workspace else key not in STARTS_OFF}
                for key, name, icon, *_ in sorted(SECTIONS, key=lambda s: _position(design, s[0]))]
    kinds = {k["key"]: k for k in design.get("followup_kinds", [])}
    return {"version": (workspace or {}).get("version", 0), "sections": sections, "stages": Book(workspace).public(),
            # Chosen one by one in the first setup, so the menu shows every section that is on.
            "full_menu": bool((workspace or {}).get("full_menu")),
            "followup_kinds": [{"key": k, "label": kinds.get(k, {}).get("label") or v, "enabled": kinds.get(k, {}).get("enabled", True)}
                               for k, v in FOLLOW_KINDS.items()]}


def _position(design: dict, key: str) -> int:
    order = [s["key"] for s in design.get("sections", [])]
    return order.index(key) if key in order else len(order) + [s[0] for s in SECTIONS].index(key)


# ==================== The design, as it is sent ====================

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Choice = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ListLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
StageKey = Annotated[str, StringConstraints(max_length=20)]


class SectionIn(Body):
    key: Annotated[str, StringConstraints(max_length=20)]
    label: Label
    icon: Annotated[str, StringConstraints(max_length=30)] = ""
    enabled: bool = True


class StageIn(Body):
    key: StageKey
    label: Label
    color: Color = "#64748b"
    enabled: bool = True


class StagesIn(Body):
    presale: Annotated[List[StageIn], Field(max_length=25)]
    sale: Annotated[List[StageIn], Field(max_length=25)]
    closed: Annotated[List[StageIn], Field(max_length=2)]


class FieldIn(Body):
    field_id: Annotated[str, StringConstraints(max_length=40)] = ""
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    field_type: Literal["text", "number", "dropdown", "textarea", "date"]
    options: Annotated[List[Choice], Field(max_length=50)] = []
    required: bool = False
    hidden: bool = False
    builtin: Optional[str] = None  # sent back as it was read; the server decides which fields are built in


class KindIn(Body):
    key: Literal["call", "whatsapp", "email", "meeting", "other"]
    label: Label
    enabled: bool = True


class Design(Body):
    sections: Annotated[List[SectionIn], Field(max_length=len(SECTIONS))]
    stages: StagesIn
    lead_fields: Annotated[List[FieldIn], Field(max_length=30)]
    sources: Annotated[List[ListLine], Field(min_length=1, max_length=60)]
    lost_reasons: Annotated[List[ListLine], Field(min_length=1, max_length=60)]
    followup_kinds: Annotated[List[KindIn], Field(max_length=5)]


class ApplyBody(Design):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


def _unique(names: List[str], what: str) -> List[str]:
    seen = set()
    for name in names:
        if name.lower() in seen:
            raise HTTPException(status_code=400, detail=f"{what}: “{name}” is there twice")
        seen.add(name.lower())
    return names


async def check(ctx: Ctx, design: Design, earlier_ids: frozenset = frozenset()) -> dict:
    """Refuses a design that would break the work or hide leads; gives it as it is saved."""
    from presale.lead_fields import DEFAULT_FIELDS, get_fields

    # Sections: each known one once; the ones that cannot be switched off stay on.
    sections = []
    for s in design.sections:
        if s.key not in CATALOG:
            raise HTTPException(status_code=400, detail=f"There is no section {s.key}")
        if any(x["key"] == s.key for x in sections):
            raise HTTPException(status_code=400, detail=f"The section {s.label} is there twice")
        if not s.enabled and not CATALOG[s.key][4]:
            raise HTTPException(status_code=400, detail=f"{CATALOG[s.key][1]} cannot be switched off")
        sections.append({"key": s.key, "label": s.label, "icon": s.icon if s.icon in ICONS else CATALOG[s.key][2], "enabled": s.enabled})
    sections += [{"key": k, "label": n, "icon": i, "enabled": True} for k, n, i, *_ in SECTIONS if k not in {x["key"] for x in sections}]
    on = {s["key"] for s in sections if s["enabled"]}
    if not on & {"presale", "sale"}:
        raise HTTPException(status_code=400, detail="Keep Pre-sale or Sale switched on: leads need one of them")

    # Stages: built-in ones stay in their own part; own stages are new keys; locked ones stay on.
    parts = {"presale": PRESALE, "sale": SALE, "closed": CLOSED}
    stages, seen = {}, set()
    for part, standard in parts.items():
        rows = []
        for st in getattr(design.stages, part):
            custom = re.match(CUSTOM_KEY, st.key) and part != "closed"
            if st.key not in standard and not custom:
                raise HTTPException(status_code=400, detail=f"The stage {st.label} does not belong here")
            if st.key in seen:
                raise HTTPException(status_code=400, detail=f"The stage {st.label} is there twice")
            if not st.enabled and st.key in LOCKED:
                raise HTTPException(status_code=400, detail=f"{st.label} has its own rules, so it stays on")
            seen.add(st.key)
            rows.append({"key": st.key, "label": st.label, "color": st.color.lower(), "enabled": st.enabled})
        rows += [r for r in default_stages()[part] if r["key"] not in {x["key"] for x in rows}]
        _unique([r["label"] for r in rows if r["enabled"]], "Stage names")
        stages[part] = rows

    # A stage can be switched off or removed only when no open lead is in it.
    applied = Book(ctx.workspace)
    keep = {r["key"] for rows in stages.values() for r in rows if r["enabled"]}
    for part in ("presale", "sale"):
        for key in applied.track(part):
            if key in keep:
                continue
            count = await ctx.db.leads.count_documents({"stage": key, "archived": False})
            if count:
                raise HTTPException(status_code=409, detail={
                    "code": "stage_in_use", "stage": key,
                    "message": f"{count} open lead{'s are' if count > 1 else ' is'} in {applied.name(key)}. "
                               "Move them to another stage first, then switch it off."})

    # Lead fields: the built-in ones stay; new ones get their key here.
    old = {f["field_id"]: f for f in await get_fields(ctx)}
    fields = []
    for f in design.lead_fields:
        before = old.get(f.field_id)
        options = list(dict.fromkeys(f.options)) if f.field_type == "dropdown" else []
        if before and before.get("builtin"):
            fields.append({**before, "label": f.label, "required": f.required, "hidden": False if f.required else f.hidden})
            continue
        if f.field_type == "dropdown" and not options:
            raise HTTPException(status_code=400, detail=f"{f.label}: add at least one choice to the list")
        if before and before["field_type"] != f.field_type:
            raise HTTPException(status_code=400, detail=f"{f.label}: the kind of a field cannot change, because leads keep its values. "
                                                        "Add a new field instead.")
        if f.required and f.hidden:
            raise HTTPException(status_code=400, detail=f"{f.label}: a hidden field cannot be required")
        # A restored version brings back its own fields, so the values leads kept show again.
        same = before or (f.field_id in earlier_ids and f.field_id not in {x["field_id"] for x in fields})
        fields.append({"field_id": f.field_id if same else new_id("cf"), "label": re.sub(r"\s+", " ", f.label),
                       "field_type": f.field_type, "options": options, "required": f.required, "hidden": f.hidden})
    fields += [dict(d, required=False, hidden=False) for d in DEFAULT_FIELDS
               if d.get("builtin") and d["field_id"] not in {x["field_id"] for x in fields}]
    _unique([f["label"] for f in fields], "Lead fields")

    kinds = {k.key: {"key": k.key, "label": k.label, "enabled": k.enabled} for k in design.followup_kinds}
    kinds = [kinds.get(k) or {"key": k, "label": v, "enabled": True} for k, v in FOLLOW_KINDS.items()]
    if not any(k["enabled"] for k in kinds):
        raise HTTPException(status_code=400, detail="Keep at least one kind of follow-up")

    return {"sections": sections, "stages": stages, "lead_fields": fields,
            "sources": _unique(list(design.sources), "Sources"), "lost_reasons": _unique(list(design.lost_reasons), "Lost reasons"),
            "followup_kinds": kinds}


# ==================== Endpoints ====================

def _catalog() -> list:
    return [{"key": k, "label": n, "icon": i, "about": a, "can_switch_off": off} for k, n, i, a, off, *_ in SECTIONS]


async def _current_design(ctx: Ctx) -> dict:
    """The applied design, with the fields, sources and reasons as they are now."""
    from presale.lead_fields import get_fields
    from presale.settings import get_settings
    settings, fields = await get_settings(ctx), await get_fields(ctx)
    base = default_design(settings, fields)
    if not ctx.workspace:
        return base
    return {**base, **{k: ctx.workspace[k] for k in ("sections", "stages", "followup_kinds") if k in ctx.workspace}}


@router.get("/workspace")
async def read_workspace(ctx: Ctx = Depends(allow("workspace.design"))):
    applied = await _current_design(ctx)
    draft = await ctx.db.settings.find_one({"_id": "workspace_draft"}, {"_id": 0})
    counts = {row["_id"]: row["n"] async for row in ctx.db.leads.aggregate([
        {"$match": {"archived": False}}, {"$group": {"_id": "$stage", "n": {"$sum": 1}}}])}
    return {
        "applied": applied, "version": (ctx.workspace or {}).get("version", 0),
        "applied_at": (ctx.workspace or {}).get("applied_at"), "applied_by": (ctx.workspace or {}).get("applied_by"),
        "draft": draft.get("design") if draft else None, "draft_saved_at": draft.get("saved_at") if draft else None,
        "catalog": _catalog(), "icons": sorted(ICONS), "locked_stages": sorted(LOCKED), "stage_counts": counts,
        "limits": {"stages": 25, "lead_fields": 30},
    }


@router.put("/workspace/draft")
async def save_draft(body: Design, ctx: Ctx = Depends(allow("workspace.design"))):
    """Keeps unfinished work. Only the person's own screen uses it until it is applied."""
    await ctx.db.settings.update_one({"_id": "workspace_draft"}, {"$set": {
        "design": body.model_dump(), "saved_at": now_iso(), "saved_by": ctx.user["name"]}}, upsert=True)
    return {"saved_at": now_iso()}


@router.delete("/workspace/draft")
async def drop_draft(ctx: Ctx = Depends(allow("workspace.design"))):
    await ctx.db.settings.delete_one({"_id": "workspace_draft"})
    return {"dropped": True}


async def _apply(ctx: Ctx, design: dict, note: str, restored_from: int = 0, extra: dict = None) -> dict:
    from presale.lead_fields import _save as save_fields
    before = ctx.workspace or {}
    version = int(before.get("version", 0)) + 1
    stamp = now_iso()
    workspace = {"version": version, "sections": design["sections"], "stages": design["stages"],
                 "followup_kinds": design["followup_kinds"], "applied_at": stamp, "applied_by": ctx.user["name"], **(extra or {})}
    # Only one apply wins when two people press it at once.
    busy = HTTPException(status_code=409, detail="Somebody else applied a design just now. Open Creation again to see it.")
    try:
        done = await ctx.db.settings.update_one(
            {"_id": "workspace", "version": before.get("version", 0)} if before else {"_id": "workspace", "version": {"$exists": False}},
            {"$set": workspace}, upsert=not before)
    except DuplicateKeyError:
        raise busy
    if before and not done.matched_count:
        raise busy
    await save_fields(ctx, design["lead_fields"])
    await ctx.db.settings.update_one({"_id": "settings"}, {"$set": {"sources": design["sources"], "lost_reasons": design["lost_reasons"]}})
    await ctx.db.workspace_versions.insert_one({
        "version": version, "design": design, "note": note, "restored_from": restored_from or None,
        "at": stamp, "by": ctx.user["name"], "user_id": ctx.uid})
    await ctx.db.settings.delete_one({"_id": "workspace_draft"})
    off = [s["label"] for s in design["sections"] if not s["enabled"]]
    text = f"Restored version {restored_from} as version {version}" if restored_from else f"Applied workspace version {version}"
    await audit(ctx, "workspace.applied", "settings", None, text + (f": {note}" if note else ""),
                {"version": version, "sections_off": off})
    ctx.workspace = workspace
    return {"version": version, "applied_at": stamp}


@router.post("/workspace/apply")
async def apply_design(body: ApplyBody, ctx: Ctx = Depends(allow("workspace.design"))):
    design = await check(ctx, Design(**body.model_dump(exclude={"note"})))
    return await _apply(ctx, design, body.note)


# ==================== The first setup of a new company ====================

def _setup_open(ctx: Ctx) -> bool:
    return ctx.is_owner and bool(ctx.company.get("setup_open")) and not ctx.workspace


async def _close_setup(ctx: Ctx):
    await platform.companies.update_one({"company_id": ctx.company["company_id"]}, {"$unset": {"setup_open": ""}})


@router.get("/workspace/setup")
async def setup_state(ctx: Ctx = Depends(allow("workspace.design"))):
    return {"open": _setup_open(ctx)}


@router.post("/workspace/setup")
async def finish_setup(body: Design, ctx: Ctx = Depends(allow("workspace.design"))):
    if not _setup_open(ctx):
        raise HTTPException(status_code=409, detail="The setup is already done. Change your workspace in Creation.")
    done = await _apply(ctx, await check(ctx, body), "First setup", extra={"full_menu": True})
    await _close_setup(ctx)
    return done


@router.post("/workspace/setup/skip")
async def skip_setup(ctx: Ctx = Depends(allow("workspace.design"))):
    if _setup_open(ctx):
        await _close_setup(ctx)
        await ctx.db.settings.delete_one({"_id": "workspace_draft"})
        await audit(ctx, "workspace.setup_skipped", "settings", None, "Skipped the setup and started with the standard workspace")
    return {"skipped": True}


@router.get("/workspace/versions")
async def versions(ctx: Ctx = Depends(allow("workspace.design"))):
    rows = await ctx.db.workspace_versions.find({}, {"_id": 0, "design": 0}).sort("version", -1).to_list(MAX_VERSIONS_SHOWN)
    return {"versions": rows, "current": (ctx.workspace or {}).get("version", 0)}


@router.get("/workspace/versions/{version}")
async def read_version(version: int, ctx: Ctx = Depends(allow("workspace.design"))):
    row = await ctx.db.workspace_versions.find_one({"version": version}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="There is no such version")
    return row


@router.post("/workspace/versions/{version}/restore")
async def restore(version: int, ctx: Ctx = Depends(allow("workspace.design"))):
    """Applies an earlier version again, as a new version. It is checked like a new design."""
    row = await ctx.db.workspace_versions.find_one({"version": version}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="There is no such version")
    old = row["design"]
    fields = [{k: f.get(k) for k in ("field_id", "label", "field_type", "options", "required", "hidden")} for f in old["lead_fields"]]
    design = await check(ctx, Design(**{**old, "lead_fields": [{**f, "options": f["options"] or [],
                                                                    "required": bool(f["required"]), "hidden": bool(f["hidden"])}
                                                                   for f in fields]}),
                         earlier_ids=frozenset(f["field_id"] for f in fields if f.get("field_id")))
    return await _apply(ctx, design, "", restored_from=version)
