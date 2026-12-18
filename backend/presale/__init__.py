"""
Pre-Sales SaaS: enquiry to deal, at /pre-sale (API at /api/pre-sale).

A separate product inside the same server as the ERP:
  - its own logins, cookie, roles and permissions; an ERP login (Super Admin
    included) means nothing here, and a login from here means nothing in the ERP
  - its own databases: one for accounts (store.py) and one for each customer
    company. The ERP's database is never read or written
  - it shares only the plumbing: the MongoDB connection, password hashing, email

`install(app)` is the only thing the ERP calls. If this product cannot start, the
ERP still starts.
"""
import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

PREFIX = "/api/pre-sale"


def build_router() -> APIRouter:
    from presale import (accounts, deals, estimates, followups, lead_fields, leads, plans, proposals, quotations, reports,
                         settings, visits, workspace)

    router = APIRouter(prefix=PREFIX, tags=["Pre-Sales"])
    for part in (accounts, plans, settings, lead_fields, leads, deals, followups, visits, estimates, proposals, quotations, reports,
                 workspace):
        router.include_router(part.router)
    return router


def install(app) -> None:
    try:
        from presale.store import prepare_platform
        router = build_router()
    except Exception as e:
        logger.exception(f"Pre-Sales could not be loaded (the ERP is not affected): {e}")
        return
    app.include_router(router)

    async def start():
        try:
            await prepare_platform()
        except Exception as e:
            logger.error(f"Pre-Sales database is not ready (the ERP is not affected): {e}")

    app.router.on_startup.append(start)
