"""
Who is asking, and what they may do.

Every endpoint names the permission it needs: `ctx: Ctx = Depends(allow("payments.collect"))`.
Without "projects.view_all" a person sees only the projects they look after as CRE or as
planner. Everything under a project (payment stages, receipts, cheques, the final estimate,
additional costs, direct transfers) follows the project.
"""
import hashlib
from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, HTTPException, Request

from presale.plans import gate
from cre.store import company_db, new_id, now, now_iso, platform

COOKIE = "cre_session"
COOKIE_PATH = "/api/client-relations"
SESSION_HOURS = 24

ROLES = {
    "cre_executive": "CRE Executive",
    "cre_manager": "CRE Manager",
    "planning": "Planning Engineer",
    "accountant": "Accountant",
    "business_owner": "Business Owner",
}
OWNER = "business_owner"

# key, group, what it lets a person do
PERMISSIONS = [
    ("projects.view_all", "Projects", "See every project, not only their own"),
    ("projects.create", "Projects", "Add a project"),
    ("projects.edit", "Projects", "Change project details and status"),
    ("projects.assign", "Projects", "Give a project to another CRE or planner"),
    ("projects.archive", "Projects", "Archive and restore projects"),
    ("payments.view", "Payments", "See payment schedules and collections"),
    ("payments.schedule", "Payments", "Change a project's payment schedule"),
    ("payments.request", "Payments", "Request a stage payment from the client"),
    ("payments.collect", "Payments", "Collect payments, or refuse a payment request"),
    ("payments.verify", "Payments", "Approve or reject collected payments"),
    ("cheques.manage", "Payments", "Deposit, clear and bounce cheques"),
    ("estimates.view", "Final estimates", "See final estimates"),
    ("estimates.prepare", "Final estimates", "Prepare final estimates and send them to CRE"),
    ("estimates.approve", "Final estimates", "Approve, review and send final estimates to the client"),
    ("precon.update", "Pre-construction", "Schedule and complete pre-construction tasks"),
    ("additions.edit", "Additional costs", "Add additional costs and record the client's answer"),
    ("additions.approve", "Additional costs", "Approve additional costs for collection"),
    ("transfers.request", "Direct transfers", "Raise a direct transfer request"),
    ("transfers.receive", "Direct transfers", "Mark a direct transfer as paid by the client"),
    ("transfers.approve", "Direct transfers", "Approve direct transfers, or send them back"),
    ("settings.manage", "Management", "Change settings"),
    ("users.manage", "Management", "Add people and change their roles"),
    ("audit.view", "Management", "See the audit log"),
    ("workspace.design", "Management", "Design the workspace in Creation"),
]
ALL = frozenset(p[0] for p in PERMISSIONS)

DEFAULTS = {
    "cre_executive": frozenset({
        "projects.create", "projects.edit", "payments.view", "payments.collect", "estimates.view", "estimates.approve",
        "precon.update", "additions.edit", "transfers.receive"}),
    "cre_manager": frozenset({
        "projects.view_all", "projects.create", "projects.edit", "projects.assign", "projects.archive", "payments.view",
        "payments.schedule", "payments.collect", "estimates.view", "estimates.approve", "precon.update", "additions.edit",
        "additions.approve", "transfers.request", "transfers.receive", "audit.view"}),
    "planning": frozenset({
        "projects.view_all", "payments.view", "payments.schedule", "payments.request", "estimates.view", "estimates.prepare",
        "precon.update", "additions.edit", "transfers.request"}),
    "accountant": frozenset({
        "projects.view_all", "payments.view", "payments.verify", "cheques.manage", "estimates.view", "transfers.request",
        "transfers.approve"}),
    OWNER: ALL,
}

# A permission that is useless without another one.
NEEDS = {
    "payments.schedule": "payments.view", "payments.request": "payments.view", "payments.collect": "payments.view",
    "payments.verify": "payments.view", "cheques.manage": "payments.view",
    "estimates.prepare": "estimates.view", "estimates.approve": "estimates.view",
}


