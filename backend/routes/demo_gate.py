"""
Demo Access gate.

When DEMO_MODE is on, the public site shows only Demo Access, and Demo Access
sits behind its own username + password (the "gate"). Two gate accounts exist:

  viewer  – unlocks Demo Access. Share these with prospects.
  admin   – also unlocks Demo Access, and can change both accounts'
            usernames and passwords from /demo-admin.

Credentials live in app_settings (setting_key="demo_gate"), seeded on first
use from DEMO_GATE_* env vars or the defaults below. Gate sessions are
separate from ERP user sessions: they only decide who may use Demo Access.
"""
import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from passlib.context import CryptContext
from pydantic import BaseModel, Field

# The gate belongs to the site, not to the company of whoever is signed in
from core.database import main_db as db
from security import rate_limiter

logger = logging.getLogger(__name__)
router = APIRouter()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

DEMO_MODE = os.environ.get("DEMO_MODE", "false").lower() == "true"

SETTING_KEY = "demo_gate"
COOKIE_NAME = "demo_gate_token"
SESSION_HOURS = 24

DEFAULT_VIEWER_USERNAME = os.environ.get("DEMO_GATE_USERNAME", "demo")
DEFAULT_VIEWER_PASSWORD = os.environ.get("DEMO_GATE_PASSWORD", "Demo@1234")
DEFAULT_ADMIN_USERNAME = os.environ.get("DEMO_GATE_ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.environ.get("DEMO_GATE_ADMIN_PASSWORD", "Admin@1234")


def _hash(password: str) -> str:
    return pwd_context.hash(password[:72])


def _verify(password: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(password[:72], hashed)
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _client_ip(request: Request) -> str:
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def _get_config() -> dict:
    """Return the gate credentials, seeding the defaults on first use."""
    cfg = await db.app_settings.find_one({"setting_key": SETTING_KEY}, {"_id": 0})
    if cfg:
        return cfg
    cfg = {
        "setting_key": SETTING_KEY,
        "viewer_username": DEFAULT_VIEWER_USERNAME,
        "viewer_password_hash": _hash(DEFAULT_VIEWER_PASSWORD),
        "admin_username": DEFAULT_ADMIN_USERNAME,
        "admin_password_hash": _hash(DEFAULT_ADMIN_PASSWORD),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    # Upsert with $setOnInsert so two first requests racing can't overwrite
    # each other (or a value an admin already saved).
    await db.app_settings.update_one(
        {"setting_key": SETTING_KEY}, {"$setOnInsert": cfg}, upsert=True
    )
    logger.info("Demo gate credentials seeded with defaults; change them at /demo-admin")
    return await db.app_settings.find_one({"setting_key": SETTING_KEY}, {"_id": 0})


async def get_gate_session(request: Request) -> Optional[dict]:
    """The caller's live gate session, or None."""
    token = request.cookies.get(COOKIE_NAME)
    if not token or len(token) < 20:
        return None
    session = await db.demo_gate_sessions.find_one({"token_hash": _token_hash(token)}, {"_id": 0})
    if not session:
        return None
    if session.get("expires_at", "") < datetime.now(timezone.utc).isoformat():
        await db.demo_gate_sessions.delete_one({"token_hash": session["token_hash"]})
        return None
    return session


async def require_gate_session(request: Request) -> dict:
    """Raise 401 unless the caller has passed the Demo Access gate."""
    session = await get_gate_session(request)
    if not session:
        raise HTTPException(status_code=401, detail="Please sign in to Demo Access first.")
    return session


async def _require_admin(request: Request) -> dict:
    session = await get_gate_session(request)
    if not session or session.get("role") != "admin":
        raise HTTPException(status_code=401, detail="Admin sign-in required.")
    return session


def _set_cookie(response: Response, token: str):
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/",
        max_age=SESSION_HOURS * 60 * 60,
    )


# ==================== Endpoints ====================

class GateLoginRequest(BaseModel):
    username: str = Field(..., max_length=100)
    password: str = Field(..., max_length=200)
    as_admin: bool = False


class GateCredentialsUpdate(BaseModel):
    current_password: str = Field(..., max_length=200)
    viewer_username: Optional[str] = Field(None, max_length=100)
    viewer_password: Optional[str] = Field(None, max_length=200)
    admin_username: Optional[str] = Field(None, max_length=100)
    admin_password: Optional[str] = Field(None, max_length=200)


@router.get("/demo-gate/status")
async def gate_status(request: Request):
    """Whether the gate is on and whether this browser has passed it."""
    if not DEMO_MODE:
        return {"enabled": False, "authenticated": False, "role": None, "username": None}
    session = await get_gate_session(request)
    return {
        "enabled": True,
        "authenticated": bool(session),
        "role": session.get("role") if session else None,
        "username": session.get("username") if session else None,
    }


@router.post("/demo-gate/login")
async def gate_login(data: GateLoginRequest, request: Request, response: Response):
    if not DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo access is turned off.")

    ip = _client_ip(request)
    username = (data.username or "").strip()
    if not rate_limiter.check_login_rate_limit(f"demogate:{ip}|{username.lower()}", 10):
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a minute.")

    cfg = await _get_config()
    role = None
    if username.lower() == cfg["admin_username"].lower() and _verify(data.password, cfg["admin_password_hash"]):
        role = "admin"
    elif (not data.as_admin and username.lower() == cfg["viewer_username"].lower()
          and _verify(data.password, cfg["viewer_password_hash"])):
        role = "viewer"

    if not role:
        logger.warning(f"Demo gate: failed sign-in for '{username[:50]}' from {ip}")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    await db.demo_gate_sessions.insert_one({
        "token_hash": _token_hash(token),
        "role": role,
        "username": cfg[f"{role}_username"],
        "ip_address": ip,
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(hours=SESSION_HOURS)).isoformat(),
    })
    _set_cookie(response, token)
    return {"authenticated": True, "role": role, "username": cfg[f"{role}_username"]}


@router.post("/demo-gate/logout")
async def gate_logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        await db.demo_gate_sessions.delete_one({"token_hash": _token_hash(token)})
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, samesite="none")
    return {"authenticated": False}


