"""
Final Estimate, as in the ERP (routes/final_estimates.py), kept on the project under `fe`.

    draft                  Planning prepares the items (scope, additions, deductions)
      → pending_cre_review   Planning sends it to CRE ("Awaiting You")
      → review_pending       CRE sends a review back to Planning ("In Revision @ Planning")
      → pending_client_review  CRE sends it to the client: a read-only link ("Sent to Client")
      → feedback_received    CRE records what the client said ("Client Feedback")
      → approved             CRE approves: the project value becomes the estimate's total, and
                             every payment stage set as a share of the value gets its new amount
    approved → review_pending  CRE asks for a revision after approval (Revision)

Each time Planning sends it again after a review, the revision number goes up.
"""
import secrets
from typing import Annotated, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, StringConstraints

from presale.fields import Body, Key, Line, Percent, Text
from cre.access import Ctx, allow, client_ip, load_project, people, project_scope, record
from cre.payments import inr, money, reprice
from cre.store import company_db, new_id, next_number, now_iso, platform

router = APIRouter()

IN_FLIGHT = ("pending_cre_review", "review_pending", "pending_client_review", "feedback_received")
VIEWS = {
    "draft": ["draft"], "awaiting": ["pending_cre_review"], "in_revision": ["review_pending"],
    "sent_to_client": ["pending_client_review", "feedback_received"], "approved": ["approved"],
    "all": ["pending_cre_review", "review_pending", "pending_client_review", "feedback_received", "approved"],
}
KINDS = ("scope", "addition", "deduction")


def totals(items: list, gst_pct: float) -> dict:
    part = {k: money(sum(i["amount"] for i in items if i["kind"] == k)) for k in KINDS}
    subtotal = money(part["scope"] + part["addition"] - part["deduction"])
    gst = money(subtotal * gst_pct / 100)
    return {"scope": part["scope"], "additions": part["addition"], "deductions": part["deduction"], "subtotal": subtotal,
            "gst": gst, "grand": money(subtotal + gst)}


def summary(project: dict, names: dict) -> dict:
    fe = project.get("fe") or {}
    return {
        "project_id": project["project_id"], "code": project.get("code"), "name": project["name"],
        "client_name": project["client_name"], "client_phone": project.get("client_phone", ""), "location": project.get("location", ""),
        "total_value": project.get("total_value", 0), "planner_name": names.get(project.get("planner_id"), ""),
        "cre_name": names.get(project.get("cre_id"), ""), "created_at": project.get("created_at"),
        "fe": {k: fe.get(k) for k in ("status", "revision", "number", "totals", "sent_to_cre_at", "sent_to_client_at", "approved_at",
                                     "updated_at")} | {"reviews": len(fe.get("reviews") or []), "items": len(fe.get("items") or [])},
    }


@router.get("/estimates")
async def list_estimates(view: Literal["draft", "awaiting", "in_revision", "sent_to_client", "approved", "all"] = "awaiting",
                         search: Annotated[str, Query(max_length=80)] = "", ctx: Ctx = Depends(allow("estimates.view"))):
    query = {"$and": [project_scope(ctx), {"archived": False, "status": {"$ne": "cancelled"}}]}
    rows = await ctx.db.projects.find(query, {"_id": 0, "fe.items": 0, "fe.history": 0, "fe.feedback": 0}).to_list(5000)
    text = search.strip().lower()
    if text:
        rows = [p for p in rows if text in f"{p['name']} {p['client_name']} {p.get('code', '')}".lower()]
    status = lambda p: (p.get("fe") or {}).get("status", "draft")  # noqa: E731
    counts = {k: sum(1 for p in rows if status(p) in v) for k, v in VIEWS.items()}
    names = await people(ctx)
    chosen = sorted((p for p in rows if status(p) in VIEWS[view]),
                    key=lambda p: (p.get("fe") or {}).get("updated_at") or p.get("created_at") or "", reverse=True)
    return {"rows": [summary(p, names) for p in chosen], "counts": counts}


async def _project(ctx: Ctx, project_id: str, statuses=None) -> dict:
    project = await load_project(ctx, project_id, change=True)
    if statuses and project["fe"]["status"] not in statuses:
        raise HTTPException(status_code=409, detail="The final estimate has moved on. Open it again to see where it is.")
    return project


