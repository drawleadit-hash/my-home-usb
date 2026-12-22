"""
Payment Schedule and Collections: the stages of each project, and the money taken against them.

A stage has an amount (a share of the project value, or a fixed amount), a due date, and what
was received. When the company asks for it in Creation, Planning first requests a stage, and CRE
can collect only requested stages, or refuse the request with a reason, as in the ERP.

CRE collects a stage in one or more parts (cash, cheque, bank transfer, UPI, card). Each part is a
receipt. When the accountant approves payments (Creation), a receipt waits for them; a stage is
Collected only when nothing is left and nothing waits. A rejected receipt, or a bounced cheque,
gives the money back to the stage's balance.

    stage.received   every receipt that is not rejected or bounced
    stage.pending    how many of them wait for the accountant
"""
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, StringConstraints
from pymongo import ReturnDocument

from presale.fields import Amount, Body, Day, Key, Line, Percent, Short, Text, page_of, search_filter
from cre.access import Ctx, allow, load_child, load_project, record, under_my_projects
from cre.store import new_id, next_number, now_iso, today
from cre.workspace import mode_names, modes_on, payment_rules

router = APIRouter()

ROUND = 1  # a rupee left over still counts as collected
VIEWS = ("pending", "partial", "collected", "all")


def money(value: float) -> float:
    return round(float(value or 0), 2)


def inr(value: float) -> str:
    return f"₹{value:,.0f}"


def stage_state(stage: dict) -> str:
    """pending, partial, approval (all received, the accountant has still to approve) or collected."""
    balance = money(stage["amount"] - stage.get("received", 0))
    if stage["amount"] > 0 and balance <= ROUND:
        return "approval" if stage.get("pending") else "collected"
    return "partial" if stage.get("received", 0) > 0 else "pending"


def in_view(stage: dict, view: str) -> bool:
    state = stage_state(stage)
    return {"pending": state != "collected", "partial": state == "partial", "collected": state == "collected"}.get(view, True)


def shown(stage: dict) -> dict:
    out = {k: v for k, v in stage.items() if k != "_id"}
    out["balance"] = money(max(0, stage["amount"] - stage.get("received", 0)))
    out["state"] = stage_state(stage)
    out["overdue"] = bool(stage.get("due_date") and stage["due_date"] < today() and out["state"] != "collected")
    return out


def new_stage(project_id: str, order: int, name: str, amount: float, percent: Optional[float] = None, due_date: str = "",
              kind: str = "schedule", **more) -> dict:
    return {"stage_id": new_id("stg"), "project_id": project_id, "order": order, "name": name, "percent": percent,
            "amount": money(amount), "due_date": due_date, "kind": kind, "received": 0.0, "pending": 0, "workflow": "open",
            "created_at": now_iso(), **more}


def stages_from(project_id: str, value: float, schedule: list, start: int = 0) -> list:
    return [new_stage(project_id, start + i, m["name"], value * m["percent"] / 100, m["percent"]) for i, m in enumerate(schedule)]


async def reprice(ctx: Ctx, project_id: str, value: float):
    """A new project value: every stage set as a share of it gets its new amount (never below what was received)."""
    async for st in ctx.db.stages.find({"project_id": project_id, "kind": "schedule", "percent": {"$ne": None}}):
        amount = max(money(value * st["percent"] / 100), money(st.get("received", 0)))
        if amount != st["amount"]:
            await ctx.db.stages.update_one({"stage_id": st["stage_id"]}, {"$set": {"amount": amount, "updated_at": now_iso()}})


async def money_of(ctx: Ctx, project_ids: list) -> dict:
    """project_id -> {billed, received, balance, waiting} from its stages."""
    out = {}
    async for row in ctx.db.stages.aggregate([
            {"$match": {"project_id": {"$in": project_ids}}},
            {"$group": {"_id": "$project_id", "billed": {"$sum": "$amount"}, "received": {"$sum": "$received"},
                        "waiting": {"$sum": "$pending"}}}]):
        out[row["_id"]] = {"billed": money(row["billed"]), "received": money(row["received"]),
                           "balance": money(max(0, row["billed"] - row["received"])), "waiting": row["waiting"]}
    return out


# ==================== Taking money ====================

class Cheque(Body):
    number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
    bank: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    branch: Short = ""
    date: Day


