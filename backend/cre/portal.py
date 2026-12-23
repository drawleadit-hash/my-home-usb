"""
The Client Portal of Client Relations, at /client-relations/portal (API at /api/client-relations/portal).

A company's clients sign in with their email and a password they choose, and see their own
projects: the payment schedule, what they paid, the final estimate, additional costs,
pre-construction and the vendors they pay directly. They can do two things themselves:

  - answer the final estimate sent to them (accept it, or ask for changes): it moves to
    "Client Feedback", and CRE approves it as before
  - agree to or decline an additional cost waiting for them: it moves on exactly as when CRE
    records the client's answer

Client logins are not team logins. They live in their own collections (`clients`,
`client_sessions`, `client_tokens`), with their own cookie that is only sent to the portal's
API, so a client can never reach a team page, and a team login means nothing here.

The team gives a client access from the project:

    GET    /projects/{id}/portal     who has access
    POST   /projects/{id}/portal     invite the client (again), by email and with a link to share
    DELETE /projects/{id}/portal     take the project out of the client's portal

One client login belongs to one company and can hold several of its projects. The same email
can be a client of two companies; signing in finds the login whose password matches.
"""
import html
import secrets
from datetime import timedelta
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field, StringConstraints
from pymongo.errors import DuplicateKeyError

from presale.fields import Body, Email, Key, Name, Text
from presale.mailer import clean_email, email_page, email_ready, send_email
from cre.access import Ctx, allow, client_ip, hash_token, load_project, record
from cre.payments import inr, money, shown
from cre.store import company_db, new_id, now, now_iso, platform
from cre.workspace import CATALOG, default_design, sections_off

router = APIRouter()

COOKIE = "cre_client"
COOKIE_PATH = "/api/client-relations/portal"
SESSION_DAYS = 7
INVITE_DAYS = 7
RESET_MINUTES = 60
MAX_LOGINS_PER_EMAIL = 10

Password = Annotated[str, Field(max_length=72)]
Token = Annotated[str, StringConstraints(min_length=20, max_length=200)]
PUBLIC = {"_id": 0, "password_hash": 0}


def portal_url() -> str:
    from cre.accounts import site_url
    return f"{site_url()}/portal"


async def prepare_portal():
    await platform.clients.create_index("client_id", unique=True)
    await platform.clients.create_index([("company_id", 1), ("email", 1)], unique=True)
    await platform.clients.create_index("email")
    await platform.clients.create_index("project_ids")
    await platform.client_sessions.create_index("token_hash", unique=True)
    await platform.client_sessions.create_index("client_id")
    await platform.client_sessions.create_index("expires_at", expireAfterSeconds=0)
    await platform.client_tokens.create_index("token_hash", unique=True)
    await platform.client_tokens.create_index("client_id")
    await platform.client_tokens.create_index("expires_at", expireAfterSeconds=0)


# ==================== Who is asking ====================

class Client:
    """A signed-in client, their company and its database."""

    def __init__(self, client: dict, company: dict, ip: str):
        self.client, self.company, self.ip = client, company, ip
        self.db = company_db(company)
        self.workspace: Optional[dict] = None

    @property
    def id(self) -> str:
        return self.client["client_id"]

    @property
    def name(self) -> str:
        return self.client["name"]

    @property
    def design(self) -> dict:
        """The company's workspace from Creation, or the standard one."""
        return {**default_design(), **{k: v for k, v in (self.workspace or {}).items() if k in default_design()}}

    def section_on(self, key: str) -> bool:
        return key not in sections_off(self.workspace)

    def section_name(self, key: str) -> str:
        own = next((s.get("label") for s in self.design["sections"] if s["key"] == key), None)
        return own or CATALOG[key][1]


async def signed_in_client(request: Request) -> Client:
    token = request.cookies.get(COOKIE)
    session = await platform.client_sessions.find_one({"token_hash": hash_token(token)}) if token else None
    if not session or session["expires_at"].replace(tzinfo=now().tzinfo) < now():
        raise HTTPException(status_code=401, detail="Please sign in")
    client = await platform.clients.find_one({"client_id": session["client_id"]}, PUBLIC)
    company = await platform.companies.find_one({"company_id": client["company_id"]}, {"_id": 0}) if client else None
    if not client or not client.get("is_active") or not company:
        raise HTTPException(status_code=401, detail="Please sign in")
    _company_open(company)
    me = Client(client, company, client_ip(request))
    me.workspace = await me.db.settings.find_one({"_id": "workspace"}, {"_id": 0})
    return me


