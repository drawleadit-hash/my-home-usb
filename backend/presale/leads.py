"""Enquiries and leads: list, details, owner, qualification, requirements, and the timeline."""
import csv
import io
from typing import Annotated, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import Field

from presale.access import Ctx, allow, audit, check_person, current, lead_scope, load_lead, my_tracks, people, record, timeline
from presale.engine import lead_score
from presale.lead_fields import clean_values, get_fields
from presale.fields import Amount, Body, Day, Email, Key, Name, Phone, Short, Size, Text, page_of, phone_key, search_filter
from presale.settings import date_range, get_settings
from presale.stages import CLOSED, ORDER, book, track_of
from presale.store import new_id, next_number, now_iso, today

router = APIRouter()

# Empty: not known yet.
ProjectType = Literal["", "new_house", "villa", "apartment", "commercial", "renovation", "interior", "other"]
SORTS = {
    "newest": [("created_at", -1)], "oldest": [("created_at", 1)], "name": [("name", 1)], "value": [("value", -1)],
    "score": [("score", -1), ("created_at", -1)], "activity": [("last_activity_at", -1)],
}
ROW = {"stage_history": 0, "requirements": 0, "qualification": 0, "notes": 0, "phone_key": 0}


# ==================== List ====================

async def lead_query(ctx: Ctx, search="", stage="", owner="", source="", rating="", project_type="", start="", end="",
                     archived=False, track="") -> dict:
    parts = [{"archived": archived}, lead_scope(ctx), {"track": track} if track else None,
             search_filter(search, ["name", "company_name", "phone", "email", "number", "location", "city"])]
    if stage == "open":
        parts.append({"stage": {"$nin": list(CLOSED)}})  # also the company's own stages
    elif stage:
        parts.append({"stage": stage})
    for key, value in (("owner_id", owner), ("source", source), ("rating", rating), ("project_type", project_type)):
        if value:
            parts.append({key: None if value == "none" else value})
    created = date_range(start, end)
    if created:
        parts.append({"created_at": created})
    return {"$and": [p for p in parts if p]}


def lead_filters(search: str = Query("", max_length=80), stage: str = Query("", max_length=30),
                 owner: str = Query("", max_length=40), source: str = Query("", max_length=100),
                 rating: str = Query("", max_length=10), project_type: str = Query("", max_length=20),
                 start: str = Query("", max_length=10), end: str = Query("", max_length=10), archived: bool = False,
                 track: Literal["", "presale", "sale"] = "") -> dict:
    return dict(search=search, stage=stage, owner=owner, source=source, rating=rating, project_type=project_type,
                start=start, end=end, archived=archived, track=track)


async def with_names(ctx: Ctx, rows: List[dict]) -> List[dict]:
    names = await people(ctx)
    for row in rows:
        row["owner_name"] = names.get(row.get("owner_id"), "")
        row["estimator_name"] = names.get(row.get("estimator_id"), "")
    return rows


async def with_next_followup(ctx: Ctx, rows: List[dict]) -> List[dict]:
    """When the next planned follow-up of each lead is due."""
    due = {r["_id"]: r["due_at"] async for r in ctx.db.followups.aggregate([
        {"$match": {"lead_id": {"$in": [r["lead_id"] for r in rows]}, "status": "pending"}},
        {"$group": {"_id": "$lead_id", "due_at": {"$min": "$due_at"}}}])}
    for row in rows:
        row["next_followup_at"] = due.get(row["lead_id"])
    return rows


def stages_of(ctx: Ctx, track: str) -> dict:
    """The company's stages of one part, with how it ends: Sale ends onboarded or lost, Pre-sale lost."""
    stages = book(ctx)
    ends = {k: stages.name(k) for k in CLOSED}
    if track == "presale":
        return {**stages.track("presale"), "lost": ends["lost"]}
    if track == "sale":
        return {**stages.track("sale"), **ends}
    return {**stages.track("presale"), **stages.track("sale"), **ends}


@router.get("/leads")
async def list_leads(filters: dict = Depends(lead_filters),
                     sort: Literal["newest", "oldest", "name", "value", "score", "activity"] = "newest",
                     page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(current)):
    found = await page_of(ctx.db.leads, await lead_query(ctx, **filters), SORTS[sort] + [("lead_id", 1)], page, size, ROW)
    await with_names(ctx, found["rows"])
    await with_next_followup(ctx, found["rows"])
    return found


