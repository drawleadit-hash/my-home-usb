"""
Auth & Security Routes
Includes: Real password login, forgot/reset password, user invitation, demo login, Google OAuth
"""
from fastapi import APIRouter, HTTPException, Request, Response, Depends
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
from datetime import datetime, timezone, timedelta
from enum import Enum
import uuid
import hashlib
import secrets
import os
import html
import httpx
import asyncio
import resend
import logging

from email_validator import EmailNotValidError, validate_email
from passlib.context import CryptContext

from core.companies import (LOCKED, company_of, company_state, find_login, open_company, phone_login, signup_open,
                            stamp, use_company)
from core.database import current_company, db, main_db
from core.deps import get_current_user, create_notification, create_audit_log, send_notification_email
from core.models import UserRole, User, UserSession
from core.roles import check_extra_roles
from security import (
    SecurityConfig, rate_limiter, InputValidator, SessionManager,
    AuditAction, AuditLogger, DataMasker
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

resend.api_key = os.environ.get('RESEND_API_KEY', '')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
FRONTEND_URL = os.environ.get("FRONTEND_URL", "https://crm-onboard-flow.preview.emergentagent.com")


def hash_password(password: str) -> str:
    # bcrypt has a 72-byte limit — truncate to prevent errors
    return pwd_context.hash(password[:72])


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password[:72], hashed_password)


async def password_fields(password: str) -> dict:
    """What to store on a user whose password an admin sets. They can sign in with it right away."""
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    return {"password_hash": await asyncio.to_thread(hash_password, password), "status": "active",
            "password_changed_at": datetime.now(timezone.utc).isoformat()}


async def close_other_ways_in(target: dict, by: User):
    """After an admin set `target`'s password: ends a waiting invitation, a reset link and open sessions."""
    email = target.get("email")
    await db.user_invitations.update_many({"email": email, "status": "pending"}, {"$set": {"status": "accepted"}})
    await db.password_resets.delete_many({"email": email})
    if target["user_id"] != by.user_id:
        await db.user_sessions.delete_many({"user_id": target["user_id"]})


# ==================== FIRST-TIME SETUP (models + status check) ====================

class InitialSetupRequest(BaseModel):
    company_name: str = Field(..., min_length=2, max_length=100)
    admin_name: str = Field(..., min_length=2, max_length=100)
    admin_email: str = Field(..., min_length=5, max_length=100)
    admin_phone: Optional[str] = None
    admin_password: str = Field(..., min_length=6, max_length=100)

@router.get("/auth/setup-status")
async def get_setup_status():
    """Check if the application has been set up (any super_admin exists)"""
    admin_count = await main_db.users.count_documents({"role": "super_admin"})
    settings = await main_db.app_settings.find_one({"setting_key": "company_info"}, {"_id": 0})
    return {
        "signup_open": signup_open(),
        "setup_needed": admin_count == 0,
        "setup_complete": admin_count > 0,
        "company_name": settings.get("company_name", "") if settings else "",
        "demo_mode": DEMO_MODE,
    }


async def _create_session_and_respond(user_doc: dict, request: Request, response: Response, login_method: str):
    """Shared session creation logic for all login methods"""
    client_ip = request.client.host if request.client else "unknown"

    session_token = stamp(SessionManager.generate_session_token())
    expires_at = SessionManager.get_session_expiry()

    session = UserSession(
        user_id=user_doc["user_id"],
        session_token=session_token,
        expires_at=expires_at,
        created_at=datetime.now(timezone.utc)
    )

    session_dict = session.model_dump()
    session_dict["expires_at"] = session_dict["expires_at"].isoformat()
    session_dict["created_at"] = session_dict["created_at"].isoformat()
    session_dict["ip_address"] = client_ip
    session_dict["user_agent"] = request.headers.get("User-Agent", "")[:500]
    await db.user_sessions.insert_one(session_dict)

    # A demo account is shared: every visitor who signs in sees the tutorials from the start.
    if DEMO_MODE and user_doc.get("tours") and user_doc.get("email", "").lower() in DEMO_LOGIN_EMAILS:
        await db.users.update_one({"user_id": user_doc["user_id"]}, {"$unset": {"tours": ""}})
        user_doc.pop("tours")

    audit_entry = AuditLogger.create_audit_entry(
        user_id=user_doc["user_id"],
        action=AuditAction.LOGIN,
        resource_type="auth",
        details={"method": login_method},
        ip_address=client_ip,
        success=True
    )
    await db.audit_logs.insert_one(audit_entry)

    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/",
        max_age=SecurityConfig.SESSION_EXPIRY_HOURS * 60 * 60
    )

    return DataMasker.mask_document(user_doc)


# ==================== INITIAL SETUP (POST - needs _create_session_and_respond) ====================

