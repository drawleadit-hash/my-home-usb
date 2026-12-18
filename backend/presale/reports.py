"""The dashboard and the reports. Every number counts only leads the person may see."""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from presale.access import Ctx, allow, audit, current, lead_scope, my_tracks, people, under_my_leads
from presale.followups import add_lead_names, followup_state
from presale.leads import csv_file
from presale.settings import date_range
from presale.stages import CLOSED, FUNNEL, ORDER, book
from presale.store import day_start, now_iso, today

router = APIRouter()


def month_start(day: date, back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def all_of(*parts) -> dict:
    return {"$and": [p for p in parts if p] or [{}]}


def percent(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0


async def _group(ctx: Ctx, match: dict, key: str) -> dict:
    return {row["_id"]: row async for row in ctx.db.leads.aggregate([
        {"$match": match}, {"$group": {"_id": key, "count": {"$sum": 1}, "value": {"$sum": "$value"}}}])}


WEEKS = 12


def _when(condition: dict, value) -> dict:
    return {"$sum": {"$cond": [condition, value, 0]}}


async def _history(ctx: Ctx, match: dict, months: int) -> dict:
    """Pipeline value at the end of each week, and what came in and was won each month.
    One pass over the leads. A lead counts with the value it has today."""
    moment = datetime.now(timezone.utc)
    weeks = [(moment - timedelta(weeks=back)).isoformat() for back in range(WEEKS, -1, -1)]
    day = date.fromisoformat(today())
    # Twice the months: the earlier half is only to compare with.
    starts = [month_start(day, back) for back in range(2 * months - 1, -2, -1)]
    edges = [day_start(first.isoformat()) for first in starts]
    group: dict = {"_id": None}
    for i, at in enumerate(weeks):
        group[f"w{i}"] = _when({"$and": [{"$lte": ["$created_at", at]}, {"$or": [{"$not": ["$closed_at"]}, {"$gt": ["$closed_at", at]}]}]}, "$value")
    for i in range(2 * months):
        came = {"$and": [{"$gte": ["$created_at", edges[i]]}, {"$lt": ["$created_at", edges[i + 1]]}]}
        won = {"$and": [{"$eq": ["$stage", "won"]}, {"$gte": ["$closed_at", edges[i]]}, {"$lt": ["$closed_at", edges[i + 1]]}]}
        group.update({f"c{i}": _when(came, 1), f"cv{i}": _when(came, "$value"), f"o{i}": _when(won, 1), f"ov{i}": _when(won, "$value")})
    found = await ctx.db.leads.aggregate([{"$match": match}, {"$group": group}]).to_list(1)
    row = found[0] if found else {}
    rows = [{"month": starts[i].isoformat()[:7], "enquiries": row.get(f"c{i}", 0), "enquiry_value": row.get(f"cv{i}", 0),
             "won": row.get(f"o{i}", 0), "won_value": row.get(f"ov{i}", 0)} for i in range(2 * months)]
    return {"weeks": [{"at": at, "value": row.get(f"w{i}", 0)} for i, at in enumerate(weeks)],
            "months": rows[months:], "won_value_before": sum(r["won_value"] for r in rows[:months])}


@router.get("/dashboard")
async def dashboard(months: int = Query(6, ge=1, le=12), ctx: Ctx = Depends(current)):
    scope, live = lead_scope(ctx), {"archived": False}
    this_month = day_start(month_start(date.fromisoformat(today())).isoformat())
    stages = await _group(ctx, all_of(live, scope), "$stage")
    ratings = await _group(ctx, all_of(live, scope, {"stage": {"$nin": list(CLOSED)}}), "$rating")
    stage_book = book(ctx)
    closed_month = await _group(ctx, all_of(live, scope, {"closed_at": {"$gte": this_month}}), "$stage")
    new_month = await ctx.db.leads.count_documents(all_of(live, scope, {"created_at": {"$gte": this_month}}))
    won, lost = (stages.get(s, {}).get("count", 0) for s in ("won", "lost"))

    under = await under_my_leads(ctx)
    due = {s: await ctx.db.followups.count_documents(all_of(under, followup_state(s))) for s in ("overdue", "today")}
    followups = await ctx.db.followups.find(all_of(under, {"status": "pending"}), {"_id": 0}).sort("due_at", 1).limit(6).to_list(6)
    # Deals the accountant has to approve.
    waiting = await ctx.db.leads.find(all_of(live, scope, {"stage": "accountant_approval"}),
                                      {"_id": 0, "lead_id": 1, "number": 1, "name": 1, "value": 1, "deal": 1, "stage_at": 1}
                                      ).sort("stage_at", 1).limit(20).to_list(20) if ctx.can("deals.approve") else []
    return {
        "kpis": {
            "open_leads": sum(v.get("count", 0) for s, v in stages.items() if s not in CLOSED), "new_this_month": new_month,
            "pipeline_value": sum(v.get("value", 0) for s, v in stages.items() if s not in CLOSED),
            "won_this_month": closed_month.get("won", {}).get("count", 0), "won_value_this_month": closed_month.get("won", {}).get("value", 0),
            "lost_this_month": closed_month.get("lost", {}).get("count", 0), "conversion_pct": percent(won, won + lost),
            "closed": won + lost, "won": won, "lost": lost, "overdue": due["overdue"], "due_today": due["today"],
            "hot_leads": ratings.get("hot", {}).get("count", 0),
        },
        "pipelines": {t: [{"stage": s, "name": n, "color": stage_book.colors.get(s), "count": stages.get(s, {}).get("count", 0),
                           "value": stages.get(s, {}).get("value", 0)}
                          for s, n in stage_book.track(t).items()] for t in my_tracks(ctx)},
        "ratings": {key or "none": ratings.get(key, {}).get("count", 0) for key in ("hot", "warm", "cold", None)},
        **await _history(ctx, all_of(live, scope), months),
        "followups": await add_lead_names(ctx, followups, "assigned_to"),
        "approvals": waiting,
        "now": now_iso(),
    }


# ==================== Reports ====================

async def build_report(ctx: Ctx, start: str, end: str) -> dict:
    """About leads that came in between the two dates, and what became of them."""
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="The first date is after the last date")
    created = date_range(start, end)
    match = all_of({"archived": False}, lead_scope(ctx), {"created_at": created} if created else None)
    total = await ctx.db.leads.count_documents(match)

    reached = {row["_id"]: row["count"] async for row in ctx.db.leads.aggregate([
        {"$match": match}, {"$group": {"_id": "$furthest", "count": {"$sum": 1}}}])}
    funnel = []
    for stage in FUNNEL:
        count = sum(n for step, n in reached.items() if step >= ORDER[stage])
        if stage == "won":  # a deal that was opened again is not won
            count = await ctx.db.leads.count_documents(all_of(match, {"stage": "won"}))
        funnel.append({"stage": stage, "name": book(ctx).name(stage), "count": count, "pct": percent(count, total)})

    async def table(key: str) -> list:
        rows = [row async for row in ctx.db.leads.aggregate([{"$match": match}, {"$group": {
            "_id": key, "leads": {"$sum": 1},
            "qualified": {"$sum": {"$cond": [{"$eq": ["$qualification.decision", "qualified"]}, 1, 0]}},
            "won": {"$sum": {"$cond": [{"$eq": ["$stage", "won"]}, 1, 0]}}, "lost": {"$sum": {"$cond": [{"$eq": ["$stage", "lost"]}, 1, 0]}},
            "won_value": {"$sum": {"$cond": [{"$eq": ["$stage", "won"]}, "$value", 0]}},
            "open_value": {"$sum": {"$cond": [{"$in": ["$stage", list(CLOSED)]}, 0, "$value"]}}}}, {"$sort": {"leads": -1, "_id": 1}}])]
        return [{"key": r.pop("_id"), **r, "conversion_pct": percent(r["won"], r["won"] + r["lost"])} for r in rows]

    names = await people(ctx)
    owners = [{**r, "name": names.get(r["key"], "Nobody")} for r in await table("$owner_id")]
    sources = [{**r, "name": r["key"] or "Not known"} for r in await table("$source")]
    reasons = [{"name": r["_id"], "count": r["count"], "value": r["value"]} async for r in ctx.db.leads.aggregate([
        {"$match": all_of(match, {"stage": "lost"})},
        {"$group": {"_id": "$lost.reason", "count": {"$sum": 1}, "value": {"$sum": "$value"}}}, {"$sort": {"count": -1, "_id": 1}}])]

    won = await ctx.db.leads.find(all_of(match, {"stage": "won"}), {"_id": 0, "created_at": 1, "closed_at": 1, "value": 1}).to_list(20000)
    days = [(datetime.fromisoformat(w["closed_at"]) - datetime.fromisoformat(w["created_at"])).total_seconds() / 86400 for w in won]
    lost = sum(r["count"] for r in reasons)
    ids = await ctx.db.leads.distinct("lead_id", match)
    quotes = {r["_id"]: r async for r in ctx.db.quotations.aggregate([
        {"$match": {"lead_id": {"$in": ids}, "status": {"$in": ["sent", "accepted", "rejected", "not_selected"]}, "sent_at": {"$exists": True}}},
        {"$group": {"_id": None, "count": {"$sum": 1}, "value": {"$sum": "$totals.total"}, "discount": {"$avg": "$totals.discount_pct"}}}])}.get(None, {})
    return {
        "start": start, "end": end,
        "summary": {"leads": total, "won": len(won), "lost": lost, "conversion_pct": percent(len(won), len(won) + lost),
                    "won_value": sum(w["value"] for w in won), "average_deal": round(sum(w["value"] for w in won) / len(won), 2) if won else 0,
                    "days_to_win": round(sum(days) / len(days), 1) if days else None, "quotations_sent": quotes.get("count", 0),
                    "quoted_value": quotes.get("value", 0), "average_discount_pct": round(quotes.get("discount") or 0, 2)},
        "funnel": funnel, "sources": sources, "people": owners, "lost_reasons": reasons,
    }


@router.get("/reports")
async def reports(start: str = Query("", max_length=10), end: str = Query("", max_length=10), ctx: Ctx = Depends(allow("reports.view"))):
    return await build_report(ctx, start, end)


@router.get("/reports/export")
async def export_report(start: str = Query("", max_length=10), end: str = Query("", max_length=10), ctx: Ctx = Depends(allow("reports.view"))):
    data = await build_report(ctx, start, end)
    rows = [["Summary", "Leads", data["summary"]["leads"], "", "", "", ""], ["Summary", "Won", data["summary"]["won"], "", "", "", ""],
            ["Summary", "Lost", data["summary"]["lost"], "", "", "", ""], ["Summary", "Won value", "", "", "", "", data["summary"]["won_value"]]]
    rows += [["Stage reached", f["name"], f["count"], "", "", f["pct"], ""] for f in data["funnel"]]
    for part, title in (("sources", "Source"), ("people", "Lead owner")):
        rows += [[title, r["name"], r["leads"], r["won"], r["lost"], r["conversion_pct"], r["won_value"]] for r in data[part]]
    rows += [["Lost reason", r["name"], r["count"], "", r["count"], "", ""] for r in data["lost_reasons"]]
    await audit(ctx, "report.exported", "report", None, "Downloaded the report")
    return csv_file(f"pre-sales-report-{today()}.csv", ["Part", "Name", "Leads", "Won", "Lost", "Percent", "Won value"], rows)
