"""
Projects: a signed customer's project, from the CRE's side. As in the ERP's CRE board, a CRE
opens the project with the client's details, the value and the payment schedule, and can take
the booking advance at once. Every project has its CRE and, when chosen, its planner.
"""
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from presale.fields import Amount, Body, Day, Email, Key, Milestone, Name, Phone, Short, Size, Text, check_schedule, search_filter
from cre.access import Ctx, allow, audit, check_person, current, load_project, people, project_scope, record
from cre.payments import ROUND, Entries, check_entries, collect, money, money_of, shown, stages_from
from cre.settings import get_settings
from cre.store import new_id, next_number, now_iso
from cre.workspace import design_of, mode_names, precon_stages

router = APIRouter()

STATUSES = {"active": "Active", "completed": "Completed", "cancelled": "Cancelled"}
LIST = {"_id": 0, "fe.items": 0, "fe.history": 0, "fe.reviews": 0, "fe.feedback": 0}


def empty_fe() -> dict:
    return {"status": "draft", "revision": 0, "number": None, "items": [], "gst_pct": 0, "notes": "", "sent_count": 0,
            "totals": {"scope": 0, "additions": 0, "deductions": 0, "subtotal": 0, "gst": 0, "grand": 0},
            "reviews": [], "history": [], "feedback": []}


class ProjectIn(Body):
    name: Name
    client_name: Name
    client_phone: Phone = ""
    client_email: Email = ""
    location: Short = ""
    sqft: Size = 0
    building_type: Short = ""
    package: Short = ""
    total_value: Amount = 0
    start_date: Day = ""
    handover_date: Day = ""
    notes: Text = ""


class NewProject(ProjectIn):
    cre_id: Key = ""
    planner_id: Key = ""
    schedule: Optional[Annotated[List[Milestone], Field(min_length=1, max_length=20)]] = None
    advance: Optional[Entries] = None  # the booking advance, taken against the first stage
    advance_remarks: Text = ""


def _check(ctx: Ctx, body: ProjectIn):
    if body.building_type and body.building_type not in design_of(ctx)["building_types"]:
        raise HTTPException(status_code=400, detail=f"{body.building_type} is not one of your building types")
    if body.start_date and body.handover_date and body.handover_date < body.start_date:
        raise HTTPException(status_code=400, detail="The handover date is before the start date")


async def _decorate(ctx: Ctx, rows: list) -> list:
    names = await people(ctx)
    sums = await money_of(ctx, [r["project_id"] for r in rows])
    zero = {"billed": 0, "received": 0, "balance": 0, "waiting": 0}
    return [{**r, "cre_name": names.get(r.get("cre_id"), ""), "planner_name": names.get(r.get("planner_id"), ""),
             "money": sums.get(r["project_id"], zero)} for r in rows]


@router.get("/projects")
async def list_projects(status: Literal["active", "completed", "cancelled", "archived", "all"] = "active",
                        search: Annotated[str, Query(max_length=80)] = "", mine: bool = False,
                        page: int = Query(1, ge=1, le=100000), size: int = Query(25, ge=1, le=100),
                        ctx: Ctx = Depends(allow("payments.view", "estimates.view", "projects.create", "precon.update"))):
    base = [project_scope(ctx), search_filter(search, ["name", "client_name", "client_phone", "code", "location"])]
    if mine:
        base.append({"$or": [{"cre_id": ctx.uid}, {"planner_id": ctx.uid}]})
    base = {"$and": [q for q in base if q]} if any(base) else {}
    by_status = {"active": {"archived": False, "status": "active"}, "completed": {"archived": False, "status": "completed"},
                 "cancelled": {"archived": False, "status": "cancelled"}, "archived": {"archived": True}, "all": {}}
    query = lambda key: {"$and": [base, by_status[key]]} if base and by_status[key] else base or by_status[key]  # noqa: E731
    counts = {k: await ctx.db.projects.count_documents(query(k)) for k in by_status}
    rows = await ctx.db.projects.find(query(status), LIST).sort("created_at", -1).skip((page - 1) * size).limit(size).to_list(size)
    return {"rows": await _decorate(ctx, rows), "total": counts[status], "page": page, "size": size, "counts": counts}


@router.post("/projects")
async def add_project(body: NewProject, ctx: Ctx = Depends(allow("projects.create"))):
    _check(ctx, body)
    cre = await check_person(ctx, body.cre_id) if body.cre_id else ctx.user
    planner = await check_person(ctx, body.planner_id) if body.planner_id else None
    schedule = [m.model_dump() for m in body.schedule] if body.schedule else (await get_settings(ctx))["payment_schedule"]
    check_schedule(schedule)
    project_id = new_id("prj")
    stages = stages_from(project_id, body.total_value, schedule)
    if body.advance:
        if not ctx.can("payments.collect"):
            raise HTTPException(status_code=403, detail="Your role cannot collect payments, so leave the advance out")
        total = check_entries(ctx, body.advance)
        if total > stages[0]["amount"] + ROUND:
            raise HTTPException(status_code=400, detail=f"The advance of ₹{total:,.0f} is more than the first stage, "
                                                        f"{stages[0]['name']} (₹{stages[0]['amount']:,.0f}). Check the value or the schedule.")
    project = {
        "project_id": project_id, "code": await next_number(ctx.db, "PRJ"),
        **body.model_dump(exclude={"cre_id", "planner_id", "schedule", "advance", "advance_remarks"}),
        "cre_id": cre["user_id"], "planner_id": planner["user_id"] if planner else "", "status": "active", "archived": False,
        "fe": empty_fe(), "pre_construction": {}, "created_at": now_iso(), "created_by": ctx.uid, "created_by_name": ctx.name,
        "last_activity_at": now_iso(),
    }
    await ctx.db.projects.insert_one(dict(project))
    await ctx.db.stages.insert_many([dict(s) for s in stages])
    await record(ctx, "project.added", "project", project["project_id"], project["project_id"],
                 f"Opened project {project['code']} for {project['client_name']}", {"value": body.total_value})
    if body.advance:
        await collect(ctx, stages[0], project, body.advance, body.advance_remarks or "Booking advance", planned=True)
    return {"project_id": project["project_id"], "code": project["code"]}


