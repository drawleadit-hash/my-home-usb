"""
The shared life of an estimate, a proposal and a quotation:

    draft -> submitted -> approved -> sent -> accepted / rejected
                 |                     (an estimate stops at approved)
                 -> draft again, with the reason

Only a draft can be changed. After that a new version is made, so what was approved
or sent to a customer always stays as it was.
"""
from typing import Annotated, Literal, Optional

from fastapi import HTTPException
from pydantic import Field
from pymongo.errors import DuplicateKeyError

from presale.access import Ctx, load_child, record, under_my_leads
from presale.fields import Body, Text, page_of, search_filter
from presale.followups import add_lead_names
from presale.settings import get_settings
from presale.store import new_id, now_iso, today

# collection: id field, name, permission to change, permission to approve
KINDS = {
    "estimates": ("estimate_id", "Estimate", "boq.edit", "boq.approve"),
    "proposals": ("proposal_id", "Proposal", "proposals.edit", "proposals.approve"),
    "quotations": ("quotation_id", "Quotation", "quotations.edit", "quotations.approve"),
}


class Decision(Body):
    approve: bool
    note: Text = ""


class Sent(Body):
    channel: Literal["email", "whatsapp", "in_person", "courier"]
    note: Text = ""


class CustomerAnswer(Body):
    accepted: bool
    note: Annotated[str, Field(max_length=2000)] = ""


async def load_doc(ctx: Ctx, kind: str, doc_id: str, change: bool = False):
    return await load_child(ctx, kind, KINDS[kind][0], doc_id, change)


async def move(ctx: Ctx, kind: str, doc: dict, old: str, new: str, text: str, extra: Optional[dict] = None, note: str = ""):
    """Change the status, only if it is still `old`."""
    key, name, *_ = KINDS[kind]
    step = {"status": new, "at": now_iso(), "by": ctx.user["name"], "note": note}
    result = await ctx.db[kind].update_one({key: doc[key], "status": old}, {
        "$set": {"status": new, "updated_at": now_iso(), **(extra or {})}, "$push": {"history": step}})
    if not result.modified_count:
        raise HTTPException(status_code=409, detail=f"This {name.lower()} is {status_word(doc['status'])}, so this is not possible now.")
    await record(ctx, f"{name.lower()}.{new}", name.lower(), doc[key], doc["lead_id"], f"{name} {label(doc)} {text}", note=note)


def status_word(status: str) -> str:
    return {"draft": "a draft", "submitted": "waiting for approval", "not_selected": "not selected",
            "superseded": "replaced by a newer version"}.get(status, status)


def label(doc: dict) -> str:
    return f"{doc['number']} v{doc['version']}"


def lead_part(lead: dict) -> dict:
    """What a document page shows about its customer."""
    return {k: lead.get(k) for k in ("lead_id", "number", "name", "company_name", "phone", "location", "stage", "project_type", "archived")}


async def submit(ctx: Ctx, kind: str, doc_id: str):
    doc, _ = await load_doc(ctx, kind, doc_id, change=True)
    await move(ctx, kind, doc, "draft", "submitted", "sent for approval",
               {"submitted_by": ctx.uid, "submitted_by_name": ctx.user["name"], "review_note": ""})
    return {"saved": True}


async def decide(ctx: Ctx, kind: str, doc_id: str, body: Decision) -> tuple:
    """(record, lead) after approving it, or sending it back with a reason."""
    doc, lead = await load_doc(ctx, kind, doc_id, change=True)
    if not body.approve:
        if not body.note:
            raise HTTPException(status_code=400, detail="Write what must be changed")
        await move(ctx, kind, doc, "submitted", "draft", "sent back for changes", {"review_note": body.note}, body.note)
        return doc, lead
    await move(ctx, kind, doc, "submitted", "approved", "approved",
               {"approved_by": ctx.uid, "approved_by_name": ctx.user["name"], "approved_at": now_iso(), "review_note": body.note}, body.note)
    return doc, lead


async def replace_older(ctx: Ctx, kind: str, doc: dict, statuses: list):
    """The older versions of the same document stop counting."""
    await ctx.db[kind].update_many({"group_id": doc["group_id"], "version": {"$lt": doc["version"]}, "status": {"$in": statuses}},
                                   {"$set": {"status": "superseded"}})


async def mark_sent(ctx: Ctx, kind: str, doc_id: str, body: Sent) -> tuple:
    doc, lead = await load_doc(ctx, kind, doc_id, change=True)
    if doc.get("valid_until") and doc["valid_until"] < today():
        raise HTTPException(status_code=409, detail="The valid-until date has passed. Make a new version with a new date.")
    how = {"email": "by email", "whatsapp": "by WhatsApp", "in_person": "in person", "courier": "by courier"}[body.channel]
    await move(ctx, kind, doc, "approved", "sent", f"sent to the customer {how}", {"sent_at": now_iso(), "sent_by_name": ctx.user["name"],
                                                                                  "sent_channel": body.channel}, body.note)
    await replace_older(ctx, kind, doc, ["draft", "submitted", "approved", "sent"])
    return doc, lead