def _company_open(company: dict):
    """The company is active and its plan lets it work; otherwise the portal is closed too."""
    from presale.plans import gate
    closed = HTTPException(status_code=403, detail={"code": "portal_closed", "message":
                           f"The portal of {company['name']} is not open right now. Please contact them directly."})
    if company.get("status") != "active":
        raise closed
    try:
        gate(company)
    except HTTPException:
        raise closed


async def _my_project(me: Client, project_id: str, change: bool = False) -> dict:
    if project_id not in (me.client.get("project_ids") or []):
        raise HTTPException(status_code=404, detail="Project not found")
    project = await me.db.projects.find_one({"project_id": project_id, "archived": False}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if change and project.get("status") == "cancelled":
        raise HTTPException(status_code=409, detail="This project is cancelled, so nothing can be changed here.")
    return project


async def _record(me: Client, action: str, entity: str, entity_id: str, project_id: str, text: str, note: str = ""):
    """What the client did: on the project's timeline and in the audit log, as the team's own steps."""
    who = f"{me.name} (client)"
    await me.db.activities.insert_one({
        "activity_id": new_id("act"), "project_id": project_id, "text": text, "note": note, "action": action,
        "user_id": me.id, "user_name": who, "by_client": True, "at": now_iso()})
    await me.db.projects.update_one({"project_id": project_id}, {"$set": {"last_activity_at": now_iso()}})
    await me.db.audit.insert_one({
        "audit_id": new_id("aud"), "at": now_iso(), "user_id": me.id, "user_name": who, "role": "client", "action": action,
        "entity": entity, "entity_id": entity_id, "text": text, "details": {"project_id": project_id}, "ip": me.ip})


async def _tell_cre(me: Client, project: dict, subject: str, text: str):
    """An email to the project's CRE when the client answers something. Never stops the answer."""
    if not email_ready() or not project.get("cre_id"):
        return
    cre = await platform.users.find_one({"user_id": project["cre_id"], "company_id": me.company["company_id"], "is_active": True},
                                        {"_id": 0, "email": 1, "name": 1})
    if not cre or not cre.get("email"):
        return
    from cre.accounts import PRODUCT, site_url
    slug = me.company.get("slug")
    link = f"{site_url()}/{slug}/projects/{project['project_id']}" if slug else site_url()
    await send_email(cre["email"], subject, email_page(
        PRODUCT, html.escape(subject), f"<p>{html.escape(text)}</p><p>Project {html.escape(project.get('code') or '')} "
        f"{html.escape(project['name'])}</p>", "Open the project", link))


# ==================== Sign in and passwords ====================

def _limit(key: str, times: int, seconds: int):
    from cre.accounts import limit
    limit(f"portal:{key}", times, seconds)


def _set_cookie(request: Request, response: Response, token: str):
    host = (request.url.hostname or "").lower()
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, path=COOKIE_PATH, httponly=True, samesite="strict",
                        secure=host not in ("localhost", "127.0.0.1"))


async def _start_session(client: dict, request: Request, response: Response):
    token = secrets.token_urlsafe(40)
    await platform.client_sessions.insert_one({"token_hash": hash_token(token), "client_id": client["client_id"],
                                               "company_id": client["company_id"], "created_at": now_iso(),
                                               "expires_at": now() + timedelta(days=SESSION_DAYS)})
    _set_cookie(request, response, token)
    await platform.clients.update_one({"client_id": client["client_id"]}, {"$set": {"last_login_at": now_iso()}})


async def _new_token(client: dict, kind: str) -> str:
    """A link to choose a password: `invite` (the first one, for days) or `reset` (for an hour)."""
    token = secrets.token_urlsafe(32)
    await platform.client_tokens.delete_many({"client_id": client["client_id"]})
    life = timedelta(days=INVITE_DAYS) if kind == "invite" else timedelta(minutes=RESET_MINUTES)
    await platform.client_tokens.insert_one({"token_hash": hash_token(token), "client_id": client["client_id"], "kind": kind,
                                             "created_at": now_iso(), "expires_at": now() + life})
    return token


