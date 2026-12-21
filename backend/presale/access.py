"""
Who is asking, and what they may do.

Every endpoint names the permission it needs: `ctx: Ctx = Depends(allow("boq.edit"))`.
A person sees the leads of the parts their role works on: Pre-sale ("presale.view"),
Sale ("sale.view") or both. Without "leads.view_all" only the ones they own, estimate or
visit. Everything under a lead (visits, BOQ, proposals, ...) follows the lead.
"""
import hashlib
from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, HTTPException, Request

from presale.plans import gate
from presale.store import company_db, new_id, now, now_iso, platform

COOKIE = "presale_session"
COOKIE_PATH = "/api/pre-sale"
SESSION_HOURS = 24

ROLES = {
    "presales_executive": "Pre-Sales Executive",
    "presales_manager": "Pre-Sales Manager",
    "estimation_engineer": "Estimation Engineer",
    "sales_executive": "Sales Executive",
    "sales_manager": "Sales Manager",
    "accountant": "Accountant",
    "business_owner": "Business Owner",
}
OWNER = "business_owner"

# key, group, what it lets a person do
PERMISSIONS = [
    ("presale.view", "Leads", "Work on Pre-sale leads"),
    ("sale.view", "Leads", "Work on Sale leads"),
    ("leads.view_all", "Leads", "See every lead, not only their own"),
    ("leads.create", "Leads", "Add an enquiry"),
    ("leads.edit", "Leads", "Change lead details and move the stage"),
    ("leads.assign", "Leads", "Give a lead to another person"),
    ("leads.archive", "Leads", "Archive and restore leads"),
    ("leads.export", "Leads", "Download the lead list"),
    ("leads.qualify", "Leads", "Qualify and score a lead"),
    ("requirements.edit", "Requirements and visits", "Record customer requirements"),
    ("visits.schedule", "Requirements and visits", "Schedule and cancel site visits"),
    ("visits.report", "Requirements and visits", "Write site visit reports"),
    ("boq.view", "BOQ and estimation", "See BOQs with selling rates"),
    ("boq.edit", "BOQ and estimation", "Build BOQs and estimates"),
    ("boq.approve", "BOQ and estimation", "Approve estimates"),
    ("cost.view", "BOQ and estimation", "See our cost, overheads and profit"),
    ("rates.manage", "BOQ and estimation", "Change the rate library"),
    ("proposals.view", "Proposals and quotations", "See proposals"),
    ("proposals.edit", "Proposals and quotations", "Write and send proposals"),
    ("proposals.approve", "Proposals and quotations", "Approve proposals"),
    ("quotations.view", "Proposals and quotations", "See quotations"),
    ("quotations.edit", "Proposals and quotations", "Make and send quotations"),
    ("quotations.approve", "Proposals and quotations", "Approve quotations within the discount limit"),
    ("followups.manage", "Follow-up and deals", "Add and finish follow-ups"),
    ("deals.close", "Follow-up and deals", "Close a deal with its amount, or mark it lost"),
    ("deals.approve", "Follow-up and deals", "Approve a closed deal as the accountant, or send it back"),
    ("deals.reopen", "Follow-up and deals", "Open a closed deal again"),
    ("reports.view", "Management", "See reports and analytics"),
    ("settings.manage", "Management", "Change Pre-Sales settings"),
    ("users.manage", "Management", "Add people and change their roles"),
    ("audit.view", "Management", "See the audit log"),
    ("workspace.design", "Management", "Design the workspace in Creation"),
]
ALL = frozenset(p[0] for p in PERMISSIONS)

DEFAULTS = {
    "presales_executive": frozenset({
        "presale.view", "leads.create", "leads.edit", "leads.qualify", "requirements.edit", "visits.schedule", "visits.report",
        "boq.view", "proposals.view", "proposals.edit", "quotations.view", "followups.manage"}),
    "presales_manager": frozenset({
        "presale.view", "leads.view_all", "leads.create", "leads.edit", "leads.assign", "leads.archive", "leads.export", "leads.qualify",
        "requirements.edit", "visits.schedule", "visits.report", "boq.view", "boq.approve", "cost.view",
        "proposals.view", "proposals.edit", "proposals.approve", "quotations.view", "quotations.edit",
        "followups.manage", "deals.close", "reports.view", "audit.view"}),
    "estimation_engineer": frozenset({
        "presale.view", "sale.view", "requirements.edit", "visits.report", "boq.view", "boq.edit", "cost.view", "rates.manage", "proposals.view"}),
    "sales_executive": frozenset({
        "sale.view", "leads.edit", "leads.qualify", "requirements.edit", "visits.schedule", "followups.manage", "deals.close"}),
    "sales_manager": frozenset({
        "sale.view", "leads.view_all", "leads.create", "leads.edit", "leads.assign", "leads.export", "leads.qualify", "requirements.edit",
        "visits.schedule", "boq.view", "cost.view", "proposals.view", "proposals.edit", "proposals.approve",
        "quotations.view", "quotations.edit", "quotations.approve", "followups.manage", "deals.close", "deals.reopen",
        "reports.view"}),
    "accountant": frozenset({"sale.view", "leads.view_all", "deals.approve", "reports.view"}),
    OWNER: ALL,
}

