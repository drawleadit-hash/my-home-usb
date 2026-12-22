"""
Creation: each company designs its own Client Relations workspace, as in Pre-Sales.

A design names the sections of the menu (on or off, their names, icons and order), the
pre-construction tasks (names, order, on or off, and the company's own tasks), the ways the
team takes money, the building types, and two rules for payments: whether a stage must be
requested (by Planning) before CRE collects it, and whether the accountant approves each payment.

    GET  /workspace                        what is applied, the saved draft, and what can be chosen
    PUT  /workspace/draft                  keeps a draft; nothing changes for the team
    POST /workspace/apply                  checks the design and makes it the company's workspace
    GET  /workspace/versions               every applied version
    POST /workspace/versions/{n}/restore   applies an earlier version again

A section that is off is hidden and its server pages answer "switched off"; nothing is deleted.
"""
import re
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints
from pymongo.errors import DuplicateKeyError

from presale.fields import Body
from cre.access import Ctx, allow, audit
from cre.store import now_iso

router = APIRouter()

# key, name, icon (lucide name, drawn by the web app), what it is, can it be switched off,
# permissions it takes away when off, first parts of the API paths it closes when off.
SECTIONS = [
    ("dashboard", "Dashboard", "LayoutDashboard", "Money, projects and today's work at a glance.", False, (), ()),
    ("payments", "Payment Schedule", "CalendarClock", "Every payment stage: requests, collections, partial and collected.", True,
     ("payments.collect", "payments.request", "payments.schedule"), ("payments", "stages")),
    ("estimates", "Final Estimate", "FileText", "Planning prepares it; CRE approves, reviews or sends it to the client.", True,
     ("estimates.view", "estimates.prepare", "estimates.approve"), ("estimates",)),
    ("precon", "Pre-Construction", "HardHat", "Bhoomi pooja, soil test, approvals and every task before the work starts.", True,
     ("precon.update",), ("precon",)),
    ("cheques", "Cheque Management", "Landmark", "Every cheque from clients: deposit, clear, bounce and reminders.", True,
     ("cheques.manage",), ("cheques",)),
    ("transfers", "DT Requests", "ArrowRightLeft", "Clients paying a vendor directly: request, receive and approve.", True,
     ("transfers.request", "transfers.receive", "transfers.approve"), ("transfers",)),
    ("additions", "Additional Costs", "ClipboardList", "Extra work: client approval, CRE approval, then collection.", True,
     ("additions.edit", "additions.approve"), ("additions",)),
    ("projects", "Projects", "Building2", "Every project with its client, value, team and history.", False, (), ()),
    ("collections", "Collections", "ReceiptText", "Every payment collected, and the accountant's approval.", True,
     ("payments.verify",), ("receipts",)),
    ("people", "People", "Users", "The logins of your team and their roles.", False, (), ()),
    ("audit", "Audit log", "ShieldCheck", "Who changed what, and when.", True, ("audit.view",), ("audit",)),
    ("settings", "Settings", "Settings2", "Company details, the standard payment schedule and permissions.", False, (), ()),
    ("creation", "Creation", "Wand2", "Design this workspace.", False, (), ()),
]
CATALOG = {s[0]: s for s in SECTIONS}
ICONS = frozenset({
    "LayoutDashboard", "CalendarClock", "FileText", "HardHat", "Landmark", "ArrowRightLeft", "ClipboardList", "Building2",
    "ReceiptText", "Users", "ShieldCheck", "Settings2", "Wand2", "Wallet", "Banknote", "IndianRupee", "Calculator", "Handshake",
    "Home", "Hammer", "CalendarDays", "BadgeCheck", "FileCheck", "Headset", "Briefcase", "Star", "Target",
})

PRECON = [("bhoomi_pooja", "Bhoomi Pooja"), ("soil_test", "Soil Test"), ("structural_approval", "Structural Approval"),
          ("hut", "Hut"), ("borewell", "Borewell"), ("agreement", "Agreement"), ("eb_connection", "EB Connection")]
CUSTOM_PRECON = r"^pc_[a-z0-9]{8}$"
MODES = {"cash": "Cash", "cheque": "Cheque", "bank_transfer": "Bank transfer", "upi": "UPI", "card": "Card"}
BUILDINGS = ["Residential", "Commercial", "Industrial", "Mixed use"]
LEAD_PATH = re.compile(r"^/projects/[^/]+/(schedule|additions|transfers)(/|$)")
PATH_SECTION = {"schedule": "payments", "additions": "additions", "transfers": "transfers"}
MAX_VERSIONS_SHOWN = 50


def default_design() -> dict:
    return {
        "sections": [{"key": k, "label": n, "icon": i, "enabled": True} for k, n, i, *_ in SECTIONS],
        "precon_stages": [{"key": k, "label": n, "enabled": True} for k, n in PRECON],
        "payment_modes": [{"key": k, "label": v, "enabled": True} for k, v in MODES.items()],
        "building_types": list(BUILDINGS),
        "payments": {"require_request": False, "accountant_approval": True},
    }


