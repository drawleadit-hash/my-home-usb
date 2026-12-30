"""The companies of the ERP (core/companies.py) in SaaS Super Admin. They have a free trial but no plan
or price: Drawlead marks a company as paid. Their people live in the company's own database."""
import re

from fastapi import HTTPException

from core.companies import company_scope, company_state, platform
from core.database import client, db as company_data
from presale.accounts import easy_password, hashed

NAME = "Full ERP"


def is_erp(company: dict) -> bool:
    return company.get("db_name", "").startswith("erp_")


def plan(company: dict) -> dict:
    """The same shape as presale.plans.plan_state."""
    state = company_state({**company, "status": "active"})
    return {"key": "erp", "name": NAME, "price": None, "users": None, "status": state["status"],
            "trial_ends_at": company.get("trial_ends_at"), "days_left": state["days_left"]}


async def row(company: dict) -> dict:
    data = client[company["db_name"]]
    owner = await data.users.find_one({"role": "super_admin"}, {"_id": 0, "name": 1, "phone": 1, "email": 1}, sort=[("created_at", 1)]) or {}
    last = await data.user_sessions.find_one({}, {"_id": 0, "created_at": 1}, sort=[("_id", -1)]) or {}
    projects = await data.projects.estimated_document_count()
    return {
        "company_id": company["company_id"], "name": company["name"], "slug": "", "product": "erp", "address": "/login",
        "owner": {k: owner.get(k) for k in ("name", "phone", "email")}, "plan": plan(company),
        "state": company_state(company)["status"], "active": company.get("status") == "active", "source": company.get("source", "signup"),
        "created_at": company.get("created_at"), "logins": await data.users.count_documents({"is_active": {"$ne": False}}),
        "last_login_at": last.get("created_at"), "projects": projects, "items": projects,
        "paid_at": company.get("paid_at"), "paid_until": company.get("paid_until"),
    }


async def find(text: str) -> list:
    query = {}
    if text:
        pattern = {"$regex": re.escape(text), "$options": "i"}
        keys = await platform.logins.distinct("key", {"login": pattern})
        query = {"$or": [{"name": pattern}, {"key": {"$in": keys}}]}
    return await platform.companies.find(query, {"_id": 0}).sort("created_at", -1).limit(500).to_list(500)


async def sign_everyone_out(company: dict):
    await client[company["db_name"]].user_sessions.delete_many({})


async def owner_password(company: dict) -> dict:
    """A new password for the company's first Super Admin, shown once."""
    with company_scope(company):
        owner = await company_data.users.find_one({"role": "super_admin", "is_active": {"$ne": False}}, sort=[("created_at", 1)])
        if not owner:
            raise HTTPException(status_code=404, detail="This company has no active Super Admin")
        password = easy_password()
        await company_data.users.update_one({"user_id": owner["user_id"]}, {"$set": {"password_hash": await hashed(password)}})
        await company_data.user_sessions.delete_many({"user_id": owner["user_id"]})
    return {"name": owner["name"], "login": owner.get("email") or owner.get("phone"), "password": password}