# A permission that is useless, or unsafe, without another one.
NEEDS = {
    "boq.edit": "cost.view", "boq.approve": "cost.view", "cost.view": "boq.view", "rates.manage": "cost.view",
    "proposals.edit": "proposals.view", "proposals.approve": "proposals.view",
    "quotations.edit": "quotations.view", "quotations.approve": "quotations.view",
}


# Permissions that came later, by the version that brought them. A company that chose its
# permissions before gets the standard choice for these, until the owner saves again.
PERMISSIONS_VERSION = 2
ADDED = {2: frozenset({"presale.view", "sale.view", "deals.approve"})}


def role_names(company: dict) -> dict:
    """Role key -> name: the standard roles, the ones this company made, then the owner."""
    own = {r["key"]: r["name"] for r in company.get("custom_roles") or []}
    return {**{r: n for r, n in ROLES.items() if r != OWNER}, **own, OWNER: ROLES[OWNER]}


def role_permissions(company: dict, role: str) -> frozenset:
    """The company's own choice for a role, else the standard one. The owner has all."""
    if role == OWNER:
        return ALL
    standard = DEFAULTS.get(role, frozenset())
    saved = (company.get("role_permissions") or {}).get(role)
    if saved is None:
        return standard
    have = frozenset(saved) & ALL
    for version, keys in ADDED.items():
        if company.get("permissions_version", 1) < version:
            have |= standard & keys
    return have


@dataclass
class Ctx:
    user: dict
    company: dict
    db: object
    perms: frozenset = field(default_factory=frozenset)
    ip: str = ""
    workspace: Optional[dict] = None  # the applied design from Creation; None: the standard

    @property
    def uid(self) -> str:
        return self.user["user_id"]

    @property
    def is_owner(self) -> bool:
        return self.user["role"] == OWNER

    def can(self, permission: str) -> bool:
        return permission in self.perms

    def need(self, permission: str):
        if permission not in self.perms:
            raise HTTPException(status_code=403, detail="Your role does not allow this. Ask the Business Owner for access.")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    from routes.auth import _real_client_ip
    return _real_client_ip(request)


async def signed_in(request: Request) -> Ctx:
    """The signed-in person, also when they still have to choose a new password."""
    token = request.cookies.get(COOKIE)
    session = await platform.sessions.find_one({"token_hash": hash_token(token)}) if token else None
    if not session or session["expires_at"].replace(tzinfo=now().tzinfo) < now():
        raise HTTPException(status_code=401, detail="Please sign in")
    user = await platform.users.find_one({"user_id": session["user_id"]}, {"_id": 0, "password_hash": 0})
    company = await platform.companies.find_one({"company_id": user["company_id"]}, {"_id": 0}) if user else None
    if not user or not user.get("is_active") or not company:
        raise HTTPException(status_code=401, detail="Please sign in")
    if company.get("status") != "active":
        raise HTTPException(status_code=403, detail="This company account is not active.")
    from presale.upgrade import upgrade
    company = await upgrade(company)
    return Ctx(user=user, company=company, db=company_db(company), perms=role_permissions(company, user["role"]),
               ip=client_ip(request))


async def current(request: Request, ctx: Ctx = Depends(signed_in)) -> Ctx:
    if ctx.user.get("must_change_password"):
        raise HTTPException(status_code=403, detail={"code": "must_change_password",
                                                     "message": "Choose your own password first."})
    gate(ctx.company)  # a plan is chosen and the trial has not ended
    from presale.workspace import apply_sections
    await apply_sections(ctx, request.url.path)  # sections switched off in Creation
    return ctx