def role_permissions(company: dict, role: str) -> frozenset:
    """The company's own choice for a role, else the standard one. The owner has all."""
    if role == OWNER:
        return ALL
    saved = (company.get("role_permissions") or {}).get(role)
    return DEFAULTS.get(role, frozenset()) if saved is None else frozenset(saved) & ALL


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
    def name(self) -> str:
        return self.user["name"]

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
    return Ctx(user=user, company=company, db=company_db(company), perms=role_permissions(company, user["role"]),
               ip=client_ip(request))


async def current(request: Request, ctx: Ctx = Depends(signed_in)) -> Ctx:
    if ctx.user.get("must_change_password"):
        raise HTTPException(status_code=403, detail={"code": "must_change_password", "message": "Choose your own password first."})
    gate(ctx.company)  # a plan is chosen and the trial has not ended
    from cre.workspace import apply_sections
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


# ==================== Which projects a person may see ====================

def project_scope(ctx: Ctx) -> dict:
    if ctx.can("projects.view_all"):
        return {}
    return {"$or": [{"cre_id": ctx.uid}, {"planner_id": ctx.uid}]}


async def load_project(ctx: Ctx, project_id: str, change: bool = False) -> dict:
    """The project, or 404 when it does not exist or is not theirs to see.
    `change`: also refuse an archived or cancelled project."""
    project = await ctx.db.projects.find_one({"$and": [{"project_id": project_id}, project_scope(ctx)]}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if change:
        if project.get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived. Restore it first.")
        if project.get("status") == "cancelled":
            raise HTTPException(status_code=409, detail="This project is cancelled. Make it active again to change it.")
    return project


async def visible_ids(ctx: Ctx, live: bool = True) -> Optional[list]:
    """The ids of the projects this person may see (live: not archived or cancelled); None means every project."""
    query = {"archived": False, "status": {"$ne": "cancelled"}} if live else {}
    scope = project_scope(ctx)
    if not scope and not live:
        return None
    return await ctx.db.projects.distinct("project_id", {**query, **scope})


async def under_my_projects(ctx: Ctx, live: bool = True) -> dict:
    """Filter for records that belong to a project (stages, receipts, ...)."""
    ids = await visible_ids(ctx, live)
    return {} if ids is None else {"project_id": {"$in": ids}}


async def load_child(ctx: Ctx, collection: str, key: str, value: str, change: bool = False):
    """(record, its project) when the person may see the project."""
    doc = await ctx.db[collection].find_one({key: value}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Not found")
    return doc, await load_project(ctx, doc["project_id"], change)


# ==================== Records of what happened ====================

async def audit(ctx: Ctx, action: str, entity: str, entity_id: Optional[str], text: str, details: Optional[dict] = None):
    await ctx.db.audit.insert_one({
        "audit_id": new_id("aud"), "at": now_iso(), "user_id": ctx.uid, "user_name": ctx.user["name"],
        "role": ctx.user["role"], "action": action, "entity": entity, "entity_id": entity_id, "text": text,
        "details": details or {}, "ip": ctx.ip})


async def record(ctx: Ctx, action: str, entity: str, entity_id: Optional[str], project_id: str, text: str,
                 details: Optional[dict] = None, note: str = ""):
    """An important step: on the project's timeline and in the audit log."""
    await ctx.db.activities.insert_one({
        "activity_id": new_id("act"), "project_id": project_id, "text": text, "note": note, "action": action,
        "user_id": ctx.uid, "user_name": ctx.user["name"], "at": now_iso()})
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {"last_activity_at": now_iso()}})
    await audit(ctx, action, entity, entity_id, text, {"project_id": project_id, **(details or {})})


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
        raise HTTPException(status_code=400, detail=f"{user['name']} ({ROLES[user['role']]}) cannot do this work")
    return user