async def _move(ctx: Ctx, project: dict, statuses, change: dict, action: str, text: str, note: str = "", push: dict = None) -> dict:
    """One step, only from the statuses it is allowed from: two people pressing at once cannot both win."""
    fe = project["fe"]
    stamp = now_iso()
    history = {"action": action, "revision": change.get("fe.revision", fe["revision"]), "by_name": ctx.name, "at": stamp, "text": note}
    update = {"$set": {**change, "fe.updated_at": stamp}, "$push": {"fe.history": history, **(push or {})}}
    done = await ctx.db.projects.update_one({"project_id": project["project_id"], "fe.status": {"$in": list(statuses)}}, update)
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="The final estimate has moved on. Open it again to see where it is.")
    await record(ctx, f"estimate.{action}", "estimate", project["project_id"], project["project_id"], text, note=note)
    return await read_estimate(project["project_id"], ctx)


@router.get("/estimates/{project_id}")
async def read_estimate(project_id: Key, ctx: Ctx = Depends(allow("estimates.view"))):
    project = await load_project(ctx, project_id)
    names = await people(ctx)
    link = await platform.links.find_one({"company_id": ctx.company["company_id"], "project_id": project_id}, {"_id": 0, "token": 1})
    return {**summary(project, names), "fe": project["fe"], "public_token": (link or {}).get("token")}


# ==================== Planning ====================

class ItemIn(Body):
    item_id: Key = ""
    kind: Literal["scope", "addition", "deduction"] = "scope"
    description: Line
    unit: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] = ""
    qty: Annotated[float, Field(ge=0, le=1e7)]
    rate: Annotated[float, Field(ge=0, le=1e9)]


class EstimateBody(Body):
    items: Annotated[List[ItemIn], Field(max_length=300)]
    gst_pct: Percent = 0
    notes: Text = ""


@router.put("/estimates/{project_id}")
async def save_estimate(project_id: Key, body: EstimateBody, ctx: Ctx = Depends(allow("estimates.prepare"))):
    project = await _project(ctx, project_id, ("draft", "review_pending"))
    items = [{**i.model_dump(), "item_id": i.item_id or new_id("fei"), "amount": money(i.qty * i.rate)} for i in body.items]
    done = await ctx.db.projects.update_one(
        {"project_id": project_id, "fe.status": {"$in": ["draft", "review_pending"]}},
        {"$set": {"fe.items": items, "fe.gst_pct": body.gst_pct, "fe.notes": body.notes, "fe.totals": totals(items, body.gst_pct),
                  "fe.updated_at": now_iso(), "fe.prepared_by_name": ctx.name}})
    if not done.modified_count and project["fe"]["status"] not in ("draft", "review_pending"):
        raise HTTPException(status_code=409, detail="The final estimate has moved on. Open it again to see where it is.")
    return await read_estimate(project_id, ctx)


class NoteBody(Body):
    note: Text = ""


@router.post("/estimates/{project_id}/send")
async def send_to_cre(project_id: Key, body: NoteBody, ctx: Ctx = Depends(allow("estimates.prepare"))):
    project = await _project(ctx, project_id, ("draft", "review_pending"))
    fe = project["fe"]
    if not any(i["kind"] == "scope" for i in fe.get("items") or []):
        raise HTTPException(status_code=400, detail="Add at least one scope item before sending the final estimate")
    again = fe.get("sent_count", 0) > 0
    revision = fe["revision"] + 1 if again else fe["revision"]
    change = {"fe.status": "pending_cre_review", "fe.revision": revision, "fe.sent_count": fe.get("sent_count", 0) + 1,
              "fe.sent_to_cre_at": now_iso(), "fe.sent_by_name": ctx.name}
    if not fe.get("number"):
        change["fe.number"] = await next_number(ctx.db, "FE")
    return await _move(ctx, project, ("draft", "review_pending"), change, "sent_to_cre",
                       f"Sent the final estimate (Rev {revision}, {inr(fe['totals']['grand'])}) to CRE", body.note)


# ==================== CRE ====================

@router.post("/estimates/{project_id}/approve")
async def approve(project_id: Key, ctx: Ctx = Depends(allow("estimates.approve"))):
    project = await _project(ctx, project_id, IN_FLIGHT)
    grand = project["fe"]["totals"]["grand"]
    await _move(ctx, project, IN_FLIGHT, {"fe.status": "approved", "fe.approved_at": now_iso(), "fe.approved_by_name": ctx.name},
                "approved", f"Approved the final estimate (Rev {project['fe']['revision']}). Project value is now {inr(grand)}")
    # The approved estimate sets the project value, and every stage given as a share follows it.
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {"total_value": grand}})
    await reprice(ctx, project_id, grand)
    return await read_estimate(project_id, ctx)