def allow(*permissions: str):
    """Dependency: signed in, with at least one of these permissions."""
    unknown = set(permissions) - ALL
    if unknown:
        raise RuntimeError(f"Unknown permission: {unknown}")

    async def check(ctx: Ctx = Depends(current)) -> Ctx:
        if not any(ctx.can(p) for p in permissions):
            ctx.need(permissions[0])
        return ctx
    return check


# ==================== Which leads a person may see ====================

TRACKS = ("presale", "sale")


def my_tracks(ctx: Ctx) -> list:
    return [t for t in TRACKS if ctx.can(f"{t}.view")]


def lead_scope(ctx: Ctx) -> dict:
    tracks = my_tracks(ctx)
    parts = [] if len(tracks) == len(TRACKS) else [{"track": {"$in": tracks}}]
    if not ctx.can("leads.view_all"):
        parts.append({"$or": [{"owner_id": ctx.uid}, {"estimator_id": ctx.uid}, {"visit_user_ids": ctx.uid}]})
    return {"$and": parts} if len(parts) > 1 else parts[0] if parts else {}


async def load_lead(ctx: Ctx, lead_id: str, change: bool = False) -> dict:
    """The lead, or 404 when it does not exist or is not theirs to see.
    `change`: also refuse a closed or archived lead."""
    lead = await ctx.db.leads.find_one({"$and": [{"lead_id": lead_id}, lead_scope(ctx)]}, {"_id": 0})
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if change:
        if lead.get("archived"):
            raise HTTPException(status_code=409, detail="This lead is archived. Restore it first.")
        if lead["stage"] in ("won", "lost"):
            raise HTTPException(status_code=409, detail="This deal is closed. Open it again to make changes.")
    return lead


async def under_my_leads(ctx: Ctx) -> dict:
    """Filter for records that belong to a lead (visits, estimates, ...)."""
    scope = lead_scope(ctx)
    if not scope:
        return {}
    ids = await ctx.db.leads.distinct("lead_id", scope)
    return {"lead_id": {"$in": ids}}


async def load_child(ctx: Ctx, collection: str, key: str, value: str, change: bool = False):
    """(record, its lead) when the person may see the lead."""
    doc = await ctx.db[collection].find_one({key: value}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    return doc, await load_lead(ctx, doc["lead_id"], change)


# ==================== Records of what happened ====================

async def audit(ctx: Ctx, action: str, entity: str, entity_id: Optional[str], text: str, details: Optional[dict] = None):
    await ctx.db.audit.insert_one({
        "audit_id": new_id("aud"), "at": now_iso(), "user_id": ctx.uid, "user_name": ctx.user["name"],
        "role": ctx.user["role"], "action": action, "entity": entity, "entity_id": entity_id, "text": text,
        "details": details or {}, "ip": ctx.ip})


async def timeline(ctx: Ctx, lead_id: str, kind: str, text: str, note: str = ""):
    await ctx.db.activities.insert_one({
        "activity_id": new_id("act"), "lead_id": lead_id, "kind": kind, "text": text, "note": note,
        "user_id": ctx.uid, "user_name": ctx.user["name"], "at": now_iso()})
    await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {"last_activity_at": now_iso()}})


async def record(ctx: Ctx, action: str, entity: str, entity_id: str, lead_id: str, text: str,
                 details: Optional[dict] = None, note: str = ""):
    """An important step: on the lead's timeline and in the audit log."""
    await timeline(ctx, lead_id, "system", text, note)
    await audit(ctx, action, entity, entity_id, text, {"lead_id": lead_id, **(details or {})})


async def people(ctx: Ctx) -> dict:
    """user_id -> name, for this company only."""
    return {u["user_id"]: u["name"] async for u in platform.users.find(
        {"company_id": ctx.company["company_id"]}, {"_id": 0, "user_id": 1, "name": 1})}


async def check_person(ctx: Ctx, user_id: str, permission: str = "") -> dict:
    """An active person of this company, who may do the work being given to them."""
    user = await platform.users.find_one(
        {"user_id": user_id, "company_id": ctx.company["company_id"], "is_active": True}, {"_id": 0, "password_hash": 0})
    if not user:
        raise HTTPException(status_code=400, detail="Choose an active person from your team")
    if permission and permission not in role_permissions(ctx.company, user["role"]):
        raise HTTPException(status_code=400, detail=f"{user['name']} ({role_names(ctx.company)[user['role']]}) cannot do this work")
    return user