@router.get("/leads/summary")
async def summary(filters: dict = Depends(lead_filters), ctx: Ctx = Depends(current)):
    """For the boxes above a list: how many leads, and their value, in each stage and each rating."""
    query = await lead_query(ctx, **{**filters, "stage": "", "rating": ""})
    sums = {s["_id"]: s async for s in ctx.db.leads.aggregate([
        {"$match": query}, {"$group": {"_id": "$stage", "count": {"$sum": 1}, "value": {"$sum": "$value"}}}])}
    ratings = {s["_id"]: s async for s in ctx.db.leads.aggregate([
        {"$match": {"$and": [query, {"stage": {"$nin": list(CLOSED)}}]}},
        {"$group": {"_id": "$rating", "count": {"$sum": 1}, "value": {"$sum": "$value"}}}])}
    return {
        "total": sum(s["count"] for s in sums.values()), "value": sum(s["value"] for s in sums.values()),
        "stages": [{"stage": k, "name": n, "count": sums.get(k, {}).get("count", 0), "value": sums.get(k, {}).get("value", 0)}
                   for k, n in stages_of(ctx, filters["track"]).items()],
        "ratings": {k: {"count": ratings.get(k, {}).get("count", 0), "value": ratings.get(k, {}).get("value", 0)}
                    for k in ("hot", "warm", "cold")},
    }


@router.get("/leads/board")
async def board(filters: dict = Depends(lead_filters), ctx: Ctx = Depends(current)):
    """The newest leads of each stage, with the true number and value of all of them."""
    query = await lead_query(ctx, **{**filters, "stage": ""})
    sums = {s["_id"]: s async for s in ctx.db.leads.aggregate([
        {"$match": query}, {"$group": {"_id": "$stage", "count": {"$sum": 1}, "value": {"$sum": "$value"}}}])}
    columns = []
    for stage, name in stages_of(ctx, filters["track"]).items():
        rows = await ctx.db.leads.find({"$and": [query, {"stage": stage}]}, {"_id": 0, **ROW}).sort("stage_at", -1).limit(30).to_list(30)
        columns.append({"stage": stage, "name": name, "count": sums.get(stage, {}).get("count", 0),
                        "value": sums.get(stage, {}).get("value", 0), "rows": await with_names(ctx, rows)})
    return columns


def csv_file(name: str, header: List[str], rows: List[list]) -> Response:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows:
        # A cell that starts like a formula could run when the sheet is opened.
        writer.writerow([f"'{c}" if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in row])
    return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/leads/export")
async def export_leads(filters: dict = Depends(lead_filters), ctx: Ctx = Depends(allow("leads.export"))):
    rows = await ctx.db.leads.find(await lead_query(ctx, **filters), {"_id": 0}).sort("created_at", -1).to_list(20000)
    await with_names(ctx, rows)
    await audit(ctx, "leads.exported", "lead", None, f"Downloaded {len(rows)} leads")
    return csv_file(
        f"leads-{today()}.csv",
        ["Number", "Name", "Company", "Phone", "Email", "Source", "Project", "Address", "City", "State", "Location", "Area sqft",
         "Budget from", "Budget to", "Stage", "Rating", "Score", "Value", "Owner", "Estimator", "Created", "Lost reason"],
        [[r["number"], r["name"], r["company_name"], r["phone"], r["email"], r["source"], r["project_type"], r.get("address", ""),
          r.get("city", ""), r.get("state", ""), r["location"],
          r["area_sqft"], r["budget_min"], r["budget_max"], book(ctx).name(r["stage"]), r.get("rating") or "", r.get("score"), r["value"],
          r["owner_name"], r["estimator_name"], r["created_at"][:10], (r.get("lost") or {}).get("reason", "")] for r in rows])


# ==================== One lead ====================

