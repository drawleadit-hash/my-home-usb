"""Quotations: made from an approved estimate, with discount approval, versions and comparison."""
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from presale import pdf
from presale.access import Ctx, allow, audit, load_lead, record
from presale.engine import money, price_quotation
from presale.fields import Amount, Body, Day, Key, Line, Lines, Milestone, Name, Percent, Short, Text, check_schedule
from presale.leads import save_value
from presale.proposals import approved_estimate, days_from_today
from presale.settings import get_settings
from presale.stages import advance
from presale.store import new_id, next_number, now_iso, today
from presale.workflow import (CustomerAnswer, Decision, Sent, customer_answer, decide, lead_part, list_docs, load_doc, mark_sent, new_version,
                              save_draft, submit)

router = APIRouter()


class NewQuotation(Body):
    estimate_id: Optional[Key] = None
    option: Short = ""


def _lines(estimate: dict) -> List[dict]:
    return [{"section": s["name"], "description": i["description"], "unit": i["unit"], "quantity": i["quantity"], "rate": i["rate"],
             "amount": i["amount"]} for s in estimate["sections"] for i in s["items"] if i["amount"]]


def _totals(lines: List[dict], extras: List[dict], discount_type: str, discount_value, gst_pct) -> dict:
    return price_quotation([*lines, *extras], discount_type, discount_value, gst_pct)


@router.post("/leads/{lead_id}/quotations")
async def add_quotation(lead_id: str, body: NewQuotation, ctx: Ctx = Depends(allow("quotations.edit"))):
    lead = await load_lead(ctx, lead_id, change=True)
    estimate = await approved_estimate(ctx, lead_id, body.estimate_id)
    defaults = (await get_settings(ctx))["quotation"]
    proposal = await ctx.db.proposals.find_one({"lead_id": lead_id, "status": {"$in": ["approved", "sent", "accepted"]}},
                                               {"_id": 0, "proposal_id": 1, "number": 1, "version": 1}, sort=[("updated_at", -1)])
    lines = _lines(estimate)
    quotation = {
        "quotation_id": new_id("quo"), "number": await next_number(ctx.db, "QTN"), "group_id": new_id("grp"), "version": 1, "lead_id": lead_id,
        "title": f"Quotation for {lead['name']}"[:100], "option": body.option, "estimate_id": estimate["estimate_id"],
        "estimate_number": f"{estimate['number']} v{estimate['version']}", "quality": estimate["quality"], "area_sqft": estimate["area_sqft"],
        "proposal_id": proposal["proposal_id"] if proposal else None,
        "proposal_number": f"{proposal['number']} v{proposal['version']}" if proposal else "",
        "detail": "items", "lines": lines, "extras": [], "discount_type": "percent", "discount_value": 0, "gst_pct": estimate["gst_pct"],
        "totals": _totals(lines, [], "percent", 0, estimate["gst_pct"]), "valid_until": days_from_today(defaults["validity_days"]),
        "payment_schedule": defaults["payment_schedule"], "terms": defaults["terms"], "notes": "",
        "status": "draft", "revision": 1, "review_note": "", "history": [], "created_by": ctx.uid, "created_by_name": ctx.user["name"],
        "created_at": now_iso(), "updated_at": now_iso()}
    await ctx.db.quotations.insert_one(dict(quotation))
    await record(ctx, "quotation.created", "quotation", quotation["quotation_id"], lead_id, f"Started quotation {quotation['number']}")
    return {"quotation_id": quotation["quotation_id"]}


def with_expiry(quotation: dict) -> dict:
    quotation["expired"] = quotation["status"] in ("approved", "sent") and quotation["valid_until"] < today()
    return quotation


@router.get("/quotations")
async def list_quotations(search: str = Query("", max_length=80), status: str = Query("", max_length=20), lead_id: str = Query("", max_length=60),
                          page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(allow("quotations.view"))):
    hide = {k: 0 for k in ("lines", "extras", "terms", "payment_schedule", "history")}
    found = await list_docs(ctx, "quotations", search, status, lead_id, page, size, hide)
    found["rows"] = [with_expiry(r) for r in found["rows"]]
    return found


def _by_section(quotation: dict) -> dict:
    sums: dict = {}
    for line in quotation["lines"]:
        sums[line["section"]] = sums.get(line["section"], 0) + money(line["amount"])
    for extra in quotation["extras"]:
        name = f"Extra: {extra['description']}"
        sums[name] = sums.get(name, 0) + money(extra["amount"])
    return {k: float(v) for k, v in sums.items()}


@router.get("/quotations/compare")
async def compare(ids: str = Query(..., max_length=300), ctx: Ctx = Depends(allow("quotations.view"))):
    """Two to four quotations of one lead, side by side."""
    wanted = list(dict.fromkeys(i for i in ids.split(",") if i))
    if not 2 <= len(wanted) <= 4:
        raise HTTPException(status_code=400, detail="Choose 2 to 4 quotations")
    docs = [(await load_doc(ctx, "quotations", i))[0] for i in wanted]
    if len({d["lead_id"] for d in docs}) != 1:
        raise HTTPException(status_code=400, detail="Choose quotations of the same customer")
    sums = [_by_section(d) for d in docs]
    names = list(dict.fromkeys(name for s in sums for name in s))
    lead = await load_lead(ctx, docs[0]["lead_id"])
    lowest = min(d["totals"]["total"] for d in docs)
    return {
        "lead": {k: lead[k] for k in ("lead_id", "number", "name")},
        "quotations": [{**{k: d[k] for k in ("quotation_id", "number", "version", "option", "title", "status", "quality", "area_sqft", "totals",
                                             "gst_pct", "valid_until", "payment_schedule")},
                        "expired": with_expiry(d)["expired"], "lowest": d["totals"]["total"] == lowest,
                        "per_sqft": round(d["totals"]["taxable"] / d["area_sqft"], 2) if d["area_sqft"] else 0} for d in docs],
        "sections": [{"name": n, "amounts": [s.get(n) for s in sums]} for n in names],
    }


