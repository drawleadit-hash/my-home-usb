"""Site visits: planning, the report, and photos."""
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from presale.access import Ctx, allow, check_person, current, load_child, load_lead, record, under_my_leads
from presale.fields import Body, Key, Moment, Name, Short, Size, Text, page_of
from presale.followups import add_lead_names
from presale.stages import advance
from presale.store import day_end, new_id, now_iso, today
from presale.uploads import drop_file, keep_file, photo_jpeg, read_file, read_limited

router = APIRouter()

MAX_PHOTOS = 20


class Visit(Body):
    scheduled_at: Moment
    assigned_to: Key
    address: Short = ""
    notes: Text = ""


async def _save_visitors(ctx: Ctx, lead_id: str):
    """People who visit a site can open its lead, until their visit is cancelled."""
    ids = await ctx.db.visits.distinct("assigned_to", {"lead_id": lead_id, "status": {"$ne": "cancelled"}})
    await ctx.db.leads.update_one({"lead_id": lead_id}, {"$set": {"visit_user_ids": ids}})


@router.post("/leads/{lead_id}/visits")
async def schedule(lead_id: str, body: Visit, ctx: Ctx = Depends(allow("visits.schedule"))):
    lead = await load_lead(ctx, lead_id, change=True)
    if (lead.get("qualification") or {}).get("decision") != "qualified":
        raise HTTPException(status_code=409, detail="Qualify this lead first.")
    person = await check_person(ctx, body.assigned_to, "visits.report")
    visit = {"visit_id": new_id("vis"), "lead_id": lead_id, **body.model_dump(), "address": body.address or lead.get("location") or "",
             "status": "scheduled", "report": None, "photos": [], "created_by": ctx.uid, "created_at": now_iso()}
    await ctx.db.visits.insert_one(dict(visit))
    await _save_visitors(ctx, lead_id)
    await record(ctx, "visit.scheduled", "visit", visit["visit_id"], lead_id, f"Planned a site visit by {person['name']}",
                 {"scheduled_at": body.scheduled_at}, body.notes)
    return {"visit_id": visit["visit_id"]}


@router.get("/visits")
async def list_visits(state: Literal["upcoming", "overdue", "today", "completed", "cancelled", "all"] = "all",
                      lead_id: str = Query("", max_length=60), person: str = Query("", max_length=60),
                      page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(current)):
    now, end = now_iso(), day_end(today())
    parts = [await under_my_leads(ctx), {
        "upcoming": {"status": "scheduled", "scheduled_at": {"$gte": now}}, "overdue": {"status": "scheduled", "scheduled_at": {"$lt": now}},
        "today": {"status": "scheduled", "scheduled_at": {"$lt": end}}, "completed": {"status": "completed"},
        "cancelled": {"status": "cancelled"}, "all": {}}[state]]
    if lead_id:
        parts.append({"lead_id": lead_id})
    if person:
        parts.append({"assigned_to": ctx.uid if person == "me" else person})
    query = {"$and": [p for p in parts if p] or [{}]}
    found = await page_of(ctx.db.visits, query, [("scheduled_at", 1 if state in ("upcoming", "overdue", "today") else -1)], page, size)
    await add_lead_names(ctx, found["rows"], "assigned_to")
    return found


@router.get("/visits/{visit_id}")
async def read_visit(visit_id: str, ctx: Ctx = Depends(current)):
    visit, _ = await load_child(ctx, "visits", "visit_id", visit_id)
    return (await add_lead_names(ctx, [visit], "assigned_to"))[0]


async def _open_visit(ctx: Ctx, visit_id: str) -> tuple:
    visit, lead = await load_child(ctx, "visits", "visit_id", visit_id, change=True)
    if visit["status"] == "cancelled":
        raise HTTPException(status_code=409, detail="This visit is cancelled")
    return visit, lead


class VisitChange(Body):
    scheduled_at: Optional[Moment] = None
    assigned_to: Optional[Key] = None
    address: Optional[Short] = None
    notes: Optional[Text] = None


@router.patch("/visits/{visit_id}")
async def change_visit(visit_id: str, body: VisitChange, ctx: Ctx = Depends(allow("visits.schedule"))):
    visit, _ = await _open_visit(ctx, visit_id)
    if visit["status"] != "scheduled":
        raise HTTPException(status_code=409, detail="This visit is already finished")
    change = {k: v for k, v in body.model_dump().items() if v is not None and v != visit.get(k)}
    if "assigned_to" in change:
        await check_person(ctx, change["assigned_to"], "visits.report")
    if change:
        await ctx.db.visits.update_one({"visit_id": visit_id, "status": "scheduled"}, {"$set": change})
        await _save_visitors(ctx, visit["lead_id"])
        await record(ctx, "visit.changed", "visit", visit_id, visit["lead_id"],
                     "Moved the site visit to a new time" if "scheduled_at" in change else "Changed the site visit", change)
    return {"saved": True}


