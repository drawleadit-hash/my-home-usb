"""
Databases, ids and the record of who did what.

  platform database   customer companies, logins, sessions, sign-ups
  ps_<random>         one database per customer company, with all its business data

A request only ever holds the database of its own company (Ctx.db in access.py), so
a forgotten filter cannot show one company the records of another.
"""
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from pymongo import ReturnDocument

from core.database import client

PLATFORM_DB = os.environ.get("PRESALE_DB_NAME", "").strip() or "drawlead_presale"
COMPANY_DB = re.compile(r"^ps_[0-9a-f]{16}$")
IST = timezone(timedelta(hours=5, minutes=30))

if PLATFORM_DB == os.environ.get("DB_NAME"):
    raise RuntimeError("PRESALE_DB_NAME must not be the ERP's database (DB_NAME)")

platform = client[PLATFORM_DB]


def company_db(company: dict):
    name = company["db_name"]
    if not COMPANY_DB.match(name):
        raise RuntimeError("Not a Pre-Sales company database")
    return client[name]


def file_store(db) -> AsyncIOMotorGridFSBucket:
    return AsyncIOMotorGridFSBucket(db)


def now() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return now().isoformat()


def today() -> str:
    """Today's date in India, as 2026-12-17."""
    return now().astimezone(IST).date().isoformat()


def day_start(day: str) -> str:
    """The moment an Indian date starts, in the form moments are stored in."""
    return datetime.fromisoformat(day).replace(tzinfo=IST).astimezone(timezone.utc).isoformat()


def day_end(day: str) -> str:
    """The moment the next Indian date starts."""
    return (datetime.fromisoformat(day).replace(tzinfo=IST) + timedelta(days=1)).astimezone(timezone.utc).isoformat()


def new_id(kind: str) -> str:
    return f"{kind}_{uuid.uuid4().hex[:16]}"


def new_db_name() -> str:
    return f"ps_{secrets.token_hex(8)}"


async def next_number(db, prefix: str) -> str:
    """LD-0001, LD-0002, ... Two people saving together never get the same number."""
    doc = await db.counters.find_one_and_update(
        {"_id": prefix}, {"$inc": {"seq": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    return f"{prefix}-{doc['seq']:04d}"


async def prepare_platform():
    await platform.companies.create_index("company_id", unique=True)
    await platform.companies.create_index("db_name", unique=True)
    await platform.users.create_index("user_id", unique=True)
    # An owner who signed up with a phone number may have no email: emails and sign-up
    # phone numbers are each unique only where they are given.
    old = (await platform.users.index_information()).get("email_1")
    if old and "partialFilterExpression" not in old:
        await platform.users.drop_index("email_1")
    for key in ("email", "login_phone"):
        await platform.users.create_index(key, unique=True, partialFilterExpression={key: {"$type": "string"}})
    await platform.users.create_index("company_id")
    await platform.sessions.create_index("token_hash", unique=True)
    await platform.sessions.create_index("user_id")
    await platform.sessions.create_index("expires_at", expireAfterSeconds=0)
    await platform.resets.create_index("token_hash", unique=True)
    await platform.resets.create_index("email")
    await platform.resets.create_index("expires_at", expireAfterSeconds=0)
    await platform.companies.create_index("slug", unique=True, partialFilterExpression={"slug": {"$type": "string"}})
    from presale.plans import give_addresses
    await give_addresses()


async def prepare_company(db):
    await db.leads.create_index("lead_id", unique=True)
    await db.leads.create_index([("archived", 1), ("created_at", -1)])
    await db.leads.create_index([("archived", 1), ("stage", 1)])
    for field in ("owner_id", "estimator_id", "visit_user_ids", "phone_key"):
        await db.leads.create_index(field)
    for name, key in (("estimates", "estimate_id"), ("proposals", "proposal_id"), ("quotations", "quotation_id"),
                      ("visits", "visit_id"), ("followups", "followup_id")):
        await db[name].create_index(key, unique=True)
        await db[name].create_index("lead_id")
    for name in ("estimates", "proposals", "quotations"):
        await db[name].create_index([("group_id", 1), ("version", 1)], unique=True)
    await db.followups.create_index([("status", 1), ("due_at", 1)])
    await db.visits.create_index([("status", 1), ("scheduled_at", 1)])
    await db.activities.create_index([("lead_id", 1), ("at", -1)])
    await db.audit.create_index([("at", -1)])
    await db.rates.create_index("rate_id", unique=True)
    await db.rates.create_index("code", unique=True)
