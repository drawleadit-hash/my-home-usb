"""The dashboard (money, projects and the next payments) and the bell (what needs this person now)."""
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends

from cre.access import Ctx, current, people, project_scope, under_my_projects
from cre.payments import money, shown
from cre.settings import get_settings
from cre.store import IST, day_start, today
from cre.workspace import payment_rules, precon_stages

router = APIRouter()


def _month(day: str, back: int) -> str:
    y, m = int(day[:4]), int(day[5:7]) - back
    while m < 1:
        y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def _ist_day(moment: str) -> str:
    from datetime import datetime
    return datetime.fromisoformat(moment).astimezone(IST).date().isoformat()


@router.get("/dashboard")
async def dashboard(months: Literal[6, 12] = 6, ctx: Ctx = Depends(current)):
    now_day = today()
    scope = await under_my_projects(ctx)
    projects = await ctx.db.projects.find({"$and": [project_scope(ctx), {"archived": False, "status": {"$ne": "cancelled"}}]},
                                          {"_id": 0, "fe.items": 0, "fe.history": 0}).to_list(5000)
    active = [p for p in projects if p["status"] == "active"]
    stages = [shown(s) async for s in ctx.db.stages.find(scope, {"_id": 0})]
    names = {p["project_id"]: p for p in projects}
    open_stages = [s for s in stages if s["state"] != "collected" and s["project_id"] in names]
    this_month = now_day[:7]

    # Money taken, by Indian date: approved receipts, and the ones waiting for the accountant.
    first = _month(now_day, 2 * months - 1) + "-01"
    receipts = await ctx.db.receipts.find({**scope, "status": {"$in": ["approved", "pending"]}, "at": {"$gte": day_start(first)}},
                                          {"_id": 0, "amount": 1, "status": 1, "at": 1, "paid_on": 1}).to_list(50000)
    by_month, by_week = {}, {}
    week0 = date.fromisoformat(now_day) - timedelta(days=date.fromisoformat(now_day).weekday())
    for r in receipts:
        day = r.get("paid_on") or _ist_day(r["at"])
        by_month[day[:7]] = by_month.get(day[:7], 0) + r["amount"]
        paid = date.fromisoformat(day)
        weeks_back = (week0 - (paid - timedelta(days=paid.weekday()))).days // 7
        if 0 <= weeks_back < 12:
            by_week[weeks_back] = by_week.get(weeks_back, 0) + r["amount"]
    due_by_month = {}
    for s in stages:
        if s.get("due_date"):
            due_by_month[s["due_date"][:7]] = due_by_month.get(s["due_date"][:7], 0) + s["amount"]
    month_rows = [{"month": _month(now_day, back), "collected": money(by_month.get(_month(now_day, back), 0)),
                   "due": money(due_by_month.get(_month(now_day, back), 0))} for back in range(months - 1, -1, -1)]
    before = sum(by_month.get(_month(now_day, back), 0) for back in range(months, 2 * months))

    fe_counts = {"draft": 0, "pending_cre_review": 0, "review_pending": 0, "pending_client_review": 0, "feedback_received": 0,
                 "approved": 0}
    for p in projects:
        fe_counts[(p.get("fe") or {}).get("status", "draft")] += 1

    tasks = precon_stages(ctx)
    precon = [{"key": t["key"], "label": t["label"],
               "done": sum(1 for p in active if ((p.get("pre_construction") or {}).get(t["key"]) or {}).get("status") == "completed"),
               "scheduled": sum(1 for p in active if ((p.get("pre_construction") or {}).get(t["key"]) or {}).get("status") == "scheduled")}
              for t in tasks]

    def brief(s):
        p = names[s["project_id"]]
        return {**{k: s[k] for k in ("stage_id", "name", "amount", "received", "balance", "due_date", "state", "overdue", "workflow")},
                "project": {k: p.get(k) for k in ("project_id", "code", "name", "client_name")}}

    dated = sorted((s for s in open_stages if s.get("due_date")), key=lambda s: s["due_date"])
    approvals = []
    if ctx.can("payments.verify"):
        approvals = await ctx.db.receipts.find({**scope, "status": "pending"}, {"_id": 0}).sort("at", 1).to_list(6)
        approvals = [{**r, "project": {k: names.get(r["project_id"], {}).get(k) for k in ("code", "name", "client_name")}} for r in approvals]
    awaiting = [p for p in projects if (p.get("fe") or {}).get("status") == "pending_cre_review"] if ctx.can("estimates.approve") else []
    team = await people(ctx)
    return {
        "today": now_day, "rules": payment_rules(ctx),
        "kpis": {
            "projects": len(active), "contract_value": money(sum(p.get("total_value") or 0 for p in active)),
            "billed": money(sum(s["amount"] for s in stages if s["project_id"] in names)),
            "received": money(sum(s["received"] for s in stages if s["project_id"] in names)),
            "outstanding": money(sum(s["balance"] for s in open_stages)),
            "overdue": money(sum(s["balance"] for s in open_stages if s["overdue"])),
            "overdue_count": sum(1 for s in open_stages if s["overdue"]),
            "due_this_month": money(sum(s["balance"] for s in open_stages if (s.get("due_date") or "").startswith(this_month))),
            "collected_this_month": money(by_month.get(this_month, 0)),
            "waiting_approval": money(sum(r["amount"] for r in receipts if r["status"] == "pending")),
            "requested": sum(1 for s in open_stages if s.get("workflow") == "requested"),
        },
        "months": month_rows, "collected_before": money(before),
        "weeks": [{"week": (week0 - timedelta(weeks=back)).isoformat(), "value": money(by_week.get(back, 0))} for back in range(11, -1, -1)],
        "fe": fe_counts, "precon": precon, "precon_projects": len(active),
        "due": [brief(s) for s in dated[:8]],
        "approvals": approvals, "awaiting_fe": [{"project_id": p["project_id"], "code": p.get("code"), "name": p["name"],
                                                 "client_name": p["client_name"], "revision": p["fe"].get("revision", 0),
                                                 "grand": p["fe"]["totals"]["grand"], "sent_at": p["fe"].get("sent_to_cre_at"),
                                                 "planner_name": team.get(p.get("planner_id"), "")} for p in awaiting[:6]],
    }


