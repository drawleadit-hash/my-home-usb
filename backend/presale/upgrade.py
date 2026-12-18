"""
Brings a company's saved data up to date with this version of the app, once.
Runs on the first request after an update. Every step can run twice without harm.
"""
from presale.store import company_db, platform

LEADS_VERSION = 2

# Version 2: Pre-sale and Sale. The old stages, where they go now: (part, stage).
OLD_STAGES = {
    "enquiry": ("presale", "new_lead"), "qualified": ("presale", "new_lead"), "requirements": ("presale", "new_lead"),
    "site_visit": ("sale", "land_visit"), "estimation": ("sale", "re_planning"), "proposal": ("sale", "re_client"),
    "quotation": ("sale", "sale_follow_up"), "follow_up": ("sale", "sale_follow_up"),
}


async def _two_parts(db):
    from presale.stages import ORDER
    for old, (track, stage) in OLD_STAGES.items():
        await db.leads.update_many({"stage": old, "track": {"$exists": False}},
                                   {"$set": {"stage": stage, "track": track, "furthest": ORDER[stage]}})
        await db.leads.update_many({"stage": {"$in": ["won", "lost"]}, "stage_before_close": old, "track": {"$exists": False}},
                                   {"$set": {"stage_before_close": stage, "track": track, "furthest": ORDER[stage]}})
    await db.leads.update_many({"stage": "won", "track": {"$exists": False}}, {"$set": {"track": "sale", "furthest": ORDER["won"]}})
    await db.leads.update_many({"track": {"$exists": False}}, {"$set": {"track": "presale"}})


async def upgrade(company: dict) -> dict:
    if company.get("leads_version", 1) >= LEADS_VERSION:
        return company
    await _two_parts(company_db(company))
    await platform.companies.update_one({"company_id": company["company_id"]}, {"$set": {"leads_version": LEADS_VERSION}})
    return {**company, "leads_version": LEADS_VERSION}