@router.post("/auth/initial-setup")
async def initial_setup(data: InitialSetupRequest, request: Request, response: Response):
    """Setup to create a Super Admin and company settings. One-time only."""
    use_company(None)
    # Block if any super admin already exists
    admin_count = await db.users.count_documents({"role": "super_admin"})
    if admin_count > 0:
        raise HTTPException(status_code=403, detail="Setup already completed. A Super Admin already exists.")

    # Check if email already exists
    existing = await db.users.find_one({"email": data.admin_email.lower().strip()}, {"_id": 0})
    if existing:
        raise HTTPException(status_code=400, detail="A user with this email already exists.")

    if "@" not in data.admin_email or "." not in data.admin_email:
        raise HTTPException(status_code=400, detail="Invalid email format")

    now = datetime.now(timezone.utc).isoformat()
    user_id = f"user_{uuid.uuid4().hex[:12]}"

    admin_user = {
        "user_id": user_id,
        "email": data.admin_email.lower().strip(),
        "name": data.admin_name.strip(),
        "role": "super_admin",
        "phone": data.admin_phone or "",
        "password_hash": hash_password(data.admin_password),
        "is_active": True,
        "status": "active",
        "created_at": now,
    }
    await db.users.insert_one(admin_user)

    await db.app_settings.update_one(
        {"setting_key": "company_info"},
        {"$set": {
            "setting_key": "company_info",
            "company_name": data.company_name.strip(),
            "admin_email": data.admin_email.lower().strip(),
            "setup_at": now,
        }},
        upsert=True,
    )

    logger.info(f"Initial setup complete: {data.admin_email} as Super Admin for {data.company_name}")

    admin_user.pop("_id", None)
    return await _create_session_and_respond(admin_user, request, response, "initial_setup")


# ==================== A NEW COMPANY ====================

class CompanySignup(BaseModel):
    name: str = Field(..., max_length=100)
    phone: str = Field(..., max_length=20)
    email: str = Field(..., max_length=100)
    business_name: str = Field(..., max_length=100)
    password: str = Field(..., max_length=72)