class Cancel(Body):
    reason: Annotated[str, Field(min_length=2, max_length=500)]


@router.post("/visits/{visit_id}/cancel")
async def cancel_visit(visit_id: str, body: Cancel, ctx: Ctx = Depends(allow("visits.schedule"))):
    visit, _ = await _open_visit(ctx, visit_id)
    result = await ctx.db.visits.update_one({"visit_id": visit_id, "status": "scheduled"},
                                            {"$set": {"status": "cancelled", "cancel_reason": body.reason}})
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="This visit is already finished")
    await _save_visitors(ctx, visit["lead_id"])
    await record(ctx, "visit.cancelled", "visit", visit_id, visit["lead_id"], "Cancelled the site visit", note=body.reason)
    return {"saved": True}


# ==================== Report ====================

Answer = Literal["", "yes", "no", "partly"]


class Report(Body):
    visited_at: Moment
    met_with: Short = ""
    plot_length: Optional[Size] = None
    plot_width: Optional[Size] = None
    road_width: Optional[Size] = None
    soil: Literal["", "red", "black_cotton", "sandy", "clay", "rocky", "filled", "not_sure"] = ""
    level: Literal["", "flat", "slope", "below_road", "above_road"] = ""
    truck_access: Answer = ""
    water: Answer = ""
    electricity: Answer = ""
    old_building: Answer = ""
    hazards: Annotated[List[Name], Field(max_length=20)] = []
    findings: Annotated[str, Field(min_length=5, max_length=6000)]
    advice: Text = ""


def _check_reporter(ctx: Ctx, visit: dict):
    """The visitor writes the report. Someone who sees all leads may also do it."""
    if visit["assigned_to"] != ctx.uid and not ctx.can("leads.view_all"):
        raise HTTPException(status_code=403, detail="Only the person who visits the site can write this report")


@router.put("/visits/{visit_id}/report")
async def save_report(visit_id: str, body: Report, ctx: Ctx = Depends(allow("visits.report"))):
    visit, lead = await _open_visit(ctx, visit_id)
    _check_reporter(ctx, visit)
    if body.visited_at > now_iso():
        raise HTTPException(status_code=400, detail="The visit time cannot be in the future")
    first = visit["status"] != "completed"
    report = {**body.model_dump(), "by_name": ctx.user["name"], "at": now_iso()}
    await ctx.db.visits.update_one({"visit_id": visit_id}, {"$set": {"report": report, "status": "completed"}})
    if lead.get("requirements"):
        await advance(ctx, lead, "site_visit")
    await record(ctx, "visit.reported", "visit", visit_id, visit["lead_id"],
                 "Finished the site visit report" if first else "Changed the site visit report")
    return {"saved": True}


@router.post("/visits/{visit_id}/photos")
async def add_photo(visit_id: str, file: UploadFile = File(...), caption: str = Query("", max_length=200),
                    ctx: Ctx = Depends(allow("visits.report"))):
    visit, _ = await _open_visit(ctx, visit_id)
    _check_reporter(ctx, visit)
    photo = await run_in_threadpool(photo_jpeg, await read_limited(file, 15))
    file_id = await keep_file(ctx.db, photo, f"{visit_id}.jpg", "visit_photo", visit["lead_id"])
    entry = {"file_id": file_id, "caption": caption.strip(), "by_name": ctx.user["name"], "at": now_iso()}
    # The check and the save are one step, so many uploads at once cannot pass the limit.
    result = await ctx.db.visits.update_one({"visit_id": visit_id, f"photos.{MAX_PHOTOS - 1}": {"$exists": False}}, {"$push": {"photos": entry}})
    if not result.modified_count:
        await drop_file(ctx.db, file_id)
        raise HTTPException(status_code=409, detail=f"A visit can have {MAX_PHOTOS} photos")
    return entry


@router.delete("/visits/{visit_id}/photos/{file_id}")
async def remove_photo(visit_id: str, file_id: str, ctx: Ctx = Depends(allow("visits.report"))):
    visit, _ = await _open_visit(ctx, visit_id)
    _check_reporter(ctx, visit)
    if not any(p["file_id"] == file_id for p in visit["photos"]):
        raise HTTPException(status_code=404, detail="Photo not found")
    await ctx.db.visits.update_one({"visit_id": visit_id}, {"$pull": {"photos": {"file_id": file_id}}})
    await drop_file(ctx.db, file_id)
    await record(ctx, "visit.photo_removed", "visit", visit_id, visit["lead_id"], "Removed a site photo")
    return {"saved": True}


@router.get("/files/{file_id}")
async def show_file(file_id: str, ctx: Ctx = Depends(current)):
    """A photo, for people who may open its lead."""
    raw, info = await read_file(ctx.db, file_id)
    await load_lead(ctx, info.get("lead_id", ""))
    return Response(raw, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
