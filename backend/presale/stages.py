"""
The way of a lead, in two parts.

Pre-sale: the first calls, until an appointment. A person sends the lead on to Sale.
Sale: from the appointment until the deal is closed and the accountant approves it.
"won" is shown as Project Onboarded. A lead keeps its part (`track`) when it is lost.
"""
from presale.access import Ctx
from presale.store import now_iso

PRESALE = {
    "new_lead": "New Lead", "rnr": "RNR", "new_rnr": "New RNR Leads", "follow_up": "Follow-up",
    "package_sent": "Package Details Send", "appointment": "Appointment Booked", "office_visit": "Office Visit",
}
SALE = {
    "new_appointment": "New Appointment", "sale_office_visit": "Office Visit", "sale_follow_up": "Followup",
    "re_request": "RE - Request", "re_planning": "RE - Planning", "re_client": "RE - Client",
    "land_visit": "Client Land Visit", "projects_visit": "Our Projects Visit", "deal_close": "Deal Close",
    "accountant_approval": "Accountant Approval", "revision": "Revision",
}
CLOSED = {"won": "Project Onboarded", "lost": "Lost"}
STAGES = {**PRESALE, **SALE, **CLOSED}
TRACKS = {"presale": PRESALE, "sale": SALE}
OPEN = [*PRESALE, *SALE]

# Stages a person may move a lead to with one click. The others have their own step:
# Deal Close needs the amount, the accountant approves or sends back to Revision.
FREE = {"presale": list(PRESALE), "sale": [s for s in SALE if s not in ("deal_close", "accountant_approval", "revision")]}

# How far a lead came, for the funnel. Revision is a step back from the accountant.
ORDER = {s: i for i, s in enumerate(OPEN)} | {"revision": len(PRESALE) + list(SALE).index("deal_close"), "won": len(OPEN)}
FUNNEL = ["new_lead", "appointment", "new_appointment", "deal_close", "won"]


def track_of(lead: dict) -> str:
    return lead.get("track") or ("sale" if lead["stage"] in SALE or lead["stage"] == "won" else "presale")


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
