"""
Public pages on the platform address: prices, sign-up, email check, and the
payment service's own messages (webhook).
"""
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from core.billing import settle_invoice
from core.database import platform_db
from core.mailer import clean_email, email_page, send_email
from core.modules import MODULES
from core.platform import GST_PERCENT, SlugTaken, create_company, now_iso, slug_problem, slug_taken
from core.subscriptions import TRIAL_DAYS
from core.tenancy import company_url, platform_url
from routes.auth import _real_client_ip as client_ip, hash_password
from security import rate_limiter

logger = logging.getLogger(__name__)
router = APIRouter()

PRODUCT = "Drawlead"
SIGNUP_HOURS = 24


def limit(key: str, times: int, seconds: int):
    if not rate_limiter.check_rate_limit(key, times, seconds):
        raise HTTPException(status_code=429, detail="Too many tries. Please wait a few minutes.")


def check_password_rules(password: str):
    if len(password) < 8 or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise HTTPException(status_code=400, detail="Use a password of 8 or more characters with letters and numbers.")


@router.get("/platform/plans")
async def public_plans():
    plans = {p["module"]: p async for p in platform_db.plans.find({}, {"_id": 0})}
    products = []
    for module in MODULES:
        plan = plans.get(module["key"])
        ready = bool(module["available"] and plan and plan.get("active"))
        products.append({**module, "available": ready, "plan": {
            k: plan[k] for k in ("base_price", "included_employees", "extra_employee_price", "yearly_pay_months")
        } if ready else None})
    return {"products": products, "trial_days": TRIAL_DAYS, "gst_percent": GST_PERCENT}


@router.get("/platform/address-check")
async def address_check(slug: str, request: Request):
    limit(f"slug:{client_ip(request)}", 60, 60)
    slug = slug.strip().lower()
    problem = slug_problem(slug) or ("This address is already used." if await slug_taken(slug) else None)
    return {"slug": slug, "ok": problem is None, "problem": problem}


class SignupRequest(BaseModel):
    company_name: str = Field(..., min_length=2, max_length=80)
    slug: str = Field(..., max_length=40)
    owner_name: str = Field(..., min_length=2, max_length=80)
    email: str = Field(..., max_length=200)
    phone: str = Field("", max_length=20)
    password: str = Field(..., max_length=72)


@router.post("/platform/signup")
async def signup(data: SignupRequest, request: Request):
    limit(f"signup:{client_ip(request)}", 10, 3600)
    slug = data.slug.strip().lower()
    problem = slug_problem(slug)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if await slug_taken(slug):
        raise HTTPException(status_code=409, detail="This address is already used.")
    email = clean_email(data.email)
    check_password_rules(data.password)
    limit(f"signup-mail:{email}", 5, 3600)

    existing = await platform_db.companies.find({"owner_email": email}, {"_id": 0, "name": 1, "slug": 1}).to_list(20)
    if existing:
        # Same answer on screen as for a new email, so nobody can test who is a customer.
        links = "".join(f'<li><a href="{company_url(c["slug"])}">{escape(c["name"])}</a></li>' for c in existing)
        await send_email(email, f"You already have a {PRODUCT} account", email_page(
            PRODUCT, "You already have an account", f"<p>Sign in here:</p><ul>{links}</ul>"
            "<p>If you did not ask for this, you can ignore this email.</p>"))
        return {"sent": True}

    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    await platform_db.signups.delete_many({"email": email, "status": "pending"})
    await platform_db.signups.insert_one({
        "token_hash": hashlib.sha256(token.encode()).hexdigest(),
        "email": email, "company_name": data.company_name.strip(), "slug": slug,
        "owner_name": data.owner_name.strip(), "phone": data.phone.strip(),
        "password_hash": hash_password(data.password), "status": "pending",
        "created_at": now.isoformat(), "expires_at": (now + timedelta(hours=SIGNUP_HOURS)).isoformat(),
    })
    sent = await send_email(email, f"Confirm your email for {PRODUCT}", email_page(
        PRODUCT, "Confirm your email",
        f"<p>Hello {escape(data.owner_name.strip())},</p><p>Press the button to open your "
        f"{TRIAL_DAYS}-day free trial for <b>{escape(data.company_name.strip())}</b>. The link works for {SIGNUP_HOURS} hours.</p>",
        "Confirm and start", f"{platform_url()}/verify?token={token}"))
    if not sent:
        raise HTTPException(status_code=503, detail="We could not send the email. Please try again later.")
    return {"sent": True}