@router.post("/auth/signup")
async def sign_up_company(data: CompanySignup, request: Request, response: Response):
    """Opens a company with a database of its own, starts its free trial, and signs its Super Admin in."""
    if not signup_open():
        raise HTTPException(status_code=403, detail="New companies cannot sign up here.")
    if not rate_limiter.check_rate_limit(f"company-signup:{_real_client_ip(request)}", 10, 3600):
        raise HTTPException(status_code=429, detail="Too many tries. Please wait a while.")
    name, business = " ".join(data.name.split()), " ".join(data.business_name.split())
    if len(name) < 2 or len(business) < 2:
        raise HTTPException(status_code=400, detail="Enter your name and your business name")
    if not phone_login(data.phone):
        raise HTTPException(status_code=400, detail="Enter a 10-digit mobile number")
    try:
        email = validate_email(data.email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    if len(data.password) < 8 or not any(c.isalpha() for c in data.password) or not any(c.isdigit() for c in data.password):
        raise HTTPException(status_code=400, detail="Use 8 or more characters in the password, with letters and numbers.")
    opened = await open_company(business, {"name": name, "email": email, "phone": data.phone.strip(),
                                           "password_hash": await asyncio.to_thread(hash_password, data.password)})
    logger.info(f"New company {opened['company']['company_id']} signed up")
    user = await _create_session_and_respond(opened["user"], request, response, "signup")
    return {**user, "company": company_state(opened["company"])}


# ==================== SECURITY STATUS ====================

@router.get("/security/status")
async def get_security_status(user: User = Depends(get_current_user)):
    """Get security status - Super Admin only"""
    if user.role not in [UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Super Admin access required")

    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    last_24h_str = last_24h.isoformat()

    failed_logins = await db.audit_logs.count_documents({
        "action": AuditAction.LOGIN_FAILED,
        "timestamp": {"$gte": last_24h_str}
    })

    successful_logins = await db.audit_logs.count_documents({
        "action": AuditAction.LOGIN,
        "timestamp": {"$gte": last_24h_str}
    })

    active_sessions = await db.user_sessions.count_documents({
        "expires_at": {"$gte": now.isoformat()}
    })

    return {
        "status": "secure",
        "security_features": {
            "rate_limiting": True,
            "input_sanitization": True,
            "nosql_injection_prevention": True,
            "session_management": True,
            "security_headers": True,
            "audit_logging": True,
            "password_hashing": True,
            "rbac": True
        },
        "metrics": {
            "active_sessions": active_sessions,
            "failed_logins_24h": failed_logins,
            "successful_logins_24h": successful_logins
        },
        "config": {
            "session_expiry": f"{SecurityConfig.SESSION_EXPIRY_HOURS} hours",
            "rate_limit": f"{SecurityConfig.MAX_REQUESTS_PER_MINUTE} req/min",
            "login_rate_limit": f"{SecurityConfig.MAX_LOGIN_ATTEMPTS} attempts/min"
        }
    }


@router.get("/security/audit-logs")
async def get_audit_logs(
    limit: int = 100,
    action: Optional[str] = None,
    user: User = Depends(get_current_user)
):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin access required")

    query = {}
    if action:
        query["action"] = action

    logs = await db.audit_logs.find(query, {"_id": 0}).sort("timestamp", -1).to_list(limit)
    return logs


# ==================== REAL PASSWORD LOGIN ====================

class LoginRequest(BaseModel):
    email: str  # or the phone number
    password: str
    totp_code: Optional[str] = None


def _real_client_ip(request: Request) -> str:
    """Resolve real client IP, honouring Cloudflare's CF-Connecting-IP first,
    then X-Forwarded-For from nginx, then direct request.client.host."""
    cf = request.headers.get("cf-connecting-ip") or request.headers.get("CF-Connecting-IP")
    if cf:
        return cf.strip()
    fwd = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if fwd:
        return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")
    return request.client.host if request.client else "unknown"


@router.post("/auth/login")
async def login(login_request: LoginRequest, request: Request, response: Response):
    """Real login with email + password + optional 2FA"""
    client_ip = _real_client_ip(request)
    email_key = (login_request.email or "").strip().lower()[:200]

    # Per-IP+email: prevents brute-forcing one user's password while letting other
    # users from the same office IP log in normally.
    # Per-IP cap is generous (200/min) — only catches abusive scrapers.
    ok_email = rate_limiter.check_login_rate_limit(f"login:{client_ip}|{email_key}", SecurityConfig.LOGIN_RATE_LIMIT_MAX)
    ok_ip = rate_limiter.check_login_rate_limit(f"login:ip:{client_ip}", SecurityConfig.LOGIN_RATE_LIMIT_PER_IP)
    if not (ok_email and ok_ip):
        audit_entry = AuditLogger.create_audit_entry(
            user_id="unknown", action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "rate_limit_exceeded", "scope": "email" if not ok_email else "ip"},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait a minute.")

    # Which company this person belongs to; the rest of the sign-in happens in its database.
    company, user_id = await find_login(login_request.email)
    use_company(company)
    if company and company_state(company)["status"] == "off":
        raise HTTPException(status_code=403, detail=LOCKED["off"])

    if user_id:
        email = email_key
    elif "@" not in login_request.email and phone_login(login_request.email):
        # The ERP's own users keep a phone number too. It signs in only when it is one person's.
        same = [u async for u in db.users.find({"phone": {"$type": "string"}, "is_active": {"$ne": False}},
                                               {"_id": 0, "user_id": 1, "phone": 1, "email": 1})
                if phone_login(u["phone"]) == phone_login(login_request.email)]
        user_id = same[0]["user_id"] if len(same) == 1 else "nobody"
        email = (same[0].get("email") or "") if len(same) == 1 else ""
    else:
        try:
            email = InputValidator.validate_email(login_request.email)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        if not InputValidator.check_nosql_injection(email):
            raise HTTPException(status_code=400, detail="Invalid input detected")

    # The seeded demo accounts share a known password, so on a demo deployment
    # they must not be a way around the Demo Access gate.
    if DEMO_MODE and email.lower() in DEMO_LOGIN_EMAILS:
        from routes.demo_gate import require_gate_session
        await require_gate_session(request)

    user_doc = await db.users.find_one({"user_id": user_id} if user_id else {"email": email}, {"_id": 0})

    if not user_doc:
        audit_entry = AuditLogger.create_audit_entry(
            user_id="unknown", action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "user_not_found"},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=401, detail="The email, phone number or password is not correct")

    if not user_doc.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is deactivated. Contact administrator.")

    # Check password
    stored_hash = user_doc.get("password_hash")
    if not stored_hash:
        raise HTTPException(status_code=401, detail="Password not set. Please use 'Forgot Password' or contact administrator.")

    if not verify_password(login_request.password, stored_hash):
        audit_entry = AuditLogger.create_audit_entry(
            user_id=user_doc.get("user_id", "unknown"), action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "invalid_password"},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=401, detail="The email, phone number or password is not correct")

    # Check 2FA
    if user_doc.get("two_factor_enabled") and user_doc.get("totp_secret"):
        if not login_request.totp_code:
            return {"requires_2fa": True, "message": "2FA verification required"}
        import pyotp
        totp = pyotp.TOTP(user_doc["totp_secret"])
        if not totp.verify(login_request.totp_code, valid_window=1):
            raise HTTPException(status_code=401, detail="Invalid 2FA code")

    if isinstance(user_doc.get("created_at"), str):
        user_doc["created_at"] = datetime.fromisoformat(user_doc["created_at"])

    return await _create_session_and_respond(user_doc, request, response, "password")


# ==================== DEMO LOGIN (kept for testing) ====================

class DemoLoginRequest(BaseModel):
    email: str


DEMO_MODE = os.environ.get("DEMO_MODE", "false").lower() == "true"

