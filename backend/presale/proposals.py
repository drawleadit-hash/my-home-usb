"""Proposals: made from the requirements and an approved estimate, with versions to compare."""
from datetime import date, timedelta
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from presale import pdf
from presale.access import Ctx, allow, audit, load_lead, record
from presale.fields import Body, Day, Key, Lines, Name, Phase, Text
from presale.settings import PROJECT_TYPES, get_settings
from presale.stages import advance
from presale.store import new_id, next_number, now_iso, today
from presale.workflow import (CustomerAnswer, Decision, Sent, customer_answer, decide, lead_part, list_docs, load_doc, mark_sent, new_version,
                              save_draft, submit)

router = APIRouter()

LISTS = ("scope", "inclusions", "exclusions", "deliverables", "terms")


def days_from_today(days: int) -> str:
    return (date.fromisoformat(today()) + timedelta(days=days)).isoformat()


async def approved_estimate(ctx: Ctx, lead_id: str, estimate_id: Optional[str]) -> dict:
    """The chosen approved estimate, or the newest approved one."""
    query = {"lead_id": lead_id, "status": "approved", **({"estimate_id": estimate_id} if estimate_id else {})}
    estimate = await ctx.db.estimates.find_one(query, {"_id": 0}, sort=[("approved_at", -1)])
    if not estimate:
        raise HTTPException(status_code=409, detail="Get a BOQ and estimate approved first.")
    return estimate


def price_of(estimate: dict) -> dict:
    """The prices a customer may see. Never our cost or profit."""
    totals = estimate["totals"]
    return {"estimate_id": estimate["estimate_id"], "estimate_number": f"{estimate['number']} v{estimate['version']}",
            "subtotal": totals["subtotal"], "gst_pct": estimate["gst_pct"], "gst": totals["gst"], "total": totals["total"],
            "area_sqft": estimate["area_sqft"], "sections": [{"name": s["name"], "amount": s["amount"]} for s in estimate["sections"]]}


def understanding(lead: dict) -> str:
    """The requirements in words, as the first text of the proposal."""
    need = lead["requirements"]

    def count(number, word):
        return f"{number} {word}{'' if number == 1 else 's'}" if number else ""

    rooms = [count(need["bedrooms"], "bedroom"), count(need["bathrooms"], "bathroom"), count(need["kitchens"], "kitchen"),
             count(need["parking"], "parking space")]
    rooms = [r for r in rooms if r]
    parts = [f"You need {PROJECT_TYPES[lead['project_type']].lower()} work of about {need['built_up_area']:,.0f} sqft"
             f" over {count(need['floors'], 'floor')}{' at ' + lead['location'] if lead.get('location') else ''}, with {need['quality']} finishes."]
    if rooms:
        parts.append(f"The plan includes {', '.join(rooms[:-1]) + ' and ' + rooms[-1] if len(rooms) > 1 else rooms[0]}.")
    if need["must_have"]:
        parts.append(f"You told us these are a must: {', '.join(need['must_have'])}.")
    if need["vastu"]:
        parts.append("The plan will follow Vastu.")
    if need["materials"]:
        parts.append(f"Your material choices: {need['materials']}")
    return " ".join(parts)


class NewProposal(Body):
    estimate_id: Optional[Key] = None


@router.post("/leads/{lead_id}/proposals")
async def add_proposal(lead_id: str, body: NewProposal, ctx: Ctx = Depends(allow("proposals.edit"))):
    lead = await load_lead(ctx, lead_id, change=True)
    if not lead.get("requirements"):
        raise HTTPException(status_code=409, detail="Record the customer requirements first.")
    estimate = await approved_estimate(ctx, lead_id, body.estimate_id)
    texts = (await get_settings(ctx))["proposal"]
    proposal = {
        "proposal_id": new_id("pro"), "number": await next_number(ctx.db, "PRP"), "group_id": new_id("grp"), "version": 1, "lead_id": lead_id,
        "title": f"Proposal for {PROJECT_TYPES[lead['project_type']].lower()} - {lead['name']}"[:100], "intro": texts["intro"],
        "understanding": understanding(lead), **{k: texts[k] for k in LISTS}, "timeline": texts["timeline"],
        "price_mode": "total", "price": price_of(estimate), "valid_until": days_from_today(texts["validity_days"]),
        "status": "draft", "revision": 1, "review_note": "", "history": [], "created_by": ctx.uid, "created_by_name": ctx.user["name"],
        "created_at": now_iso(), "updated_at": now_iso()}
    await ctx.db.proposals.insert_one(dict(proposal))
    await record(ctx, "proposal.created", "proposal", proposal["proposal_id"], lead_id, f"Started proposal {proposal['number']}")
    return {"proposal_id": proposal["proposal_id"]}


@router.get("/proposals")
async def list_proposals(search: str = Query("", max_length=80), status: str = Query("", max_length=20), lead_id: str = Query("", max_length=60),
                         page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(allow("proposals.view"))):
    hide = {k: 0 for k in (*LISTS, "timeline", "intro", "understanding", "history", "price.sections")}
    return await list_docs(ctx, "proposals", search, status, lead_id, page, size, hide)


