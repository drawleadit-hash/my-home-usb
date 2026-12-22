"""
DT Requests (direct transfers), as in the ERP's DT board: the client pays a vendor directly
(for material or labour) and that payment counts as theirs.

    pending_cre_recv           raised with the vendor's bank details; CRE shares them with the client
    pending_accountant_review  CRE marks it paid by the client, with the amount and reference
    completed                  the accountant approves: it is a receipt of the project, taken
                               against the chosen stage when there is one
    The accountant can send it back to CRE with a reason.
"""
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StringConstraints

from presale.fields import Body, Day, Key, Line, Short, Text
from cre.access import Ctx, allow, load_child, load_project, record, under_my_projects
from cre.payments import ROUND, inr, money
from cre.store import new_id, next_number, now_iso, today

router = APIRouter()

VIEWS = {"to_receive": ["pending_cre_recv"], "in_review": ["pending_accountant_review"], "completed": ["completed"],
         "all": ["pending_cre_recv", "pending_accountant_review", "completed"]}


@router.get("/transfers")
async def transfers(view: Literal["to_receive", "in_review", "completed", "all"] = "to_receive",
                    search: Annotated[str, Query(max_length=80)] = "",
                    ctx: Ctx = Depends(allow("transfers.request", "transfers.receive", "transfers.approve"))):
    rows = await ctx.db.transfers.find(await under_my_projects(ctx), {"_id": 0}).sort("created_at", -1).to_list(5000)
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"project_id": {"$in": list({r["project_id"] for r in rows})}}, {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1})}
    rows = [{**r, "project": projects.get(r["project_id"], {})} for r in rows]
    text = search.strip().lower()
    if text:
        rows = [r for r in rows if text in f"{r['title']} {r['vendor_name']} {r['project'].get('name', '')} {r['number']}".lower()]
    counts = {k: sum(1 for r in rows if r["status"] in v) for k, v in VIEWS.items()}
    chosen = [r for r in rows if r["status"] in VIEWS[view]]
    return {"rows": chosen, "counts": counts, "total": money(sum(r["amount"] for r in chosen))}


Small = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]


class Bank(Body):
    bank_name: Small = ""
    branch: Small = ""
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z -]{0,30}$")] = ""
    ifsc: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([A-Za-z]{4}0[A-Za-z0-9]{6})?$")] = ""
    upi_id: Small = ""


class TransferBody(Body):
    title: Line
    vendor_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    amount: Annotated[float, Field(gt=0, le=1e11)]
    bank: Bank = Bank()
    stage_id: Key = ""
    note: Text = ""


