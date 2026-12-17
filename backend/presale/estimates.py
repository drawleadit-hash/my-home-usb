"""BOQ, cost estimate and the rate library."""
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from presale import pdf
from presale.access import Ctx, allow, audit, load_lead, record
from presale.engine import boq_warnings, price_estimate, smart_sections, without_cost
from presale.fields import Amount, Body, Line, Name, Percent, Short, Size, Text, page_of, search_filter
from presale.leads import save_value
from presale.settings import BUILDINGS, get_settings
from presale.stages import advance
from presale.store import new_id, next_number, now_iso
from presale.workflow import Decision, decide, lead_part, list_docs, load_doc, new_version, replace_older, save_draft, submit

router = APIRouter()

MAX_ITEMS = 600
Unit = Literal["sqft", "sqm", "cft", "cum", "rft", "rmt", "kg", "ton", "nos", "set", "ls", "bag", "litre", "day", "month"]


# ==================== BOQ and estimate ====================

class Item(Body):
    code: Annotated[str, Field(max_length=30)] = ""
    description: Line
    unit: Unit
    quantity: Size = 0
    nos: Optional[Size] = None
    length: Optional[Size] = None
    breadth: Optional[Size] = None
    height: Optional[Size] = None
    material_rate: Amount = 0
    labour_rate: Amount = 0
    equipment_rate: Amount = 0
    wastage_pct: Percent = 0
    rate_override: Optional[Amount] = None
    note: Short = ""


class Section(Body):
    name: Name
    items: Annotated[List[Item], Field(max_length=300)] = []


class EstimateBody(Body):
    title: Name
    quality: Literal["basic", "standard", "premium", "luxury"] = "standard"
    area_sqft: Size = 0
    overhead_pct: Percent
    contingency_pct: Percent
    profit_pct: Percent
    gst_pct: Percent
    sections: Annotated[List[Section], Field(max_length=40)]
    notes: Text = ""


class SaveEstimate(EstimateBody):
    revision: int


async def _priced(ctx: Ctx, data: dict, project_type: str) -> dict:
    """The estimate with amounts, totals and the list of things to check."""
    if sum(len(s["items"]) for s in data["sections"]) > MAX_ITEMS:
        raise HTTPException(status_code=400, detail=f"A BOQ can have {MAX_ITEMS} items")
    priced = price_estimate(data)
    rates = await ctx.db.rates.find({}, {"_id": 0}).to_list(5000)
    limits = (await get_settings(ctx))["estimate"]
    return {**data, **priced, "warnings": boq_warnings(priced, rates, data["quality"], limits, project_type in BUILDINGS)}


def _view(ctx: Ctx, estimate: dict) -> dict:
    return estimate if ctx.can("cost.view") else without_cost(estimate)


class NewEstimate(Body):
    mode: Literal["smart", "blank"]
    title: Short = ""


@router.post("/leads/{lead_id}/estimates")
async def add_estimate(lead_id: str, body: NewEstimate, ctx: Ctx = Depends(allow("boq.edit"))):
    """`smart`: a draft BOQ worked out from the customer's requirements."""
    lead = await load_lead(ctx, lead_id, change=True)
    need = lead.get("requirements")
    if not need:
        raise HTTPException(status_code=409, detail="Record the customer requirements first.")
    settings = await get_settings(ctx)
    if settings["require_site_visit"] and not await ctx.db.visits.find_one({"lead_id": lead_id, "status": "completed"}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="Finish a site visit report first.")
    sections = []
    if body.mode == "smart":
        rates = await ctx.db.rates.find({"active": True}, {"_id": 0}).to_list(5000)
        sections = smart_sections({**need, "project_type": lead["project_type"]}, rates)
    group = new_id("grp")
    data = await _priced(ctx, {
        "title": body.title or f"{lead['name']} - {need['built_up_area']:g} sqft", "quality": need["quality"],
        "area_sqft": need["built_up_area"], "sections": sections, "notes": "",
        **{k: settings["estimate"][k] for k in ("overhead_pct", "contingency_pct", "profit_pct", "gst_pct")}}, lead["project_type"])
    estimate = {"estimate_id": new_id("est"), "number": await next_number(ctx.db, "EST"), "group_id": group, "version": 1,
                "lead_id": lead_id, **data, "status": "draft", "revision": 1, "review_note": "", "history": [], "created_by": ctx.uid,
                "created_by_name": ctx.user["name"], "created_at": now_iso(), "updated_at": now_iso()}
    await ctx.db.estimates.insert_one(dict(estimate))
    await record(ctx, "estimate.created", "estimate", estimate["estimate_id"], lead_id,
                 f"Started estimate {estimate['number']}" + (" with the smart BOQ" if body.mode == "smart" else ""))
    return {"estimate_id": estimate["estimate_id"]}


@router.get("/estimates")
async def list_estimates(search: str = Query("", max_length=80), status: str = Query("", max_length=20), lead_id: str = Query("", max_length=60),
                         page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100), ctx: Ctx = Depends(allow("boq.view"))):
    found = await list_docs(ctx, "estimates", search, status, lead_id, page, size, {"sections": 0, "history": 0})
    found["rows"] = [_view(ctx, r) for r in found["rows"]]
    return found


@router.get("/estimates/{estimate_id}")
async def read_estimate(estimate_id: str, ctx: Ctx = Depends(allow("boq.view"))):
    estimate, lead = await load_doc(ctx, "estimates", estimate_id)
    versions = await ctx.db.estimates.find({"group_id": estimate["group_id"]}, {
        "_id": 0, "estimate_id": 1, "version": 1, "status": 1, "totals.total": 1, "updated_at": 1}).sort("version", -1).to_list(100)
    return {**_view(ctx, estimate), "lead": lead_part(lead), "versions": versions}


