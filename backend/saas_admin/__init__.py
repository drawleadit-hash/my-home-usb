"""
Drawlead Super Admin, at /saas-admin (API at /api/saas-admin). For Drawlead, not for customers.

It handles the companies that signed up and the people in them, in every product: the ERP
(core/companies.py), Pre-Sales and Client Relations.

  places.py      where each product keeps its companies, and one company as a row
  companies.py   list, open and change companies; notes; the activity log
  people.py      the users of a company: add, change, switch off, new password, sign out
  billing.py     payments, paid periods and the numbers of the dashboard

It has its own logins, in its own database (store.py). The ERP's Super Admin login does not
open it, and a login from here opens nothing else. It never reads a company's leads, projects
or documents: only its account, its users, and how many projects or leads it has.
"""
import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

PREFIX = "/api/saas-admin"


def install(app) -> None:
    try:
        from saas_admin import auth, billing, companies, people
        from saas_admin.store import prepare
        router = APIRouter(prefix=PREFIX, tags=["Drawlead Super Admin"])
        for module in (auth, companies, people, billing):
            router.include_router(module.router)
    except Exception as e:
        logger.exception(f"Drawlead Super Admin could not be loaded (the ERP is not affected): {e}")
        return
    app.include_router(router)

    async def start():
        try:
            await prepare()
        except Exception as e:
            logger.error(f"Drawlead Super Admin database is not ready (the ERP is not affected): {e}")

    app.router.on_startup.append(start)