# Passwordless demo login is limited to these seeded demo accounts, so real
# users can never be signed in without a password even when DEMO_MODE is on.
DEMO_LOGIN_EMAILS = {
    "admin@constructionos.com", "gm@constructionos.com", "cre@constructionos.com",
    "accountant@constructionos.com", "pm@constructionos.com", "planning@constructionos.com",
    "procurement@constructionos.com", "engineer@constructionos.com", "presales@constructionos.com",
    "srengineer1@constructionos.com", "srengineer2@constructionos.com", "jrengineer@constructionos.com",
    "sales@constructionos.com", "architect@constructionos.com", "hr@constructionos.com",
    "raj@client.com", "mohan@client.com", "vendor@balaji.com",
}


@router.post("/auth/demo-login")
async def demo_login(login_request: DemoLoginRequest, request: Request, response: Response):
    """Demo login - email only, no password. Disabled when DEMO_MODE=false."""
    if not DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo login is disabled in production.")

    use_company(None)
    # Demo Access sits behind its own username + password (see routes/demo_gate.py).
    from routes.demo_gate import require_gate_session
    await require_gate_session(request)

    client_ip = _real_client_ip(request)
    email_key = (login_request.email or "").strip().lower()[:200]

    ok_email = rate_limiter.check_login_rate_limit(f"demo:{client_ip}|{email_key}", SecurityConfig.LOGIN_RATE_LIMIT_MAX)
    ok_ip = rate_limiter.check_login_rate_limit(f"demo:ip:{client_ip}", SecurityConfig.LOGIN_RATE_LIMIT_PER_IP)
    if not (ok_email and ok_ip):
        audit_entry = AuditLogger.create_audit_entry(
            user_id="unknown", action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "rate_limit_exceeded", "email": login_request.email[:50]},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait a minute.")

    try:
        email = InputValidator.validate_email(login_request.email)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not InputValidator.check_nosql_injection(email):
        raise HTTPException(status_code=400, detail="Invalid input detected")

    if email.lower() not in DEMO_LOGIN_EMAILS:
        audit_entry = AuditLogger.create_audit_entry(
            user_id="unknown", action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "not_a_demo_account", "email": email[:50]},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=403, detail="Demo login is only available for demo accounts.")

    user_doc = await db.users.find_one({"email": email}, {"_id": 0})

    if not user_doc:
        audit_entry = AuditLogger.create_audit_entry(
            user_id="unknown", action=AuditAction.LOGIN_FAILED,
            resource_type="auth", details={"reason": "user_not_found", "email": email[:50]},
            ip_address=client_ip, success=False
        )
        await db.audit_logs.insert_one(audit_entry)
        raise HTTPException(status_code=404, detail="User not found")

    if not user_doc.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is deactivated. Contact administrator.")

    if isinstance(user_doc.get("created_at"), str):
        user_doc["created_at"] = datetime.fromisoformat(user_doc["created_at"])

    return await _create_session_and_respond(user_doc, request, response, "demo_login")


# ==================== FORGOT / RESET PASSWORD ====================

class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class SetupPasswordRequest(BaseModel):
    token: str
    name: str
    password: str


@router.post("/auth/forgot-password")
async def forgot_password(req: ForgotPasswordRequest):
    """Send password reset email"""
    email = req.email.lower().strip()
    use_company((await find_login(email))[0] if "@" in email else None)

    user_doc = await db.users.find_one({"email": email}, {"_id": 0})
    # Always return success to prevent email enumeration
    if not user_doc:
        return {"message": "If an account exists with this email, a reset link has been sent."}

    # Generate reset token
    reset_token = stamp(secrets.token_urlsafe(48))
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)

    await db.password_resets.delete_many({"email": email})
    await db.password_resets.insert_one({
        "email": email,
        "token_hash": hashlib.sha256(reset_token.encode()).hexdigest(),
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat()
    })

    reset_link = f"{FRONTEND_URL}/reset-password?token={reset_token}"

    email_sent = False
    if resend.api_key:
        try:
            params = {
                "from": SENDER_EMAIL,
                "to": [email],
                "subject": "ConstructionOS - Reset Your Password",
                "html": f"""
                <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                    <div style="background: #1F2937; padding: 20px; text-align: center;">
                        <h1 style="margin: 0; color: #FBBF24;">ConstructionOS</h1>
                    </div>
                    <div style="padding: 30px; background: #ffffff; border: 1px solid #E5E7EB;">
                        <h2 style="color: #1F2937;">Reset Your Password</h2>
                        <p style="color: #4B5563;">
                            We received a request to reset your password. Click the button below to set a new password.
                        </p>
                        <div style="text-align: center; margin: 30px 0;">
                            <a href="{reset_link}"
                               style="background: #FBBF24; color: #1F2937; padding: 15px 30px; text-decoration: none; border-radius: 5px; font-weight: bold; display: inline-block;">
                                Reset Password
                            </a>
                        </div>
                        <p style="color: #9CA3AF; font-size: 13px;">
                            This link expires in 1 hour. If you didn't request this, ignore this email.
                        </p>
                    </div>
                </div>
                """
            }
            await asyncio.to_thread(resend.Emails.send, params)
            email_sent = True
            logger.info(f"Password reset email sent to {email}")
        except Exception as e:
            logger.error(f"Failed to send reset email: {e}")

    return {"message": "If an account exists with this email, a reset link has been sent."}