class Entry(Body):
    amount: Annotated[float, Field(gt=0, le=1e11)]
    mode: Literal["cash", "cheque", "bank_transfer", "upi", "card"]
    reference: Short = ""
    paid_on: Day = ""
    cheque: Optional[Cheque] = None


Entries = Annotated[List[Entry], Field(min_length=1, max_length=10)]


def check_entries(ctx: Ctx, entries: list) -> float:
    names, on = mode_names(ctx), modes_on(ctx)
    for e in entries:
        if e.mode not in on:
            raise HTTPException(status_code=400, detail=f"{names.get(e.mode, e.mode)} is not used by this company")
        if e.mode == "cheque" and (not e.cheque or not e.cheque.date):
            raise HTTPException(status_code=400, detail="A cheque needs its number, bank and date")
        if e.paid_on and e.paid_on > today():
            raise HTTPException(status_code=400, detail="The payment date cannot be in the future")
    return money(sum(e.amount for e in entries))


async def collect(ctx: Ctx, stage: dict, project: dict, entries: list, remarks: str = "", planned: bool = False) -> dict:
    """Takes the entries against the stage. `planned`: the advance taken when the project is made,
    which needs no request."""
    total = check_entries(ctx, entries)
    rules = payment_rules(ctx)
    if rules["require_request"] and not planned and stage["kind"] == "schedule" and stage.get("workflow") != "requested":
        raise HTTPException(status_code=409, detail="This payment has not been requested yet. Planning requests it first.")
    approve = not rules["accountant_approval"]
    saved = await ctx.db.stages.find_one_and_update(
        {"stage_id": stage["stage_id"], "received": {"$lte": money(stage["amount"] - total + ROUND)}},
        {"$inc": {"received": total, "pending": 0 if approve else len(entries)},
         "$set": {"updated_at": now_iso(), "last_collected_at": now_iso()}},
        return_document=ReturnDocument.AFTER)
    if not saved:
        fresh = await ctx.db.stages.find_one({"stage_id": stage["stage_id"]})
        left = money(fresh["amount"] - fresh.get("received", 0)) if fresh else 0
        raise HTTPException(status_code=409, detail=f"{inr(total)} is more than the balance of {stage['name']} ({inr(max(left, 0))}).")
    names = mode_names(ctx)
    receipts = []
    for e in entries:
        receipt = {"receipt_id": new_id("rcp"), "number": await next_number(ctx.db, "RC"), "project_id": project["project_id"],
                   "stage_id": stage["stage_id"], "stage_name": stage["name"], "amount": money(e.amount), "mode": e.mode,
                   "reference": e.reference, "paid_on": e.paid_on or today(), "remarks": remarks,
                   "status": "approved" if approve else "pending", "collected_by": ctx.uid, "collected_by_name": ctx.name,
                   "at": now_iso()}
        if approve:
            receipt |= {"decided_at": now_iso(), "decided_by_name": "Approved on collection"}
        if e.mode == "cheque":
            cheque = {"cheque_id": new_id("chq"), "receipt_id": receipt["receipt_id"], "project_id": project["project_id"],
                      "stage_id": stage["stage_id"], "number": e.cheque.number, "bank": e.cheque.bank, "branch": e.cheque.branch,
                      "amount": money(e.amount), "cheque_date": e.cheque.date, "party_name": project["client_name"],
                      "status": "issued", "created_at": now_iso(), "created_by_name": ctx.name,
                      "history": [{"status": "issued", "at": now_iso(), "by_name": ctx.name}]}
            await ctx.db.cheques.insert_one(cheque)
            receipt["cheque_id"] = cheque["cheque_id"]
        await ctx.db.receipts.insert_one(dict(receipt))
        receipts.append(receipt)
    ways = ", ".join(sorted({names.get(e.mode, e.mode) for e in entries}))
    await record(ctx, "payment.collected", "stage", stage["stage_id"], project["project_id"],
                 f"Collected {inr(total)} for {stage['name']} ({ways})" + ("" if approve else ", waiting for the accountant"),
                 {"amount": total, "receipts": [r["number"] for r in receipts]}, remarks)
    return {"stage": shown(saved), "receipts": receipts}


