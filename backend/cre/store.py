"""
Databases and ids of Client Relations (CRE).

  platform database   customer companies, logins, sessions, password resets, public links
  cre_<random>        one database per customer company, with all its projects and money

A request only ever holds the database of its own company (Ctx.db in access.py), so a
forgotten filter cannot show one company the records of another. The time and id helpers
are the same as Pre-Sales'.
"""
import os
import re
import secrets

from core.database import client
from presale.store import IST, day_end, day_start, new_id, next_number, now, now_iso, today  # noqa: F401  (used by other modules)

PLATFORM_DB = os.environ.get("CRE_DB_NAME", "").strip() or "drawlead_cre"
COMPANY_DB = re.compile(r"^cre_[0-9a-f]{16}$")

if PLATFORM_DB in {os.environ.get("DB_NAME"), os.environ.get("PRESALE_DB_NAME") or "drawlead_presale"}:
    raise RuntimeError("CRE_DB_NAME must not be the ERP's or Pre-Sales' database")

platform = client[PLATFORM_DB]


def company_db(company: dict):
    name = company["db_name"]
    if not COMPANY_DB.match(name):
        raise RuntimeError("Not a Client Relations company database")
    return client[name]


def new_db_name() -> str:
    return f"cre_{secrets.token_hex(8)}"


async def prepare_platform():
    await platform.companies.create_index("company_id", unique=True)
    await platform.companies.create_index("db_name", unique=True)
    await platform.companies.create_index("slug", unique=True, partialFilterExpression={"slug": {"$type": "string"}})
    await platform.users.create_index("user_id", unique=True)
    for key in ("email", "login_phone"):
        await platform.users.create_index(key, unique=True, partialFilterExpression={key: {"$type": "string"}})
    await platform.users.create_index("company_id")
    await platform.sessions.create_index("token_hash", unique=True)
    await platform.sessions.create_index("user_id")
    await platform.sessions.create_index("expires_at", expireAfterSeconds=0)
    await platform.resets.create_index("token_hash", unique=True)
    await platform.resets.create_index("email")
    await platform.resets.create_index("expires_at", expireAfterSeconds=0)
    await platform.links.create_index("token", unique=True)


async def prepare_company(db):
    await db.projects.create_index("project_id", unique=True)
    await db.projects.create_index("code", unique=True)
    await db.projects.create_index([("archived", 1), ("created_at", -1)])
    for field in ("cre_id", "planner_id", "fe.status"):
        await db.projects.create_index(field)
    await db.stages.create_index("stage_id", unique=True)
    await db.stages.create_index([("project_id", 1), ("order", 1)])
    await db.stages.create_index("due_date")
    await db.receipts.create_index("receipt_id", unique=True)
    await db.receipts.create_index([("status", 1), ("at", -1)])
    for name in ("project_id", "stage_id"):
        await db.receipts.create_index(name)
    await db.cheques.create_index("cheque_id", unique=True)
    await db.cheques.create_index([("status", 1), ("cheque_date", 1)])
    for name, key in (("additions", "addition_id"), ("transfers", "dt_id")):
        await db[name].create_index(key, unique=True)
        await db[name].create_index([("status", 1), ("created_at", -1)])
        await db[name].create_index("project_id")
    await db.activities.create_index([("project_id", 1), ("at", -1)])
    await db.audit.create_index([("at", -1)])