def design_of(ctx: Ctx) -> dict:
    """The applied design, or the standard one."""
    return {**default_design(), **{k: v for k, v in (ctx.workspace or {}).items() if k in default_design()}}


def precon_stages(ctx: Ctx, every: bool = False) -> list:
    return [s for s in design_of(ctx)["precon_stages"] if every or s["enabled"]]


def mode_names(ctx: Ctx) -> dict:
    return {m["key"]: m["label"] for m in design_of(ctx)["payment_modes"]} | {"direct_transfer": "Direct transfer"}


def modes_on(ctx: Ctx) -> set:
    return {m["key"] for m in design_of(ctx)["payment_modes"] if m["enabled"]}


def payment_rules(ctx: Ctx) -> dict:
    return design_of(ctx)["payments"]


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
    inner = path.split("/api/client-relations", 1)[-1] if path else ""
    first = inner.strip("/").split("/", 1)[0]
    nested = LEAD_PATH.match(inner)
    for key in off:
        if first in CATALOG[key][6] or (nested and PATH_SECTION[nested.group(1)] == key):
            raise HTTPException(status_code=403, detail={"code": "section_off",
                                                         "message": f"{CATALOG[key][1]} is switched off for this company. "
                                                                    "The Business Owner can switch it on in Creation."})


def public(workspace: Optional[dict]) -> dict:
    """What the web app needs to draw the menu and the pages: sent with /options."""
    design = {**default_design(), **{k: v for k, v in (workspace or {}).items() if k in default_design()}}
    names = {s["key"]: s for s in design["sections"]}
    off = sections_off(workspace)
    order = [s["key"] for s in design["sections"]]
    rows = sorted(SECTIONS, key=lambda s: order.index(s[0]) if s[0] in order else len(order))
    return {"version": (workspace or {}).get("version", 0),
            "sections": [{"key": k, "label": names.get(k, {}).get("label") or n, "icon": names.get(k, {}).get("icon") or i,
                          "enabled": k not in off} for k, n, i, *_ in rows],
            "precon_stages": design["precon_stages"], "payment_modes": design["payment_modes"],
            "building_types": design["building_types"], "payments": design["payments"]}


# ==================== The design, as it is sent ====================

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
ListLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class SectionIn(Body):
    key: Annotated[str, StringConstraints(max_length=20)]
    label: Label
    icon: Annotated[str, StringConstraints(max_length=30)] = ""
    enabled: bool = True


class PreconIn(Body):
    key: Annotated[str, StringConstraints(max_length=30)]
    label: Label
    enabled: bool = True


class ModeIn(Body):
    key: Literal["cash", "cheque", "bank_transfer", "upi", "card"]
    label: Label
    enabled: bool = True


class RulesIn(Body):
    require_request: bool = False
    accountant_approval: bool = True


class Design(Body):
    sections: Annotated[List[SectionIn], Field(max_length=len(SECTIONS))]
    precon_stages: Annotated[List[PreconIn], Field(max_length=20)]
    payment_modes: Annotated[List[ModeIn], Field(max_length=len(MODES))]
    building_types: Annotated[List[ListLine], Field(min_length=1, max_length=30)]
    payments: RulesIn


class ApplyBody(Design):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


def _unique(names: List[str], what: str) -> List[str]:
    seen = set()
    for name in names:
        if name.lower() in seen:
            raise HTTPException(status_code=400, detail=f"{what}: “{name}” is there twice")
        seen.add(name.lower())
    return names


def check(design: Design) -> dict:
    """Refuses a design that would break the work; gives it as it is saved."""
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
    rules = design.payments.model_dump()
    if rules["accountant_approval"] and "collections" not in on:
        raise HTTPException(status_code=400, detail="The accountant approves payments in Collections: keep Collections on, "
                                                    "or switch off the accountant's approval under Payment Schedule.")

    standard = dict(PRECON)
    stages = []
    for st in design.precon_stages:
        if st.key not in standard and not re.match(CUSTOM_PRECON, st.key):
            raise HTTPException(status_code=400, detail=f"The task {st.label} does not belong here")
        if any(x["key"] == st.key for x in stages):
            raise HTTPException(status_code=400, detail=f"The task {st.label} is there twice")
        stages.append({"key": st.key, "label": st.label, "enabled": st.enabled})
    # A built-in task that was left out stays, switched off, so projects keep its record.
    stages += [{"key": k, "label": n, "enabled": False} for k, n in PRECON if k not in {x["key"] for x in stages}]
    _unique([s["label"] for s in stages if s["enabled"]], "Pre-construction tasks")
    if "precon" in on and not any(s["enabled"] for s in stages):
        raise HTTPException(status_code=400, detail="Keep at least one pre-construction task, or switch Pre-Construction off")

    modes = {m.key: {"key": m.key, "label": m.label, "enabled": m.enabled} for m in design.payment_modes}
    modes = [modes.get(k) or {"key": k, "label": v, "enabled": False} for k, v in MODES.items()]
    if not any(m["enabled"] for m in modes):
        raise HTTPException(status_code=400, detail="Keep at least one way to take payments")
    _unique([m["label"] for m in modes], "Payment modes")

    return {"sections": sections, "precon_stages": stages, "payment_modes": modes,
            "building_types": _unique(list(design.building_types), "Building types"), "payments": rules}


