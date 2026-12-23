"""
Payment Modes — the ways a client can pay (Cash, Cheque, HDFC Current, …)
plus any the finance team adds themselves on the Finance Board (G Pay,
PhonePe, …), and a breakdown of how much money came in through each.

- Built-in modes live in code (BUILT_IN_MODES) and can't be removed: the
  Liquidity Matrix, Close Books and the expense forms are built around them.
- Added modes live in `db.payment_modes`. Each names the account the money
  lands in (`settles_to`), so classify_payment_mode() buckets it into that
  channel tile instead of the hidden Miscellaneous bucket.
- Removing a mode that has payments on record only hides it from the payment
  forms (`active: False`); its history keeps counting under its account.
  A mode with no payments is deleted outright.
"""
import asyncio
import re
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.database import db
from core.deps import get_current_user, create_audit_log
from core.models import User, UserRole
from routes.financial import (
    REAL_PROJECTS_FILTER,
    classify_payment_mode,
    load_custom_payment_modes,
    payment_mode_key,
)

router = APIRouter()

# The accounts money can land in — the Account Liquidity Matrix channels.
ACCOUNTS = {
    "cash": "Cash",
    "current_account": "HDFC Current",
    "savings_account": "HDFC Savings",
    "cheque": "Cheque",
    "direct_transfer": "Cash DT",
}

BUILT_IN_MODES = [
    {"key": "cash", "label": "Cash", "settles_to": "cash", "color": "violet"},
    {"key": "current_account", "label": "HDFC Current", "settles_to": "current_account", "color": "orange"},
    {"key": "savings_account", "label": "HDFC Savings", "settles_to": "savings_account", "color": "primary"},
    {"key": "cheque", "label": "Cheque", "settles_to": "cheque", "color": "ink"},
    {"key": "direct_transfer", "label": "Cash DT", "settles_to": "direct_transfer", "color": "blue"},
    {"key": "escrow", "label": "Escrow", "settles_to": "current_account", "color": "amber"},
]
_BUILT_IN_KEYS = {m["key"] for m in BUILT_IN_MODES}

# Dot colours handed to added modes in turn (the frontend maps each name to
# a Tailwind class).
CUSTOM_COLORS = ["emerald", "sky", "pink", "teal", "lime", "fuchsia", "cyan", "rose", "indigo", "yellow"]

_MANAGERS = (UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT)


def _require_manager(user: User):
    if user.role not in _MANAGERS:
        raise HTTPException(status_code=403, detail="Only Super Admin or Accountant can do this")


def _public(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "key": doc["key"],
        "label": doc["label"],
        "settles_to": doc["settles_to"],
        "settles_to_label": ACCOUNTS.get(doc["settles_to"], doc["settles_to"]),
        "color": doc.get("color") or "emerald",
        "built_in": bool(doc.get("built_in")),
        "active": doc.get("active", True),
    }


async def _payments_using(key: str, label: str) -> int:
    """How many income / expense records carry this mode, in any spelling."""
    spellings = list({key, key.replace("_", " "), label, label.lower(), label.upper()})
    income = await db.income.count_documents({"payment_mode": {"$in": spellings}})
    expense = await db.recorded_expenses.count_documents({"payment_method": {"$in": spellings}})
    return income + expense


@router.get("/payment-modes")
async def list_payment_modes(user: User = Depends(get_current_user)):
    """Every mode the payment forms offer: built-ins first, then added ones.
    `removed` lists added modes taken off the forms that still have payments
    on record, so screens can still label and bucket those payments."""
    custom = await db.payment_modes.find({}, {"_id": 0}).sort("created_at", 1).to_list(200)
    return {
        "modes": [_public({**m, "built_in": True}) for m in BUILT_IN_MODES] + [_public(m) for m in custom if m.get("active", True)],
        "removed": [_public(m) for m in custom if not m.get("active", True)],
        "accounts": [{"key": k, "label": v} for k, v in ACCOUNTS.items()],
    }


class PaymentModeCreate(BaseModel):
    label: str
    settles_to: str


@router.post("/payment-modes")
async def add_payment_mode(data: PaymentModeCreate, user: User = Depends(get_current_user)):
    _require_manager(user)
    label = re.sub(r"\s+", " ", (data.label or "").strip())
    if not label:
        raise HTTPException(status_code=400, detail="Enter a name for the payment mode")
    if len(label) > 30:
        raise HTTPException(status_code=400, detail="Keep the name under 30 characters")
    if data.settles_to not in ACCOUNTS:
        raise HTTPException(status_code=400, detail="Choose the account this money lands in")
    key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not key:
        raise HTTPException(status_code=400, detail="Use letters or numbers in the name")

    if key in _BUILT_IN_KEYS or label.lower() in {m["label"].lower() for m in BUILT_IN_MODES}:
        raise HTTPException(status_code=400, detail=f"{label} is already a payment mode")

    existing = await db.payment_modes.find_one({"key": key}, {"_id": 0})
    if existing and existing.get("active", True):
        raise HTTPException(status_code=400, detail=f"{existing['label']} is already a payment mode")
    if existing:
        # Re-adding a removed mode brings it back as it was, so its past
        # payments stay in the account they were counted under.
        await db.payment_modes.update_one(
            {"key": key},
            {"$set": {"active": True, "restored_at": datetime.now(timezone.utc).isoformat(), "restored_by": user.user_id},
             "$unset": {"removed_at": "", "removed_by": ""}},
        )
        await load_custom_payment_modes()
        await create_audit_log(user.user_id, "restore", "payment_mode", key, {"label": existing["label"]})
        return {**_public({**existing, "active": True}), "restored": True}

    # Records already tagged with this name count under some account today;
    # sending them to a different one would rewrite past channel balances.
    current = classify_payment_mode(key)
    if current in ACCOUNTS and current != data.settles_to and await _payments_using(key, label):
        raise HTTPException(
            status_code=400,
            detail=f"Past {label} payments already count under {ACCOUNTS[current]}. Choose {ACCOUNTS[current]} so account balances stay the same.",
        )

    used_colors = {d.get("color") for d in await db.payment_modes.find({}, {"_id": 0, "color": 1}).to_list(200)}
    color = next((c for c in CUSTOM_COLORS if c not in used_colors), CUSTOM_COLORS[len(used_colors) % len(CUSTOM_COLORS)])
    doc = {
        "mode_id": f"pmode_{uuid.uuid4().hex[:10]}",
        "key": key,
        "label": label,
        "settles_to": data.settles_to,
        "color": color,
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user.user_id,
        "created_by_name": user.name,
    }
    await db.payment_modes.insert_one(doc)
    await load_custom_payment_modes()
    await create_audit_log(user.user_id, "create", "payment_mode", key, {"label": label, "settles_to": data.settles_to})
    return _public(doc)


