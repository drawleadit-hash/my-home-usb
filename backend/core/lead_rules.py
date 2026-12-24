"""Rules shared by the lead, Deal Close and accountant code."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException

# Statuses a Rough Estimate (RE) can only have after the GM approved it.
GM_APPROVED_RE = {"re_approved", "sent_to_client", "client_feedback", "client_approved", "deal_closed"}
# Statuses from which the deal can be closed.
DEAL_READY_RE = {"re_approved", "client_approved", "deal_closed"}

_NOT_READY = {
    "re_requested": "Planning has not started this Rough Estimate yet. Planning must prepare it and the GM must approve it before Deal Close.",
    "re_in_progress": "Planning is still preparing this Rough Estimate. The GM must approve it before Deal Close.",
    "re_submitted": "This Rough Estimate is waiting for GM approval. Deal Close opens after the GM approves it.",
    "re_awaiting_approval": "This Rough Estimate is waiting for GM approval. Deal Close opens after the GM approves it.",
    "re_rejected": "The GM rejected this Rough Estimate. Planning must correct it and submit it again before Deal Close.",
    "sent_to_client": "The client's answer to this Rough Estimate is not recorded. Click Approved on the lead when the client agrees, then close the deal.",
    "client_feedback": "The client asked for changes to this Rough Estimate. Planning must make a new revision, or click Approved on the lead if the client now agrees.",
}


def deal_block_reason(re_project: dict) -> Optional[str]:
    """Why this estimate's deal cannot be closed, in words for the user. None when it can."""
    status = re_project.get("status")
    if status == "converted" or re_project.get("converted_to_project"):
        return "A project was already created from this Rough Estimate. Look for it in Projects."
    if status in DEAL_READY_RE:
        return None
    return _NOT_READY.get(status, "The GM must approve this Rough Estimate before Deal Close.")


def check_payment_dates(payment_entries) -> None:
    """Refuse payment and cheque dates with a mistyped year, such as 0026."""
    last_year = datetime.now(timezone.utc).year + 1
    for entry in payment_entries or []:
        dates = [("Payment date", entry.get("payment_date"))]
        dates += [("Cheque date", c.get("cheque_date")) for c in entry.get("cheque_details") or []]
        for label, value in dates:
            if not value:
                continue
            try:
                year = datetime.strptime(str(value)[:10], "%Y-%m-%d").year
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{label} '{value}' is not a valid date.")
            if not 2000 <= year <= last_year:
                raise HTTPException(status_code=400, detail=f"{label} has a wrong year ({year:04d}). Please correct it.")


def check_cheque_details(payment_entries) -> None:
    """Refuse a cheque payment without full cheque details, or whose cheques don't add up to it."""
    many = len(payment_entries or []) > 1
    for i, entry in enumerate(payment_entries or [], start=1):
        if entry.get("payment_mode") != "cheque":
            continue
        label = f"Payment {i}: " if many else ""
        cheques = entry.get("cheque_details") or []
        if not cheques:
            raise HTTPException(status_code=400, detail=f"{label}Add the cheque details (cheque number, bank, amount and date).")
        for ci, c in enumerate(cheques, start=1):
            which = f"Cheque {ci}" if len(cheques) > 1 else "Cheque"
            c = c or {}
            if not str(c.get("cheque_number") or "").strip():
                raise HTTPException(status_code=400, detail=f"{label}{which}: enter the cheque number.")
            if not str(c.get("bank_name") or "").strip():
                raise HTTPException(status_code=400, detail=f"{label}{which}: enter the bank name.")
            try:
                amount = float(c.get("amount") or 0)
            except (TypeError, ValueError):
                amount = 0
            if amount <= 0:
                raise HTTPException(status_code=400, detail=f"{label}{which}: enter the cheque amount.")
            if not c.get("cheque_date"):
                raise HTTPException(status_code=400, detail=f"{label}{which}: enter the cheque date.")
        cheque_total = sum(float((c or {}).get("amount") or 0) for c in cheques)
        if abs(cheque_total - float(entry.get("amount") or 0)) > 1:
            raise HTTPException(status_code=400, detail=f"{label}Cheque amounts must add up to the cheque payment.")