@router.post("/projects/{project_id}/transfers")
async def raise_request(project_id: Key, body: TransferBody, ctx: Ctx = Depends(allow("transfers.request"))):
    project = await load_project(ctx, project_id, change=True)
    if body.stage_id and not await ctx.db.stages.find_one({"stage_id": body.stage_id, "project_id": project_id}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Choose a payment stage of this project")
    if not (body.bank.account_number or body.bank.upi_id):
        raise HTTPException(status_code=400, detail="Give the vendor's account number or UPI id")
    row = {"dt_id": new_id("dt"), "number": await next_number(ctx.db, "DT"), "project_id": project_id,
           **body.model_dump(), "amount": money(body.amount), "bank": {**body.bank.model_dump(), "ifsc": body.bank.ifsc.upper()},
           "status": "pending_cre_recv", "created_at": now_iso(), "created_by_name": ctx.name,
           "history": [{"status": "pending_cre_recv", "at": now_iso(), "by_name": ctx.name, "note": body.note}]}
    await ctx.db.transfers.insert_one(dict(row))
    await record(ctx, "transfer.raised", "transfer", row["dt_id"], project_id,
                 f"Raised {row['number']}: the client pays {body.vendor_name} {inr(body.amount)} directly ({body.title})")
    row.pop("_id", None)
    return row


async def _step(ctx: Ctx, dt_id: str, before: str, after: str, change: dict, note: str = "") -> tuple:
    row, project = await load_child(ctx, "transfers", "dt_id", dt_id, change=True)
    done = await ctx.db.transfers.update_one({"dt_id": dt_id, "status": before}, {
        "$set": {"status": after, "updated_at": now_iso(), **change},
        "$push": {"history": {"status": after, "at": now_iso(), "by_name": ctx.name, "note": note}}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="This request has moved on. Open it again to see where it is.")
    return row, project


class ReceiveBody(Body):
    amount: Annotated[float, Field(gt=0, le=1e11)]
    reference: Short = ""
    paid_on: Day = ""
    note: Text = ""


@router.post("/transfers/{dt_id}/receive")
async def receive(dt_id: Key, body: ReceiveBody, ctx: Ctx = Depends(allow("transfers.receive"))):
    """The client says they paid the vendor: CRE records it, and the accountant checks it."""
    if body.paid_on and body.paid_on > today():
        raise HTTPException(status_code=400, detail="The payment date cannot be in the future")
    row, project = await _step(ctx, dt_id, "pending_cre_recv", "pending_accountant_review", {
        "received": {"amount": money(body.amount), "reference": body.reference, "paid_on": body.paid_on or today(),
                     "by_name": ctx.name, "at": now_iso()}, "returned": None}, body.note)
    await record(ctx, "transfer.received", "transfer", dt_id, project["project_id"],
                 f"{row['number']}: client paid {row['vendor_name']} {inr(body.amount)}. Waiting for the accountant", note=body.note)
    return {"status": "pending_accountant_review"}


class DecisionBody(Body):
    approve: bool
    reason: Optional[Line] = None


@router.post("/transfers/{dt_id}/decision")
async def decide(dt_id: Key, body: DecisionBody, ctx: Ctx = Depends(allow("transfers.approve"))):
    row, project = await load_child(ctx, "transfers", "dt_id", dt_id, change=True)
    if row["status"] != "pending_accountant_review":
        raise HTTPException(status_code=409, detail="This request is not waiting for the accountant")
    if not body.approve:
        if not body.reason:
            raise HTTPException(status_code=400, detail="Write why it goes back to CRE")
        await _step(ctx, dt_id, "pending_accountant_review", "pending_cre_recv",
                    {"returned": {"reason": body.reason, "at": now_iso(), "by_name": ctx.name}}, body.reason)
        await record(ctx, "transfer.returned", "transfer", dt_id, project["project_id"], f"{row['number']} sent back to CRE", note=body.reason)
        return {"status": "pending_cre_recv"}
    amount = row["received"]["amount"]
    stage = None
    if row.get("stage_id"):
        stage = await ctx.db.stages.find_one_and_update(
            {"stage_id": row["stage_id"], "received": {"$lte": money(await _amount_of(ctx, row["stage_id"]) - amount + ROUND)}},
            {"$inc": {"received": amount}, "$set": {"updated_at": now_iso()}})
        if not stage:
            raise HTTPException(status_code=409, detail=f"{inr(amount)} is more than the balance of the chosen stage. "
                                                        "Send it back so CRE can correct the amount.")
    await _step(ctx, dt_id, "pending_accountant_review", "completed", {"approved_at": now_iso(), "approved_by_name": ctx.name})
    receipt = {"receipt_id": new_id("rcp"), "number": await next_number(ctx.db, "RC"), "project_id": project["project_id"],
               "stage_id": row.get("stage_id") or None, "stage_name": stage["name"] if stage else "", "amount": amount,
               "mode": "direct_transfer", "reference": row["received"].get("reference", ""), "paid_on": row["received"]["paid_on"],
               "remarks": f"{row['number']}: paid to {row['vendor_name']} for {row['title']}", "status": "approved", "dt_id": dt_id,
               "collected_by_name": row["received"]["by_name"], "at": now_iso(), "decided_at": now_iso(), "decided_by_name": ctx.name}
    await ctx.db.receipts.insert_one(receipt)
    await ctx.db.transfers.update_one({"dt_id": dt_id}, {"$set": {"receipt_id": receipt["receipt_id"]}})
    await record(ctx, "transfer.approved", "transfer", dt_id, project["project_id"],
                 f"Approved {row['number']}: {inr(amount)} paid directly to {row['vendor_name']} counts as received")
    return {"status": "completed", "receipt_id": receipt["receipt_id"]}


async def _amount_of(ctx: Ctx, stage_id: str) -> float:
    stage = await ctx.db.stages.find_one({"stage_id": stage_id}, {"amount": 1})
    return stage["amount"] if stage else 0