@router.get("/demo-gate/admin/credentials")
async def get_gate_credentials(request: Request):
    await _require_admin(request)
    cfg = await _get_config()
    return {
        "viewer_username": cfg["viewer_username"],
        "admin_username": cfg["admin_username"],
        "updated_at": cfg.get("updated_at"),
    }


@router.put("/demo-gate/admin/credentials")
async def update_gate_credentials(data: GateCredentialsUpdate, request: Request):
    session = await _require_admin(request)
    cfg = await _get_config()

    if not _verify(data.current_password, cfg["admin_password_hash"]):
        raise HTTPException(status_code=400, detail="Current admin password is incorrect.")

    updates = {}
    viewer_changed = admin_changed = False

    for role in ("viewer", "admin"):
        new_username = getattr(data, f"{role}_username")
        new_password = getattr(data, f"{role}_password")
        if new_username is not None:
            new_username = new_username.strip()
            if len(new_username) < 3:
                raise HTTPException(status_code=400, detail="Usernames must be at least 3 characters.")
            if new_username != cfg[f"{role}_username"]:
                updates[f"{role}_username"] = new_username
        if new_password:
            if len(new_password) < 8:
                raise HTTPException(status_code=400, detail="Passwords must be at least 8 characters.")
            updates[f"{role}_password_hash"] = _hash(new_password)
        changed = any(k.startswith(role) for k in updates)
        if role == "viewer":
            viewer_changed = changed
        else:
            admin_changed = changed

    final_viewer = updates.get("viewer_username", cfg["viewer_username"])
    final_admin = updates.get("admin_username", cfg["admin_username"])
    if final_viewer.lower() == final_admin.lower():
        raise HTTPException(status_code=400, detail="Demo and admin usernames must be different.")

    if not updates:
        return {"updated": False, "viewer_username": final_viewer, "admin_username": final_admin}

    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.app_settings.update_one({"setting_key": SETTING_KEY}, {"$set": updates})

    # Old credentials stop working right away: sign out everyone who used them,
    # except the admin making this change.
    if viewer_changed:
        await db.demo_gate_sessions.delete_many({"role": "viewer"})
    if admin_changed:
        await db.demo_gate_sessions.delete_many({"role": "admin", "token_hash": {"$ne": session["token_hash"]}})
        await db.demo_gate_sessions.update_one(
            {"token_hash": session["token_hash"]}, {"$set": {"username": final_admin}}
        )

    logger.info(f"Demo gate credentials updated (viewer={viewer_changed}, admin={admin_changed})")
    return {"updated": True, "viewer_username": final_viewer, "admin_username": final_admin}