@router.get("/quotations/{quotation_id}")
async def read_quotation(quotation_id: str, ctx: Ctx = Depends(allow("quotations.view"))):
    quotation, lead = await load_doc(ctx, "quotations", quotation_id)
    versions = await ctx.db.quotations.find({"group_id": quotation["group_id"]}, {
        "_id": 0, "quotation_id": 1, "version": 1, "status": 1, "totals.total": 1, "updated_at": 1}).sort("version", -1).to_list(100)
    limit = (await get_settings(ctx))["quotation"]["discount_limit_pct"]
    return {**with_expiry(quotation), "lead": lead_part(lead), "versions": versions, "discount_limit_pct": limit,
            "owner_must_approve": quotation["totals"]["discount_pct"] > limit}


class Extra(Body):
    description: Line
    amount: Amount


class QuotationBody(Body):
    revision: int
    title: Name
    option: Short = ""
    detail: Literal["items", "sections"]
    extras: Annotated[List[Extra], Field(max_length=30)] = []
    discount_type: Literal["percent", "amount"]
    discount_value: Amount
    gst_pct: Percent
    valid_until: Day
    payment_schedule: Annotated[List[Milestone], Field(max_length=20)]
    terms: Lines
    notes: Text = ""
    estimate_id: Optional[Key] = None


@router.put("/quotations/{quotation_id}")
async def save_quotation(quotation_id: str, body: QuotationBody, ctx: Ctx = Depends(allow("quotations.edit"))):
    """With `estimate_id` the items are taken again from that approved estimate."""
    quotation, _ = await load_doc(ctx, "quotations", quotation_id, change=True)
    if not body.valid_until or body.valid_until < today():
        raise HTTPException(status_code=400, detail="The valid-until date must be today or later")
    check_schedule(body.payment_schedule)
    data = body.model_dump(exclude={"revision", "estimate_id"})
    lines = quotation["lines"]
    if body.estimate_id:
        estimate = await approved_estimate(ctx, quotation["lead_id"], body.estimate_id)
        lines = _lines(estimate)
        data.update(lines=lines, estimate_id=estimate["estimate_id"], estimate_number=f"{estimate['number']} v{estimate['version']}",
                    quality=estimate["quality"], area_sqft=estimate["area_sqft"])
    subtotal = sum(line["amount"] for line in [*lines, *data["extras"]])
    if (body.discount_type == "percent" and body.discount_value > 100) or (body.discount_type == "amount" and body.discount_value > subtotal):
        raise HTTPException(status_code=400, detail="The discount is larger than the price")
    data["totals"] = _totals(lines, data["extras"], body.discount_type, body.discount_value, body.gst_pct)
    return {"revision": await save_draft(ctx, "quotations", quotation, body.revision, data), "totals": data["totals"]}


@router.post("/quotations/{quotation_id}/submit")
async def submit_quotation(quotation_id: str, ctx: Ctx = Depends(allow("quotations.edit"))):
    quotation, _ = await load_doc(ctx, "quotations", quotation_id)
    if quotation["totals"]["total"] <= 0:
        raise HTTPException(status_code=409, detail="The total is zero")
    check_schedule(quotation["payment_schedule"])
    return await submit(ctx, "quotations", quotation_id)


@router.post("/quotations/{quotation_id}/decision")
async def decide_quotation(quotation_id: str, body: Decision, ctx: Ctx = Depends(allow("quotations.approve"))):
    quotation, _ = await load_doc(ctx, "quotations", quotation_id)
    limit = (await get_settings(ctx))["quotation"]["discount_limit_pct"]
    if body.approve and quotation["totals"]["discount_pct"] > limit and not ctx.is_owner:
        raise HTTPException(status_code=403, detail=f"The discount is above {limit:g}%. Only the Business Owner can approve it.")
    await decide(ctx, "quotations", quotation_id, body)
    return {"saved": True}


@router.post("/quotations/{quotation_id}/sent")
async def send_quotation(quotation_id: str, body: Sent, ctx: Ctx = Depends(allow("quotations.edit"))):
    quotation, lead = await mark_sent(ctx, "quotations", quotation_id, body)
    await save_value(ctx, lead, quoted_value=quotation["totals"]["total"])
    await advance(ctx, lead, "quotation")
    return {"saved": True}


@router.post("/quotations/{quotation_id}/answer")
async def quotation_answer(quotation_id: str, body: CustomerAnswer, ctx: Ctx = Depends(allow("quotations.edit"))):
    return await customer_answer(ctx, "quotations", quotation_id, body)


@router.post("/quotations/{quotation_id}/version")
async def version_quotation(quotation_id: str, ctx: Ctx = Depends(allow("quotations.edit"))):
    days = (await get_settings(ctx))["quotation"]["validity_days"]
    return {"quotation_id": (await new_version(ctx, "quotations", quotation_id, {"valid_until": days_from_today(days)}))["quotation_id"]}


@router.get("/quotations/{quotation_id}/pdf")
async def quotation_pdf(quotation_id: str, ctx: Ctx = Depends(allow("quotations.view"))):
    quotation, lead = await load_doc(ctx, "quotations", quotation_id)
    raw = await run_in_threadpool(pdf.quotation_pdf, await get_settings(ctx), lead, quotation)
    await audit(ctx, "pdf.downloaded", "quotation", quotation_id, f"Downloaded quotation {quotation['number']} v{quotation['version']} as PDF")
    return pdf.response(raw, f"Quotation-{quotation['number']}-v{quotation['version']}")