async def undo_receipt(ctx: Ctx, receipt_id: str, status: str, reason: str) -> Optional[dict]:
    """The money of a receipt goes back to the balance of its stage: rejected, or its cheque bounced."""
    old = await ctx.db.receipts.find_one_and_update(
        {"receipt_id": receipt_id, "status": {"$in": ["pending", "approved"]}},
        {"$set": {"status": status, "reason": reason, "decided_at": now_iso(), "decided_by_name": ctx.name}})
    if not old:
        return None
    if old.get("stage_id"):
        await ctx.db.stages.update_one({"stage_id": old["stage_id"]},
                                       {"$inc": {"received": -old["amount"], "pending": -1 if old["status"] == "pending" else 0},
                                        "$set": {"updated_at": now_iso()}})
    return old


async def approve_receipt(ctx: Ctx, receipt_id: str) -> Optional[dict]:
    old = await ctx.db.receipts.find_one_and_update(
        {"receipt_id": receipt_id, "status": "pending"},
        {"$set": {"status": "approved", "decided_at": now_iso(), "decided_by_name": ctx.name}})
    if old and old.get("stage_id"):
        await ctx.db.stages.update_one({"stage_id": old["stage_id"]}, {"$inc": {"pending": -1}})
    return old


# ==================== Payment Schedule ====================

@router.get("/payments")
async def payment_schedule(view: Literal["pending", "partial", "collected", "all"] = "pending",
                           month: Annotated[str, Query(pattern=r"^(\d{4}-\d{2})?$")] = "",
                           search: Annotated[str, Query(max_length=80)] = "", project_id: Annotated[str, Query(max_length=60)] = "",
                           ctx: Ctx = Depends(allow("payments.view"))):
    """The stages of the projects this person sees. `month`: due in that month (YYYY-MM); none: every month."""
    scope = await under_my_projects(ctx)
    query = dict(scope)
    if project_id:
        query = {"$and": [scope, {"project_id": project_id}]} if scope else {"project_id": project_id}
    if month:
        query["due_date"] = {"$regex": f"^{month}"}
    rules = payment_rules(ctx)
    if rules["require_request"] and not ctx.can("payments.request"):
        # CRE sees what was requested, what is under way, and approved extra work.
        query["$or"] = [{"workflow": {"$in": ["requested", "rejected"]}}, {"received": {"$gt": 0}}, {"kind": "addition"}]
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"project_id": {"$in": await ctx.db.stages.distinct("project_id", query)}},
        {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1, "client_phone": 1, "cre_id": 1})}
    text = search.strip().lower()[:80]
    rows = []
    async for st in ctx.db.stages.find(query, {"_id": 0}).sort([("due_date", 1), ("order", 1)]):
        p = projects.get(st["project_id"])
        if not p:
            continue
        if text and text not in f"{p['name']} {p['client_name']} {p.get('code', '')} {st['name']}".lower():
            continue
        rows.append({**shown(st), "project": p})
    # Stages without a due date come last.
    rows.sort(key=lambda r: (not r["due_date"], r["due_date"] or "", r["project"]["name"], r["order"]))
    counts = {v: sum(1 for r in rows if in_view(r, v)) for v in VIEWS}
    chosen = [r for r in rows if in_view(r, view)]
    return {"rows": chosen, "counts": counts, "rules": rules,
            "totals": {"amount": money(sum(r["amount"] for r in chosen)), "received": money(sum(r["received"] for r in chosen)),
                       "balance": money(sum(r["balance"] for r in chosen))}}


class StageIn(Body):
    stage_id: Key = ""
    name: Line
    percent: Optional[Percent] = None
    amount: Optional[Amount] = None
    due_date: Day = ""


class ScheduleBody(Body):
    stages: Annotated[List[StageIn], Field(min_length=1, max_length=40)]


