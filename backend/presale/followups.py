"""Follow-ups with a due time, and the reminders on the bell."""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from presale.access import (Ctx, allow, check_person, current, lead_scope, load_child, load_lead, people, record, role_permissions,
                            under_my_leads)
from presale.fields import Body, Key, Moment, Text, page_of
from presale.store import day_end, new_id, now_iso, today

router = APIRouter()

Kind = Literal["call", "whatsapp", "email", "meeting", "other"]


class FollowUp(Body):
    kind: Kind
    due_at: Moment
    assigned_to: Optional[Key] = None
    notes: Text = ""


async def lead_person(ctx: Ctx, lead: dict, user_id: Optional[str], permission: str) -> dict:
    """The person who gets work on this lead. They must be able to open it."""
    if not user_id or user_id == ctx.uid:
        return ctx.user
    person = await check_person(ctx, user_id, permission)
    if user_id not in (lead["owner_id"], lead.get("estimator_id")) and \
            "leads.view_all" not in role_permissions(ctx.company, person["role"]):
        raise HTTPException(status_code=400, detail=f"{person['name']} cannot open this lead. Choose its owner or a manager.")
    return person


async def _add(ctx: Ctx, lead: dict, body: FollowUp) -> dict:
    person = await lead_person(ctx, lead, body.assigned_to, "followups.manage")
    doc = {"followup_id": new_id("fup"), "lead_id": lead["lead_id"], "kind": body.kind, "due_at": body.due_at,
           "assigned_to": person["user_id"], "notes": body.notes, "status": "pending", "outcome": "",
           "created_by": ctx.uid, "created_at": now_iso()}
    await ctx.db.followups.insert_one(dict(doc))
    await record(ctx, "followup.added", "followup", doc["followup_id"], lead["lead_id"], f"Planned a follow-up for {person['name']}",
                 {"due_at": body.due_at}, body.notes)
    return {"followup_id": doc["followup_id"]}


@router.post("/leads/{lead_id}/followups")
async def add_followup(lead_id: str, body: FollowUp, ctx: Ctx = Depends(allow("followups.manage"))):
    return await _add(ctx, await load_lead(ctx, lead_id, change=True), body)


def followup_state(state: str) -> dict:
    now, end = now_iso(), day_end(today())
    return {"overdue": {"status": "pending", "due_at": {"$lt": now}},
            "today": {"status": "pending", "due_at": {"$gte": now, "$lt": end}},
            "upcoming": {"status": "pending", "due_at": {"$gte": end}},
            "pending": {"status": "pending"}, "done": {"status": "done"}, "all": {}}[state]


async def add_lead_names(ctx: Ctx, rows: list, person_key: str = "") -> list:
    """Adds the lead's number, name and phone, and the person's name, to each row."""
    leads = {d["lead_id"]: d async for d in ctx.db.leads.find(
        {"lead_id": {"$in": list({r["lead_id"] for r in rows})}},
        {"_id": 0, "lead_id": 1, "number": 1, "name": 1, "phone": 1, "stage": 1, "location": 1})}
    names = await people(ctx)
    for row in rows:
        row["lead"] = leads.get(row["lead_id"], {})
        if person_key:
            row["person_name"] = names.get(row.get(person_key), "")
    return rows


@router.get("/followups")
async def list_followups(state: Literal["overdue", "today", "upcoming", "pending", "done", "all"] = "pending",
                         lead_id: str = Query("", max_length=60), person: str = Query("", max_length=60),
                         page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(current)):
    parts = [await under_my_leads(ctx), followup_state(state)]
    if lead_id:
        parts.append({"lead_id": lead_id})
    if person:
        parts.append({"assigned_to": ctx.uid if person == "me" else person})
    query = {"$and": [p for p in parts if p] or [{}]}
    found = await page_of(ctx.db.followups, query, [("due_at", -1 if state in ("done", "all") else 1)], page, size)
    await add_lead_names(ctx, found["rows"], "assigned_to")
    return found


class FollowUpChange(Body):
    kind: Optional[Kind] = None
    due_at: Optional[Moment] = None
    assigned_to: Optional[Key] = None
    notes: Optional[Text] = None
    cancel: bool = False


async def _pending(ctx: Ctx, followup_id: str):
    doc, lead = await load_child(ctx, "followups", "followup_id", followup_id, change=True)
    if doc["status"] != "pending":
        raise HTTPException(status_code=409, detail="This follow-up is already finished")
    return doc, lead


@router.patch("/followups/{followup_id}")
async def change_followup(followup_id: str, body: FollowUpChange, ctx: Ctx = Depends(allow("followups.manage"))):
    doc, lead = await _pending(ctx, followup_id)
    change = {k: v for k, v in body.model_dump(exclude={"cancel"}).items() if v is not None}
    if body.assigned_to:
        await lead_person(ctx, lead, body.assigned_to, "followups.manage")
    if body.cancel:
        change = {"status": "cancelled"}
    if change:
        await ctx.db.followups.update_one({"followup_id": followup_id, "status": "pending"}, {"$set": change})
        await record(ctx, "followup.changed", "followup", followup_id, doc["lead_id"],
                     "Cancelled a follow-up" if body.cancel else "Changed a follow-up")
    return {"saved": True}


class Done(Body):
    outcome: Annotated[str, Field(min_length=2, max_length=4000)]
    next: Optional[FollowUp] = None


@router.post("/followups/{followup_id}/done")
async def finish_followup(followup_id: str, body: Done, ctx: Ctx = Depends(allow("followups.manage"))):
    doc, lead = await _pending(ctx, followup_id)
    if body.next:
        await lead_person(ctx, lead, body.next.assigned_to, "followups.manage")  # check before anything is saved
    result = await ctx.db.followups.update_one({"followup_id": followup_id, "status": "pending"}, {"$set": {
        "status": "done", "outcome": body.outcome, "done_at": now_iso(), "done_by": ctx.uid}})
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="This follow-up is already finished")
    await record(ctx, "followup.done", "followup", followup_id, doc["lead_id"], f"Finished a follow-up ({doc['kind']})", note=body.outcome)
    if body.next:
        await _add(ctx, lead, body.next)
    return {"saved": True}


@router.get("/reminders")
async def reminders(ctx: Ctx = Depends(current)):
    """What needs this person now: follow-ups and visits due by tonight, and deals for the accountant."""
    mine = {"$and": [p for p in (await under_my_leads(ctx), {"assigned_to": ctx.uid}) if p]}
    followups = []
    for state in ("overdue", "today"):
        rows = await ctx.db.followups.find({"$and": [mine, followup_state(state)]}, {"_id": 0}).sort("due_at", 1).limit(25).to_list(25)
        followups += [{**r, "state": state} for r in rows]
    visits = await ctx.db.visits.find({"$and": [mine, {"status": "scheduled", "scheduled_at": {"$lt": day_end(today())}}]},
                                      {"_id": 0, "report": 0, "photos": 0}).sort("scheduled_at", 1).limit(25).to_list(25)
    await add_lead_names(ctx, followups)
    await add_lead_names(ctx, visits)
    deals = await ctx.db.leads.find(
        {"$and": [p for p in (lead_scope(ctx), {"archived": False, "stage": "accountant_approval"}) if p]},
        {"_id": 0, "lead_id": 1, "number": 1, "name": 1, "value": 1, "stage_at": 1}).sort("stage_at", 1).limit(25).to_list(25) \
        if ctx.can("deals.approve") else []
    return {"followups": followups, "visits": visits, "deals": deals, "count": len(followups) + len(visits) + len(deals)}