def _link(token: str) -> str:
    return f"{portal_url()}/set-password?token={token}"


async def _company_name(company: dict) -> str:
    settings = await company_db(company).settings.find_one({"_id": "settings"}, {"_id": 0, "company.name": 1}) or {}
    return (settings.get("company") or {}).get("name") or company["name"]


class Login(Body):
    email: Annotated[str, Field(max_length=200)]
    password: Password


@router.post("/portal/auth/login")
async def login(body: Login, request: Request, response: Response):
    from cre.accounts import _wasted_check, matches
    email = body.email.strip().lower()
    _limit(f"login-ip:{client_ip(request)}", 100, 300)
    _limit(f"login:{email}", 10, 300)
    found = await platform.clients.find({"email": email, "is_active": True}).to_list(MAX_LOGINS_PER_EMAIL)
    chosen, checked = None, False
    for client in found:
        if client.get("password_hash"):
            checked = True
            if await matches(body.password, client["password_hash"]):
                chosen = client
                break
    if not checked:
        await _wasted_check(body.password)  # the answer takes as long whether or not the email is known
    if not chosen:
        raise HTTPException(status_code=401, detail="The email or password is not correct")
    company = await platform.companies.find_one({"company_id": chosen["company_id"]}, {"_id": 0})
    if not company:
        raise HTTPException(status_code=401, detail="The email or password is not correct")
    _company_open(company)
    await _start_session(chosen, request, response)
    return {"signed_in": True}


@router.post("/portal/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await platform.client_sessions.delete_one({"token_hash": hash_token(token)})
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"signed_out": True}


@router.get("/portal/auth/me")
async def me(me: Client = Depends(signed_in_client)):
    settings = await me.db.settings.find_one({"_id": "settings"}, {"_id": 0, "company": 1}) or {}
    company = settings.get("company") or {"name": me.company["name"]}
    projects = await me.db.projects.find(
        {"project_id": {"$in": me.client.get("project_ids") or []}, "archived": False},
        {"_id": 0, "project_id": 1, "code": 1, "name": 1, "location": 1, "status": 1, "fe.status": 1}).sort("created_at", -1).to_list(100)
    waiting = await _waiting(me, [p["project_id"] for p in projects])
    return {
        "client": {k: me.client.get(k) for k in ("client_id", "name", "email", "phone")},
        "company": {k: company.get(k, "") for k in ("name", "phone", "email", "website", "address")},
        "projects": [{"project_id": p["project_id"], "code": p.get("code"), "name": p["name"], "location": p.get("location", ""),
                      "status": p.get("status"), "waiting": waiting.get(p["project_id"], 0)} for p in projects],
    }


async def _waiting(me: Client, project_ids: list) -> dict:
    """project_id -> how many things wait for the client's answer."""
    out = {pid: 0 for pid in project_ids}
    if me.section_on("additions"):
        async for row in me.db.additions.aggregate([
                {"$match": {"project_id": {"$in": project_ids}, "status": "pending_client"}},
                {"$group": {"_id": "$project_id", "n": {"$sum": 1}}}]):
            out[row["_id"]] += row["n"]
    if me.section_on("estimates"):
        async for p in me.db.projects.find({"project_id": {"$in": project_ids}, "fe.status": "pending_client_review"},
                                           {"_id": 0, "project_id": 1}):
            out[p["project_id"]] += 1
    return out


@router.get("/portal/auth/link")
async def check_link(token: Annotated[str, StringConstraints(min_length=20, max_length=200)], request: Request):
    """Whose link this is, for the page where the client chooses a password."""
    _limit(f"link:{client_ip(request)}", 60, 600)
    found = await platform.client_tokens.find_one({"token_hash": hash_token(token), "expires_at": {"$gt": now()}})
    client = await platform.clients.find_one({"client_id": found["client_id"], "is_active": True}, PUBLIC) if found else None
    company = await platform.companies.find_one({"company_id": client["company_id"]}, {"_id": 0}) if client else None
    if not company:
        raise HTTPException(status_code=400, detail="This link is not valid any more. Please ask for a new one.")
    return {"name": client["name"], "email": client["email"], "company": await _company_name(company), "kind": found["kind"]}


class SetPassword(Body):
    token: Token
    password: Password