@router.delete("/payment-modes/{key}")
async def remove_payment_mode(key: str, user: User = Depends(get_current_user)):
    _require_manager(user)
    if key in _BUILT_IN_KEYS:
        raise HTTPException(status_code=400, detail="Built-in payment modes can't be removed")
    doc = await db.payment_modes.find_one({"key": key, "active": {"$ne": False}}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Payment mode not found")

    used = await _payments_using(key, doc["label"])
    if used:
        await db.payment_modes.update_one(
            {"key": key},
            {"$set": {"active": False, "removed_at": datetime.now(timezone.utc).isoformat(), "removed_by": user.user_id}},
        )
    else:
        await db.payment_modes.delete_one({"key": key})
    await load_custom_payment_modes()
    await create_audit_log(user.user_id, "delete", "payment_mode", key, {"label": doc["label"], "payments_on_record": used})
    return {"removed": True, "payments_on_record": used}


@router.get("/payment-modes/analytics")
async def payment_mode_analytics(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    """Money received per payment mode for the period.

    Counts income the same way the Cashbook's channel tiles do (approved or
    legacy rows on real projects, filtered on created_at), so a mode's
    figure reconciles with its account on the Liquidity Matrix. Income still
    awaiting the accountant's approval is reported separately.
    """
    _require_manager(user)
    await load_custom_payment_modes()

    custom_docs = await db.payment_modes.find({}, {"_id": 0}).sort("created_at", 1).to_list(200)
    custom = {d["key"]: d for d in custom_docs}

    date_q: Dict[str, str] = {}
    if start_date:
        date_q["$gte"] = start_date
    if end_date:
        date_q["$lte"] = end_date + "T23:59:59"
    income_q: Dict[str, Any] = {"$or": [
        {"status": {"$in": ["approved", "pending_approval"]}},
        {"status": {"$exists": False}},
        {"status": None},
    ]}
    if date_q:
        income_q["created_at"] = date_q

    projects, incomes = await asyncio.gather(
        db.projects.find(REAL_PROJECTS_FILTER, {"_id": 0, "project_id": 1}).to_list(5000),
        db.income.find(income_q, {"_id": 0, "payment_mode": 1, "amount": 1, "status": 1, "project_id": 1, "created_at": 1}).to_list(50000),
    )
    real_pids = {p["project_id"] for p in projects}

    def mode_for(raw) -> str:
        k = payment_mode_key(raw)
        if k in custom or k == "escrow":
            return k
        bucket = classify_payment_mode(raw)
        return bucket if bucket in _BUILT_IN_KEYS else "other"

    stats: Dict[str, Dict[str, Any]] = {}
    for inc in incomes:
        if inc.get("project_id") not in real_pids:
            continue
        s = stats.setdefault(mode_for(inc.get("payment_mode")), {
            "received": 0.0, "entries": 0, "pending": 0.0, "pending_entries": 0, "last_received_at": None,
        })
        amount = float(inc.get("amount") or 0)
        if inc.get("status") == "pending_approval":
            s["pending"] += amount
            s["pending_entries"] += 1
        else:
            s["received"] += amount
            s["entries"] += 1
            if (inc.get("created_at") or "") > (s["last_received_at"] or ""):
                s["last_received_at"] = inc.get("created_at")

    empty = {"received": 0.0, "entries": 0, "pending": 0.0, "pending_entries": 0, "last_received_at": None}
    rows: List[Dict[str, Any]] = []
    for m in BUILT_IN_MODES:
        rows.append({**_public({**m, "built_in": True}), **stats.get(m["key"], empty)})
    for d in custom_docs:
        s = stats.get(d["key"])
        # Removed modes only appear while they still have money in the period.
        if d.get("active", True) or s:
            rows.append({**_public(d), **(s or empty)})
    if "other" in stats:
        rows.append({
            "key": "other", "label": "Other", "settles_to": None, "settles_to_label": "Petty cash, suspense or untagged",
            "color": "slate", "built_in": True, "active": True, **stats["other"],
        })

    total_received = sum(r["received"] for r in rows)
    for r in rows:
        r["received"] = round(r["received"], 2)
        r["pending"] = round(r["pending"], 2)
        r["share_pct"] = round(r["received"] / total_received * 100, 1) if total_received else 0
    rows.sort(key=lambda r: (-r["received"], -r["pending"], r["label"]))

    return {
        "modes": rows,
        "total_received": round(total_received, 2),
        "total_entries": sum(r["entries"] for r in rows),
        "total_pending": round(sum(r["pending"] for r in rows), 2),
        "pending_entries": sum(r["pending_entries"] for r in rows),
        "start_date": start_date,
        "end_date": end_date,
    }

