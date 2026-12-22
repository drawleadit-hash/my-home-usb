"""
Additional Costs: work outside the agreed scope, as in the ERP's Additional Costs queue.

    pending_client   added (by Planning or CRE); the client is asked
    client_approved  the client agreed: CRE approves it ("Need CRE Action")
    approved         it becomes a payment stage of the project, collected like any other
    declined         the client said no
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from presale.fields import Body, Day, Key, Line, Text
from cre.access import Ctx, allow, load_child, load_project, record, under_my_projects
from cre.payments import inr, money, new_stage
from cre.store import new_id, next_number, now_iso

router = APIRouter()

VIEWS = {"pending_client": ["pending_client"], "client_approved": ["client_approved"], "approved": ["approved"],
         "declined": ["declined"], "all": ["pending_client", "client_approved", "approved", "declined"]}


@router.get("/additions")
async def additions(view: Literal["pending_client", "client_approved", "approved", "declined", "all"] = "pending_client",
                    search: Annotated[str, Query(max_length=80)] = "", ctx: Ctx = Depends(allow("payments.view", "additions.edit"))):
    rows = await ctx.db.additions.find(await under_my_projects(ctx), {"_id": 0}).sort("created_at", -1).to_list(5000)
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"project_id": {"$in": list({r["project_id"] for r in rows})}}, {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1})}
    text = search.strip().lower()
    rows = [{**r, "project": projects.get(r["project_id"], {})} for r in rows]
    if text:
        rows = [r for r in rows if text in f"{r['title']} {r['project'].get('name', '')} {r['project'].get('client_name', '')}".lower()]
    counts = {k: sum(1 for r in rows if r["status"] in v) for k, v in VIEWS.items()}
    chosen = [r for r in rows if r["status"] in VIEWS[view]]
    if chosen:
        stages = {s["addition_id"]: s async for s in ctx.db.stages.find(
            {"addition_id": {"$in": [r["addition_id"] for r in chosen]}}, {"_id": 0, "addition_id": 1, "received": 1})}
        chosen = [{**r, "received": money(stages.get(r["addition_id"], {}).get("received", 0))} for r in chosen]
    return {"rows": chosen, "counts": counts, "total": money(sum(r["amount"] for r in chosen))}


class AdditionBody(Body):
    title: Line
    description: Text = ""
    amount: Annotated[float, Field(gt=0, le=1e11)]
    due_date: Day = ""


@router.post("/projects/{project_id}/additions")
async def add(project_id: Key, body: AdditionBody, ctx: Ctx = Depends(allow("additions.edit"))):
    await load_project(ctx, project_id, change=True)
    row = {"addition_id": new_id("add"), "number": await next_number(ctx.db, "AC"), "project_id": project_id,
           **body.model_dump(), "amount": money(body.amount), "status": "pending_client", "created_at": now_iso(),
           "created_by_name": ctx.name, "history": [{"status": "pending_client", "at": now_iso(), "by_name": ctx.name}]}
    await ctx.db.additions.insert_one(dict(row))
    await record(ctx, "addition.added", "addition", row["addition_id"], project_id,
                 f"Added additional cost {row['number']}: {body.title}, {inr(body.amount)}. Waiting for the client")
    row.pop("_id", None)
    return row


async def _step(ctx: Ctx, addition_id: str, before: str, after: str, note: str = "", extra: dict = None) -> tuple:
    row, project = await load_child(ctx, "additions", "addition_id", addition_id, change=True)
    done = await ctx.db.additions.update_one({"addition_id": addition_id, "status": before}, {
        "$set": {"status": after, "updated_at": now_iso(), **(extra or {})},
        "$push": {"history": {"status": after, "at": now_iso(), "by_name": ctx.name, "note": note}}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="This additional cost has moved on. Open it again to see where it is.")
    return row, project


class ClientBody(Body):
    approved: bool
    note: Text = ""


@router.post("/additions/{addition_id}/client")
async def client_answer(addition_id: Key, body: ClientBody, ctx: Ctx = Depends(allow("additions.edit"))):
    after = "client_approved" if body.approved else "declined"
    row, project = await _step(ctx, addition_id, "pending_client", after, body.note, {"client_answered_at": now_iso()})
    await record(ctx, f"addition.{after}", "addition", addition_id, project["project_id"],
                 f"Client {'agreed to' if body.approved else 'declined'} {row['number']}: {row['title']}", note=body.note)
    return {"status": after}


class ApproveBody(Body):
    note: Text = ""


@router.post("/additions/{addition_id}/approve")
async def approve(addition_id: Key, body: ApproveBody, ctx: Ctx = Depends(allow("additions.approve"))):
    """The client agreed and CRE approves: a payment stage for it is added to the project."""
    row, project = await _step(ctx, addition_id, "client_approved", "approved", body.note,
                               {"approved_at": now_iso(), "approved_by_name": ctx.name})
    order = await ctx.db.stages.count_documents({"project_id": project["project_id"]})
    stage = new_stage(project["project_id"], order, f"Additional: {row['title']}", row["amount"], None, row.get("due_date", ""),
                      kind="addition", addition_id=addition_id)
    await ctx.db.stages.insert_one(stage)
    await ctx.db.additions.update_one({"addition_id": addition_id}, {"$set": {"stage_id": stage["stage_id"]}})
    await record(ctx, "addition.approved", "addition", addition_id, project["project_id"],
                 f"Approved {row['number']}: {row['title']}. {inr(row['amount'])} added to the payment schedule", note=body.note)
    return {"status": "approved", "stage_id": stage["stage_id"]}


@router.delete("/additions/{addition_id}")
async def remove(addition_id: Key, ctx: Ctx = Depends(allow("additions.edit"))):
    row, project = await load_child(ctx, "additions", "addition_id", addition_id, change=True)
    done = await ctx.db.additions.delete_one({"addition_id": addition_id, "status": "pending_client"})
    if not done.deleted_count:
        raise HTTPException(status_code=409, detail="Only an additional cost still waiting for the client can be removed")
    await record(ctx, "addition.removed", "addition", addition_id, project["project_id"], f"Removed {row['number']}: {row['title']}")
    return {"removed": True}
