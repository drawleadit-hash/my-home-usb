"""
Which company does this request belong to?

Two ways to run the same code:

  SAAS_MODE off (default)  One company, one database (DB_NAME). This is how the
                           MyHomeUSB site runs today, and nothing changes for it.
  SAAS_MODE on             Many companies. Every request is matched to a company by
                           its web address (acme.app.example.com -> "acme") and all
                           database and file access goes to that company only.

The current company lives in a ContextVar, so code started by a request
(asyncio tasks, thread-pool calls) stays with the same company.

Rule: in SaaS mode, code with no company set must fail. It must never fall back
to some default database.
"""
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Optional

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")


def _flag(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


SAAS_MODE = _flag("SAAS_MODE")
IS_PRODUCTION = os.environ.get("APP_ENV", "development").strip().lower() == "production"

# Company sites are <slug>.<base domain>; the base domain itself is the platform
# site (sign-up and the platform admin panel).
BASE_DOMAIN = os.environ.get("SAAS_BASE_DOMAIN", "localhost").strip().lower()
URL_SCHEME = os.environ.get("SAAS_URL_SCHEME", "https" if IS_PRODUCTION else "http").strip().lower()
# Only for local testing, e.g. "8001". Empty on a real server.
URL_PORT = os.environ.get("SAAS_URL_PORT", "").strip()

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
RESERVED_SLUGS = frozenset({
    "www", "app", "api", "admin", "platform", "mail", "smtp", "ftp", "ns1", "ns2", "static", "assets",
    "cdn", "help", "support", "status", "blog", "docs", "billing", "login", "signup", "construction",
    "demo", "test", "staging", "dev", "drawlead", "root", "null", "undefined",
})


class NoCompanyError(RuntimeError):
    """Company data was used without knowing which company it is for."""


@dataclass(frozen=True)
class Tenant:
    company_id: str
    slug: str
    name: str
    db_name: str
    modules: FrozenSet[str] = field(default_factory=frozenset)
    # full | view_only | locked | suspended  (see core/subscriptions.py)
    access: str = "full"
    host: str = ""


_current: ContextVar[Optional[Tenant]] = ContextVar("current_tenant", default=None)


def get_tenant() -> Optional[Tenant]:
    return _current.get()


def require_tenant() -> Tenant:
    tenant = _current.get()
    if tenant is None:
        raise NoCompanyError("No company is set for this request")
    return tenant


def set_tenant(tenant: Optional[Tenant]):
    return _current.set(tenant)


def reset_tenant(token) -> None:
    _current.reset(token)


@contextmanager
def tenant_context(tenant: Tenant):
    """Run a block of code as one company (start-up work, background jobs)."""
    token = _current.set(tenant)
    try:
        yield tenant
    finally:
        _current.reset(token)


def split_host(host_header: str) -> str:
    """'Acme.Example.com:8001' -> 'acme.example.com'"""
    return (host_header or "").strip().lower().rsplit(":", 1)[0].rstrip(".")


def slug_from_host(host: str) -> Optional[str]:
    """The company part of a host name, or None when it is not <slug>.<base>."""
    suffix = "." + BASE_DOMAIN
    if not host.endswith(suffix):
        return None
    slug = host[: -len(suffix)]
    return slug if SLUG_RE.match(slug) else None


def is_platform_host(host: str) -> bool:
    return host in (BASE_DOMAIN, "www." + BASE_DOMAIN)


def _origin(host: str) -> str:
    port = f":{URL_PORT}" if URL_PORT else ""
    return f"{URL_SCHEME}://{host}{port}"


def company_url(slug: str) -> str:
    return _origin(f"{slug}.{BASE_DOMAIN}")


def platform_url() -> str:
    return _origin(BASE_DOMAIN)


_LEGACY_FRONTEND_URL = "https://crm-onboard-flow.preview.emergentagent.com"


def app_url() -> str:
    """Web address to put in emails and share links for the current company."""
    tenant = _current.get()
    if tenant:
        return _origin(tenant.host) if tenant.host else company_url(tenant.slug)
    return os.environ.get("FRONTEND_URL", _LEGACY_FRONTEND_URL)


def brand_name() -> str:
    """Name shown in emails: the customer's own company name."""
    tenant = _current.get()
    return tenant.name if tenant else "ConstructionOS"


def platform_secret() -> str:
    """Server secret for signing. SaaS mode refuses to start without a real one."""
    secret = os.environ.get("SECRET_KEY", "")
    if SAAS_MODE and len(secret) < 32:
        raise RuntimeError("SAAS_MODE needs SECRET_KEY (32 or more characters) in backend/.env")
    return secret


def link_signing_key(legacy_default: str) -> bytes:
    """Key for public share links. In SaaS mode each company gets its own key, so
    a link made by one company is never valid for another."""
    if SAAS_MODE:
        import hashlib
        import hmac
        return hmac.new(platform_secret().encode(), require_tenant().company_id.encode(), hashlib.sha256).digest()
    return (os.environ.get("JWT_SECRET") or os.environ.get("SECRET_KEY") or legacy_default).encode()


def cookie_options() -> dict:
    """Session cookie flags. Cookies are never shared between company addresses."""
    if SAAS_MODE:
        return {"httponly": True, "secure": URL_SCHEME == "https", "samesite": "lax", "path": "/"}
    return {"httponly": True, "secure": True, "samesite": "none", "path": "/"}
