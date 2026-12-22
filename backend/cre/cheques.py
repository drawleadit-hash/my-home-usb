"""
Cheque Management: every cheque a client gave, made when CRE collects a payment by cheque.

    issued → deposited → cleared
    issued or deposited → bounced (its payment goes back to the stage's balance)

Clearing a cheque also approves its payment when the person may approve payments.
Cheques due within the company's reminder days are listed first.
"""
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from presale.fields import Body, Day, Key, Text
from cre.access import Ctx, allow, load_child, under_my_projects, record
from cre.payments import approve_receipt, inr, undo_receipt
from cre.settings import get_settings
from cre.store import now_iso, today

router = APIRouter()

NEXT = {"deposited": ("issued",), "cleared": ("issued", "deposited"), "bounced": ("issued", "deposited")}
WORDS = {"deposited": "Deposited", "cleared": "Cleared", "bounced": "Bounced"}


@router.get("/cheques")
async def cheques(status: Literal["issued", "deposited", "cleared", "bounced", "cancelled", "due", "all"] = "issued",
                  search: Annotated[str, Query(max_length=80)] = "", ctx: Ctx = Depends(allow("payments.view"))):
    scope = await under_my_projects(ctx, live=False)
    days = (await get_settings(ctx)).get("cheque_reminder_days", 3)
    soon = (date.fromisoformat(today()) + timedelta(days=days)).isoformat()
    rows = await ctx.db.cheques.find(scope, {"_id": 0}).sort("cheque_date", 1).to_list(5000)
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"project_id": {"$in": list({r["project_id"] for r in rows})}}, {"_id": 0, "project_id": 1, "code": 1, "name": 1, "client_name": 1})}
    text = search.strip().lower()
    out = []
    for r in rows:
        p = projects.get(r["project_id"], {})
        if text and text not in f"{r['number']} {r['bank']} {r.get('party_name', '')} {p.get('name', '')} {p.get('code', '')}".lower():
            continue
        out.append({**r, "project": p, "due": r["status"] in ("issued", "deposited") and r["cheque_date"] <= soon,
                    "post_dated": r["cheque_date"] > today()})
    counts = {k: sum(1 for r in out if r["status"] == k) for k in ("issued", "deposited", "cleared", "bounced", "cancelled")}
    counts |= {"due": sum(1 for r in out if r["due"]), "all": len(out)}
    chosen = [r for r in out if status == "all" or (r["due"] if status == "due" else r["status"] == status)]
    return {"rows": chosen, "counts": counts, "reminder_days": days,
            "sums": {k: round(sum(r["amount"] for r in out if r["status"] == k), 2) for k in ("issued", "deposited", "cleared", "bounced")}}


class StatusBody(Body):
    status: Literal["deposited", "cleared", "bounced"]
    on: Day = ""
    note: Text = ""


@router.post("/cheques/{cheque_id}/status")
async def change_status(cheque_id: Key, body: StatusBody, ctx: Ctx = Depends(allow("cheques.manage"))):
    cheque, project = await load_child(ctx, "cheques", "cheque_id", cheque_id)
    if body.status == "bounced" and not body.note:
        raise HTTPException(status_code=400, detail="Write why the cheque bounced")
    entry = {"status": body.status, "at": now_iso(), "on": body.on or today(), "by_name": ctx.name, "note": body.note}
    done = await ctx.db.cheques.update_one({"cheque_id": cheque_id, "status": {"$in": list(NEXT[body.status])}}, {
        "$set": {"status": body.status, f"{body.status}_on": body.on or today()}, "$push": {"history": entry}})
    if not done.modified_count:
        raise HTTPException(status_code=409, detail=f"A cheque that is {cheque['status']} cannot be marked {body.status}")
    text = f"Cheque {cheque['number']} ({cheque['bank']}, {inr(cheque['amount'])}): {WORDS[body.status].lower()}"
    if body.status == "bounced" and cheque.get("receipt_id"):
        if await undo_receipt(ctx, cheque["receipt_id"], "bounced", f"Cheque bounced: {body.note}"):
            text += f". {inr(cheque['amount'])} goes back to the balance"
    if body.status == "cleared" and cheque.get("receipt_id") and ctx.can("payments.verify"):
        if await approve_receipt(ctx, cheque["receipt_id"]):
            text += ", and its payment is approved"
    await record(ctx, f"cheque.{body.status}", "cheque", cheque_id, project["project_id"], text, note=body.note)
    return {"saved": True}