@router.post("/portal/auth/set-password")
async def set_password(body: SetPassword, request: Request, response: Response):
    """From the invitation or a reset link: saves the password and signs the client in."""
    from cre.accounts import check_password, hashed
    _limit(f"set:{client_ip(request)}", 30, 600)
    check_password(body.password)
    found = await platform.client_tokens.find_one_and_delete({"token_hash": hash_token(body.token), "expires_at": {"$gt": now()}})
    client = await platform.clients.find_one({"client_id": found["client_id"], "is_active": True}) if found else None
    if not client:
        raise HTTPException(status_code=400, detail="This link is not valid any more. Please ask for a new one.")
    await platform.clients.update_one({"client_id": client["client_id"]}, {"$set": {
        "password_hash": await hashed(body.password), "activated_at": client.get("activated_at") or now_iso()}})
    await platform.client_sessions.delete_many({"client_id": client["client_id"]})
    company = await platform.companies.find_one({"company_id": client["company_id"]}, {"_id": 0})
    if company:
        _company_open(company)
    await _start_session(client, request, response)
    return {"saved": True}


class Forgot(Body):
    email: Annotated[str, Field(max_length=200)]


@router.post("/portal/auth/forgot")
async def forgot(body: Forgot, request: Request):
    if not email_ready():
        raise HTTPException(status_code=503, detail="Email is not set up. Please ask your builder for a new link.")
    _limit(f"forgot:{client_ip(request)}", 20, 3600)
    email = body.email.strip().lower()
    _limit(f"forgot-mail:{email}", 5, 3600)
    async for client in platform.clients.find({"email": email, "is_active": True}).limit(MAX_LOGINS_PER_EMAIL):
        company = await platform.companies.find_one({"company_id": client["company_id"], "status": "active"}, {"_id": 0})
        if not company:
            continue
        name = await _company_name(company)
        token = await _new_token(client, "reset")
        await send_email(email, f"Reset your password for the {name} client portal", email_page(
            html.escape(name), "Choose a new password", f"<p>The link works for {RESET_MINUTES} minutes. If you did not ask for "
            "this, ignore this email.</p>", "Choose a new password", _link(token)))
    return {"sent": True}


class NewPassword(Body):
    current_password: Password
    new_password: Password


@router.post("/portal/auth/password")
async def change_password(body: NewPassword, request: Request, response: Response, me: Client = Depends(signed_in_client)):
    from cre.accounts import check_password, hashed, matches
    _limit(f"password:{me.id}", 10, 600)
    saved = await platform.clients.find_one({"client_id": me.id}, {"password_hash": 1})
    if not saved.get("password_hash") or not await matches(body.current_password, saved["password_hash"]):
        raise HTTPException(status_code=400, detail="Your current password is not correct")
    check_password(body.new_password)
    if body.new_password == body.current_password:
        raise HTTPException(status_code=400, detail="Choose a different password")
    await platform.clients.update_one({"client_id": me.id}, {"$set": {"password_hash": await hashed(body.new_password)}})
    await platform.client_sessions.delete_many({"client_id": me.id})
    await _start_session(me.client, request, response)
    return {"saved": True}


# ==================== The client's project ====================

RECEIPT_WORDS = {"pending": "Being verified", "approved": "Received"}
ESTIMATE_SHOWN = ("pending_client_review", "feedback_received", "approved")


def _stage(s: dict) -> dict:
    s = shown(s)
    state = {"collected": "paid", "approval": "paid", "partial": "partly_paid"}.get(s["state"], "due")
    if state != "paid" and s["overdue"]:
        state = "overdue"
    return {"stage_id": s["stage_id"], "name": s["name"], "amount": s["amount"], "received": money(s.get("received", 0)),
            "balance": s["balance"], "due_date": s.get("due_date") or "", "state": state, "extra": s.get("kind") == "addition",
            "requested": s.get("workflow") == "requested"}


