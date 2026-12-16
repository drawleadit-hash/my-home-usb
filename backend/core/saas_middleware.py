"""
First stop for every request in SaaS mode: find the company from the web address,
refuse it if it is unknown or suspended, and limit it when the plan has ended.

Written as plain ASGI (not BaseHTTPMiddleware) so the company set here is seen by
everything that runs later for the same request.
"""
import json
import logging
from urllib.parse import urlsplit

from core import tenancy
from core.database import platform_db
from core.subscriptions import access_state
from core.tenancy import Tenant

logger = logging.getLogger(__name__)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Work on every company address, whatever the plan state (needed to show the page).
ALWAYS_GET = ("/api/company/context", "/api/branding", "/api/branding/asset/logo", "/api/branding/asset/favicon",
              "/api/auth/setup-status")
# Work when the plan has ended, so the owner can sign in and pay.
WHEN_ENDED = ("/api/auth/login", "/api/auth/logout", "/api/auth/me", "/api/auth/forgot-password",
              "/api/auth/reset-password")
WHEN_ENDED_PREFIX = ("/api/company/billing",)


def tenant_from_company(company: dict, host: str) -> Tenant:
    return Tenant(
        company_id=company["company_id"],
        slug=company["slug"],
        name=company["name"],
        db_name=company["db_name"],
        modules=frozenset(company.get("modules") or []),
        access=access_state(company),
        host=host,
    )


async def find_company(host: str):
    slug = tenancy.slug_from_host(host)
    query = {"slug": slug} if slug else {"custom_domains": host}
    return await platform_db.companies.find_one(query, {"_id": 0})


def blocked_reason(access: str, method: str, path: str):
    """None when allowed, else (status, code, message)."""
    path = path.rstrip("/")
    if access == "full" or (method in SAFE_METHODS and path in ALWAYS_GET):
        return None
    if access == "suspended":
        return 403, "suspended", "This company account is suspended. Please contact support."
    if path in WHEN_ENDED or path.startswith(WHEN_ENDED_PREFIX):
        return None
    if access == "view_only":
        if method in SAFE_METHODS:
            return None
        return 402, "view_only", "Your plan has ended. You can view data, but not change it. Please renew."
    return 402, "locked", "Your plan has ended. Please renew to continue."


class SaasMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host_header = headers.get("host", "")
        host = tenancy.split_host(host_header)
        method, path = scope["method"], scope["path"]

        if path == "/api/health":
            await self.app(scope, receive, send)
            return

        # Another website must not be able to act with a signed-in user's cookie.
        origin = headers.get("origin")
        if method not in SAFE_METHODS and origin and urlsplit(origin).netloc.lower() != host_header.strip().lower():
            logger.warning("Blocked a cross-site request")
            await _json(send, 403, {"detail": "CSRF validation failed"})
            return

        if tenancy.is_platform_host(host):
            if path.startswith("/api/platform/") or path == "/api/company/context":
                await self.app(scope, receive, send)
            else:
                await _json(send, 404, {"detail": "Not found"})
            return

        company = await find_company(host)
        if not company or path.startswith("/api/platform"):
            await _json(send, 404, {"detail": "Company not found" if not company else "Not found",
                                    "code": "unknown_company" if not company else "not_found"})
            return

        tenant = tenant_from_company(company, host)
        blocked = blocked_reason(tenant.access, method, path)
        if blocked:
            status, code, message = blocked
            await _json(send, status, {"detail": message, "code": code})
            return

        token = tenancy.set_tenant(tenant)
        try:
            await self.app(scope, receive, send)
        finally:
            tenancy.reset_tenant(token)


async def _json(send, status: int, body: dict):
    data = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(data)).encode()),
        (b"cache-control", b"no-store"),
    ]})
    await send({"type": "http.response.body", "body": data})
