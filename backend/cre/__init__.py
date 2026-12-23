"""
Client Relations (CRE) SaaS, at /client-relations (API at /api/client-relations).

The ERP's CRE board as a product of its own, built like Pre-Sales (backend/presale):
projects of signed customers, the payment schedule and collections, the final estimate,
pre-construction, cheques, direct transfers and additional costs, with a dashboard and
Creation, where each company designs its own workspace. Its clients follow their projects in
the Client Portal at /client-relations/portal (portal.py), with logins of their own.

  - its own logins, cookie, roles and permissions; an ERP or Pre-Sales login means nothing here
  - its own databases: one for accounts (store.py) and one for each customer company.
    The ERP's database is never read or written
  - it shares only the plumbing: the MongoDB connection, password hashing, email, and the
    plans and small helpers of Pre-Sales

The ERP already uses /cre and /api/cre for its own CRE board, so this product lives at
/client-relations. `install(app)` is the only thing the ERP calls. If this product cannot
start, the ERP still starts.
"""
import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

PREFIX = "/api/client-relations"


def build_router() -> APIRouter:
    from cre import (accounts, additions, cheques, dashboard, estimates, payments, plans, portal, precon, projects, settings, transfers,
                     workspace)

    router = APIRouter(prefix=PREFIX, tags=["Client Relations"])
    for part in (accounts, plans, settings, workspace, dashboard, projects, payments, estimates, precon, cheques, additions, transfers,
                 portal):
        router.include_router(part.router)
    return router


def install(app) -> None:
    try:
        from cre.store import prepare_platform
        router = build_router()
    except Exception as e:
        logger.exception(f"Client Relations could not be loaded (the ERP is not affected): {e}")
        return
    app.include_router(router)

    async def start():
        try:
            await prepare_platform()
            from cre.portal import prepare_portal
            await prepare_portal()
        except Exception as e:
            logger.error(f"Client Relations database is not ready (the ERP is not affected): {e}")

    app.router.on_startup.append(start)