@router.post("/auth/reset-password")
async def reset_password(req: ResetPasswordRequest):
    """Reset password using token"""
    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    use_company(await company_of(req.token))  # the link may be opened in any browser
    token_hash = hashlib.sha256(req.token.encode()).hexdigest()

    reset_doc = await db.password_resets.find_one({"token_hash": token_hash}, {"_id": 0})
    if not reset_doc:
        raise HTTPException(status_code=400, detail="Invalid or expired reset link")

    if reset_doc.get("expires_at", "") < datetime.now(timezone.utc).isoformat():
        await db.password_resets.delete_one({"token_hash": token_hash})
        raise HTTPException(status_code=400, detail="Reset link has expired. Please request a new one.")

    email = reset_doc["email"]
    hashed = hash_password(req.new_password)

    await db.users.update_one(
        {"email": email},
        {"$set": {"password_hash": hashed, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )

    # Cleanup
    await db.password_resets.delete_many({"email": email})
    # Invalidate all existing sessions for security
    user_doc = await db.users.find_one({"email": email}, {"_id": 0})
    if user_doc:
        await db.user_sessions.delete_many({"user_id": user_doc["user_id"]})

    return {"message": "Password reset successfully. You can now login."}


# ==================== USER INVITATION + PASSWORD SETUP ====================

class UserInvitationStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EXPIRED = "expired"


class UserInvitation(BaseModel):
    invitation_id: str = Field(default_factory=lambda: f"inv_{uuid.uuid4().hex[:12]}")
    email: str
    role: UserRole
    invited_by: str
    invited_by_name: Optional[str] = None
    status: UserInvitationStatus = UserInvitationStatus.PENDING
    invitation_token: str = Field(default_factory=lambda: stamp(secrets.token_urlsafe(48)))
    expires_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(days=7))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InviteUserRequest(BaseModel):
    email: str
    role: UserRole
    extra_roles: List[str] = Field(default_factory=list)
    name: Optional[str] = None
    password: Optional[str] = None


async def add_login(by: User, email: str, role: UserRole, extra_roles=(), name: Optional[str] = None,
                    password: Optional[str] = None, phone: Optional[str] = None, department: Optional[str] = None) -> dict:
    """Adds a user: with a password they can sign in at once, without one they are invited by email.
    The caller checks who may do this. Returns the saved `user`, `password_set` and `email_sent`."""
    email = email.lower().strip()
    role = role.value
    extra_roles = check_extra_roles(role, extra_roles)

    if await db.users.find_one({"email": email}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="A user with this email already exists")

    user_id = f"user_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    new_user = {
        "user_id": user_id,
        "email": email,
        "name": name or "",
        "role": role,
        "extra_roles": extra_roles,
        "phone": phone or "",
        "department": department or None,
        "is_active": True,
        "status": "invited",
        "invited_by": by.user_id,
        "created_at": now,
        "updated_at": now,
        **(await password_fields(password) if password else {}),
    }
    await db.users.insert_one(new_user)
    await create_audit_log(by.user_id, "create", "user", user_id, {"email": email, "role": role, "extra_roles": extra_roles, "password_set": bool(password)})
    saved = {k: v for k, v in new_user.items() if k not in ("_id", "password_hash")}
    if password:
        return {"user": saved, "password_set": True, "email_sent": False}

    invitation = UserInvitation(email=email, role=role, invited_by=by.user_id, invited_by_name=by.name)
    await db.user_invitations.update_one(
        {"email": email, "status": "pending"},
        {"$set": {
            **invitation.model_dump(),
            "expires_at": invitation.expires_at.isoformat(),
            "created_at": invitation.created_at.isoformat()
        }},
        upsert=True
    )

    setup_link = f"{FRONTEND_URL}/setup-password?token={invitation.invitation_token}"
    email_sent = False
    if resend.api_key:
        try:
            params = {
                "from": SENDER_EMAIL,
                "to": [email],
                "subject": "You've been invited to ConstructionOS",
                "html": f"""
                <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                    <div style="background: #1F2937; padding: 20px; text-align: center;">
                        <h1 style="margin: 0; color: #FBBF24;">ConstructionOS</h1>
                    </div>
                    <div style="padding: 30px; background: #ffffff; border: 1px solid #E5E7EB;">
                        <h2 style="color: #1F2937;">You've been invited!</h2>
                        <p style="color: #4B5563;">
                            <strong>{html.escape(by.name)}</strong> has invited you to join ConstructionOS as a <strong>{role.replace('_', ' ').title()}</strong>.
                        </p>
                        <p style="color: #4B5563;">Click below to set up your password and get started:</p>
                        <div style="text-align: center; margin: 30px 0;">
                            <a href="{setup_link}"
                               style="background: #FBBF24; color: #1F2937; padding: 15px 30px; text-decoration: none; border-radius: 5px; font-weight: bold; display: inline-block;">
                                Set Up Your Account
                            </a>
                        </div>
                        <p style="color: #9CA3AF; font-size: 13px;">This invitation expires in 7 days.</p>
                    </div>
                </div>
                """
            }
            await asyncio.to_thread(resend.Emails.send, params)
            email_sent = True
        except Exception as e:
            logger.error(f"Failed to send invitation email: {e}")
    return {"user": saved, "password_set": False, "email_sent": email_sent}