@router.put("/projects/{project_id}/schedule")
async def save_schedule(project_id: Key, body: ScheduleBody, ctx: Ctx = Depends(allow("payments.schedule"))):
    """The schedule stages of a project, in order. Stages of approved extra work stay as they are."""
    project = await load_project(ctx, project_id, change=True)
    old = {s["stage_id"]: s async for s in ctx.db.stages.find({"project_id": project_id, "kind": "schedule"}, {"_id": 0})}
    value = project.get("total_value") or 0
    shares = [s.percent for s in body.stages if s.percent is not None]
    if round(sum(shares), 2) > 100 or (len(shares) == len(body.stages) and round(sum(shares), 2) != 100):
        raise HTTPException(status_code=400, detail=f"The shares add up to {sum(shares):g}%. They must add up to 100%.")
    kept, rows = set(), []
    for i, s in enumerate(body.stages):
        if s.percent is None and s.amount is None:
            raise HTTPException(status_code=400, detail=f"{s.name}: give a share of the value or an amount")
        amount = money(value * s.percent / 100) if s.percent is not None else money(s.amount)
        before = old.get(s.stage_id) if s.stage_id else None
        if s.stage_id and not before:
            raise HTTPException(status_code=400, detail=f"{s.name}: this stage is not part of the project")
        if before:
            kept.add(s.stage_id)
            if amount < money(before.get("received", 0)) - ROUND:
                raise HTTPException(status_code=400, detail=f"{s.name}: {inr(before['received'])} is already received, "
                                                            "so the amount cannot be lower")
        rows.append((before, s, amount, i))
    if value and money(sum(r[2] for r in rows)) > money(value) + ROUND:
        raise HTTPException(status_code=400, detail=f"The stages add up to {inr(sum(r[2] for r in rows))}, "
                                                    f"more than the project value of {inr(value)}")
    for gone in set(old) - kept:
        if old[gone].get("received") or old[gone].get("pending"):
            raise HTTPException(status_code=409, detail=f"{old[gone]['name']} has payments, so it cannot be removed")
    for gone in set(old) - kept:
        await ctx.db.stages.delete_one({"stage_id": gone, "received": 0, "pending": 0})
    for before, s, amount, i in rows:
        change = {"name": s.name, "percent": s.percent, "amount": amount, "due_date": s.due_date, "order": i, "updated_at": now_iso()}
        if before:
            await ctx.db.stages.update_one({"stage_id": before["stage_id"]}, {"$set": change})
        else:
            await ctx.db.stages.insert_one(new_stage(project_id, i, s.name, amount, s.percent, s.due_date))
    extra = len(rows)
    async for st in ctx.db.stages.find({"project_id": project_id, "kind": "addition"}).sort("order", 1):
        await ctx.db.stages.update_one({"stage_id": st["stage_id"]}, {"$set": {"order": extra}})
        extra += 1
    await record(ctx, "schedule.changed", "project", project_id, project_id, f"Changed the payment schedule ({len(rows)} stages)")
    return {"saved": True}


class RequestBody(Body):
    note: Text = ""
    due_date: Day = ""


@router.post("/stages/{stage_id}/request")
async def request_payment(stage_id: Key, body: RequestBody, ctx: Ctx = Depends(allow("payments.request"))):
    """Planning asks CRE to collect this stage from the client."""
    stage, project = await load_child(ctx, "stages", "stage_id", stage_id, change=True)
    if stage_state(stage) in ("collected", "approval"):
        raise HTTPException(status_code=409, detail="This stage is already collected")
    change = {"workflow": "requested", "request": {"at": now_iso(), "by": ctx.uid, "by_name": ctx.name, "note": body.note},
              "rejection": None, "updated_at": now_iso()}
    if body.due_date:
        change["due_date"] = body.due_date
    await ctx.db.stages.update_one({"stage_id": stage_id}, {"$set": change})
    await record(ctx, "payment.requested", "stage", stage_id, project["project_id"], f"Requested the payment for {stage['name']}",
                 note=body.note)
    return shown(await ctx.db.stages.find_one({"stage_id": stage_id}, {"_id": 0}))


class ReasonBody(Body):
    reason: Line


