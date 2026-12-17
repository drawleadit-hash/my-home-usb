"""The way of a lead: enquiry to won or lost, and what each step needs first."""
from fastapi import HTTPException

from presale.access import Ctx
from presale.store import now_iso

STAGES = {
    "enquiry": "Enquiry", "qualified": "Qualified", "requirements": "Requirements", "site_visit": "Site visit",
    "estimation": "BOQ and estimate", "proposal": "Proposal", "quotation": "Quotation", "follow_up": "Follow-up",
    "won": "Won", "lost": "Lost",
}
OPEN = [s for s in STAGES if s not in ("won", "lost")]
ORDER = {s: i for i, s in enumerate(OPEN)} | {"won": len(OPEN)}


async def set_stage(ctx: Ctx, lead: dict, stage: str, extra: dict = None) -> bool:
    """Moves the lead, unless somebody else moved it in the meantime."""
    change = {"stage": stage, "stage_at": now_iso(), **(extra or {})}
    update = {"$set": change, "$push": {"stage_history": {"stage": stage, "at": now_iso(), "by": ctx.user["name"]}}}
    if stage in ORDER:
        update["$max"] = {"furthest": ORDER[stage]}
    result = await ctx.db.leads.update_one({"lead_id": lead["lead_id"], "stage": lead["stage"]}, update)
    if result.modified_count:
        lead.update(change)
    return bool(result.modified_count)


async def advance(ctx: Ctx, lead: dict, stage: str):
    """Work was done that belongs to `stage`: move forward, never back."""
    if lead["stage"] in OPEN and ORDER[stage] > ORDER[lead["stage"]]:
        await set_stage(ctx, lead, stage)


async def missing_step(ctx: Ctx, lead: dict, stage: str, require_visit: bool) -> str:
    """Empty when the lead may move to `stage`, else what must be done first."""
    if stage == "enquiry":
        return ""
    if (lead.get("qualification") or {}).get("decision") != "qualified":
        return "Qualify this lead first."
    if stage == "qualified":
        return ""
    if not lead.get("requirements"):
        return "Record the customer requirements first."
    if stage == "requirements":
        return ""
    here = {"lead_id": lead["lead_id"]}
    if stage == "site_visit" or require_visit:
        if not await ctx.db.visits.find_one({**here, "status": "completed"}, {"_id": 1}):
            return "Finish a site visit report first."
        if stage == "site_visit":
            return ""
    if not await ctx.db.estimates.find_one({**here, "status": "approved"}, {"_id": 1}):
        return "Get a BOQ and estimate approved first."
    sent = {**here, "status": {"$in": ["sent", "accepted"]}}
    if stage == "proposal" and not await ctx.db.proposals.find_one(sent, {"_id": 1}):
        return "Send a proposal to the customer first."
    if stage in ("quotation", "follow_up") and not await ctx.db.quotations.find_one(sent, {"_id": 1}):
        return "Send a quotation to the customer first."
    return ""
