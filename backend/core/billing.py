"""
Prices, invoices and payments.

Payment providers:
  fake      A pretend payment for testing. Refused when APP_ENV=production.
  razorpay  Razorpay Checkout. Only test keys (rzp_test_...) are accepted unless
            ALLOW_LIVE_PAYMENTS=true is set on purpose.
"""
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import HTTPException
from pymongo import ReturnDocument

from core.database import platform_db
from core.modules import MODULE_NAMES
from core.platform import GST_PERCENT, audit, count_active_employees, now_iso
from core.subscriptions import access_end
from core.tenancy import IS_PRODUCTION

CYCLES = ("monthly", "yearly")


def price_lines(plans: list, modules, employees: int, cycle: str) -> dict:
    """Work out one invoice. All amounts in paise so that nothing is lost in rounding."""
    lines = []
    for plan in plans:
        if plan["module"] not in modules or not plan.get("active", True):
            continue
        extra = max(0, employees - plan["included_employees"])
        monthly = plan["base_price"] * 100 + extra * plan["extra_employee_price"] * 100
        months = plan["yearly_pay_months"] if cycle == "yearly" else 1
        lines.append({
            "module": plan["module"],
            "name": MODULE_NAMES[plan["module"]],
            "base_price": plan["base_price"],
            "included_employees": plan["included_employees"],
            "extra_employees": extra,
            "extra_employee_price": plan["extra_employee_price"],
            "months_charged": months,
            "amount_paise": int(monthly * months),
        })
    subtotal = sum(line["amount_paise"] for line in lines)
    gst = int((subtotal * GST_PERCENT + 50) // 100)
    return {"lines": lines, "subtotal_paise": subtotal, "gst_percent": GST_PERCENT, "gst_paise": gst,
            "total_paise": subtotal + gst}


async def quote(company: dict, cycle: str) -> dict:
    if cycle not in CYCLES:
        raise HTTPException(status_code=400, detail="Choose monthly or yearly")
    plans = await platform_db.plans.find({}, {"_id": 0}).to_list(50)
    employees = await count_active_employees(company)
    return {"cycle": cycle, "employees": employees, **price_lines(plans, company.get("modules") or [], employees, cycle)}


def _add_months(start: datetime, months: int) -> datetime:
    import calendar
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    return start.replace(year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1]))


# ==================== Providers ====================

class FakeProvider:
    name = "fake"

    async def create_order(self, invoice: dict) -> dict:
        return {"provider_order_id": f"fake_{uuid.uuid4().hex[:16]}", "checkout": {"provider": "fake"}}

    def verify(self, invoice: dict, payload: dict) -> Optional[str]:
        """Payment id when paid, else None."""
        if payload.get("outcome") == "success" and payload.get("order_id") == invoice["provider_order_id"]:
            return f"fakepay_{uuid.uuid4().hex[:16]}"
        return None


class RazorpayProvider:
    name = "razorpay"

    def __init__(self, key_id: str, key_secret: str):
        self.key_id, self.key_secret = key_id, key_secret

    async def create_order(self, invoice: dict) -> dict:
        async with httpx.AsyncClient(timeout=20) as http:
            res = await http.post("https://api.razorpay.com/v1/orders", auth=(self.key_id, self.key_secret), json={
                "amount": invoice["total_paise"], "currency": "INR", "receipt": invoice["invoice_id"],
                "notes": {"invoice_id": invoice["invoice_id"]}})
        if res.status_code != 200:
            raise HTTPException(status_code=502, detail="The payment service did not respond. Please try again.")
        order_id = res.json()["id"]
        return {"provider_order_id": order_id, "checkout": {
            "provider": "razorpay", "key_id": self.key_id, "order_id": order_id, "amount": invoice["total_paise"]}}

    def verify(self, invoice: dict, payload: dict) -> Optional[str]:
        payment_id = str(payload.get("razorpay_payment_id") or "")
        signature = str(payload.get("razorpay_signature") or "")
        text = f"{invoice['provider_order_id']}|{payment_id}".encode()
        expected = hmac.new(self.key_secret.encode(), text, hashlib.sha256).hexdigest()
        return payment_id if payment_id and hmac.compare_digest(expected, signature) else None


def get_provider():
    """The payment provider set on this server, or None when payment is switched off."""
    choice = os.environ.get("PAYMENT_PROVIDER", "").strip().lower()
    if choice == "fake":
        return None if IS_PRODUCTION else FakeProvider()
    if choice == "razorpay":
        key_id, secret = os.environ.get("RAZORPAY_KEY_ID", ""), os.environ.get("RAZORPAY_KEY_SECRET", "")
        live_ok = os.environ.get("ALLOW_LIVE_PAYMENTS", "false").lower() == "true"
        if key_id and secret and (key_id.startswith("rzp_test_") or live_ok):
            return RazorpayProvider(key_id, secret)
    return None


