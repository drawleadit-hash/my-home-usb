"""
Employee records for companies on the standard engine.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import List, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pymongo import ReturnDocument

from core.database import db
from hr_engine.payslip import EARNINGS, full_gross
from hr_engine.workdays import day_of, now_ist

Money = Optional[float]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _money():
    return Field(None, ge=0, le=10_000_000)


def _text(size=200):
    return Field(None, max_length=size)


class StaffIn(BaseModel):
    """Everything HR can type about an employee. Other fields are refused, so status,
    login link and similar can only change through their own actions."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Optional[str] = Field(None, min_length=1, max_length=100)
    employee_code: Optional[str] = _text(30)
    email: Optional[str] = _text()
    phone: Optional[str] = _text(20)
    department: Optional[str] = _text(60)
    designation: Optional[str] = _text(60)
    date_of_joining: Optional[str] = None
    date_of_birth: Optional[str] = None
    last_working_day: Optional[str] = None
    shift_id: Optional[str] = _text(40)
    weekly_offs: Optional[List[int]] = Field(None, max_length=6)
    reporting_manager_id: Optional[str] = _text(60)
    work_location: Optional[str] = _text()
    gender: Optional[str] = _text(20)
    marital_status: Optional[str] = _text(20)
    blood_group: Optional[str] = _text(10)
    father_name: Optional[str] = _text()
    mother_name: Optional[str] = _text()
    spouse_name: Optional[str] = _text()
    qualification: Optional[str] = _text()
    previous_employer: Optional[str] = _text()
    current_address: Optional[str] = _text(500)
    permanent_address: Optional[str] = _text(500)
    emergency_contact_name: Optional[str] = _text()
    emergency_contact_relation: Optional[str] = _text(60)
    emergency_contact_phone: Optional[str] = _text(20)
    notes: Optional[str] = _text(1000)
    # Salary per month
    basic_salary: Money = _money()
    da: Money = _money()
    hra: Money = _money()
    ta: Money = _money()
    other_allowances: Money = _money()
    tds: Money = _money()
    other_deductions: Money = _money()
    loan_balance: Money = _money()
    loan_instalment: Money = _money()
    # Government numbers
    aadhar_number: Optional[str] = _text(20)
    pan_number: Optional[str] = _text(20)
    uan_number: Optional[str] = _text(20)
    esi_number: Optional[str] = _text(20)
    pf_applicable: Optional[bool] = None
    eps_member: Optional[bool] = None
    esi_applicable: Optional[bool] = None
    pt_applicable: Optional[bool] = None
    # Bank
    bank_name: Optional[str] = _text(100)
    account_number: Optional[str] = _text(30)
    ifsc_code: Optional[str] = _text(20)
    payment_method: Optional[Literal["bank_transfer", "cash", "cheque", "upi"]] = None
    # Days already left (or already used, as a minus number) when the company started here
    leave_opening: Optional[dict] = None

    @field_validator("date_of_joining", "date_of_birth", "last_working_day")
    @classmethod
    def _date(cls, value):
        if not value:
            return None
        found = day_of(value)
        if not found or not "1930-01-01" <= found <= "2100-01-01":
            raise ValueError("Enter a valid date")
        return found

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        if not value:
            return None
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value):
            raise ValueError("Enter a valid email address")
        return value.lower()

    @field_validator("aadhar_number")
    @classmethod
    def _aadhaar(cls, value):
        value = re.sub(r"[\s-]", "", value or "")
        if value and not re.match(r"^\d{12}$", value):
            raise ValueError("An Aadhaar number has 12 digits")
        return value

    @field_validator("pan_number")
    @classmethod
    def _pan(cls, value):
        value = (value or "").upper()
        if value and not re.match(r"^[A-Z]{5}\d{4}[A-Z]$", value):
            raise ValueError("A PAN looks like ABCDE1234F")
        return value

    @field_validator("uan_number")
    @classmethod
    def _uan(cls, value):
        value = re.sub(r"\s", "", value or "")
        if value and not re.match(r"^\d{12}$", value):
            raise ValueError("A PF number (UAN) has 12 digits")
        return value

    @field_validator("esi_number")
    @classmethod
    def _esi(cls, value):
        value = re.sub(r"[\s-]", "", value or "")
        if value and not re.match(r"^(\d{10}|\d{17})$", value):
            raise ValueError("An ESI number has 10 digits")
        return value

    @field_validator("ifsc_code")
    @classmethod
    def _ifsc(cls, value):
        value = (value or "").upper()
        if value and not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", value):
            raise ValueError("An IFSC looks like HDFC0001234")
        return value

    @field_validator("account_number")
    @classmethod
    def _account(cls, value):
        value = re.sub(r"\s", "", value or "")
        if value and not re.match(r"^[A-Za-z0-9]{5,30}$", value):
            raise ValueError("Check the bank account number")
        return value

    @field_validator("weekly_offs")
    @classmethod
    def _offs(cls, value):
        if value and any(not 0 <= d <= 6 for d in value):
            raise ValueError("Check the weekly offs")
        return sorted(set(value or []))

    @field_validator("leave_opening")
    @classmethod
    def _opening(cls, value):
        clean = {}
        for code, days in (value or {}).items():
            if not isinstance(days, (int, float)) or not -366 <= days <= 366:
                raise ValueError("Check the opening leave days")
            clean[str(code)[:10]] = days
        return clean