@router.post("/auth/invite-user")
async def invite_user(invite: InviteUserRequest, user: User = Depends(get_current_user)):
    """Super Admin adds a new user: with a password they can sign in at once, without one they are invited by email"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can invite users")

    added = await add_login(user, invite.email, invite.role, invite.extra_roles, name=invite.name, password=invite.password)
    sent = added["email_sent"]
    return {
        "message": "User created" if added["password_set"] else "User invited successfully",
        "email": added["user"]["email"],
        "role": invite.role,
        "email_sent": sent,
        "password_set": added["password_set"],
        **({} if added["password_set"] else {"note": "Invitation email sent" if sent else "Email delivery failed. Please resend or ask user to contact admin."}),
    }


@router.get("/auth/verify-invitation/{token}")
async def verify_invitation(token: str):
    """Verify an invitation token is valid"""
    invitation = await db.user_invitations.find_one({
        "invitation_token": token,
        "status": "pending"
    }, {"_id": 0})

    if not invitation:
        raise HTTPException(status_code=400, detail="Invalid or expired invitation link")

    if invitation.get("expires_at", "") < datetime.now(timezone.utc).isoformat():
        await db.user_invitations.update_one(
            {"invitation_token": token},
            {"$set": {"status": "expired"}}
        )
        raise HTTPException(status_code=400, detail="Invitation has expired. Contact administrator.")

    return {
        "email": invitation["email"],
        "role": invitation["role"],
        "invited_by_name": invitation.get("invited_by_name", "Administrator")
    }


@router.post("/auth/setup-password")
async def setup_password(req: SetupPasswordRequest):
    """Accept invitation and set password"""
    if len(req.password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    use_company(await company_of(req.token))
    invitation = await db.user_invitations.find_one({
        "invitation_token": req.token,
        "status": "pending"
    }, {"_id": 0})

    if not invitation:
        raise HTTPException(status_code=400, detail="Invalid or expired invitation link")

    if invitation.get("expires_at", "") < datetime.now(timezone.utc).isoformat():
        raise HTTPException(status_code=400, detail="Invitation has expired")

    email = invitation["email"]
    hashed = hash_password(req.password)

    # Update user with name and password
    result = await db.users.update_one(
        {"email": email},
        {"$set": {
            "name": req.name.strip(),
            "password_hash": hashed,
            "status": "active",
            "is_active": True,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )

    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="User account not found")

    # Mark invitation as accepted
    await db.user_invitations.update_one(
        {"invitation_token": req.token},
        {"$set": {"status": "accepted"}}
    )

    return {"message": "Account setup complete! You can now login."}


# ==================== INVITATION MANAGEMENT ====================

@router.get("/auth/invitations")
async def get_invitations(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can view invitations")
    invitations = await db.user_invitations.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return invitations


@router.delete("/auth/invitations/{invitation_id}")
async def cancel_invitation(invitation_id: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can cancel invitations")

    invitation = await db.user_invitations.find_one({"invitation_id": invitation_id}, {"_id": 0})
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")

    await db.user_invitations.delete_one({"invitation_id": invitation_id})
    await db.users.delete_one({"email": invitation["email"], "status": "invited"})

    return {"message": "Invitation cancelled"}


@router.post("/auth/resend-invitation/{email}")
async def resend_invitation(email: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can resend invitations")

    email = email.lower()
    invitation = await db.user_invitations.find_one({"email": email, "status": "pending"}, {"_id": 0})
    if not invitation:
        raise HTTPException(status_code=404, detail="Pending invitation not found for this email")

    # Generate new token
    new_token = stamp(secrets.token_urlsafe(48))
    await db.user_invitations.update_one(
        {"email": email, "status": "pending"},
        {"$set": {
            "invitation_token": new_token,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        }}
    )

    setup_link = f"{FRONTEND_URL}/setup-password?token={new_token}"

    if not resend.api_key:
        return {"message": "Email service not configured. Contact system administrator.", "email_sent": False}

    try:
        user_doc = await db.users.find_one({"email": email}, {"_id": 0})
        role_name = user_doc.get("role", "user").replace("_", " ").title() if user_doc else "User"

        params = {
            "from": SENDER_EMAIL,
            "to": [email],
            "subject": "Reminder: You're invited to ConstructionOS",
            "html": f"""
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                <div style="background: #1F2937; padding: 20px; text-align: center;">
                    <h1 style="margin: 0; color: #FBBF24;">ConstructionOS</h1>
                </div>
                <div style="padding: 30px; background: #ffffff; border: 1px solid #E5E7EB;">
                    <h2 style="color: #1F2937;">Reminder: You're invited!</h2>
                    <p style="color: #4B5563;">You were invited to join as <strong>{role_name}</strong>.</p>
                    <div style="text-align: center; margin: 30px 0;">
                        <a href="{setup_link}"
                           style="background: #FBBF24; color: #1F2937; padding: 15px 30px; text-decoration: none; border-radius: 5px; font-weight: bold; display: inline-block;">
                            Set Up Your Account
                        </a>
                    </div>
                </div>
            </div>
            """
        }
        await asyncio.to_thread(resend.Emails.send, params)
        return {"message": "Invitation email resent", "email_sent": True}
    except Exception as e:
        logger.error(f"Failed to resend invitation: {e}")
        return {"message": "Failed to send email. Please try again.", "email_sent": False}


# ==================== CURRENT USER & LOGOUT ====================

@router.get("/auth/me")
async def get_me(user: User = Depends(get_current_user)):
    company = current_company.get()
    return {**user.model_dump(), "company": company_state(company)} if company else user


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    session_token = request.cookies.get("session_token")
    if session_token:
        await db.user_sessions.delete_one({"session_token": session_token})
    response.delete_cookie("session_token", path="/")
    return {"message": "Logged out"}



# ==================== PROFILE & 2FA ====================

import pyotp
import qrcode
import io
import base64

class UpdateProfileRequest(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None


@router.get("/auth/profile")
async def get_profile(user: User = Depends(get_current_user)):
    """Get current user profile"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 0, "totp_secret": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    user_doc["two_factor_enabled"] = user_doc.get("two_factor_enabled", False)
    return user_doc


