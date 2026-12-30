"""
The business side of SaaS Super Admin: payments, sales, sign-ups and renewals.

Payments are written here by hand when a company pays Drawlead (UPI, bank transfer, ...).
Each payment covers a number of months; the company's `paid_until` is worked out from its
payments. A payment can be voided (kept, but no longer counted) when it was entered by mistake.

Words used on the pages:
  sign-up       a company account was created (companies.created_at)
  trial         the owner chose a plan (companies.trial_started_at)
  sale          a company became a paying customer: the first of its first payment and
                the moment it was marked as paid (companies.paid_at)
  renewal       every later payment of a company that already paid once
  cash          the sum of the payments that are not voided
  MRR           the monthly price of every paid company that is switched on
"""
import calendar
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from core.companies import platform as erp_platform
from presale.plans import PLANS
from presale.store import IST, platform
from saas_admin.auth import current_admin
from saas_admin.erp import is_erp
from saas_admin.products import PLACES, PRODUCTS, _company, _plan, _state
from saas_admin.store import audit, db, new_id, now

router = APIRouter()

METHODS = ("upi", "bank", "card", "cash", "cheque", "other")
SOON_DAYS = 7  # a trial or a paid period that ends within this many days needs attention


def _when(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    moment = datetime.fromisoformat(text)
    return (moment if moment.tzinfo else moment.replace(tzinfo=IST)).astimezone(IST)


def _month(moment) -> Optional[str]:
    if isinstance(moment, str):
        moment = _when(moment) if "T" in moment else date.fromisoformat(moment)
    return moment.strftime("%Y-%m") if moment else None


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

class Payment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Annotated[int, Field(ge=1, le=10_000_000)]
    months: Annotated[int, Field(ge=1, le=36)] = 1
    method: Literal[METHODS] = "upi"
    reference: Annotated[str, Field(max_length=80)] = ""
    paid_on: Optional[date] = None
    note: Annotated[str, Field(max_length=200)] = ""


@router.post("/products/{key}/companies/{company_id}/payments")
async def record_payment(key: Literal["erp", "pre-sale"], company_id: str, body: Payment, admin: dict = Depends(current_admin)):
    """Money received from a company. The company becomes paid if it was not yet."""
    company = await _company(company_id, PLACES[key])
    plan = _plan(company)["key"]
    if not plan:
        raise HTTPException(status_code=400, detail="Choose a plan first")
    paid_on = body.paid_on or _today()
    if paid_on > _today():
        raise HTTPException(status_code=400, detail="The payment date cannot be in the future")
    earlier = [p for p in await _company_payments(company_id) if not p.get("voided")]
    payment = {
        "payment_id": new_id("pay"), "at": now().isoformat(), "product": key, "company_id": company_id,
        "company_name": company["name"], "plan": plan, "amount": body.amount, "months": body.months,
        "method": body.method, "reference": body.reference.strip(), "note": body.note.strip(),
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
        await PLACES[key].platform.companies.update_one({"company_id": company_id}, {"$set": change})
    until = await _refresh_paid_until(company_id, key)
    await audit(admin, "payment.recorded", key, company_id,
                f"{company['name']}: payment of ₹{body.amount:,} for {body.months} month{'s' if body.months > 1 else ''}"
                f" ({body.method}), paid until {until}", {"payment_id": payment["payment_id"], "amount": body.amount})
    return {**payment, "paid_until": until}


class Void(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, Field(min_length=3, max_length=200)]


@router.post("/payments/{payment_id}/void")
async def void_payment(payment_id: str, body: Void, admin: dict = Depends(current_admin)):
    """A payment entered by mistake stays in the list, but no longer counts."""
    payment = await db.payments.find_one({"payment_id": payment_id}, {"_id": 0})
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.get("voided"):
        raise HTTPException(status_code=409, detail="This payment is already voided")
    change = {"voided": True, "voided_at": now().isoformat(), "voided_by": admin["name"], "void_reason": body.reason.strip()}
    await db.payments.update_one({"payment_id": payment_id}, {"$set": change})
    until = await _refresh_paid_until(payment["company_id"], payment["product"])
    await audit(admin, "payment.voided", payment["product"], payment["company_id"],
                f"{payment['company_name']}: voided the payment of ₹{payment['amount']:,} ({body.reason.strip()})",
                {"payment_id": payment_id})
    return {**payment, **change, "paid_until": until}


@router.get("/payments")
async def payments(search: Annotated[str, Query(max_length=80)] = "",
                   method: Optional[Literal[METHODS]] = None,
                   kind: Optional[Literal["new", "renewal", "voided"]] = None,
                   admin: dict = Depends(current_admin)):
    query = {}
    text = search.strip()
    if text:
        pattern = {"$regex": re.escape(text), "$options": "i"}
        query["$or"] = [{"company_name": pattern}, {"reference": pattern}, {"note": pattern}]
    if method:
        query["method"] = method
    if kind == "voided":
        query["voided"] = True
    elif kind:
        query |= {"kind": kind, "voided": False}
    rows = await db.payments.find(query, {"_id": 0}).sort([("paid_on", -1), ("at", -1)]).limit(1000).to_list(1000)
    counted = [r for r in rows if not r.get("voided")]
    return {"rows": rows, "total": sum(r["amount"] for r in counted), "count": len(counted), "methods": list(METHODS)}


# ==================== The numbers ====================

def _brief(company: dict, **more) -> dict:
    return {"company_id": company["company_id"], "name": company["name"], "slug": company.get("slug", ""),
            "product": "erp" if is_erp(company) else "pre-sale", "plan": _plan(company)["name"], **more}


@router.get("/overview")
async def overview(admin: dict = Depends(current_admin)):
    """Everything the dashboard, Sales, Marketing and Subscriptions pages show, in one answer."""
    today = _today()
    months = _months_back(12)
    this_month, last_month = months[-1], months[-2]
    companies = [*await platform.companies.find({}, {"_id": 0}).to_list(None),
                 *await erp_platform.companies.find({}, {"_id": 0}).to_list(None)]
    pays = await db.payments.find({}, {"_id": 0}).to_list(None)
    counted = [p for p in pays if not p.get("voided")]

    first_pay = {}
    for p in sorted(counted, key=lambda p: p["paid_on"]):
        first_pay.setdefault(p["company_id"], p["paid_on"])

    per_month = {m: {"month": m, "signups": 0, "self_signups": 0, "trials": 0, "sales": 0, "renewals": 0, "cash": 0}
                 for m in months}
    states = {s: 0 for s in ("choose", "trial", "trial_over", "paid", "none", "off")}
    plans = {k: {"key": k, "name": v["name"], "price": v["price"], "companies": 0, "paying": 0} for k, v in PLANS.items()}
    attention = {"trials_ending": [], "trials_over": [], "renewals_due": [], "unpaid_records": []}
    funnel = {"signed_up": 0, "chose_plan": 0, "paid": 0}
    mrr, sale_days, sales_all = 0, [], 0

    for c in companies:
        state = _state(c)
        states[state] += 1
        plan = _plan(c)
        if c.get("plan") in plans:
            plans[c["plan"]]["companies"] += 1
        made = _month(c.get("created_at"))
        if made in per_month:
            per_month[made]["signups"] += 1
            per_month[made]["self_signups"] += c.get("source") == "signup"
        if c.get("source") == "signup":
            funnel["signed_up"] += 1
            funnel["chose_plan"] += bool(c.get("plan") or c.get("trial_started_at"))
            funnel["paid"] += plan["status"] == "paid" or c["company_id"] in first_pay
        trial = _month(c.get("trial_started_at"))
        if trial in per_month:
            per_month[trial]["trials"] += 1
        # When it became a paying customer
        marked = _when(c["paid_at"]).date().isoformat() if c.get("paid_at") else None
        sold = min(filter(None, [first_pay.get(c["company_id"]), marked]), default=None)
        if sold:
            sales_all += 1
            if _month(sold) in per_month:
                per_month[_month(sold)]["sales"] += 1
            if c.get("trial_started_at"):
                sale_days.append((date.fromisoformat(sold) - _when(c["trial_started_at"]).date()).days)
        if state == "paid":
            mrr += plan["price"] or 0  # an ERP company has no plan price: only its payments count
            if c.get("plan") in plans:
                plans[c["plan"]]["paying"] += 1
            until = c.get("paid_until")
            if not until:
                attention["unpaid_records"].append(_brief(c, since=c.get("paid_at")))
            elif date.fromisoformat(until) <= today + timedelta(days=SOON_DAYS):
                attention["renewals_due"].append(_brief(c, paid_until=until, late=date.fromisoformat(until) < today,
                                                        price=plan["price"]))
        elif state == "trial" and plan["days_left"] <= SOON_DAYS:
            attention["trials_ending"].append(_brief(c, ends=plan["trial_ends_at"], days_left=plan["days_left"]))
        elif state == "trial_over":
            attention["trials_over"].append(_brief(c, ended=plan["trial_ends_at"]))

    for p in counted:
        m = _month(p["paid_on"])
        if m in per_month:
            per_month[m]["cash"] += p["amount"]
            per_month[m]["renewals"] += p.get("kind") == "renewal"

    attention["trials_ending"].sort(key=lambda r: r["days_left"])
    attention["renewals_due"].sort(key=lambda r: r["paid_until"])
    attention["trials_over"].sort(key=lambda r: r["ended"] or "", reverse=True)

    def total(key, month):
        return per_month[month][key]

    recent_signups = sorted(companies, key=lambda c: c.get("created_at") or "", reverse=True)[:8]
    return {
        "today": today.isoformat(),
        "modules": {"live": sum(p["live"] for p in PRODUCTS), "planned": sum(not p["live"] for p in PRODUCTS)},
        "states": {**states, "companies": len(companies)},
        "mrr": mrr,
        "cash": {"all_time": sum(p["amount"] for p in counted), "this_month": total("cash", this_month),
                 "last_month": total("cash", last_month), "payments": len(counted)},
        "signups": {"this_month": total("signups", this_month), "last_month": total("signups", last_month),
                    "self": sum(c.get("source") == "signup" for c in companies),
                    "by_hand": sum(c.get("source") != "signup" for c in companies),
                    "last_7_days": sum(1 for c in companies if c.get("created_at")
                                       and _when(c["created_at"]).date() > today - timedelta(days=7))},
        "sales": {"this_month": total("sales", this_month), "last_month": total("sales", last_month),
                  "all_time": sales_all,
                  "renewals_this_month": total("renewals", this_month),
                  "days_to_pay": round(sum(sale_days) / len(sale_days)) if sale_days else None},
        "funnel": funnel,
        "months": [per_month[m] for m in months],
        "plans": list(plans.values()),
        "attention": attention,
        "recent_payments": sorted(pays, key=lambda p: (p["paid_on"], p["at"]), reverse=True)[:8],
        "recent_signups": [_brief(c, created_at=c.get("created_at"), source=c.get("source", "manual"), state=_state(c))
                           for c in recent_signups],
    }