def read_staff(data: dict) -> dict:
    """Checked values that were really sent."""
    try:
        return StaffIn(**data).model_dump(exclude_unset=True)
    except ValidationError as e:
        first = e.errors()[0]
        field = str(first["loc"][0]).replace("_", " ") if first["loc"] else ""
        message = first["msg"].replace("Value error, ", "")
        raise HTTPException(status_code=400, detail=f"{field}: {message}" if field else message)


async def _check_links(values: dict, rules: dict, staff_id: Optional[str]):
    if values.get("shift_id") and values["shift_id"] not in {s["shift_id"] for s in rules["shifts"]}:
        raise HTTPException(status_code=400, detail="Choose a shift from the list")
    manager = values.get("reporting_manager_id")
    seen = {staff_id}
    while manager:
        if manager in seen:
            raise HTTPException(status_code=400, detail="An employee cannot be their own manager, directly or through others")
        seen.add(manager)
        found = await db.staff.find_one({"staff_id": manager}, {"_id": 0, "staff_id": 1, "reporting_manager_id": 1})
        if not found:
            raise HTTPException(status_code=400, detail="Manager not found")
        manager = found.get("reporting_manager_id")
    code = values.get("employee_code")
    if code and await db.staff.find_one({"employee_code": code, "staff_id": {"$ne": staff_id}}, {"_id": 1}):
        raise HTTPException(status_code=400, detail=f"Employee code {code} is already used")
    email = values.get("email")
    if email and await db.staff.find_one({"email": email, "staff_id": {"$ne": staff_id}, "status": "active"}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="Another employee already has this email")