class VerifyRequest(BaseModel):
    token: str = Field(..., max_length=200)
    slug: Optional[str] = Field(None, max_length=40)


@router.post("/platform/signup/verify")
async def verify_signup(data: VerifyRequest, request: Request):
    limit(f"verify:{client_ip(request)}", 30, 600)
    token_hash = hashlib.sha256(data.token.encode()).hexdigest()
    found = await platform_db.signups.find_one({"token_hash": token_hash}, {"_id": 0})
    if found and found["status"] == "done":
        return {"company_url": company_url(found["slug"]), "email": found["email"]}
    if not found or found["expires_at"] < now_iso():
        raise HTTPException(status_code=400, detail="This link is not valid any more. Please sign up again.")
    slug = (data.slug or found["slug"]).strip().lower()
    if slug_problem(slug):
        raise HTTPException(status_code=400, detail=slug_problem(slug))

    # Only one request may create the company, even if the link is pressed twice.
    claimed = await platform_db.signups.find_one_and_update(
        {"token_hash": token_hash, "status": "pending"}, {"$set": {"status": "creating", "slug": slug}},
        return_document=ReturnDocument.AFTER)
    if not claimed:
        raise HTTPException(status_code=409, detail="Your account is being created. Please wait a moment and try again.")
    try:
        company = await create_company(
            name=claimed["company_name"], slug=slug, owner_name=claimed["owner_name"], owner_email=claimed["email"],
            owner_phone=claimed["phone"], password_hash=claimed["password_hash"], modules=("hr",))
    except SlugTaken:
        await platform_db.signups.update_one({"token_hash": token_hash}, {"$set": {"status": "pending"}})
        raise HTTPException(status_code=409, detail={"code": "address_taken",
                                                     "message": "This address was just taken. Please choose another."})
    except Exception as e:
        logger.error(f"Could not create company: {e}", exc_info=True)
        await platform_db.signups.update_one({"token_hash": token_hash}, {"$set": {"status": "pending"}})
        raise HTTPException(status_code=500, detail="Could not create your account. Please try again.")
    await platform_db.signups.update_one(
        {"token_hash": token_hash},
        {"$set": {"status": "done", "company_id": company["company_id"]}, "$unset": {"password_hash": ""}})
    url = company_url(slug)
    await send_email(claimed["email"], f"Welcome to {PRODUCT}", email_page(
        PRODUCT, "Your account is ready",
        f"<p>This is your company's own address. Keep it safe and share it with your staff:</p><p><b>{escape(url)}</b></p>",
        "Sign in", f"{url}/login"))
    return {"company_url": url, "email": claimed["email"]}


class FindCompany(BaseModel):
    email: str = Field(..., max_length=200)


@router.post("/platform/find-company")
async def find_company_address(data: FindCompany, request: Request):
    """Owner forgot the company address: it is sent by email, never shown here."""
    limit(f"find:{client_ip(request)}", 10, 3600)
    email = data.email.strip().lower()
    companies = await platform_db.companies.find({"owner_email": email}, {"_id": 0, "name": 1, "slug": 1}).to_list(20)
    if companies:
        links = "".join(f'<li><a href="{company_url(c["slug"])}">{escape(c["name"])}</a></li>' for c in companies)
        await send_email(email, f"Your {PRODUCT} address", email_page(PRODUCT, "Your company address", f"<ul>{links}</ul>"))
    return {"sent": True}


@router.post("/platform/webhooks/razorpay")
async def razorpay_webhook(request: Request):
    """Razorpay tells us about a payment even if the customer closed the page."""
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    body = await request.body()
    signature = request.headers.get("x-razorpay-signature", "")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Bad signature")
    event = json.loads(body)
    if event.get("event") == "payment.captured":
        payment = event["payload"]["payment"]["entity"]
        invoice = await platform_db.invoices.find_one(
            {"provider": "razorpay", "provider_order_id": payment.get("order_id")}, {"_id": 0})
        if invoice and payment.get("amount") == invoice["total_paise"]:
            await settle_invoice(invoice, payment["id"], "razorpay")
    return {"ok": True}