@router.get("/reminders")
async def reminders(ctx: Ctx = Depends(current)):
    """What needs this person now: late and requested payments, approvals, estimates, cheques and transfers."""
    scope = await under_my_projects(ctx)
    projects = {p["project_id"]: p async for p in ctx.db.projects.find(
        {"$and": [project_scope(ctx), {"archived": False, "status": "active"}]}, {"_id": 0, "project_id": 1, "code": 1, "name": 1,
                                                                                 "client_name": 1, "fe.status": 1})}
    out = {"payments": [], "approvals": [], "estimates": [], "cheques": [], "transfers": [], "additions": []}
    if ctx.can("payments.collect"):
        query = {**scope, "$or": [{"workflow": "requested"}, {"due_date": {"$ne": "", "$lte": today()}}]}
        async for s in ctx.db.stages.find(query, {"_id": 0}).sort("due_date", 1).limit(40):
            s = shown(s)
            if s["state"] in ("pending", "partial") and s["project_id"] in projects:
                out["payments"].append({**{k: s[k] for k in ("stage_id", "name", "balance", "due_date", "overdue", "workflow")},
                                        "project": projects[s["project_id"]]})
        out["payments"] = out["payments"][:8]
    if ctx.can("payments.verify"):
        out["approvals"] = [{**r, "project": projects.get(r["project_id"], {})} for r in await ctx.db.receipts.find(
            {**scope, "status": "pending"}, {"_id": 0, "receipt_id": 1, "number": 1, "amount": 1, "project_id": 1, "at": 1}
        ).sort("at", 1).to_list(6)]
    wanted = {"estimates.approve": ("pending_cre_review", "feedback_received"), "estimates.prepare": ("review_pending",)}
    statuses = [st for perm, sts in wanted.items() if ctx.can(perm) for st in sts]
    out["estimates"] = [p for p in projects.values() if p.get("fe", {}).get("status") in statuses][:6]
    if ctx.can("cheques.manage"):
        days = (await get_settings(ctx)).get("cheque_reminder_days", 3)
        soon = (date.fromisoformat(today()) + timedelta(days=days)).isoformat()
        out["cheques"] = [{**c, "project": projects.get(c["project_id"], {})} for c in await ctx.db.cheques.find(
            {**scope, "status": "issued", "cheque_date": {"$lte": soon}}, {"_id": 0, "history": 0}).sort("cheque_date", 1).to_list(6)]
    status = [st for perm, st in (("transfers.receive", "pending_cre_recv"), ("transfers.approve", "pending_accountant_review"))
              if ctx.can(perm)]
    if status:
        out["transfers"] = [{**t, "project": projects.get(t["project_id"], {})} for t in await ctx.db.transfers.find(
            {**scope, "status": {"$in": status}}, {"_id": 0, "history": 0}).sort("created_at", 1).to_list(6)]
    if ctx.can("additions.approve"):  # the client agreed (often in the Client Portal): CRE approves it for collection
        out["additions"] = [{**a, "project": projects.get(a["project_id"], {})} for a in await ctx.db.additions.find(
            {**scope, "status": "client_approved"}, {"_id": 0, "history": 0}).sort("client_answered_at", 1).to_list(6)]
    return {**out, "count": sum(len(v) for v in out.values())}
