"""
Payments, paid periods, and the numbers of the dashboard.

Payments are written here by hand when a company pays Drawlead (UPI, bank transfer, ...).
Each payment covers a number of months; the company's `paid_until` is worked out from its
payments. A payment can be voided (kept, but no longer counted) when it was entered by mistake.

Words used on the pages:
  new customer  a company that paid for the first time: the first of its first payment and
                the moment it was marked as paid (companies.paid_at)
  cash          the sum of the payments that are not voided
  MRR           the monthly plan price of every paid company that is switched on. An ERP
                company has no plan price, so only its payments count.
"""
import calendar
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field

from presale.store import IST
from saas_admin.auth import current_admin
from saas_admin.companies import Body
from saas_admin.places import PLACES, STATES, Place, Product, find_companies, get_company, in_batches
from saas_admin.store import audit, db, new_id, now

router = APIRouter()

METHODS = ("upi", "bank", "card", "cash", "cheque", "other")
SOON_DAYS = 7  # a trial or a paid period that ends within this many days needs a call


def _when(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    moment = datetime.fromisoformat(text)
    return (moment if moment.tzinfo else moment.replace(tzinfo=IST)).astimezone(IST)


def _month(text: Optional[str]) -> Optional[str]:
    """2026-03, in India, of a moment or a date."""
    if not text:
        return None
    return (_when(text) if "T" in text else date.fromisoformat(text)).strftime("%Y-%m")


def _today() -> date:
    return now().astimezone(IST).date()


def _months_back(count: int) -> list:
    """The last `count` months, oldest first, as YYYY-MM."""
    y, m = _today().year, _today().month
    out = []
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def add_months(day: date, months: int) -> date:
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def paid_until(payments: list) -> Optional[str]:
    """Each payment starts on its own date, or when the period already paid for ends."""
    end = None
    for p in sorted((p for p in payments if not p.get("voided")), key=lambda p: (p["paid_on"], p["at"])):
        start = max(date.fromisoformat(p["paid_on"]), end or date.min)
        end = add_months(start, p["months"])
    return end.isoformat() if end else None


async def _company_payments(company_id: str) -> list:
    return await db.payments.find({"company_id": company_id}, {"_id": 0}).to_list(5000)


async def _refresh_paid_until(company_id: str, product: str) -> Optional[str]:
    until = paid_until(await _company_payments(company_id))
    await PLACES[product].platform.companies.update_one({"company_id": company_id}, {"$set": {"paid_until": until}})
    return until


# ==================== Payments ====================

class Payment(Body):
    amount: Annotated[int, Field(ge=1, le=10_000_000)]
    months: Annotated[int, Field(ge=1, le=36)] = 1
    method: Literal[METHODS] = "upi"
    reference: Annotated[str, Field(max_length=80)] = ""
    paid_on: Optional[date] = None
    note: Annotated[str, Field(max_length=200)] = ""


@router.post("/companies/{product}/{company_id}/payments")
async def record_payment(product: Product, company_id: str, body: Payment, admin: dict = Depends(current_admin)):
    """Money received from a company. The company becomes paid if it was not yet."""
    place = PLACES[product]
    company = await get_company(place, company_id)
    plan = place.plan(company)["key"]
    if not plan:
        raise HTTPException(status_code=400, detail="Choose a plan first")
    paid_on = body.paid_on or _today()
    if paid_on > _today():
        raise HTTPException(status_code=400, detail="The payment date cannot be in the future")
    earlier = [p for p in await _company_payments(company_id) if not p.get("voided")]
    payment = {
        "payment_id": new_id("pay"), "at": now().isoformat(), "product": product, "company_id": company_id,
        "company_name": company["name"], "plan": plan, "amount": body.amount, "months": body.months,
        "method": body.method, "reference": body.reference, "note": body.note,
        "paid_on": paid_on.isoformat(), "kind": "renewal" if earlier or company.get("paid_at") else "new",
        "admin_id": admin["admin_id"], "admin_name": admin["name"], "voided": False,
    }
    await db.payments.insert_one(dict(payment))
    change = {}
    if company.get("plan_status") != "paid":
        change["plan_status"] = "paid"
    if not company.get("paid_at"):
        change["paid_at"] = now().isoformat()
    if change:
        await place.platform.companies.update_one({"company_id": company_id}, {"$set": change})
    until = await _refresh_paid_until(company_id, product)
    await audit(admin, "payment.recorded", product, company_id,
                f"{company['name']}: payment of ₹{body.amount:,} for {body.months} month{'s' if body.months > 1 else ''}"
                f" ({body.method}), paid until {until}", {"payment_id": payment["payment_id"], "amount": body.amount})
    return {**payment, "paid_until": until}


class Void(Body):
    reason: Annotated[str, Field(min_length=3, max_length=200)]


@router.post("/payments/{payment_id}/void")
async def void_payment(payment_id: str, body: Void, admin: dict = Depends(current_admin)):
    """A payment entered by mistake stays in the list, but no longer counts."""
    payment = await db.payments.find_one({"payment_id": payment_id}, {"_id": 0})
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.get("voided"):
        raise HTTPException(status_code=409, detail="This payment is already voided")
    change = {"voided": True, "voided_at": now().isoformat(), "voided_by": admin["name"], "void_reason": body.reason}
    await db.payments.update_one({"payment_id": payment_id}, {"$set": change})
    until = await _refresh_paid_until(payment["company_id"], payment["product"])
    await audit(admin, "payment.voided", payment["product"], payment["company_id"],
                f"{payment['company_name']}: voided the payment of ₹{payment['amount']:,} ({body.reason})", {"payment_id": payment_id})
    return {**payment, **change, "paid_until": until}


@router.get("/payments")
async def payments(search: Annotated[str, Query(max_length=80)] = "", method: Optional[Literal[METHODS]] = None,
                   kind: Optional[Literal["new", "renewal", "voided"]] = None, admin: dict = Depends(current_admin)):
    query = {}
    if search.strip():
        match = {"$regex": re.escape(search.strip()), "$options": "i"}
        query["$or"] = [{"company_name": match}, {"reference": match}, {"note": match}]
    if method:
        query["method"] = method
    if kind == "voided":
        query["voided"] = True
    elif kind:
        query |= {"kind": kind, "voided": False}
    rows = await db.payments.find(query, {"_id": 0}).sort([("paid_on", -1), ("at", -1)]).limit(1000).to_list(1000)
    counted = [r for r in rows if not r.get("voided")]
    return {"rows": rows, "total": sum(r["amount"] for r in counted), "count": len(counted)}


# ==================== The dashboard ====================

def _brief(place: Place, company: dict, **more) -> dict:
    plan = place.plan(company)
    return {"company_id": company["company_id"], "name": company["name"], "product": place.key, "product_name": place.name,
            "plan": plan["name"], "price": plan["price"], **more}


@router.get("/overview")
async def overview(admin: dict = Depends(current_admin)):
    today, months = _today(), _months_back(12)
    this_month, last_month = months[-1], months[-2]
    companies = [(place, c) for place in PLACES.values() for c in await find_companies(place)]
    pays = await db.payments.find({}, {"_id": 0}).to_list(None)
    counted = [p for p in pays if not p.get("voided")]
    first_pay = {}
    for p in sorted(counted, key=lambda p: p["paid_on"]):
        first_pay.setdefault(p["company_id"], p["paid_on"])

    per_month = {m: {"month": m, "signups": 0, "customers": 0, "cash": 0} for m in months}
    states = {s: 0 for s in STATES}
    products = {p.key: {"key": p.key, "name": p.name, "companies": 0} for p in PLACES.values()}
    attention = {"renewals_due": [], "trials_ending": [], "trials_over": [], "unpaid_records": []}
    mrr = 0

    for place, c in companies:
        plan, state = place.plan(c), place.state(c)
        states[state] += 1
        products[place.key]["companies"] += 1
        made = _month(c.get("created_at"))
        if made in per_month:
            per_month[made]["signups"] += 1
        marked = _when(c["paid_at"]).date().isoformat() if c.get("paid_at") else None
        since = _month(min(filter(None, [first_pay.get(c["company_id"]), marked]), default=None))
        if since in per_month:
            per_month[since]["customers"] += 1
        if state == "paid":
            mrr += plan["price"] or 0
            until = c.get("paid_until")
            if not until:
                attention["unpaid_records"].append(_brief(place, c))
            elif date.fromisoformat(until) <= today + timedelta(days=SOON_DAYS):
                attention["renewals_due"].append(_brief(place, c, paid_until=until, late=date.fromisoformat(until) < today))
        elif state == "trial" and plan["days_left"] <= SOON_DAYS:
            attention["trials_ending"].append(_brief(place, c, ends=plan["trial_ends_at"], days_left=plan["days_left"]))
        elif state == "trial_over":
            attention["trials_over"].append(_brief(place, c, ended=plan["trial_ends_at"]))

    for p in counted:
        if _month(p["paid_on"]) in per_month:
            per_month[_month(p["paid_on"])]["cash"] += p["amount"]
    attention["trials_ending"].sort(key=lambda r: r["days_left"])
    attention["renewals_due"].sort(key=lambda r: r["paid_until"])
    attention["trials_over"].sort(key=lambda r: r["ended"] or "", reverse=True)

    async def people(pc):
        users, mine = pc[0].users(pc[1])
        return await users.count_documents({**mine, "is_active": {"$ne": False}})

    newest = sorted(companies, key=lambda pc: pc[1].get("created_at") or "", reverse=True)[:8]
    return {
        "today": today.isoformat(), "states": {**states, "companies": len(companies)}, "products": list(products.values()),
        "users": sum(await in_batches(people, companies)), "mrr": mrr,
        "cash": {"all_time": sum(p["amount"] for p in counted), "payments": len(counted),
                 "this_month": per_month[this_month]["cash"], "last_month": per_month[last_month]["cash"]},
        "signups": {"this_month": per_month[this_month]["signups"], "last_month": per_month[last_month]["signups"]},
        "customers": {"this_month": per_month[this_month]["customers"], "last_month": per_month[last_month]["customers"]},
        "months": list(per_month.values()), "attention": attention,
        "newest": [_brief(place, c, created_at=c.get("created_at"), state=place.state(c)) for place, c in newest],
    }
