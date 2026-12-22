"""
Pre-Construction, as in the ERP (routes/pre_construction.py): the tasks before the work starts
(Bhoomi Pooja, Soil Test, Structural Approval, Hut, Borewell, Agreement, EB Connection, and the
company's own from Creation). Each task of each active project moves on its own:

    pending → scheduled (with a date) → completed
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import StringConstraints

from presale.fields import Body, Day, Key
from cre.access import Ctx, allow, load_project, project_scope, record
from cre.store import now_iso
from cre.workspace import precon_stages

router = APIRouter()

STATUS = ("pending", "scheduled", "completed")
WORDS = {"pending": "not started", "scheduled": "scheduled", "completed": "completed"}


def task(pc: dict, key: str) -> dict:
    st = pc.get(key) or {}
    return {"status": st.get("status", "pending"), "scheduled_on": st.get("scheduled_on") or "",
            "completed_at": st.get("completed_at"), "updated_at": st.get("updated_at"), "updated_by_name": st.get("updated_by_name")}


@router.get("/precon")
async def overview(stage: Annotated[str, Query(max_length=30)] = "", status: Annotated[str, Query(max_length=12)] = "",
                   ctx: Ctx = Depends(allow("payments.view", "estimates.view", "precon.update", "projects.create"))):
    stages = precon_stages(ctx)
    keys = {s["key"] for s in stages}
    if stage and stage not in keys:
        raise HTTPException(status_code=400, detail="There is no such task")
    projects = await ctx.db.projects.find(
        {"$and": [project_scope(ctx), {"archived": False, "status": "active"}]},
        {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1, "client_phone": 1, "location": 1,
         "pre_construction": 1, "created_at": 1}).sort("created_at", -1).to_list(3000)
    counts = {s["key"]: {k: 0 for k in STATUS} for s in stages}
    rows = []
    for p in projects:
        pc = p.get("pre_construction") or {}
        for s in stages:
            counts[s["key"]][task(pc, s["key"])["status"]] += 1
        if stage:
            t = task(pc, stage)
            if not status or t["status"] == status:
                rows.append({**{k: v for k, v in p.items() if k != "pre_construction"}, "stage": stage, **t})
        done = sum(1 for s in stages if task(pc, s["key"])["status"] == "completed")
        p["progress"] = {"done": done, "total": len(stages)}
    progress = [{"project_id": p["project_id"], "code": p.get("code"), "name": p["name"], "client_name": p["client_name"],
                 **p["progress"]} for p in projects]
    return {"stages": stages, "counts": counts, "total_projects": len(projects), "rows": rows if stage else None,
            "progress": progress if not stage else None}


class TaskBody(Body):
    status: Optional[str] = None
    scheduled_on: Day = ""
    clear_schedule: bool = False
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


@router.patch("/precon/{project_id}/{stage_key}")
async def update_task(project_id: Key, stage_key: Key, body: TaskBody, ctx: Ctx = Depends(allow("precon.update"))):
    names = {s["key"]: s["label"] for s in precon_stages(ctx)}
    if stage_key not in names:
        raise HTTPException(status_code=400, detail="There is no such task")
    if body.status and body.status not in STATUS:
        raise HTTPException(status_code=400, detail="Choose pending, scheduled or completed")
    project = await load_project(ctx, project_id, change=True)
    t = task(project.get("pre_construction") or {}, stage_key)
    if body.clear_schedule:
        t["scheduled_on"] = ""
        if t["status"] == "scheduled":
            t["status"] = "pending"
    elif body.scheduled_on:
        t["scheduled_on"] = body.scheduled_on
        if t["status"] == "pending":
            t["status"] = "scheduled"
    if body.status:
        if body.status == "scheduled" and not t["scheduled_on"]:
            raise HTTPException(status_code=400, detail="Choose the date it is scheduled for")
        t["status"] = body.status
    t["completed_at"] = (t["completed_at"] or now_iso()) if t["status"] == "completed" else None
    t |= {"updated_at": now_iso(), "updated_by": ctx.uid, "updated_by_name": ctx.name}
    await ctx.db.projects.update_one({"project_id": project_id}, {"$set": {f"pre_construction.{stage_key}": t}})
    when = f" for {t['scheduled_on']}" if t["status"] == "scheduled" else ""
    await record(ctx, "precon.changed", "project", project_id, project_id,
                 f"Pre-construction: {names[stage_key]} {WORDS[t['status']]}{when}", note=body.note)
    return {"stage": stage_key, **t}