@router.get("/projects/{project_id}")
async def read_project(project_id: Key, ctx: Ctx = Depends(current)):
    project = await load_project(ctx, project_id)
    db, names = ctx.db, await people(ctx)
    stages = [shown(s) async for s in db.stages.find({"project_id": project_id}, {"_id": 0}).sort("order", 1)]
    receipts = await db.receipts.find({"project_id": project_id}, {"_id": 0}).sort("at", -1).to_list(500)
    cheques = await db.cheques.find({"project_id": project_id}, {"_id": 0, "history": 0}).sort("cheque_date", -1).to_list(500)
    additions = await db.additions.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1).to_list(200)
    transfers = await db.transfers.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1).to_list(200)
    activity = await db.activities.find({"project_id": project_id}, {"_id": 0}).sort("at", -1).to_list(100)
    billed = money(sum(s["amount"] for s in stages))
    received = money(sum(s["received"] for s in stages))
    approved = money(sum(r["amount"] for r in receipts if r["status"] == "approved"))
    pc = project.get("pre_construction") or {}
    return {
        **{k: v for k, v in project.items() if k != "fe"},
        "fe": {k: project["fe"].get(k) for k in ("status", "revision", "number", "totals", "sent_to_cre_at", "approved_at")},
        "cre_name": names.get(project.get("cre_id"), ""), "planner_name": names.get(project.get("planner_id"), ""),
        "stages": stages, "receipts": receipts, "cheques": cheques, "additions": additions, "transfers": transfers,
        "activity": activity, "modes": mode_names(ctx),
        "precon": [{**s, **(pc.get(s["key"]) or {"status": "pending"})} for s in precon_stages(ctx)],
        "money": {"value": project.get("total_value", 0), "billed": billed, "received": received, "approved": approved,
                  "waiting": money(received - approved), "balance": money(max(0, billed - received))},
    }


class ProjectChange(ProjectIn):
    pass


@router.put("/projects/{project_id}")
async def change_project(project_id: Key, body: ProjectChange, ctx: Ctx = Depends(allow("projects.edit"))):
    from cre.payments import reprice
    project = await load_project(ctx, project_id, change=True)
    _check(ctx, body)
    data = body.model_dump()
    if data["total_value"] != project.get("total_value") and project["fe"]["status"] == "approved":
        raise HTTPException(status_code=409, detail="The value is set by the approved final estimate. Ask for a revision to change it.")
    change = {k: v for k, v in data.items() if v != project.get(k)}
    if not change:
        return {"saved": True}
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {**change, "updated_at": now_iso()}})
    if "total_value" in change:
        await reprice(ctx, project_id, change["total_value"])
    await record(ctx, "project.changed", "project", project_id, project_id,
                 "Changed " + ", ".join(k.replace("_", " ") for k in change), {"fields": sorted(change)})
    return {"saved": True}


class AssignBody(Body):
    cre_id: Key
    planner_id: Key = ""


@router.post("/projects/{project_id}/assign")
async def assign(project_id: Key, body: AssignBody, ctx: Ctx = Depends(allow("projects.assign"))):
    project = await load_project(ctx, project_id, change=True)
    cre = await check_person(ctx, body.cre_id)
    planner = await check_person(ctx, body.planner_id) if body.planner_id else None
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {
        "cre_id": cre["user_id"], "planner_id": planner["user_id"] if planner else "", "updated_at": now_iso()}})
    words = f"CRE: {cre['name']}" + (f", planner: {planner['name']}" if planner else "")
    await record(ctx, "project.assigned", "project", project_id, project["project_id"], f"Team changed. {words}")
    return {"saved": True}


class StatusBody(Body):
    status: Literal["active", "completed", "cancelled"]
    note: Text = ""


@router.post("/projects/{project_id}/status")
async def set_status(project_id: Key, body: StatusBody, ctx: Ctx = Depends(allow("projects.edit"))):
    project = await load_project(ctx, project_id)
    if project.get("archived"):
        raise HTTPException(status_code=409, detail="This project is archived. Restore it first.")
    if body.status == project["status"]:
        return {"saved": True}
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {"status": body.status, "updated_at": now_iso()}})
    await record(ctx, "project.status", "project", project_id, project_id, f"Project is now {STATUSES[body.status]}", note=body.note)
    return {"saved": True}


class ArchiveBody(Body):
    archived: bool


@router.post("/projects/{project_id}/archive")
async def archive(project_id: Key, body: ArchiveBody, ctx: Ctx = Depends(allow("projects.archive"))):
    project = await load_project(ctx, project_id)
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {"archived": body.archived, "updated_at": now_iso()}})
    await audit(ctx, "project.archived" if body.archived else "project.restored", "project", project_id,
                f"{'Archived' if body.archived else 'Restored'} {project['code']} {project['name']}")
    return {"saved": True}
