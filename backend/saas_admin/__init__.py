"""
SaaS Super Admin, at /saas-admin (API at /api/saas-admin). For Drawlead, not for customers.

Shows every SaaS product (today: Pre-Sales) and the companies that signed up for it:
owner, phone, plan, trial days left. Drawlead can change a plan, lengthen a trial,
mark a company as paid, record its payments, switch it off, and make a new password for its owner.
It also shows sales, sign-ups, renewals and cash collected (saas_admin/business.py).

It has its own logins, in its own database (saas_admin/store.py). The ERP's Super Admin
login does not open it, and a login from here opens nothing else. It never reads a
company's leads or documents: only the account records of the product, and how many
leads a company has.
"""
import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

PREFIX = "/api/saas-admin"


def install(app) -> None:
    try:
        from saas_admin import auth, business, products
        from saas_admin.store import prepare
        router = APIRouter(prefix=PREFIX, tags=["SaaS Super Admin"])
        router.include_router(auth.router)
        router.include_router(products.router)
        router.include_router(business.router)
    except Exception as e:
        logger.exception(f"SaaS Super Admin could not be loaded (the ERP is not affected): {e}")
        return
    app.include_router(router)

    async def start():
        try:
            await prepare()
        except Exception as e:
            logger.error(f"SaaS Super Admin database is not ready (the ERP is not affected): {e}")

    app.router.on_startup.append(start)
