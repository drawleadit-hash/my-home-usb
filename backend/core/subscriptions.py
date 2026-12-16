"""
Trial, paid and expired: what a company may do today.

    trial / paid  ->  full
    then 7 days   ->  view_only  (can read, cannot change)
    then          ->  locked     (can sign in and pay, nothing else)

The state is worked out from dates on every request, so no nightly job is needed.
Data is kept; `delete_after` only tells the platform admin when the 90 days end.
Nothing is ever deleted automatically.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

TRIAL_DAYS = 30
GRACE_DAYS = 7
KEEP_DATA_DAYS = 90


def parse_dt(value) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def access_end(company: dict) -> Optional[datetime]:
    sub = company.get("subscription") or {}
    ends = [d for d in (parse_dt(sub.get("trial_ends_at")), parse_dt(sub.get("paid_until"))) if d]
    return max(ends) if ends else None


def access_state(company: dict, now: Optional[datetime] = None) -> str:
    if company.get("status") != "active":
        return "suspended"
    if (company.get("subscription") or {}).get("complimentary"):
        return "full"
    now = now or datetime.now(timezone.utc)
    end = access_end(company)
    if end is None:
        return "locked"
    if now <= end:
        return "full"
    if now <= end + timedelta(days=GRACE_DAYS):
        return "view_only"
    return "locked"


def subscription_summary(company: dict, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)
    sub = company.get("subscription") or {}
    end = access_end(company)
    paid_until = parse_dt(sub.get("paid_until"))
    if sub.get("complimentary"):
        kind = "complimentary"
    elif paid_until and paid_until >= now:
        kind = "paid"
    elif paid_until:
        kind = "expired"
    else:
        kind = "trial" if end and end >= now else "trial_ended"
    days_left = None
    if end and not sub.get("complimentary"):
        days_left = max(0, -(-int((end - now).total_seconds()) // 86400))
    return {
        "kind": kind,
        "access": access_state(company, now),
        "cycle": sub.get("cycle"),
        "ends_at": end.isoformat() if end else None,
        "days_left": days_left,
        "view_only_until": (end + timedelta(days=GRACE_DAYS)).isoformat() if end else None,
        "delete_after": (end + timedelta(days=GRACE_DAYS + KEEP_DATA_DAYS)).isoformat() if end else None,
    }