class LeadBody(Body):
    name: Name
    company_name: Short = ""
    phone: Phone
    alt_phone: Phone = ""
    email: Email = ""
    source: Short
    project_type: ProjectType = ""
    address: Short = ""
    city: Short = ""
    state: Short = ""
    location: Short = ""
    area_sqft: Optional[Size] = None
    budget_min: Optional[Amount] = None
    budget_max: Optional[Amount] = None
    expected_start: Day = ""
    notes: Text = ""
    # The company's own fields, by field id. See lead_fields.py.
    custom_fields: Annotated[Dict[Key, Union[float, str, None]], Field(max_length=40)] = {}


class NewLead(LeadBody):
    owner_id: Optional[Key] = None
    allow_duplicate: bool = False
    track: Literal["", "presale", "sale"] = ""  # empty: Pre-sale, or Sale for a person who works only there


async def check_lead(ctx: Ctx, body: LeadBody, old: Optional[dict] = None) -> dict:
    """Checks the form and gives the fields as they are saved."""
    new = old is None
    old = old or {}
    old_source = old.get("source", "")
    if not body.phone:
        raise HTTPException(status_code=400, detail="Enter the customer's phone number")
    if body.budget_min is not None and body.budget_max is not None and body.budget_min > body.budget_max:
        raise HTTPException(status_code=400, detail="The lowest budget is above the highest")
    if body.source != old_source and body.source not in (await get_settings(ctx))["sources"]:
        raise HTTPException(status_code=400, detail="Choose a source from the list")
    data = body.model_dump(include=set(LeadBody.model_fields))
    data["custom_fields"] = clean_values(await get_fields(ctx), body.custom_fields, old.get("custom_fields") or {}, new=new)
    # The place shown in lists and searched: city and state, or what was typed as the place.
    data["location"] = ", ".join(x for x in (body.city, body.state) if x) or body.location
    return data


async def check_duplicate(ctx: Ctx, phone: str, lead_id: str = ""):
    other = await ctx.db.leads.find_one({"phone_key": phone_key(phone), "archived": False, "lead_id": {"$ne": lead_id}},
                                        {"_id": 0, "lead_id": 1, "number": 1, "name": 1})
    if not other:
        return
    # Say whose lead it is only to a person who may open that lead.
    mine = await ctx.db.leads.find_one({"$and": [{"lead_id": other["lead_id"]}, lead_scope(ctx)]}, {"_id": 1})
    text = (f"This phone number is already on {other['number']} ({other['name']})." if mine
            else "This phone number is already on a lead of another person in your team.")
    raise HTTPException(status_code=409, detail={"code": "duplicate", "message": text, "lead_id": other["lead_id"] if mine else None})


def lead_value(lead: dict) -> float:
    """What the deal is worth, by the best number we have."""
    for key in ("deal_value", "quoted_value", "estimated_value", "budget_max", "budget_min"):
        if lead.get(key):
            return lead[key]
    return 0


async def save_value(ctx: Ctx, lead: dict, **change):
    lead.update(change)
    await ctx.db.leads.update_one({"lead_id": lead["lead_id"]}, {"$set": {**change, "value": lead_value(lead)}})


@router.post("/leads")
async def add_lead(body: NewLead, ctx: Ctx = Depends(allow("leads.create"))):
    data = await check_lead(ctx, body)
    mine = my_tracks(ctx)
    track = body.track or (mine[0] if mine else "presale")
    if track not in mine:
        raise HTTPException(status_code=403, detail="Your role does not work on these leads")
    first = "new_lead" if track == "presale" else "new_appointment"
    owner = ctx.uid
    if body.owner_id and body.owner_id != ctx.uid:
        ctx.need("leads.assign")
        await check_person(ctx, body.owner_id, f"{track}.view")
        owner = body.owner_id
    if not body.allow_duplicate:
        await check_duplicate(ctx, body.phone)
    stamp = now_iso()
    lead = {
        "lead_id": new_id("lead"), "number": await next_number(ctx.db, "LD"),
        **data, "phone_key": phone_key(body.phone),
        "owner_id": owner, "estimator_id": None, "visit_user_ids": [], "track": track, "stage": first, "stage_at": stamp,
        "furthest": ORDER[first], "stage_history": [{"stage": first, "at": stamp, "by": ctx.user["name"]}], "qualification": None, "requirements": None,
        "score": None, "rating": None, "archived": False, "created_by": ctx.uid, "created_at": stamp, "last_activity_at": stamp,
    }
    lead["value"] = lead_value(lead)
    await ctx.db.leads.insert_one(dict(lead))
    await record(ctx, "lead.created", "lead", lead["lead_id"], lead["lead_id"], f"Added enquiry {lead['number']} from {lead['source']}")
    return {"lead_id": lead["lead_id"], "number": lead["number"]}