async def next_code() -> str:
    """EMP0001, EMP0002... A number is never used twice, even after a delete."""
    while True:
        counter = await db.counters.find_one_and_update(
            {"_id": "employee_code"}, {"$inc": {"value": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
        code = f"EMP{counter['value']:04d}"
        if not await db.staff.find_one({"employee_code": code}, {"_id": 1}):
            return code


def _with_totals(staff: dict) -> dict:
    gross = float(full_gross(staff))
    staff["gross_salary"] = int(gross) if gross.is_integer() else gross
    return staff


async def create_staff(data: dict, rules: dict, created_by: str) -> dict:
    values = read_staff(data)
    if not values.get("name"):
        raise HTTPException(status_code=400, detail="Enter the employee's name")
    await _check_links(values, rules, None)
    staff = {
        "staff_id": f"staff_{uuid.uuid4().hex[:12]}",
        "status": "active",
        **{key: 0 for key, _ in EARNINGS}, "tds": 0, "other_deductions": 0, "loan_balance": 0, "loan_instalment": 0,
        "payment_method": "bank_transfer",
        "linked_user_id": None,
        **{k: v for k, v in values.items() if v is not None},
        "created_by": created_by, "created_at": now_iso(), "updated_at": now_iso(),
    }
    if not staff.get("employee_code"):
        staff["employee_code"] = await next_code()
    await db.staff.insert_one(_with_totals(dict(staff)))
    return _with_totals(staff)


async def update_staff(staff_id: str, data: dict, rules: dict) -> dict:
    before = await db.staff.find_one({"staff_id": staff_id}, {"_id": 0})
    if not before:
        raise HTTPException(status_code=404, detail="Employee not found")
    values = read_staff(data)
    if "name" in values and not values["name"]:
        raise HTTPException(status_code=400, detail="Enter the employee's name")
    if "employee_code" in values and not values["employee_code"]:
        del values["employee_code"]
    await _check_links(values, rules, staff_id)
    number_fields = {key for key, _ in EARNINGS} | {"tds", "other_deductions", "loan_balance", "loan_instalment"}
    values = {k: (0 if v is None and k in number_fields else v) for k, v in values.items()}
    after = _with_totals({**before, **values, "updated_at": now_iso()})
    joined, left = after.get("date_of_joining"), after.get("last_working_day")
    if joined and left and day_of(left) < day_of(joined):
        raise HTTPException(status_code=400, detail="The last working day is before the joining date")
    await db.staff.update_one({"staff_id": staff_id}, {"$set": {
        **values, "gross_salary": after["gross_salary"], "updated_at": after["updated_at"]}})

    # Name and phone are the same person on the login. The login email only changes on
    # the login screen, so editing a profile can never move an account to someone else.
    login = {k: values[k] for k in ("name", "phone") if values.get(k)}
    if after.get("linked_user_id") and login:
        await db.users.update_one({"user_id": after["linked_user_id"]}, {"$set": login})
    return after


async def end_employment(staff_id: str, user, last_day: Optional[str], reason: Optional[str], rehire: Optional[str]) -> dict:
    staff = await db.staff.find_one({"staff_id": staff_id}, {"_id": 0})
    if not staff:
        raise HTTPException(status_code=404, detail="Employee not found")
    if staff.get("linked_user_id") == user.user_id:
        raise HTTPException(status_code=400, detail="You cannot end your own employment")
    login = await db.users.find_one({"user_id": staff.get("linked_user_id")}, {"_id": 0, "role": 1}) if staff.get("linked_user_id") else None
    if login and login["role"] == "super_admin" and user.role != "super_admin":
        raise HTTPException(status_code=403, detail="HR cannot end the owner's employment")
    last_day = day_of(last_day) or staff.get("last_working_day") or now_ist().date().isoformat()
    joined = day_of(staff.get("date_of_joining"))
    if joined and last_day < joined:
        raise HTTPException(status_code=400, detail="The last working day is before the joining date")
    await db.staff.update_one({"staff_id": staff_id}, {"$set": {
        "status": "terminated", "last_working_day": last_day, "exit_reason": reason,
        "rehire_eligibility": rehire if rehire in ("eligible", "not_eligible") else None,
        "terminated_by": user.user_id, "terminated_by_name": user.name, "terminated_at": now_iso(), "updated_at": now_iso()}})
    await db.leave_requests.update_many({"staff_id": staff_id, "status": "pending"},
                                        {"$set": {"status": "cancelled", "remarks": "Employee left"}})
    if staff.get("linked_user_id"):
        await db.users.update_one({"user_id": staff["linked_user_id"]}, {"$set": {"is_active": False}})
        await db.user_sessions.delete_many({"user_id": staff["linked_user_id"]})
    return {"message": "Employment ended", "last_working_day": last_day}


async def delete_staff(staff_id: str) -> dict:
    """Remove an employee added by mistake. People with a salary record are kept,
    because the law asks employers to keep wage records."""
    staff = await db.staff.find_one({"staff_id": staff_id}, {"_id": 0, "status": 1})
    if not staff:
        raise HTTPException(status_code=404, detail="Employee not found")
    if staff.get("status") != "terminated":
        raise HTTPException(status_code=400, detail="Only employees who have left can be deleted")
    if await db.payroll_v2.find_one({"staff_id": staff_id}, {"_id": 1}):
        raise HTTPException(status_code=400, detail="This employee has salary records, which must be kept.")
    from core.storage import delete_object
    async for doc in db.hr_documents.find({"staff_id": staff_id}, {"_id": 0, "storage_path": 1}):
        delete_object(doc["storage_path"])
    for name in ("hr_documents", "attendance", "leave_requests", "staff"):
        await db[name].delete_many({"staff_id": staff_id})
    await db.staff.update_many({"reporting_manager_id": staff_id}, {"$set": {"reporting_manager_id": None}})
    return {"message": "Employee deleted"}


IMPORT_DATES = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y")
IMPORT_MONEY = {key for key, _ in EARNINGS} | {"tds", "other_deductions", "loan_balance", "loan_instalment"}
IMPORT_FIELDS = set(StaffIn.model_fields) - {"leave_opening", "weekly_offs", "reporting_manager_id", "shift_id"}


def _import_row(row: dict) -> dict:
    values = {}
    for key, value in row.items():
        text = str(value if value is not None else "").strip()
        if key not in IMPORT_FIELDS or text in ("", "-"):
            continue
        if key in IMPORT_MONEY:
            try:
                values[key] = float(text.replace(",", ""))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ')}: '{text[:30]}' is not a number")
        elif key in ("date_of_joining", "date_of_birth", "last_working_day"):
            for pattern in IMPORT_DATES:
                try:
                    values[key] = datetime.strptime(text[:11], pattern).date().isoformat()
                    break
                except ValueError:
                    continue
            else:
                raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ')}: '{text[:30]}' is not a date (use 31-12-2026)")
        elif key in ("pf_applicable", "eps_member", "esi_applicable", "pt_applicable"):
            values[key] = text.lower() in ("yes", "y", "true", "1")
        else:
            # Excel turns long numbers into 6.06602E+11; the lost digits cannot be recovered.
            if key in ("aadhar_number", "account_number", "uan_number", "esi_number") and re.match(r"^\d(\.\d+)?[eE]\+?\d+$", text):
                raise HTTPException(status_code=400, detail=f"{key.replace('_', ' ')}: Excel shortened this number. Format the column as text.")
            values[key] = text
    if "payment_method" in values:
        values["payment_method"] = values["payment_method"].lower().replace(" ", "_")
    return values


async def import_staff(rows: List[dict], rules: dict, created_by: str) -> dict:
    """Add or update employees from a sheet. A row matches an existing employee by
    code, then email. Only filled cells change an existing employee."""
    if not rows:
        raise HTTPException(status_code=400, detail="The sheet has no employees")
    if len(rows) > 2000:
        raise HTTPException(status_code=400, detail="Import up to 2,000 employees at a time")
    result = {"imported": 0, "updated": 0, "skipped_duplicates": 0, "skipped_invalid": 0,
              "errors": [], "warnings": [], "info": [], "total": len(rows)}
    for number, row in enumerate(rows, 2):  # row 1 of the sheet has the titles
        name = str((row or {}).get("name") or "").strip()[:60]
        try:
            values = _import_row(row)
            existing = None
            for key in ("employee_code", "email"):
                if values.get(key) and not existing:
                    wanted = values[key].lower() if key == "email" else values[key]
                    existing = await db.staff.find_one({key: wanted}, {"_id": 0, "staff_id": 1})
            if existing:
                await update_staff(existing["staff_id"], values, rules)
                result["updated"] += 1
            else:
                await create_staff(values, rules, created_by)
                result["imported"] += 1
        except HTTPException as e:
            result["skipped_invalid"] += 1
            result["errors"].append(f"Row {number} ({name or 'no name'}): {e.detail}")
    return result
