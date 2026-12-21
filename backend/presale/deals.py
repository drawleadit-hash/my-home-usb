"""
Moving a lead through its stages, from Pre-sale on to Sale, and closing the deal:
Deal Close (with the amount), then the accountant approves it (Project Onboarded)
or sends it back to Revision.
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from presale.access import Ctx, allow, check_person, load_lead, record
from presale.fields import Amount, Body, Day, Key, Short, Text
from presale.leads import save_value
from presale.pdf import number
from presale.settings import get_settings
from presale.stages import CLOSED, book, set_stage, track_of
from presale.store import now_iso, today
from presale.workspace import sections_off

router = APIRouter()

CHANGED = HTTPException(status_code=409, detail="Somebody else just changed this lead. Please look again.")
WAITING = HTTPException(status_code=409, detail="This deal is waiting for the accountant. Only they can move it now.")


async def _close_open_work(ctx: Ctx, lead_id: str):
    why = "The deal was closed"
    await ctx.db.followups.update_many({"lead_id": lead_id, "status": "pending"}, {"$set": {"status": "cancelled", "outcome": why}})
    await ctx.db.visits.update_many({"lead_id": lead_id, "status": "scheduled"}, {"$set": {"status": "cancelled", "cancel_reason": why}})


def _need_sale(lead: dict):
    if track_of(lead) != "sale":
        raise HTTPException(status_code=409, detail="Send this lead to Sale first.")


class StageBody(Body):
    stage: Annotated[str, Field(max_length=30)]


@router.post("/leads/{lead_id}/stage")
async def move_stage(lead_id: str, body: StageBody, ctx: Ctx = Depends(allow("leads.edit"))):
    """Any stage of the lead's own part, forward or back."""
    lead = await load_lead(ctx, lead_id, change=True)
    before, track = lead["stage"], track_of(lead)
    stages = book(ctx)
    if body.stage not in stages.free(track):
        raise HTTPException(status_code=400, detail="This stage is not one you can choose here")
    if before == "accountant_approval":
        raise WAITING
    if body.stage == before:
        return {"saved": True}
    if not await set_stage(ctx, lead, body.stage):
        raise CHANGED
    await record(ctx, "lead.stage", "lead", lead_id, lead_id, f"Moved from {stages.name(before)} to {stages.name(body.stage)}")
    return {"saved": True}


class ToSale(Body):
    owner_id: Optional[Key] = None
    note: Text = ""


@router.post("/leads/{lead_id}/to-sale")
async def send_to_sale(lead_id: str, body: ToSale, ctx: Ctx = Depends(allow("leads.edit"))):
    """Pre-sale hands the lead to the sales team. It starts there as a New Appointment."""
    lead = await load_lead(ctx, lead_id, change=True)
    if track_of(lead) != "presale" or lead["stage"] in CLOSED:
        raise HTTPException(status_code=409, detail="This lead is already in Sale")
    if "sale" in sections_off(ctx.workspace):  # nobody could see the lead there
        raise HTTPException(status_code=409, detail="Sale is switched off for this company. The Business Owner can switch it on in Creation.")
    change = {"track": "sale", "presale_owner_id": lead["owner_id"], "sent_to_sale_at": now_iso()}
    words = "Sent to Sale"
    if body.owner_id and body.owner_id != lead["owner_id"]:
        person = await check_person(ctx, body.owner_id, "sale.view")
        change["owner_id"] = person["user_id"]
        words += f", for {person['name']}"
    if not await set_stage(ctx, lead, "new_appointment", change):
        raise CHANGED
    await record(ctx, "lead.to_sale", "lead", lead_id, lead_id, words, {k: v for k, v in change.items() if k != "sent_to_sale_at"}, body.note)
    return {"saved": True}


class CloseDeal(Body):
    amount: Amount
    notes: Text = ""


@router.post("/leads/{lead_id}/close-deal")
async def close_deal(lead_id: str, body: CloseDeal, ctx: Ctx = Depends(allow("deals.close"))):
    """The customer agreed. The amount is recorded; next the accountant has to approve it."""
    lead = await load_lead(ctx, lead_id, change=True)
    _need_sale(lead)
    if lead["stage"] == "accountant_approval":
        raise WAITING
    if not body.amount or body.amount <= 0:
        raise HTTPException(status_code=400, detail="Enter the amount the customer agreed to")
    deal = {"amount": body.amount, "notes": body.notes, "by_name": ctx.user["name"], "at": now_iso()}
    if not await set_stage(ctx, lead, "deal_close", {"deal": deal}):
        raise CHANGED
    await save_value(ctx, lead, deal_value=body.amount)
    await record(ctx, "deal.closed", "lead", lead_id, lead_id, f"Deal closed for Rs. {number(body.amount, 0)}", {"value": body.amount}, body.notes)
    return {"saved": True}