@router.get("/leads/{lead_id}")
async def read_lead(lead_id: str, ctx: Ctx = Depends(current)):
    lead = await load_lead(ctx, lead_id)
    await with_names(ctx, [lead])
    lead.pop("phone_key", None)
    lead["counts"] = {name: await ctx.db[name].count_documents({"lead_id": lead_id, **extra}) for name, extra in (
        ("visits", {}), ("estimates", {}), ("proposals", {}), ("quotations", {}), ("followups", {"status": "pending"}))}
    await with_next_followup(ctx, [lead])
    if lead.get("presale_owner_id"):
        lead["presale_owner_name"] = (await people(ctx)).get(lead["presale_owner_id"], "")
    return lead


@router.put("/leads/{lead_id}")
async def change_lead(lead_id: str, body: LeadBody, ctx: Ctx = Depends(allow("leads.edit"))):
    lead = await load_lead(ctx, lead_id, change=True)
    data = await check_lead(ctx, body, lead)
    if phone_key(body.phone) != lead["phone_key"]:
        await check_duplicate(ctx, body.phone, lead_id)
    missing = {"address": "", "city": "", "state": "", "custom_fields": {}}  # not on leads added before these fields
    changed = [k for k, v in data.items() if v != lead.get(k, missing.get(k))]
    if changed:
        lead.update(data)
        await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {**data, "phone_key": phone_key(body.phone), "value": lead_value(lead)}})
        await record(ctx, "lead.changed", "lead", lead_id, lead_id, f"Changed {', '.join(k.replace('_', ' ') for k in changed)}", {"fields": changed})
    return {"saved": True}


class Assign(Body):
    owner_id: Optional[Key] = None
    estimator_id: Optional[Key] = None


@router.post("/leads/{lead_id}/assign")
async def assign(lead_id: str, body: Assign, ctx: Ctx = Depends(allow("leads.assign"))):
    """Only the fields that are sent are changed. An estimator can also be removed."""
    lead = await load_lead(ctx, lead_id, change=True)
    sent = body.model_dump(exclude_unset=True)
    change, words = {}, []
    # The owner must work on the lead's part: Pre-sale or Sale.
    for key, permission, label in (("owner_id", f"{track_of(lead)}.view", "Lead owner"), ("estimator_id", "boq.edit", "Estimation engineer")):
        if key not in sent or sent[key] == lead.get(key):
            continue
        if not sent[key]:
            if key == "owner_id":
                raise HTTPException(status_code=400, detail="A lead needs an owner")
            change[key] = None
            words.append(f"{label} removed")
            continue
        person = await check_person(ctx, sent[key], permission)
        change[key] = person["user_id"]
        words.append(f"{label}: {person['name']}")
    if change:
        await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": change})
        await record(ctx, "lead.assigned", "lead", lead_id, lead_id, "; ".join(words), change)
    return {"saved": True}


class Archive(Body):
    archived: bool


@router.post("/leads/{lead_id}/archive")
async def archive(lead_id: str, body: Archive, ctx: Ctx = Depends(allow("leads.archive"))):
    lead = await load_lead(ctx, lead_id)
    if lead["archived"] != body.archived:
        if not body.archived:
            await check_duplicate(ctx, lead["phone"], lead_id)
        await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {"archived": body.archived}})
        word = "archived" if body.archived else "restored"
        await record(ctx, f"lead.{word}", "lead", lead_id, lead_id, f"Lead {word}")
    return {"saved": True}


# ==================== Qualification and score ====================

class Qualification(Body):
    answers: Annotated[Dict[Key, Key], Field(max_length=20)]
    decision: Literal["qualified", "nurture", "disqualified"]
    notes: Text = ""


