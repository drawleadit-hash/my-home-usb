"""
The 11 products, and which API belongs to which product.

The check runs on every API call (a dependency on the whole app), so a product a
company has not bought is blocked here even if someone calls the API directly.

Anything not listed below needs ALL products. A forgotten endpoint is therefore
closed to a small customer, not open. Each product's endpoints are added to
ROUTE_MODULES when that product is built.
"""
from typing import FrozenSet, Optional, Tuple

from fastapi import HTTPException, Request

from core.tenancy import SAAS_MODE, get_tenant

# key, name shown to customers, ready to sell
MODULES = [
    {"key": "hr", "name": "HR", "description": "Attendance, leave and payroll", "available": True},
    {"key": "sales_crm", "name": "Sales CRM", "description": "Pre-sales and sales", "available": False},
    {"key": "marketing", "name": "Marketing", "description": "Leads and lead distribution", "available": False},
    {"key": "procurement", "name": "Procurement and vendors", "description": "Orders and vendors", "available": False},
    {"key": "accounts", "name": "Accounts", "description": "Cashbook, cheques, income, expenses", "available": False},
    {"key": "planning", "name": "Planning and estimates", "description": "Estimates and planning", "available": False},
    {"key": "projects", "name": "Project management", "description": "Project tracking", "available": False},
    {"key": "site_engineer", "name": "Site engineer", "description": "Site work and daily reports", "available": False},
    {"key": "quality", "name": "Quality check", "description": "Site quality checks", "available": False},
    {"key": "architect", "name": "Architect", "description": "Drawings and design", "available": False},
    {"key": "client_relations", "name": "Client relations", "description": "Client desk and client portal", "available": False},
]
MODULE_KEYS: Tuple[str, ...] = tuple(m["key"] for m in MODULES)
ALL_MODULES: FrozenSet[str] = frozenset(MODULE_KEYS)
MODULE_NAMES = {m["key"]: m["name"] for m in MODULES}

CORE = "core"  # every company, whatever it bought

# Longest matching prefix wins. A prefix matches whole path parts only, so "/hr"
# covers "/hr/staff" but not "/hrx".
ROUTE_MODULES = {
    "/auth": CORE,
    "/branding": CORE,
    "/admin/branding": CORE,
    "/notifications": CORE,
    "/company": CORE,
    "/platform": CORE,  # only reachable on the platform address, see core/saas_middleware.py
    "/health": CORE,
    "/hr": "hr",
}

# Roles a company may give its people, by product. Owner and Employee always exist.
ROLE_MODULES = {
    "super_admin": CORE,
    "employee": CORE,
    "hr": "hr",
    "pre_sales": "sales_crm",
    "sales": "sales_crm",
    "marketing_head": "marketing",
    "procurement": "procurement",
    "vendor": "procurement",
    "accountant": "accounts",
    "planning": "planning",
    "planning_person": "planning",
    "general_manager": "projects",
    "project_manager": "projects",
    "associate_pm": "projects",
    "sr_site_engineer": "site_engineer",
    "site_engineer": "site_engineer",
    "quality_check": "quality",
    "architect": "architect",
    "super_architect": "architect",
    "cre": "client_relations",
    "client": "client_relations",
}


def module_for_path(path: str) -> Optional[str]:
    """The product an API path belongs to, CORE, or None when not listed."""
    if path.startswith("/api/"):
        path = path[4:]
    parts = path.rstrip("/").split("/")
    for end in range(len(parts), 1, -1):
        found = ROUTE_MODULES.get("/".join(parts[:end]))
        if found:
            return found
    return None


def company_has_path(modules: FrozenSet[str], path: str) -> bool:
    module = module_for_path(path)
    if module == CORE:
        return True
    if module is None:
        return ALL_MODULES <= modules
    return module in modules


async def enforce_module_access(request: Request) -> None:
    """Runs before every endpoint."""
    if not SAAS_MODE:
        return
    tenant = get_tenant()
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    if tenant is None:
        # The middleware only lets platform paths through without a company.
        if module_for_path(path) == CORE:
            return
        raise HTTPException(status_code=404, detail="Not found")
    if not company_has_path(tenant.modules, path):
        module = module_for_path(path)
        name = MODULE_NAMES.get(module)
        raise HTTPException(
            status_code=403,
            detail=f"{name} is not in your company's plan." if name else "This is not in your company's plan.",
        )


def assignable_roles() -> Optional[FrozenSet[str]]:
    """Roles the current company may use, or None for no limit (SAAS_MODE off)."""
    tenant = get_tenant()
    if tenant is None:
        return None
    return frozenset(r for r, m in ROLE_MODULES.items() if m == CORE or m in tenant.modules)


def check_assignable_role(role) -> None:
    allowed = assignable_roles()
    value = getattr(role, "value", role)
    if allowed is not None and value not in allowed:
        raise HTTPException(status_code=400, detail="This role is not available in your company's plan.")