@router.post("/leads/{lead_id}/to-accountant")
async def send_to_accountant(lead_id: str, ctx: Ctx = Depends(allow("deals.close"))):
    lead = await load_lead(ctx, lead_id, change=True)
    if lead["stage"] != "deal_close":
        raise HTTPException(status_code=409, detail="Close the deal with its amount first")
    if not await set_stage(ctx, lead, "accountant_approval"):
        raise CHANGED
    await record(ctx, "deal.submitted", "lead", lead_id, lead_id, "Sent to the accountant for approval")
    return {"saved": True}


class Accountant(Body):
    approve: bool
    on: Day = ""
    note: Text = ""


@router.post("/leads/{lead_id}/accountant")
async def accountant_decision(lead_id: str, body: Accountant, ctx: Ctx = Depends(allow("deals.approve"))):
    """Approve: the project is onboarded (won). Send back: to Revision, with the reason."""
    lead = await load_lead(ctx, lead_id, change=True)
    if lead["stage"] != "accountant_approval":
        raise HTTPException(status_code=409, detail="This deal is not waiting for the accountant")
    if body.on and body.on > today():
        raise HTTPException(status_code=400, detail="The date cannot be in the future")
    if not body.approve:
        if len(body.note.strip()) < 3:
            raise HTTPException(status_code=400, detail="Write what has to change")
        back = {"note": body.note, "by_name": ctx.user["name"], "at": now_iso()}
        if not await set_stage(ctx, lead, "revision", {"revision": back}):
            raise CHANGED
        await record(ctx, "deal.sent_back", "lead", lead_id, lead_id, "The accountant sent the deal back for revision", note=body.note)
        return {"saved": True}
    amount = (lead.get("deal") or {}).get("amount") or lead.get("value") or 0
    won = {"value": amount, "on": body.on or today(), "notes": body.note, "by_name": ctx.user["name"], "at": now_iso(),
           "closed_by_name": (lead.get("deal") or {}).get("by_name", "")}
    if not await set_stage(ctx, lead, "won", {"won": won, "deal_value": amount, "value": amount, "closed_at": now_iso(),
                                              "stage_before_close": lead["stage"], "revision": None}):
        raise CHANGED
    await _close_open_work(ctx, lead_id)
    await record(ctx, "deal.won", "lead", lead_id, lead_id, f"Project onboarded: Rs. {number(amount, 0)}", {"value": amount}, body.note)
    return {"saved": True}


class Lost(Body):
    reason: Short
    competitor: Short = ""
    notes: Text = ""


@router.post("/leads/{lead_id}/lost")
async def mark_lost(lead_id: str, body: Lost, ctx: Ctx = Depends(allow("leads.edit", "deals.close"))):
    """In Pre-sale whoever works on the lead may mark it lost; in Sale it needs "deals.close"."""
    lead = await load_lead(ctx, lead_id, change=True)
    ctx.need("deals.close" if track_of(lead) == "sale" else "leads.edit")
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
    """A lost lead goes back where it was. An onboarded one goes to Revision."""
    lead = await load_lead(ctx, lead_id)
    if lead["archived"] or lead["stage"] not in ("won", "lost"):
        raise HTTPException(status_code=409, detail="Only a closed deal can be opened again")
    before = lead.get("stage_before_close")
    track = track_of(lead)
    if lead["stage"] == "won":
        back = "revision"
    else:
        back = before if before in book(ctx).track(track) and before != "accountant_approval" else (
            "new_lead" if track == "presale" else "new_appointment")
    change = {"closed_at": None, "won": None, "lost": None}
    if back == "revision":
        change["revision"] = {"note": body.reason, "by_name": ctx.user["name"], "at": now_iso()}
    if not await set_stage(ctx, lead, back, change):
        raise CHANGED
    await record(ctx, "deal.reopened", "lead", lead_id, lead_id, "Opened the deal again", note=body.reason)
    return {"saved": True}
