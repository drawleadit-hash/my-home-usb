"""
"My space": what every employee can see about themselves, a manager's leave
requests, and HR documents. For companies on the standard engine.
"""
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response

from core.database import db
from core.deps import get_current_user
from core.models import User, UserRole
from hr_engine import leave as leave_rules
from hr_engine.attendance import day_list, month_totals, records_by_staff
from hr_engine.settings import require_standard
from hr_engine.workdays import now_ist, shift_for, summarise_month, weekly_offs_for

router = APIRouter()

MY_FIELDS = ("staff_id", "name", "employee_code", "email", "phone", "department", "designation", "date_of_joining",
             "date_of_birth", "gender", "blood_group", "current_address", "emergency_contact_name",
             "emergency_contact_phone", "uan_number", "esi_number", "work_location")


async def my_staff(user: User = Depends(get_current_user)) -> dict:
    staff = await db.staff.find_one({"linked_user_id": user.user_id}, {"_id": 0})
    if not staff:
        raise HTTPException(status_code=404, detail="Your login is not linked to an employee record. Please ask HR.")
    return staff


@router.get("/hr/me")
async def my_profile(user: User = Depends(get_current_user), rules: dict = Depends(require_standard)):
    staff = await db.staff.find_one({"linked_user_id": user.user_id}, {"_id": 0})
    today = now_ist().date()
    common = {
        "holidays": [h for h in rules["holidays"] if h["date"][:4] in (str(today.year), str(today.year + 1))],
        "leave_types": [{"code": code, "name": info["name"], "paid": info["paid"]} for code, info in rules["leave_limits"].items()],
        "require_gps": rules["require_gps"],
        "today": today.isoformat(),
    }
    if not staff:
        return {"staff": None, "is_manager": False, **common}
    manager = await db.staff.find_one({"staff_id": staff.get("reporting_manager_id")}, {"_id": 0, "name": 1}) \
        if staff.get("reporting_manager_id") else None
    return {
        "staff": {k: staff.get(k) for k in MY_FIELDS},
        "shift": shift_for(staff, rules),
        "weekly_offs": sorted(weekly_offs_for(staff, rules)),
        "manager": manager["name"] if manager else None,
        "is_manager": bool(await db.staff.find_one({"reporting_manager_id": staff["staff_id"], "status": "active"}, {"_id": 1})),
        "leave_balance": await leave_rules.balance_for(staff, rules),
        "loan_balance": staff.get("loan_balance") or 0,
        **common,
    }


@router.get("/hr/me/attendance")
async def my_month(year: int, month: int, staff: dict = Depends(my_staff), rules: dict = Depends(require_standard)):
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise HTTPException(status_code=400, detail="Choose a month")
    records = (await records_by_staff(year, month, staff["staff_id"])).get(staff["staff_id"], [])
    summary = summarise_month(staff, records, rules, year, month, now_ist().date().isoformat())
    return {"days": day_list(summary, records), "summary": month_totals(summary)}


@router.get("/hr/me/payslips")
async def my_payslips(staff: dict = Depends(my_staff), rules: dict = Depends(require_standard)):
    """Only approved months. A draft can still change."""
    return await db.payroll_v2.find(
        {"staff_id": staff["staff_id"], "status": {"$in": ["approved", "paid"]}},
        {"_id": 0, "year": 1, "month": 1, "gross_earnings": 1, "total_deductions": 1, "net_pay": 1, "status": 1, "paid_on": 1}
    ).sort([("year", -1), ("month", -1)]).to_list(120)


# ==================== Manager ====================

@router.get("/hr/team/leave")
async def team_leave(staff: dict = Depends(my_staff), rules: dict = Depends(require_standard)):
    team = await db.staff.find({"reporting_manager_id": staff["staff_id"]}, {"_id": 0, "staff_id": 1}).to_list(None)
    return await db.leave_requests.find({"staff_id": {"$in": [s["staff_id"] for s in team]}}, {"_id": 0}) \
        .sort([("created_at", -1)]).to_list(200)


@router.post("/hr/leave/{leave_id}/cancel")
async def cancel_leave(leave_id: str, user: User = Depends(get_current_user), rules: dict = Depends(require_standard)):
    return await leave_rules.cancel(leave_id, user)


# ==================== Documents ====================

# Shown inside the browser; anything else is always downloaded, never opened as a page.
SHOWN = {"application/pdf", "image/png", "image/jpeg", "image/webp"}
DOCUMENT_TYPES = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
                  "doc": "application/msword",
                  "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


@router.get("/hr/me/documents")
async def my_documents(staff: dict = Depends(my_staff), rules: dict = Depends(require_standard)):
    return await db.hr_documents.find({"staff_id": staff["staff_id"]}, {"_id": 0, "storage_path": 0}).sort("created_at", -1).to_list(200)


async def _document(file_id: str, user: User) -> dict:
    doc = await db.hr_documents.find_one({"file_id": file_id}, {"_id": 0})
    if doc and user.role not in (UserRole.SUPER_ADMIN, UserRole.HR):
        staff = await db.staff.find_one({"linked_user_id": user.user_id}, {"_id": 0, "staff_id": 1})
        if not staff or staff["staff_id"] != doc["staff_id"]:
            doc = None  # the same answer as a file that does not exist
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


@router.get("/hr/documents/{file_id}")
async def open_document(file_id: str, download: Optional[bool] = False, user: User = Depends(get_current_user)):
    from core.storage import get_object

    doc = await _document(file_id, user)
    try:
        content, _ = get_object(doc["storage_path"])
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="The file is missing")
    extension = doc["storage_path"].rsplit(".", 1)[-1].lower()
    media = DOCUMENT_TYPES.get(extension, "application/octet-stream")
    how = "inline" if media in SHOWN and not download else "attachment"
    return Response(content=content, media_type=media, headers={
        "Content-Disposition": f"{how}; filename*=UTF-8''{quote(doc.get('original_filename') or 'document')}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/hr/documents/{file_id}")
async def delete_document(file_id: str, user: User = Depends(get_current_user), rules: dict = Depends(require_standard)):
    from core.storage import delete_object

    if user.role not in (UserRole.SUPER_ADMIN, UserRole.HR):
        raise HTTPException(status_code=403, detail="Permission denied")
    doc = await _document(file_id, user)
    delete_object(doc["storage_path"])
    await db.hr_documents.delete_one({"file_id": file_id})
    for field in ("resume_file_id", "profile_photo_id", "aadhar_doc_id", "pan_doc_id"):
        await db.staff.update_one({"staff_id": doc["staff_id"], field: file_id}, {"$set": {field: None}})
    return {"message": "Document deleted"}