@router.get("/portal/projects/{project_id}")
async def read_project(project_id: Key, me: Client = Depends(signed_in_client)):
    project = await _my_project(me, project_id)
    db = me.db
    out = {
        "project": {k: project.get(k) for k in ("project_id", "code", "name", "location", "sqft", "building_type", "package",
                                                "start_date", "handover_date", "status", "total_value")},
        "sections": {k: me.section_name(k) for k in ("payments", "estimates", "additions", "precon", "transfers")
                     if me.section_on(k)},
    }
    cre = await platform.users.find_one({"user_id": project.get("cre_id"), "company_id": me.company["company_id"]},
                                        {"_id": 0, "name": 1, "phone": 1, "email": 1}) if project.get("cre_id") else None
    out["contact"] = {k: (cre or {}).get(k, "") for k in ("name", "phone", "email")} if cre else None

    stages = [_stage(s) async for s in db.stages.find({"project_id": project_id}, {"_id": 0}).sort("order", 1)]
    billed = money(sum(s["amount"] for s in stages))
    received = money(sum(s["received"] for s in stages))
    upcoming = [s for s in stages if s["state"] != "paid"]
    nxt = min((s for s in upcoming if s["due_date"]), key=lambda s: s["due_date"], default=upcoming[0] if upcoming else None)
    out["money"] = {"value": project.get("total_value", 0), "billed": billed, "paid": received,
                    "balance": money(max(0, billed - received)), "next": nxt,
                    "overdue": money(sum(s["balance"] for s in stages if s["state"] == "overdue"))}
    if me.section_on("payments"):
        names = {m["key"]: m["label"] for m in me.design["payment_modes"]} | {"direct_transfer": "Direct transfer"}
        out["stages"] = stages
        out["payments"] = [{"receipt_id": r["receipt_id"], "number": r["number"], "amount": r["amount"], "mode": names.get(r["mode"], r["mode"]),
                            "reference": r.get("reference", ""), "paid_on": r.get("paid_on", ""), "stage_name": r.get("stage_name", ""),
                            "status": RECEIPT_WORDS[r["status"]]}
                           async for r in db.receipts.find({"project_id": project_id, "status": {"$in": ["pending", "approved"]}},
                                                           {"_id": 0}).sort("paid_on", -1)]

    fe = project.get("fe") or {}
    if me.section_on("estimates"):
        if fe.get("status") in ESTIMATE_SHOWN:
            out["estimate"] = {**{k: fe.get(k) for k in ("number", "revision", "status", "totals", "gst_pct", "notes", "sent_to_client_at",
                                                        "approved_at")},
                               "items": [{k: i.get(k) for k in ("item_id", "kind", "description", "unit", "qty", "rate", "amount")}
                                         for i in fe.get("items") or []],
                               "answers": [{k: f.get(k) for k in ("text", "at", "revision", "accepted", "by_client")}
                                           for f in fe.get("feedback") or []],
                               "can_answer": fe.get("status") == "pending_client_review" and project.get("status") != "cancelled"}
        else:
            out["estimate"] = None if fe.get("status", "draft") == "draft" and not fe.get("sent_count") else {"status": "in_progress"}

    if me.section_on("additions"):
        out["additions"] = [{k: a.get(k) for k in ("addition_id", "number", "title", "description", "amount", "due_date", "status",
                                                   "created_at", "client_answered_at")}
                            async for a in db.additions.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1)]

    if me.section_on("precon"):
        from cre.precon import task
        stages_on = [s for s in me.design["precon_stages"] if s["enabled"]]
        pc = project.get("pre_construction") or {}
        out["precon"] = [{"key": s["key"], "label": s["label"], **{k: task(pc, s["key"])[k] for k in ("status", "scheduled_on",
                                                                                                     "completed_at")}}
                         for s in stages_on]

    if me.section_on("transfers"):
        out["transfers"] = [{**{k: t.get(k) for k in ("dt_id", "number", "title", "vendor_name", "amount", "created_at")},
                             "bank": t.get("bank") if t["status"] == "pending_cre_recv" else None,
                             "status": {"pending_cre_recv": "to_pay", "pending_accountant_review": "being_verified",
                                        "completed": "done"}[t["status"]]}
                            async for t in db.transfers.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1)]
    return out


# ==================== What the client answers ====================

class EstimateAnswer(Body):
    revision: Annotated[int, Field(ge=0, le=10000)]
    accept: bool
    text: Text = ""