@router.post("/leads/{lead_id}/qualification")
async def qualify(lead_id: str, body: Qualification, ctx: Ctx = Depends(allow("leads.qualify"))):
    await load_lead(ctx, lead_id, change=True)
    scoring = (await get_settings(ctx))["scoring"]
    known = {c["key"]: {o["key"] for o in c["options"]} for c in scoring["criteria"]}
    answers = {k: v for k, v in body.answers.items() if v in known.get(k, ())}
    result = lead_score(scoring["criteria"], answers, scoring["hot"], scoring["warm"])
    if body.decision == "qualified" and result["missing"]:
        raise HTTPException(status_code=400, detail=f"Answer these first: {', '.join(result['missing'])}")
    qualification = {"answers": answers, "decision": body.decision, "notes": body.notes, "score": result["score"],
                     "by_name": ctx.user["name"], "at": now_iso()}
    await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {
        "qualification": qualification, "score": result["score"], "rating": result["rating"]}})
    word = {"qualified": "Qualified", "nurture": "Keep in touch", "disqualified": "Not a fit"}[body.decision]
    await record(ctx, "lead.qualified", "lead", lead_id, lead_id, f"{word}, score {result['score']} ({result['rating']})",
                 {"decision": body.decision, "score": result["score"]}, body.notes)
    return {"score": result["score"], "rating": result["rating"]}


# ==================== Requirements ====================

class Requirements(Body):
    built_up_area: Annotated[float, Field(gt=0, le=1e7)]
    plot_area: Optional[Size] = None
    plot_length: Optional[Size] = None
    plot_width: Optional[Size] = None
    floors: Annotated[int, Field(ge=1, le=100)] = 1
    bedrooms: Annotated[int, Field(ge=0, le=1000)] = 0
    bathrooms: Annotated[int, Field(ge=0, le=1000)] = 0
    kitchens: Annotated[int, Field(ge=0, le=500)] = 0
    parking: Annotated[int, Field(ge=0, le=1000)] = 0
    facing: Literal["", "north", "south", "east", "west", "north_east", "north_west", "south_east", "south_west"] = ""
    quality: Literal["basic", "standard", "premium", "luxury"] = "standard"
    compound_wall: bool = False
    vastu: bool = False
    drawings_ready: bool = False
    approval_status: Literal["", "not_started", "applied", "approved"] = ""
    target_start: Day = ""
    target_finish: Day = ""
    must_have: Annotated[List[Name], Field(max_length=30)] = []
    materials: Text = ""
    notes: Text = ""


@router.put("/leads/{lead_id}/requirements")
async def save_requirements(lead_id: str, body: Requirements, ctx: Ctx = Depends(allow("requirements.edit"))):
    lead = await load_lead(ctx, lead_id, change=True)
    if body.target_start and body.target_finish and body.target_finish < body.target_start:
        raise HTTPException(status_code=400, detail="The finish date is before the start date")
    data = {**body.model_dump(), "by_name": ctx.user["name"], "at": now_iso()}
    first = not lead.get("requirements")
    await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {"requirements": data, "area_sqft": body.built_up_area}})
    await record(ctx, "requirements.saved", "lead", lead_id, lead_id, "Recorded the requirements" if first else "Changed the requirements")
    return {"saved": True}


# ==================== Timeline ====================

@router.get("/leads/{lead_id}/timeline")
async def read_timeline(lead_id: str, page: int = Query(1, ge=1, le=10000), size: int = Query(30, ge=1, le=100), ctx: Ctx = Depends(current)):
    await load_lead(ctx, lead_id)
    return await page_of(ctx.db.activities, {"lead_id": lead_id}, [("at", -1)], page, size)


class Activity(Body):
    kind: Literal["note", "call", "whatsapp", "email", "meeting"]
    note: Annotated[str, Field(min_length=1, max_length=4000)]


ACTIVITY_NAMES = {"note": "Note", "call": "Call", "whatsapp": "WhatsApp", "email": "Email", "meeting": "Meeting"}


@router.post("/leads/{lead_id}/timeline")
async def add_activity(lead_id: str, body: Activity, ctx: Ctx = Depends(current)):
    await load_lead(ctx, lead_id)
    await timeline(ctx, lead_id, body.kind, ACTIVITY_NAMES[body.kind], body.note)
    return {"saved": True}
