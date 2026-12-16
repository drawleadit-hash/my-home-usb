"""
Platform database: companies, plans, platform admins.

A company's own data is never stored here. The platform database knows a
company's name, owner contact, products and payments, and nothing about its staff.
"""
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from pymongo.errors import DuplicateKeyError

from core.database import client, db, platform_db
from core.modules import MODULE_KEYS
from core.subscriptions import TRIAL_DAYS, access_state
from core.tenancy import RESERVED_SLUGS, SLUG_RE, Tenant, company_url, split_host, tenant_context

logger = logging.getLogger(__name__)

# Starting price list. The platform admin can change it; money is in rupees.
DEFAULT_PLANS = [
    {"module": "hr", "base_price": 999, "included_employees": 25, "extra_employee_price": 40,
     "yearly_pay_months": 10, "active": True},
]
GST_PERCENT = 18


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def prepare_platform():
    await platform_db.companies.create_index("company_id", unique=True)
    await platform_db.companies.create_index("slug", unique=True)
    await platform_db.companies.create_index("db_name", unique=True)
    await platform_db.companies.create_index("custom_domains")
    await platform_db.companies.create_index("owner_email")
    await platform_db.signups.create_index("token_hash", unique=True)
    await platform_db.signups.create_index("email")
    await platform_db.admins.create_index("email", unique=True)
    await platform_db.admin_sessions.create_index("token_hash", unique=True)
    await platform_db.invoices.create_index("invoice_id", unique=True)
    await platform_db.invoices.create_index([("company_id", 1), ("created_at", -1)])
    await platform_db.invoices.create_index("provider_order_id")
    await platform_db.audit.create_index([("at", -1)])
    for plan in DEFAULT_PLANS:
        await platform_db.plans.update_one(
            {"module": plan["module"]}, {"$setOnInsert": {**plan, "updated_at": now_iso()}}, upsert=True)


async def audit(action: str, actor: str, company_id: Optional[str] = None, details: Optional[dict] = None):
    await platform_db.audit.insert_one({
        "action": action, "actor": actor, "company_id": company_id, "details": details or {}, "at": now_iso()})


def tenant_for(company: dict) -> Tenant:
    """The company as code outside a web request sees it."""
    host = split_host(company_url(company["slug"]).split("://", 1)[1])
    return Tenant(company_id=company["company_id"], slug=company["slug"], name=company["name"],
                  db_name=company["db_name"], modules=frozenset(company.get("modules") or []),
                  access=access_state(company), host=host)


async def for_each_company(work, any_module: Iterable[str] = (), full_access_only: bool = False):
    """Run `work()` once per active company. One company failing does not stop the others."""
    query = {"status": "active"}
    wanted = list(any_module)
    if wanted:
        query["modules"] = {"$in": wanted}
    async for company in platform_db.companies.find(query, {"_id": 0}):
        tenant = tenant_for(company)
        if full_access_only and tenant.access != "full":
            continue
        try:
            with tenant_context(tenant):
                await work()
        except Exception as e:
            logger.error(f"Background work failed for company {company['company_id']}: {e}")


# ==================== Creating a company ====================

def slug_problem(slug: str) -> Optional[str]:
    """None when the address may be used, else the reason in plain words."""
    if not SLUG_RE.match(slug or "") or "--" in (slug or ""):
        return "Use 3 to 30 small letters, numbers or dashes."
    if slug in RESERVED_SLUGS:
        return "This address is reserved. Please choose another."
    return None


async def slug_taken(slug: str) -> bool:
    return bool(await platform_db.companies.find_one({"slug": slug}, {"_id": 1}))


class SlugTaken(Exception):
    pass


async def create_company(*, name: str, slug: str, owner_name: str, owner_email: str, owner_phone: str,
                         password_hash: str, modules: Iterable[str] = ("hr",), trial_days: int = TRIAL_DAYS,
                         created_by: str = "signup") -> dict:
    """Make the company record and its own database, with the owner's login."""
    modules = [m for m in MODULE_KEYS if m in set(modules)]
    key = secrets.token_hex(8)
    now = datetime.now(timezone.utc)
    company = {
        "company_id": f"cmp_{key}",
        "slug": slug,
        "name": name,
        "db_name": f"co_{key}",
        "status": "creating",
        "modules": modules,
        "custom_domains": [],
        "owner_name": owner_name,
        "owner_email": owner_email,
        "owner_phone": owner_phone,
        "subscription": {
            "trial_ends_at": (now + timedelta(days=trial_days)).isoformat(),
            "paid_until": None, "cycle": None, "complimentary": False,
        },
        "created_at": now.isoformat(),
        "created_by": created_by,
    }
    try:
        await platform_db.companies.insert_one(dict(company))
    except DuplicateKeyError:
        raise SlugTaken(slug)

    try:
        with tenant_context(tenant_for(company)):
            await _fill_new_company(company, password_hash)
        await platform_db.companies.update_one({"company_id": company["company_id"]}, {"$set": {"status": "active"}})
    except Exception:
        # Undo only what this call just made: a random, never-used database name.
        await client.drop_database(company["db_name"])
        await platform_db.companies.delete_one({"company_id": company["company_id"], "status": "creating"})
        raise
    company["status"] = "active"
    await audit("company_created", created_by, company["company_id"], {"name": name, "slug": slug, "modules": modules})
    return company


async def _fill_new_company(company: dict, password_hash: str):
    from core.company_init import prepare_company_database
    from hr_engine.settings import new_company_settings

    await prepare_company_database()
    now = now_iso()
    await db.users.insert_one({
        "user_id": f"user_{uuid.uuid4().hex[:12]}",
        "email": company["owner_email"],
        "name": company["owner_name"],
        "phone": company["owner_phone"],
        "role": "super_admin",
        "password_hash": password_hash,
        "is_active": True,
        "status": "active",
        "created_at": now,
    })
    await db.app_settings.insert_one({"setting_key": "company_info", "company_name": company["name"],
                                      "admin_email": company["owner_email"], "setup_at": now})
    await db.branding_settings.insert_one({"_id": "branding_settings_singleton", "app_name": company["name"],
                                           "logo_version": 0, "favicon_version": 0, "updated_at": now})
    if "hr" in company["modules"]:
        await db.hr_settings.insert_one(new_company_settings(company["name"]))


async def set_company_modules(company_id: str, modules: Iterable[str], actor: str) -> dict:
    modules = [m for m in MODULE_KEYS if m in set(modules)]
    before = await platform_db.companies.find_one_and_update(
        {"company_id": company_id}, {"$set": {"modules": modules, "updated_at": now_iso()}})
    company = await platform_db.companies.find_one({"company_id": company_id}, {"_id": 0})
    if set(modules) - set((before or {}).get("modules") or []):
        from core.company_init import prepare_company_database
        from hr_engine.settings import new_company_settings
        with tenant_context(tenant_for(company)):
            await prepare_company_database()
            if "hr" in modules and not await db.hr_settings.find_one({"settings_id": "hr_global"}, {"_id": 1}):
                await db.hr_settings.insert_one(new_company_settings(company["name"]))
    await audit("modules_changed", actor, company_id, {"before": (before or {}).get("modules"), "after": modules})
    return company


async def count_active_employees(company: dict) -> int:
    """A number only: the platform never reads staff records."""
    return await client[company["db_name"]].staff.count_documents({"status": "active"})