async def customer_answer(ctx: Ctx, kind: str, doc_id: str, body: CustomerAnswer):
    doc, _ = await load_doc(ctx, kind, doc_id, change=True)
    await move(ctx, kind, doc, "sent", "accepted" if body.accepted else "rejected",
               "accepted by the customer" if body.accepted else "refused by the customer",
               {"decided_at": now_iso(), "customer_note": body.note}, body.note)
    return {"saved": True}


async def new_version(ctx: Ctx, kind: str, doc_id: str, change: Optional[dict] = None) -> dict:
    """A draft copy with the next version number. Only one draft for each document at a time."""
    key, name, *_ = KINDS[kind]
    doc, _ = await load_doc(ctx, kind, doc_id, change=True)
    open_one = await ctx.db[kind].find_one({"group_id": doc["group_id"], "status": {"$in": ["draft", "submitted"]}}, {"_id": 0, "version": 1})
    if open_one:
        raise HTTPException(status_code=409, detail=f"Version {open_one['version']} is still open. Finish that one first.")
    newest = await ctx.db[kind].find_one({"group_id": doc["group_id"]}, {"_id": 0, "version": 1}, sort=[("version", -1)])
    copy = {k: v for k, v in doc.items() if not k.startswith(("approved_", "submitted_", "sent_", "decided_", "customer_"))}
    copy.update({key: new_id(name[:3].lower()), "version": newest["version"] + 1, "status": "draft", "revision": 1, "review_note": "",
                 "created_by": ctx.uid, "created_by_name": ctx.user["name"], "created_at": now_iso(), "updated_at": now_iso(),
                 "history": [], **(change or {})})
    try:
        await ctx.db[kind].insert_one(dict(copy))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Somebody else just made a new version. Please look again.")
    await record(ctx, f"{name.lower()}.version", name.lower(), copy[key], doc["lead_id"], f"Started {name.lower()} {label(copy)}")
    return copy


async def save_draft(ctx: Ctx, kind: str, doc: dict, revision: int, data: dict) -> int:
    """Save a draft, unless it was changed by somebody else since it was opened."""
    key, name, *_ = KINDS[kind]
    result = await ctx.db[kind].update_one({key: doc[key], "status": "draft", "revision": revision},
                                           {"$set": {**data, "updated_at": now_iso(), "updated_by_name": ctx.user["name"]}, "$inc": {"revision": 1}})
    if not result.modified_count:
        if doc["status"] != "draft":
            raise HTTPException(status_code=409, detail=f"This {name.lower()} is {status_word(doc['status'])}. Make a new version to change it.")
        raise HTTPException(status_code=409, detail="Somebody else changed this since you opened it. Load it again before you save.")
    await record(ctx, f"{name.lower()}.saved", name.lower(), doc[key], doc["lead_id"], f"Saved {name.lower()} {label(doc)}")
    return revision + 1


async def list_docs(ctx: Ctx, kind: str, search: str, status: str, lead_id: str, page: int, size: int, hide: dict) -> dict:
    parts = [await under_my_leads(ctx)]
    if status:
        parts.append({"status": status})
    if lead_id:
        parts.append({"lead_id": lead_id})
    if search.strip():
        # Search by the document itself, or by its customer.
        leads = await ctx.db.leads.distinct("lead_id", search_filter(search, ["name", "phone", "number", "company_name"]))
        parts.append({"$or": [*search_filter(search, ["number", "title"])["$or"], {"lead_id": {"$in": leads}}]})
    query = {"$and": [p for p in parts if p] or [{}]}
    found = await page_of(ctx.db[kind], query, [("updated_at", -1)], page, size, hide)
    await add_lead_names(ctx, found["rows"])
    return found


async def waiting_for_me(ctx: Ctx) -> list:
    """Documents this person can approve now."""
    waiting = []
    limit = (await get_settings(ctx))["quotation"]["discount_limit_pct"]
    for kind, (key, name, _, permission) in KINDS.items():
        if not ctx.can(permission):
            continue
        parts = [await under_my_leads(ctx), {"status": "submitted"}]
        if kind == "quotations" and not ctx.is_owner:
            parts.append({"totals.discount_pct": {"$lte": limit}})
        rows = await ctx.db[kind].find({"$and": [p for p in parts if p]}, {
            "_id": 0, key: 1, "number": 1, "version": 1, "title": 1, "lead_id": 1, "submitted_by_name": 1, "updated_at": 1,
            "totals.total": 1}).sort("updated_at", 1).limit(25).to_list(25)
        waiting += [{**r, "kind": kind, "name": name, "id": r[key]} for r in rows]
    return await add_lead_names(ctx, waiting)