@router.put("/auth/profile")
async def update_profile(data: UpdateProfileRequest, user: User = Depends(get_current_user)):
    """Update basic profile info"""
    updates = {}
    if data.name and data.name.strip():
        updates["name"] = data.name.strip()
    if data.phone is not None:
        updates["phone"] = data.phone.strip()
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update")

    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.users.update_one({"user_id": user.user_id}, {"$set": updates})
    return {"message": "Profile updated", **updates}


# Tutorials that open by themselves until the person finishes or skips them.
# They are kept on the login, so another computer does not show them again. Demo accounts
# see them at every sign-in (_create_session_and_respond).
TOURS = ("sales_crm",)


class TourSeenRequest(BaseModel):
    status: Literal["done", "skipped"]


@router.put("/auth/tours/{tour}")
async def save_tour(tour: str, data: TourSeenRequest, user: User = Depends(get_current_user)):
    """The person finished or skipped a tutorial. Read back as `tours` in /auth/profile."""
    if tour not in TOURS:
        raise HTTPException(status_code=404, detail="Tutorial not found")
    seen = {"status": data.status, "at": datetime.now(timezone.utc).isoformat()}
    await db.users.update_one({"user_id": user.user_id}, {"$set": {f"tours.{tour}": seen}})
    return {"tour": tour, **seen}


class TwoFactorSetupRequest(BaseModel):
    password: str


class PasswordVerifyRequest(BaseModel):
    password: str


@router.post("/auth/verify-password")
async def verify_password_endpoint(data: PasswordVerifyRequest, user: User = Depends(get_current_user)):
    """Lightweight password re-check used to gate sensitive UI actions (e.g. edit cashflow allocation)."""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 1})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    stored_hash = user_doc.get("password_hash")
    if not stored_hash or not verify_password(data.password, stored_hash):
        raise HTTPException(status_code=401, detail="Incorrect password")
    return {"verified": True}


@router.post("/auth/2fa/setup")
async def setup_2fa(data: TwoFactorSetupRequest, user: User = Depends(get_current_user)):
    """Step 1: Verify password and generate TOTP secret + QR code"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    if user_doc.get("two_factor_enabled"):
        raise HTTPException(status_code=400, detail="2FA is already enabled")

    stored_hash = user_doc.get("password_hash")
    if not stored_hash or not verify_password(data.password, stored_hash):
        raise HTTPException(status_code=401, detail="Incorrect password")

    # Generate TOTP secret
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    email = user_doc.get("email", "user")
    provisioning_uri = totp.provisioning_uri(name=email, issuer_name="Drawlead Construction ERP")

    # Generate QR code as base64
    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(provisioning_uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    qr_base64 = base64.b64encode(buffer.getvalue()).decode()

    # Store secret temporarily (not yet enabled)
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {"totp_secret_pending": secret}}
    )

    return {
        "secret": secret,
        "qr_code": f"data:image/png;base64,{qr_base64}",
        "provisioning_uri": provisioning_uri
    }


class TwoFactorVerifyRequest(BaseModel):
    code: str


@router.post("/auth/2fa/verify")
async def verify_and_enable_2fa(data: TwoFactorVerifyRequest, user: User = Depends(get_current_user)):
    """Step 2: Verify TOTP code and enable 2FA"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    pending_secret = user_doc.get("totp_secret_pending")
    if not pending_secret:
        raise HTTPException(status_code=400, detail="No 2FA setup in progress. Start setup first.")

    totp = pyotp.TOTP(pending_secret)
    if not totp.verify(data.code, valid_window=1):
        raise HTTPException(status_code=400, detail="Invalid verification code. Please try again.")

    # Enable 2FA
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {
            "totp_secret": pending_secret,
            "two_factor_enabled": True,
            "two_factor_enabled_at": datetime.now(timezone.utc).isoformat()
        }, "$unset": {"totp_secret_pending": ""}}
    )

    return {"message": "2FA enabled successfully", "two_factor_enabled": True}