@router.get("/proposals/compare")
async def compare_versions(a: str = Query(..., max_length=60), b: str = Query(..., max_length=60), ctx: Ctx = Depends(allow("proposals.view"))):
    """What changed from version `a` to version `b` of one proposal."""
    old, _ = await load_doc(ctx, "proposals", a)
    new, _ = await load_doc(ctx, "proposals", b)
    if old["group_id"] != new["group_id"]:
        raise HTTPException(status_code=400, detail="Choose two versions of the same proposal")
    changes = []
    for key, name in (("title", "Title"), ("intro", "Introduction"), ("understanding", "Requirements"), ("valid_until", "Valid until"),
                      ("price_mode", "Price shown")):
        if old[key] != new[key]:
            changes.append({"part": name, "kind": "text", "old": old[key], "new": new[key]})
    for key, name in (("scope", "Scope of work"), ("inclusions", "Included"), ("exclusions", "Not included"),
                      ("deliverables", "Deliverables"), ("terms", "Terms"), ("timeline", "Timeline")):
        before, after = ([f"{x['name']}: {x['duration']}" if isinstance(x, dict) else x for x in doc[key]] for doc in (old, new))
        added, removed = [x for x in after if x not in before], [x for x in before if x not in after]
        if added or removed:
            changes.append({"part": name, "kind": "list", "added": added, "removed": removed})
    for key, name in (("subtotal", "Price before GST"), ("gst", "GST"), ("total", "Total price")):
        if old["price"][key] != new["price"][key]:
            changes.append({"part": name, "kind": "money", "old": old["price"][key], "new": new["price"][key]})
    part = ("proposal_id", "number", "version", "status", "created_at", "created_by_name")
    return {"old": {k: old[k] for k in part}, "new": {k: new[k] for k in part}, "changes": changes}


@router.get("/proposals/{proposal_id}")
async def read_proposal(proposal_id: str, ctx: Ctx = Depends(allow("proposals.view"))):
    proposal, lead = await load_doc(ctx, "proposals", proposal_id)
    versions = await ctx.db.proposals.find({"group_id": proposal["group_id"]}, {
        "_id": 0, "proposal_id": 1, "version": 1, "status": 1, "price.total": 1, "updated_at": 1, "created_by_name": 1}).sort("version", -1).to_list(100)
    return {**proposal, "lead": lead_part(lead), "versions": versions}


class ProposalBody(Body):
    revision: int
    title: Name
    intro: Text
    understanding: Text
    scope: Lines
    inclusions: Lines
    exclusions: Lines
    deliverables: Lines
    timeline: Annotated[List[Phase], Field(max_length=30)]
    terms: Lines
    price_mode: Literal["total", "sections", "hidden"]
    valid_until: Day
    estimate_id: Optional[Key] = None


@router.put("/proposals/{proposal_id}")
async def save_proposal(proposal_id: str, body: ProposalBody, ctx: Ctx = Depends(allow("proposals.edit"))):
    """With `estimate_id` the price is taken again from that approved estimate."""
    proposal, _ = await load_doc(ctx, "proposals", proposal_id, change=True)
    data = body.model_dump(exclude={"revision", "estimate_id"})
    if not body.valid_until or body.valid_until < today():
        raise HTTPException(status_code=400, detail="The valid-until date must be today or later")
    if body.estimate_id:
        data["price"] = price_of(await approved_estimate(ctx, proposal["lead_id"], body.estimate_id))
    return {"revision": await save_draft(ctx, "proposals", proposal, body.revision, data)}


@router.post("/proposals/{proposal_id}/submit")
async def submit_proposal(proposal_id: str, ctx: Ctx = Depends(allow("proposals.edit"))):
    proposal, _ = await load_doc(ctx, "proposals", proposal_id)
    if not proposal["scope"]:
        raise HTTPException(status_code=409, detail="Write the scope of work first")
    return await submit(ctx, "proposals", proposal_id)


@router.post("/proposals/{proposal_id}/decision")
async def decide_proposal(proposal_id: str, body: Decision, ctx: Ctx = Depends(allow("proposals.approve"))):
    await decide(ctx, "proposals", proposal_id, body)
    return {"saved": True}


@router.post("/proposals/{proposal_id}/sent")
async def send_proposal(proposal_id: str, body: Sent, ctx: Ctx = Depends(allow("proposals.edit"))):
    _, lead = await mark_sent(ctx, "proposals", proposal_id, body)
    await advance(ctx, lead, "proposal")
    return {"saved": True}


@router.post("/proposals/{proposal_id}/answer")
async def proposal_answer(proposal_id: str, body: CustomerAnswer, ctx: Ctx = Depends(allow("proposals.edit"))):
    return await customer_answer(ctx, "proposals", proposal_id, body)


@router.post("/proposals/{proposal_id}/version")
async def version_proposal(proposal_id: str, ctx: Ctx = Depends(allow("proposals.edit"))):
    days = (await get_settings(ctx))["proposal"]["validity_days"]
    return {"proposal_id": (await new_version(ctx, "proposals", proposal_id, {"valid_until": days_from_today(days)}))["proposal_id"]}


@router.get("/proposals/{proposal_id}/pdf")
async def proposal_pdf(proposal_id: str, ctx: Ctx = Depends(allow("proposals.view"))):
    proposal, lead = await load_doc(ctx, "proposals", proposal_id)
    raw = await run_in_threadpool(pdf.proposal_pdf, await get_settings(ctx), lead, proposal)
    await audit(ctx, "pdf.downloaded", "proposal", proposal_id, f"Downloaded proposal {proposal['number']} v{proposal['version']} as PDF")
    return pdf.response(raw, f"Proposal-{proposal['number']}-v{proposal['version']}")
