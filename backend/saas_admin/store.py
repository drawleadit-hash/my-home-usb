"""The admins of Drawlead Super Admin, their sessions, payments, notes, and the record of what they changed."""
import os
import uuid
from datetime import datetime, timezone

from core.database import client

DB_NAME = os.environ.get("SAAS_ADMIN_DB_NAME", "").strip() or "drawlead_saas_admin"

if DB_NAME in (os.environ.get("DB_NAME"), os.environ.get("PRESALE_DB_NAME", "").strip() or "drawlead_presale"):
    raise RuntimeError("SAAS_ADMIN_DB_NAME must be a database of its own")

db = client[DB_NAME]


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id(kind: str) -> str:
    return f"{kind}_{uuid.uuid4().hex[:16]}"


async def prepare():
    await db.admins.create_index("admin_id", unique=True)
    await db.admins.create_index("email", unique=True)
    await db.sessions.create_index("token_hash", unique=True)
    await db.sessions.create_index("admin_id")
    await db.sessions.create_index("expires_at", expireAfterSeconds=0)
    await db.audit.create_index([("at", -1)])
    for name in ("audit", "notes"):
        await db[name].create_index([("company_id", 1), ("at", -1)])
    await db.payments.create_index("payment_id", unique=True)
    await db.payments.create_index([("company_id", 1), ("paid_on", 1)])


async def audit(admin: dict, action: str, product: str, company_id: str, text: str, details: dict = None):
    await db.audit.insert_one({"audit_id": new_id("aud"), "at": now().isoformat(), "admin_id": admin["admin_id"],
                               "admin_name": admin["name"], "action": action, "product": product,
                               "company_id": company_id, "text": text, "details": details or {}})