@router.post("/stages/{stage_id}/refuse")
async def refuse_request(stage_id: Key, body: ReasonBody, ctx: Ctx = Depends(allow("payments.collect"))):
    """CRE sends a wrong request back to Planning (wrong amount, client not ready, ...) instead of collecting."""
    stage, project = await load_child(ctx, "stages", "stage_id", stage_id, change=True)
    done = await ctx.db.stages.update_one({"stage_id": stage_id, "workflow": "requested"}, {"$set": {
        "workflow": "rejected", "rejection": {"reason": body.reason, "at": now_iso(), "by_name": ctx.name}, "updated_at": now_iso()}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail="Only a requested payment can be sent back")
    await record(ctx, "payment.request_refused", "stage", stage_id, project["project_id"],
                 f"Sent the payment request for {stage['name']} back to Planning", note=body.reason)
    return shown(await ctx.db.stages.find_one({"stage_id": stage_id}, {"_id": 0}))


class CollectBody(Body):
    entries: Entries
    remarks: Text = ""


@router.post("/stages/{stage_id}/collect")
async def collect_stage(stage_id: Key, body: CollectBody, ctx: Ctx = Depends(allow("payments.collect"))):
    stage, project = await load_child(ctx, "stages", "stage_id", stage_id, change=True)
    return await collect(ctx, stage, project, body.entries, body.remarks)


# ==================== Collections: receipts and the accountant ====================

@router.get("/receipts")
async def receipts(status: Literal["pending", "approved", "rejected", "all"] = "pending",
                   search: Annotated[str, Query(max_length=80)] = "", mode: Annotated[str, Query(max_length=20)] = "",
                   page: int = Query(1, ge=1, le=100000), size: int = Query(25, ge=1, le=100),
                   ctx: Ctx = Depends(allow("payments.view"))):
    scope = await under_my_projects(ctx, live=False)
    base = dict(scope)
    if mode:
        base["mode"] = mode
    text = search.strip()
    if text:
        ids = await ctx.db.projects.distinct("project_id", search_filter(text, ["name", "client_name", "code"]))
        base = {"$and": [base, {"$or": [{"project_id": {"$in": ids}}, *search_filter(text, ["number", "reference", "stage_name"])["$or"]]}]}
    by_status = {"pending": {"status": "pending"}, "approved": {"status": "approved"},
                 "rejected": {"status": {"$in": ["rejected", "bounced"]}}, "all": {}}
    counts = {k: await ctx.db.receipts.count_documents({"$and": [base, q]} if q else base) for k, q in by_status.items()}
    result = await page_of(ctx.db.receipts, {"$and": [base, by_status[status]]} if by_status[status] else base,
                           [("at", -1)], page, size)
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"project_id": {"$in": list({r["project_id"] for r in result["rows"]})}},
        {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1})}
    sums = {row["_id"]: money(row["n"]) async for row in ctx.db.receipts.aggregate([
        {"$match": base}, {"$group": {"_id": "$status", "n": {"$sum": "$amount"}}}])}
    return {**result, "rows": [{**r, "project": projects.get(r["project_id"], {})} for r in result["rows"]],
            "counts": counts, "sums": sums, "modes": mode_names(ctx)}


@router.post("/receipts/{receipt_id}/approve")
async def approve(receipt_id: Key, ctx: Ctx = Depends(allow("payments.verify"))):
    receipt, project = await load_child(ctx, "receipts", "receipt_id", receipt_id)
    if not await approve_receipt(ctx, receipt_id):
        raise HTTPException(status_code=409, detail="This payment is no longer waiting for approval")
    await record(ctx, "payment.approved", "receipt", receipt_id, project["project_id"],
                 f"Approved {receipt['number']}: {inr(receipt['amount'])} for {receipt.get('stage_name') or 'the project'}")
    return {"approved": True}


@router.post("/receipts/{receipt_id}/reject")
async def reject(receipt_id: Key, body: ReasonBody, ctx: Ctx = Depends(allow("payments.verify"))):
    receipt, project = await load_child(ctx, "receipts", "receipt_id", receipt_id)
    if receipt["status"] != "pending" or not await undo_receipt(ctx, receipt_id, "rejected", body.reason):
        raise HTTPException(status_code=409, detail="This payment is no longer waiting for approval")
    if receipt.get("cheque_id"):
        await ctx.db.cheques.update_one({"cheque_id": receipt["cheque_id"], "status": {"$in": ["issued", "deposited"]}}, {
            "$set": {"status": "cancelled"},
            "$push": {"history": {"status": "cancelled", "at": now_iso(), "by_name": ctx.name, "note": body.reason}}})
    await record(ctx, "payment.rejected", "receipt", receipt_id, project["project_id"],
                 f"Rejected {receipt['number']}: {inr(receipt['amount'])} goes back to the balance of "
                 f"{receipt.get('stage_name') or 'the project'}", note=body.reason)
    return {"rejected": True}