# ==================== Endpoints ====================

def _catalog() -> list:
    return [{"key": k, "label": n, "icon": i, "about": a, "can_switch_off": off} for k, n, i, a, off, *_ in SECTIONS]


@router.get("/workspace")
async def read_workspace(ctx: Ctx = Depends(allow("workspace.design"))):
    draft = await ctx.db.settings.find_one({"_id": "workspace_draft"}, {"_id": 0})
    counts = {}
    async for p in ctx.db.projects.find({"archived": False, "status": "active"}, {"_id": 0, "pre_construction": 1}):
        for key, st in (p.get("pre_construction") or {}).items():
            if st.get("status") in ("scheduled", "completed"):
                counts[key] = counts.get(key, 0) + 1
    ws = ctx.workspace or {}
    return {
        "applied": design_of(ctx), "version": ws.get("version", 0), "applied_at": ws.get("applied_at"),
        "applied_by": ws.get("applied_by"), "draft": draft.get("design") if draft else None,
        "draft_saved_at": draft.get("saved_at") if draft else None, "catalog": _catalog(), "icons": sorted(ICONS),
        "precon_counts": counts, "projects": await ctx.db.projects.count_documents({"archived": False}),
    }


@router.put("/workspace/draft")
async def save_draft(body: Design, ctx: Ctx = Depends(allow("workspace.design"))):
    """Keeps unfinished work. Nothing changes for the team until it is applied."""
    await ctx.db.settings.update_one({"_id": "workspace_draft"}, {"$set": {
        "design": body.model_dump(), "saved_at": now_iso(), "saved_by": ctx.user["name"]}}, upsert=True)
    return {"saved_at": now_iso()}


@router.delete("/workspace/draft")
async def drop_draft(ctx: Ctx = Depends(allow("workspace.design"))):
    await ctx.db.settings.delete_one({"_id": "workspace_draft"})
    return {"dropped": True}


async def _apply(ctx: Ctx, design: dict, note: str, restored_from: int = 0) -> dict:
    before = ctx.workspace or {}
    version = int(before.get("version", 0)) + 1
    stamp = now_iso()
    workspace = {"version": version, **design, "applied_at": stamp, "applied_by": ctx.user["name"]}
    busy = HTTPException(status_code=409, detail="Somebody else applied a design just now. Open Creation again to see it.")
    try:
        done = await ctx.db.settings.update_one(
            {"_id": "workspace", "version": before.get("version", 0)} if before else {"_id": "workspace", "version": {"$exists": False}},
            {"$set": workspace}, upsert=not before)
    except DuplicateKeyError:
        raise busy
    if before and not done.matched_count:
        raise busy
    await ctx.db.workspace_versions.insert_one({
        "version": version, "design": design, "note": note, "restored_from": restored_from or None,
        "at": stamp, "by": ctx.user["name"], "user_id": ctx.uid})
    await ctx.db.settings.delete_one({"_id": "workspace_draft"})
    text = f"Restored version {restored_from} as version {version}" if restored_from else f"Applied workspace version {version}"
    await audit(ctx, "workspace.applied", "settings", None, text + (f": {note}" if note else ""),
                {"version": version, "sections_off": [s["label"] for s in design["sections"] if not s["enabled"]]})
    ctx.workspace = workspace
    return {"version": version, "applied_at": stamp}


@router.post("/workspace/apply")
async def apply_design(body: ApplyBody, ctx: Ctx = Depends(allow("workspace.design"))):
    return await _apply(ctx, check(Design(**body.model_dump(exclude={"note"}))), body.note)


@router.get("/workspace/versions")
async def versions(ctx: Ctx = Depends(allow("workspace.design"))):
    rows = await ctx.db.workspace_versions.find({}, {"_id": 0, "design": 0}).sort("version", -1).to_list(MAX_VERSIONS_SHOWN)
    return {"versions": rows, "current": (ctx.workspace or {}).get("version", 0)}


@router.post("/workspace/versions/{version}/restore")
async def restore(version: int, ctx: Ctx = Depends(allow("workspace.design"))):
    """Applies an earlier version again, as a new version. It is checked like a new design."""
    row = await ctx.db.workspace_versions.find_one({"version": version}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="There is no such version")
    return await _apply(ctx, check(Design(**row["design"])), "", restored_from=version)
