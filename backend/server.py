"""
ConstructionOS - Main Application Entry Point
All routes are in modular files under /routes/
Shared infrastructure is in /core/
"""
from fastapi import FastAPI, APIRouter, Request, Response, Depends
from fastapi.responses import FileResponse
from core.deps import get_current_user
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.gzip import GZipMiddleware
import os
import secrets
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from security import SECURITY_HEADERS
from core.database import client
from core.modules import enforce_module_access
from core.tenancy import SAAS_MODE, platform_secret

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# App setup
if SAAS_MODE:
    from core.runtime_config import validate_production
    validate_production(os.environ)
    platform_secret()  # stop now if the signing secret is missing

# The module check runs before every endpoint (it does nothing while SAAS_MODE is
# off). The API docs pages are not shown to customers.
_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if SAAS_MODE else {}
app = FastAPI(title="ConstructionOS API", dependencies=[Depends(enforce_module_access)], **_docs)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# Security middleware
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if SAAS_MODE and not request.url.path.startswith("/api"):
            return response  # web pages have their own headers, see core/web_pages.py
        for header, value in SECURITY_HEADERS.items():
            response.headers[header] = value
        # File downloads are previewed in an in-app <iframe>; DENY blocks that
        # even for same-origin, so relax to SAMEORIGIN for this route only.
        if request.url.path.startswith("/api/files/") and request.url.path.endswith("/download"):
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response


# CSRF Protection middleware
class CSRFMiddleware(BaseHTTPMiddleware):
    """CSRF protection for state-changing requests.
    Validates Origin/Referer header matches allowed origins for POST/PATCH/PUT/DELETE."""
    
    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
    
    async def dispatch(self, request: Request, call_next):
        if request.method in self.SAFE_METHODS:
            return await call_next(request)
        
        origin = request.headers.get("origin", "")
        
        # Allow if no origin (same-origin / server-to-server)
        if not origin:
            return await call_next(request)
        
        allowed_origins = os.environ.get('CORS_ORIGINS', '').split(',')
        
        # Also allow the production domain
        production_origins = [
            "https://construction.drawlead.com",
            "https://myhomeusb.com",
            "https://www.myhomeusb.com",
            "http://myhomeusb.com",
            "http://www.myhomeusb.com",
        ]
        allowed_origins = allowed_origins + production_origins
        # Check explicit origins
        is_allowed = any(origin.startswith(ao.strip()) for ao in allowed_origins if ao.strip())
        
        # Also allow Cloudflare preview cluster origins (cluster-N pattern)
        if not is_allowed and '.preview.emergentcf.cloud' in origin:
            app_name = allowed_origins[0].split('//')[1].split('.')[0] if allowed_origins else ''
            if app_name and app_name in origin:
                is_allowed = True
        
        if not is_allowed:
            logger.warning(f"CSRF: Blocked request from origin {origin}")
            return Response(content='{"detail":"CSRF validation failed"}', status_code=403,
                          media_type="application/json")
        
        return await call_next(request)


# Include modular routers
from routes.auth import router as auth_router
from routes.projects import router as projects_router
from routes.site_ops import router as site_ops_router
from routes.financial import router as financial_router
from routes.procurement import router as procurement_router
from routes.operations import router as operations_router
from routes.crm import router as crm_router
from routes.files import router as files_router
from routes.branding import router as branding_router
from routes.architect import router as architect_router
from routes.contractors import router as contractors_router
from routes.hr import router as hr_router
from routes.packages import router as packages_router
from routes.prospect import router as prospect_router
from routes.quote_links import router as quote_links_router
from routes.home_packages import router as home_packages_router
from routes.uploads import router as uploads_router
from routes.slots import router as slots_router
from routes.final_estimates import router as final_estimates_router
from routes.pre_construction import router as pre_construction_router
from routes.cashflow import router as cashflow_router
from routes.expense_split import router as expense_split_router
from routes.demo_gate import router as demo_gate_router
from routes.company import router as company_router
from routes.hr_payroll import router as hr_payroll_router
from routes.hr_self import router as hr_self_router

app.include_router(auth_router, prefix="/api")
app.include_router(projects_router, prefix="/api")
app.include_router(site_ops_router, prefix="/api")
app.include_router(financial_router, prefix="/api")
app.include_router(procurement_router, prefix="/api")
app.include_router(operations_router, prefix="/api")
app.include_router(crm_router, prefix="/api")
app.include_router(files_router, prefix="/api")
app.include_router(branding_router, prefix="/api")
app.include_router(architect_router, prefix="/api")
app.include_router(contractors_router, prefix="/api")
app.include_router(hr_router, prefix="/api")
app.include_router(packages_router, prefix="/api")
app.include_router(prospect_router, prefix="/api")
app.include_router(quote_links_router, prefix="/api")
app.include_router(home_packages_router, prefix="/api")
app.include_router(uploads_router, prefix="/api")
app.include_router(slots_router, prefix="/api")
app.include_router(final_estimates_router, prefix="/api")
app.include_router(pre_construction_router, prefix="/api")
app.include_router(cashflow_router, prefix="/api")
app.include_router(expense_split_router, prefix="/api")
if not SAAS_MODE:
    app.include_router(demo_gate_router, prefix="/api")