class TwoFactorDisableRequest(BaseModel):
    password: str
    code: str


@router.post("/auth/2fa/disable")
async def disable_2fa(data: TwoFactorDisableRequest, user: User = Depends(get_current_user)):
    """Disable 2FA — requires password + current TOTP code"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    if not user_doc.get("two_factor_enabled"):
        raise HTTPException(status_code=400, detail="2FA is not enabled")

    stored_hash = user_doc.get("password_hash")
    if not stored_hash or not verify_password(data.password, stored_hash):
        raise HTTPException(status_code=401, detail="Incorrect password")

    secret = user_doc.get("totp_secret")
    totp = pyotp.TOTP(secret)
    if not totp.verify(data.code, valid_window=1):
        raise HTTPException(status_code=400, detail="Invalid 2FA code")

    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {"two_factor_enabled": False},
         "$unset": {"totp_secret": "", "totp_secret_pending": ""}}
    )

    return {"message": "2FA disabled successfully", "two_factor_enabled": False}


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
async def change_password(data: ChangePasswordRequest, user: User = Depends(get_current_user)):
    """Change password for logged-in user"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    stored_hash = user_doc.get("password_hash")
    if not stored_hash or not verify_password(data.current_password, stored_hash):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    if len(data.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")

    if data.current_password == data.new_password:
        raise HTTPException(status_code=400, detail="New password must be different from current password")

    new_hash = hash_password(data.new_password)
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {
            "password_hash": new_hash,
            "password_changed_at": datetime.now(timezone.utc).isoformat()
        }}
    )

    return {"message": "Password changed successfully"}


@router.post("/auth/send-password-otp")
async def send_password_otp(user: User = Depends(get_current_user)):
    """Send OTP to user's email for password change"""
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")

    email = user_doc.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="No email associated with this account")

    import random
    otp = str(random.randint(100000, 999999))
    otp_hash = hash_password(otp)

    await db.password_otps.delete_many({"user_id": user.user_id})
    await db.password_otps.insert_one({
        "user_id": user.user_id,
        "email": email,
        "otp_hash": otp_hash,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
        "used": False
    })

    if resend.api_key:
        try:
            params = {
                "from": SENDER_EMAIL,
                "to": [email],
                "subject": "Your Password Reset OTP",
                "html": f"""
                <div style="font-family:Arial,sans-serif;max-width:450px;margin:0 auto;padding:24px;">
                  <h2 style="color:#1a1a1a;margin-bottom:8px;">Password Reset OTP</h2>
                  <p style="color:#555;font-size:14px;">Use this OTP to reset your password. It expires in 10 minutes.</p>
                  <div style="background:#f8f9fa;border:2px dashed #d97706;border-radius:12px;padding:20px;text-align:center;margin:20px 0;">
                    <span style="font-size:32px;font-weight:bold;letter-spacing:8px;color:#1a1a1a;">{otp}</span>
                  </div>
                  <p style="color:#999;font-size:12px;">If you didn't request this, please ignore this email.</p>
                </div>
                """
            }
            await asyncio.to_thread(resend.Emails.send, params)
        except Exception as e:
            logger.error(f"Failed to send OTP email: {e}")
            # OTP is still stored — email delivery failed but flow continues
            logger.warning("OTP stored but email delivery failed")

    return {"message": "OTP sent to your email", "email": email[:3] + "***" + email[email.index("@"):]}


class VerifyOTPResetRequest(BaseModel):
    otp: str
    new_password: str


@router.post("/auth/verify-otp-reset-password")
async def verify_otp_reset_password(data: VerifyOTPResetRequest, user: User = Depends(get_current_user)):
    """Verify OTP and set new password"""
    if len(data.new_password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    otp_doc = await db.password_otps.find_one(
        {"user_id": user.user_id, "used": False},
        {"_id": 0}
    )
    if not otp_doc:
        raise HTTPException(status_code=400, detail="No OTP found. Please request a new one.")

    if datetime.now(timezone.utc).isoformat() > otp_doc.get("expires_at", ""):
        raise HTTPException(status_code=400, detail="OTP has expired. Please request a new one.")

    if not verify_password(data.otp, otp_doc.get("otp_hash", "")):
        raise HTTPException(status_code=400, detail="Invalid OTP. Please check and try again.")

    new_hash = hash_password(data.new_password)
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {
            "password_hash": new_hash,
            "password_changed_at": datetime.now(timezone.utc).isoformat()
        }}
    )

    await db.password_otps.update_many({"user_id": user.user_id}, {"$set": {"used": True}})

    return {"message": "Password updated successfully"}