@router.post("/portal/projects/{project_id}/estimate/answer")
async def answer_estimate(project_id: Key, body: EstimateAnswer, me: Client = Depends(signed_in_client)):
    """The client accepts the final estimate or asks for changes. Either way it goes to CRE as
    "Client Feedback": CRE approves it, or sends a review to Planning."""
    if not me.section_on("estimates"):
        raise HTTPException(status_code=403, detail="The final estimate is not shared in this portal")
    project = await _my_project(me, project_id, change=True)
    fe = project.get("fe") or {}
    if fe.get("status") != "pending_client_review":
        raise HTTPException(status_code=409, detail="This estimate is not waiting for your answer any more. Open it again to see the latest.")
    if body.revision != fe.get("revision"):
        raise HTTPException(status_code=409, detail="A newer revision of the estimate was sent to you. Please look at it first.")
    text = body.text.strip()
    if not body.accept and not text:
        raise HTTPException(status_code=400, detail="Write what you would like changed")
    words = text or "Accepted the estimate"
    entry = {"text": words, "by_name": f"{me.name} (client)", "by_client": True, "accepted": body.accept, "at": now_iso(),
             "revision": fe["revision"]}
    history = {"action": "client_accepted" if body.accept else "client_changes", "revision": fe["revision"],
               "by_name": f"{me.name} (client)", "at": now_iso(), "text": words}
    done = await me.db.projects.update_one(
        {"project_id": project_id, "fe.status": "pending_client_review", "fe.revision": fe["revision"]},
        {"$set": {"fe.status": "feedback_received", "fe.updated_at": now_iso(), "fe.client_answer": "accepted" if body.accept else "changes"},
         "$push": {"fe.feedback": entry, "fe.history": history}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="This estimate is not waiting for your answer any more. Open it again to see the latest.")
    summary = (f"Client accepted the final estimate (Rev {fe['revision']}, {inr(fe['totals']['grand'])})" if body.accept
               else f"Client asked for changes to the final estimate (Rev {fe['revision']})")
    await _record(me, f"estimate.client_{'accepted' if body.accept else 'changes'}", "estimate", project_id, project_id, summary,
                  note=text)
    await _tell_cre(me, project, f"{me.name} {'accepted' if body.accept else 'asked for changes to'} the final estimate",
                    words if not body.accept else "Approve it in Final Estimate to make it the project value.")
    return {"status": "feedback_received"}


class AdditionAnswer(Body):
    approved: bool
    note: Text = ""


@router.post("/portal/additions/{addition_id}/answer")
async def answer_addition(addition_id: Key, body: AdditionAnswer, me: Client = Depends(signed_in_client)):
    """The client agrees to an additional cost (CRE then approves it for collection) or declines it."""
    if not me.section_on("additions"):
        raise HTTPException(status_code=403, detail="Additional costs are not shared in this portal")
    row = await me.db.additions.find_one({"addition_id": addition_id}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    project = await _my_project(me, row["project_id"], change=True)
    after = "client_approved" if body.approved else "declined"
    done = await me.db.additions.update_one({"addition_id": addition_id, "status": "pending_client"}, {
        "$set": {"status": after, "updated_at": now_iso(), "client_answered_at": now_iso(), "answered_in_portal": True},
        "$push": {"history": {"status": after, "at": now_iso(), "by_name": f"{me.name} (client)", "note": body.note}}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="This additional cost is not waiting for your answer any more.")
    await _record(me, f"addition.{after}", "addition", addition_id, project["project_id"],
                  f"Client {'agreed to' if body.approved else 'declined'} {row['number']}: {row['title']} ({inr(row['amount'])})",
                  note=body.note)
    await _tell_cre(me, project, f"{me.name} {'agreed to' if body.approved else 'declined'} {row['number']}: {row['title']}",
                    body.note or ("Approve it in Additional Costs to add it to the payment schedule." if body.approved else
                                  "The client declined this additional cost."))
    return {"status": after}


# ==================== The team gives access ====================

def _access(client: Optional[dict], project: dict) -> dict:
    if not client:
        return {"has_access": False, "email": project.get("client_email") or "", "client": None}
    return {"has_access": project["project_id"] in (client.get("project_ids") or []) and bool(client.get("is_active")),
            "email": client["email"],
            "client": {"client_id": client["client_id"], "name": client["name"], "email": client["email"],
                       "activated": bool(client.get("activated_at")), "invited_at": client.get("invited_at"),
                       "last_login_at": client.get("last_login_at"), "projects": len(client.get("project_ids") or [])}}


async def _client_of(ctx: Ctx, project_id: str) -> Optional[dict]:
    return await platform.clients.find_one({"company_id": ctx.company["company_id"], "project_ids": project_id}, PUBLIC)


@router.get("/projects/{project_id}/portal")
async def portal_access(project_id: Key, ctx: Ctx = Depends(allow("projects.edit"))):
    project = await load_project(ctx, project_id)
    return {**_access(await _client_of(ctx, project_id), project), "portal_url": portal_url()}


class InviteBody(Body):
    email: Email = ""
    name: Optional[Name] = None


@router.post("/projects/{project_id}/portal")
async def invite(project_id: Key, body: InviteBody, ctx: Ctx = Depends(allow("projects.edit"))):
    """Gives the client this project in the portal. A client who has not chosen a password yet gets
    a new invitation link (by email when email is set up; the link is also returned to share)."""
    from cre.accounts import limit
    project = await load_project(ctx, project_id, change=True)
    limit(f"portal-invite:{ctx.company['company_id']}", 100, 3600)
    given = body.email or project.get("client_email") or ""
    if not given:
        raise HTTPException(status_code=400, detail="Give the client's email: they sign in to the portal with it")
    email = clean_email(given)
    other = await _client_of(ctx, project_id)
    if other and other["email"] != email:
        raise HTTPException(status_code=409, detail=f"{other['email']} already has this project in the portal. Remove it first.")
    company = ctx.company["company_id"]
    client = await platform.clients.find_one({"company_id": company, "email": email})
    if client:
        await platform.clients.update_one({"client_id": client["client_id"]},
                                          {"$addToSet": {"project_ids": project_id}, "$set": {"is_active": True}})
    else:
        client = {"client_id": new_id("cli"), "company_id": company, "name": body.name or project["client_name"], "email": email,
                  "phone": project.get("client_phone", ""), "password_hash": None, "is_active": True, "project_ids": [project_id],
                  "created_at": now_iso(), "created_by_name": ctx.name}
        try:
            await platform.clients.insert_one(dict(client))
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="Someone just gave this client access. Open the project again.")
    if not project.get("client_email"):
        await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {"client_email": email}})

    name = await _company_name(ctx.company)
    link, emailed = None, False
    if not client.get("password_hash"):
        link = _link(await _new_token(client, "invite"))
        if email_ready():
            emailed = await send_email(email, f"Your project with {name}: client portal", email_page(
                html.escape(name), f"Welcome, {html.escape(client['name'])}",
                f"<p>Follow your project <b>{html.escape(project['name'])}</b> online: the payment schedule, what you paid, "
                "the final estimate and anything that needs your approval.</p>"
                f"<p>Choose a password to start. The link works for {INVITE_DAYS} days.</p>", "Choose a password", link))
    elif email_ready():
        emailed = await send_email(email, f"{project['name']} is now in your client portal", email_page(
            html.escape(name), f"{html.escape(project['name'])} is in your portal",
            f"<p>Sign in with {html.escape(email)} to follow it.</p>", "Open the portal", portal_url()))
    await platform.clients.update_one({"client_id": client["client_id"]}, {"$set": {"invited_at": now_iso(), "invited_by_name": ctx.name}})
    await record(ctx, "portal.invited", "project", project_id, project_id, f"Gave {email} access to the client portal")
    fresh = await platform.clients.find_one({"client_id": client["client_id"]}, PUBLIC)
    return {**_access(fresh, project), "invite_url": link, "emailed": emailed, "portal_url": portal_url()}


@router.delete("/projects/{project_id}/portal")
async def remove_access(project_id: Key, ctx: Ctx = Depends(allow("projects.edit"))):
    project = await load_project(ctx, project_id)
    client = await _client_of(ctx, project_id)
    if not client:
        return _access(None, project)
    left = [p for p in client.get("project_ids") or [] if p != project_id]
    change = {"project_ids": left} | ({} if left else {"is_active": False})
    await platform.clients.update_one({"client_id": client["client_id"]}, {"$set": change})
    if not left:
        await platform.client_sessions.delete_many({"client_id": client["client_id"]})
        await platform.client_tokens.delete_many({"client_id": client["client_id"]})
    await record(ctx, "portal.removed", "project", project_id, project_id, f"Took {client['email']}'s access to the client portal away")
    return _access(None, project)