app.include_router(hr_payroll_router, prefix="/api")
app.include_router(hr_self_router, prefix="/api")
app.include_router(company_router, prefix="/api")
if SAAS_MODE:
    from routes.platform_admin import router as platform_admin_router
    from routes.platform_signup import router as platform_signup_router
    app.include_router(platform_signup_router, prefix="/api")
    app.include_router(platform_admin_router, prefix="/api")


@app.get("/api/health")
async def health():
    if SAAS_MODE:
        import asyncio
        try:
            await asyncio.wait_for(client.admin.command("ping"), timeout=3)
        except Exception:
            return Response(content='{"status":"unavailable"}', status_code=503, media_type="application/json")
    return {"status": "ok", "release": os.environ.get("APP_RELEASE", "development")}


@app.get("/api/reports/api-endpoints-pdf")
async def download_api_report_pdf(user=Depends(get_current_user)):
    pdf_path = Path(__file__).parent / "static" / "api_report.pdf"
    if not pdf_path.exists():
        return Response(content='{"detail":"PDF not found"}', status_code=404, media_type="application/json")
    return FileResponse(str(pdf_path), media_type="application/pdf", filename="API_Endpoints_Report.pdf")


if SAAS_MODE and os.environ.get("WEB_BUILD_DIR"):
    # Must stay after all API routes: it answers every other address.
    from core.web_pages import add_web_pages
    add_web_pages(app, os.environ["WEB_BUILD_DIR"])

from collections import defaultdict
import time as _time


# Global rate limiting middleware (100 requests/minute per IP)
class GlobalRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_requests: int = 100, window_seconds: int = 60):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests = defaultdict(list)  # IP -> list of timestamps

    async def dispatch(self, request: Request, call_next):
        # Skip rate limiting for static files and health checks
        path = request.url.path
        if path.startswith("/static") or path == "/api/health":
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = _time.time()

        # Clean old entries
        self.requests[client_ip] = [t for t in self.requests[client_ip] if now - t < self.window_seconds]

        if len(self.requests[client_ip]) >= self.max_requests:
            return Response(
                content='{"detail":"Rate limit exceeded. Please slow down."}',
                status_code=429,
                media_type="application/json"
            )

        self.requests[client_ip].append(now)
        return await call_next(request)


# Add security middleware
app.add_middleware(SecurityHeadersMiddleware)
if not SAAS_MODE:
    app.add_middleware(CSRFMiddleware)  # SaaS mode has its own stricter check
# GlobalRateLimitMiddleware disabled per request — was causing false-positive
# 429s on legitimate dashboard usage (multiple parallel fetches on tab switch).
# The per-user RateLimiter in core/deps.py is also bypassed for the same reason.

# Aug 6 2026 — No response compression was enabled anywhere, so every API
# response (including the 2.56MB Cashbook payload) crossed the network at
# full size. JSON like this — many repeated field names/values — typically
# compresses 80-90%, so this is a broad, low-risk win across every endpoint
# in the app, not just the one page that surfaced it. minimum_size=1000
# skips compressing tiny responses where the overhead isn't worth it.
app.add_middleware(GZipMiddleware, minimum_size=1000)

if SAAS_MODE:
    # Each company uses its own address for both pages and API, so no other website
    # needs access and CORS stays off. Added last = runs first.
    from core.saas_middleware import SaasMiddleware
    app.add_middleware(SaasMiddleware)
else:
    app.add_middleware(
        CORSMiddleware,
        allow_credentials=True,
        allow_origins=os.environ.get('CORS_ORIGINS', 'https://crm-onboard-flow.preview.emergentagent.com').split(',') + [
            "https://construction.drawlead.com",
            "https://myhomeusb.com",
            "https://www.myhomeusb.com",
            "http://myhomeusb.com",
            "http://www.myhomeusb.com",
        ] + [
            f"https://construction-crm-6.cluster-{i}.preview.emergentcf.cloud" for i in range(10)
        ],
        allow_methods=["*"],
        allow_headers=["*"],
    )


