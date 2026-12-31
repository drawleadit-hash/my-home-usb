"""Sign-in for Drawlead Super Admin: email and password, a cookie of its own, 12-hour sessions."""
import hashlib
import secrets
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from saas_admin.store import db, now
from security import rate_limiter

router = APIRouter()

COOKIE = "saas_admin_session"
COOKIE_PATH = "/api/saas-admin"
SESSION_HOURS = 12


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    from routes.auth import _real_client_ip
    return _real_client_ip(request)


def limit(key: str, times: int, seconds: int):
    if not rate_limiter.check_rate_limit(f"saas-admin:{key}", times, seconds):
        raise HTTPException(status_code=429, detail="Too many tries. Please wait a few minutes.")


async def hashed(password: str) -> str:
    from routes.auth import hash_password
    return await run_in_threadpool(hash_password, password)


async def matches(password: str, saved: str) -> bool:
    from routes.auth import verify_password
    return await run_in_threadpool(verify_password, password, saved)


async def current_admin(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    session = await db.sessions.find_one({"token_hash": hash_token(token)}) if token else None
    if not session or session["expires_at"].replace(tzinfo=now().tzinfo) < now():
        raise HTTPException(status_code=401, detail="Please sign in")
    admin = await db.admins.find_one({"admin_id": session["admin_id"], "is_active": True}, {"_id": 0, "password_hash": 0})
    if not admin:
        raise HTTPException(status_code=401, detail="Please sign in")
    return admin


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: Annotated[str, Field(max_length=200)]
    password: Annotated[str, Field(max_length=72)]


_nobody = None


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response):
    global _nobody
    email = body.email.lower()
    limit(f"login-ip:{client_ip(request)}", 30, 300)
    limit(f"login:{email}", 10, 300)
    admin = await db.admins.find_one({"email": email, "is_active": True})
    if not admin:
        _nobody = _nobody or await hashed(secrets.token_hex(8))
        await matches(body.password, _nobody)  # the same time as a real check
    if not admin or not await matches(body.password, admin["password_hash"]):
        raise HTTPException(status_code=401, detail="The email or password is not correct")
    token = secrets.token_urlsafe(40)
    await db.sessions.insert_one({"token_hash": hash_token(token), "admin_id": admin["admin_id"], "ip": client_ip(request),
                                  "created_at": now().isoformat(), "expires_at": now() + timedelta(hours=SESSION_HOURS)})
    await db.admins.update_one({"admin_id": admin["admin_id"]}, {"$set": {"last_login_at": now().isoformat()}})
    host = (request.url.hostname or "").lower()
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, path=COOKIE_PATH, httponly=True, samesite="strict",
                        secure=host not in ("localhost", "127.0.0.1"))
    return {"name": admin["name"], "email": admin["email"]}


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await db.sessions.delete_one({"token_hash": hash_token(token)})
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"signed_out": True}


@router.get("/auth/me")
async def me(admin: dict = Depends(current_admin)):
    return {"name": admin["name"], "email": admin["email"]}