# ==================== Invoices ====================

async def _next_number(test: bool) -> str:
    today = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    start = today.year if today.month >= 4 else today.year - 1
    fy = f"{start}-{(start + 1) % 100:02d}"
    prefix = "TEST" if test else "DL"
    doc = await platform_db.counters.find_one_and_update(
        {"_id": f"invoice_{prefix}_{fy}"}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"{prefix}/{fy}/{doc['seq']:05d}"


async def start_payment(company: dict, cycle: str, actor: str) -> dict:
    provider = get_provider()
    if not provider:
        raise HTTPException(status_code=503, detail="Online payment is not switched on yet. Please contact support to renew.")
    amounts = await quote(company, cycle)
    if amounts["total_paise"] <= 0:
        raise HTTPException(status_code=400, detail="There is nothing to pay for your products yet.")
    invoice = {
        "invoice_id": f"inv_{uuid.uuid4().hex[:16]}",
        "number": None,  # given when paid, so unpaid tries leave no gaps
        "company_id": company["company_id"],
        "company_name": company["name"],
        "gst_number": company.get("gst_number") or "",
        **amounts,
        "status": "pending",
        "provider": provider.name,
        "test": provider.name == "fake" or getattr(provider, "key_id", "").startswith("rzp_test_"),
        "created_by": actor,
        "created_at": now_iso(),
    }
    order = await provider.create_order(invoice)
    invoice["provider_order_id"] = order["provider_order_id"]
    await platform_db.invoices.insert_one(dict(invoice))
    return {"invoice_id": invoice["invoice_id"], "total_paise": invoice["total_paise"], "test": invoice["test"],
            "order_id": invoice["provider_order_id"], "checkout": order["checkout"]}


async def confirm_payment(company: dict, invoice_id: str, payload: dict) -> dict:
    # The company_id in the search keeps one company away from another's invoices.
    invoice = await platform_db.invoices.find_one(
        {"invoice_id": invoice_id, "company_id": company["company_id"]}, {"_id": 0})
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice["status"] == "paid":
        return invoice
    provider = get_provider()
    if not provider or provider.name != invoice["provider"]:
        raise HTTPException(status_code=503, detail="Online payment is not switched on.")
    payment_id = provider.verify(invoice, payload)
    if not payment_id:
        raise HTTPException(status_code=402, detail="The payment was not completed. You have not been charged.")
    return await settle_invoice(invoice, payment_id, invoice["created_by"])


async def settle_invoice(invoice: dict, payment_id: str, actor: str) -> dict:
    """Extend the plan and mark the invoice paid. Safe to call twice, or again after
    a crash half-way: `applied_invoices` makes sure one invoice extends only once."""
    invoice_id, company_id = invoice["invoice_id"], invoice["company_id"]
    company = await platform_db.companies.find_one({"company_id": company_id}, {"_id": 0})
    now = datetime.now(timezone.utc)
    end = access_end(company)
    start = end if end and end > now else now  # unused days are kept
    until = _add_months(start, 12 if invoice["cycle"] == "yearly" else 1)
    await platform_db.companies.update_one(
        {"company_id": company_id, "applied_invoices": {"$ne": invoice_id}},
        {"$set": {
            "subscription.paid_until": until.isoformat(),
            "subscription.cycle": invoice["cycle"],
            "subscription.last_period": {"invoice_id": invoice_id, "start": start.isoformat(), "end": until.isoformat()},
            "updated_at": now_iso(),
        }, "$addToSet": {"applied_invoices": invoice_id}})

    claimed = await platform_db.invoices.find_one_and_update(
        {"invoice_id": invoice_id, "status": "pending"},
        {"$set": {"status": "paid", "payment_id": payment_id, "paid_at": now_iso()}})
    if claimed:
        number = await _next_number(invoice["test"])
        company = await platform_db.companies.find_one({"company_id": company_id}, {"_id": 0})
        period = (company.get("subscription") or {}).get("last_period") or {}
        fields = {"number": number}
        if period.get("invoice_id") == invoice_id:
            fields.update(period_start=period["start"], period_end=period["end"])
        await platform_db.invoices.update_one({"invoice_id": invoice_id}, {"$set": fields})
        await audit("invoice_paid", actor, company_id, {
            "invoice_id": invoice_id, "number": number, "total_paise": invoice["total_paise"], "test": invoice["test"]})
    return await platform_db.invoices.find_one({"invoice_id": invoice_id}, {"_id": 0})