class TextBody(Body):
    text: Line


def _review(ctx: Ctx, project: dict, text: str, kind: str = "review") -> dict:
    fe = project["fe"]
    return {"review_no": len(fe.get("reviews") or []) + 1, "revision": fe["revision"], "text": text, "kind": kind,
            "by_name": ctx.name, "at": now_iso()}


@router.post("/estimates/{project_id}/review")
async def review(project_id: Key, body: TextBody, ctx: Ctx = Depends(allow("estimates.approve"))):
    """Back to Planning with what must change. Not after approval: use Revision then."""
    project = await _project(ctx, project_id, IN_FLIGHT)
    entry = _review(ctx, project, body.text)
    return await _move(ctx, project, IN_FLIGHT, {"fe.status": "review_pending"}, "review",
                       f"Sent review #{entry['review_no']} of the final estimate to Planning", body.text, {"fe.reviews": entry})


@router.post("/estimates/{project_id}/revision")
async def revision(project_id: Key, body: TextBody, ctx: Ctx = Depends(allow("estimates.approve"))):
    """After approval something must change (the client called back, the scope differs): back to Planning."""
    project = await _project(ctx, project_id, ("approved",))
    entry = _review(ctx, project, body.text, "post_approval_revision")
    return await _move(ctx, project, ("approved",), {"fe.status": "review_pending", "fe.approved_at": None}, "revision",
                       "Asked Planning for a revision of the approved final estimate", body.text, {"fe.reviews": entry})


@router.post("/estimates/{project_id}/send-to-client")
async def send_to_client(project_id: Key, ctx: Ctx = Depends(allow("estimates.approve"))):
    """A read-only link for the client, at /client-relations/estimate/<token>. The same link shows each new revision.
    A client with a Client Portal login can also accept it or ask for changes there (portal.py)."""
    project = await _project(ctx, project_id, ("pending_cre_review", "feedback_received", "pending_client_review"))
    link = await platform.links.find_one({"company_id": ctx.company["company_id"], "project_id": project_id})
    if not link:
        link = {"token": secrets.token_urlsafe(24), "company_id": ctx.company["company_id"], "project_id": project_id,
                "kind": "estimate", "created_at": now_iso()}
        await platform.links.insert_one(dict(link))
    result = await _move(ctx, project, ("pending_cre_review", "feedback_received", "pending_client_review"),
                         {"fe.status": "pending_client_review", "fe.sent_to_client_at": now_iso(), "fe.client_answer": None},
                         "sent_to_client",
                         f"Sent the final estimate (Rev {project['fe']['revision']}) to the client")
    return {**result, "public_token": link["token"]}


@router.post("/estimates/{project_id}/feedback")
async def client_feedback(project_id: Key, body: TextBody, ctx: Ctx = Depends(allow("estimates.approve"))):
    project = await _project(ctx, project_id, ("pending_client_review",))
    entry = {"text": body.text, "by_name": ctx.name, "at": now_iso(), "revision": project["fe"]["revision"]}
    return await _move(ctx, project, ("pending_client_review",), {"fe.status": "feedback_received"}, "client_feedback",
                       "Recorded the client's feedback on the final estimate", body.text, {"fe.feedback": entry})


# ==================== The client's read-only page ====================

@router.get("/public/estimates/{token}")
async def public_estimate(token: Annotated[str, StringConstraints(min_length=20, max_length=60)], request: Request):
    from cre.accounts import limit
    limit(f"public:{client_ip(request)}", 120, 300)
    link = await platform.links.find_one({"token": token, "kind": "estimate"})
    company = await platform.companies.find_one({"company_id": link["company_id"], "status": "active"}) if link else None
    if not company:
        raise HTTPException(status_code=404, detail="This link is not valid")
    db = company_db(company)
    project = await db.projects.find_one({"project_id": link["project_id"], "archived": False}, {"_id": 0})
    if not project or project["fe"]["status"] in ("draft", "pending_cre_review", "review_pending"):
        raise HTTPException(status_code=404, detail="This estimate is being revised. Please ask us for the latest one.")
    settings = await db.settings.find_one({"_id": "settings"}, {"_id": 0, "company": 1}) or {}
    fe = project["fe"]
    return {"company": settings.get("company") or {"name": company["name"]},
            "project": {k: project.get(k) for k in ("code", "name", "client_name", "location", "sqft", "building_type")},
            "fe": {k: fe.get(k) for k in ("number", "revision", "status", "items", "totals", "gst_pct", "notes", "sent_to_client_at",
                                         "approved_at")}}