@router.post("/estimates/preview")
async def preview(body: EstimateBody, ctx: Ctx = Depends(allow("boq.edit")), project_type: str = Query("", max_length=20)):
    """Totals while typing, worked out by the same code that saves them. Nothing is saved."""
    return await _priced(ctx, body.model_dump(), project_type)


@router.put("/estimates/{estimate_id}")
async def save_estimate(estimate_id: str, body: SaveEstimate, ctx: Ctx = Depends(allow("boq.edit"))):
    estimate, lead = await load_doc(ctx, "estimates", estimate_id, change=True)
    data = await _priced(ctx, body.model_dump(exclude={"revision"}), lead["project_type"])
    revision = await save_draft(ctx, "estimates", estimate, body.revision, data)
    return {**data, "revision": revision}


@router.post("/estimates/{estimate_id}/submit")
async def submit_estimate(estimate_id: str, ctx: Ctx = Depends(allow("boq.edit"))):
    estimate, _ = await load_doc(ctx, "estimates", estimate_id)
    if not estimate["totals"]["subtotal"]:
        raise HTTPException(status_code=409, detail="Add items with a quantity and a rate first")
    return await submit(ctx, "estimates", estimate_id)


@router.post("/estimates/{estimate_id}/decision")
async def decide_estimate(estimate_id: str, body: Decision, ctx: Ctx = Depends(allow("boq.approve"))):
    estimate, lead = await decide(ctx, "estimates", estimate_id, body)
    if body.approve:
        await replace_older(ctx, "estimates", estimate, ["approved"])
        await save_value(ctx, lead, estimated_value=estimate["totals"]["total"])
        if lead.get("requirements"):
            await advance(ctx, lead, "estimation")
    return {"saved": True}


@router.post("/estimates/{estimate_id}/version")
async def version_estimate(estimate_id: str, ctx: Ctx = Depends(allow("boq.edit"))):
    return {"estimate_id": (await new_version(ctx, "estimates", estimate_id))["estimate_id"]}


@router.get("/estimates/{estimate_id}/pdf")
async def estimate_pdf(estimate_id: str, kind: Literal["boq", "cost"] = "boq", ctx: Ctx = Depends(allow("boq.view"))):
    """`boq`: for the customer, with selling rates. `cost`: for us, with cost and profit."""
    if kind == "cost":
        ctx.need("cost.view")
    estimate, lead = await load_doc(ctx, "estimates", estimate_id)
    settings = await get_settings(ctx)
    build = pdf.cost_pdf if kind == "cost" else pdf.boq_pdf
    raw = await run_in_threadpool(build, settings, lead, estimate if kind == "cost" else without_cost(estimate))
    await audit(ctx, "pdf.downloaded", "estimate", estimate_id, f"Downloaded the {'cost estimate' if kind == 'cost' else 'BOQ'} {estimate['number']} as PDF")
    return pdf.response(raw, f"{'Cost-estimate' if kind == 'cost' else 'BOQ'}-{estimate['number']}-v{estimate['version']}")


# ==================== Rate library ====================

class Rate(Body):
    code: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._/-]{0,29}$")]
    category: Name
    description: Line
    unit: Unit
    material_rate: Amount = 0
    labour_rate: Amount = 0
    equipment_rate: Amount = 0
    wastage_pct: Percent = 0
    active: bool = True


@router.get("/rates")
async def list_rates(search: str = Query("", max_length=80), category: str = Query("", max_length=100), all: bool = False,
                     page: int = Query(1, ge=1, le=100000), size: int = Query(50, ge=1, le=1000), ctx: Ctx = Depends(allow("boq.edit", "rates.manage", "boq.approve"))):
    ctx.need("cost.view")
    query = search_filter(search, ["code", "description", "category"])
    if category:
        query["category"] = category
    if not all:
        query["active"] = True
    found = await page_of(ctx.db.rates, query, [("category", 1), ("code", 1)], page, size)
    return {**found, "categories": sorted(await ctx.db.rates.distinct("category"))}


@router.post("/rates")
async def add_rate(body: Rate, ctx: Ctx = Depends(allow("rates.manage"))):
    rate = {"rate_id": new_id("rate"), **body.model_dump(), "code": body.code.upper(), "updated_at": now_iso()}
    try:
        await ctx.db.rates.insert_one(dict(rate))
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="This code is already in the library")
    await audit(ctx, "rate.added", "rate", rate["rate_id"], f"Added rate {rate['code']}")
    return rate


@router.put("/rates/{rate_id}")
async def change_rate(rate_id: str, body: Rate, ctx: Ctx = Depends(allow("rates.manage"))):
    before = await ctx.db.rates.find_one({"rate_id": rate_id}, {"_id": 0})
    if not before:
        raise HTTPException(status_code=404, detail="Rate not found")
    data = {**body.model_dump(), "code": body.code.upper()}
    changes = {k: {"from": before.get(k), "to": v} for k, v in data.items() if before.get(k) != v}
    if changes:
        try:
            await ctx.db.rates.update_one({"rate_id": rate_id}, {"$set": {**data, "updated_at": now_iso()}})
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="This code is already in the library")
        await audit(ctx, "rate.changed", "rate", rate_id, f"Changed rate {data['code']}", changes)
    return {"saved": True}
