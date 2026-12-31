"""Where each product keeps its companies and their users, and one company as a row of the list.

The ERP's companies each have their users in their own database. Pre-Sales and Client Relations
keep the users of all their companies together, in the database with the company records."""
import asyncio
import re
from typing import Literal, Optional

from fastapi import HTTPException

from core.companies import COMPANY_DB as ERP_COMPANY_DB, company_state, platform as erp_platform
from core.database import client
from cre.store import company_db as cre_company_db, platform as cre_platform
from presale.plans import plan_state, public_plans
from presale.store import company_db as presale_company_db, platform as presale_platform

Product = Literal["erp", "pre-sale", "cre"]
STATES = ("choose", "trial", "trial_over", "paid", "none", "off")


def erp_company_db(company: dict):
    if not ERP_COMPANY_DB.match(company["db_name"]):
        raise RuntimeError("Not a company database")
    return client[company["db_name"]]


class Place:
    def __init__(self, key, name, platform, company_db, address, unit, owner_role):
        self.key, self.name, self.platform, self.company_db = key, name, platform, company_db
        self.address, self.unit, self.owner_role = address, unit, owner_role
        self.is_erp = key == "erp"

    @property
    def plans(self) -> list:
        """An ERP company has no plan to choose: it is on trial or paid."""
        return [] if self.is_erp else public_plans()

    def plan(self, company: dict) -> dict:
        if not self.is_erp:
            return plan_state(company)
        state = company_state({**company, "status": "active"})
        return {"key": "erp", "name": "Full ERP", "price": None, "users": None, "status": state["status"],
                "trial_ends_at": company.get("trial_ends_at"), "days_left": state["days_left"]}

    def state(self, company: dict) -> str:
        return "off" if company.get("status") != "active" else self.plan(company)["status"]

    def users(self, company: dict) -> tuple:
        """(collection, filter) of the company's users. To read only: people.py writes."""
        if self.is_erp:
            return erp_company_db(company).users, {}
        return self.platform.users, {"company_id": company["company_id"]}


PLACES = {p.key: p for p in (
    Place("erp", "Construction ERP", erp_platform, erp_company_db, "/login", "projects", "super_admin"),
    Place("pre-sale", "Pre-Sales", presale_platform, presale_company_db, "/pre-sale", "leads", "business_owner"),
    Place("cre", "Client Relations", cre_platform, cre_company_db, "/client-relations", "projects", "business_owner"),
)}


async def in_batches(work, items: list, size: int = 20) -> list:
    """`work(item)` for every item, `size` at a time: each ERP company is a database of its own."""
    out = []
    for i in range(0, len(items), size):
        out += await asyncio.gather(*(work(item) for item in items[i:i + size]))
    return out


def pattern(text: str) -> str:
    """Finds the text anywhere, and a phone number however its digits are grouped."""
    text = text.strip()
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 5 and re.fullmatch(r"[\d\s()+-]+", text):
        return r"\D*".join(digits[-10:])
    return re.escape(text)


async def find_companies(place: Place, text: str = "") -> list:
    """The company records whose name, address or user matches."""
    query = {}
    if text.strip():
        words = pattern(text)
        match = {"$regex": words, "$options": "i"}
        if place.is_erp:
            keys = await place.platform.logins.distinct("key", {"login": {"$regex": f"^(email|phone):.*{words}", "$options": "i"}})
            query = {"$or": [{"name": match}, {"key": {"$in": keys}}]}
        else:
            ids = await place.platform.users.distinct("company_id", {"$or": [{f: match} for f in ("name", "phone", "email")]})
            query = {"$or": [{"name": match}, {"slug": match}, {"company_id": {"$in": ids}}]}
    return await place.platform.companies.find(query, {"_id": 0}).to_list(None)


async def get_company(place: Place, company_id: str) -> dict:
    company = await place.platform.companies.find_one({"company_id": company_id}, {"_id": 0})
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


async def last_sign_in(place: Place, company: dict) -> Optional[str]:
    if place.is_erp:
        found = await erp_company_db(company).audit_logs.find_one({"action": "login"}, {"timestamp": 1}, sort=[("_id", -1)])
        return (found or {}).get("timestamp")
    found = await place.platform.users.find_one({"company_id": company["company_id"], "last_login_at": {"$type": "string"}},
                                                {"last_login_at": 1}, sort=[("last_login_at", -1)])
    return (found or {}).get("last_login_at")


async def row(place: Place, company: dict) -> dict:
    users, mine = place.users(company)
    owner = await users.find_one({**mine, "role": place.owner_role}, {"_id": 0, "name": 1, "phone": 1, "email": 1},
                                 sort=[("created_at", 1)]) or {}
    slug = company.get("slug") or ""
    return {
        "company_id": company["company_id"], "name": company["name"], "product": place.key, "product_name": place.name,
        "address": f"{place.address}/{slug}" if slug else place.address,
        "owner": {k: owner.get(k) for k in ("name", "phone", "email")},
        "plan": place.plan(company), "state": place.state(company), "active": company.get("status") == "active",
        "source": company.get("source", "manual"), "created_at": company.get("created_at"),
        "users": await users.count_documents(mine),
        "active_users": await users.count_documents({**mine, "is_active": {"$ne": False}}),
        "unit": place.unit, "items": await place.company_db(company)[place.unit].estimated_document_count(),
        "last_login_at": await last_sign_in(place, company),
        "paid_at": company.get("paid_at"), "paid_until": company.get("paid_until"),
    }
