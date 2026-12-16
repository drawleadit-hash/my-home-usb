"""
Sends email through Resend.

On a test computer set MAIL_OUTBOX_DIR instead: each email is then saved as an
HTML file in that folder and nothing leaves the computer.
"""
import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import resend
from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException

logger = logging.getLogger(__name__)


def _outbox_dir() -> str:
    return os.environ.get("MAIL_OUTBOX_DIR", "").strip()


def email_ready() -> bool:
    return bool(_outbox_dir() or os.environ.get("RESEND_API_KEY"))


def clean_email(text: str) -> str:
    """Checked, small-letter email. Uses the same rules as the User model: a login with
    an email the model refuses could never sign in."""
    try:
        return validate_email((text or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise HTTPException(status_code=400, detail="Enter a valid email address")


def email_page(brand: str, title: str, body_html: str, button_text: str = "", button_url: str = "") -> str:
    """One plain layout for all SaaS emails. Callers must escape user text."""
    button = (
        f'<p style="text-align:center;margin:28px 0"><a href="{button_url}" style="background:#B14E2F;color:#fff;'
        f'padding:13px 28px;text-decoration:none;border-radius:8px;font-weight:bold;display:inline-block">{button_text}</a></p>'
        if button_url else ""
    )
    return (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;color:#1c1917">'
        f'<div style="padding:18px 24px;border-bottom:3px solid #B14E2F;font-size:18px;font-weight:bold">{brand}</div>'
        f'<div style="padding:24px"><h2 style="margin:0 0 12px;font-size:20px">{title}</h2>'
        f'<div style="font-size:15px;line-height:1.55;color:#44403c">{body_html}</div>{button}</div></div>'
    )


async def send_email(to_email: str, subject: str, html: str) -> bool:
    """True when the email was handed over. Never raises."""
    outbox = _outbox_dir()
    if outbox:
        folder = Path(outbox)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        safe_to = re.sub(r"[^a-zA-Z0-9@._-]", "_", to_email)
        safe_subject = subject.replace("--", "-")
        (folder / f"{stamp}_{safe_to}.html").write_text(
            f"<!-- to: {safe_to} | subject: {safe_subject} -->\n{html}", encoding="utf-8")
        return True
    key = os.environ.get("RESEND_API_KEY", "")
    if not key:
        logger.warning("Email not sent: RESEND_API_KEY is not set")
        return False
    resend.api_key = key
    sender = os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")
    try:
        await asyncio.to_thread(resend.Emails.send, {"from": sender, "to": [to_email], "subject": subject, "html": html})
        return True
    except Exception as e:
        logger.error(f"Email failed: {e}")
        return False
