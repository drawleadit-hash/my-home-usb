"""
Payment Modes — the ways a client can pay (Cash, Cheque, HDFC Current, …)
plus any the finance team adds themselves on the Finance Board (G Pay,
PhonePe, …), the accounts that money lands in, and a breakdown of how much
money came in through each mode.

Accounts (the Account Liquidity Matrix channels):
- Five built-in accounts live in code (DEFAULT_ACCOUNTS). They can be
  renamed: the new name is a `built_in: True` row in `db.payment_accounts`.
  Their keys never change, so every past payment stays where it was.
- Added accounts (a second bank, …) are rows in `db.payment_accounts`. Each
  also gets a payment mode of the same name and key, so clients can pay
  into it. load_custom_payment_modes() buckets the account's key into
  itself, so it gets its own Liquidity Matrix tile.
- An added account can be deleted only while nothing has been recorded in it.

Modes:
- Built-in modes live in code (BUILT_IN_MODES). A built-in mode for one of
  the built-in accounts carries that account's (possibly renamed) name.
  Removing one only takes it off the payment forms (a row in
  `db.hidden_payment_modes`); its payments keep counting as before.
  Adding it again puts it back.
- Added modes live in `db.payment_modes`. Each names the account the money
  lands in (`settles_to`), so classify_payment_mode() buckets it into that
  channel tile instead of the hidden Miscellaneous bucket.
- Removing an added mode that has payments on record only hides it from the
  payment forms (`active: False`); its history keeps counting under its
  account. A mode with no payments is deleted outright.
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

# The built-in accounts money can land in, with their default names.
DEFAULT_ACCOUNTS = {
    "cash": "Cash",
    "current_account": "HDFC Current",
    "savings_account": "HDFC Savings",
    "cheque": "Cheque",
    "direct_transfer": "Cash DT",
}
# Dot colours, matching the Account Liquidity Matrix.
ACCOUNT_COLORS = {
    "cash": "violet",
    "current_account": "orange",
    "savings_account": "primary",
    "cheque": "ink",
    "direct_transfer": "blue",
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

# Dot colours handed to added modes and accounts in turn (the frontend maps
# each name to a Tailwind class).
CUSTOM_COLORS = ["emerald", "sky", "pink", "teal", "lime", "fuchsia", "cyan", "rose", "indigo", "yellow"]

_MANAGERS = (UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT)


def _require_manager(user: User):
    if user.role not in _MANAGERS:
        raise HTTPException(status_code=403, detail="Only Super Admin or Accountant can do this")


def _clean_label(raw: Optional[str], what: str) -> str:
    label = re.sub(r"\s+", " ", (raw or "").strip())
    if not label:
        raise HTTPException(status_code=400, detail=f"Enter a name for the {what}")
    if len(label) > 30:
        raise HTTPException(status_code=400, detail="Keep the name under 30 characters")
    return label


def _key_for(label: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    if not key:
        raise HTTPException(status_code=400, detail="Use letters or numbers in the name")
    return key


async def _accounts() -> List[Dict[str, Any]]:
    """Every account money can land in: the built-ins (under their current
    names), then the added ones, oldest first."""
    docs = await db.payment_accounts.find({}, {"_id": 0}).sort("created_at", 1).to_list(100)
    renamed = {d["key"]: d.get("label") for d in docs if d.get("built_in") and d.get("label")}
    out = [{
        "key": k,
        "label": renamed.get(k) or default,
        "default_label": default,
        "renamed": bool(renamed.get(k)) and renamed[k] != default,
        "built_in": True,
        "color": ACCOUNT_COLORS[k],
    } for k, default in DEFAULT_ACCOUNTS.items()]
    out += [{
        "key": d["key"],
        "label": d["label"],
        "default_label": d["label"],
        "renamed": False,
        "built_in": False,
        "color": d.get("color") or "emerald",
    } for d in docs if not d.get("built_in")]
    return out


def _names(accounts: List[Dict[str, Any]]) -> Dict[str, str]:
    return {a["key"]: a["label"] for a in accounts}


def _public(doc: Dict[str, Any], names: Dict[str, str]) -> Dict[str, Any]:
    return {
        "key": doc["key"],
        "label": doc["label"],
        "settles_to": doc["settles_to"],
        "settles_to_label": names.get(doc["settles_to"], doc["settles_to"]),
        "color": doc.get("color") or "emerald",
        "built_in": bool(doc.get("built_in")),
        "active": doc.get("active", True),
    }


async def _hidden_built_ins() -> set:
    """Keys of built-in modes taken off the payment forms."""
    docs = await db.hidden_payment_modes.find({}, {"_id": 0, "key": 1}).to_list(50)
    return {d["key"] for d in docs if d.get("key") in _BUILT_IN_KEYS}


def _built_in(m: Dict[str, Any], hidden: set, names: Dict[str, str]) -> Dict[str, Any]:
    # The built-in mode for a built-in account is called whatever the account is.
    label = names.get(m["key"], m["label"]) if m["key"] in DEFAULT_ACCOUNTS else m["label"]
    return _public({**m, "label": label, "built_in": True, "active": m["key"] not in hidden}, names)


async def _payments_using(key: str, label: str) -> int:
    """How many income / expense records carry this mode, in any spelling."""
    spellings = list({key, key.replace("_", " "), label, label.lower(), label.upper()})
    income = await db.income.count_documents({"payment_mode": {"$in": spellings}})
    expense = await db.recorded_expenses.count_documents({"payment_method": {"$in": spellings}})
    return income + expense


async def _next_color() -> str:
    used = {d.get("color") for d in await db.payment_modes.find({}, {"_id": 0, "color": 1}).to_list(200)}
    used |= {d.get("color") for d in await db.payment_accounts.find({"built_in": {"$ne": True}}, {"_id": 0, "color": 1}).to_list(100)}
    return next((c for c in CUSTOM_COLORS if c not in used), CUSTOM_COLORS[len(used) % len(CUSTOM_COLORS)])


@router.get("/payment-modes")
async def list_payment_modes(user: User = Depends(get_current_user)):
    """Every mode the payment forms offer: built-ins first, then added ones.
    `removed` lists modes taken off the forms that still have payments on
    record, so screens can still label and bucket those payments.
    `accounts` lists where money can land, under their current names."""
    accounts = await _accounts()
    names = _names(accounts)
    custom = await db.payment_modes.find({}, {"_id": 0}).sort("created_at", 1).to_list(200)
    hidden = await _hidden_built_ins()
    built_ins = [_built_in(m, hidden, names) for m in BUILT_IN_MODES]
    return {
        "modes": [m for m in built_ins if m["active"]] + [_public(m, names) for m in custom if m.get("active", True)],
        "removed": [m for m in built_ins if not m["active"]] + [_public(m, names) for m in custom if not m.get("active", True)],
        "accounts": accounts,
    }


class PaymentModeCreate(BaseModel):
    label: str
    settles_to: str


@router.post("/payment-modes")
async def add_payment_mode(data: PaymentModeCreate, user: User = Depends(get_current_user)):
    _require_manager(user)
    label = _clean_label(data.label, "payment mode")
    accounts = await _accounts()
    names = _names(accounts)
    if data.settles_to not in names:
        raise HTTPException(status_code=400, detail="Choose the account this money lands in")
    key = _key_for(label)
    settles_to = data.settles_to

    hidden = await _hidden_built_ins()
    built_in = next((m for m in BUILT_IN_MODES
                     if m["key"] == key or _built_in(m, hidden, names)["label"].lower() == label.lower()), None)
    if built_in:
        name = _built_in(built_in, hidden, names)["label"]
        if built_in["key"] not in hidden:
            raise HTTPException(status_code=400, detail=f"{name} is already a payment mode")
        # A built-in mode always lands in its own account.
        await db.hidden_payment_modes.delete_many({"key": built_in["key"]})
        await create_audit_log(user.user_id, "restore", "payment_mode", built_in["key"], {"label": name})
        return {**_built_in(built_in, set(), names), "restored": True}

    # An added account's own mode always lands in that account.
    if any(a["key"] == key and not a["built_in"] for a in accounts):
        settles_to = key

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
        return {**_public({**existing, "active": True}, names), "restored": True}

    # Records already tagged with this name count under some account today;
    # sending them to a different one would rewrite past channel balances.
    current = classify_payment_mode(key)
    if current in names and current != settles_to and await _payments_using(key, label):
        raise HTTPException(
            status_code=400,
            detail=f"Past {label} payments already count under {names[current]}. Choose {names[current]} so account balances stay the same.",
        )

    doc = {
        "mode_id": f"pmode_{uuid.uuid4().hex[:10]}",
        "key": key,
        "label": label,
        "settles_to": settles_to,
        "color": await _next_color(),
        "active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user.user_id,
        "created_by_name": user.name,
    }
    await db.payment_modes.insert_one(doc)
    await load_custom_payment_modes()
    await create_audit_log(user.user_id, "create", "payment_mode", key, {"label": label, "settles_to": settles_to})
    return _public(doc, names)


@router.delete("/payment-modes/{key}")
async def remove_payment_mode(key: str, user: User = Depends(get_current_user)):
    _require_manager(user)
    names = _names(await _accounts())
    hidden = await _hidden_built_ins()
    on_forms = len(BUILT_IN_MODES) - len(hidden) + await db.payment_modes.count_documents({"active": {"$ne": False}})

    built_in = next((m for m in BUILT_IN_MODES if m["key"] == key), None)
    if built_in:
        name = _built_in(built_in, hidden, names)["label"]
        if key in hidden:
            raise HTTPException(status_code=404, detail=f"{name} is already off the payment forms")
        if on_forms <= 1:
            raise HTTPException(status_code=400, detail="Keep at least one payment mode on the payment forms")
        # Built-in modes are only hidden: their payments keep counting as before.
        used = await _payments_using(key, built_in["label"])
        await db.hidden_payment_modes.insert_one({
            "key": key,
            "hidden_at": datetime.now(timezone.utc).isoformat(),
            "hidden_by": user.user_id,
            "hidden_by_name": user.name,
        })
        await create_audit_log(user.user_id, "delete", "payment_mode", key, {"label": name, "payments_on_record": used})
        return {"removed": True, "payments_on_record": used}

    doc = await db.payment_modes.find_one({"key": key, "active": {"$ne": False}}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Payment mode not found")
    if on_forms <= 1:
        raise HTTPException(status_code=400, detail="Keep at least one payment mode on the payment forms")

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


# ── Accounts ────────────────────────────────────────────────────────────────

class PaymentAccountBody(BaseModel):
    label: str


async def _name_taken(label: str, except_key: str = "") -> Optional[str]:
    """The account or payment mode already called `label`, if any (ignoring
    the account `except_key` and its own payment mode)."""
    low = label.lower()
    names = _names(await _accounts())
    for k, v in names.items():
        if k != except_key and v.lower() == low:
            return v
    hidden = await _hidden_built_ins()
    for m in BUILT_IN_MODES:
        if m["key"] != except_key and _built_in(m, hidden, names)["label"].lower() == low:
            return _built_in(m, hidden, names)["label"]
    for d in await db.payment_modes.find({}, {"_id": 0, "key": 1, "label": 1}).to_list(200):
        if d["key"] != except_key and (d.get("label") or "").lower() == low:
            return d["label"]
    return None


@router.post("/payment-accounts")
async def add_payment_account(data: PaymentAccountBody, user: User = Depends(get_current_user)):
    """Add an account money can land in. It gets its own tile on the Account
    Liquidity Matrix and a payment mode of the same name on the forms."""
    _require_manager(user)
    label = _clean_label(data.label, "account")
    key = _key_for(label)
    taken = await _name_taken(label)
    if taken:
        raise HTTPException(status_code=400, detail=f"{taken} already exists. Choose another name.")
    accounts = await _accounts()
    names = _names(accounts)
    if key in names or key in _BUILT_IN_KEYS or await db.payment_modes.find_one({"key": key}):
        raise HTTPException(status_code=400, detail=f"{label} is too close to an existing name. Choose another name.")
    # Records already tagged with this name count under another account today;
    # moving them into the new one would rewrite past balances.
    current = classify_payment_mode(key)
    if current in names and await _payments_using(key, label):
        raise HTTPException(
            status_code=400,
            detail=f"Past {label} payments already count under {names[current]}. Choose another name for the account.",
        )

    now = datetime.now(timezone.utc).isoformat()
    color = await _next_color()
    await db.payment_accounts.insert_one({
        "account_id": f"pacct_{uuid.uuid4().hex[:10]}",
        "key": key,
        "label": label,
        "built_in": False,
        "color": color,
        "created_at": now,
        "created_by": user.user_id,
        "created_by_name": user.name,
    })
    await db.payment_modes.insert_one({
        "mode_id": f"pmode_{uuid.uuid4().hex[:10]}",
        "key": key,
        "label": label,
        "settles_to": key,
        "color": color,
        "active": True,
        "created_at": now,
        "created_by": user.user_id,
        "created_by_name": user.name,
    })
    await load_custom_payment_modes()
    await create_audit_log(user.user_id, "create", "payment_account", key, {"label": label})
    return {"key": key, "label": label, "built_in": False, "color": color}


@router.patch("/payment-accounts/{key}")
async def rename_payment_account(key: str, data: PaymentAccountBody, user: User = Depends(get_current_user)):
    """Rename an account. Its key stays the same, so every payment already in
    it stays there; only the name shown changes."""
    _require_manager(user)
    label = _clean_label(data.label, "account")
    account = next((a for a in await _accounts() if a["key"] == key), None)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")
    if label == account["label"]:
        return {**account}
    taken = await _name_taken(label, except_key=key)
    if taken:
        raise HTTPException(status_code=400, detail=f"{taken} already exists. Choose another name.")

    now = datetime.now(timezone.utc).isoformat()
    if account["built_in"]:
        if label == account["default_label"]:
            await db.payment_accounts.delete_many({"key": key, "built_in": True})
        else:
            await db.payment_accounts.update_one(
                {"key": key, "built_in": True},
                {"$set": {"label": label, "renamed_at": now, "renamed_by": user.user_id},
                 "$setOnInsert": {"key": key, "built_in": True, "created_at": now}},
                upsert=True,
            )
    else:
        await db.payment_accounts.update_one({"key": key, "built_in": {"$ne": True}}, {"$set": {"label": label, "renamed_at": now}})
        # The account's own payment mode carries its name.
        await db.payment_modes.update_one({"key": key}, {"$set": {"label": label}})
    await create_audit_log(user.user_id, "rename", "payment_account", key, {"from": account["label"], "to": label})
    return {**account, "label": label, "renamed": label != account["default_label"]}


@router.delete("/payment-accounts/{key}")
async def delete_payment_account(key: str, user: User = Depends(get_current_user)):
    """Delete an added account, only while nothing has been recorded in it."""
    _require_manager(user)
    if key in DEFAULT_ACCOUNTS:
        raise HTTPException(status_code=400, detail="Built-in accounts can't be deleted. You can rename them.")
    account = await db.payment_accounts.find_one({"key": key, "built_in": {"$ne": True}}, {"_id": 0})
    if not account:
        raise HTTPException(status_code=404, detail="Account not found")

    landing = await db.payment_modes.find({"settles_to": key}, {"_id": 0}).to_list(200)
    used = await _payments_using(key, account["label"])
    for m in landing:
        if m["key"] != key:
            used += await _payments_using(m["key"], m["label"])
    if used:
        raise HTTPException(
            status_code=400,
            detail=f"Payments are recorded in {account['label']}, so it can't be deleted. You can rename it instead.",
        )
    others = [m["label"] for m in landing if m["key"] != key]
    if others:
        raise HTTPException(
            status_code=400,
            detail=f"{', '.join(others)} land{'s' if len(others) == 1 else ''} in {account['label']}. Remove {'it' if len(others) == 1 else 'them'} first.",
        )

    await db.payment_accounts.delete_one({"key": key, "built_in": {"$ne": True}})
    await db.payment_modes.delete_many({"key": key})
    await load_custom_payment_modes()
    await create_audit_log(user.user_id, "delete", "payment_account", key, {"label": account["label"]})
    return {"deleted": True}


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

    names = _names(await _accounts())
    custom_docs = await db.payment_modes.find({}, {"_id": 0}).sort("created_at", 1).to_list(200)
    custom = {d["key"]: d for d in custom_docs}
    hidden = await _hidden_built_ins()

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
        return bucket if bucket in _BUILT_IN_KEYS or bucket in custom else "other"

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
    # Removed modes only appear while they still have money in the period.
    for m in BUILT_IN_MODES:
        if m["key"] not in hidden or m["key"] in stats:
            rows.append({**_built_in(m, hidden, names), **stats.get(m["key"], empty)})
    for d in custom_docs:
        s = stats.get(d["key"])
        if d.get("active", True) or s:
            rows.append({**_public(d, names), **(s or empty)})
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
