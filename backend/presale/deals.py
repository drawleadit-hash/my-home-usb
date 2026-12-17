"""Moving a lead through the stages, and closing it as won or lost."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from presale.access import Ctx, allow, load_lead, record
from presale.fields import Body, Day, Key, Short, Text
from presale.leads import save_value
from presale.pdf import number
from presale.settings import get_settings
from presale.stages import OPEN, STAGES, missing_step, set_stage
from presale.store import now_iso, today

router = APIRouter()

CHANGED = HTTPException(status_code=409, detail="Somebody else just changed this lead. Please look again.")


class StageBody(Body):
    stage: Literal["enquiry", "qualified", "requirements", "site_visit", "estimation", "proposal", "quotation", "follow_up"]


@router.post("/leads/{lead_id}/stage")
async def move_stage(lead_id: str, body: StageBody, ctx: Ctx = Depends(allow("leads.edit"))):
    """Back is always possible. Forward needs the work of that stage to be done."""
    lead = await load_lead(ctx, lead_id, change=True)
    before = lead["stage"]
    if body.stage == before:
        return {"saved": True}
    if OPEN.index(body.stage) > OPEN.index(before):
        problem = await missing_step(ctx, lead, body.stage, (await get_settings(ctx))["require_site_visit"])
        if problem:
            raise HTTPException(status_code=409, detail=problem)
    if not await set_stage(ctx, lead, body.stage):
        raise CHANGED
    await record(ctx, "lead.stage", "lead", lead_id, lead_id, f"Moved from {STAGES[before]} to {STAGES[body.stage]}")
    return {"saved": True}


async def _close_open_work(ctx: Ctx, lead_id: str):
    why = "The deal was closed"
    await ctx.db.followups.update_many({"lead_id": lead_id, "status": "pending"}, {"$set": {"status": "cancelled", "outcome": why}})
    await ctx.db.visits.update_many({"lead_id": lead_id, "status": "scheduled"}, {"$set": {"status": "cancelled", "cancel_reason": why}})


class Won(Body):
    quotation_id: Key
    won_on: Day = ""
    notes: Text = ""


@router.post("/leads/{lead_id}/won")
async def mark_won(lead_id: str, body: Won, ctx: Ctx = Depends(allow("deals.close"))):
    lead = await load_lead(ctx, lead_id, change=True)
    quotation = await ctx.db.quotations.find_one({"quotation_id": body.quotation_id, "lead_id": lead_id}, {"_id": 0})
    if not quotation or quotation["status"] not in ("sent", "accepted"):
        raise HTTPException(status_code=409, detail="Choose a quotation that was sent to the customer")
    if quotation["status"] == "sent" and quotation["valid_until"] < today():
        raise HTTPException(status_code=409, detail="This quotation has expired. Make a new version with a new date.")
    if body.won_on and body.won_on > today():
        raise HTTPException(status_code=400, detail="The date cannot be in the future")
    total = quotation["totals"]["total"]
    won = {"quotation_id": quotation["quotation_id"], "quotation_number": quotation["number"], "value": total,
           "on": body.won_on or today(), "notes": body.notes, "by_name": ctx.user["name"], "at": now_iso()}
    # Closes only a deal that is still open, so two people cannot close it two ways.
    if not await set_stage(ctx, lead, "won", {"won": won, "deal_value": total, "value": total, "closed_at": now_iso(),
                                              "stage_before_close": lead["stage"]}):
        raise CHANGED
    await ctx.db.quotations.update_one({"quotation_id": quotation["quotation_id"]},
                                       {"$set": {"status": "accepted", "decided_at": now_iso()}})
    await ctx.db.quotations.update_many(
        {"lead_id": lead_id, "quotation_id": {"$ne": quotation["quotation_id"]},
         "status": {"$in": ["draft", "submitted", "approved", "sent", "accepted"]}}, {"$set": {"status": "not_selected"}})
    await _close_open_work(ctx, lead_id)
    await record(ctx, "deal.won", "lead", lead_id, lead_id, f"Deal won with {quotation['number']}: Rs. {number(total, 0)}",
                 {"quotation_id": quotation["quotation_id"], "value": total}, body.notes)
    return {"saved": True}


class Lost(Body):
    reason: Short
    competitor: Short = ""
    notes: Text = ""


@router.post("/leads/{lead_id}/lost")
async def mark_lost(lead_id: str, body: Lost, ctx: Ctx = Depends(allow("deals.close"))):
    lead = await load_lead(ctx, lead_id, change=True)
    if body.reason not in (await get_settings(ctx))["lost_reasons"]:
        raise HTTPException(status_code=400, detail="Choose a reason from the list")
    lost = {**body.model_dump(), "by_name": ctx.user["name"], "at": now_iso()}
    if not await set_stage(ctx, lead, "lost", {"lost": lost, "closed_at": now_iso(), "stage_before_close": lead["stage"]}):
        raise CHANGED
    await _close_open_work(ctx, lead_id)
    await record(ctx, "deal.lost", "lead", lead_id, lead_id, f"Deal lost: {body.reason}", lost, body.notes)
    return {"saved": True}


class Reopen(Body):
    reason: Annotated[str, Field(min_length=3, max_length=500)]


@router.post("/leads/{lead_id}/reopen")
async def reopen(lead_id: str, body: Reopen, ctx: Ctx = Depends(allow("deals.reopen"))):
    lead = await load_lead(ctx, lead_id)
    if lead["archived"] or lead["stage"] not in ("won", "lost"):
        raise HTTPException(status_code=409, detail="Only a closed deal can be opened again")
    if not await set_stage(ctx, lead, lead.get("stage_before_close") or "follow_up", {"closed_at": None, "won": None, "lost": None}):
        raise CHANGED
    await save_value(ctx, lead, deal_value=None)
    await ctx.db.quotations.update_many({"lead_id": lead_id, "status": "accepted"}, {"$set": {"status": "sent"}})
    await record(ctx, "deal.reopened", "lead", lead_id, lead_id, "Opened the deal again", note=body.reason)
    return {"saved": True}