async def _prepare_single_company(prepare_company_database):
    """SAAS_MODE off: demo accounts (DEMO_MODE only), then indexes and repairs."""
    # Auto-seed demo users only in DEMO_MODE
    try:
        from core.database import db as startup_db
        from passlib.context import CryptContext
        from datetime import datetime, timezone

        demo_mode = os.environ.get("DEMO_MODE", "false").lower() == "true"
        pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
        existing = await startup_db.users.count_documents({})

        if demo_mode:
            demo_users = [
                {"user_id": "user_superadmin001", "email": "admin@constructionos.com", "name": "Rajesh Kumar", "role": "super_admin", "phone": "+91 9876543210"},
                {"user_id": "user_gm001", "email": "gm@constructionos.com", "name": "Suresh Menon", "role": "general_manager", "phone": "+91 9876543220"},
                {"user_id": "user_cre001", "email": "cre@constructionos.com", "name": "Anita Desai", "role": "cre", "phone": "+91 9876543221"},
                {"user_id": "user_accountant001", "email": "accountant@constructionos.com", "name": "Priya Sharma", "role": "accountant", "phone": "+91 9876543211"},
                {"user_id": "user_pm001", "email": "pm@constructionos.com", "name": "Rajesh PM", "role": "project_manager", "phone": "+91 9876543212"},
                {"user_id": "user_planning001", "email": "planning@constructionos.com", "name": "Amit Patel", "role": "planning", "phone": "+91 9876543213"},
                {"user_id": "user_procurement001", "email": "procurement@constructionos.com", "name": "Sneha Reddy", "role": "procurement", "phone": "+91 9876543214"},
                {"user_id": "user_engineer001", "email": "engineer@constructionos.com", "name": "Vikram Singh", "role": "site_engineer", "phone": "+91 9876543215"},
                {"user_id": "user_presales001", "email": "presales@constructionos.com", "name": "Kavitha Nair", "role": "pre_sales", "phone": "+91 9876543230"},
                {"user_id": "user_sales001", "email": "sales@constructionos.com", "name": "Ravi Sales", "role": "sales", "phone": "+91 9876543231"},
                {"user_id": "user_architect001", "email": "architect@constructionos.com", "name": "Arjun Architect", "role": "architect", "phone": "+91 9876543232"},
                {"user_id": "user_hr001", "email": "hr@constructionos.com", "name": "Meena HR", "role": "hr", "phone": "+91 9876543233"},
                {"user_id": "user_client001", "email": "raj@client.com", "name": "Mr. Raj", "role": "client", "phone": "+91 9876543216"},
                {"user_id": "user_client002", "email": "mohan@client.com", "name": "Mr. Mohan", "role": "client", "phone": "+91 9876543217"},
                {"user_id": "user_vendor001", "email": "vendor@balaji.com", "name": "Balaji Vendor", "role": "vendor", "phone": "+91 9876501234"},
            ]
            # Add only the demo accounts that are missing, so a DB that was seeded
            # earlier (or partially) still gets every Demo Access role.
            existing_emails = {
                (d.get("email") or "").lower()
                async for d in startup_db.users.find(
                    {"email": {"$in": [u["email"] for u in demo_users]}}, {"_id": 0, "email": 1}
                )
            }
            existing_ids = {
                d["user_id"]
                async for d in startup_db.users.find(
                    {"user_id": {"$in": [u["user_id"] for u in demo_users]}}, {"_id": 0, "user_id": 1}
                )
            }
            missing = [u for u in demo_users if u["email"] not in existing_emails]
            if missing:
                demo_password_hash = pwd_ctx.hash("Demo@1234")
                now = datetime.now(timezone.utc).isoformat()
                for u in missing:
                    if u["user_id"] in existing_ids:
                        u["user_id"] = f"{u['user_id']}_demo"
                    u["password_hash"] = demo_password_hash
                    u["is_active"] = True
                    u["status"] = "active"
                    u["created_at"] = now
                await startup_db.users.insert_many(missing)
                logger.info(f"Auto-seeded {len(missing)} missing demo users: {[u['email'] for u in missing]}")
            else:
                logger.info(f"All demo users present ({existing} users in DB)")
        elif existing == 0:
            logger.info("No users found and DEMO_MODE is off. Awaiting first-time setup via /api/auth/initial-setup")
        else:
            logger.info(f"Database has {existing} users, skipping seed")

        # Production Super Admin is created via /setup page — no auto-seed needed
    except Exception as e:
        logger.warning(f"Auto-seed failed (non-fatal): {e}")

    try:
        await prepare_company_database()
    except Exception as e:
        logger.warning(f"Database preparation failed (non-fatal): {e}")

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()


@app.on_event("startup")
async def startup_init():
    """Initialize services at startup"""
    try:
        from core.storage import init_storage
        init_storage()
    except Exception as e:
        logger.warning(f"Storage init failed (non-fatal): {e}")

    # Indexes and data repairs: once here for the single database, once per
    # company in SaaS mode (core/company_init.py).
    from core.company_init import prepare_company_database
    if SAAS_MODE:
        from core.platform import prepare_platform, for_each_company
        await prepare_platform()
        await for_each_company(prepare_company_database)
    else:
        await _prepare_single_company(prepare_company_database)

    # Background Google Sheets import (core/sheets_sync.py)
    import asyncio
    from core.sheets_sync import sheets_auto_sync_loop
    asyncio.create_task(sheets_auto_sync_loop())
    logger.info("Background Google Sheets auto-sync started (1-min interval)")
