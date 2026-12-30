"""
Project Management Routes - CRUD, Search, Vendor Portal, Comprehensive View, Payment Schedule, Scope Items, Deductions, Bulk Operations, Work Order Assignments, Commitments, Notifications
Migrated from server.py monolith
"""
from fastapi import APIRouter, HTTPException, Request, Response, Depends, UploadFile, File, Form, Query, Body
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel, Field, EmailStr
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone, timedelta
from enum import Enum
import uuid
import os
import io
import json
import asyncio
import logging
import random
import hashlib
import resend
from bson import ObjectId

from core.database import db, fs
from core.roles import clean_extra_roles, holding, roles_of
from core.deps import get_current_user, create_notification, create_audit_log, send_notification_email
from security import InputValidator
from core.models import *
from core.counters import next_seq, backfill_collection
from core.lead_rules import check_cheque_details
from security import InputValidator

# Resend (transactional email) — initialised at module load so all email-OTP
# endpoints (work-order freeze, archive project, etc.) share the same client.
resend.api_key = os.environ.get("RESEND_API_KEY", "")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "onboarding@resend.dev")

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------- Sequential ID assignment ----------------
# Globally-running counters: WO → `USB-W#####`, Project → `USB-P#####`,
# FE → `USB-FE####`, RE → `USB-RE####`, Material Request → `USB-MR###`.
# Implementation lives in `core.counters` (race-safe via Mongo $inc upsert).

async def _next_work_order_number() -> str:
    return await next_seq("project_work_order_global")


@router.post("/admin/work-orders/backfill-numbers")
async def admin_backfill_work_order_numbers(user: User = Depends(get_current_user)):
    """Manual trigger to backfill `work_order_number` for legacy rows. Idempotent."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    n, seq = await backfill_collection(
        counter_key="project_work_order_global",
        collection=db.project_work_orders,
        number_field="work_order_number",
    )
    return {"ok": True, "backfilled": n, "current_seq": seq}


@router.post("/admin/projects/backfill-numbers")
async def admin_backfill_project_numbers(user: User = Depends(get_current_user)):
    """Manual trigger to backfill `project_number` (USB-P#####). Idempotent."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    n, seq = await backfill_collection(
        counter_key="project_global",
        collection=db.projects,
        number_field="project_number",
    )
    return {"ok": True, "backfilled": n, "current_seq": seq}


@router.post("/admin/final-estimates/backfill-numbers")
async def admin_backfill_fe_numbers(user: User = Depends(get_current_user)):
    """Backfill `fe.fe_number` (USB-FE####) for every project that has a saved
    Final Estimate. Idempotent.
    """
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    from core.counters import COUNTER_FORMATS
    prefix, width = COUNTER_FORMATS["final_estimate_global"]
    cursor = db.projects.find(
        {
            "fe": {"$exists": True},
            "fe.status": {"$nin": ["draft", None]},
            "$or": [
                {"fe.fe_number": {"$exists": False}},
                {"fe.fe_number": ""},
                {"fe.fe_number": None},
            ],
        },
        {"_id": 1, "fe.fe_number": 1, "fe.saved_by_planning_person_at": 1, "created_at": 1},
    ).sort([("fe.saved_by_planning_person_at", 1), ("created_at", 1)])
    missing = await cursor.to_list(20000)
    existing_max = 0
    async for d in db.projects.find(
        {"fe.fe_number": {"$regex": f"^{prefix}[0-9]+$"}},
        {"_id": 0, "fe.fe_number": 1},
    ):
        try:
            n = int(((d.get("fe") or {}).get("fe_number") or f"{prefix}0")[len(prefix):])
            if n > existing_max:
                existing_max = n
        except Exception:
            pass
    ctr = await db.counters.find_one({"_id": "final_estimate_global"}, {"_id": 0, "seq": 1}) or {}
    start = max(existing_max, int(ctr.get("seq", 0) or 0))
    for doc in missing:
        start += 1
        await db.projects.update_one(
            {"_id": doc["_id"]},
            {"$set": {"fe.fe_number": f"{prefix}{start:0{width}d}"}},
        )
    await db.counters.update_one(
        {"_id": "final_estimate_global"},
        {"$set": {"seq": start}},
        upsert=True,
    )
    return {"ok": True, "backfilled": len(missing), "current_seq": start}


@router.post("/admin/rough-estimates/backfill-numbers")
async def admin_backfill_re_numbers(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    n, seq = await backfill_collection(
        counter_key="rough_estimate_global",
        collection=db.rough_estimates,
        number_field="estimate_number",
    )
    return {"ok": True, "backfilled": n, "current_seq": seq}


@router.post("/admin/material-requests/backfill-numbers")
async def admin_backfill_mr_numbers(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    n, seq = await backfill_collection(
        counter_key="material_request_global",
        collection=db.material_requests,
        number_field="request_number",
    )
    return {"ok": True, "backfilled": n, "current_seq": seq}


# ---------------- USB Number Lookup (Super Admin global search) ----------------
@router.get("/admin/lookup")
async def admin_lookup_by_number(prefix: str, number: str, user: User = Depends(get_current_user)):
    """Super Admin global search by USB number. Resolves any of:
        prefix=USB-P  → project (returns project_id + name)
        prefix=USB-W  → work order (returns project_id, work_order_id, contractor_name)
        prefix=USB-FE → final estimate (returns project_id + project name)
        prefix=USB-RE → rough estimate (returns estimate_id + package_id + name)
        prefix=USB-MR → material request (returns request_id, project_id, material_name)
    `number` is the bare numeric suffix (e.g. `1` or `00001`). Padding-tolerant.
    """
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    prefix = (prefix or "").strip().upper()
    raw = (number or "").strip()
    if not raw or not prefix:
        raise HTTPException(status_code=400, detail="prefix and number required")
    try:
        n = int(raw.lstrip("0") or "0")
    except ValueError:
        raise HTTPException(status_code=400, detail="number must be numeric")
    if n <= 0:
        raise HTTPException(status_code=400, detail="number must be positive")

    # Padding widths must match COUNTER_FORMATS
    width = {"USB-P": 5, "USB-W": 5, "USB-FE": 4, "USB-RE": 4, "USB-MR": 3}.get(prefix)
    if not width:
        raise HTTPException(status_code=400, detail="unknown prefix")
    formatted = f"{prefix}{n:0{width}d}"

    if prefix == "USB-P":
        doc = await db.projects.find_one({"project_number": formatted}, {"_id": 0, "project_id": 1, "project_number": 1, "name": 1, "status": 1, "client_name": 1})
        if not doc:
            raise HTTPException(status_code=404, detail=f"No project found for {formatted}")
        return {
            "kind": "project",
            "number": formatted,
            "project_id": doc.get("project_id"),
            "title": doc.get("name"),
            "subtitle": doc.get("client_name") or "",
            "status": doc.get("status") or "",
            "navigate_to": f"/projects/{doc.get('project_id')}",
        }
    if prefix == "USB-W":
        doc = await db.project_work_orders.find_one({"work_order_number": formatted}, {"_id": 0, "work_order_id": 1, "work_order_number": 1, "project_id": 1, "project_name": 1, "contractor_name": 1, "contractor_type": 1, "status": 1, "total_value": 1})
        if not doc:
            raise HTTPException(status_code=404, detail=f"No work order found for {formatted}")
        return {
            "kind": "work_order",
            "number": formatted,
            "project_id": doc.get("project_id"),
            "work_order_id": doc.get("work_order_id"),
            "title": doc.get("contractor_name"),
            "subtitle": f"{doc.get('contractor_type') or '—'} · {doc.get('project_name') or ''}",
            "status": doc.get("status") or "",
            "amount": doc.get("total_value") or 0,
            "navigate_to": f"/projects/{doc.get('project_id')}?wo={doc.get('work_order_id')}",
        }
    if prefix == "USB-FE":
        doc = await db.projects.find_one({"fe.fe_number": formatted}, {"_id": 0, "project_id": 1, "name": 1, "client_name": 1, "fe": 1})
        if not doc:
            raise HTTPException(status_code=404, detail=f"No final estimate found for {formatted}")
        fe = doc.get("fe") or {}
        return {
            "kind": "final_estimate",
            "number": formatted,
            "project_id": doc.get("project_id"),
            "title": doc.get("name"),
            "subtitle": f"FE Status: {(fe.get('status') or '').replace('_', ' ').title()}",
            "status": fe.get("status") or "",
            "navigate_to": f"/projects/{doc.get('project_id')}?tab=final-estimate",
        }
    if prefix == "USB-RE":
        doc = await db.rough_estimates.find_one({"estimate_number": formatted}, {"_id": 0, "estimate_id": 1, "estimate_number": 1, "package_id": 1, "package_name": 1, "name": 1, "floor_config": 1, "total_value": 1})
        if not doc:
            raise HTTPException(status_code=404, detail=f"No rough estimate found for {formatted}")
        return {
            "kind": "rough_estimate",
            "number": formatted,
            "estimate_id": doc.get("estimate_id"),
            "package_id": doc.get("package_id"),
            "title": doc.get("name"),
            "subtitle": f"{doc.get('package_name') or ''} · {doc.get('floor_config') or ''}",
            "amount": doc.get("total_value") or 0,
            "navigate_to": "/packages",
        }
    if prefix == "USB-MR":
        doc = await db.material_requests.find_one({"request_number": formatted}, {"_id": 0, "request_id": 1, "request_number": 1, "project_id": 1, "project_name": 1, "material_name": 1, "quantity": 1, "unit": 1, "status": 1, "estimated_price": 1})
        if not doc:
            raise HTTPException(status_code=404, detail=f"No material request found for {formatted}")
        return {
            "kind": "material_request",
            "number": formatted,
            "project_id": doc.get("project_id"),
            "request_id": doc.get("request_id"),
            "title": f"{doc.get('material_name')} · {doc.get('quantity')} {doc.get('unit') or ''}",
            "subtitle": doc.get("project_name") or "",
            "status": doc.get("status") or "",
            "amount": doc.get("estimated_price") or 0,
            "navigate_to": f"/projects/{doc.get('project_id')}",
        }
    raise HTTPException(status_code=400, detail="unknown prefix")



SITE_TEAM_ROLES = (UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.ASSOCIATE_PM)
# Roles that only open the projects they are assigned to; other staff open every project.
OWN_PROJECT_ROLES = (*SITE_TEAM_ROLES, UserRole.CRE, UserRole.PLANNING_PERSON)


@router.get("/projects")
async def get_projects(include_deleted: bool = False, planning_person_id: Optional[str] = None, user: User = Depends(get_current_user)):
    # IDOR Fix: Role-based project filtering
    full_access_roles = [
        UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT,
        UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PROCUREMENT
    ]
    # Soft-deleted filter (only Super Admin can opt-in to see them)
    deleted_filter = {} if (include_deleted and user.role == UserRole.SUPER_ADMIN) else \
                     {"$or": [{"is_deleted": {"$exists": False}}, {"is_deleted": False}]}
    if user.role == UserRole.CLIENT:
        projects = await db.projects.find({"client_user_id": user.user_id, **deleted_filter}, {"_id": 0}).to_list(1000)
    elif user.limited_to(*OWN_PROJECT_ROLES):
        mine = []
        if user.role in SITE_TEAM_ROLES:
            mine += [{"assigned_to": user.user_id}, {"team_members": user.user_id}]
        if user.role == UserRole.CRE:
            # CRE only sees projects where they're explicitly on the team (assigned by
            # the Project Head via Project → Team tab as `team.cre`), OR projects they
            # originally created. Legacy strict mode: no orphan-pool visibility.
            mine += [{"team.cre": user.user_id}, {"created_by": user.user_id}]
        if user.role == UserRole.PLANNING_PERSON:
            # Planning Person only sees projects assigned to them by the Planning Head
            mine += [{"assigned_planning_person_id": user.user_id}]
        projects = await db.projects.find({"$and": [{"$or": mine}, deleted_filter]}, {"_id": 0}).to_list(1000)
    elif user.role in full_access_roles:
        # Planning Head & full-access roles can additionally narrow by planning_person_id query param
        base_filter = dict(deleted_filter)
        if planning_person_id:
            base_filter["assigned_planning_person_id"] = planning_person_id
        projects = await db.projects.find(base_filter, {"_id": 0}).to_list(1000)
    else:
        projects = await db.projects.find(deleted_filter, {"_id": 0}).to_list(1000)
    
    # Collect all project IDs for batch queries
    project_ids = [p["project_id"] for p in projects]
    
    # Batch fetch payment stages and income for all projects
    all_payment_stages = await db.payment_stages.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0}
    ).to_list(10000)
    
    all_expenses = await db.expenses.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0}
    ).to_list(10000)

    # Batch addition + deduction totals so the project list cards can show the
    # full financial summary (Scope / Additions / Deductions / Grand Total /
    # Income / Receivable / Pending Dues) without extra round-trips.
    all_additions = await db.additional_costs.find(
        {"project_id": {"$in": project_ids}, "kind": {"$ne": "deduction"}},
        {"_id": 0, "project_id": 1, "qty": 1, "price": 1, "estimated_amount": 1, "actual_amount": 1, "income_received": 1},
    ).to_list(10000)
    all_deductions_explicit = await db.additional_costs.find(
        {"project_id": {"$in": project_ids}, "kind": "deduction"},
        {"_id": 0, "project_id": 1, "amount": 1, "estimated_amount": 1, "actual_amount": 1},
    ).to_list(10000)
    # Per-project payment stages so we can compute overdue (pending dues).
    all_stages = await db.payment_stages.find(
        {"project_id": {"$in": project_ids}},
        {"_id": 0, "project_id": 1, "amount": 1, "amount_received": 1, "expected_payment_date": 1, "due_date": 1},
    ).to_list(10000)
    today_iso = datetime.now(timezone.utc).date().isoformat()
    pending_dues_by_project: Dict[str, float] = {}
    for s in all_stages:
        bal = (s.get("amount", 0) or 0) - (s.get("amount_received", 0) or 0)
        if bal <= 0.5:
            continue
        d = s.get("expected_payment_date") or s.get("due_date")
        if d and (d if isinstance(d, str) else d.isoformat()) < today_iso:
            pid = s["project_id"]
            pending_dues_by_project[pid] = pending_dues_by_project.get(pid, 0) + bal
    additions_by_project: Dict[str, float] = {}
    additions_income_by_project: Dict[str, float] = {}
    for c in all_additions:
        pid = c["project_id"]
        amt = ((c.get("qty") or 0) * (c.get("price") or 0)) or c.get("estimated_amount") or c.get("actual_amount") or 0
        additions_by_project[pid] = additions_by_project.get(pid, 0) + (amt or 0)
        additions_income_by_project[pid] = additions_income_by_project.get(pid, 0) + (c.get("income_received") or 0)
    deductions_by_project: Dict[str, float] = {}
    for d in all_deductions_explicit:
        pid = d["project_id"]
        amt = d.get("amount") or d.get("estimated_amount") or d.get("actual_amount") or 0
        deductions_by_project[pid] = deductions_by_project.get(pid, 0) + (amt or 0)
    
    # Group payment stages and expenses by project_id
    stages_by_project = {}
    for stage in all_payment_stages:
        pid = stage["project_id"]
        if pid not in stages_by_project:
            stages_by_project[pid] = []
        stages_by_project[pid].append(stage)
    
    expenses_by_project = {}
    for expense in all_expenses:
        pid = expense["project_id"]
        if pid not in expenses_by_project:
            expenses_by_project[pid] = []
        expenses_by_project[pid].append(expense)
    
    for proj in projects:
        if isinstance(proj.get("start_date"), str):
            proj["start_date"] = datetime.fromisoformat(proj["start_date"])
        if isinstance(proj.get("expected_completion"), str):
            proj["expected_completion"] = datetime.fromisoformat(proj["expected_completion"])
        if isinstance(proj.get("created_at"), str):
            proj["created_at"] = datetime.fromisoformat(proj["created_at"])
        
        # Calculate total received = advance payment + stage payments received
        advance_amount = proj.get("advance_amount", 0) or 0
        project_stages = stages_by_project.get(proj["project_id"], [])
        stages_received = sum(s.get("amount_received", 0) or 0 for s in project_stages)
        proj["total_received"] = advance_amount + stages_received
        
        # Calculate total spent from expenses
        project_expenses = expenses_by_project.get(proj["project_id"], [])
        proj["total_spent"] = sum(e.get("amount", 0) or 0 for e in project_expenses if e.get("status") == "approved")
        
        # Calculate balance = total_value - total_spent  (or total_received - total_spent for cash flow)
        proj["balance"] = proj.get("total_value", 0) - proj["total_spent"]

        # Financial summary fields (used by the Client Portal aggregate cards
        # and the Project Detail Financial Performance widget).
        proj["total_additions"] = additions_by_project.get(proj["project_id"], 0)
        proj["total_deductions"] = deductions_by_project.get(proj["project_id"], 0)
        addn_income = additions_income_by_project.get(proj["project_id"], 0)
        proj["grand_total"] = (proj.get("total_value", 0) or 0) + proj["total_additions"] - proj["total_deductions"]
        # `total_income` mirrors "received from client" across base stages + additions.
        proj["total_income"] = (proj.get("total_received", 0) or 0) + addn_income
        proj["receivable"] = max(0.0, proj["grand_total"] - proj["total_income"])
        proj["pending_dues"] = pending_dues_by_project.get(proj["project_id"], 0)
    
    return projects


# Build a {role -> [{user_id, name, project_ids}]} map so the Accountant
# Project-Wise dashboard can offer a "filter by person" UX (pick role -> pick
# person -> see only their projects).
@router.get("/accountant/team-project-map")
async def get_team_project_map(user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Access denied")

    # Live (non-deleted) projects only
    live_projects = await db.projects.find(
        {"$or": [{"is_deleted": {"$exists": False}}, {"is_deleted": False}]},
        {"_id": 0, "project_id": 1, "name": 1,
         "assigned_planning_person_id": 1, "assigned_planning_person_name": 1,
         "assigned_se": 1, "assigned_se_name": 1},
    ).to_list(5000)

    # users grouped by role (4 roles asked: planning + site_engineer + project_manager + sr_site_engineer)
    role_keys = ["planning", "planning_person", "site_engineer", "project_manager", "sr_site_engineer"]
    users = await db.users.find(
        {**holding(role_keys), "is_active": {"$ne": False}},
        {"_id": 0, "user_id": 1, "name": 1, "role": 1, "extra_roles": 1},
    ).sort("name", 1).to_list(2000)

    # Project-level direct fields → planning_person, site_engineer
    planning_projects: Dict[str, List[str]] = {}
    se_projects: Dict[str, List[str]] = {}
    for p in live_projects:
        pid = p["project_id"]
        pp_uid = p.get("assigned_planning_person_id")
        if pp_uid:
            planning_projects.setdefault(pp_uid, []).append(pid)
        se_uid = p.get("assigned_se")
        if se_uid:
            se_projects.setdefault(se_uid, []).append(pid)

    # Site engineer assignments collection — covers PM / Sr SE membership too
    assignments = await db.site_engineer_assignments.find(
        {"is_active": True}, {"_id": 0, "project_id": 1, "user_id": 1, "role": 1},
    ).to_list(10000)
    assign_role_projects: Dict[str, Dict[str, List[str]]] = {}  # role -> user_id -> [pids]
    for a in assignments:
        r = a.get("role") or "site_engineer"
        uid = a.get("user_id"); pid = a.get("project_id")
        if not uid or not pid:
            continue
        assign_role_projects.setdefault(r, {}).setdefault(uid, []).append(pid)

    def _normalise_role(r: str) -> str:
        # collapse legacy role names
        if r in ("planning", "planning_person"):
            return "planning_person"
        if r in ("sr_site_engineer", "senior_site_engineer"):
            return "sr_site_engineer"
        return r

    out: Dict[str, List[Dict[str, Any]]] = {
        "planning_person": [],
        "site_engineer": [],
        "project_manager": [],
        "sr_site_engineer": [],
    }
    # One entry per role the person holds (planning + planning_person count once)
    held = [(u, norm) for u in users for norm in dict.fromkeys(
        _normalise_role(r) for r in [u.get("role"), *(u.get("extra_roles") or [])]
    )]
    for u, norm in held:
        if norm not in out:
            continue
        pids: List[str] = []
        if norm == "planning_person":
            pids = planning_projects.get(u["user_id"], [])
        elif norm == "site_engineer":
            pids = list(set(
                se_projects.get(u["user_id"], [])
                + assign_role_projects.get("site_engineer", {}).get(u["user_id"], [])
            ))
        else:
            pids = assign_role_projects.get(norm, {}).get(u["user_id"], [])
            # fall back to ANY role assignment for the same user
            if not pids:
                pids = [p for role_map in assign_role_projects.values() for p in role_map.get(u["user_id"], [])]
        out[norm].append({
            "user_id": u["user_id"],
            "name": u.get("name") or "(unknown)",
            "project_ids": pids,
            "project_count": len(pids),
        })

    # Sort each role list by project_count desc, then name
    for role in out:
        out[role].sort(key=lambda r: (-r["project_count"], r["name"].lower()))

    return {
        "roles": out,
        "total_live_projects": len(live_projects),
    }


@router.post("/projects")
async def create_project(
    project: Project,
    force: bool = False,
    user: User = Depends(get_current_user),
):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    project_dict = project.model_dump()

    # Duplicate-client guard: refuse silently letting two `db.projects` rows
    # share the same `client_user_id` unless the caller explicitly passes
    # `force=true`. Prevents Sales-side Re-Enquiry / quick-create flows from
    # leaking a duplicate "RE - Customer Name" row into the same client's
    # portal (e.g. Mr Gopinath, Perumbakkam — June 2026 incident).
    cuid = project_dict.get("client_user_id")
    if cuid and not force:
        existing = await db.projects.find_one(
            {
                "client_user_id": cuid,
                "status": {"$nin": ["cancelled", "archived"]},
                "project_id": {"$ne": project_dict.get("project_id")},
            },
            {"_id": 0, "project_id": 1, "name": 1, "status": 1, "total_value": 1},
        )
        if existing:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Customer already has an active project '{existing.get('name')}' "
                    f"(₹{existing.get('total_value') or 0:,.0f}, status: {existing.get('status')}). "
                    "Pass `?force=true` to create another deliberately."
                ),
            )

    # Auto-hide early sales / unpaid records from the client portal until
    # they're promoted to a real construction project.
    HIDDEN_STATES = {"pending_payment", "lead", "draft"}
    if project_dict.get("status") in HIDDEN_STATES:
        project_dict.setdefault("client_visible", False)

    project_dict["project_number"] = await next_seq("project_global")
    project_dict["start_date"] = project_dict["start_date"].isoformat()
    project_dict["expected_completion"] = project_dict["expected_completion"].isoformat()
    project_dict["created_at"] = project_dict["created_at"].isoformat()

    await db.projects.insert_one(project_dict)

    await create_audit_log(user.user_id, "create", "project", project.project_id, {"project_name": project.name})
    project_response = project.model_dump()
    project_response["project_number"] = project_dict["project_number"]
    return project_response


async def _assert_can_view_project(project_doc: Dict[str, Any], user: User) -> None:
    """Raise 403 unless `user` may open this project. Shared by the project
    page and the endpoints that show parts of it (e.g. a payment stage's
    detail), so a row is never visible to someone who can't see its project."""
    # IDOR guard: scope the project view by role
    # CLIENT — only their own project
    if user.role == UserRole.CLIENT and project_doc.get("client_user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Permission denied")
    # VENDOR — only projects they have an active PO/assignment on
    if user.role == UserRole.VENDOR:
        po_match = await db.purchase_orders.find_one({
            "project_id": project_doc.get("project_id"),
            "$or": [{"vendor_id": user.user_id}, {"vendor_user_id": user.user_id}],
        }, {"_id": 0, "po_id": 1})
        assignment = None
        if not po_match:
            assignment = await db.project_vendor_assignments.find_one({
                "project_id": project_doc.get("project_id"),
                "$or": [{"vendor_id": user.user_id}, {"vendor_user_id": user.user_id}],
            }, {"_id": 0})
        if not po_match and not assignment:
            raise HTTPException(status_code=403, detail="Permission denied")
    # The roles below open only their own projects; being let in by one is enough.
    if not user.limited_to(*OWN_PROJECT_ROLES):
        return
    # SITE_ENGINEER / SR_SITE_ENGINEER / ASSOCIATE_PM — only assigned/team-member projects
    if user.role in SITE_TEAM_ROLES:
        if project_doc.get("assigned_to") == user.user_id or user.user_id in (project_doc.get("team_members") or []):
            return
        if await db.site_engineer_assignments.find_one({
            "project_id": project_doc.get("project_id"), "user_id": user.user_id
        }, {"_id": 0, "assignment_id": 1}):
            return
    # PLANNING_PERSON — only projects assigned to them by Planning Head
    if user.role == UserRole.PLANNING_PERSON and project_doc.get("assigned_planning_person_id") == user.user_id:
        return
    # CRE — only projects where they're assigned in team.cre OR they created it
    if user.role == UserRole.CRE:
        team_cre = (project_doc.get("team") or {}).get("cre")
        if team_cre == user.user_id or project_doc.get("created_by") == user.user_id:
            return
    raise HTTPException(status_code=403, detail="Permission denied — project not assigned to you")


@router.get("/projects/{project_id}")
async def get_project(project_id: str, user: User = Depends(get_current_user)):
    project_doc = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project_doc:
        raise HTTPException(status_code=404, detail="Project not found")

    await _assert_can_view_project(project_doc, user)

    if isinstance(project_doc.get("start_date"), str):
        project_doc["start_date"] = datetime.fromisoformat(project_doc["start_date"])
    if isinstance(project_doc.get("expected_completion"), str):
        project_doc["expected_completion"] = datetime.fromisoformat(project_doc["expected_completion"])
    if isinstance(project_doc.get("created_at"), str):
        project_doc["created_at"] = datetime.fromisoformat(project_doc["created_at"])
    
    return project_doc


@router.post("/projects/{project_id}/assign-planning-person")
async def assign_planning_person(
    project_id: str,
    body: Dict[str, Any] = Body(...),
    user: User = Depends(get_current_user),
):
    """Planning Head assigns a Planning Person to a project.

    Body: { "planning_person_id": "user_xxx" }  — pass null/empty to unassign.
    """
    if user.role not in (UserRole.PLANNING, UserRole.SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Only Planning Head can assign Planning Person")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    pp_id = (body or {}).get("planning_person_id")
    set_fields: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    unset_fields: Dict[str, Any] = {}

    if not pp_id:
        # Unassign
        unset_fields = {"assigned_planning_person_id": "", "assigned_planning_person_name": "", "assigned_planning_person_at": ""}
        await db.projects.update_one({"project_id": project_id}, {"$set": set_fields, "$unset": unset_fields})
        await create_audit_log(user.user_id, "unassign_planning_person", "project", project_id, {"project_name": project.get("name")})
        return {"message": "Planning Person unassigned", "assigned_planning_person_id": None}

    pp_user = await db.users.find_one({"user_id": pp_id, **holding(UserRole.PLANNING_PERSON.value), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1, "name": 1})
    if not pp_user:
        raise HTTPException(status_code=404, detail="Planning Person not found or inactive")

    set_fields["assigned_planning_person_id"] = pp_user["user_id"]
    set_fields["assigned_planning_person_name"] = pp_user.get("name") or ""
    set_fields["assigned_planning_person_at"] = datetime.now(timezone.utc).isoformat()
    set_fields["assigned_planning_person_by"] = user.user_id
    set_fields["assigned_planning_person_by_name"] = user.name

    await db.projects.update_one({"project_id": project_id}, {"$set": set_fields})
    try:
        await create_notification(
            pp_user["user_id"],
            f"You have been assigned to project: {project.get('name')}",
        )
    except Exception:
        pass
    await create_audit_log(user.user_id, "assign_planning_person", "project", project_id, {
        "project_name": project.get("name"),
        "planning_person_id": pp_user["user_id"],
        "planning_person_name": pp_user.get("name"),
    })
    return {
        "message": "Planning Person assigned",
        "assigned_planning_person_id": pp_user["user_id"],
        "assigned_planning_person_name": pp_user.get("name"),
    }


@router.patch("/projects/{project_id}/critical")
async def toggle_project_critical(
    project_id: str,
    body: Dict[str, Any] = Body(...),
    user: User = Depends(get_current_user),
):
    """Mark / unmark a project as Critical with an optional note.

    Body: { "is_critical": true/false, "critical_notes": "..." }
    """
    if user.role not in (UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.GENERAL_MANAGER):
        raise HTTPException(status_code=403, detail="Permission denied")
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    set_doc = {
        "is_critical": bool((body or {}).get("is_critical")),
        "critical_notes": ((body or {}).get("critical_notes") or "").strip(),
        "critical_marked_by": user.user_id,
        "critical_marked_by_name": user.name,
        "critical_marked_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if not set_doc["is_critical"]:
        # Keep history of last note but clear active flag/note
        set_doc["critical_notes"] = ""
    await db.projects.update_one({"project_id": project_id}, {"$set": set_doc})
    return {
        "message": "Project critical flag updated",
        "is_critical": set_doc["is_critical"],
        "critical_notes": set_doc["critical_notes"],
    }


@router.get("/projects/{project_id}/value-summary")
async def get_project_value_summary(project_id: str, user: User = Depends(get_current_user)):
    """Returns the locked Project Value (= approved FE grand_total) along with
    the live scope/additions/deductions snapshot. Used by ProjectDetail header
    to show "Project Value: ₹X (from Final Estimate)" with a lock icon.
    """
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    scope = await db.scope_items.find({"project_id": project_id}, {"_id": 0, "total_amount": 1}).to_list(500)
    # Additions count toward project value ONLY when client has approved them.
    # Pending / under-review / rejected additions stay at 0 until approval.
    adds = await db.additional_costs.find(
        {"project_id": project_id, "client_approval_status": "client_approved"},
        {"_id": 0, "estimated_amount": 1},
    ).to_list(500)
    deds = await db.deductions.find(
        {"project_id": project_id, "client_approval_status": "client_approved"},
        {"_id": 0, "amount": 1},
    ).to_list(500)
    scope_total = sum((s.get("total_amount") or 0) for s in scope)
    add_total = sum((a.get("estimated_amount") or 0) for a in adds)
    ded_total = sum((d.get("amount") or 0) for d in deds)
    # PROJECT VALUE = Scope only (FE scope total).
    # GRAND PROJECT VALUE = Project Value + Additions − Deductions.
    # Live scope_total is the single source of truth — same rule as
    # /payment-summary. If FE has been deleted (scope_items empty) the
    # project value is genuinely ₹0; we never fall back to a stale locked
    # cache here.
    locked = float(project.get("total_value") or 0)
    project_value = round(scope_total, 2)
    grand = max(0, round(project_value + add_total - ded_total, 2))
    live_grand = grand  # backwards-compatible alias
    fe = project.get("fe") or {}
    is_locked = bool(project.get("fe_locked_at"))
    return {
        "project_id": project_id,
        "project_value": project_value,
        "grand_project_value": grand,
        "fe_locked_value": float(project.get("fe_locked_value") or 0),
        "fe_locked_at": project.get("fe_locked_at"),
        "fe_locked_by": project.get("fe_locked_by"),
        "is_locked": is_locked,
        "live_scope_total": round(scope_total, 2),
        "live_additions_total": round(add_total, 2),
        "live_deductions_total": round(ded_total, 2),
        "live_grand_total": live_grand,
        "fe_status": fe.get("status") if isinstance(fe, dict) else None,
        "fe_revision": fe.get("revision") if isinstance(fe, dict) else None,
        # Drift = live scope vs locked value (only scope drives Project Value)
        "has_drift": is_locked and abs(round(scope_total, 2) - project_value) > 0.5,
    }


@router.get("/boq/{project_id}")
async def get_boq(project_id: str, user: User = Depends(get_current_user)):
    boq_items = await db.boq_items.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for item in boq_items:
        if isinstance(item.get("created_at"), str):
            item["created_at"] = datetime.fromisoformat(item["created_at"])
    return boq_items


@router.post("/boq")
async def create_boq_item(boq_item: BOQItem, user: User = Depends(get_current_user)):
    if user.role != UserRole.PLANNING:
        raise HTTPException(status_code=403, detail="Only Planning Department can create BOQ")
    
    boq_dict = boq_item.model_dump()
    boq_dict["created_at"] = boq_dict["created_at"].isoformat()
    await db.boq_items.insert_one(boq_dict)
    
    await create_audit_log(user.user_id, "create", "boq", boq_item.boq_id, {"item_name": boq_item.item_name})
    return boq_item


@router.get("/work-orders")
async def get_work_orders(user: User = Depends(get_current_user)):
    views = {
        UserRole.ACCOUNTANT: {"status": WorkOrderStatus.SUBMITTED},
        UserRole.PROJECT_MANAGER: {"created_by_user_id": user.user_id},
        UserRole.PROCUREMENT: {"status": WorkOrderStatus.APPROVED},
    }
    query = {"$or": [view for role, view in views.items() if user.role == role]} if user.limited_to(*views) else {}
    work_orders = await db.work_orders.find(query, {"_id": 0}).to_list(1000)
    
    for wo in work_orders:
        if isinstance(wo.get("created_at"), str):
            wo["created_at"] = datetime.fromisoformat(wo["created_at"])
        if wo.get("approved_at") and isinstance(wo["approved_at"], str):
            wo["approved_at"] = datetime.fromisoformat(wo["approved_at"])
    
    return work_orders


class WorkOrderCreate(BaseModel):
    project_id: str
    boq_id: str
    requested_quantity: float
    purpose: str


@router.post("/work-orders")
async def create_work_order(work_order_input: WorkOrderCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    boq_item = await db.boq_items.find_one({"boq_id": work_order_input.boq_id}, {"_id": 0})
    if not boq_item:
        raise HTTPException(status_code=404, detail="BOQ item not found")
    
    # Calculate estimated cost
    estimated_cost = boq_item["unit_rate"] * work_order_input.requested_quantity
    
    work_order = WorkOrder(
        project_id=work_order_input.project_id,
        boq_id=work_order_input.boq_id,
        created_by_user_id=user.user_id,
        requested_quantity=work_order_input.requested_quantity,
        estimated_cost=estimated_cost,
        purpose=work_order_input.purpose,
        status=WorkOrderStatus.DRAFT
    )
    
    wo_dict = work_order.model_dump()
    wo_dict["created_at"] = wo_dict["created_at"].isoformat()
    
    await db.work_orders.insert_one(wo_dict)
    await create_audit_log(user.user_id, "create", "work_order", work_order.work_order_id, {"status": work_order.status})
    
    return work_order


@router.patch("/work-orders/{work_order_id}/submit")
async def submit_work_order(work_order_id: str, user: User = Depends(get_current_user)):
    wo = await db.work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    await db.work_orders.update_one(
        {"work_order_id": work_order_id},
        {"$set": {"status": WorkOrderStatus.SUBMITTED}}
    )
    
    await create_audit_log(user.user_id, "submit", "work_order", work_order_id, {"status": "submitted"})
    
    accountants = await db.users.find(holding(UserRole.ACCOUNTANT), {"_id": 0}).to_list(100)
    for acc in accountants:
        notif = Notification(
            user_id=acc["user_id"],
            title="New Work Order",
            message=f"Work order {work_order_id} submitted for approval",
            link="/approvals"
        )
        notif_dict = notif.model_dump()
        notif_dict["created_at"] = notif_dict["created_at"].isoformat()
        await db.notifications.insert_one(notif_dict)
        
        if acc.get("email"):
            await send_notification_email(
                acc["email"],
                "New Work Order for Approval",
                f"<p>Work order {work_order_id} has been submitted for approval.</p>"
            )
    
    return {"message": "Work order submitted"}


@router.patch("/work-orders/{work_order_id}/approve")
async def approve_work_order(work_order_id: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.ACCOUNTANT:
        raise HTTPException(status_code=403, detail="Only Accountant can approve")
    
    wo = await db.work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    await db.work_orders.update_one(
        {"work_order_id": work_order_id},
        {"$set": {
            "status": WorkOrderStatus.APPROVED,
            "approved_by_user_id": user.user_id,
            "approved_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    await create_audit_log(user.user_id, "approve", "work_order", work_order_id, {"status": "approved"})
    
    pm = await db.users.find_one({"user_id": wo["created_by_user_id"]}, {"_id": 0})
    if pm and pm.get("email"):
        await send_notification_email(
            pm["email"],
            "Work Order Approved",
            f"<p>Work order {work_order_id} has been approved.</p>"
        )
    
    return {"message": "Work order approved"}


@router.patch("/work-orders/{work_order_id}/reject")
async def reject_work_order(work_order_id: str, reason: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.ACCOUNTANT:
        raise HTTPException(status_code=403, detail="Only Accountant can reject")
    
    wo = await db.work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    await db.work_orders.update_one(
        {"work_order_id": work_order_id},
        {"$set": {
            "status": WorkOrderStatus.REJECTED,
            "rejection_reason": reason
        }}
    )
    
    await create_audit_log(user.user_id, "reject", "work_order", work_order_id, {"status": "rejected", "reason": reason})
    
    return {"message": "Work order rejected"}


@router.get("/vendors")
async def get_vendors(user: User = Depends(get_current_user)):
    # RBAC: Restrict vendor list to management/procurement roles
    vendor_access = [UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.PROCUREMENT,
                     UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.ACCOUNTANT, UserRole.PROJECT_MANAGER, UserRole.CRE]
    if user.role not in vendor_access:
        raise HTTPException(status_code=403, detail="Access denied")
    vendors = await db.vendors.find({}, {"_id": 0}).to_list(1000)
    for v in vendors:
        if isinstance(v.get("created_at"), str):
            v["created_at"] = datetime.fromisoformat(v["created_at"])
    return vendors


@router.post("/vendors")
async def create_vendor(vendor: Vendor, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROCUREMENT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    vendor_dict = vendor.model_dump()
    vendor_dict["created_at"] = vendor_dict["created_at"].isoformat()
    await db.vendors.insert_one(vendor_dict)
    
    await create_audit_log(user.user_id, "create", "vendor", vendor.vendor_id, {"name": vendor.name})
    return vendor


@router.get("/purchase-orders")
async def get_purchase_orders(user: User = Depends(get_current_user)):
    if user.role == UserRole.VENDOR:
        vendor = await db.vendors.find_one({"user_id": user.user_id}, {"_id": 0})
        if vendor:
            pos = await db.purchase_orders.find({"vendor_id": vendor["vendor_id"]}, {"_id": 0}).to_list(1000)
        else:
            pos = []
    else:
        pos = await db.purchase_orders.find({}, {"_id": 0}).to_list(1000)
    
    for po in pos:
        if isinstance(po.get("expected_delivery"), str):
            po["expected_delivery"] = datetime.fromisoformat(po["expected_delivery"])
        if po.get("dispatch_date") and isinstance(po["dispatch_date"], str):
            po["dispatch_date"] = datetime.fromisoformat(po["dispatch_date"])
        if isinstance(po.get("created_at"), str):
            po["created_at"] = datetime.fromisoformat(po["created_at"])
    
    return pos


@router.post("/purchase-orders")
async def create_purchase_order(po: PurchaseOrder, user: User = Depends(get_current_user)):
    if user.role != UserRole.PROCUREMENT:
        raise HTTPException(status_code=403, detail="Only Procurement can create PO")
    
    po_dict = po.model_dump()
    po_dict["expected_delivery"] = po_dict["expected_delivery"].isoformat()
    po_dict["created_at"] = po_dict["created_at"].isoformat()
    
    await db.purchase_orders.insert_one(po_dict)
    await create_audit_log(user.user_id, "create", "purchase_order", po.po_id, {"vendor_id": po.vendor_id})
    
    return po


@router.post("/site-receipts/upload-image")
async def upload_image(file: UploadFile = File(...), user: User = Depends(get_current_user)):
    if user.role != UserRole.SITE_ENGINEER:
        raise HTTPException(status_code=403, detail="Only Site Engineer can upload")
    
    contents = await file.read()
    file_id = await fs.upload_from_stream(
        file.filename,
        contents,
        metadata={"contentType": file.content_type, "uploaded_by": user.user_id}
    )
    
    return {"file_id": str(file_id)}


@router.get("/site-receipts/image/{file_id}")
async def get_image(file_id: str, request: Request):
    # Cookie-based auth (needed for <img> tags)
    session_token = request.cookies.get("session_token")
    if not session_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    session = await db.user_sessions.find_one({"session_token": session_token}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    from bson.objectid import ObjectId
    try:
        grid_out = await fs.open_download_stream(ObjectId(file_id))
        contents = await grid_out.read()
        content_type = grid_out.metadata.get("contentType", "image/jpeg") if grid_out.metadata else "image/jpeg"
        return Response(content=contents, media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="Image not found")


@router.post("/site-receipts")
async def create_site_receipt(receipt: SiteReceipt, user: User = Depends(get_current_user)):
    if user.role != UserRole.SITE_ENGINEER:
        raise HTTPException(status_code=403, detail="Only Site Engineer can create receipt")
    
    receipt.site_engineer_user_id = user.user_id
    receipt_dict = receipt.model_dump()
    receipt_dict["captured_at"] = receipt_dict["captured_at"].isoformat()
    receipt_dict["created_at"] = receipt_dict["created_at"].isoformat()
    
    await db.site_receipts.insert_one(receipt_dict)
    
    wo = await db.work_orders.find_one({"work_order_id": receipt.work_order_id}, {"_id": 0})
    if wo:
        await db.work_orders.update_one(
            {"work_order_id": receipt.work_order_id},
            {"$set": {"status": WorkOrderStatus.CLOSED}}
        )
        
        expense = Expense(
            project_id=wo["project_id"],
            category="Material",
            amount=wo["estimated_cost"],
            description=f"Auto-generated from site receipt {receipt.receipt_id}",
            work_order_id=receipt.work_order_id,
            created_by_user_id=user.user_id
        )
        
        expense_dict = expense.model_dump()
        expense_dict["created_at"] = expense_dict["created_at"].isoformat()
        await db.expenses.insert_one(expense_dict)
    
    await create_audit_log(user.user_id, "create", "site_receipt", receipt.receipt_id, {"work_order_id": receipt.work_order_id})
    
    return receipt


@router.get("/expenses")
async def get_expenses(project_id: Optional[str] = None, user: User = Depends(get_current_user)):
    # RBAC: Financial data restricted
    finance_roles = [UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT,
                     UserRole.PROJECT_MANAGER, UserRole.CRE]
    if user.role not in finance_roles:
        raise HTTPException(status_code=403, detail="Access denied to expense data")
    query = {}
    if project_id:
        query["project_id"] = project_id
    
    expenses = await db.expenses.find(query, {"_id": 0}).to_list(1000)
    for exp in expenses:
        if isinstance(exp.get("created_at"), str):
            exp["created_at"] = datetime.fromisoformat(exp["created_at"])
    return expenses


@router.get("/payments")
async def get_payments(project_id: Optional[str] = None, user: User = Depends(get_current_user)):
    # RBAC: Financial data restricted
    finance_roles = [UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT,
                     UserRole.PROJECT_MANAGER, UserRole.CRE]
    if user.role not in finance_roles:
        raise HTTPException(status_code=403, detail="Access denied to payment data")
    query = {}
    if project_id:
        query["project_id"] = project_id
    
    payments = await db.payments.find(query, {"_id": 0}).to_list(1000)
    for payment in payments:
        if isinstance(payment.get("payment_date"), str):
            payment["payment_date"] = datetime.fromisoformat(payment["payment_date"])
        if isinstance(payment.get("created_at"), str):
            payment["created_at"] = datetime.fromisoformat(payment["created_at"])
    return payments


@router.post("/payments")
async def create_payment(payment: Payment, user: User = Depends(get_current_user)):
    # RBAC: Only accountant/admin can create payments
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Only Accountant or Admin can create payments")
    payment_dict = payment.model_dump()
    payment_dict["payment_date"] = payment_dict["payment_date"].isoformat()
    payment_dict["created_at"] = payment_dict["created_at"].isoformat()
    await db.payments.insert_one(payment_dict)
    
    await create_audit_log(user.user_id, "create", "payment", payment.payment_id, {"amount": payment.amount})
    return payment


@router.post("/expenses")
async def create_expense(expense: Expense, user: User = Depends(get_current_user)):
    if user.role != UserRole.ACCOUNTANT:
        raise HTTPException(status_code=403, detail="Only Accountant can create manual expense")
    
    expense.created_by_user_id = user.user_id
    expense_dict = expense.model_dump()
    expense_dict["created_at"] = expense_dict["created_at"].isoformat()
    await db.expenses.insert_one(expense_dict)
    
    await create_audit_log(user.user_id, "create", "expense", expense.expense_id, {"amount": expense.amount})
    return expense


@router.get("/dashboards/super-admin")
async def get_super_admin_dashboard(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    projects = await db.projects.find({}, {"_id": 0}).to_list(1000)
    expenses = await db.expenses.find({}, {"_id": 0}).to_list(1000)
    payments = await db.payments.find({}, {"_id": 0}).to_list(1000)
    
    total_project_value = sum(p.get("total_value", 0) for p in projects)
    total_spent = sum(e.get("amount", 0) for e in expenses)
    total_received = sum(p.get("amount", 0) for p in payments)
    
    return {
        "total_projects": len(projects),
        "total_project_value": total_project_value,
        "total_received": total_received,
        "total_spent": total_spent,
        "balance": total_received - total_spent
    }


@router.get("/dashboards/project/{project_id}")
async def get_project_dashboard(project_id: str, user: User = Depends(get_current_user)):
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    boq_items = await db.boq_items.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    boq_budget = sum(item.get("total_cost", 0) for item in boq_items)
    
    work_orders = await db.work_orders.find({"project_id": project_id, "status": WorkOrderStatus.APPROVED}, {"_id": 0}).to_list(1000)
    approved_cost = sum(wo.get("estimated_cost", 0) for wo in work_orders)
    
    expenses = await db.expenses.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    actual_spend = sum(exp.get("amount", 0) for exp in expenses)
    
    payments = await db.payments.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    total_paid = sum(p.get("amount", 0) for p in payments)
    
    return {
        "project_value": project.get("total_value", 0),
        "boq_budget": boq_budget,
        "approved_cost": approved_cost,
        "actual_spend": actual_spend,
        "remaining_balance": boq_budget - actual_spend,
        "total_paid": total_paid
    }


# Project fields a client may see. Everything else on the project document (team,
# internal notes, estimate history, costs) stays on the company side.
CLIENT_PROJECT_FIELDS = (
    "project_id", "project_code", "project_number", "name", "client_name", "location", "status",
    "current_stage", "construction_stage", "start_date", "expected_completion", "created_at",
)

# Final Estimate states in which the client has been sent the estimate, so they
# see every line of it (the public estimate link shows the same lines).
FE_SHARED_WITH_CLIENT = ("pending_client_review", "feedback_received", "approved")


def _client_project_view(project: dict) -> dict:
    """The project as its client sees it. As on the company side, the project has
    no value until the client has approved the Final Estimate."""
    view = {k: project.get(k) for k in CLIENT_PROJECT_FIELDS if k in project}
    fe_approved = (project.get("fe") or {}).get("status") == "approved"
    view["value_confirmed"] = fe_approved
    view["total_value"] = (project.get("total_value") or 0) if fe_approved else 0
    return view


def _client_summary(company: dict, fe_status: Optional[str], additional_costs: list, deductions: list) -> dict:
    """The portal's headline figures, taken from the company's own project summary
    (/projects/{id}/full-details) so both sides always show the same numbers.
    Expense and balance figures are left out: clients must not see them."""
    grand_total = company["scope_total"] + company["additions_total"] - company["deductions_total"]
    waiting = lambda rows, field: sum(r.get(field) or 0 for r in rows if r.get("client_approval_status") == "pending_client")
    return {
        "scope_value": company["scope_total"],
        # The estimate's value is only shown before approval once it was sent to the client.
        "scope_value_pending": company["scope_total_pending"] if fe_status in FE_SHARED_WITH_CLIENT else 0,
        "estimate_approved": company["fe_client_approved"],
        "additions_total": company["additions_total"],
        "additions_pending": waiting(additional_costs, "estimated_amount"),
        "deductions_total": company["deductions_total"],
        "deductions_pending": waiting(deductions, "amount"),
        "grand_total": grand_total,
        "total_income": company["income_total"],
        "income_carried_forward": company["cf_income"],
        "yet_to_receive": max(0, grand_total - company["income_total"]),
        # Paid beyond the grand total. Not before the estimate is approved: until then
        # the project has no value, so an advance is not an excess.
        "excess_received": max(0, company["income_total"] - grand_total) if company["fe_client_approved"] else 0,
    }


@router.get("/client-portal/project/{project_id}")
async def get_client_portal_data(project_id: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")
    
    project = await db.projects.find_one({"project_id": project_id, "client_user_id": user.user_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    payments = await db.payments.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    total_paid = sum(p.get("amount", 0) for p in payments)
    
    # The company's own view of this project. It decides which payment stages belong
    # on the schedule, corrects their amounts, and works out every total.
    from routes.financial import get_project_full_details  # here: financial.py is loaded after this file
    company = await get_project_full_details(project_id, user)
    project = company["project"]
    fe_status = (project.get("fe") or {}).get("status")
    payment_stages = [{k: v for k, v in st.items() if k != "internal_notes"} for st in company["payment_stages"]]

    # Get scope items for client view
    scope_filter = {"project_id": project_id}
    if fe_status not in FE_SHARED_WITH_CLIENT:
        scope_filter["workflow_status"] = {"$in": ["verified", "approved"]}
    scope_items = await db.scope_items.find(
        scope_filter,
        {"_id": 0, "internal_notes": 0}
    ).sort("sort_order", 1).to_list(500)
    
    stages = await db.site_stages.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    
    photos = await db.site_photos.find({"project_id": project_id}, {"_id": 0}).sort("captured_at", -1).to_list(1000)
    
    documents = await db.documents.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1).to_list(1000)

    # Also include files uploaded via the newer Object-Storage backed
    # `/api/files/upload` flow (ProjectDetail → "Project Documents" panel
    # uses category="project-documents"). Those live in db.files and never
    # made it onto the client portal before — normalise them into the same
    # shape so the existing UI renders both seamlessly.
    project_files = await db.files.find(
        {
            "project_id": project_id,
            "category": "project-documents",
            "is_deleted": {"$ne": True},
        },
        {"_id": 0},
    ).sort("created_at", -1).to_list(1000)
    existing_doc_keys = {(d.get("file_id"), d.get("title")) for d in documents}
    for f in project_files:
        key = (f.get("file_id"), f.get("original_filename"))
        if key in existing_doc_keys:
            continue
        documents.append({
            "document_id": f.get("file_id"),
            "project_id": project_id,
            "file_id": f.get("file_id"),
            "title": f.get("description") or f.get("original_filename") or "Document",
            "category": f.get("category") or "project-documents",
            "uploaded_by_user_id": f.get("uploaded_by"),
            "uploaded_by_name": f.get("uploaded_by_name"),
            "content_type": f.get("content_type"),
            "size": f.get("size"),
            "created_at": f.get("created_at"),
            "source": "files",
            "download_url": f"/api/files/{f.get('file_id')}/download",
        })
    documents.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)

    # Additional Work (variations) + Deductions — same data Planning team manages.
    # Additional costs surfaced to the client ONLY when Planning has explicitly
    # shared them. Three signals qualify a row for client visibility:
    #   1. `client_approval_status` set (Send-to-Client clicked, any decision)
    #   2. `payment_requested=True` (legacy post-payment-request approval flow)
    #   3. Parent section was sent (covered via the section's status — we still
    #      want individual rows visible so include section_id with sent parent)
    sent_section_ids = await db.addition_sections.distinct(
        "section_id",
        {"project_id": project_id, "client_approval_status": {"$exists": True}},
    )
    additional_costs = await db.additional_costs.find(
        {
            "project_id": project_id,
            "$or": [
                {"client_approval_status": {"$exists": True, "$ne": None}},
                {"payment_requested": True},
                {"section_id": {"$in": sent_section_ids}} if sent_section_ids else {"_id": "__never__"},
            ],
        },
        {"_id": 0, "internal_notes": 0},
    ).sort("sort_order", 1).to_list(500)
    # Like additions, a deduction reaches the client once the GM has approved it.
    deductions = await db.deductions.find(
        {"project_id": project_id, "client_approval_status": {"$exists": True, "$ne": None}},
        {"_id": 0, "internal_notes": 0},
    ).sort("sort_order", 1).to_list(500)
    # Group titles for deductions (mirrors addition_sections so the Client
    # Portal Deductions tab can render section headers + subtotals).
    deduction_sections = await db.deduction_sections.find(
        {"project_id": project_id, "section_id": {"$in": list({d.get("section_id") for d in deductions if d.get("section_id")})}},
        {"_id": 0},
    ).sort("created_at", 1).to_list(200)

    # Income entries (read-only, dates + amounts only — no internal fields)
    raw_income = await db.income.find({"project_id": project_id}, {"_id": 0}).sort("payment_date", -1).to_list(1000)
    # Pre-fetch the stage map so we can tag each income as belonging to the
    # main milestone schedule OR an Additional Work line.
    addition_stage_ids = set()
    raw_stages = await db.payment_stages.find({"project_id": project_id}, {"_id": 0, "stage_id": 1, "is_addition": 1, "is_section_addition": 1, "linked_addition_id": 1, "linked_addition_ids": 1, "stage_name": 1}).to_list(2000)
    for st in raw_stages:
        sname = st.get("stage_name") or ""
        if st.get("is_addition") is True or st.get("linked_addition_id") or sname.startswith("Additional:") or sname.startswith("Additional Work"):
            addition_stage_ids.add(st.get("stage_id"))

    income_entries = []
    for e in raw_income:
        amt = float(e.get("amount", 0) or 0)
        status = (e.get("status") or "approved").lower()
        # An income is "Direct Transfer" (Additional Work payment) when it's
        # attached to an Additional-stage OR its description carries the
        # "Additional:" tag from the bulk collection notes.
        desc = e.get("description") or e.get("notes") or ""
        psid = e.get("payment_stage_id")
        is_additional = (psid in addition_stage_ids) or ("Additional:" in desc) or ("Additional Work" in desc)
        income_entries.append({
            "income_id": e.get("income_id"),
            "payment_date": e.get("payment_date"),
            "amount": amt,
            "payment_mode": e.get("payment_mode") or "",
            "description": desc,
            "category": e.get("category") or "",
            "status": status,
            "reference": e.get("reference") or e.get("transaction_reference") or "",
            "is_additional": is_additional,
        })

    # Client Portal Income Status mirrors the Accountant Cashbook 1:1 — only
    # real `db.income` entries are shown. The previous block synthesised
    # "Direct receipt" rows from `additional_costs.income_received` residuals,
    # but those rows never appear in the source-of-truth Accountant Cashbook
    # (e.g. Mr Prakash showed 11 here vs 8 there). Keep things in sync by
    # surfacing only what the Accountant actually recorded.
    income_entries.sort(key=lambda x: str(x.get("payment_date") or ""), reverse=True)

    # Bounced cheques — source of truth lives in db.cheques (Cheque Management
    # module). We surface them on the Client Portal as a dedicated banner /
    # detail panel so the client is notified the moment a cheque is returned.
    bounced_raw = await db.cheques.find(
        {"project_id": project_id, "status": "bounced"},
        {"_id": 0},
    ).sort("bounced_at", -1).to_list(200)
    bounced_cheques = []
    for ch in bounced_raw:
        bounced_cheques.append({
            "cheque_id": ch.get("cheque_id"),
            "cheque_number": ch.get("cheque_number") or "",
            "bank_name": ch.get("bank_name") or "",
            "amount": float(ch.get("amount") or 0),
            "cheque_date": ch.get("cheque_date"),
            "bounced_at": ch.get("bounced_at"),
            "bounce_reason": ch.get("bounce_reason") or "Not specified",
            "bounce_charges": float(ch.get("bounce_charges") or 0),
            "cheque_type": ch.get("cheque_type") or "",
        })

    # Final estimate scope (scope_items already in result) - normalize legacy field names so frontend reads consistently
    normalized_scope_items = []
    for it in scope_items:
        normalized_scope_items.append({
            **it,
            "name": it.get("name") or it.get("item_name") or it.get("description") or "",
            "rate": it.get("rate") or it.get("unit_rate") or 0,
            "total": it.get("total") if it.get("total") is not None else (it.get("total_amount") or 0),
        })

    # Pre-Construction stage data captured by CRE — embedded on the project doc.
    # Uses the canonical 7 stages (bhoomi_pooja, soil_test, structural_approval, hut,
    # borewell, agreement, eb_connection) defined in routes/pre_construction.py.
    pc_raw = project.get("pre_construction") or {}
    PC_STAGES = [
        {"key": "bhoomi_pooja",         "label": "Bhoomi Pooja"},
        {"key": "soil_test",            "label": "Soil Test"},
        {"key": "structural_approval",  "label": "Structural Approval"},
        {"key": "hut",                  "label": "Hut"},
        {"key": "borewell",             "label": "Borewell"},
        {"key": "agreement",            "label": "Agreement"},
        {"key": "eb_connection",        "label": "EB Connection"},
    ]
    pre_construction = []
    for s in PC_STAGES:
        st = pc_raw.get(s["key"]) or {}
        pre_construction.append({
            "key": s["key"],
            "label": s["label"],
            "status": st.get("status", "pending"),
            "scheduled_at": st.get("scheduled_at"),
            "completed_at": st.get("completed_at"),
        })

    summary = _client_summary(company["summary"], fe_status, additional_costs, deductions)
    if not payment_stages:
        advance = _client_advance_row(income_entries, summary["scope_value"])
        payment_stages = [advance] if advance else []

    return {
        "project": _client_project_view(project),
        "summary": summary,
        "total_paid": total_paid,
        "balance": summary["yet_to_receive"],
        "payment_stages": payment_stages,
        "scope_items": normalized_scope_items,
        "stages": stages,
        "photos": photos,
        "documents": documents,
        "additional_costs": additional_costs,
        # Return any section that's either (a) batch-sent to client, OR (b) has
        # at least one child row currently visible to client (single-row sends).
        # This keeps the parent section name visible even when Planning sent
        # only one line from the section.
        "addition_sections": await db.addition_sections.find(
            {
                "project_id": project_id,
                "$or": [
                    {"client_approval_status": {"$exists": True, "$ne": None}},
                    {"section_id": {"$in": list({c.get("section_id") for c in additional_costs if c.get("section_id")})}},
                ],
            },
            {"_id": 0},
        ).sort("created_at", 1).to_list(200),
        "deductions": deductions,
        "deduction_sections": deduction_sections,
        "income_entries": income_entries,
        "total_income": summary["total_income"],
        "bounced_cheques": bounced_cheques,
        "pre_construction": pre_construction,
        # Final Estimate (gated by GM approval — only surface to client AFTER GM has approved)
        "final_estimate": _build_client_fe_payload(project),
    }


def _client_advance_row(income_entries: list, project_value: float) -> Optional[dict]:
    """The first payment received, as a row of the payment schedule. The company's
    project page shows the same row while Planning has not entered any stages."""
    received = [e for e in income_entries if not e["is_additional"] and e["amount"] > 0 and e["status"] not in
                ("rejected", "accountant_rejected", "under_correction", "pending_approval", "cheque_bounced")]
    if not received:
        return None
    first = min(received, key=lambda e: str(e["payment_date"] or "9999"))
    return {
        "stage_id": "__virtual_advance__",
        "stage_name": "Advance payment",
        "percentage": round(first["amount"] / project_value * 100, 2) if project_value > 0 else 0,
        "amount": first["amount"],
        "amount_received": first["amount"],
        "status": "paid",
        "is_advance": True,
    }


def _build_client_fe_payload(project: dict) -> dict:
    """Always returns an FE payload for the client portal so the tab is always
    visible. When the project has no `fe` block yet, surfaces a `not_started`
    state so the client sees a 'being prepared' message instead of a hidden tab."""
    fe = project.get("fe") or {}
    return {
        "status": fe.get("status") or "not_started",
        "revision": fe.get("revision", 0),
        "gm_approved_at": fe.get("gm_approved_at"),
        "sent_to_client_at": fe.get("sent_to_client_at"),
        "client_approved_at": fe.get("client_approved_at"),
        "client_rejected_at": fe.get("client_rejected_at"),
        "client_feedback": fe.get("client_feedback"),
        "client_rejection_reason": fe.get("client_rejection_reason"),
        "public_token": fe.get("public_token"),
        "package_summary": fe.get("package_summary"),
    }


@router.post("/client-portal/final-estimate/{project_id}/approve")
async def client_approve_fe(project_id: str, user: User = Depends(get_current_user)):
    """Client approves the Final Estimate from the portal."""
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")

    project = await db.projects.find_one(
        {"project_id": project_id, "client_user_id": user.user_id},
        {"_id": 0, "fe": 1, "name": 1, "project_id": 1},
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    fe = project.get("fe") or {}
    if fe.get("status") not in ["pending_client_review", "feedback_received"]:
        raise HTTPException(status_code=400, detail=f"Cannot approve from status: {fe.get('status')}")

    now = datetime.now(timezone.utc).isoformat()
    fe["status"] = "approved"
    fe["client_approved_at"] = now
    fe["client_approved_by"] = user.user_id
    fe["history"] = (fe.get("history") or []) + [{
        "action": "client_approve",
        "revision": fe.get("revision", 0),
        "by": user.user_id,
        "at": now,
    }]
    await db.projects.update_one({"project_id": project_id}, {"$set": {"fe": fe}})
    # Same as when the CRE approves for the client: the approved estimate becomes the
    # project value and the payment stages are worked out from it.
    from routes.final_estimates import _lock_project_value_to_fe
    await _lock_project_value_to_fe(project_id, user.user_id)

    # Notify CRE and Planning
    try:
        cres = await db.users.find({**holding(["cre", "planning"]), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(100)
        for c in cres:
            notif = Notification(
                user_id=c.get("user_id"),
                title="Client APPROVED Final Estimate",
                message=f"Client signed off the Final Estimate for {project.get('name', '')}.",
                link=f"/projects/{project_id}",
            )
            nd = notif.model_dump()
            nd["created_at"] = nd["created_at"].isoformat()
            await db.notifications.insert_one(nd)
    except Exception:
        pass

    return {"message": "Final Estimate approved", "fe": fe}


@router.post("/client-portal/final-estimate/{project_id}/reject")
async def client_reject_fe(project_id: str, body: dict, user: User = Depends(get_current_user)):
    """Client rejects the Final Estimate from the portal — reason is required."""
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")

    reason = (body or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required")

    project = await db.projects.find_one(
        {"project_id": project_id, "client_user_id": user.user_id},
        {"_id": 0, "fe": 1, "name": 1, "project_id": 1},
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    fe = project.get("fe") or {}
    if fe.get("status") not in ["pending_client_review", "feedback_received"]:
        raise HTTPException(status_code=400, detail=f"Cannot reject from status: {fe.get('status')}")

    now = datetime.now(timezone.utc).isoformat()
    fe["status"] = "feedback_received"
    fe["client_rejection_reason"] = reason
    fe["client_rejected_at"] = now
    fe["client_rejected_by"] = user.user_id
    fe["client_feedback"] = (fe.get("client_feedback") or []) + [{
        "revision": fe.get("revision", 0),
        "reason": reason,
        "by": user.user_id,
        "at": now,
    }]
    fe["history"] = (fe.get("history") or []) + [{
        "action": "client_reject",
        "revision": fe.get("revision", 0),
        "by": user.user_id,
        "at": now,
        "reason": reason,
    }]
    await db.projects.update_one({"project_id": project_id}, {"$set": {"fe": fe}})

    # Notify Planning Person (assigned) + Planning Head + CRE — client feedback flows back to Planning for correction.
    try:
        full_proj = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "assigned_planning_person_id": 1, "team": 1})
        recipient_ids = set()
        if full_proj:
            if full_proj.get("assigned_planning_person_id"):
                recipient_ids.add(full_proj["assigned_planning_person_id"])
        # Add all Planning Heads + CREs as broad fallback
        broader = await db.users.find(
            {**holding(["planning", "planning_person", "cre", "super_admin"]), "is_active": {"$ne": False}},
            {"_id": 0, "user_id": 1},
        ).to_list(100)
        for u in broader:
            recipient_ids.add(u["user_id"])
        for uid in recipient_ids:
            notif = Notification(
                user_id=uid,
                title="Client REJECTED Final Estimate",
                message=f"Client returned the Final Estimate for {project.get('name', '')}. Reason: {reason}",
                link=f"/projects/{project_id}",
            )
            nd = notif.model_dump()
            nd["created_at"] = nd["created_at"].isoformat()
            await db.notifications.insert_one(nd)
    except Exception:
        pass

    return {"message": "Final Estimate rejected", "fe": fe}


@router.get("/client-portal/my-projects")
async def get_client_projects(user: User = Depends(get_current_user)):
    """Get all projects linked to the current client user.

    Hides projects that are still in early sales / pre-payment states
    (`pending_payment`, `lead`, `draft`, `cancelled`, `archived`) so a
    Sales-side Re-Enquiry record can't bleed into the client's portal until
    the deal is promoted into a real construction project. Also respects an
    explicit `client_visible: False` flag if any operator force-hides a row.
    """
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")

    HIDDEN_STATES = {"pending_payment", "lead", "draft", "cancelled", "archived"}
    projects = await db.projects.find(
        {
            "client_user_id": user.user_id,
            "client_visible": {"$ne": False},
            "status": {"$nin": list(HIDDEN_STATES)},
        },
        {"_id": 0}
    ).to_list(100)

    result = []
    for p in projects:
        payment_stages = await db.payment_stages.find({"project_id": p["project_id"]}, {"_id": 0}).to_list(100)
        total_scheduled = sum(s.get("amount", 0) for s in payment_stages)
        total_received = sum(s.get("amount_received", 0) or 0 for s in payment_stages)

        result.append({
            **_client_project_view(p),
            "payment_scheduled": total_scheduled,
            "payment_received": total_received,
            "payment_balance": total_scheduled - total_received
        })

    return result


@router.post("/site-photos/upload")
async def upload_site_photo(
    project_id: str = Form(...),
    caption: str = Form(None),
    category: str = Form("progress"),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user)
):
    BLOCKED_EXT = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'msi', 'dll'}
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else ""
    if ext in BLOCKED_EXT:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' is not allowed.")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum 50MB.")
    file_id = await fs.upload_from_stream(
        file.filename,
        contents,
        metadata={"contentType": file.content_type, "uploaded_by": user.user_id}
    )
    
    photo = SitePhoto(
        project_id=project_id,
        file_id=str(file_id),
        caption=caption,
        category=category,
        uploaded_by_user_id=user.user_id
    )
    
    photo_dict = photo.model_dump()
    photo_dict["captured_at"] = photo_dict["captured_at"].isoformat()
    photo_dict["created_at"] = photo_dict["created_at"].isoformat()
    await db.site_photos.insert_one(photo_dict)
    
    await create_audit_log(user.user_id, "upload", "site_photo", photo.photo_id, {"project_id": project_id})
    
    return photo


@router.get("/site-photos/{project_id}")
async def get_site_photos(project_id: str, user: User = Depends(get_current_user)):
    photos = await db.site_photos.find({"project_id": project_id}, {"_id": 0}).sort("captured_at", -1).to_list(1000)
    for photo in photos:
        if isinstance(photo.get("captured_at"), str):
            photo["captured_at"] = datetime.fromisoformat(photo["captured_at"])
        if isinstance(photo.get("created_at"), str):
            photo["created_at"] = datetime.fromisoformat(photo["created_at"])
    return photos


@router.post("/documents/upload")
async def upload_document(
    project_id: str = Form(...),
    title: str = Form(...),
    category: str = Form(...),
    file: UploadFile = File(...),
    user: User = Depends(get_current_user)
):
    BLOCKED_EXT = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'msi', 'dll'}
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else ""
    if ext in BLOCKED_EXT:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' is not allowed.")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum 50MB.")
    file_id = await fs.upload_from_stream(
        file.filename,
        contents,
        metadata={"contentType": file.content_type, "uploaded_by": user.user_id}
    )
    
    document = ProjectDocument(
        project_id=project_id,
        file_id=str(file_id),
        title=title,
        category=category,
        uploaded_by_user_id=user.user_id
    )
    
    doc_dict = document.model_dump()
    doc_dict["created_at"] = doc_dict["created_at"].isoformat()
    await db.documents.insert_one(doc_dict)
    
    await create_audit_log(user.user_id, "upload", "document", document.document_id, {"project_id": project_id, "title": title})
    
    return document


@router.get("/documents/{project_id}")
async def get_documents(project_id: str, user: User = Depends(get_current_user)):
    documents = await db.documents.find({"project_id": project_id}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for doc in documents:
        if isinstance(doc.get("created_at"), str):
            doc["created_at"] = datetime.fromisoformat(doc["created_at"])
    return documents


@router.get("/files/{file_id}")
async def get_file(file_id: str, request: Request):
    # Cookie-based auth (needed for <img> tags and embedded content)
    session_token = request.cookies.get("session_token")
    if not session_token:
        raise HTTPException(status_code=401, detail="Authentication required")
    session = await db.user_sessions.find_one({"session_token": session_token}, {"_id": 0})
    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    from bson.objectid import ObjectId
    try:
        grid_out = await fs.open_download_stream(ObjectId(file_id))
        contents = await grid_out.read()
        content_type = grid_out.metadata.get("contentType", "application/octet-stream") if grid_out.metadata else "application/octet-stream"
        return Response(content=contents, media_type=content_type)
    except Exception:
        raise HTTPException(status_code=404, detail="File not found")


@router.get("/notifications")
async def get_notifications(user: User = Depends(get_current_user)):
    notifs = await db.notifications.find({"user_id": user.user_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for n in notifs:
        if isinstance(n.get("created_at"), str):
            n["created_at"] = datetime.fromisoformat(n["created_at"])
    return notifs


@router.patch("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, user: User = Depends(get_current_user)):
    await db.notifications.update_one(
        {"notification_id": notification_id, "user_id": user.user_id},
        {"$set": {"read": True}}
    )
    return {"message": "Notification marked as read"}


@router.post("/users")
async def create_user(user_data: User, current_user: User = Depends(get_current_user)):
    if current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can create users")
    
    existing = await db.users.find_one({"email": user_data.email}, {"_id": 0})
    if existing:
        raise HTTPException(status_code=400, detail="User already exists")
    
    user_dict = user_data.model_dump()
    user_dict["created_at"] = user_dict["created_at"].isoformat()
    await db.users.insert_one(user_dict)
    
    return user_data


@router.get("/users")
async def get_users(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    users = await db.users.find({}, {"_id": 0, "totp_secret": 0, "totp_secret_pending": 0}).to_list(1000)
    for u in users:
        u["has_password"] = bool(u.pop("password_hash", None))
        if isinstance(u.get("created_at"), str):
            u["created_at"] = datetime.fromisoformat(u["created_at"])
    return users


@router.patch("/users/{user_id}/role")
async def update_user_role(user_id: str, role: UserRole, current_user: User = Depends(get_current_user)):
    if current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can update roles")
    
    target = await db.users.find_one({"user_id": user_id}, {"_id": 0, "extra_roles": 1}) or {}
    await db.users.update_one({"user_id": user_id}, {"$set": {"role": role, "extra_roles": clean_extra_roles(role, target.get("extra_roles"))}})
    return {"message": "Role updated"}


async def create_audit_log(user_id: str, action: str, entity_type: str, entity_id: str, changes: Optional[Dict] = None):
    log = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        changes=changes
    )
    log_dict = log.model_dump()
    log_dict["created_at"] = log_dict["created_at"].isoformat()
    log_dict["audit_id"] = log_dict.get("log_id", f"aud_{uuid.uuid4().hex[:8]}")
    await db.audit_logs.insert_one(log_dict)


# ==================== WORK ORDER ASSIGNMENT ENDPOINTS ====================

class WorkOrderAssignmentCreate(BaseModel):
    work_order_id: str
    project_id: str
    assigned_to_user_id: str
    due_date: str
    priority: str = "medium"
    notes: Optional[str] = None


# ==================== WORK ORDER NOTE TEMPLATES ====================
# Reusable note templates the Planning team can pick from when creating a
# Work Order. Templates are shared org-wide so HR/Planning Head doesn't have
# to retype standard verbiage like "Material at contractor's cost" etc.

@router.get("/wo-note-templates")
async def list_wo_note_templates(user: User = Depends(get_current_user)):
    items = await db.wo_note_templates.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return items


@router.post("/wo-note-templates")
async def create_wo_note_template(body: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    text = (body or {}).get("text", "").strip()
    label = (body or {}).get("label", "").strip() or (text[:60] + ("…" if len(text) > 60 else ""))
    if not text:
        raise HTTPException(status_code=400, detail="Note text is required")
    tpl = {
        "template_id": f"wnt_{uuid.uuid4().hex[:10]}",
        "label": label,
        "text": text,
        "created_by": user.user_id,
        "created_by_name": user.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.wo_note_templates.insert_one(tpl)
    tpl.pop("_id", None)
    return tpl


@router.delete("/wo-note-templates/{template_id}")
async def delete_wo_note_template(template_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    res = await db.wo_note_templates.delete_one({"template_id": template_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"message": "Deleted"}


@router.get("/work-order-assignments/{project_id}")
async def get_work_order_assignments(project_id: str, user: User = Depends(get_current_user)):
    assignments = await db.work_order_assignments.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for assignment in assignments:
        if isinstance(assignment.get("assignment_date"), str):
            assignment["assignment_date"] = datetime.fromisoformat(assignment["assignment_date"])
        if isinstance(assignment.get("due_date"), str):
            assignment["due_date"] = datetime.fromisoformat(assignment["due_date"])
        if isinstance(assignment.get("created_at"), str):
            assignment["created_at"] = datetime.fromisoformat(assignment["created_at"])
    return assignments


@router.get("/work-order-assignments")
async def get_all_work_order_assignments(user: User = Depends(get_current_user)):
    if user.limited_to(UserRole.SITE_ENGINEER):
        assignments = await db.work_order_assignments.find({"assigned_to_user_id": user.user_id}, {"_id": 0}).to_list(1000)
    else:
        assignments = await db.work_order_assignments.find({}, {"_id": 0}).to_list(1000)
    
    for assignment in assignments:
        if isinstance(assignment.get("assignment_date"), str):
            assignment["assignment_date"] = datetime.fromisoformat(assignment["assignment_date"])
        if isinstance(assignment.get("due_date"), str):
            assignment["due_date"] = datetime.fromisoformat(assignment["due_date"])
        if isinstance(assignment.get("created_at"), str):
            assignment["created_at"] = datetime.fromisoformat(assignment["created_at"])
    return assignments


@router.post("/work-order-assignments")
async def create_work_order_assignment(assignment_input: WorkOrderAssignmentCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    assignment = WorkOrderAssignment(
        work_order_id=assignment_input.work_order_id,
        project_id=assignment_input.project_id,
        assigned_to_user_id=assignment_input.assigned_to_user_id,
        assigned_by_user_id=user.user_id,
        assignment_date=datetime.now(timezone.utc),
        due_date=datetime.fromisoformat(assignment_input.due_date),
        priority=assignment_input.priority,
        notes=assignment_input.notes
    )
    
    assignment_dict = assignment.model_dump()
    assignment_dict["assignment_date"] = assignment_dict["assignment_date"].isoformat()
    assignment_dict["due_date"] = assignment_dict["due_date"].isoformat()
    assignment_dict["created_at"] = assignment_dict["created_at"].isoformat()
    
    await db.work_order_assignments.insert_one(assignment_dict)
    
    # Notify assigned user
    assigned_user = await db.users.find_one({"user_id": assignment.assigned_to_user_id}, {"_id": 0})
    if assigned_user:
        notif = Notification(
            user_id=assignment.assigned_to_user_id,
            title="New Work Order Assignment",
            message=f"You have been assigned work order {assignment.work_order_id}",
            link="/work-orders"
        )
        notif_dict = notif.model_dump()
        notif_dict["created_at"] = notif_dict["created_at"].isoformat()
        await db.notifications.insert_one(notif_dict)
    
    await create_audit_log(user.user_id, "create", "work_order_assignment", assignment.assignment_id, {"work_order_id": assignment.work_order_id})
    return assignment


@router.patch("/work-order-assignments/{assignment_id}/status")
async def update_assignment_status(assignment_id: str, status: str, user: User = Depends(get_current_user)):
    await db.work_order_assignments.update_one(
        {"assignment_id": assignment_id},
        {"$set": {"status": status}}
    )
    await create_audit_log(user.user_id, "update", "work_order_assignment", assignment_id, {"status": status})
    return {"message": "Assignment status updated"}


# ==================== PROJECT COMMITMENT ENDPOINTS ====================

class ProjectCommitmentCreate(BaseModel):
    project_id: str
    item_name: str
    quantity: float
    units: str
    unit_rate: float
    category: str


@router.get("/project-commitments/{project_id}")
async def get_project_commitments(project_id: str, user: User = Depends(get_current_user)):
    commitments = await db.project_commitments.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for commitment in commitments:
        if isinstance(commitment.get("committed_date"), str):
            commitment["committed_date"] = datetime.fromisoformat(commitment["committed_date"])
        if isinstance(commitment.get("created_at"), str):
            commitment["created_at"] = datetime.fromisoformat(commitment["created_at"])
    return commitments


@router.post("/project-commitments")
async def create_project_commitment(commitment_input: ProjectCommitmentCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    total_cost = commitment_input.quantity * commitment_input.unit_rate
    
    commitment = ProjectCommitment(
        project_id=commitment_input.project_id,
        item_name=commitment_input.item_name,
        quantity=commitment_input.quantity,
        units=commitment_input.units,
        unit_rate=commitment_input.unit_rate,
        total_cost=total_cost,
        category=commitment_input.category
    )
    
    commitment_dict = commitment.model_dump()
    commitment_dict["committed_date"] = commitment_dict["committed_date"].isoformat()
    commitment_dict["created_at"] = commitment_dict["created_at"].isoformat()
    
    await db.project_commitments.insert_one(commitment_dict)
    await create_audit_log(user.user_id, "create", "project_commitment", commitment.commitment_id, {"item": commitment.item_name})
    
    return commitment


@router.delete("/project-commitments/{commitment_id}")
async def delete_project_commitment(commitment_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    await db.project_commitments.delete_one({"commitment_id": commitment_id})
    await create_audit_log(user.user_id, "delete", "project_commitment", commitment_id, {})
    return {"message": "Commitment deleted"}


# ==================== SUPER ADMIN NOTIFICATION ENDPOINTS ====================

@router.get("/admin/notifications")
async def get_admin_notifications(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    
    # Get all notifications across all users
    notifs = await db.notifications.find({}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for n in notifs:
        if isinstance(n.get("created_at"), str):
            n["created_at"] = datetime.fromisoformat(n["created_at"])
    return notifs


@router.get("/admin/pending-approvals")
async def get_pending_approvals(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    
    pending_work_orders = await db.work_orders.find({"status": WorkOrderStatus.SUBMITTED}, {"_id": 0}).to_list(1000)
    for wo in pending_work_orders:
        if isinstance(wo.get("created_at"), str):
            wo["created_at"] = datetime.fromisoformat(wo["created_at"])
    
    return {
        "pending_work_orders": pending_work_orders,
        "count": len(pending_work_orders)
    }


@router.get("/admin/dashboard-summary")
async def get_admin_dashboard_summary(user: User = Depends(get_current_user)):
    """Get comprehensive Super Admin dashboard data — optimized with bulk queries"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    
    # Get all projects
    projects = await db.projects.find({}, {"_id": 0}).to_list(1000)
    project_ids = [p.get("project_id") for p in projects]
    
    # Bulk-fetch all related data in parallel
    scope_all, additions_all, stages_all, deductions_all, expenses_all = await asyncio.gather(
        db.scope_items.find({"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "total_amount": 1}).to_list(10000),
        db.additional_costs.find({"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "estimated_amount": 1, "income_received": 1, "client_approval_status": 1}).to_list(10000),
        db.payment_stages.find({"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "amount_received": 1}).to_list(10000),
        db.deductions.find({"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "amount": 1, "client_approval_status": 1}).to_list(10000),
        db.expenses.find({"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "amount": 1}).to_list(10000),
    )
    
    # Index by project_id
    from collections import defaultdict
    scope_by_proj = defaultdict(list)
    for s in scope_all: scope_by_proj[s["project_id"]].append(s)
    add_by_proj = defaultdict(list)
    for a in additions_all: add_by_proj[a["project_id"]].append(a)
    stages_by_proj = defaultdict(list)
    for st in stages_all: stages_by_proj[st["project_id"]].append(st)
    ded_by_proj = defaultdict(list)
    for d in deductions_all: ded_by_proj[d["project_id"]].append(d)
    exp_by_proj = defaultdict(list)
    for e in expenses_all: exp_by_proj[e["project_id"]].append(e)
    
    totals = {
        "project_total_value": 0, "project_addition_cost": 0, "project_value_total": 0,
        "income_project": 0, "income_additional": 0, "income_total": 0,
        "balance_project": 0, "balance_additional": 0, "balance_grand_total": 0,
        "total_expense": 0, "cash_in_book": 0, "total_projects": len(projects)
    }
    
    project_summaries = []
    for p in projects:
        pid = p.get("project_id")
        scope_items = scope_by_proj.get(pid, [])
        scope_total = sum(i.get("total_amount", 0) for i in scope_items)
        project_value = scope_total if scope_items else p.get("total_value", 0)
        
        # Additions only count toward project value once the CLIENT has approved them.
        additions_total = sum(c.get("estimated_amount", 0) for c in add_by_proj.get(pid, []) if c.get("client_approval_status") == "client_approved")
        additions_income = sum(c.get("income_received", 0) for c in add_by_proj.get(pid, []))
        payment_received = sum(s.get("amount_received", 0) for s in stages_by_proj.get(pid, []))
        deductions_total = sum(d.get("amount", 0) for d in ded_by_proj.get(pid, []) if d.get("client_approval_status") == "client_approved")
        expenses_total = sum(e.get("amount", 0) for e in exp_by_proj.get(pid, []))
        
        value_total = project_value + additions_total
        income_total = payment_received + additions_income
        balance_project = project_value - payment_received
        balance_additional = additions_total - additions_income
        balance_total = balance_project + balance_additional - deductions_total
        cash_in_book = income_total - expenses_total
        
        totals["project_total_value"] += project_value
        totals["project_addition_cost"] += additions_total
        totals["project_value_total"] += value_total
        totals["income_project"] += payment_received
        totals["income_additional"] += additions_income
        totals["income_total"] += income_total
        totals["balance_project"] += balance_project
        totals["balance_additional"] += balance_additional
        totals["balance_grand_total"] += balance_total
        totals["total_expense"] += expenses_total
        totals["cash_in_book"] += cash_in_book
        
        project_summaries.append({
            "project_id": pid, "name": p.get("name"), "client_name": p.get("client_name"),
            "location": p.get("location"), "status": p.get("status"),
            "project_value": project_value, "additions": additions_total,
            "total_value": value_total, "income_received": income_total,
            "deductions": deductions_total, "balance": balance_total,
            "expenses": expenses_total, "cash_in_book": cash_in_book
        })
    
    return {"totals": totals, "projects": project_summaries}


@router.get("/admin/financial-overview")
async def get_financial_overview(user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    
    projects = await db.projects.find({}, {"_id": 0}).to_list(1000)
    
    # Calculate totals
    summary = {
        "total_project_value": 0,
        "total_additional_cost": 0,
        "total_value": 0,
        "total_income_project": 0,
        "total_income_additional": 0,
        "total_income": 0,
        "total_balance_project": 0,
        "total_balance_additional": 0,
        "total_balance": 0,
        "total_expense": 0,
        "total_cash_in_book": 0
    }
    
    project_details = []
    for idx, p in enumerate(projects):
        project_value = p.get("total_value", 0)
        additional_cost = p.get("additional_cost", 0)
        income_project = p.get("income_project", 0)
        income_additional = p.get("income_additional", 0)
        total_expense = p.get("total_expense", 0)
        
        # Auto-calculated fields
        value_total = project_value + additional_cost
        income_total = income_project + income_additional
        balance_project = project_value - income_project
        balance_additional = additional_cost - income_additional
        balance_total = balance_project + balance_additional
        cash_in_book = income_total - total_expense
        
        project_details.append({
            "sno": idx + 1,
            "project_id": p.get("project_id"),
            "name": p.get("name"),
            "status": p.get("status", "planning"),
            # Input fields (red)
            "project_value": project_value,
            "additional_cost": additional_cost,
            "income_project": income_project,
            "income_additional": income_additional,
            "total_expense": total_expense,
            # Calculated fields
            "value_total": value_total,
            "income_total": income_total,
            "balance_project": balance_project,
            "balance_additional": balance_additional,
            "balance_total": balance_total,
            "cash_in_book": cash_in_book
        })
        
        # Update summary
        summary["total_project_value"] += project_value
        summary["total_additional_cost"] += additional_cost
        summary["total_value"] += value_total
        summary["total_income_project"] += income_project
        summary["total_income_additional"] += income_additional
        summary["total_income"] += income_total
        summary["total_balance_project"] += balance_project
        summary["total_balance_additional"] += balance_additional
        summary["total_balance"] += balance_total
        summary["total_expense"] += total_expense
        summary["total_cash_in_book"] += cash_in_book
    
    return {
        "summary": summary,
        "projects": project_details
    }


# ==================== PROJECT SEARCH & FILTER ====================

@router.get("/projects/search")
async def search_projects(
    q: Optional[str] = None,
    project_id: Optional[str] = None,
    project_code: Optional[str] = None,
    user: User = Depends(get_current_user)
):
    """Search projects by name, ID, code, or client name - available to all authenticated users"""
    query = {}
    
    if project_id:
        query["project_id"] = project_id
    elif project_code:
        query["project_code"] = {"$regex": project_code, "$options": "i"}
    elif q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"project_id": {"$regex": q, "$options": "i"}},
            {"project_code": {"$regex": q, "$options": "i"}},
            {"client_name": {"$regex": q, "$options": "i"}}
        ]
    
    projects = await db.projects.find(query, {
        "_id": 0,
        "project_id": 1,
        "project_code": 1,
        "name": 1,
        "client_name": 1,
        "location": 1,
        "status": 1,
        "current_stage": 1,
        "total_value": 1
    }).sort("created_at", -1).to_list(50)
    
    return projects


@router.get("/projects/list-for-filter")
async def get_projects_for_filter(user: User = Depends(get_current_user)):
    """Get minimal project list for dropdown filters across all boards"""
    projects = await db.projects.find({}, {
        "_id": 0,
        "project_id": 1,
        "project_code": 1,
        "name": 1,
        "client_name": 1,
        "status": 1
    }).sort("name", 1).to_list(500)
    
    return projects


@router.post("/projects/{project_id}/link-client")
async def link_client_to_project(project_id: str, client_user_id: str, user: User = Depends(get_current_user)):
    """Link a client user to a project for portal access"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    # Verify client exists
    client = await db.users.find_one({"user_id": client_user_id, "role": "client"}, {"_id": 0})
    if not client:
        raise HTTPException(status_code=404, detail="Client user not found")
    
    # Update project
    result = await db.projects.update_one(
        {"project_id": project_id},
        {"$set": {
            "client_user_id": client_user_id,
            "client_email": client.get("email")
        }}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    
    await create_audit_log(user.user_id, "link_client", "project", project_id, {"client_user_id": client_user_id})
    
    # Notify client
    await create_notification(client_user_id, "You now have access to view your project in the Client Portal.")
    
    return {"message": "Client linked successfully"}


@router.post("/projects/{project_id}/create-client-portal")
async def create_client_portal(project_id: str, data: dict, user: User = Depends(get_current_user)):
    """CRE creates client login credentials for a specific project.
    Body: { email, password }
    - If a client user with that email exists, links it to the project (and updates password).
    - If not, creates a new 'client' user.
    Returns the credentials so CRE can copy/share via WhatsApp.
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Only CRE / PM / Super Admin can create client portal access")

    email = (data.get("email") or "").strip().lower()
    password = (data.get("password") or "").strip()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email is required")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Lazy-import auth helper
    from .auth import hash_password as _hash
    pw_hash = _hash(password)

    existing = await db.users.find_one({"email": email}, {"_id": 0})
    now = datetime.now(timezone.utc).isoformat()

    if existing:
        # Re-use this account; ensure role is client (or already client) & update password.
        if existing.get("role") not in (UserRole.CLIENT.value, "client"):
            # Don't downgrade an internal account
            raise HTTPException(status_code=400, detail="An account with this email already exists with a different role. Use a different email.")
        await db.users.update_one(
            {"user_id": existing["user_id"]},
            {"$set": {"password_hash": pw_hash, "is_active": True, "name": existing.get("name") or project.get("client_name", "Client"), "updated_at": now}}
        )
        client_user_id = existing["user_id"]
    else:
        client_user_id = f"u_{uuid.uuid4().hex[:8]}"
        client_doc = {
            "user_id": client_user_id,
            "name": project.get("client_name") or "Client",
            "email": email,
            "phone": project.get("client_phone") or "",
            "role": UserRole.CLIENT.value,
            "password_hash": pw_hash,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "created_by": user.user_id,
        }
        await db.users.insert_one(client_doc)

    # Link to project (always overwrite so CRE can transfer access)
    await db.projects.update_one(
        {"project_id": project_id},
        {"$set": {"client_user_id": client_user_id, "client_email": email, "client_portal_created_at": now, "client_portal_created_by": user.user_id}}
    )

    await create_audit_log(user.user_id, "create_client_portal", "project", project_id, {"client_user_id": client_user_id, "email": email})

    return {
        "message": "Client portal created",
        "project_id": project_id,
        "project_name": project.get("name"),
        "client_user_id": client_user_id,
        "email": email,
        "password": password,  # returned ONCE so CRE can share. Not stored in plain text anywhere else.
        "portal_url": f"/client",
    }


# ==================== CLIENT LOGINS (CRE Board → Client Logins) ====================
# Every project with its client's portal login: create one, reset its password
# (both through create-client-portal above), or switch it off and on.
# Like every CRE Board screen (operations._cre_project_scope_filter), a CRE sees the
# full project pool, not only the projects where they are team.cre.

CLIENT_LOGIN_ROLES = (UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.CRE)


@router.get("/cre/client-logins")
async def list_client_logins(user: User = Depends(get_current_user)):
    """Projects with their client and portal login, newest first."""
    if user.role not in CLIENT_LOGIN_ROLES:
        raise HTTPException(status_code=403, detail="Only CRE / PM / Super Admin can manage client logins")
    query = {"$or": [{"is_deleted": {"$exists": False}}, {"is_deleted": False}]}
    projects = await db.projects.find(query, {
        "_id": 0, "project_id": 1, "name": 1, "project_code": 1, "client_name": 1, "client_phone": 1, "client_email": 1,
        "status": 1, "location": 1, "client_user_id": 1, "client_portal_created_at": 1, "client_portal_created_by": 1,
        "created_at": 1}).sort("created_at", -1).to_list(2000)
    ids = list({p["client_user_id"] for p in projects if p.get("client_user_id")})
    clients = {u["user_id"]: u async for u in db.users.find(
        {"user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "email": 1, "name": 1, "is_active": 1, "role": 1})}
    makers = {u["user_id"]: u.get("name", "") async for u in db.users.find(
        {"user_id": {"$in": list({p["client_portal_created_by"] for p in projects if p.get("client_portal_created_by")})}},
        {"_id": 0, "user_id": 1, "name": 1})}
    rows = []
    for p in projects:
        login = clients.get(p.get("client_user_id"))
        rows.append({
            **{k: p.get(k) for k in ("project_id", "name", "project_code", "client_name", "client_phone", "client_email", "status",
                                     "location")},
            "login": {"user_id": login["user_id"], "email": login.get("email"), "is_active": login.get("is_active", True),
                      "created_at": p.get("client_portal_created_at"),
                      "created_by_name": makers.get(p.get("client_portal_created_by"), "")} if login else None,
        })
    return {"rows": rows}


@router.post("/projects/{project_id}/client-login/active")
async def set_client_login_active(project_id: str, data: dict = Body(...), user: User = Depends(get_current_user)):
    """Switch the project's client login off (signed out at once, cannot sign in) or on again."""
    if user.role not in CLIENT_LOGIN_ROLES:
        raise HTTPException(status_code=403, detail="Only CRE / PM / Super Admin can manage client logins")
    active = data.get("active")
    if not isinstance(active, bool):
        raise HTTPException(status_code=400, detail="Say whether the login is active (true or false)")
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    client_user_id = project.get("client_user_id")
    client = await db.users.find_one({"user_id": client_user_id}, {"_id": 0, "role": 1}) if client_user_id else None
    if not client:
        raise HTTPException(status_code=404, detail="This project has no client login yet")
    if client.get("role") not in (UserRole.CLIENT.value, "client"):
        raise HTTPException(status_code=400, detail="This login is not a client login")
    await db.users.update_one({"user_id": client_user_id}, {"$set": {
        "is_active": active, "updated_at": datetime.now(timezone.utc).isoformat()}})
    if not active:
        await db.user_sessions.delete_many({"user_id": client_user_id})
    await create_audit_log(user.user_id, "client_login_enabled" if active else "client_login_disabled", "project", project_id,
                           {"client_user_id": client_user_id})
    return {"is_active": active}


# ==================== FULL CRUD - UPDATE/DELETE ENDPOINTS ====================

# Project Update/Delete
class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    client_name: Optional[str] = None
    client_user_id: Optional[str] = None
    client_email: Optional[str] = None
    client_phone: Optional[str] = None
    location: Optional[str] = None
    total_value: Optional[float] = None
    additional_cost: Optional[float] = None
    income_project: Optional[float] = None
    income_additional: Optional[float] = None
    total_expense: Optional[float] = None
    status: Optional[str] = None
    package_id: Optional[str] = None
    # Timeline — Client Portal shows these as Start Date / Expected Completion.
    # Accept YYYY-MM-DD strings from the date picker; backend stores as-is.
    start_date: Optional[str] = None
    expected_completion: Optional[str] = None
    # Shown on every project header as "Plot Area: N SQ.FT" / "Build Up Area: N SQ.FT".
    plot_area: Optional[float] = None
    buildup_area: Optional[float] = None


@router.patch("/projects/{project_id}")
async def update_project(project_id: str, update_data: ProjectUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.CRE, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    # Allow explicitly clearing package_id
    raw = update_data.model_dump()
    if "package_id" in raw and raw["package_id"] == "":
        update_dict["package_id"] = None
    if not update_dict:
        raise HTTPException(status_code=400, detail="No fields to update")
    
    await db.projects.update_one({"project_id": project_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "project", project_id, update_dict)
    return {"message": "Project updated"}


@router.post("/admin/projects/bulk-soft-delete")
async def bulk_soft_delete_projects(body: dict, user: User = Depends(get_current_user)):
    """Super-Admin-only bulk soft-delete from the CRE Board → All Projects
    bulk-select UI. Each project is marked `is_deleted=True` (same as the
    single-delete endpoint) so it disappears from every board, but income,
    expenses and stages remain in MongoDB and the action is reversible via
    `/projects/{id}/restore`.

    Body: { "project_ids": ["..."], "confirm": "DELETE" }
    The `confirm` token must equal the literal string "DELETE" — the UI
    forces the user to type it. This is a deliberate friction point so a
    25-row bulk select cannot wipe a board with a single misclick.
    """
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can bulk-delete projects")
    ids = body.get("project_ids") or []
    confirm = (body.get("confirm") or "").strip()
    if confirm != "DELETE":
        raise HTTPException(status_code=400, detail="Confirmation token must be the literal string 'DELETE'")
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="project_ids list is required")
    if len(ids) > 200:
        raise HTTPException(status_code=400, detail="Bulk delete is capped at 200 projects per request")

    now = datetime.now(timezone.utc).isoformat()
    result = await db.projects.update_many(
        {"project_id": {"$in": ids}, "$or": [{"is_deleted": {"$exists": False}}, {"is_deleted": False}]},
        {"$set": {
            "is_deleted": True,
            "deleted_at": now,
            "deleted_by": user.user_id,
            "deleted_by_name": user.name,
            "deleted_reason": "Super Admin bulk delete from CRE Board",
        }},
    )
    # Audit each one individually so the activity log reflects every
    # project that actually flipped state.
    for pid in ids:
        await create_audit_log(user.user_id, "soft_delete", "project", pid, {"bulk": True})
    return {"ok": True, "soft_deleted": result.modified_count, "requested": len(ids)}


@router.delete("/projects/{project_id}")
async def delete_project(project_id: str, hard: bool = False, user: User = Depends(get_current_user)):
    """Soft-delete a project (default) or permanently delete (Super Admin + no financials).

    SOFT DELETE (default):
      - Sets is_deleted=true on the project doc
      - Project disappears from ALL lists / boards / dashboards
      - Income, expenses, payment stages, scope items, deductions — ALL preserved
      - Reversible via /projects/{id}/restore by Super Admin
      - Allowed for: Super Admin, and Planning if project is in planning stage or already archived

    HARD DELETE (?hard=true):
      - Super Admin only
      - REJECTED if the project has ANY financial records (income / expenses / payments)
      - This protects accounting/audit history
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Super Admin or Planning can delete projects")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # Permission gate for Planning role (unchanged)
    if user.role == UserRole.PLANNING:
        allowed_statuses = ["in_planning", "planning", "draft", "pending"]
        project_status = project.get("status", "").lower()
        project_stage = project.get("project_stage", "").lower()
        is_archived = bool(project.get("is_archived"))
        if not is_archived and project_status not in allowed_statuses and project_stage not in allowed_statuses:
            raise HTTPException(status_code=403, detail="Planning can only delete projects in planning/draft stage or archived projects")

    # ----- HARD DELETE path -----
    if hard:
        # Super Admin can hard-delete any project (subject to finance check below).
        # Planning can hard-delete only ARCHIVED projects (subject to finance check).
        if user.role == UserRole.PLANNING:
            if not bool(project.get("is_archived")):
                raise HTTPException(status_code=403, detail="Planning can only permanently delete projects that are already archived")
        elif user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Only Super Admin or Planning (archived projects) can permanently delete")

        # Refuse if any financial record exists for this project
        finance_collections = [
            ("income", "incoming payments"),
            ("recorded_expenses", "expenses"),
            ("labour_expenses", "labour expenses"),
            ("material_expenses", "material expenses"),
            ("vendor_service_expenses", "vendor service expenses"),
        ]
        # payment_stages with any collected_amount > 0 also counts as financial
        for coll, label in finance_collections:
            count = await db[coll].count_documents({"project_id": project_id})
            if count > 0:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot permanently delete: project has {count} {label} record(s). Use soft delete to hide the project while preserving accounting history.",
                )
        # Check for collected payments on payment stages
        collected = await db.payment_stages.count_documents({
            "project_id": project_id,
            "$or": [
                {"collected_amount": {"$gt": 0}},
                {"status": {"$in": ["paid", "completed", "received", "verified"]}},
            ],
        })
        if collected > 0:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot permanently delete: project has {collected} collected payment record(s). Use soft delete instead.",
            )

        # Safe to hard-delete — wipe project doc + non-financial child rows only
        await db.scope_items.delete_many({"project_id": project_id})
        await db.payment_stages.delete_many({"project_id": project_id})  # all uncollected
        await db.additional_costs.delete_many({"project_id": project_id})
        await db.deductions.delete_many({"project_id": project_id})
        await db.projects.delete_one({"project_id": project_id})
        await create_audit_log(user.user_id, "hard_delete", "project", project_id, {"deleted_by_role": user.role.value})
        return {"message": "Project permanently deleted (no financial records existed)", "hard_deleted": True}

    # ----- SOFT DELETE path (default) -----
    if project.get("is_deleted"):
        return {"message": "Project already deleted (soft)", "soft_deleted": True}

    now = datetime.now(timezone.utc).isoformat()
    await db.projects.update_one(
        {"project_id": project_id},
        {"$set": {
            "is_deleted": True,
            "deleted_at": now,
            "deleted_by": user.user_id,
            "deleted_by_name": user.name,
        }},
    )
    await create_audit_log(user.user_id, "soft_delete", "project", project_id, {"deleted_by_role": user.role.value})
    return {
        "message": "Project hidden. All income/expense/payment records preserved for accounting.",
        "soft_deleted": True,
    }


@router.post("/projects/{project_id}/restore")
async def restore_project(project_id: str, user: User = Depends(get_current_user)):
    """Restore a soft-deleted project. Super Admin only."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can restore deleted projects")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not project.get("is_deleted"):
        return {"message": "Project is not deleted", "restored": False}

    await db.projects.update_one(
        {"project_id": project_id},
        {"$unset": {"deleted_at": "", "deleted_by": "", "deleted_by_name": ""},
         "$set": {"is_deleted": False}},
    )
    await create_audit_log(user.user_id, "restore", "project", project_id, {})
    return {"message": "Project restored. It will reappear in its original tab.", "restored": True}



# ==================== ARCHIVE / UNARCHIVE PROJECT ====================

@router.post("/projects/{project_id}/archive/send-otp")
async def archive_project_send_otp(project_id: str, user: User = Depends(get_current_user)):
    """Send a 6-digit OTP to Super Admin's email to authorize archiving a project.

    Archive is a high-impact action (project disappears from regular tabs and can
    only be deleted by Planning/Super Admin afterwards) — gating it with email-OTP
    prevents accidental clicks and creates an audit trail of the verifying email."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can archive projects")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1, "is_archived": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("is_archived"):
        raise HTTPException(status_code=400, detail="Project is already archived")

    otp_code = str(random.randint(100000, 999999))
    otp_hash = hashlib.sha256(otp_code.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    # Replace any prior OTP for this user/project
    await db.archive_otps.delete_many({"user_id": user.user_id, "project_id": project_id})
    await db.archive_otps.insert_one({
        "user_id": user.user_id,
        "project_id": project_id,
        "otp_hash": otp_hash,
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })

    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "email": 1, "name": 1})
    user_email = (user_doc or {}).get("email", "")
    user_name = (user_doc or {}).get("name", "Admin")

    if resend.api_key and user_email:
        try:
            params = {
                "from": SENDER_EMAIL,
                "to": [user_email],
                "subject": f"Archive Project OTP — {project.get('name', '')}",
                "html": f"""
                <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto;">
                    <div style="background: #1F2937; padding: 16px; text-align: center;">
                        <h2 style="margin: 0; color: #FBBF24;">Drawlead Construction ERP</h2>
                    </div>
                    <div style="padding: 24px; background: #fff; border: 1px solid #E5E7EB;">
                        <p style="color: #1F2937;">Hi {user_name},</p>
                        <p style="color: #4B5563;">You requested to <strong>archive</strong> project <strong>{project.get('name', '')}</strong>.</p>
                        <div style="text-align: center; margin: 24px 0; padding: 16px; background: #FEF3C7; border-radius: 8px;">
                            <p style="margin: 0; color: #92400E; font-size: 13px;">Your OTP Code</p>
                            <p style="margin: 8px 0 0; font-size: 32px; font-weight: bold; letter-spacing: 6px; color: #1F2937;">{otp_code}</p>
                        </div>
                        <p style="color: #9CA3AF; font-size: 12px;">This OTP expires in 10 minutes. If you did not request this, please ignore this email.</p>
                    </div>
                </div>
                """
            }
            await asyncio.to_thread(resend.Emails.send, params)
            logger.info(f"Archive OTP sent to {user_email}")
        except Exception as e:
            logger.error(f"Failed to send archive OTP email: {e}")

    masked_email = (user_email[:3] + "***" + user_email[user_email.index("@"):]) if user_email and "@" in user_email else "your email"
    return {"message": f"OTP sent to {masked_email}", "expires_in": 600}


@router.post("/projects/{project_id}/archive")
async def archive_project(project_id: str, data: dict = Body(default={}), user: User = Depends(get_current_user)):
    """Archive a project. SUPER ADMIN ONLY. Requires a valid email-OTP previously
    issued via /archive/send-otp. Archived projects move to the Archive tab and
    are excluded from regular New / Current / Delivered tabs."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can archive projects")

    otp_code = (data or {}).get("otp", "")
    if not otp_code:
        raise HTTPException(status_code=400, detail="OTP is required to archive a project")

    otp_hash = hashlib.sha256(otp_code.encode()).hexdigest()
    record = await db.archive_otps.find_one({
        "user_id": user.user_id,
        "project_id": project_id,
        "otp_hash": otp_hash,
    }, {"_id": 0})
    if not record:
        raise HTTPException(status_code=400, detail="Invalid OTP")
    if datetime.fromisoformat(record["expires_at"]) < datetime.now(timezone.utc):
        await db.archive_otps.delete_many({"user_id": user.user_id, "project_id": project_id})
        raise HTTPException(status_code=400, detail="OTP expired. Please request a new one.")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.get("is_archived"):
        return {"message": "Project already archived", "archived": True}

    now = datetime.now(timezone.utc).isoformat()
    await db.projects.update_one(
        {"project_id": project_id},
        {"$set": {
            "is_archived": True,
            "archived_at": now,
            "archived_by": user.user_id,
            "archived_by_name": user.name,
        }},
    )
    # OTP single-use
    await db.archive_otps.delete_many({"user_id": user.user_id, "project_id": project_id})
    await create_audit_log(user.user_id, "archive", "project", project_id, {"archived_by_role": user.role.value})
    return {"message": "Project archived", "archived": True}


@router.post("/projects/{project_id}/unarchive")
async def unarchive_project(project_id: str, user: User = Depends(get_current_user)):
    """Restore an archived project back to its previous tab."""
    archive_roles = [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.GENERAL_MANAGER,
                     UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT]
    if user.role not in archive_roles:
        raise HTTPException(status_code=403, detail="You don't have permission to unarchive projects")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    await db.projects.update_one(
        {"project_id": project_id},
        {"$unset": {"archived_at": "", "archived_by": "", "archived_by_name": ""},
         "$set": {"is_archived": False}},
    )
    await create_audit_log(user.user_id, "unarchive", "project", project_id, {})
    return {"message": "Project restored", "archived": False}


# ==================== PROJECT PACKAGE MATERIALS ====================

class PackageMaterialEntry(BaseModel):
    name: str
    brand: Optional[str] = ""
    unit: Optional[str] = ""
    price: Optional[float] = 0

class PackageMaterialsPayload(BaseModel):
    materials: List[PackageMaterialEntry]

@router.get("/projects/{project_id}/package-materials")
async def get_project_package_materials(project_id: str, user: User = Depends(get_current_user)):
    """Get project's saved package materials list"""
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "package_materials": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project.get("package_materials", [])

@router.put("/projects/{project_id}/package-materials")
async def save_project_package_materials(project_id: str, payload: PackageMaterialsPayload, user: User = Depends(get_current_user)):
    """Save/update project's package materials list"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.CRE, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    mats = [{"name": m.name, "brand": m.brand or "", "unit": m.unit or "", "price": float(m.price or 0)} for m in payload.materials]
    await db.projects.update_one({"project_id": project_id}, {"$set": {"package_materials": mats}})
    return {"message": "Materials saved", "count": len(mats)}



# BOQ Update/Delete
class BOQUpdate(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit_rate: Optional[float] = None
    locked: Optional[bool] = None


@router.patch("/boq/{boq_id}")
async def update_boq_item(boq_id: str, update_data: BOQUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Planning can update BOQ")
    
    # Check if BOQ is locked
    boq_item = await db.boq_items.find_one({"boq_id": boq_id}, {"_id": 0})
    if boq_item and boq_item.get("locked") and not update_data.locked:
        raise HTTPException(status_code=400, detail="BOQ item is locked")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    
    # Recalculate total_cost if quantity or rate changed
    if "quantity" in update_dict or "unit_rate" in update_dict:
        qty = update_dict.get("quantity", boq_item.get("quantity", 0))
        rate = update_dict.get("unit_rate", boq_item.get("unit_rate", 0))
        update_dict["total_cost"] = qty * rate
    
    await db.boq_items.update_one({"boq_id": boq_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "boq", boq_id, update_dict)
    return {"message": "BOQ item updated"}


@router.delete("/boq/{boq_id}")
async def delete_boq_item(boq_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Planning can delete BOQ")
    
    boq_item = await db.boq_items.find_one({"boq_id": boq_id}, {"_id": 0})
    if boq_item and boq_item.get("locked"):
        raise HTTPException(status_code=400, detail="Cannot delete locked BOQ item")
    
    await db.boq_items.delete_one({"boq_id": boq_id})
    await create_audit_log(user.user_id, "delete", "boq", boq_id, {})
    return {"message": "BOQ item deleted"}


# Vendor Update/Delete
class VendorUpdate(BaseModel):
    name: Optional[str] = None
    contact_person: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None


@router.patch("/vendors/{vendor_id}")
async def update_vendor(vendor_id: str, update_data: VendorUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROCUREMENT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    await db.vendors.update_one({"vendor_id": vendor_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "vendor", vendor_id, update_dict)
    return {"message": "Vendor updated"}


@router.delete("/vendors/{vendor_id}")
async def delete_vendor(vendor_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROCUREMENT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    await db.vendors.delete_one({"vendor_id": vendor_id})
    await create_audit_log(user.user_id, "delete", "vendor", vendor_id, {})
    return {"message": "Vendor deleted"}


# Expense Update/Delete
class ExpenseUpdate(BaseModel):
    category: Optional[str] = None
    amount: Optional[float] = None
    description: Optional[str] = None


@router.patch("/expenses/{expense_id}")
async def update_expense(expense_id: str, update_data: ExpenseUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Only Accountant can update expenses")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    await db.expenses.update_one({"expense_id": expense_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "expense", expense_id, update_dict)
    return {"message": "Expense updated"}


@router.delete("/expenses/{expense_id}")
async def delete_expense(expense_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Only Accountant can delete expenses")
    
    await db.expenses.delete_one({"expense_id": expense_id})
    await create_audit_log(user.user_id, "delete", "expense", expense_id, {})
    return {"message": "Expense deleted"}


# Payment Update/Delete
class PaymentUpdate(BaseModel):
    amount: Optional[float] = None
    description: Optional[str] = None


@router.patch("/payments/{payment_id}")
async def update_payment(payment_id: str, update_data: PaymentUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Only Accountant can update payments")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    await db.payments.update_one({"payment_id": payment_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "payment", payment_id, update_dict)
    return {"message": "Payment updated"}


@router.delete("/payments/{payment_id}")
async def delete_payment(payment_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Only Accountant can delete payments")
    
    await db.payments.delete_one({"payment_id": payment_id})
    await create_audit_log(user.user_id, "delete", "payment", payment_id, {})
    return {"message": "Payment deleted"}


# Purchase Order Update
class POUpdate(BaseModel):
    status: Optional[str] = None
    vehicle_number: Optional[str] = None
    dispatch_date: Optional[str] = None


@router.patch("/purchase-orders/{po_id}")
async def update_purchase_order(po_id: str, update_data: POUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROCUREMENT, UserRole.VENDOR]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    if "dispatch_date" in update_dict and update_dict["dispatch_date"]:
        update_dict["dispatch_date"] = datetime.fromisoformat(update_dict["dispatch_date"]).isoformat()
    
    await db.purchase_orders.update_one({"po_id": po_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "purchase_order", po_id, update_dict)
    return {"message": "Purchase order updated"}


# User Delete
@router.delete("/users/{user_id}")
async def delete_user(user_id: str, current_user: User = Depends(get_current_user)):
    if current_user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can delete users")
    
    if user_id == current_user.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    
    await db.users.delete_one({"user_id": user_id})
    await create_audit_log(current_user.user_id, "delete", "user", user_id, {})
    return {"message": "User deleted"}


# ==================== VENDOR PORTAL ENDPOINTS ====================

@router.get("/vendor-portal/dashboard")
async def get_vendor_dashboard(user: User = Depends(get_current_user)):
    if user.role != UserRole.VENDOR:
        raise HTTPException(status_code=403, detail="Vendor access only")
    
    # Get vendor linked to this user
    vendor = await db.vendors.find_one({"user_id": user.user_id}, {"_id": 0})
    if not vendor:
        return {
            "vendor": None,
            "purchase_orders": [],
            "stats": {"total_orders": 0, "pending": 0, "dispatched": 0, "completed": 0}
        }
    
    # Get all POs for this vendor
    pos = await db.purchase_orders.find({"vendor_id": vendor["vendor_id"]}, {"_id": 0}).to_list(1000)
    for po in pos:
        if isinstance(po.get("expected_delivery"), str):
            po["expected_delivery"] = datetime.fromisoformat(po["expected_delivery"])
        if po.get("dispatch_date") and isinstance(po["dispatch_date"], str):
            po["dispatch_date"] = datetime.fromisoformat(po["dispatch_date"])
        if isinstance(po.get("created_at"), str):
            po["created_at"] = datetime.fromisoformat(po["created_at"])
    
    stats = {
        "total_orders": len(pos),
        "pending": len([p for p in pos if p.get("status") == "pending"]),
        "dispatched": len([p for p in pos if p.get("status") == "dispatched"]),
        "completed": len([p for p in pos if p.get("status") == "completed"])
    }
    
    return {
        "vendor": vendor,
        "purchase_orders": pos,
        "stats": stats
    }


@router.patch("/vendor-portal/purchase-orders/{po_id}/dispatch")
async def vendor_dispatch_order(po_id: str, vehicle_number: str, user: User = Depends(get_current_user)):
    if user.role != UserRole.VENDOR:
        raise HTTPException(status_code=403, detail="Vendor access only")
    
    # Verify this PO belongs to the vendor
    vendor = await db.vendors.find_one({"user_id": user.user_id}, {"_id": 0})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    
    po = await db.purchase_orders.find_one({"po_id": po_id, "vendor_id": vendor["vendor_id"]}, {"_id": 0})
    if not po:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    
    await db.purchase_orders.update_one(
        {"po_id": po_id},
        {"$set": {
            "status": "dispatched",
            "vehicle_number": vehicle_number,
            "dispatch_date": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    # Notify procurement
    procurement_users = await db.users.find(holding(UserRole.PROCUREMENT), {"_id": 0}).to_list(100)
    for proc_user in procurement_users:
        notif = Notification(
            user_id=proc_user["user_id"],
            title="Order Dispatched",
            message=f"PO {po_id} has been dispatched. Vehicle: {vehicle_number}",
            link="/procurement"
        )
        notif_dict = notif.model_dump()
        notif_dict["created_at"] = notif_dict["created_at"].isoformat()
        await db.notifications.insert_one(notif_dict)
    
    await create_audit_log(user.user_id, "dispatch", "purchase_order", po_id, {"vehicle_number": vehicle_number})
    return {"message": "Order dispatched successfully"}


# Link vendor to user account
@router.patch("/vendors/{vendor_id}/link-user")
async def link_vendor_to_user(vendor_id: str, target_user_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROCUREMENT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    # Update user role to vendor
    await db.users.update_one({"user_id": target_user_id}, {"$set": {"role": UserRole.VENDOR}})
    
    # Link vendor to user
    await db.vendors.update_one({"vendor_id": vendor_id}, {"$set": {"user_id": target_user_id}})
    
    await create_audit_log(user.user_id, "link", "vendor", vendor_id, {"linked_user": target_user_id})
    return {"message": "Vendor linked to user"}


# ==================== COMPREHENSIVE PROJECT VIEW ENDPOINTS ====================

class PaymentStageCreate(BaseModel):
    project_id: str
    stage_label: str = "1"  # e.g., "1", "2a", "2b"
    stage_name: str
    percentage: float
    amount: float
    due_date: Optional[str] = None
    remarks: Optional[str] = None


class PaymentStageUpdate(BaseModel):
    stage_name: Optional[str] = None
    stage_label: Optional[str] = None
    percentage: Optional[float] = None
    amount: Optional[float] = None
    amount_received: Optional[float] = None
    status: Optional[str] = None
    due_date: Optional[str] = None
    remarks: Optional[str] = None


class PaymentCollectionInput(BaseModel):
    """Input for CRE to collect a payment"""
    amount_received: float
    payment_mode: Optional[str] = None  # Legacy single mode
    payment_reference: Optional[str] = None
    payment_date: Optional[str] = None
    remarks: Optional[str] = None
    cheque_details: Optional[list] = None  # [{cheque_number, bank_name, amount, cheque_date}]
    payment_entries: Optional[list] = None  # [{amount, payment_mode, reference, cheque_details}]


class AdditionalCostCreate(BaseModel):
    project_id: str
    description: str
    estimated_amount: float
    name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    price: Optional[float] = None
    remarks: Optional[str] = None
    section_id: Optional[str] = None


class AdditionalCostUpdate(BaseModel):
    description: Optional[str] = None
    estimated_amount: Optional[float] = None
    actual_amount: Optional[float] = None
    income_received: Optional[float] = None
    status: Optional[str] = None
    name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    price: Optional[float] = None
    remarks: Optional[str] = None
    section_id: Optional[str] = None  # Move addition between sections (or to ungrouped via empty string)


@router.get("/projects/{project_id}/comprehensive")
async def get_comprehensive_project_view(project_id: str, user: User = Depends(get_current_user)):
    """Get comprehensive project data including BOQ, payment schedule, and additional costs"""
    # IDOR Fix: Only management/financial roles can access comprehensive project view
    comprehensive_roles = [
        UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT,
        UserRole.PROJECT_MANAGER, UserRole.CRE, UserRole.PLANNING
    ]
    if user.role not in comprehensive_roles:
        raise HTTPException(status_code=403, detail="Access denied to comprehensive project data")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Get BOQ items
    boq_items = await db.boq_items.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    boq_total = sum(item.get("total_cost", 0) for item in boq_items)
    
    # Get payment schedule stages (sorted by user-assigned sort_order, fallback to created_at)
    payment_stages = await db.payment_stages.find({"project_id": project_id}, {"_id": 0}).sort([("sort_order", 1), ("created_at", 1)]).to_list(1000)
    for stage in payment_stages:
        if isinstance(stage.get("due_date"), str):
            stage["due_date"] = datetime.fromisoformat(stage["due_date"])
        if isinstance(stage.get("completed_date"), str):
            stage["completed_date"] = datetime.fromisoformat(stage["completed_date"])
        if isinstance(stage.get("created_at"), str):
            stage["created_at"] = datetime.fromisoformat(stage["created_at"])
    
    # Get additional cost items
    additional_costs = await db.additional_costs.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for cost in additional_costs:
        if isinstance(cost.get("created_at"), str):
            cost["created_at"] = datetime.fromisoformat(cost["created_at"])
    
    # Get payments and expenses for summary
    payments = await db.payments.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    expenses = await db.expenses.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    
    total_payments = sum(p.get("amount", 0) for p in payments)
    total_expenses = sum(e.get("amount", 0) for e in expenses)
    
    # Calculate payment schedule totals
    payment_schedule_total = sum(s.get("amount", 0) for s in payment_stages)
    payment_schedule_received = sum(s.get("amount_received", 0) for s in payment_stages)
    
    # Calculate additional cost totals
    additional_estimated = sum(c.get("estimated_amount", 0) for c in additional_costs)
    additional_actual = sum(c.get("actual_amount", 0) for c in additional_costs)
    additional_income = sum(c.get("income_received", 0) for c in additional_costs)
    
    # Project summary calculations
    project_value = project.get("total_value", 0)
    
    return {
        "project": project,
        "boq_items": boq_items,
        "boq_total": boq_total,
        "payment_stages": payment_stages,
        "additional_costs": additional_costs,
        "summary": {
            "project_value": project_value,
            "boq_total": boq_total,
            "payment_schedule_total": payment_schedule_total,
            "payment_schedule_received": payment_schedule_received,
            "payment_schedule_balance": payment_schedule_total - payment_schedule_received,
            "additional_estimated": additional_estimated,
            "additional_actual": additional_actual,
            "additional_income": additional_income,
            "additional_balance": additional_estimated - additional_income,
            "total_payments": total_payments,
            "total_expenses": total_expenses,
            "overall_balance": (project_value + additional_estimated) - (total_payments),
            "cash_in_book": total_payments - total_expenses
        }
    }


# Payment Stage CRUD
@router.get("/projects/{project_id}/payment-stages")
async def get_payment_stages(project_id: str, user: User = Depends(get_current_user)):
    stages = await db.payment_stages.find({"project_id": project_id}, {"_id": 0}).sort([("sort_order", 1), ("stage_number", 1), ("created_at", 1)]).to_list(1000)

    # Project Payment Schedule is for **client income collection only**.
    # Vendor/Labour-side rows (e.g. labour_rab "RAB-XX · Contractor" entries
    # auto-inserted when releasing RAB payments) belong on the Operations
    # cashbook + RAB tab — NOT here. Filter them out.
    def _is_vendor_or_labour_row(s):
        cat = (s.get("category") or "").lower()
        kind = (s.get("kind") or "").lower()
        if cat in ("labour", "vendor", "material", "expense"):
            return True
        if kind in ("labour_rab", "vendor_payment", "material_expense"):
            return True
        if s.get("rab_request_id") or s.get("rab_number") or s.get("contractor_id") or s.get("vendor_id"):
            return True
        # Stage name explicitly starts with "RAB-" or "labour_rab" sentinel.
        sname = (s.get("stage_name") or "").lower()
        if sname.startswith("rab-") or sname.startswith("rab "):
            return True
        return False
    stages = [s for s in stages if not _is_vendor_or_labour_row(s)]

    for stage in stages:
        if isinstance(stage.get("due_date"), str):
            stage["due_date"] = datetime.fromisoformat(stage["due_date"])
        if isinstance(stage.get("completed_date"), str):
            stage["completed_date"] = datetime.fromisoformat(stage["completed_date"])
        if isinstance(stage.get("created_at"), str):
            stage["created_at"] = datetime.fromisoformat(stage["created_at"])
    return stages


async def _resync_payment_stage_from_incomes(stage_id: str, stage: Dict[str, Any], user: Optional[User] = None) -> Dict[str, Any]:
    """Recompute a stage's `amount_received`/`status` from the sum of its
    actually-linked (payment_stage_id-matched), non-rejected income records
    — the source of truth — and persist only if it differs from what's
    currently stored. Silent no-op (no write, no audit entry) when nothing
    has drifted, so calling this on every dialog view is cheap and doesn't
    spam the audit log.

    Aug 7 2026 — `amount_received` is written by well over a dozen scattered
    code paths (approval, rejection, correction, reversal, cheque-bounce
    handling, self-heal blocks...), each doing its own incremental +/- math
    rather than going through one canonical recompute. Any one of those can
    drift, which is why a manual "Resync from Incomes" button existed at
    all — Sai Karthick reported having to click it every time. Rather than
    chase down and fix every incremental-math site (high risk in a heavily
    used financial flow), self-heal here instead: this same computation now
    also runs automatically whenever the stage detail is fetched, so the
    manual button becomes a no-op safety net instead of a mandatory step.
    """
    EXCLUDED_INC = {"rejected", "accountant_rejected", "under_correction", "pending_approval", "cheque_bounced"}
    incomes = await db.income.find(
        {"payment_stage_id": stage_id}, {"_id": 0, "amount": 1, "status": 1}
    ).to_list(500)
    total_received = sum(
        float(i.get("amount") or 0) for i in incomes if (i.get("status") or "approved") not in EXCLUDED_INC
    )

    stage_amount = float(stage.get("amount") or 0)
    current_received = float(stage.get("amount_received") or 0)
    if abs(total_received - current_received) < 0.5:
        return stage

    now = datetime.now(timezone.utc).isoformat()
    update_fields: Dict[str, Any] = {"amount_received": total_received, "updated_at": now}
    if stage_amount > 0 and total_received >= stage_amount:
        update_fields["status"] = "paid"
        update_fields["paid_at"] = stage.get("paid_at") or now
    elif total_received > 0:
        update_fields["status"] = "partial"
    else:
        update_fields["status"] = "pending"

    await db.payment_stages.update_one({"stage_id": stage_id}, {"$set": update_fields})
    if user:
        await create_audit_log(
            user.user_id, "resync", "payment_stage", stage_id,
            {"old_amount_received": current_received, "new_amount_received": total_received, "trigger": "auto"},
        )
    return {**stage, **update_fields}


@router.get("/payment-stages/{stage_id}/detail")
async def get_payment_stage_detail(stage_id: str, user: User = Depends(get_current_user)):
    """Full detail of a Payment Schedule row — opened by clicking a paid row.

    Visible to staff who can open the project (same rules as GET
    /projects/{id}). Clients, vendors and Project Managers are refused: the
    schedule hides money columns from PMs, so this must too.

    Returns:
      • stage    : the payment_stages doc
      • project  : minimal project info (name, code, value)
      • incomes  : all income rows linked to this stage (cleared & pending)
      • cheques  : all cheque docs whose stage_id matches OR linked via incomes
      • advance  : if the stage is an advance / linked to client advance income
      • timeline : ordered list of lifecycle events (created → requested → cre actions → accountant actions → collected → cleared)
    """
    if user.limited_to(UserRole.CLIENT, UserRole.VENDOR, UserRole.PROJECT_MANAGER):
        raise HTTPException(status_code=403, detail="Permission denied")

    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")
    if user.role != UserRole.SUPER_ADMIN:
        project_doc = await db.projects.find_one({"project_id": stage.get("project_id")}, {"_id": 0})
        if not project_doc:
            raise HTTPException(status_code=404, detail="Project not found")
        await _assert_can_view_project(project_doc, user)
    # Auto-heal — see _resync_payment_stage_from_incomes docstring. Runs on
    # every view so the popup always reflects the true linked-income total
    # without a manual "Resync from Incomes" click.
    stage = await _resync_payment_stage_from_incomes(stage_id, stage, user)

    project = await db.projects.find_one(
        {"project_id": stage.get("project_id")},
        {"_id": 0, "project_id": 1, "name": 1, "project_code": 1, "client_name": 1, "total_value": 1}
    )

    # Incomes linked to this stage — preferred path is the `payment_stage_id`
    # back-reference. The legacy `stage.linked_income_id` pointer is only
    # honoured when the referenced income has NO payment_stage_id of its own
    # (i.e. a pre-back-ref advance). Without that guard, a stale pointer
    # inflates the Incomes(N) count by pulling incomes that legitimately
    # belong to a different stage — exactly what bit Mr Achyuth's Stage 01
    # popup showing two ₹50,000 incomes from another stage.
    raw_incomes = await db.income.find({"payment_stage_id": stage_id}, {"_id": 0}).sort("created_at", 1).to_list(200)
    linked_iid = stage.get("linked_income_id")
    if linked_iid and not any(i.get("income_id") == linked_iid for i in raw_incomes):
        legacy = await db.income.find_one(
            {"income_id": linked_iid, "$or": [
                {"payment_stage_id": {"$exists": False}},
                {"payment_stage_id": None},
                {"payment_stage_id": ""},
                {"payment_stage_id": stage_id},
            ]},
            {"_id": 0},
        )
        if legacy:
            raw_incomes.append(legacy)
    # Dedupe by income_id (paranoia — should be unique by now).
    seen_inc = set()
    incomes = []
    for i in raw_incomes:
        iid = i.get("income_id")
        if iid in seen_inc:
            continue
        seen_inc.add(iid)
        incomes.append(i)

    # Cheques linked either directly or via any of the incomes
    income_ids = [i.get("income_id") for i in incomes if i.get("income_id")]
    cheque_query = {
        "$or": [
            {"stage_id": stage_id},
        ]
    }
    if income_ids:
        cheque_query["$or"].append({"income_id": {"$in": income_ids}})
    cheques = await db.cheques.find(cheque_query, {"_id": 0}).sort("created_at", 1).to_list(200)

    # Build timeline
    def _evt(at, kind, label, by_name=None, by_id=None, meta=None):
        return {
            "at": at,
            "kind": kind,
            "label": label,
            "by_name": by_name,
            "by_id": by_id,
            "meta": meta or {},
        }

    tl = []
    # Stage created
    if stage.get("created_at"):
        tl.append(_evt(stage.get("created_at"), "created", "Stage created",
                       by_name=stage.get("created_by_name"), by_id=stage.get("created_by"),
                       meta={"amount": stage.get("amount"), "percentage": stage.get("percentage")}))
    # Requested (Planning hits Req Payment)
    if stage.get("requested_at"):
        tl.append(_evt(stage.get("requested_at"), "requested", "Payment requested by Planning",
                       by_name=stage.get("requested_by_name"), by_id=stage.get("requested_by"),
                       meta={"expected_payment_date": stage.get("expected_payment_date")}))
    # CRE rejected
    if stage.get("cre_rejected_at"):
        tl.append(_evt(stage.get("cre_rejected_at"), "cre_rejected", "Rejected by CRE",
                       by_name=stage.get("cre_rejected_by_name"), by_id=stage.get("cre_rejected_by"),
                       meta={"reason": stage.get("cre_rejection_reason")}))
    # Accountant rejected
    if stage.get("accountant_rejected_at"):
        tl.append(_evt(stage.get("accountant_rejected_at"), "accountant_rejected", "Rejected by Accountant",
                       by_name=stage.get("accountant_rejected_by_name"), by_id=stage.get("accountant_rejected_by"),
                       meta={"reason": stage.get("accountant_rejection_reason")}))
    # CRE collected
    if stage.get("collected_at") or stage.get("payment_date"):
        tl.append(_evt(stage.get("collected_at") or stage.get("payment_date"),
                       "collected", "Payment collected by CRE",
                       by_name=stage.get("collected_by_name"), by_id=stage.get("collected_by"),
                       meta={"amount_received": stage.get("amount_received"),
                             "payment_mode": stage.get("payment_mode")}))
    # Fully paid
    if stage.get("paid_at") and stage.get("status") == "paid":
        tl.append(_evt(stage.get("paid_at"), "paid", "Fully cleared",
                       meta={"amount_received": stage.get("amount_received")}))

    # Per-income events (approval / cheque bounces)
    for inc in incomes:
        if inc.get("approved_at"):
            tl.append(_evt(inc.get("approved_at"), "income_approved",
                           f"Income approved (₹{(inc.get('amount') or 0):,.0f} via {inc.get('payment_mode') or 'cash'})",
                           by_name=inc.get("approved_by_name"), by_id=inc.get("approved_by"),
                           meta={"income_id": inc.get("income_id")}))
        if inc.get("rejected_at"):
            tl.append(_evt(inc.get("rejected_at"), "income_rejected",
                           f"Income rejected",
                           by_name=inc.get("rejected_by_name"), by_id=inc.get("rejected_by"),
                           meta={"income_id": inc.get("income_id"), "reason": inc.get("rejection_reason")}))

    # Per-cheque events
    for c in cheques:
        if c.get("created_at"):
            tl.append(_evt(c.get("created_at"), "cheque_received",
                           f"Cheque #{c.get('cheque_number') or '?'} received (₹{(c.get('amount') or 0):,.0f}, {c.get('bank_name') or ''})",
                           meta={"cheque_id": c.get("cheque_id")}))
        if c.get("opened_at"):
            tl.append(_evt(c.get("opened_at"), "cheque_opened",
                           f"Cheque #{c.get('cheque_number')} opened by CRE",
                           by_name=c.get("opened_by_name"),
                           meta={"cheque_id": c.get("cheque_id")}))
        if c.get("status") == "bounced" and c.get("bounced_at"):
            tl.append(_evt(c.get("bounced_at"), "cheque_bounced",
                           f"Cheque #{c.get('cheque_number')} bounced",
                           meta={"cheque_id": c.get("cheque_id"), "reason": c.get("bounce_reason")}))

    # Sort timeline by 'at' (None last)
    def _sortkey(e):
        v = e.get("at")
        if not v:
            return "9999"
        return str(v)
    tl.sort(key=_sortkey)

    # Cleaned advance details (if this stage is an advance / has linked advance income)
    advance = None
    if stage.get("is_advance") or stage.get("linked_income_id"):
        adv_income = None
        if stage.get("linked_income_id"):
            adv_income = await db.income.find_one({"income_id": stage["linked_income_id"]}, {"_id": 0})
        advance = {
            "is_advance": bool(stage.get("is_advance")),
            "linked_income_id": stage.get("linked_income_id"),
            "amount": (adv_income or {}).get("amount") or stage.get("amount_received") or 0,
            "payment_mode": (adv_income or {}).get("payment_mode"),
            "payment_date": (adv_income or {}).get("payment_date"),
            "collected_by_name": (adv_income or {}).get("collected_by_name"),
        }

    # Summary block
    amt = float(stage.get("amount") or 0)
    rec = float(stage.get("amount_received") or 0)
    summary = {
        "stage_name": stage.get("stage_name"),
        "stage_label": stage.get("stage_label"),
        "percentage": stage.get("percentage"),
        "amount": amt,
        "amount_received": rec,
        "balance": max(amt - rec, 0),
        "status": stage.get("status"),
        "workflow_status": stage.get("workflow_status"),
        "expected_payment_date": stage.get("expected_payment_date") or stage.get("due_date"),
        "payment_mode": stage.get("payment_mode"),
        "collected_by_name": stage.get("collected_by_name"),
        "collected_at": stage.get("collected_at") or stage.get("payment_date"),
        "paid_at": stage.get("paid_at"),
    }

    return {
        "stage": stage,
        "project": project,
        "summary": summary,
        "advance": advance,
        "incomes": incomes,
        "cheques": cheques,
        "timeline": tl,
    }


@router.post("/payment-stages/{stage_id}/resync-received")
async def resync_payment_stage_received(stage_id: str, user: User = Depends(get_current_user)):
    """Manual safety-net wrapper around `_resync_payment_stage_from_incomes`.

    Aug 7 2026 — the same recompute now also runs automatically every time
    `GET .../detail` is called (see that endpoint), so this manual button
    is no longer a required step — it's kept as an explicit on-demand
    resync for any caller that isn't going through the detail popup.
    """
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")

    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")

    updated = await _resync_payment_stage_from_incomes(stage_id, stage, user)
    return {
        "message": "Stage resynced from linked incomes",
        "stage_id": stage_id,
        "amount_received": updated.get("amount_received"),
        "status": updated.get("status"),
    }


@router.post("/payment-stages")
async def create_payment_stage(stage_input: PaymentStageCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Get project to calculate amount from percentage
    project = await db.projects.find_one({"project_id": stage_input.project_id}, {"_id": 0, "total_value": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    total_value = project.get("total_value", 0) or 0

    # Validate total percentage does not exceed 100%
    existing_stages = await db.payment_stages.find(
        {"project_id": stage_input.project_id}, {"_id": 0, "percentage": 1}
    ).to_list(200)
    existing_pct = sum(s.get("percentage", 0) for s in existing_stages)
    new_pct = stage_input.percentage or 0

    if existing_pct + new_pct > 100:
        remaining = round(100 - existing_pct, 2)
        raise HTTPException(
            status_code=400,
            detail=f"Total percentage would be {existing_pct + new_pct}%. Only {remaining}% remaining. Please reduce the percentage."
        )

    # Auto-calculate amount from percentage if not provided or recalculate
    amount = round((total_value * new_pct) / 100) if total_value > 0 and new_pct > 0 else (stage_input.amount or 0)

    stage = PaymentStage(
        project_id=stage_input.project_id,
        stage_name=stage_input.stage_name,
        percentage=new_pct,
        amount=amount,
        due_date=datetime.fromisoformat(stage_input.due_date) if stage_input.due_date else None
    )
    
    stage_dict = stage.model_dump()
    if stage_dict.get("due_date"):
        stage_dict["due_date"] = stage_dict["due_date"].isoformat()
    stage_dict["created_at"] = stage_dict["created_at"].isoformat()
    stage_dict["is_advance"] = stage_input.stage_name.lower().startswith("advance")
    
    await db.payment_stages.insert_one(stage_dict)
    await create_audit_log(user.user_id, "create", "payment_stage", stage.stage_id, {"stage_name": stage.stage_name})
    return stage


@router.patch("/payment-stages/{stage_id}")
async def update_payment_stage(stage_id: str, update_data: PaymentStageUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    
    if "due_date" in update_dict and update_dict["due_date"]:
        update_dict["due_date"] = datetime.fromisoformat(update_dict["due_date"]).isoformat()
    if "completed_date" in update_dict and update_dict["completed_date"]:
        update_dict["completed_date"] = datetime.fromisoformat(update_dict["completed_date"]).isoformat()
    
    # If only percentage was edited, recompute amount from the LOCKED Project
    # Value (= Final Estimate grand_total). Scope items are NOT used here —
    # scope changes are independent of payment-schedule math. The locked value
    # is set on FE approval via _lock_project_value_to_fe(); falls back to the
    # live scope total only if FE has never been approved yet.
    if "percentage" in update_dict and "amount" not in update_dict:
        stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0, "project_id": 1})
        if stage:
            project_id = stage["project_id"]
            project = await db.projects.find_one({"project_id": project_id}, {"_id": 0}) or {}
            total_value = float(project.get("total_value") or 0)
            if not total_value:
                # FE never approved — fall back to live scope sum so the UI still
                # shows reasonable amounts before the first FE lock.
                scope_items = await db.scope_items.find({"project_id": project_id}, {"_id": 0, "total_amount": 1}).to_list(2000)
                total_value = sum((i.get("total_amount") or 0) for i in scope_items)
            if total_value > 0:
                update_dict["amount"] = round(total_value * float(update_dict["percentage"]) / 100)
    
    await db.payment_stages.update_one({"stage_id": stage_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "payment_stage", stage_id, update_dict)
    return {"message": "Payment stage updated"}


@router.delete("/payment-stages/{stage_id}")
async def delete_payment_stage(stage_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Before deleting, rescue any incomes pointing to this stage so they
    # don't end up as dangling references (the same bug that orphaned the
    # ₹50K token advance on Mr Achyuth: a materialized advance stage was
    # deleted but the linked income's `payment_stage_id` was never cleared,
    # so it was invisible to every downstream view).
    #
    # Strategy:
    #   1. If the project still has another advance stage (is_advance=True),
    #      re-link those incomes to it (so the Sales token advance always
    #      stays in Stage 01, per design rule).
    #   2. Otherwise, NULL out the payment_stage_id so the self-heal in
    #      /full-details can pick them up as orphans later.
    stage_doc = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0, "project_id": 1})
    if stage_doc:
        proj_id = stage_doc.get("project_id")
        if proj_id:
            replacement = await db.payment_stages.find_one(
                {"project_id": proj_id, "is_advance": True, "stage_id": {"$ne": stage_id}},
                {"_id": 0, "stage_id": 1},
            )
            replacement_sid = replacement.get("stage_id") if replacement else None
            if replacement_sid:
                await db.income.update_many(
                    {"payment_stage_id": stage_id},
                    {"$set": {"payment_stage_id": replacement_sid}},
                )
                await db.payment_stages.update_one(
                    {"stage_id": replacement_sid, "linked_income_id": {"$in": [None, "", False]}},
                    {"$set": {"linked_income_id": (await db.income.find_one(
                        {"payment_stage_id": replacement_sid, "category": "advance_payment"},
                        {"_id": 0, "income_id": 1},
                        sort=[("payment_date", 1)],
                    ) or {}).get("income_id")}},
                )
            else:
                await db.income.update_many(
                    {"payment_stage_id": stage_id},
                    {"$set": {"payment_stage_id": None}},
                )

    await db.payment_stages.delete_one({"stage_id": stage_id})
    await create_audit_log(user.user_id, "delete", "payment_stage", stage_id, {})
    return {"message": "Payment stage deleted"}


class MaterializeAdvanceBody(BaseModel):
    percentage: Optional[float] = None
    amount: Optional[float] = None  # override the stated stage amount (₹). Defaults to income amount.
    stage_name: Optional[str] = None  # default "Advance (Sales)"
    expected_payment_date: Optional[str] = None  # ISO date (YYYY-MM-DD) — when balance is expected
    generate_remaining_schedule: bool = False  # If true, auto-create the remaining (100 - %) template rows
    remaining_template_id: Optional[str] = None  # If set, use this saved Payment Schedule template's rows instead of DEFAULT_PAYMENT_SCHEDULE
    remaining_template_rows_override: Optional[List[Dict[str, Any]]] = None  # If set, USE THESE rows directly (e.g. user edited the template inline before applying)


@router.post("/projects/{project_id}/materialize-advance-stage")
async def materialize_advance_stage(project_id: str, data: MaterializeAdvanceBody, user: User = Depends(get_current_user)):
    """Convert the virtual "Auto-collected (Sales)" row into a real, editable payment stage.
    
    Planning sees an auto-generated advance row whenever a project has received
    income but no explicit advance payment_stage. This endpoint materializes
    that row, optionally with a custom rate (%) and/or stated stage amount (₹).
    Received amount (cash already collected) remains tied to the linked income.
    
    If `generate_remaining_schedule=True`, also creates the remaining milestone
    rows from `DEFAULT_PAYMENT_SCHEDULE` (skipping the first row since that's
    the one we just created from the income), proportionally scaled to fill
    the remaining (100 − %).
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Advance percentage is calculated against the LOCKED Project Value
    # (= Final Estimate grand_total). Scope items are not consulted directly
    # so that Scope edits never silently change payment math. Falls back to
    # live scope sum only if FE has not been approved yet.
    project_total_for_pct = float(project.get("total_value") or 0)
    if not project_total_for_pct:
        scope_items = await db.scope_items.find({"project_id": project_id}, {"_id": 0, "total_amount": 1}).to_list(2000)
        project_total_for_pct = sum((i.get("total_amount") or 0) for i in scope_items)
    if not project_total_for_pct:
        project_total_for_pct = float(project.get("scope_total") or 0)
    total_value = project_total_for_pct
    
    # Find the earliest income entry to link. Try both collections (legacy + new).
    income = await db.income.find_one({"project_id": project_id}, sort=[("payment_date", 1), ("received_date", 1), ("created_at", 1)])
    if not income:
        income = await db.project_income.find_one({"project_id": project_id}, sort=[("received_date", 1), ("created_at", 1)])
    if not income:
        # Final fallback: sum any income and fabricate a placeholder reference
        all_income = await db.income.find({"project_id": project_id}, {"_id": 0}).to_list(500)
        if not all_income:
            all_income = await db.project_income.find({"project_id": project_id}, {"_id": 0}).to_list(500)
        if not all_income:
            raise HTTPException(status_code=400, detail="No collected income found for this project. Add an income entry first.")
        income = all_income[0]
    income_amount = float(income.get("amount") or 0)
    
    # Resolve final percentage + amount. User may pass either, both, or none.
    user_pct = data.percentage if data.percentage is not None else None
    user_amt = data.amount if data.amount is not None else None
    
    if user_pct is None and user_amt is None:
        # Defaults match the current virtual-row display (amount = received income)
        amount = income_amount
        percentage = round((amount / total_value) * 10000) / 100 if total_value > 0 else 0
    elif user_pct is not None and user_amt is None:
        # Edit % only → treat as a PLANNED advance percentage of total project value.
        # This is the contractually-agreed advance; cash received stays at income.
        percentage = float(user_pct)
        amount = round((total_value * percentage) / 100) if total_value > 0 else income_amount
    elif user_amt is not None and user_pct is None:
        amount = float(user_amt)
        percentage = round((amount / total_value) * 10000) / 100 if total_value > 0 else 0
    else:
        percentage = float(user_pct)
        amount = float(user_amt)
    
    if percentage < 0 or percentage > 100:
        raise HTTPException(status_code=400, detail="Percentage must be between 0 and 100")
    if amount < 0:
        raise HTTPException(status_code=400, detail="Amount must be non-negative")
    
    # Refuse if a TRULY-collected advance stage already exists. We only block
    # if the existing "advance" has actually received money (linked income or
    # amount_received > 0). Template-seeded rows that merely START with "Advance"
    # or are flagged is_advance:True with 0 received should NOT block — they
    # will be auto-cleared below before the new advance stage is inserted.
    existing_real_advance = await db.payment_stages.find_one(
        {
            "project_id": project_id,
            "$or": [
                {"linked_income_id": {"$exists": True, "$nin": [None, "", False]}},
                {"amount_received": {"$gt": 0}, "is_advance": True},
            ],
        },
        {"_id": 0}
    )
    if existing_real_advance:
        raise HTTPException(status_code=400, detail="An advance payment stage with collected money already exists for this project.")

    # Clean up any leftover template-seeded "advance" rows or "Stage 01 Payment"
    # placeholder rows so the new advance stage takes their place cleanly.
    await db.payment_stages.delete_many({
        "project_id": project_id,
        "amount_received": {"$in": [0, None]},
        "$or": [
            {"is_advance": True},
            {"stage_name": {"$regex": r"^stage\s*0?1\s*payment\s*$", "$options": "i"}},
            {"stage_name": {"$regex": r"^advance\b", "$options": "i"}},
        ],
    })
    
    # Validate combined percentage stays <= 100 — re-read AFTER cleanup above
    # so the deleted template-seeded rows are no longer counted.
    other_stages = await db.payment_stages.find({"project_id": project_id}, {"_id": 0, "percentage": 1}).to_list(200)
    other_pct = sum(s.get("percentage", 0) for s in other_stages)
    # If "generate_remaining_schedule" is true, we'll be wiping pending non-collected rows
    # before inserting the new template, so only count rows that have been collected
    # (i.e. amount_received > 0).
    if data.generate_remaining_schedule:
        collected_only = await db.payment_stages.find(
            {"project_id": project_id, "amount_received": {"$gt": 0}}, {"_id": 0, "percentage": 1}
        ).to_list(200)
        other_pct = sum(s.get("percentage", 0) for s in collected_only)
    if other_pct + percentage > 100.01:
        raise HTTPException(status_code=400, detail=f"Total percentage would be {round(other_pct + percentage, 2)}%. Reduce the rate so it fits within 100%.")

    # When auto-generating the remaining schedule, first wipe all pending (non-collected) rows
    # so the new template can be laid down cleanly.
    if data.generate_remaining_schedule:
        await db.payment_stages.delete_many({
            "project_id": project_id,
            "amount_received": {"$in": [0, None]},
        })
    
    stage = PaymentStage(
        project_id=project_id,
        stage_name=(data.stage_name or "Advance (Sales)").strip() or "Advance (Sales)",
        percentage=percentage,
        amount=round(amount),
    )
    stage_dict = stage.model_dump()
    stage_dict["created_at"] = stage_dict["created_at"].isoformat()
    stage_dict["is_advance"] = True
    stage_dict["linked_income_id"] = income.get("income_id") or income.get("entry_id") or income.get("_id")
    stage_dict["amount_received"] = round(income_amount)
    stage_dict["workflow_status"] = "paid" if income_amount >= amount else "partial"
    stage_dict["status"] = "received" if income_amount >= amount else "partial"
    stage_dict["actual_payment_date"] = (income.get("payment_date") or income.get("received_date") or income.get("created_at"))
    if stage_dict.get("actual_payment_date") and not isinstance(stage_dict["actual_payment_date"], str):
        stage_dict["actual_payment_date"] = stage_dict["actual_payment_date"].isoformat() if hasattr(stage_dict["actual_payment_date"], "isoformat") else str(stage_dict["actual_payment_date"])
    # Optional expected balance collection date (used for Req Payment)
    if data.expected_payment_date:
        try:
            stage_dict["expected_payment_date"] = datetime.fromisoformat(data.expected_payment_date).date().isoformat()
            stage_dict["due_date"] = stage_dict["expected_payment_date"]
        except Exception:
            pass
    stage_dict.pop("_id", None)
    
    await db.payment_stages.insert_one(stage_dict)

    # Back-reference: also stamp the advance income row with payment_stage_id so
    # the Payment Stage Details popup, Incomes(N) count, and any self-heal that
    # reads incomes by stage will all surface this advance. Without this, the
    # advance stays attached only via stage.linked_income_id (one-way) and gets
    # under-counted whenever the stage's amount_received drifts.
    inc_id = stage_dict.get("linked_income_id")
    if inc_id:
        await db.income.update_one(
            {"income_id": inc_id, "payment_stage_id": {"$in": [None, "", False]}},
            {"$set": {"payment_stage_id": stage_dict["stage_id"]}}
        )
    
    # Optionally generate remaining schedule from DEFAULT_PAYMENT_SCHEDULE or a saved template
    extra_stages = []
    if data.generate_remaining_schedule:
        remaining_pct = max(0, 100 - percentage)

        # Resolve which rows to use: user-edited override, saved template, or built-in default
        template_rows = None
        if data.remaining_template_rows_override:
            template_rows = [
                {"stage_name": r.get("stage_name", ""), "percentage": float(r.get("percentage") or 0), "remarks": r.get("notes", "") or r.get("remarks", "")}
                for r in data.remaining_template_rows_override
                if (r.get("stage_name") or "").strip()
            ]
        elif data.remaining_template_id:
            tpl_doc = await db.payment_schedule_templates.find_one(
                {"template_id": data.remaining_template_id}, {"_id": 0, "rows": 1}
            )
            if tpl_doc and tpl_doc.get("rows"):
                template_rows = [
                    {"stage_name": r.get("stage_name", ""), "percentage": r.get("percentage") or 0, "remarks": r.get("notes", "")}
                    for r in tpl_doc["rows"]
                    if (r.get("stage_name") or "").strip()
                ]
        if template_rows is None:
            # Built-in default's first row is the "Advance" header which we just materialized — skip it.
            template_rows = [{**r} for r in DEFAULT_PAYMENT_SCHEDULE[1:]]

        template_total = sum((r.get("percentage") or 0) for r in template_rows) or 1
        # Build & insert the remaining rows scaled so their sum == remaining_pct
        for idx, tpl in enumerate(template_rows, start=2):
            tpl_pct = tpl.get("percentage") or 0
            row_pct = round((tpl_pct / template_total) * remaining_pct, 2) if tpl_pct else 0
            row_amount = round((total_value * row_pct) / 100) if total_value > 0 else 0
            new_stage = PaymentStage(
                project_id=project_id,
                stage_number=idx,
                stage_label=str(tpl.get("stage_label") or idx),
                stage_name=tpl.get("stage_name", "") or f"Stage {idx}",
                percentage=row_pct,
                amount=row_amount,
                remarks=tpl.get("remarks") or "",
                workflow_status="draft",
                created_by=user.user_id,
            )
            d = new_stage.model_dump()
            d["created_at"] = d["created_at"].isoformat()
            d.pop("_id", None)
            await db.payment_stages.insert_one(d)
            extra_stages.append(d.get("stage_id"))
    
    await create_audit_log(user.user_id, "materialize_advance", "payment_stage", stage.stage_id, {
        "percentage": percentage,
        "amount": amount,
        "generated_remaining": bool(data.generate_remaining_schedule),
        "remaining_stages": len(extra_stages),
    })
    return {
        "message": "Advance stage materialized",
        "stage_id": stage.stage_id,
        "percentage": percentage,
        "amount": round(amount),
        "generated_remaining_stages": extra_stages,
    }


class PaymentRequestBody(BaseModel):
    expected_payment_date: Optional[str] = None  # ISO date (YYYY-MM-DD) when Planning expects this payment to be collected


@router.patch("/payment-stages/{stage_id}/request")
async def request_payment(stage_id: str, body: Optional[PaymentRequestBody] = None, user: User = Depends(get_current_user)):
    """Planning/PM requests payment from CRE - updates workflow_status to 'requested'.

    Optionally accepts an expected_payment_date so CRE can prioritize / filter by month."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Only Planning / PM / GM can request payments")
    
    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")
    
    project = await db.projects.find_one({"project_id": stage["project_id"]}, {"_id": 0})
    
    set_fields = {
        "workflow_status": "requested",
        "requested_by": user.user_id,
        "requested_by_name": user.name,
        "requested_at": datetime.now(timezone.utc).isoformat(),
    }
    if body and body.expected_payment_date:
        set_fields["expected_payment_date"] = body.expected_payment_date

    # Update workflow status to requested
    await db.payment_stages.update_one(
        {"stage_id": stage_id},
        {"$set": set_fields}
    )

    # Auto-create a monthly_schedule_entries row so the stage shows up
    # on the Planning Payment Schedule + new CRE Payment Schedule tab.
    if body and body.expected_payment_date:
        try:
            dt = datetime.strptime(body.expected_payment_date, "%Y-%m-%d")
            existing = await db.monthly_schedule_entries.find_one(
                {"stage_id": stage_id, "month": dt.month, "year": dt.year},
                {"_id": 0, "entry_id": 1},
            )
            if not existing:
                # Remove any old entry for the same stage in another month so it only appears once
                await db.monthly_schedule_entries.delete_many({"stage_id": stage_id})
                await db.monthly_schedule_entries.insert_one({
                    "entry_id": f"mse_{uuid.uuid4().hex[:12]}",
                    "month": dt.month,
                    "year": dt.year,
                    "project_id": stage["project_id"],
                    "stage_id": stage_id,
                    "expected_payment_date": body.expected_payment_date,
                    "added_by": user.user_id,
                    "added_at": datetime.now(timezone.utc).isoformat(),
                })
        except (ValueError, TypeError):
            # Bad date format — silently skip schedule entry; main request still succeeds
            pass
    
    # Notify all CRE users about the payment request
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1}).to_list(10)
    balance = stage.get("amount", 0) - stage.get("amount_received", 0)
    for cre in cre_users:
        await create_notification(
            cre["user_id"],
            f"Payment Request: ₹{balance:,.0f} for {project.get('name', 'Project')} - {stage.get('stage_name', 'Stage')}"
        )
    
    await create_audit_log(user.user_id, "request_payment", "payment_stage", stage_id, {"amount": balance})
    
    return {"message": "Payment request sent to CRO", "stage_id": stage_id}


# ==================== PAYMENT SCHEDULE MANAGEMENT ====================

@router.post("/projects/{project_id}/payment-schedule/generate")
async def generate_payment_schedule(project_id: str, user: User = Depends(get_current_user)):
    """Planning team generates payment schedule from template based on project value (minus advance)"""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can create payment schedule")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Check if schedule already exists
    existing = await db.payment_stages.count_documents({"project_id": project_id})
    if existing > 0:
        raise HTTPException(status_code=400, detail="Payment schedule already exists. Delete existing stages first.")
    
    # Calculate total project value from scopes + additional costs
    scope_total = project.get("scope_total", 0) or project.get("total_value", 0) or 0
    additional_cost = project.get("additional_cost", 0) or 0
    project_value = scope_total + additional_cost
    
    # Get advance payment (already received)
    advance_amount = project.get("advance_amount", 0) or 0
    
    # Balance to be scheduled = Project Value - Advance Payment
    balance_to_schedule = project_value - advance_amount
    
    if balance_to_schedule <= 0:
        raise HTTPException(status_code=400, detail="No balance to schedule. Project value is less than or equal to advance payment.")
    
    stages_created = []
    
    for idx, template in enumerate(DEFAULT_PAYMENT_SCHEDULE):
        # Calculate amount from balance (not total project value)
        amount = (balance_to_schedule * template["percentage"]) / 100 if template["percentage"] > 0 else 0
        
        stage = PaymentStage(
            project_id=project_id,
            stage_number=idx + 1,
            stage_label=template["stage_label"],
            stage_name=template["stage_name"],
            percentage=template["percentage"],
            amount=amount,
            remarks=template["remarks"],
            workflow_status="pending_collection",
            created_by=user.user_id
        )
        
        stage_dict = stage.model_dump()
        stage_dict["created_at"] = stage_dict["created_at"].isoformat()
        await db.payment_stages.insert_one(stage_dict)
        # Exclude _id from response
        stage_dict.pop("_id", None)
        stages_created.append(stage_dict)
    
    await create_audit_log(user.user_id, "generate_schedule", "payment_schedule", project_id, {
        "stages": len(stages_created),
        "project_value": project_value,
        "advance_amount": advance_amount,
        "balance_scheduled": balance_to_schedule
    })
    
    # Notify CRE about new payment schedule
    if project.get("created_by"):
        await create_notification(project["created_by"], f"Payment schedule created for {project.get('name')}. Advance: ₹{advance_amount:,}, Balance: ₹{balance_to_schedule:,}. Start collecting payments.")
    
    return {"message": f"Payment schedule generated with {len(stages_created)} stages", "stages": stages_created}


@router.post("/projects/{project_id}/payment-schedule/submit")
async def submit_payment_schedule(project_id: str, user: User = Depends(get_current_user)):
    """Submit all draft payment stages for collection - makes them visible to CRO"""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Only Planning/PM can submit payment schedule")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Find all draft payment stages for this project
    draft_stages = await db.payment_stages.find(
        {"project_id": project_id, "workflow_status": "draft"},
        {"_id": 0}
    ).to_list(100)
    
    if not draft_stages:
        raise HTTPException(status_code=400, detail="No draft payment stages to submit")
    
    # Update all draft stages to 'requested' status (pending collection)
    result = await db.payment_stages.update_many(
        {"project_id": project_id, "workflow_status": "draft"},
        {"$set": {"workflow_status": "requested"}}
    )
    
    await create_audit_log(user.user_id, "submit_schedule", "payment_schedule", project_id, {"count": result.modified_count})
    
    # Notify CRE users about new payment requests
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1, "name": 1}).to_list(50)
    for cre in cre_users:
        await create_notification(
            cre["user_id"], 
            f"Payment schedule submitted for {project.get('name')}. {result.modified_count} stages ready for collection."
        )
    
    return {"message": f"Payment schedule submitted. {result.modified_count} stages sent for collection.", "count": result.modified_count}


@router.post("/payment-stages/{stage_id}/collect")
async def collect_stage_payment(stage_id: str, collection: PaymentCollectionInput, user: User = Depends(get_current_user)):
    """CRE collects payment for a stage"""
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only CRE can collect payments")
    check_cheque_details(collection.payment_entries or [{
        "amount": collection.amount_received, "payment_mode": collection.payment_mode,
        "cheque_details": collection.cheque_details,
    }])
    
    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")
    
    # Additional Work payment stages require client + CRE approval before collection
    if stage.get("is_addition"):
        if not stage.get("client_approved"):
            raise HTTPException(status_code=400, detail="Client has not approved this Additional Work yet")
        if not stage.get("cre_approved"):
            raise HTTPException(status_code=400, detail="CRE has not approved this Additional Work yet")
    
    project = await db.projects.find_one({"project_id": stage["project_id"]}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found for this payment stage")
    
    # Calculate new received amount
    current_received = stage.get("amount_received", 0)
    new_received = current_received + collection.amount_received
    stage_amount = stage.get("amount", 0)
    
    # Determine new status
    if new_received >= stage_amount:
        new_status = "paid"
    elif new_received > 0:
        new_status = "partial"
    else:
        new_status = "pending"
    
    payment_date = collection.payment_date or datetime.now(timezone.utc).isoformat()
    if isinstance(payment_date, str) and "T" not in payment_date:
        payment_date = datetime.fromisoformat(payment_date).isoformat()
    
    update_data = {
        "amount_received": new_received,
        "status": new_status,
        "workflow_status": "collected",
        "payment_entries": collection.payment_entries or [{"amount": collection.amount_received, "payment_mode": collection.payment_mode or "cash", "reference": collection.payment_reference or ""}],
        "payment_mode": collection.payment_mode or (collection.payment_entries[0]["payment_mode"] if collection.payment_entries else "cash"),
        "payment_reference": collection.payment_reference,
        "payment_date": payment_date,
        "collected_by": user.user_id,
        "collected_by_name": user.name,
        "remarks": collection.remarks or stage.get("remarks"),
        # NEW: stamp real collection timestamp so the monthly Payment Schedule
        # can attribute this row to the correct calendar month even when
        # `paid_at` was never set by an earlier path.
        "collected_at": payment_date,
    }
    # Only stamp `paid_at` (= fully-cleared timestamp) when the stage becomes
    # fully collected — partial collections should keep paid_at empty so the
    # balance portion can still carry forward correctly.
    if new_status == "paid":
        update_data["paid_at"] = payment_date
    
    await db.payment_stages.update_one({"stage_id": stage_id}, {"$set": update_data})
    
    # Process payment entries (multi-mode) or legacy single mode
    entries = collection.payment_entries or []
    if not entries and collection.payment_mode:
        entries = [{"amount": collection.amount_received, "payment_mode": collection.payment_mode, "reference": collection.payment_reference or "", "cheque_details": collection.cheque_details}]
    
    for entry in entries:
        entry_mode = entry.get("payment_mode", "cash")
        entry_amount = float(entry.get("amount", 0))
        entry_ref = entry.get("reference", "")
        entry_cheques = entry.get("cheque_details")
        
        if entry_amount > 0:
            # Create income record for each payment entry
            income_record = {
                "income_id": f"inc_{uuid.uuid4().hex[:12]}",
                "project_id": stage["project_id"],
                "project_name": project.get("name") if project else "",
                "category": "payment_collection",
                "sub_category": f"{stage.get('stage_name', 'Payment Stage')} - {entry_mode.replace('_', ' ').title()}",
                "amount": entry_amount,
                "payment_mode": entry_mode,
                "payment_reference": entry_ref,
                "payment_date": payment_date,
                "stage": stage.get("stage_label", stage.get("stage_name", "")),
                "description": f"Payment collection ({entry_mode.replace('_', ' ')}): {stage.get('stage_label', '')} - {stage.get('stage_name', '')}",
                "collected_by": user.user_id,
                "collected_by_name": user.name,
                "status": "pending_approval",
                "source": "approval",
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            await db.income.insert_one(income_record)
            income_id = income_record["income_id"]
            # Persist the stage link on the income so accountant-reject can
            # roll the stage back + notify Planning + CRE.
            await db.income.update_one(
                {"income_id": income_id},
                {"$set": {
                    "payment_stage_id": stage_id,
                    "planning_user_id": stage.get("requested_by"),
                    "planning_user_name": stage.get("requested_by_name"),
                }}
            )
            
            # Save cheque records if payment mode is cheque
            if entry_mode == "cheque" and entry_cheques:
                for chq in entry_cheques:
                    if chq.get("cheque_number"):
                        cheque_record = {
                            "cheque_id": f"chq_{uuid.uuid4().hex[:8]}",
                            "project_id": stage["project_id"],
                            "income_id": income_id,
                            "cheque_number": chq.get("cheque_number", ""),
                            "bank_name": chq.get("bank_name", ""),
                            "amount": float(chq.get("amount", 0)),
                            "cheque_date": chq.get("cheque_date", payment_date),
                            "cheque_type": "incoming",
                            "category": "payment_collection",
                            "stage_id": stage_id,
                            "status": "received",
                            "collected_by": user.user_id,
                            # Aug 11 2026 — Cheque Usage Details showed blank
                            # "Party"/"Recorded By" for every cheque collected
                            # through this endpoint; unlike the lead/RE-
                            # conversion cheque paths, this one never stored
                            # them at all.
                            "party_name": (project or {}).get("client_name") or (project or {}).get("name"),
                            "recorded_by_name": user.name,
                            "created_at": datetime.now(timezone.utc).isoformat()
                        }
                        await db.cheques.insert_one(cheque_record)
    
    # Notify Planning team
    planning_users = await db.users.find(holding("planning"), {"_id": 0, "user_id": 1}).to_list(10)
    for pu in planning_users:
        await create_notification(
            pu["user_id"], 
            f"Payment collected: ₹{collection.amount_received:,.0f} for {project.get('name', 'Project')} - {stage.get('stage_name', 'Stage')}"
        )
    
    await create_audit_log(user.user_id, "collect_payment", "payment_stage", stage_id, {
        "amount": collection.amount_received,
        "mode": collection.payment_mode
    })
    
    return {
        "message": f"Payment of ₹{collection.amount_received:,.0f} collected successfully",
        "new_status": new_status,
        "total_received": new_received,
        "balance": stage_amount - new_received
    }


# ===================================================================
# Smart Bulk Payment Collection — FIFO across requested stages
# ===================================================================
class BulkCollectAllocation(BaseModel):
    stage_id: str
    amount: float


class BulkCollectInput(BaseModel):
    amount: float
    payment_mode: str = "cash"
    payment_reference: Optional[str] = None
    payment_date: Optional[str] = None
    remarks: Optional[str] = None
    cheque_details: Optional[List[Dict[str, Any]]] = None  # shared across all stages
    allocations: Optional[List[BulkCollectAllocation]] = None  # optional manual override


@router.post("/projects/{project_id}/collect-payment-bulk")
async def collect_payment_bulk(
    project_id: str,
    body: BulkCollectInput,
    user: User = Depends(get_current_user),
):
    """CRE collects a single client payment and auto-distributes it across the
    project's pending payment stages in Planning's requested order (FIFO).

    Example: Project A has Stage 01 pending ₹45,000 and Stage 02 pending ₹5,60,000.
    Client pays ₹5,00,000. The server:
      - Stage 01 → ₹45,000 (fully collected)
      - Stage 02 → ₹4,55,000 (partially collected, balance ₹1,05,000)
    Excess over the total outstanding spills into the next available stage
    (or stays in the wallet for the next collection).
    """
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only CRE can collect payments")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    incoming_amount = float(body.amount or 0)
    if incoming_amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be greater than zero")
    check_cheque_details([{"amount": incoming_amount, "payment_mode": body.payment_mode, "cheque_details": body.cheque_details}])

    # FIFO order: stages first requested by Planning are paid first.
    # Sort key — `requested_at` ascending, fall back to stage_number/sort_order/created_at.
    # Fetch EVERY pending stage on the project; balance filter below is the
    # only gate. Restricting by workflow_status='requested' / is_addition=True
    # caused the picker to surface stages that the backend then rejected as
    # "not in pending list" (e.g. carry-forward rows with workflow_status set
    # to something else like "approved" on legacy data).
    stages = await db.payment_stages.find(
        {"project_id": project_id},
        {"_id": 0},
    ).sort([("requested_at", 1), ("sort_order", 1), ("stage_number", 1), ("created_at", 1)]).to_list(500)

    # Heal addition rows whose `amount` is 0/None on the stage — true total
    # lives in additional_costs. Without this, the balance filter below drops
    # every addition and bulk-collect errors with "stage not in pending list".
    addition_ids = [s.get("linked_addition_id") for s in stages
                    if s.get("is_addition") and s.get("linked_addition_id")]
    if addition_ids:
        ac_docs = await db.additional_costs.find(
            {"cost_id": {"$in": addition_ids}},
            {"_id": 0, "cost_id": 1, "qty": 1, "price": 1, "estimated_amount": 1, "actual_amount": 1, "income_received": 1},
        ).to_list(2000)
        cost_map = {c["cost_id"]: c for c in ac_docs}
        for s in stages:
            if not s.get("is_addition"):
                continue
            cost = cost_map.get(s.get("linked_addition_id"))
            if not cost:
                continue
            true_total = (((cost.get("qty") or 0) * (cost.get("price") or 0))
                          or cost.get("estimated_amount") or cost.get("actual_amount") or 0)
            true_recv = cost.get("income_received", 0) or 0
            if true_total:
                s["amount"] = true_total
                if not (s.get("amount_received") or 0) and true_recv:
                    s["amount_received"] = true_recv

    # Strip vendor / labour / RAB auto-rows — those aren't client income, but
    # the broadened query above could otherwise let them through.
    def _is_vendor_or_labour_row(s):
        cat = (s.get("category") or "").lower()
        kind = (s.get("kind") or "").lower()
        if cat in ("labour", "vendor", "material", "expense"):
            return True
        if kind in ("labour_rab", "vendor_payment", "material_expense"):
            return True
        if s.get("rab_request_id") or s.get("rab_number") or s.get("contractor_id") or s.get("vendor_id"):
            return True
        sname = (s.get("stage_name") or "").lower()
        if sname.startswith("rab-") or sname.startswith("rab "):
            return True
        return False
    stages = [s for s in stages if not _is_vendor_or_labour_row(s)]

    # Exclude already-fully-collected stages
    stages = [s for s in stages if (s.get("amount", 0) - s.get("amount_received", 0)) > 0.5]
    if not stages:
        raise HTTPException(status_code=400, detail="No pending payment requests for this project")

    # Build the allocation plan
    allocations: List[Dict[str, Any]] = []
    if body.allocations:
        # Manual mode — use exactly what CRE submitted
        stage_map = {s["stage_id"]: s for s in stages}
        for alloc in body.allocations:
            if alloc.amount <= 0:
                continue
            st = stage_map.get(alloc.stage_id)
            if not st:
                raise HTTPException(status_code=400, detail=f"Stage {alloc.stage_id} not in pending list")
            allocations.append({"stage": st, "amount": float(alloc.amount)})
        # If the manual total < incoming amount, append the excess to the last stage
        manual_total = sum(a["amount"] for a in allocations)
        excess = incoming_amount - manual_total
        if excess > 0.5 and allocations:
            allocations[-1]["amount"] += excess
    else:
        # FIFO auto-allocation
        remaining = incoming_amount
        for st in stages:
            if remaining <= 0.5:
                break
            stage_balance = (st.get("amount", 0) - st.get("amount_received", 0))
            take = min(remaining, stage_balance)
            if take > 0:
                allocations.append({"stage": st, "amount": float(take)})
                remaining -= take
        # Excess after all stages fully collected → spill into the LAST stage
        # so the project ledger captures the full client payment.
        if remaining > 0.5 and allocations:
            allocations[-1]["amount"] += remaining

    payment_date = body.payment_date or datetime.now(timezone.utc).isoformat()
    if isinstance(payment_date, str) and "T" not in payment_date:
        payment_date = datetime.fromisoformat(payment_date).isoformat()
    payment_ref = body.payment_reference or ""
    shared_collection_id = f"col_{uuid.uuid4().hex[:10]}"
    result_lines: List[Dict[str, Any]] = []

    for alloc in allocations:
        st = alloc["stage"]
        alloc_amt = alloc["amount"]
        stage_id = st["stage_id"]
        current_received = st.get("amount_received", 0)
        new_received = current_received + alloc_amt
        stage_amount = st.get("amount", 0)
        if new_received >= stage_amount - 0.5:
            new_status = "paid"
        elif new_received > 0:
            new_status = "partial"
        else:
            new_status = "pending"

        stage_update = {
            "amount_received": new_received,
            "status": new_status,
            "workflow_status": "collected",
            "payment_mode": body.payment_mode,
            "payment_reference": payment_ref,
            "payment_date": payment_date,
            "collected_by": user.user_id,
            "collected_by_name": user.name,
            "remarks": body.remarks or st.get("remarks"),
            "bulk_collection_id": shared_collection_id,
            # Stamp real collection timestamp so monthly Payment Schedule
            # attributes this collection to the correct calendar month.
            "collected_at": payment_date,
        }
        if new_status == "paid":
            stage_update["paid_at"] = payment_date
        await db.payment_stages.update_one({"stage_id": stage_id}, {"$set": stage_update})

        # Income record for each stage
        income_record = {
            "income_id": f"inc_{uuid.uuid4().hex[:12]}",
            "project_id": project_id,
            "project_name": project.get("name") or "",
            "category": "payment_collection",
            "sub_category": f"{st.get('stage_name', 'Payment Stage')} - {body.payment_mode.replace('_', ' ').title()}",
            "amount": alloc_amt,
            "payment_mode": body.payment_mode,
            "payment_reference": payment_ref,
            "payment_date": payment_date,
            "stage": st.get("stage_label", st.get("stage_name", "")),
            "description": f"Payment collection: {st.get('stage_name', '')}",
            "collected_by": user.user_id,
            "collected_by_name": user.name,
            "status": "pending_approval",
            "source": "approval",
            "payment_stage_id": stage_id,
            "planning_user_id": st.get("requested_by"),
            "planning_user_name": st.get("requested_by_name"),
            "bulk_collection_id": shared_collection_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.income.insert_one(income_record)

        result_lines.append({
            "stage_id": stage_id,
            "stage_name": st.get("stage_name"),
            "collected": alloc_amt,
            "new_total": new_received,
            "stage_amount": stage_amount,
            "balance": max(0, stage_amount - new_received),
            "new_status": new_status,
        })

    # One shared cheque record covering ALL allocations (req #5)
    if body.payment_mode == "cheque" and body.cheque_details:
        for chq in body.cheque_details:
            if chq.get("cheque_number"):
                await db.cheques.insert_one({
                    "cheque_id": f"chq_{uuid.uuid4().hex[:8]}",
                    "project_id": project_id,
                    "cheque_number": chq.get("cheque_number", ""),
                    "bank_name": chq.get("bank_name", ""),
                    "amount": float(chq.get("amount", incoming_amount)),
                    "cheque_date": chq.get("cheque_date", payment_date),
                    "cheque_type": "incoming",
                    "category": "payment_collection",
                    "covers_stage_ids": [r["stage_id"] for r in result_lines],
                    "bulk_collection_id": shared_collection_id,
                    "status": "received",
                    "collected_by": user.user_id,
                    # Aug 11 2026 — same gap as the single-stage collect
                    # endpoint above: party_name/recorded_by_name were never
                    # stored, leaving Cheque Usage Details permanently blank.
                    "party_name": (project or {}).get("client_name") or (project or {}).get("name"),
                    "recorded_by_name": user.name,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                })

    # Notify Planning team
    planning_users = await db.users.find(
        holding(["planning", "planning_person"]), {"_id": 0, "user_id": 1}
    ).to_list(20)
    summary_line = ", ".join([f"{r['stage_name']} ₹{r['collected']:,.0f}" for r in result_lines])
    for pu in planning_users:
        try:
            await create_notification(
                pu["user_id"],
                f"Bulk payment collected for {project.get('name')}: ₹{incoming_amount:,.0f} → {summary_line}",
            )
        except Exception:
            pass

    await create_audit_log(user.user_id, "collect_payment_bulk", "project", project_id, {
        "amount": incoming_amount,
        "allocations": [{"stage_id": r["stage_id"], "amount": r["collected"]} for r in result_lines],
    })

    return {
        "message": f"₹{incoming_amount:,.0f} collected and distributed across {len(result_lines)} stage(s)",
        "bulk_collection_id": shared_collection_id,
        "allocations": result_lines,
    }


@router.get("/projects/{project_id}/outstanding-stages")
async def get_outstanding_stages(
    project_id: str,
    month: Optional[int] = None,
    year: Optional[int] = None,
    user: User = Depends(get_current_user),
):
    """Pending payment stages in Planning's FIFO order.

    Used by the CRE Bulk Collect popup to preview what the next client payment
    will be auto-allocated to.

    Optional month/year params scope the list to a specific calendar month tab:
    * stages planned for that month  (whether overdue or current)
    * PLUS uncollected past-due stages carried forward into the CURRENT month
      (matching the carry-forward rule used by /planning/monthly-schedule).
    Collected stages are excluded (zero balance filter).
    Vendor / labour / RAB rows are excluded (they're not client income).
    """
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1, "client_name": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    stages = await db.payment_stages.find(
        {"project_id": project_id},
        {"_id": 0},
    ).sort([("requested_at", 1), ("sort_order", 1), ("stage_number", 1), ("created_at", 1)]).to_list(500)

    # Strip vendor / labour / RAB auto-rows — these aren't client income.
    def _is_vendor_or_labour_row(s):
        cat = (s.get("category") or "").lower()
        kind = (s.get("kind") or "").lower()
        if cat in ("labour", "vendor", "material", "expense"):
            return True
        if kind in ("labour_rab", "vendor_payment", "material_expense"):
            return True
        if s.get("rab_request_id") or s.get("rab_number") or s.get("contractor_id") or s.get("vendor_id"):
            return True
        sname = (s.get("stage_name") or "").lower()
        if sname.startswith("rab-") or sname.startswith("rab "):
            return True
        return False
    stages = [s for s in stages if not _is_vendor_or_labour_row(s)]

    # Heal addition rows whose `amount` is 0/None on the stage (true total
    # lives in additional_costs: qty × price, income_received tracks partials).
    # Without this, the picker drops every addition because balance == 0.
    addition_ids = [s.get("linked_addition_id") for s in stages
                    if s.get("is_addition") and s.get("linked_addition_id")]
    cost_map: Dict[str, Dict[str, Any]] = {}
    if addition_ids:
        ac_docs = await db.additional_costs.find(
            {"cost_id": {"$in": addition_ids}},
            {"_id": 0, "cost_id": 1, "qty": 1, "price": 1, "estimated_amount": 1, "actual_amount": 1, "income_received": 1},
        ).to_list(2000)
        cost_map = {c["cost_id"]: c for c in ac_docs}
    for s in stages:
        if not s.get("is_addition"):
            continue
        cost = cost_map.get(s.get("linked_addition_id"))
        if not cost:
            continue
        true_total = (((cost.get("qty") or 0) * (cost.get("price") or 0))
                      or cost.get("estimated_amount") or cost.get("actual_amount") or 0)
        true_recv = cost.get("income_received", 0) or 0
        if true_total:
            s["amount"] = true_total
            if not (s.get("amount_received") or 0) and true_recv:
                s["amount_received"] = true_recv

    # Month scoping helpers (only when month/year provided).
    today = datetime.now(timezone.utc)
    today_m, today_y = today.month, today.year

    def _planned_month_year(s):
        # Only trust explicit payment-side dates. We deliberately exclude
        # `created_at` / generic project metadata — those make legacy stages
        # without an `expected_payment_date` masquerade as "past-due" and get
        # carried forward into the current month tab.
        d = None
        for k in ("expected_payment_date", "due_date", "requested_at"):
            v = s.get(k)
            if not v:
                continue
            try:
                if isinstance(v, str):
                    d = datetime.fromisoformat(v.replace("Z", "+00:00"))
                else:
                    d = v
                break
            except Exception:
                continue
        if not d:
            return (None, None)
        return (d.month, d.year)

    out: List[Dict[str, Any]] = []
    for s in stages:
        bal = (s.get("amount", 0) or 0) - (s.get("amount_received", 0) or 0)
        if bal <= 0.5:
            continue

        is_carryover = False
        carry_from_m, carry_from_y = None, None
        is_addition = bool(s.get("is_addition"))
        # All rows (regular stages AND additions) are scoped to the viewing
        # month tab when month/year is provided. Carry-forward rule: past-due
        # uncollected rows surface in the CURRENT calendar month only.
        if month and year:
            pm, py = _planned_month_year(s)
            if pm is None:
                # No planned date → not eligible for any specific month tab.
                # (Previously we fell back to current month; that surfaced
                # legacy stages with missing expected_payment_date in every
                # Jun tab Collect popup, which is not what users want.)
                continue
            planned_in_past = (py, pm) < (today_y, today_m)
            viewing_current = (month, year) == (today_m, today_y)
            if planned_in_past:
                # Uncollected past-due rows carry forward into CURRENT month only.
                if not viewing_current:
                    continue
                is_carryover = True
                carry_from_m, carry_from_y = pm, py
            else:
                # Planned in current/future → must match the viewing month.
                if (pm, py) != (month, year):
                    continue

        out.append({
            "stage_id": s.get("stage_id"),
            "stage_name": s.get("stage_name"),
            "stage_number": s.get("stage_number"),
            "amount": s.get("amount", 0),
            "amount_received": s.get("amount_received", 0),
            "balance": bal,
            "requested_at": s.get("requested_at"),
            "expected_payment_date": s.get("expected_payment_date"),
            "is_addition": is_addition,
            "is_carryover": is_carryover,
            "carry_from_month": carry_from_m,
            "carry_from_year": carry_from_y,
        })
    total = sum(x["balance"] for x in out)
    return {
        "project_id": project_id,
        "project_name": project.get("name"),
        "client_name": project.get("client_name"),
        "stages": out,
        "total_outstanding": total,
    }


class CRERejectStageInput(BaseModel):
    reason: str


@router.post("/payment-stages/{stage_id}/cre-reject")
async def cre_reject_payment_request(stage_id: str, data: CRERejectStageInput, user: User = Depends(get_current_user)):
    """CRE rejects a Planning Payment-request before collecting.

    Use case: Planning marks a payment stage as 'requested' so it appears in
    the CRE Collect Payment queue. The CRE opens the popup, sees the request
    is wrong (amount mismatch, wrong stage, client not ready, etc.) and
    rejects it with a reason instead of collecting.

    Effect:
      * stage.workflow_status -> 'cre_rejected'
      * stage gets cre_rejection_reason + rejected_by_name + rejected_at
      * The original Planning requester gets a notification with the reason.
      * Planning Payment Schedule tab will show the stage with a red banner
        so Planning can correct (e.g. update amount) and re-submit.
    """
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only CRE can reject Planning payment requests")
    if not (data.reason or "").strip():
        raise HTTPException(status_code=400, detail="Rejection reason is required")

    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")
    if stage.get("workflow_status") != "requested":
        raise HTTPException(status_code=400, detail=f"Cannot CRE-reject from workflow_status '{stage.get('workflow_status')}'")

    now = datetime.now(timezone.utc)
    history = stage.get("workflow_history", [])
    history.append({
        "action": "cre_rejected",
        "by": user.user_id,
        "by_name": user.name,
        "reason": data.reason.strip(),
        "from_status": stage.get("workflow_status"),
        "at": now.isoformat(),
    })

    await db.payment_stages.update_one(
        {"stage_id": stage_id},
        {"$set": {
            "workflow_status": "cre_rejected",
            "cre_rejection_reason": data.reason.strip(),
            "cre_rejected_by": user.user_id,
            "cre_rejected_by_name": user.name,
            "cre_rejected_at": now.isoformat(),
            "workflow_history": history,
            "updated_at": now.isoformat(),
        }}
    )

    # Notify the Planning user who originally requested this stage so the
    # red banner + correct flow shows up on /planning-board → Payment Schedule.
    project = await db.projects.find_one({"project_id": stage.get("project_id")}, {"_id": 0, "name": 1})
    project_name = project.get("name") if project else "Project"
    stage_name = stage.get("stage_name") or stage.get("stage_label") or "stage"
    if stage.get("requested_by"):
        try:
            await create_notification(
                stage["requested_by"],
                f"CRE rejected the payment request for {project_name} - {stage_name}. Reason: {data.reason.strip()}. Please correct and resubmit from the Planning Payment Schedule tab."
            )
        except Exception:
            pass
    # Also notify all Planning users so the team sees the rejection on the
    # collective board (the original requester might be on leave).
    planning_users = await db.users.find({**holding([UserRole.PLANNING, UserRole.PLANNING_PERSON]), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(20)
    for pu in planning_users:
        if pu["user_id"] == stage.get("requested_by"):
            continue
        try:
            await create_notification(
                pu["user_id"],
                f"CRE rejected a payment request for {project_name} - {stage_name}. Reason: {data.reason.strip()}."
            )
        except Exception:
            pass

    await create_audit_log(user.user_id, "cre_reject", "payment_stage", stage_id, {"reason": data.reason.strip()})
    return {
        "message": "Payment request rejected and sent back to Planning",
        "workflow_status": "cre_rejected",
    }


class PlanningResubmitStageInput(BaseModel):
    amount: Optional[float] = None
    expected_payment_date: Optional[str] = None
    remarks: Optional[str] = None


@router.post("/payment-stages/{stage_id}/planning-resubmit")
async def planning_resubmit_payment_request(stage_id: str, data: PlanningResubmitStageInput, user: User = Depends(get_current_user)):
    """Planning edits + resubmits a CRE-rejected payment stage.

    Status flow: cre_rejected -> requested. Editable fields = amount,
    expected_payment_date, remarks. CRE rejection markers are cleared so
    the red banner disappears on the next refresh.
    """
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning / PM can resubmit a rejected payment request")
    stage = await db.payment_stages.find_one({"stage_id": stage_id}, {"_id": 0})
    if not stage:
        raise HTTPException(status_code=404, detail="Payment stage not found")
    if stage.get("workflow_status") != "cre_rejected":
        raise HTTPException(status_code=400, detail=f"Cannot resubmit from workflow_status '{stage.get('workflow_status')}'")

    now = datetime.now(timezone.utc)
    updates: Dict[str, Any] = {"workflow_status": "requested", "updated_at": now.isoformat()}
    if data.amount is not None:
        updates["amount"] = float(data.amount)
    if data.expected_payment_date:
        updates["expected_payment_date"] = data.expected_payment_date
    if data.remarks is not None:
        updates["remarks"] = data.remarks
    updates["resubmitted_by"] = user.user_id
    updates["resubmitted_by_name"] = user.name
    updates["resubmitted_at"] = now.isoformat()
    history = stage.get("workflow_history", [])
    history.append({
        "action": "planning_resubmitted",
        "by": user.user_id,
        "by_name": user.name,
        "from_status": "cre_rejected",
        "at": now.isoformat(),
    })
    updates["workflow_history"] = history

    await db.payment_stages.update_one(
        {"stage_id": stage_id},
        {"$set": updates,
         "$unset": {"cre_rejection_reason": "", "cre_rejected_by": "", "cre_rejected_by_name": "", "cre_rejected_at": ""}},
    )

    # Notify CRE users that the corrected request is back in their queue.
    cre_users = await db.users.find({**holding(UserRole.CRE), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(20)
    project = await db.projects.find_one({"project_id": stage.get("project_id")}, {"_id": 0, "name": 1})
    project_name = project.get("name") if project else "Project"
    stage_name = stage.get("stage_name") or stage.get("stage_label") or "stage"
    for u in cre_users:
        try:
            await create_notification(
                u["user_id"],
                f"Planning resubmitted the payment request for {project_name} - {stage_name}. Please collect."
            )
        except Exception:
            pass

    return {"message": "Resubmitted to CRE for collection", "workflow_status": "requested"}


@router.get("/projects/{project_id}/payment-summary")
async def get_payment_summary(project_id: str, user: User = Depends(get_current_user)):
    """Get complete payment summary for a project - all payments from advance to final"""
    # IDOR Fix: Only financial/management roles can access payment summaries
    financial_roles = [
        UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT,
        UserRole.PROJECT_MANAGER, UserRole.CRE, UserRole.PLANNING
    ]
    if user.role not in financial_roles:
        raise HTTPException(status_code=403, detail="Access denied to financial data")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # Get payment stages
    payment_stages = await db.payment_stages.find(
        {"project_id": project_id}, {"_id": 0}
    ).sort("stage_number", 1).to_list(100)
    
    # Get all income records for this project
    income_records = await db.income.find(
        {"project_id": project_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    # APPROVED-only income for ALL totals shown anywhere financial (cashbook +
    # cashflow + project header). Rejected / under_correction / pending entries
    # must NEVER inflate the project's Total Income card or the Receivable
    # calculation. The income_records list still returns every row so the UI
    # can show the rejection/correction banner on the per-row view.
    EXCLUDED_INCOME_STATUSES = ["rejected", "accountant_rejected", "under_correction", "pending_approval", "cheque_bounced"]
    approved_income_total = sum(
        float(i.get("amount", 0) or 0)
        for i in income_records
        if (i.get("status") or "approved") not in EXCLUDED_INCOME_STATUSES
    )

    # Advance payment details (from project)
    advance_amount = project.get("advance_amount", 0) or 0
    advance_payment = {
        "amount": advance_amount,
        "date": project.get("advance_date"),
        "mode": project.get("advance_payment_mode"),
        "status": "received" if advance_amount > 0 else "pending"
    }

    # Remove the earlier total_scheduled (it was computed before self-heal).
    # `total_scheduled` is now set after the self-heal loop above.
    stages_received = sum(s.get("amount_received", 0) for s in payment_stages)

    # SINGLE SOURCE OF TRUTH for Total Income shown on the project header:
    # sum of APPROVED income rows. We deliberately do NOT add advance_amount or
    # payment_stages.amount_received separately because both are mirrored into
    # db.income at collection-time (CRE convert-deal + accountant verify both
    # insert an income row), and if the Accountant rejects/deletes the income,
    # the income row's status (or absence) is the only authoritative signal.
    # If db.income has zero approved rows we fall back to the legacy
    # advance + stages sum so existing projects don't show ₹0.
    if approved_income_total > 0:
        total_received = approved_income_total
    else:
        total_received = advance_amount + stages_received
    
    # ── PROJECT VALUE — SINGLE SOURCE OF TRUTH ──────────────────────────────
    # Per user definition:
    #   Project Value      = Final Estimate scope total ONLY (no add/deduct)
    #   Grand Project Value = Project Value + Additions − Deductions
    # Payment-stage % math always anchors to Project Value (scope-only).
    # The "Grand" figure is purely for UI summary cards.
    live_scope_items = await db.scope_items.find({"project_id": project_id}, {"_id": 0, "total_amount": 1}).to_list(2000)
    scope_total = sum((item.get("total_amount") or 0) for item in live_scope_items)
    additional_costs_list = await db.additional_costs.find(
        {"project_id": project_id, "client_approval_status": "client_approved"},
        {"_id": 0, "estimated_amount": 1, "actual_amount": 1},
    ).to_list(500)
    additions_total = sum((c.get("estimated_amount") or c.get("actual_amount") or 0) for c in additional_costs_list)
    deductions_list = await db.deductions.find(
        {"project_id": project_id, "client_approval_status": "client_approved"},
        {"_id": 0, "amount": 1},
    ).to_list(500)
    deductions_total = sum(d.get("amount", 0) for d in deductions_list)

    # AUTO-HEAL: sync additional_costs.income_received from APPROVED income
    # entries (not raw stage.amount_received). The stage's amount_received
    # bumps as soon as CRE marks the collection — even while the income is
    # still awaiting Accountant approval. The Additional Work section UI
    # must only count money that has been **accountant-approved** so the
    # planner doesn't see premature "Received" figures. Feb 2026.
    try:
        addition_stages = await db.payment_stages.find(
            {"project_id": project_id, "is_addition": True},
            {"_id": 0, "stage_id": 1, "stage_name": 1, "stage_label": 1,
             "linked_addition_id": 1, "linked_addition_ids": 1,
             "is_section_addition": 1, "amount_received": 1, "amount": 1},
        ).to_list(500)

        # ── Bulk-fetch APPROVED income totals per stage label ────────────
        stage_labels = list({(s.get("stage_label") or s.get("stage_name") or "") for s in addition_stages})
        approved_by_label = {}
        if stage_labels:
            inc_agg = await db.income.aggregate([
                {"$match": {
                    "project_id": project_id,
                    "category": "payment_collection",
                    "status": "approved",
                    "stage": {"$in": stage_labels},
                }},
                {"$group": {"_id": "$stage", "total": {"$sum": "$amount"}}},
            ]).to_list(1000)
            for item in inc_agg:
                approved_by_label[item["_id"]] = float(item["total"] or 0)

        def _approved_for_stage(stage):
            label = stage.get("stage_label") or stage.get("stage_name") or ""
            return float(approved_by_label.get(label, 0))

        # Single-row addition stages — preserve legacy behavior but use APPROVED total
        single_cost_ids = [s.get("linked_addition_id") for s in addition_stages if s.get("linked_addition_id") and not s.get("is_section_addition")]
        if single_cost_ids:
            existing_costs = await db.additional_costs.find(
                {"cost_id": {"$in": single_cost_ids}}, {"_id": 0, "cost_id": 1, "income_received": 1, "cre_approved": 1}
            ).to_list(500)
            cost_state = {c["cost_id"]: c for c in existing_costs}
            for st in addition_stages:
                if st.get("is_section_addition"):
                    continue
                cid = st.get("linked_addition_id")
                if not cid or cid not in cost_state:
                    continue
                approved_total = _approved_for_stage(st)
                cs = cost_state[cid]
                current_received = cs.get("income_received", 0) or 0
                set_doc = {}
                if abs(approved_total - current_received) > 0.5:
                    set_doc["income_received"] = approved_total
                # cre_approved flips true only when accountant-approved >= row amount.
                stage_amount = float(st.get("amount", 0) or 0)
                if stage_amount and approved_total >= stage_amount - 0.5:
                    set_doc["cre_approved"] = True
                elif cs.get("cre_approved") and approved_total < stage_amount - 0.5:
                    set_doc["cre_approved"] = False
                if set_doc:
                    await db.additional_costs.update_one({"cost_id": cid}, {"$set": set_doc})

        # Section-level addition stages — pro-rata APPROVED total across linked rows
        for st in addition_stages:
            if not st.get("is_section_addition"):
                continue
            cids = st.get("linked_addition_ids") or []
            if not cids:
                continue
            rows = await db.additional_costs.find(
                {"cost_id": {"$in": cids}},
                {"_id": 0, "cost_id": 1, "estimated_amount": 1, "actual_amount": 1, "qty": 1, "price": 1, "income_received": 1, "cre_approved": 1},
            ).to_list(len(cids))
            totals = {}
            grand = 0.0
            for r in rows:
                amt = float(r.get("estimated_amount") or r.get("actual_amount") or ((r.get("qty") or 0) * (r.get("price") or 0)) or 0)
                totals[r["cost_id"]] = amt
                grand += amt
            if grand <= 0:
                continue
            approved_total = _approved_for_stage(st)
            for r in rows:
                cid = r["cost_id"]
                row_total = totals.get(cid, 0)
                share = (row_total / grand) * approved_total if grand else 0
                set_doc = {}
                current_received = r.get("income_received", 0) or 0
                if abs(share - current_received) > 0.5:
                    set_doc["income_received"] = share
                if row_total and share >= row_total - 0.5:
                    set_doc["cre_approved"] = True
                elif r.get("cre_approved") and share < row_total - 0.5:
                    set_doc["cre_approved"] = False
                if set_doc:
                    await db.additional_costs.update_one({"cost_id": cid}, {"$set": set_doc})
    except Exception:
        # Auto-heal is best-effort; never fail full-details rendering.
        pass

    # Locked Project Value (= FE scope_total at last CRE approval) is just a
    # cached copy. Live FE scope_total is the AUTHORITATIVE source — the user
    # rule is "Final Estimate value IS the Project Value". If the FE has been
    # deleted (scope_total = 0) we must reset the locked cache too, so every
    # downstream view (Project Value Calculation card, Payment Schedule %,
    # Grand Total, Receivable, etc.) zeroes out instead of pulling the stale
    # locked figure.
    locked_value = float(project.get("total_value") or 0)
    if scope_total > 0 and abs(scope_total - locked_value) > 0.5:
        await db.projects.update_one(
            {"project_id": project_id},
            {"$set": {"total_value": scope_total, "fe_locked_value": scope_total}}
        )
        locked_value = scope_total
        project["total_value"] = scope_total
    elif scope_total == 0 and locked_value > 0:
        # FE deleted — reset the locked cache so the project genuinely reads ₹0.
        await db.projects.update_one(
            {"project_id": project_id},
            {"$set": {"total_value": 0, "fe_locked_value": 0}}
        )
        locked_value = 0
        project["total_value"] = 0
    # Single source of truth: live scope_total (Final Estimate). No fallback
    # to locked_value — if FE is deleted the project value is 0, period.
    project_value = scope_total
    grand_project_value = max(0, project_value + additions_total - deductions_total)
    # Keep `total_project_value` symbol for legacy local use; equals project_value
    total_project_value = project_value
    additional_cost = additions_total  # back-compat alias

    # Project-wide expenses (used by the redesigned strip) — APPROVED only.
    # Exclude rejected / under_correction so the strip stops counting amounts
    # the Accountant has pulled back.
    EXCLUDED_EXPENSE_STATUSES = ["rejected", "accountant_rejected", "accounts_rejected", "under_correction", "cheque_bounced"]
    project_expenses_list = await db.recorded_expenses.find(
        {"project_id": project_id, "status": {"$nin": EXCLUDED_EXPENSE_STATUSES}},
        {"_id": 0, "amount": 1}
    ).to_list(2000)
    total_expense = sum(e.get("amount", 0) for e in project_expenses_list)
    
    # ── SELF-HEALING PAYMENT STAGE AMOUNTS ──────────────────────────────────
    # If a stage stores a percentage, ensure amount = locked × pct / 100 every
    # time we serve the payment summary. This eliminates the long-standing
    # drift where amounts ÷ project_value didn't equal the stored percentage.
    # Stages without a stored percentage are derived (amount ÷ project_value).
    # Already-collected stages are never reduced below amount_received.
    if total_project_value > 0:
        for stage in payment_stages:
            # Skip auto-heal for Additional Work stages — they are anchored to
            # their linked additional_cost.estimated_amount, not to the project
            # value × percentage formula.  Without this skip, stage.amount keeps
            # getting reset to amount_received on every full-details fetch.
            if stage.get("is_addition") or stage.get("linked_addition_id"):
                continue
            pct = stage.get("percentage")
            try:
                pct_f = float(pct) if pct not in (None, "") else None
            except Exception:
                pct_f = None
            already = stage.get("amount_received") or 0
            if pct_f is not None:
                new_amount = round((total_project_value * pct_f) / 100)
                if new_amount < already:
                    new_amount = already
                if abs((stage.get("amount") or 0) - new_amount) > 0.5:
                    stage["amount"] = new_amount
                    await db.payment_stages.update_one(
                        {"stage_id": stage["stage_id"]},
                        {"$set": {"amount": new_amount}}
                    )
            else:
                # No stored percentage — derive one from current amount so the
                # UI can always show "X% of Project Value" consistently.
                stage["percentage"] = round(((stage.get("amount") or 0) / total_project_value) * 100, 2)

    # Recompute totals after self-heal
    total_scheduled = sum(s.get("amount", 0) for s in payment_stages)
    # Total % across all stages — UI uses this to surface "must equal 100%"
    total_percentage = sum(float(s.get("percentage") or 0) for s in payment_stages)
    # Balance = Total Project Value - Total Received
    total_balance = total_project_value - total_received
    
    # Count stages by status
    stages_paid = len([s for s in payment_stages if s.get("status") == "paid"])
    stages_partial = len([s for s in payment_stages if s.get("status") == "partial"])
    stages_pending = len([s for s in payment_stages if s.get("status") == "pending"])
    
    return {
        "project_id": project_id,
        "project_name": project.get("name"),
        "project_value": total_project_value,        # = Scope total only (FE-anchored)
        "grand_project_value": grand_project_value,  # = Project Value + Additions − Deductions
        "scope_total": scope_total,
        "additions_total": additions_total,
        "deductions_total": deductions_total,
        "total_expense": total_expense,
        "additional_cost": additional_cost,
        "advance_payment": advance_payment,
        "payment_stages": payment_stages,
        "income_records": income_records,
        "summary": {
            "total_scheduled": total_scheduled,
            "total_percentage": total_percentage,
            "total_received": total_received,
            "advance_received": advance_amount,
            "stages_received": stages_received,
            "total_balance": total_balance,
            "collection_percentage": (total_received / total_project_value * 100) if total_project_value > 0 else 0,
            "stages_total": len(payment_stages),
            "stages_paid": stages_paid,
            "stages_partial": stages_partial,
            "stages_pending": stages_pending
        }
    }


@router.get("/payment-schedule/due-payments")
async def get_due_payments(user: User = Depends(get_current_user)):
    """Get all payment stages that are due or overdue - for CRE dashboard"""
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Access denied")
    
    today = datetime.now(timezone.utc).isoformat()
    
    # Find pending/partial payments with due dates
    pipeline = [
        {
            "$match": {
                "status": {"$in": ["pending", "partial"]},
                "workflow_status": {"$ne": "draft"}
            }
        },
        {
            "$lookup": {
                "from": "projects",
                "localField": "project_id",
                "foreignField": "project_id",
                "as": "project"
            }
        },
        {"$unwind": {"path": "$project", "preserveNullAndEmptyArrays": True}},
        {
            "$project": {
                "_id": 0,
                "stage_id": 1,
                "project_id": 1,
                "project_name": "$project.name",
                "client_name": "$project.client_name",
                "stage_label": 1,
                "stage_name": 1,
                "amount": 1,
                "amount_received": 1,
                "balance": {"$subtract": ["$amount", "$amount_received"]},
                "status": 1,
                "due_date": 1
            }
        },
        {"$sort": {"due_date": 1}}
    ]
    
    due_payments = await db.payment_stages.aggregate(pipeline).to_list(100)
    return due_payments


# Additional Cost CRUD
@router.get("/projects/{project_id}/additional-costs")
async def get_additional_costs(project_id: str, user: User = Depends(get_current_user)):
    costs = await db.additional_costs.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for cost in costs:
        if isinstance(cost.get("created_at"), str):
            cost["created_at"] = datetime.fromisoformat(cost["created_at"])
    return costs


@router.post("/additional-costs")
async def create_additional_cost(cost_input: AdditionalCostCreate, request: Request, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    # Feb 12 2026 — removed FE lock check; additions live independently of FE.
    # See PATCH endpoint below for full reasoning.
    
    cost = AdditionalCostItem(
        project_id=cost_input.project_id,
        description=cost_input.description,
        estimated_amount=cost_input.estimated_amount,
        name=cost_input.name,
        qty=cost_input.qty,
        unit=cost_input.unit,
        price=cost_input.price,
        remarks=cost_input.remarks,
        section_id=cost_input.section_id,
    )
    
    cost_dict = cost.model_dump()
    cost_dict["created_at"] = cost_dict["created_at"].isoformat()
    
    await db.additional_costs.insert_one(cost_dict)
    await create_audit_log(user.user_id, "create", "additional_cost", cost.cost_id, {"description": cost.description})
    return cost


@router.patch("/additional-costs/{cost_id}")
async def update_additional_cost(cost_id: str, update_data: AdditionalCostUpdate, request: Request, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    existing = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Additional cost not found")

    # Feb 12 2026 — addition rows have their OWN approval lifecycle that is
    # **independent** of the project's Final Estimate (FE) lock. Previously
    # we routed every PATCH through `_assert_fe_editable_for_planning_person`
    # which locked editing the moment the project's FE was client-approved,
    # making it impossible for the planner to fix typos on a new addition
    # while it sits in Planning Head review. Use addition-level gates only.
    addition_status = (existing.get("client_approval_status") or "").lower()
    if addition_status == "client_approved" and user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=423, detail="Client has approved this addition. Only Super Admin can edit now.")
    if addition_status == "pending_client" and user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        # Pending Client means we've already sent it for sign-off. Only Planning
        # can withdraw + edit; everyone else (Accountant/PM) must wait.
        raise HTTPException(status_code=423, detail="Addition is with the client for approval. Planning must recall it first.")

    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}

    await db.additional_costs.update_one({"cost_id": cost_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "additional_cost", cost_id, update_dict)

    # Propagate any amount/price/qty change to the linked payment_stage (if a
    # "Req Payment" was previously raised) so Payment Schedule reflects reality.
    if existing and any(k in update_dict for k in ("estimated_amount", "actual_amount", "qty", "price")):
        merged = {**existing, **update_dict}
        new_amount = merged.get("estimated_amount") or merged.get("actual_amount") or ((merged.get("qty") or 0) * (merged.get("price") or 0)) or 0
        if new_amount:
            await db.payment_stages.update_one(
                {"linked_addition_id": cost_id},
                {"$set": {"amount": new_amount}},
            )
    return {"message": "Additional cost updated"}


@router.delete("/additional-costs/{cost_id}")
async def delete_additional_cost(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if cost:
        already_approved = cost.get("client_approval_status") == "client_approved" or cost.get("client_approved") is True
        if already_approved and user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Client already approved. Only Super Admin can delete.")
    await db.additional_costs.delete_one({"cost_id": cost_id})
    # Clean up any linked payment_stage / monthly_schedule_entries so a deleted
    # cost cannot leave behind a ghost row that resurfaces on the CRE Payment
    # Schedule (or its Smart Collect popup). For section_addition stages we
    # only drop the cost from the bundle — the stage itself is removed only
    # when no linked costs remain AND no money has been received.
    await _cleanup_stages_after_cost_delete([cost_id])
    await create_audit_log(user.user_id, "delete", "additional_cost", cost_id, {})
    return {"message": "Additional cost deleted"}


async def _cleanup_stages_after_cost_delete(cost_ids: list):
    """Strip deleted cost_ids from linked payment_stages and drop ghost stages.

    For each affected stage:
      - Pull the cost_ids out of `linked_addition_ids` / `linked_addition_id`.
      - If no linked costs remain AND `amount_received` is 0, delete the stage
        + its monthly_schedule_entries (true ghost).
      - Otherwise re-price the stage so the Amount column reflects the sum of
        remaining linked costs (qty × price or estimated_amount).
    """
    if not cost_ids:
        return
    stages = await db.payment_stages.find(
        {"$or": [
            {"linked_addition_ids": {"$in": cost_ids}},
            {"linked_addition_id": {"$in": cost_ids}},
        ]},
        {"_id": 0},
    ).to_list(500)
    for stage in stages:
        sid = stage["stage_id"]
        remaining_ids = [c for c in (stage.get("linked_addition_ids") or []) if c not in cost_ids]
        single = stage.get("linked_addition_id")
        if single in cost_ids:
            single = None
        rec = float(stage.get("amount_received") or 0)
        if not remaining_ids and not single and rec <= 0.01:
            # No money received and no surviving costs → safe to drop.
            await db.payment_stages.delete_one({"stage_id": sid})
            await db.monthly_schedule_entries.delete_many({"stage_id": sid})
            continue
        # Re-price from surviving costs.
        new_amount = stage.get("amount") or 0
        if remaining_ids:
            surviving = await db.additional_costs.find(
                {"cost_id": {"$in": remaining_ids}},
                {"_id": 0, "estimated_amount": 1, "actual_amount": 1, "qty": 1, "price": 1},
            ).to_list(500)
            new_amount = sum(
                ((c.get("qty") or 0) * (c.get("price") or 0))
                or c.get("estimated_amount")
                or c.get("actual_amount")
                or 0
                for c in surviving
            )
        await db.payment_stages.update_one(
            {"stage_id": sid},
            {"$set": {
                "linked_addition_ids": remaining_ids,
                "linked_addition_id": single,
                "amount": new_amount,
            }},
        )


@router.post("/projects/{project_id}/additional-costs/bulk-delete")
async def bulk_delete_additional_costs(project_id: str, body: dict, user: User = Depends(get_current_user)):
    """Delete all additional cost rows for a project.

    Body MUST include `confirm: "delete"` (case-insensitive) — guards against
    accidental mass-deletion.  Rows already CLIENT-APPROVED are skipped unless
    the caller is Super Admin (mirrors single-row delete rules)."""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    if (body or {}).get("confirm", "").strip().lower() != "delete":
        raise HTTPException(status_code=400, detail='Type "delete" to confirm bulk removal')

    if user.role == UserRole.SUPER_ADMIN:
        deletable = {"project_id": project_id}
    else:
        deletable = {
            "project_id": project_id,
            "$and": [
                {"$or": [
                    {"client_approval_status": {"$ne": "client_approved"}},
                    {"client_approval_status": {"$exists": False}},
                ]},
                {"$or": [
                    {"client_approved": {"$ne": True}},
                    {"client_approved": {"$exists": False}},
                ]},
            ],
        }

    blocked_count = await db.additional_costs.count_documents({
        "project_id": project_id,
        "$or": [
            {"client_approval_status": "client_approved"},
            {"client_approved": True},
        ],
    }) if user.role != UserRole.SUPER_ADMIN else 0

    # Capture cost_ids about to be deleted so we can clean up linked stages too.
    deleting_ids = [
        d["cost_id"] for d in await db.additional_costs.find(deletable, {"_id": 0, "cost_id": 1}).to_list(5000)
    ]
    result = await db.additional_costs.delete_many(deletable)
    await _cleanup_stages_after_cost_delete(deleting_ids)
    await create_audit_log(user.user_id, "bulk_delete", "additional_cost", project_id, {
        "deleted_count": result.deleted_count,
        "blocked_client_approved": blocked_count,
    })
    msg = f"Deleted {result.deleted_count} additional cost row(s)"
    if blocked_count:
        msg += f". {blocked_count} client-approved row(s) were left intact."
    return {"message": msg, "deleted_count": result.deleted_count, "blocked_client_approved": blocked_count}


# ── CLIENT APPROVAL FOR ADDITIONS ───────────────────────────────────────────
# Workflow: Planning adds addition → "Send to Client" → CRE notified, row goes
# read-only with `client_approval_status=pending_client`. Client opens portal,
# approves (status → `client_approved`) or rejects (with reason). Only after
# `client_approved` can Planning hit Req Payment.

async def _notify_cre_for_project(project_id: str, message: str):
    """Best-effort: ping every active CRE about a client-approval event."""
    cre_users = await db.users.find(
        {**holding("cre"), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}
    ).to_list(100)
    for u in cre_users:
        try:
            await create_notification(u["user_id"], message)
        except Exception:
            pass


@router.post("/additional-costs/{cost_id}/send-to-client")
async def send_addition_to_client(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Addition not found")
    now = datetime.now(timezone.utc).isoformat()
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "client_approval_status": "pending_client",
            "client_approval_sent_at": now,
            "client_approval_sent_by": user.user_id,
            "client_rejection_reason": None,
            "client_review_requested": False,
            "client_review_note": None,
        }},
    )
    project = await db.projects.find_one({"project_id": cost["project_id"]}, {"_id": 0, "name": 1, "client_name": 1}) or {}
    amount = cost.get("estimated_amount", 0)
    await _notify_cre_for_project(
        cost["project_id"],
        f"Planning sent 1 addition worth ₹{int(amount):,} to {project.get('client_name','client')} for approval ({project.get('name','project')})",
    )
    await create_audit_log(user.user_id, "send_to_client", "additional_cost", cost_id, {"amount": amount})
    return {"message": "Sent to client for approval", "cost_id": cost_id}


# Recall / Undo: pull a pending or rejected addition back so Planning can edit
# or delete it. Only allowed while the row is still in client_approval_status
# 'pending_client' or 'client_rejected' — once the client has approved we keep
# the audit trail intact and require Super Admin override (handled in delete).
@router.post("/additional-costs/{cost_id}/recall-from-client")
async def recall_addition_from_client(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Addition not found")
    status = cost.get("client_approval_status")
    if status == "client_approved":
        raise HTTPException(status_code=400, detail="Already approved by client. Ask Super Admin to delete instead.")
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "client_approval_status": None,
            "client_approval_sent_at": None,
            "client_approval_sent_by": None,
            "client_rejection_reason": None,
            "client_review_requested": False,
            "client_review_note": None,
        }},
    )
    await create_audit_log(user.user_id, "recall_from_client", "additional_cost", cost_id, {})
    return {"message": "Recalled from client", "cost_id": cost_id}


@router.post("/projects/{project_id}/addition-sections/{section_id}/send-to-client")
async def send_section_to_client(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    section = await db.addition_sections.find_one({"section_id": section_id, "project_id": project_id}, {"_id": 0})
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    rows = await db.additional_costs.find({"project_id": project_id, "section_id": section_id}, {"_id": 0}).to_list(500)
    if not rows:
        raise HTTPException(status_code=400, detail="Section has no additions to send.")
    now = datetime.now(timezone.utc).isoformat()
    total_amount = sum((r.get("estimated_amount") or 0) for r in rows)
    await db.addition_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$set": {
            "client_approval_status": "pending_client",
            "client_approval_sent_at": now,
            "client_approval_sent_by": user.user_id,
            "client_rejection_reason": None,
            "updated_at": now,
        }},
    )
    # Flag every child row so per-row "Req Payment" stays gated consistently.
    await db.additional_costs.update_many(
        {"project_id": project_id, "section_id": section_id},
        {"$set": {"client_approval_status": "pending_client", "client_approval_sent_at": now}},
    )
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1, "client_name": 1}) or {}
    await _notify_cre_for_project(
        project_id,
        f"Planning sent {len(rows)} additions worth ₹{int(total_amount):,} to {project.get('client_name','client')} for approval ({project.get('name','project')})",
    )
    await create_audit_log(user.user_id, "send_to_client", "addition_section", section_id, {"total_amount": total_amount, "rows": len(rows)})
    return {"message": "Section sent to client", "section_id": section_id, "count": len(rows), "total_amount": total_amount}


class ClientDecisionInput(BaseModel):
    decision: str  # "approve" | "reject"
    reason: Optional[str] = None  # required if reject


def _decision_payload(decision: str, reason: Optional[str], user: User):
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'reject'")
    if decision == "reject" and not (reason or "").strip():
        raise HTTPException(status_code=400, detail="Rejection reason is required")
    now = datetime.now(timezone.utc).isoformat()
    return {
        "client_approval_status": "client_approved" if decision == "approve" else "client_rejected",
        "client_decided_at": now,
        "client_decided_by": user.user_id,
        "client_rejection_reason": reason if decision == "reject" else None,
        # Final decision clears any prior review request so Planning's row state
        # transitions cleanly from "Review Requested" → Approved / Rejected.
        "client_review_requested": False,
        "client_review_note": None,
    }


@router.post("/additional-costs/{cost_id}/client-decision")
async def client_decide_addition(cost_id: str, body: ClientDecisionInput, user: User = Depends(get_current_user)):
    """Called by the Client Portal. Client must be the project's client_user."""
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Addition not found")
    project = await db.projects.find_one({"project_id": cost["project_id"]}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if user.role != UserRole.SUPER_ADMIN and project.get("client_user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Only the project's client can approve")
    if user.role != UserRole.SUPER_ADMIN and cost.get("client_approval_status") != "pending_client":
        raise HTTPException(status_code=400, detail="This is not waiting for your approval")
    payload = _decision_payload(body.decision, body.reason, user)
    await db.additional_costs.update_one({"cost_id": cost_id}, {"$set": payload})
    await _notify_cre_for_project(
        cost["project_id"],
        f"Client {body.decision}d an addition worth ₹{int(cost.get('estimated_amount') or 0):,} on {project.get('name','project')}" + (f": {body.reason}" if body.decision == 'reject' else ''),
    )
    await create_audit_log(user.user_id, f"client_{body.decision}", "additional_cost", cost_id, {"reason": body.reason})
    return {"message": f"Addition {body.decision}d"}


@router.post("/projects/{project_id}/addition-sections/{section_id}/client-decision")
async def client_decide_section(project_id: str, section_id: str, body: ClientDecisionInput, user: User = Depends(get_current_user)):
    section = await db.addition_sections.find_one({"section_id": section_id, "project_id": project_id}, {"_id": 0})
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if user.role != UserRole.SUPER_ADMIN and project.get("client_user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Only the project's client can approve")
    if user.role != UserRole.SUPER_ADMIN and section.get("client_approval_status") != "pending_client":
        raise HTTPException(status_code=400, detail="This is not waiting for your approval")
    payload = _decision_payload(body.decision, body.reason, user)
    now = payload["client_decided_at"]
    await db.addition_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$set": {**payload, "updated_at": now}},
    )
    # Propagate the decision to every row inside.
    await db.additional_costs.update_many(
        {"project_id": project_id, "section_id": section_id},
        {"$set": payload},
    )
    await _notify_cre_for_project(
        project_id,
        f"Client {body.decision}d {section.get('title','section')} ({project.get('name','project')})" + (f": {body.reason}" if body.decision == 'reject' else ''),
    )
    await create_audit_log(user.user_id, f"client_{body.decision}_section", "addition_section", section_id, {"reason": body.reason})
    return {"message": f"Section {body.decision}d"}


# ── ADDITION SECTIONS ───────────────────────────────────────────────────────
# Sections are folders that group additional_costs rows under a Planning-
# managed title with optional file attachments. The frontend renders one
# table per section plus an "Ungrouped" fallback for legacy / NULL section_id
# rows. Deleting a section moves its children back to ungrouped (safe, no
# data loss). Permissions mirror the existing Add Additions flow.
SECTION_EDIT_ROLES = [
    UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON,
    UserRole.CRE, UserRole.PROJECT_MANAGER,
]


class AdditionSectionInput(BaseModel):
    title: str


@router.get("/projects/{project_id}/addition-sections")
async def list_addition_sections(project_id: str, user: User = Depends(get_current_user)):
    sections = await db.addition_sections.find(
        {"project_id": project_id},
        {"_id": 0},
    ).sort("created_at", 1).to_list(200)
    return sections


@router.post("/projects/{project_id}/addition-sections")
async def create_addition_section(
    project_id: str,
    body: AdditionSectionInput,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    section_id = f"asec_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "section_id": section_id,
        "project_id": project_id,
        "title": title,
        "attachments": [],
        "created_at": now,
        "created_by": user.user_id,
        "updated_at": now,
    }
    await db.addition_sections.insert_one(doc)
    doc.pop("_id", None)
    await create_audit_log(user.user_id, "create", "addition_section", section_id, {"title": title})
    return doc


@router.patch("/projects/{project_id}/addition-sections/{section_id}")
async def update_addition_section(
    project_id: str,
    section_id: str,
    body: AdditionSectionInput,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    res = await db.addition_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$set": {"title": title, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Section not found")
    return {"message": "Section updated", "section_id": section_id, "title": title}


@router.delete("/projects/{project_id}/addition-sections/{section_id}")
async def delete_addition_section(
    project_id: str,
    section_id: str,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    section = await db.addition_sections.find_one(
        {"section_id": section_id, "project_id": project_id}, {"_id": 0}
    )
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    # Move children back to "ungrouped" (clear their section_id) — no data loss.
    await db.additional_costs.update_many(
        {"project_id": project_id, "section_id": section_id},
        {"$set": {"section_id": None}},
    )
    await db.addition_sections.delete_one({"section_id": section_id, "project_id": project_id})
    await create_audit_log(user.user_id, "delete", "addition_section", section_id, {
        "title": section.get("title"),
    })
    return {"message": "Section deleted; child additions moved to Ungrouped"}


@router.post("/projects/{project_id}/addition-sections/{section_id}/attachments")
async def upload_section_attachment(
    project_id: str,
    section_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    section = await db.addition_sections.find_one(
        {"section_id": section_id, "project_id": project_id}, {"_id": 0}
    )
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    BLOCKED_EXT = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'msi', 'dll'}
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else "bin"
    if ext in BLOCKED_EXT:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' is not allowed.")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum 50MB.")
    from core.storage import put_object, APP_NAME, MIME_TYPES
    content_type = file.content_type or MIME_TYPES.get(ext, "application/octet-stream")
    file_id = str(uuid.uuid4())
    storage_path = f"{APP_NAME}/addition_section/{user.user_id}/{file_id}.{ext}"
    storage_size = len(contents)
    try:
        result = put_object(storage_path, contents, content_type)
        storage_path = result.get("path", storage_path)
        storage_size = result.get("size", storage_size)
    except Exception as e:
        # Fallback: production VPS deploys don't have EMERGENT_LLM_KEY configured,
        # so external Object Storage init fails. GridFS is always available, so
        # we transparently save the blob there and point storage_path at it. The
        # download endpoint already understands the gridfs:// scheme.
        logger.warning(f"Object storage upload failed ({e}); falling back to GridFS for {file_id}")
        try:
            gf_id = await fs.upload_from_stream(file.filename, contents, metadata={"contentType": content_type, "uploaded_by": user.user_id, "scope": "addition_section"})
            storage_path = f"gridfs://{str(gf_id)}"
        except Exception as ge:
            logger.error(f"GridFS fallback failed for section attachment: {ge}")
            raise HTTPException(status_code=500, detail="File upload failed")
    file_record = {
        "file_id": file_id,
        "storage_path": storage_path,
        "original_filename": file.filename,
        "content_type": content_type,
        "size": storage_size,
        "category": "addition_section",
        "project_id": project_id,
        "uploaded_by": user.user_id,
        "uploaded_by_name": user.name,
        "description": f"Attachment for addition section {section_id}",
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.files.insert_one(file_record)
    att = {
        "file_id": file_id,
        "filename": file.filename,
        "content_type": content_type,
        "size": file_record["size"],
        "uploaded_by": user.user_id,
        "uploaded_at": file_record["created_at"],
    }
    await db.addition_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$push": {"attachments": att}, "$set": {"updated_at": att["uploaded_at"]}},
    )
    await create_audit_log(user.user_id, "upload", "addition_section_attachment", section_id, {"filename": file.filename})
    return att


@router.delete("/projects/{project_id}/addition-sections/{section_id}/attachments/{file_id}")
async def delete_section_attachment(
    project_id: str,
    section_id: str,
    file_id: str,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    res = await db.addition_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$pull": {"attachments": {"file_id": file_id}}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Section not found")
    # Soft-delete the underlying file record so the blob can be reaped later.
    try:
        await db.files.update_one(
            {"file_id": file_id},
            {"$set": {"is_deleted": True, "deleted_by": user.user_id, "deleted_at": datetime.now(timezone.utc).isoformat()}},
        )
    except Exception:
        pass
    return {"message": "Attachment removed"}


# ── Project-level (ungrouped) Additional Work attachments ─────────────────
# Mirrors the per-section attachment endpoints but stores file refs on the
# project doc itself (`additional_attachments` array). Used for old/ungrouped
# Additional Work rows that don't belong to any section.
@router.post("/projects/{project_id}/additional-attachments")
async def upload_project_additional_attachment(
    project_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    proj = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "project_id": 1})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    BLOCKED_EXT = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'msi', 'dll'}
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else "bin"
    if ext in BLOCKED_EXT:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' is not allowed.")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum 50MB.")
    from core.storage import put_object, APP_NAME, MIME_TYPES
    content_type = file.content_type or MIME_TYPES.get(ext, "application/octet-stream")
    file_id = str(uuid.uuid4())
    storage_path = f"{APP_NAME}/additional_ungrouped/{user.user_id}/{file_id}.{ext}"
    storage_size = len(contents)
    try:
        result = put_object(storage_path, contents, content_type)
        storage_path = result.get("path", storage_path)
        storage_size = result.get("size", storage_size)
    except Exception as e:
        # GridFS fallback — see upload_section_attachment for rationale.
        logger.warning(f"Object storage upload failed ({e}); falling back to GridFS for {file_id}")
        try:
            gf_id = await fs.upload_from_stream(file.filename, contents, metadata={"contentType": content_type, "uploaded_by": user.user_id, "scope": "additional_ungrouped"})
            storage_path = f"gridfs://{str(gf_id)}"
        except Exception as ge:
            logger.error(f"GridFS fallback failed for project additional attachment: {ge}")
            raise HTTPException(status_code=500, detail="File upload failed")
    file_record = {
        "file_id": file_id,
        "storage_path": storage_path,
        "original_filename": file.filename,
        "content_type": content_type,
        "size": storage_size,
        "category": "additional_ungrouped",
        "project_id": project_id,
        "uploaded_by": user.user_id,
        "uploaded_by_name": user.name,
        "description": "Ungrouped Additional Work attachment",
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.files.insert_one(file_record)
    att = {
        "file_id": file_id,
        "filename": file.filename,
        "content_type": content_type,
        "size": file_record["size"],
        "uploaded_by": user.user_id,
        "uploaded_at": file_record["created_at"],
    }
    await db.projects.update_one(
        {"project_id": project_id},
        {"$push": {"additional_attachments": att}},
    )
    await create_audit_log(user.user_id, "upload", "project_additional_attachment", project_id, {"filename": file.filename})
    return att


@router.delete("/projects/{project_id}/additional-attachments/{file_id}")
async def delete_project_additional_attachment(
    project_id: str,
    file_id: str,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    res = await db.projects.update_one(
        {"project_id": project_id},
        {"$pull": {"additional_attachments": {"file_id": file_id}}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        await db.files.update_one(
            {"file_id": file_id},
            {"$set": {"is_deleted": True, "deleted_by": user.user_id, "deleted_at": datetime.now(timezone.utc).isoformat()}},
        )
    except Exception:
        pass
    return {"message": "Attachment removed"}


# Batch: Send all ungrouped (no section_id) approved additions to client at once.
@router.post("/projects/{project_id}/additional-costs/send-ungrouped-to-client")
async def send_ungrouped_additions_to_client(project_id: str, user: User = Depends(get_current_user)):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    rows = await db.additional_costs.find(
        {
            "project_id": project_id,
            "$or": [{"section_id": None}, {"section_id": {"$exists": False}}],
        },
        {"_id": 0, "cost_id": 1, "client_approval_status": 1, "estimated_amount": 1},
    ).to_list(500)
    pending = [r for r in rows if r.get("client_approval_status") not in ("pending_client", "client_approved")]
    if not pending:
        return {"message": "No eligible rows to send", "count": 0}
    cost_ids = [r["cost_id"] for r in pending]
    await db.additional_costs.update_many(
        {"cost_id": {"$in": cost_ids}},
        {"$set": {"client_approval_status": "pending_client", "client_rejection_reason": None}},
    )
    total = sum(float(r.get("estimated_amount") or 0) for r in pending)
    await _notify_cre_for_project(project_id, f"{len(pending)} ungrouped additional work item(s) sent to client for approval (₹{total:,.0f})")
    await create_audit_log(user.user_id, "send_ungrouped_to_client", "additional_costs", project_id, {"count": len(pending), "amount": total})
    return {"message": f"Sent {len(pending)} item(s) to client", "count": len(pending)}


@router.patch("/additional-costs/{cost_id}/request-payment")
async def request_additional_payment(cost_id: str, request: Request, user: User = Depends(get_current_user)):
    """Request payment for additional work - notifies CRE and creates a payment_stages row
    so the request shows up in the project's Payment Schedule (filterable by month)."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning/PM can request payments")
    
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")

    # Gate Req Payment behind client approval. If the addition belongs to a
    # section, the section's batch approval also satisfies this gate.
    client_status = cost.get("client_approval_status")
    if client_status != "client_approved":
        section_id = cost.get("section_id")
        section_ok = False
        if section_id:
            section = await db.addition_sections.find_one(
                {"section_id": section_id, "client_approval_status": "client_approved"},
                {"_id": 0, "section_id": 1},
            )
            section_ok = bool(section)
        if not section_ok:
            raise HTTPException(status_code=403, detail="Client approval required before requesting payment. Click 'Send to Client' first.")
    
    # Optional body: { expected_payment_date: "YYYY-MM-DD" }
    # Default to today when missing so the addition stage gets a concrete
    # month assignment + monthly_schedule_entries row (otherwise it can
    # vanish from the CRE Payment Schedule grid).
    expected_date = None
    try:
        body = await request.json()
        if isinstance(body, dict):
            expected_date = body.get("expected_payment_date") or body.get("due_date")
    except Exception:
        body = {}
    if not expected_date:
        expected_date = datetime.now(timezone.utc).date().isoformat()
    
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    
    project = await db.projects.find_one({"project_id": cost["project_id"]}, {"_id": 0}) or {}
    amount = (cost.get("estimated_amount") or cost.get("actual_amount") or ((cost.get("qty") or 0) * (cost.get("price") or 0)) or 0)
    balance = amount - (cost.get("income_received", 0) or 0)

    # Guard: refuse to create a 0-amount payment stage. Otherwise the schedule
    # shows a ghost "Collected ₹0" row that confuses everyone. Planning must
    # set qty + price (or estimated_amount) before clicking Req Payment.
    if amount is None or amount <= 0:
        raise HTTPException(
            status_code=400,
            detail="Set qty + price (or amount) on this additional cost before requesting payment."
        )
    if balance <= 0:
        raise HTTPException(
            status_code=400,
            detail="This additional cost is already fully collected — nothing to request."
        )
    
    now_iso = datetime.now(timezone.utc).isoformat()
    
    # Create a payment_stages row tied to this addition so it appears in the Payment Schedule.
    # Skip if one already exists for this cost_id (idempotent retries).
    existing_stage = await db.payment_stages.find_one({"linked_addition_id": cost_id}, {"_id": 0})
    stage_id = (existing_stage or {}).get("stage_id")
    if not existing_stage:
        stage_id = f"ps_{uuid.uuid4().hex[:12]}"
        stage_doc = {
            "stage_id": stage_id,
            "project_id": cost["project_id"],
            "stage_name": f"Additional: {cost.get('description', cost.get('name', 'Additional Work'))[:80]}",
            "percentage": 0,
            "amount": amount,
            "amount_received": cost.get("income_received", 0) or 0,
            "due_date": expected_date,
            "expected_payment_date": expected_date,
            "workflow_status": "requested",
            "status": "pending",
            "linked_addition_id": cost_id,
            "is_addition": True,
            "notes": "Auto-created from Additional Work Req Payment",
            "created_at": now_iso,
            "created_by": user.user_id,
        }
        await db.payment_stages.insert_one(stage_doc)
    else:
        # Sync the existing stage to the latest cost amount (in case the addition
        # was re-priced after the original Req Payment). Also re-derive `status`
        # from the new amount vs amount_received so re-pricing flips a "paid"
        # stage to "partial" / "pending" automatically.
        rec = existing_stage.get("amount_received", 0) or 0
        new_status = "paid" if rec >= amount - 0.5 else ("partial" if rec > 0 else "pending")
        sync_fields = {"amount": amount, "workflow_status": "requested", "status": new_status}
        if expected_date:
            sync_fields["due_date"] = expected_date
            sync_fields["expected_payment_date"] = expected_date
        await db.payment_stages.update_one(
            {"stage_id": stage_id},
            {"$set": sync_fields},
        )
    
    update_fields = {
        "payment_requested": True,
        "payment_requested_by": user.user_id,
        "payment_requested_at": now_iso,
        "linked_stage_id": stage_id,
    }
    if expected_date:
        update_fields["expected_payment_date"] = expected_date
    await db.additional_costs.update_one({"cost_id": cost_id}, {"$set": update_fields})
    
    # Auto-create a monthly_schedule_entries row so the additional work
    # shows up on the Planning Dashboard's Monthly Payment Schedule.
    # Mirrors the logic in `/payment-stages/{stage_id}/request`.
    if expected_date:
        try:
            dt = datetime.strptime(expected_date, "%Y-%m-%d")
            existing_entry = await db.monthly_schedule_entries.find_one(
                {"stage_id": stage_id, "month": dt.month, "year": dt.year},
                {"_id": 0, "entry_id": 1},
            )
            if not existing_entry:
                # Drop any prior month entry for this stage so it appears only once
                await db.monthly_schedule_entries.delete_many({"stage_id": stage_id})
                await db.monthly_schedule_entries.insert_one({
                    "entry_id": f"mse_{uuid.uuid4().hex[:12]}",
                    "month": dt.month,
                    "year": dt.year,
                    "project_id": cost["project_id"],
                    "stage_id": stage_id,
                    "expected_payment_date": expected_date,
                    "is_addition": True,
                    "linked_addition_id": cost_id,
                    "added_by": user.user_id,
                    "added_at": now_iso,
                })
        except (ValueError, TypeError):
            # Bad date format — silently skip schedule entry; main request still succeeds
            pass
    
    # Notify CRE users
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1}).to_list(10)
    for cre in cre_users:
        await create_notification(
            cre["user_id"],
            f"Additional Payment Request: ₹{balance:,.0f} for {project.get('name', 'Project')} - {cost.get('description', 'Additional Work')}"
        )
    
    await create_audit_log(user.user_id, "request_payment", "additional_cost", cost_id, {"amount": balance, "expected_date": expected_date})
    return {"message": "Payment request sent to CRE", "cost_id": cost_id, "stage_id": stage_id}



async def _compute_section_eligible_costs(project_id: str, section_id: str, existing_stage_id: Optional[str] = None):
    """Shared by request_addition_section_payment (manual trigger) and
    _resync_all_section_addition_stages (auto-heal on every CRE Payment
    Schedule view) so the two never drift apart again the way the totals
    did before Aug 11 2026.

    A row counts as eligible when it's client-approved (directly, or via
    the whole section being client-approved) and NOT already fully
    collected — except negative (deduction/correction) rows, which are
    always included: a negative balance is their permanent, correct state,
    not "already paid off".
    """
    section = await db.addition_sections.find_one(
        {"section_id": section_id, "project_id": project_id}, {"_id": 0, "client_approval_status": 1}
    )
    section_client_ok = (section or {}).get("client_approval_status") == "client_approved"
    costs = await db.additional_costs.find({"project_id": project_id, "section_id": section_id}, {"_id": 0}).to_list(1000)
    eligible = []
    for c in costs:
        if (c.get("client_approval_status") != "client_approved") and not section_client_ok:
            continue
        amount = c.get("estimated_amount") or c.get("actual_amount") or ((c.get("qty") or 0) * (c.get("price") or 0)) or 0
        recv = c.get("income_received", 0) or 0
        balance = float(amount) - float(recv)
        if float(amount) >= 0 and balance <= 0:
            continue
        existing_stage_id_on_row = c.get("linked_stage_id")
        if existing_stage_id_on_row and existing_stage_id_on_row != existing_stage_id:
            other = await db.payment_stages.find_one({"stage_id": existing_stage_id_on_row}, {"_id": 0, "is_section_addition": 1})
            if other and not other.get("is_section_addition"):
                continue
        eligible.append({"cost_id": c["cost_id"], "balance": balance, "amount": float(amount)})
    section_total = sum(e["balance"] for e in eligible)
    return eligible, section_total


async def _resync_all_section_addition_stages(project_id: Optional[str] = None):
    """Auto-heal: recompute every is_section_addition payment_stage's
    `amount` from its section's CURRENT additional_costs rows, so editing a
    section (adding/removing rows) after it was already sent to CRE doesn't
    leave the Payment Schedule showing a stale total until someone manually
    re-clicks "Req Payment". Silent no-op per stage when nothing drifted —
    safe to call on every CRE Payment Schedule view."""
    query: Dict[str, Any] = {"is_section_addition": True}
    if project_id:
        query["project_id"] = project_id
    stages = await db.payment_stages.find(
        query, {"_id": 0, "stage_id": 1, "project_id": 1, "linked_section_id": 1, "amount": 1, "amount_received": 1}
    ).to_list(2000)
    for stage in stages:
        section_id = stage.get("linked_section_id")
        if not section_id:
            continue
        try:
            eligible, section_total = await _compute_section_eligible_costs(stage["project_id"], section_id, stage["stage_id"])
        except Exception:
            continue
        if not eligible:
            continue
        current_amount = float(stage.get("amount") or 0)
        if abs(section_total - current_amount) < 0.5:
            continue
        cost_ids = [e["cost_id"] for e in eligible]
        rec = float(stage.get("amount_received", 0) or 0)
        new_status = "paid" if rec >= section_total - 0.5 else ("partial" if rec > 0 else "pending")
        await db.payment_stages.update_one(
            {"stage_id": stage["stage_id"]},
            {"$set": {
                "amount": section_total,
                "linked_addition_ids": cost_ids,
                "status": new_status,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }}
        )
        await db.additional_costs.update_many(
            {"cost_id": {"$in": cost_ids}},
            {"$set": {"linked_stage_id": stage["stage_id"], "payment_requested": True}}
        )


@router.post("/projects/{project_id}/addition-sections/{section_id}/request-payment")
async def request_addition_section_payment(project_id: str, section_id: str, request: Request, user: User = Depends(get_current_user)):
    """Section-level Pay Request — bundles every client-approved Additional Work
    row in a section into a SINGLE payment_stage so the CRE Payment Schedule
    sees ONE line item (section title + section total) instead of N rows.

    User request (Feb 12 2026):
      "in CRE work requested by client at the time of execution it is a title
       amount is this section total amount to show 2,250 in cre no need to
       show in [a] single line item — show only section title and section
       total amount."
    """
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning/PM can request payments")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0}) or {}
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    section = await db.addition_sections.find_one({"section_id": section_id, "project_id": project_id}, {"_id": 0})
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")

    # Optional expected payment date — when Planning skips this input we
    # default to today's date so the resulting stage is properly pinned to
    # the current month and surfaces on the CRE Payment Schedule. Without
    # this fallback, section pay requests created without a date used to
    # disappear from the main monthly grid (they only appeared in the
    # Collect popup dropdown).
    expected_date = None
    try:
        body = await request.json()
        if isinstance(body, dict):
            expected_date = body.get("expected_payment_date") or body.get("due_date")
    except Exception:
        body = {}
    if not expected_date:
        expected_date = datetime.now(timezone.utc).date().isoformat()

    # Pull every cost in this section that is (a) client-approved, (b) has open balance,
    # (c) not already attached to ANOTHER payment stage. The section batch approval
    # also satisfies the client-approval gate (mirrors per-row endpoint logic).
    costs_count = await db.additional_costs.count_documents({"project_id": project_id, "section_id": section_id})
    if not costs_count:
        raise HTTPException(status_code=400, detail="No additional work rows in this section yet")

    # Re-use any existing section stage so this endpoint is idempotent on double-clicks
    existing_stage = await db.payment_stages.find_one(
        {"linked_section_id": section_id, "project_id": project_id, "is_section_addition": True},
        {"_id": 0},
    )

    # Aug 11 2026 — shared with _resync_all_section_addition_stages (auto-heal
    # on every CRE Payment Schedule view) so the two can't drift apart again
    # the way they did when this used to silently drop negative/deduction
    # rows instead of subtracting them (Mr Sridhar's "Elevation work":
    # CRE showed 6,37,691 vs the correct 5,88,190.95 on the Additional Work
    # list — exactly the two dropped deductions, 34,500 + 15,000).
    eligible, _section_total_unused = await _compute_section_eligible_costs(
        project_id, section_id, (existing_stage or {}).get("stage_id")
    )

    if not eligible:
        raise HTTPException(status_code=400, detail="No client-approved rows with open balance in this section. Approve rows first (or click 'Send to Client') before requesting payment.")

    section_total = sum(e["balance"] for e in eligible)
    cost_ids = [e["cost_id"] for e in eligible]
    now_iso = datetime.now(timezone.utc).isoformat()

    stage_id = (existing_stage or {}).get("stage_id")
    section_title = section.get("title") or section.get("name") or "Additional Work"
    stage_name = section_title[:80]

    if not existing_stage:
        stage_id = f"ps_{uuid.uuid4().hex[:12]}"
        stage_doc = {
            "stage_id": stage_id,
            "project_id": project_id,
            "stage_name": stage_name,
            "percentage": 0,
            "amount": section_total,
            "amount_received": 0,
            "due_date": expected_date,
            "expected_payment_date": expected_date,
            "workflow_status": "requested",
            "status": "pending",
            "linked_section_id": section_id,
            "linked_addition_ids": cost_ids,
            "is_addition": True,
            "is_section_addition": True,
            "notes": f"Section payment request — {len(eligible)} row(s)",
            "created_at": now_iso,
            "created_by": user.user_id,
        }
        await db.payment_stages.insert_one(stage_doc)
    else:
        # Re-price the existing section stage based on the latest balances.
        rec = float(existing_stage.get("amount_received", 0) or 0)
        new_status = "paid" if rec >= section_total - 0.5 else ("partial" if rec > 0 else "pending")
        sync_fields = {
            "amount": section_total,
            "linked_addition_ids": cost_ids,
            "stage_name": stage_name,
            "workflow_status": "requested",
            "status": new_status,
        }
        if expected_date:
            sync_fields["due_date"] = expected_date
            sync_fields["expected_payment_date"] = expected_date
        await db.payment_stages.update_one({"stage_id": stage_id}, {"$set": sync_fields})

    # Stamp each row so the section-table badges flip to "With CRE · Payment Schedule"
    await db.additional_costs.update_many(
        {"cost_id": {"$in": cost_ids}},
        {"$set": {
            "payment_requested": True,
            "payment_requested_by": user.user_id,
            "payment_requested_at": now_iso,
            "linked_stage_id": stage_id,
            **({"expected_payment_date": expected_date} if expected_date else {}),
        }},
    )

    # Monthly schedule entry (one per section stage)
    if expected_date:
        try:
            dt = datetime.strptime(expected_date, "%Y-%m-%d")
            await db.monthly_schedule_entries.delete_many({"stage_id": stage_id})
            await db.monthly_schedule_entries.insert_one({
                "entry_id": f"mse_{uuid.uuid4().hex[:12]}",
                "month": dt.month,
                "year": dt.year,
                "project_id": project_id,
                "stage_id": stage_id,
                "expected_payment_date": expected_date,
                "is_addition": True,
                "is_section_addition": True,
                "linked_section_id": section_id,
                "added_by": user.user_id,
                "added_at": now_iso,
            })
        except (ValueError, TypeError):
            pass

    # Notify CRE — single notification per section
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1}).to_list(50)
    for cre in cre_users:
        await create_notification(
            cre["user_id"],
            f"Section Payment Request: ₹{section_total:,.0f} for {project.get('name', 'Project')} — {section_title}",
        )

    await create_audit_log(
        user.user_id,
        "request_section_payment",
        "addition_section",
        section_id,
        {"amount": section_total, "rows": len(eligible), "expected_date": expected_date, "stage_id": stage_id},
    )

    return {
        "message": "Section payment request sent to CRE",
        "section_id": section_id,
        "stage_id": stage_id,
        "amount": section_total,
        "rows": len(eligible),
    }


@router.post("/projects/{project_id}/addition-sections/{section_id}/cancel-payment-request")
async def cancel_addition_section_payment(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    """Section-level Undo for a Pay Request. Drops the consolidated
    payment_stage created via /addition-sections/{section_id}/request-payment
    and clears `payment_requested` + `linked_stage_id` on every linked row.

    Refused if money has already been collected (`amount_received > 0`) — at
    that point the section is on the books and correction must go through
    the formal rejection flow.
    """
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can undo a Pay Request")

    stage = await db.payment_stages.find_one(
        {"linked_section_id": section_id, "project_id": project_id, "is_section_addition": True},
        {"_id": 0},
    )
    if not stage:
        raise HTTPException(status_code=404, detail="No active section payment request to undo")
    if (stage.get("amount_received") or 0) > 0 and user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=423, detail="Money already collected against this section — undo not allowed. Use rejection flow instead.")

    stage_id = stage["stage_id"]
    cost_ids = stage.get("linked_addition_ids") or []

    await db.payment_stages.delete_one({"stage_id": stage_id})
    await db.monthly_schedule_entries.delete_many({"stage_id": stage_id})
    if cost_ids:
        await db.additional_costs.update_many(
            {"cost_id": {"$in": cost_ids}},
            {"$set": {
                "payment_requested": False,
                "linked_stage_id": None,
                "payment_request_cancelled_at": datetime.now(timezone.utc).isoformat(),
                "payment_request_cancelled_by": user.user_id,
            }},
        )

    await create_audit_log(
        user.user_id,
        "cancel_section_payment_request",
        "addition_section",
        section_id,
        {"stage_id": stage_id, "rows": len(cost_ids)},
    )

    return {"message": "Section payment request undone", "section_id": section_id, "rows": len(cost_ids)}





# ==================== ADDITIONAL WORK MULTI-STEP APPROVAL ====================
# Flow: Req Payment (Planning) → Client approves (Client Portal) → CRE approves → Accountant collects.

async def _notify_cre_for_collection(cost: dict, project: dict, balance: float):
    """Send CRE users a notification that an additional cost is approved and ready to collect."""
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1}).to_list(50)
    for cre in cre_users:
        await create_notification(
            cre["user_id"],
            f"Additional Work approved by client: ₹{balance:,.0f} - {project.get('name', 'Project')} ({cost.get('description', 'Additional Work')[:60]}). Please verify and forward to Accountant."
        )


@router.post("/additional-costs/{cost_id}/cancel-payment-request")
async def cancel_addition_payment_request(cost_id: str, user: User = Depends(get_current_user)):
    """Undo a Req Payment on an additional cost.

    Planning sometimes clicks "Req Payment" by mistake or wants to revise
    the cost before the CRE collects. This endpoint reverses the action:
      1. Drops the linked payment_stages doc (so the row vanishes from CRE
         Payment Schedule + Planning monthly view).
      2. Clears `payment_requested` and `linked_stage_id` on the additional_cost.

    Refused if the CRE has already approved or any money has been collected
    against the row — at that point the entry is on the books and the
    correction must go through the formal cancellation/correction engine.
    """
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can undo Req Payment")

    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    if not cost.get("payment_requested"):
        raise HTTPException(status_code=400, detail="No Req Payment to undo")
    if cost.get("cre_approved") and user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=423, detail="CRE has already approved this — undo not allowed. Use rejection flow instead.")
    if (cost.get("income_received") or 0) > 0 and user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=423, detail="Income already collected against this row — undo not allowed.")

    # Drop linked payment_stage (and any monthly_schedule_entries that point at it).
    stage_id = cost.get("linked_stage_id")
    if stage_id:
        await db.payment_stages.delete_one({"stage_id": stage_id})
        await db.monthly_schedule_entries.delete_many({"stage_id": stage_id})
    else:
        # Older rows may not have linked_stage_id. Fall back to lookup by linked_addition_id.
        await db.payment_stages.delete_many({"linked_addition_id": cost_id})

    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {"payment_requested": False, "linked_stage_id": None, "payment_request_cancelled_at": datetime.now(timezone.utc).isoformat(), "payment_request_cancelled_by": user.user_id}},
    )
    await create_audit_log(user.user_id, "cancel_payment_request", "additional_cost", cost_id, {"description": cost.get("description")})
    return {"message": "Req Payment undone", "cost_id": cost_id}


@router.post("/client-portal/additional-costs/{cost_id}/approve")
async def client_approve_additional_cost(cost_id: str, user: User = Depends(get_current_user)):
    """Client approves an additional cost line item from the client portal."""
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    project = await db.projects.find_one({"project_id": cost["project_id"], "client_user_id": user.user_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=403, detail="You can only approve work on your own project")
    if not cost.get("payment_requested"):
        raise HTTPException(status_code=400, detail="Payment hasn't been requested yet for this item")
    if cost.get("client_approved"):
        return {"message": "Already approved", "cost_id": cost_id}
    
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "client_approved": True,
            "client_approval_status": "client_approved",  # what the company's totals go by
            "client_approved_at": now_iso,
            "client_approved_by": user.user_id,
            "client_rejected": False,
        }, "$unset": {"client_rejected_at": "", "client_rejection_reason": ""}}
    )
    # Mirror onto the linked payment_stages so Planning + CRE + Accountant see the same state.
    # IMPORTANT: do NOT overwrite `workflow_status` if the stage has already
    # progressed past the `client_approved` step (e.g. `requested`,
    # `pending_collection`, `collected`). Otherwise the CRE Payment Schedule
    # filter (which requires workflow_status in {"requested","pending_collection"})
    # silently hides the row after the client clicks Approve on a row that
    # Planning already raised a Pay Request for.
    if cost.get("linked_stage_id"):
        cur_stage = await db.payment_stages.find_one(
            {"stage_id": cost["linked_stage_id"]},
            {"_id": 0, "workflow_status": 1},
        ) or {}
        cur_ws = (cur_stage.get("workflow_status") or "").lower()
        post_request_ws = {"requested", "pending_collection", "approved_for_collection",
                           "collected", "cre_rejected", "paid"}
        set_fields = {
            "client_approved": True,
            "client_approved_at": now_iso,
        }
        if cur_ws not in post_request_ws:
            set_fields["workflow_status"] = "client_approved"
        await db.payment_stages.update_one(
            {"stage_id": cost["linked_stage_id"]},
            {"$set": set_fields},
        )
    
    # Notify CRE users so they can do their approval step
    balance = (cost.get("estimated_amount", 0) or cost.get("actual_amount", 0)) - (cost.get("income_received", 0) or 0)
    cre_users = await db.users.find(holding("cre"), {"_id": 0, "user_id": 1}).to_list(50)
    for cre in cre_users:
        await create_notification(
            cre["user_id"],
            f"Client approved Additional Work: ₹{balance:,.0f} for {project.get('name', 'Project')} - {cost.get('description', 'Additional Work')[:60]}. Please review and approve for collection."
        )
    
    await create_audit_log(user.user_id, "client_approve", "additional_cost", cost_id, {"project_id": cost["project_id"]})
    return {"message": "Approved. CRE will be notified for the next step.", "cost_id": cost_id}


@router.post("/client-portal/additional-costs/{cost_id}/reject")
async def client_reject_additional_cost(cost_id: str, request: Request, user: User = Depends(get_current_user)):
    """Client rejects an additional cost line item."""
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")
    
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    project = await db.projects.find_one({"project_id": cost["project_id"], "client_user_id": user.user_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=403, detail="You can only reject work on your own project")
    if cost.get("client_approved") or cost.get("client_approval_status") == "client_approved":
        raise HTTPException(status_code=400, detail="You have already approved this item")
    
    reason = ""
    try:
        body = await request.json()
        if isinstance(body, dict):
            reason = (body.get("reason") or "").strip()
    except Exception:
        pass
    
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "client_rejected": True,
            "client_approval_status": "client_rejected",
            "client_rejected_at": now_iso,
            "client_rejected_by": user.user_id,
            "client_rejection_reason": reason,
            "client_approved": False,
        }}
    )
    if cost.get("linked_stage_id"):
        await db.payment_stages.update_one(
            {"stage_id": cost["linked_stage_id"]},
            {"$set": {"workflow_status": "client_rejected", "client_rejection_reason": reason}}
        )
    
    # Notify Planning + CRE
    planning_users = await db.users.find(holding(["planning", "cre"]), {"_id": 0, "user_id": 1}).to_list(50)
    for u in planning_users:
        await create_notification(
            u["user_id"],
            f"Client rejected Additional Work for {project.get('name', 'Project')}: {cost.get('description', '')[:60]}. Reason: {reason or 'No reason provided'}"
        )
    await create_audit_log(user.user_id, "client_reject", "additional_cost", cost_id, {"reason": reason})
    return {"message": "Rejection recorded", "cost_id": cost_id}


@router.post("/client-portal/additional-costs/{cost_id}/request-review")
async def client_request_review_additional_cost(cost_id: str, request: Request, user: User = Depends(get_current_user)):
    """Client requests a review/clarification before approving or rejecting.
    Stamps client_review_requested + note onto the additional cost so Planning
    sees the open question in their UI."""
    if user.role != UserRole.CLIENT:
        raise HTTPException(status_code=403, detail="Client access only")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    project = await db.projects.find_one({"project_id": cost["project_id"], "client_user_id": user.user_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=403, detail="You can only request review on your own project")
    if cost.get("client_approved") or cost.get("client_approval_status") == "client_approved":
        raise HTTPException(status_code=400, detail="You have already approved this item")
    note = ""
    try:
        body = await request.json()
        if isinstance(body, dict):
            note = (body.get("note") or "").strip()
    except Exception:
        pass
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "client_review_requested": True,
            "client_review_requested_at": now_iso,
            "client_review_note": note,
            "client_approval_status": "pending_client",
        }},
    )
    planning_users = await db.users.find(holding(["planning", "planning_person", "cre"]), {"_id": 0, "user_id": 1}).to_list(50)
    for u in planning_users:
        await create_notification(
            u["user_id"],
            f"Client requested review on Additional Work — {project.get('name', 'Project')}: {cost.get('description', '')[:60]}. Note: {note or '(no note)'}"
        )
    await create_audit_log(user.user_id, "client_request_review", "additional_cost", cost_id, {"note": note})
    return {"message": "Review request sent to Planning", "cost_id": cost_id}


@router.post("/additional-costs/{cost_id}/cre-approve")
async def cre_approve_additional_cost(cost_id: str, user: User = Depends(get_current_user)):
    """CRE approves an additional cost AFTER the client has approved it.
    Until CRE approves, the Accountant cannot collect this payment."""
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only CRE / Super Admin can approve for collection")
    
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    if not cost.get("client_approved"):
        raise HTTPException(status_code=400, detail="Client has not approved this work yet")
    if cost.get("cre_approved"):
        return {"message": "Already approved by CRE", "cost_id": cost_id}
    
    now_iso = datetime.now(timezone.utc).isoformat()
    await db.additional_costs.update_one(
        {"cost_id": cost_id},
        {"$set": {
            "cre_approved": True,
            "cre_approved_at": now_iso,
            "cre_approved_by": user.user_id,
        }}
    )
    if cost.get("linked_stage_id"):
        await db.payment_stages.update_one(
            {"stage_id": cost["linked_stage_id"]},
            {"$set": {
                "cre_approved": True,
                "cre_approved_at": now_iso,
                "workflow_status": "approved_for_collection",
            }}
        )
    
    # Notify Accountant
    accountants = await db.users.find(holding("accountant"), {"_id": 0, "user_id": 1}).to_list(50)
    project = await db.projects.find_one({"project_id": cost["project_id"]}, {"_id": 0}) or {}
    balance = (cost.get("estimated_amount", 0) or cost.get("actual_amount", 0)) - (cost.get("income_received", 0) or 0)
    for a in accountants:
        await create_notification(
            a["user_id"],
            f"Additional Work ready for collection: ₹{balance:,.0f} - {project.get('name', 'Project')} ({cost.get('description', '')[:60]})"
        )
    await create_audit_log(user.user_id, "cre_approve", "additional_cost", cost_id, {"project_id": cost["project_id"]})
    return {"message": "Approved for collection. Accountant has been notified.", "cost_id": cost_id}


# ==================== NEW 4-STEP APPROVAL CHAIN ====================
# Created (PP) → PH Review → GM Review → Awaiting Client → Approved
# Stored on each additional_cost as `approval_status` (NEW field) so it's
# decoupled from `client_approval_status` (last 2 hops). When GM approves
# we automatically set client_approval_status=pending_client so the client
# portal + CRE Additional Cost tab pick the row up.

APPROVAL_STATUSES = ["created", "ph_review", "gm_review", "awaiting_client", "client_approved", "client_rejected", "rejected"]


async def _set_addition_status(cost_id: str, new_status: str, by_user_id: str, reason: str = None, extra_set: dict = None):
    """Update approval_status with audit history entry. Idempotent friendly."""
    now = datetime.now(timezone.utc).isoformat()
    history_entry = {"action": new_status, "by": by_user_id, "at": now}
    if reason:
        history_entry["reason"] = reason
    update_doc = {"$set": {"approval_status": new_status, "approval_status_updated_at": now, **(extra_set or {})},
                  "$push": {"approval_history": history_entry}}
    await db.additional_costs.update_one({"cost_id": cost_id}, update_doc)


async def _notify_role(role_or_roles, message: str, link: str = None, *, kind: str = None,
                       item_id: str = None, project_id: str = None, section_id: str = None):
    """Notify every active user with one of the roles.

    For the Additions / Deductions approval chain pass `kind` ("addition" or
    "deduction") plus either `item_id` or `project_id` (+ `section_id`): the
    notification then names the section and project and links to that project's
    Additional / Deductions tab, so clicking it in the Inbox opens the details.
    """
    roles = role_or_roles if isinstance(role_or_roles, list) else [role_or_roles]
    title = "Notification"
    if kind in ("addition", "deduction"):
        title = "Additional Cost" if kind == "addition" else "Deduction"
        if item_id and not project_id:
            coll, id_field = (db.additional_costs, "cost_id") if kind == "addition" else (db.deductions, "deduction_id")
            item = await coll.find_one({id_field: item_id}, {"_id": 0, "project_id": 1, "section_id": 1}) or {}
            project_id, section_id = item.get("project_id"), item.get("section_id")
        if project_id:
            project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1}) or {}
            section_title = None
            if section_id:
                sec_coll = db.addition_sections if kind == "addition" else db.deduction_sections
                sec = await sec_coll.find_one({"section_id": section_id}, {"_id": 0, "title": 1, "name": 1}) or {}
                section_title = sec.get("title") or sec.get("name")
            where = " · ".join(x for x in (section_title, project.get("name")) if x)
            if where:
                message = f"{message} — {where}"
            link = link or f"/projects/{project_id}?tab={'additions' if kind == 'addition' else 'deductions'}"
    # `$ne: False` (not `True`): login treats a user without the field as active,
    # so older accounts must still be notified.
    users = await db.users.find({**holding(roles), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(100)
    now = datetime.now(timezone.utc).isoformat()
    for u in users:
        await db.notifications.insert_one({
            "notification_id": f"notif_{uuid.uuid4().hex[:12]}",
            "user_id": u["user_id"],
            "title": title,
            "message": InputValidator.sanitize_string(message, 500),
            "link": link,
            "read": False,
            "created_at": now,
        })


NO_CLIENT_LOGIN_WARNING = (
    "This project has no client portal login, so the client cannot see it yet. "
    "CRE has been asked to create the client's portal access."
)


async def _hand_to_client(kind: str, project_id: str, section_id: Optional[str], what: str) -> Dict[str, Any]:
    """After the GM approves additions/deductions (now `pending_client`): ask the
    client to approve, linking to the portal tab where they can.

    A project only reaches its client through `client_user_id`, which the
    RE → project conversion does not set; CRE adds it with "Create Client
    Portal". Without it the items wait on a client who cannot see them, so CRE
    is told to create that access and the caller is warned.
    """
    noun = "Additional Work" if kind == "addition" else "Deductions"
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "client_user_id": 1}) or {}
    client_user_id = project.get("client_user_id")
    if not client_user_id:
        await _notify_role(
            "cre",
            f"GM approved {what} for the client, but the client has no portal login — create Client Portal access so they can approve",
            kind=kind, project_id=project_id, section_id=section_id,
        )
        return {"client_linked": False, "warning": NO_CLIENT_LOGIN_WARNING}
    await _notify_role("cre", f"GM approved {what} — awaiting client approval", kind=kind, project_id=project_id, section_id=section_id)
    await db.notifications.insert_one({
        "notification_id": f"notif_{uuid.uuid4().hex[:12]}",
        "user_id": client_user_id,
        "title": noun,
        "message": InputValidator.sanitize_string(f"{what} ready for your approval", 500),
        "link": f"/client-portal/{project_id}?tab={'additional' if kind == 'addition' else 'deductions'}",
        "read": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return {"client_linked": True}


@router.post("/additional-costs/{cost_id}/submit-for-review")
async def submit_addition_for_ph_review(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can submit for review")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    if cost.get("approval_status") not in (None, "created", "rejected"):
        raise HTTPException(status_code=400, detail=f"Cannot submit — current status: {cost.get('approval_status')}")
    # Planning Head (and Super Admin) submit straight to GM, like the Final
    # Estimate's "Submit to GM" — there is no point reviewing their own rows.
    if user.role in (UserRole.PLANNING, UserRole.SUPER_ADMIN):
        await _set_addition_status(cost_id, "gm_review", user.user_id)
        await _notify_role("general_manager", f"Additional Cost ready for GM review: {cost.get('description', cost.get('name', ''))[:60]}", kind="addition", project_id=cost["project_id"], section_id=cost.get("section_id"))
        return {"message": "Submitted to GM", "approval_status": "gm_review"}
    await _set_addition_status(cost_id, "ph_review", user.user_id)
    await _notify_role("planning", f"Additional Cost ready for your review: {cost.get('description', cost.get('name', ''))[:60]}", kind="addition", project_id=cost["project_id"], section_id=cost.get("section_id"))
    return {"message": "Submitted to Planning Head for review", "approval_status": "ph_review"}


@router.post("/additional-costs/{cost_id}/ph-approve")
async def ph_approve_addition(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head can approve")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    if cost.get("approval_status") != "ph_review":
        raise HTTPException(status_code=400, detail="Item is not awaiting Planning Head review")
    await _set_addition_status(cost_id, "gm_review", user.user_id)
    await _notify_role("general_manager", f"Additional Cost ready for GM review: {cost.get('description', cost.get('name', ''))[:60]}", kind="addition", project_id=cost["project_id"], section_id=cost.get("section_id"))
    return {"message": "Forwarded to GM", "approval_status": "gm_review"}


@router.post("/additional-costs/{cost_id}/ph-reject")
async def ph_reject_addition(cost_id: str, body: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head can reject")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Reason required")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    await _set_addition_status(cost_id, "rejected", user.user_id, reason=reason, extra_set={"rejection_reason": reason, "rejected_at_step": "planning_head"})
    await _notify_role(["planning_person", "planning"], f"Additional Cost rejected by Planning Head — please revise", kind="addition", project_id=cost["project_id"], section_id=cost.get("section_id"))
    return {"message": "Rejected and sent back to Planning Person", "approval_status": "rejected"}


@router.post("/additional-costs/{cost_id}/gm-approve")
async def gm_approve_addition(cost_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM can approve")
    cost = await db.additional_costs.find_one({"cost_id": cost_id}, {"_id": 0})
    if not cost:
        raise HTTPException(status_code=404, detail="Additional cost not found")
    if cost.get("approval_status") != "gm_review":
        raise HTTPException(status_code=400, detail="Item is not awaiting GM review")
    now = datetime.now(timezone.utc).isoformat()
    # Auto-send to client per Q3:a — GM approval = visible to client immediately.
    await _set_addition_status(cost_id, "awaiting_client", user.user_id, extra_set={
        "client_approval_status": "pending_client",
        "client_approval_sent_at": now,
        "client_approval_sent_by": user.user_id,
    })
    handoff = await _hand_to_client(
        "addition", cost["project_id"], cost.get("section_id"),
        f"Additional Work: {(cost.get('description') or cost.get('name') or '')[:60]}",
    )
    return {"message": "GM approved — visible to Client & CRE", "approval_status": "awaiting_client", **handoff}


@router.post("/additional-costs/{cost_id}/gm-reject")
async def gm_reject_addition(cost_id: str, body: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM can reject")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Reason required")
    await _set_addition_status(cost_id, "rejected", user.user_id, reason=reason, extra_set={"rejection_reason": reason, "rejected_at_step": "general_manager"})
    await _notify_role(["planning_person", "planning"], f"Additional Cost rejected by GM — please revise", kind="addition", item_id=cost_id)
    return {"message": "Rejected back to Planning Person", "approval_status": "rejected"}


# ── Section-level batch endpoints ──
@router.post("/projects/{project_id}/addition-sections/{section_id}/submit-for-review")
async def section_submit_for_ph_review(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can submit")
    items = await db.additional_costs.find({"project_id": project_id, "section_id": section_id}, {"_id": 0, "cost_id": 1, "approval_status": 1}).to_list(500)
    if not items:
        raise HTTPException(status_code=404, detail="No additions in section")
    # Planning Head (and Super Admin) submit straight to GM; a Planning Person's
    # rows go to the Planning Head first.
    to_gm = user.role in (UserRole.PLANNING, UserRole.SUPER_ADMIN)
    target = "gm_review" if to_gm else "ph_review"
    moved = 0
    for it in items:
        if it.get("approval_status") in (None, "created", "rejected"):
            await _set_addition_status(it["cost_id"], target, user.user_id)
            moved += 1
    if moved:
        if to_gm:
            await _notify_role("general_manager", f"{moved} additional items in a section sent for GM review", kind="addition", project_id=project_id, section_id=section_id)
        else:
            await _notify_role("planning", f"{moved} additional items in a section sent for Planning Head review", kind="addition", project_id=project_id, section_id=section_id)
    return {"message": f"Submitted {moved} items to {'GM' if to_gm else 'Planning Head'}", "count": moved, "approval_status": target}


@router.post("/projects/{project_id}/addition-sections/{section_id}/ph-approve")
async def section_ph_approve(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head")
    items = await db.additional_costs.find({"project_id": project_id, "section_id": section_id, "approval_status": "ph_review"}, {"_id": 0, "cost_id": 1}).to_list(500)
    for it in items:
        await _set_addition_status(it["cost_id"], "gm_review", user.user_id)
    if items:
        await _notify_role("general_manager", f"{len(items)} additional items batch-approved by PH — GM review", kind="addition", project_id=project_id, section_id=section_id)
    return {"message": f"PH approved {len(items)} items", "count": len(items)}


@router.post("/projects/{project_id}/addition-sections/{section_id}/gm-approve")
async def section_gm_approve(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM")
    items = await db.additional_costs.find({"project_id": project_id, "section_id": section_id, "approval_status": "gm_review"}, {"_id": 0, "cost_id": 1, "description": 1, "name": 1}).to_list(500)
    now = datetime.now(timezone.utc).isoformat()
    for it in items:
        await _set_addition_status(it["cost_id"], "awaiting_client", user.user_id, extra_set={
            "client_approval_status": "pending_client",
            "client_approval_sent_at": now,
            "client_approval_sent_by": user.user_id,
        })
    handoff = {}
    if items:
        handoff = await _hand_to_client("addition", project_id, section_id, f"{len(items)} Additional Work item(s)")
    return {"message": f"GM approved {len(items)} items", "count": len(items), **handoff}


# ── GM Dashboard: Additions / Deductions awaiting GM ──
# Every additional_cost and deduction the Planning Head forwarded (approval_status
# = gm_review), grouped by project + section so the GM can act from the dashboard
# instead of having to find the project first.

@router.get("/gm/addition-deduction-approvals")
async def gm_addition_deduction_queue(user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM can access this")
    item_fields = {"_id": 0, "project_id": 1, "section_id": 1, "description": 1, "name": 1, "qty": 1,
                   "unit": 1, "price": 1, "remarks": 1, "approval_status_updated_at": 1}
    adds = await db.additional_costs.find(
        {"approval_status": "gm_review"}, {**item_fields, "cost_id": 1, "estimated_amount": 1}
    ).to_list(2000)
    deds = await db.deductions.find(
        {"approval_status": "gm_review"}, {**item_fields, "deduction_id": 1, "amount": 1}
    ).to_list(2000)

    project_ids = list({r["project_id"] for r in adds + deds if r.get("project_id")})
    projects = {
        p["project_id"]: p for p in await db.projects.find(
            {"project_id": {"$in": project_ids}, "$or": [{"is_archived": {"$exists": False}}, {"is_archived": False}]},
            {"_id": 0, "project_id": 1, "name": 1, "client_name": 1, "location": 1},
        ).to_list(len(project_ids) or 1)
    }
    section_titles = {}
    for coll in (db.addition_sections, db.deduction_sections):
        async for s in coll.find({"project_id": {"$in": project_ids}}, {"_id": 0, "section_id": 1, "title": 1, "name": 1}):
            section_titles[s["section_id"]] = s.get("title") or s.get("name") or "Section"

    def _amount(row, amount_field):
        try:
            amt = float(row.get(amount_field) or 0)
            return amt if amt > 0 else float(row.get("qty") or 0) * float(row.get("price") or 0)
        except (TypeError, ValueError):
            return 0.0

    groups = {}
    for kind, rows, id_field, amount_field in (("addition", adds, "cost_id", "estimated_amount"),
                                               ("deduction", deds, "deduction_id", "amount")):
        for r in rows:
            project = projects.get(r.get("project_id"))
            if not project:
                continue  # archived or missing project
            key = (kind, r["project_id"], r.get("section_id"))
            g = groups.setdefault(key, {
                "kind": kind,
                "project_id": r["project_id"],
                "project_name": project.get("name", ""),
                "client_name": project.get("client_name", ""),
                "location": project.get("location", ""),
                "section_id": r.get("section_id"),
                "section_title": section_titles.get(r.get("section_id")) or "Ungrouped",
                "items": [],
                "total": 0.0,
                "submitted_at": None,
            })
            amt = _amount(r, amount_field)
            g["items"].append({
                "id": r[id_field],
                "description": r.get("description") or r.get("name") or "",
                "qty": r.get("qty"),
                "unit": r.get("unit"),
                "price": r.get("price"),
                "amount": amt,
                "remarks": r.get("remarks"),
            })
            g["total"] += amt
            at = r.get("approval_status_updated_at")
            if at and (not g["submitted_at"] or at > g["submitted_at"]):
                g["submitted_at"] = at
    return sorted(groups.values(), key=lambda g: g["submitted_at"] or "", reverse=True)


# ── CRE Dashboard: Additional Costs queue ──
# Returns every additional_cost that is in the post-GM portion of the approval
# chain (awaiting client → client approved → CRE approved), so the CRE Board can
# display a single rolled-up tab. The frontend filters by sub-status. Each row
# carries the project metadata needed for display (name, address, client info).

@router.get("/cre/additional-costs")
async def cre_additional_costs_queue(user: User = Depends(get_current_user)):
    if user.role not in [UserRole.CRE, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="CRE only")
    # Scope: CRE sees rows on projects they're assigned to (team.cre == user_id) or
    # projects they created. Super Admin sees everything.
    project_query = {}
    if user.role == UserRole.CRE:
        project_query = {"$or": [{"team.cre": user.user_id}, {"created_by": user.user_id}]}
    projects = await db.projects.find(project_query, {"_id": 0, "project_id": 1, "name": 1, "client_name": 1, "client_phone": 1, "address": 1, "team": 1}).to_list(2000)
    pid_set = [p["project_id"] for p in projects]
    if not pid_set:
        return {"rows": []}
    # Pull rows that are in the post-GM band only. Server filters keep payload small.
    cursor = db.additional_costs.find(
        {
            "project_id": {"$in": pid_set},
            "$or": [
                {"approval_status": {"$in": ["awaiting_client", "client_approved"]}},
                {"client_approval_status": {"$in": ["pending_client", "client_approved"]}},
            ],
        },
        {"_id": 0},
    )
    rows = await cursor.to_list(5000)
    pmap = {p["project_id"]: p for p in projects}
    out = []
    for r in rows:
        p = pmap.get(r.get("project_id"), {})
        out.append({
            **r,
            "project_name": p.get("name", ""),
            "client_name": p.get("client_name", ""),
            "client_phone": p.get("client_phone", ""),
        })
    return {"rows": out}


# ==================== SUPER ADMIN PASSWORD GATE ====================
# Required to edit any item locked by client approval (RE / FE / Additional / Deduction).
# Returns a short-lived token the frontend then forwards on the edit call via
# header `X-SuperAdmin-Confirm: <token>`.

import hashlib
import secrets as _secrets

_su_confirm_tokens = {}  # token → (user_id, expires_at_epoch)


@router.post("/superadmin/confirm-password")
async def superadmin_confirm_password(body: dict, user: User = Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Super Admin only")
    pwd = (body.get("password") or "").strip()
    if not pwd:
        raise HTTPException(status_code=400, detail="Password required")
    # Verify against the stored hash
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 1})
    if not user_doc or not user_doc.get("password_hash"):
        raise HTTPException(status_code=400, detail="No password set on account")
    try:
        import bcrypt
        ok = bcrypt.checkpw(pwd.encode(), user_doc["password_hash"].encode())
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(status_code=401, detail="Incorrect password")
    # Issue a short-lived confirm token (10 minutes)
    token = _secrets.token_urlsafe(24)
    expires_at = datetime.now(timezone.utc).timestamp() + 600
    _su_confirm_tokens[token] = (user.user_id, expires_at)
    return {"token": token, "expires_in_seconds": 600}


def _verify_superadmin_confirm(request: Request, user: User) -> bool:
    """Returns True if request carries a valid X-SuperAdmin-Confirm token issued
    to this super admin in the last 10 minutes. Side-effect: cleans expired tokens."""
    if user.role != UserRole.SUPER_ADMIN:
        return False
    token = request.headers.get("x-superadmin-confirm") or request.headers.get("X-SuperAdmin-Confirm")
    if not token:
        return False
    rec = _su_confirm_tokens.get(token)
    if not rec:
        return False
    uid, exp = rec
    now = datetime.now(timezone.utc).timestamp()
    # purge expired
    for t, (_, e) in list(_su_confirm_tokens.items()):
        if e < now:
            _su_confirm_tokens.pop(t, None)
    if exp < now or uid != user.user_id:
        return False
    return True



# ==================== SCOPE ITEMS CRUD ====================

class ScopeItemCreate(BaseModel):
    project_id: str
    item_name: str
    quantity: float = 1
    unit: str = "Nos"
    unit_rate: float
    remarks: Optional[str] = None


class ScopeItemUpdate(BaseModel):
    item_name: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_rate: Optional[float] = None
    remarks: Optional[str] = None


@router.get("/projects/{project_id}/scope-items")
async def get_scope_items(project_id: str, user: User = Depends(get_current_user)):
    items = await db.scope_items.find({"project_id": project_id}, {"_id": 0}).sort("sort_order", 1).to_list(1000)
    for item in items:
        if isinstance(item.get("created_at"), str):
            item["created_at"] = datetime.fromisoformat(item["created_at"])
    return items


async def _assert_fe_editable_for_planning_person(project_id: str, user: User, request: "Request" = None):
    """Role-aware FE edit gating.
    
    | FE Status                                                       | PP | PH | SA | Other |
    |-----------------------------------------------------------------|----|----|----|----|
    | draft / rejected_by_planning_head                               | ✅ | ✅ | ✅ | ❌  |
    | pending_planning_head_review                                    | ❌ | ✅ | ✅ | ❌  |
    | pending_gm_review                                               | ❌ | ✅ | ✅ | ❌  |
    | rejected_by_gm                                                  | ✅ | ✅ | ✅ | ❌  |
    | pending_cre_review / pending_client_review / feedback_received  | ❌ | ❌ | ✅ | ❌  |
    | approved (client signed off)                                    | ❌ | ❌ | ✅ (with password confirm) | ❌  |
    
    Super Admin always bypasses status gating but MUST present a fresh
    `X-SuperAdmin-Confirm` token (10-min window) for client-approved items.
    """
    proj = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "fe": 1, "name": 1})
    fe = (proj or {}).get("fe") or {}
    fe_status = fe.get("status") or "draft"
    
    # Super Admin: still needs password-confirm for client-approved items
    if user.role == UserRole.SUPER_ADMIN:
        if fe_status == "approved" and request is not None:
            if not _verify_superadmin_confirm(request, user):
                raise HTTPException(status_code=423, detail="Client-approved item is locked. Super Admin must confirm password to edit.")
        return
    
    # Status buckets
    PP_LOCKED = {"pending_planning_head_review", "pending_gm_review", "pending_cre_review",
                 "pending_client_review", "feedback_received", "approved"}
    PH_LOCKED = {"pending_cre_review", "pending_client_review", "feedback_received", "approved"}
    
    if user.limited_to(UserRole.PLANNING_PERSON, wider=[UserRole.PLANNING]) and fe_status in PP_LOCKED:
        raise HTTPException(status_code=423, detail="Final Estimate is locked. Wait for Planning Head review.")
    if user.role == UserRole.PLANNING and fe_status in PH_LOCKED:
        if fe_status == "approved":
            raise HTTPException(status_code=423, detail="Client approved this Final Estimate. Only Super Admin can edit now.")
        raise HTTPException(status_code=423, detail="Final Estimate moved past Planning Head. Only Super Admin can edit now.")
    if user.role not in (UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER):
        # Project Managers also retain a window via the original routes; everyone
        # else is blocked once FE has reached client signoff.
        if fe_status == "approved":
            raise HTTPException(status_code=423, detail="Client approved this Final Estimate. Only Super Admin can edit now.")
    
    # Planning Head edits AFTER they approved → bump revision + re-notify GMs.
    if user.role == UserRole.PLANNING and fe_status == "pending_gm_review":
        if not fe.get("ph_re_edit_notified"):
            now = datetime.now(timezone.utc).isoformat()
            new_rev = (fe.get("revision") or 0) + 1
            fe["revision"] = new_rev
            fe["ph_re_edit_notified"] = True
            fe["ph_re_edit_at"] = now
            fe["history"] = (fe.get("history") or []) + [{
                "action": "ph_re_edit_after_approval",
                "revision": new_rev,
                "by": user.user_id,
                "at": now,
            }]
            await db.projects.update_one({"project_id": project_id}, {"$set": {"fe": fe}})
            try:
                gms = await db.users.find({"role": {"$in": ["general_manager", "super_admin"]}, "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(50)
                for g in gms:
                    notif = Notification(
                        user_id=g.get("user_id"),
                        title=f"FE Rev {new_rev:02d} — edited by Planning Head",
                        message=f"Planning Head updated Final Estimate for {(proj or {}).get('name', '')} after their approval. Please re-review.",
                        link=f"/projects/{project_id}",
                    )
                    nd = notif.model_dump()
                    nd["created_at"] = nd["created_at"].isoformat()
                    await db.notifications.insert_one(nd)
            except Exception:
                pass


@router.post("/scope-items")
async def create_scope_item(item_input: ScopeItemCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    await _assert_fe_editable_for_planning_person(item_input.project_id, user)
    
    total_amount = item_input.quantity * item_input.unit_rate
    
    item = ScopeItem(
        project_id=item_input.project_id,
        item_name=item_input.item_name,
        quantity=item_input.quantity,
        unit=item_input.unit,
        unit_rate=item_input.unit_rate,
        total_amount=total_amount,
        remarks=item_input.remarks
    )
    
    item_dict = item.model_dump()
    item_dict["created_at"] = item_dict["created_at"].isoformat()
    
    await db.scope_items.insert_one(item_dict)
    await create_audit_log(user.user_id, "create", "scope_item", item.scope_id, {"item_name": item.item_name})
    return item


@router.patch("/scope-items/{scope_id}")
async def update_scope_item(scope_id: str, update_data: ScopeItemUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    # Get existing item for recalculation
    existing = await db.scope_items.find_one({"scope_id": scope_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Scope item not found")
    await _assert_fe_editable_for_planning_person(existing.get("project_id"), user)
    
    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}
    
    # Recalculate total_amount if quantity or rate changed
    qty = update_dict.get("quantity", existing.get("quantity", 1))
    rate = update_dict.get("unit_rate", existing.get("unit_rate", 0))
    update_dict["total_amount"] = qty * rate
    
    await db.scope_items.update_one({"scope_id": scope_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "scope_item", scope_id, update_dict)
    return {"message": "Scope item updated"}


@router.delete("/scope-items/{scope_id}")
async def delete_scope_item(scope_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    existing = await db.scope_items.find_one({"scope_id": scope_id}, {"_id": 0, "project_id": 1})
    if existing:
        await _assert_fe_editable_for_planning_person(existing.get("project_id"), user)
    
    await db.scope_items.delete_one({"scope_id": scope_id})
    await create_audit_log(user.user_id, "delete", "scope_item", scope_id, {})
    return {"message": "Scope item deleted"}



@router.post("/scope-items/reorder")
async def reorder_scope_items(request: Request, user: User = Depends(get_current_user)):
    """Reorder scope items by updating their sort_order field"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    body = await request.json()
    ordered_ids = body.get("scope_ids", [])
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="scope_ids required")
    updates = [db.scope_items.update_one({"scope_id": sid}, {"$set": {"sort_order": i}}) for i, sid in enumerate(ordered_ids)]
    await asyncio.gather(*updates)
    return {"message": "Scope items reordered"}


@router.post("/additional-costs/reorder")
async def reorder_additional_costs(request: Request, user: User = Depends(get_current_user)):
    """Reorder additional cost items"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    body = await request.json()
    ordered_ids = body.get("cost_ids", [])
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="cost_ids required")
    updates = [db.additional_costs.update_one({"cost_id": cid}, {"$set": {"sort_order": i}}) for i, cid in enumerate(ordered_ids)]
    await asyncio.gather(*updates)
    return {"message": "Additional costs reordered"}


@router.post("/deductions/reorder")
async def reorder_deductions(request: Request, user: User = Depends(get_current_user)):
    """Reorder deduction items"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    body = await request.json()
    ordered_ids = body.get("deduction_ids", [])
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="deduction_ids required")
    updates = [db.deductions.update_one({"deduction_id": did}, {"$set": {"sort_order": i}}) for i, did in enumerate(ordered_ids)]
    await asyncio.gather(*updates)
    return {"message": "Deductions reordered"}


@router.post("/payment-stages/reorder")
async def reorder_payment_stages(request: Request, user: User = Depends(get_current_user)):
    """Reorder client-side payment stages (Payment Schedule)"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    body = await request.json()
    ordered_ids = body.get("stage_ids", [])
    if not ordered_ids:
        raise HTTPException(status_code=400, detail="stage_ids required")
    updates = [db.payment_stages.update_one({"stage_id": sid}, {"$set": {"sort_order": i}}) for i, sid in enumerate(ordered_ids)]
    await asyncio.gather(*updates)
    return {"message": "Payment stages reordered"}



# ==================== DEDUCTION ITEMS CRUD ====================

class DeductionCreate(BaseModel):
    project_id: str
    description: str
    amount: float
    remarks: Optional[str] = None
    name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    price: Optional[float] = None
    section_id: Optional[str] = None


class DeductionUpdate(BaseModel):
    description: Optional[str] = None
    amount: Optional[float] = None
    status: Optional[str] = None
    remarks: Optional[str] = None
    name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    price: Optional[float] = None
    section_id: Optional[str] = None


@router.get("/projects/{project_id}/deductions")
async def get_deductions(project_id: str, user: User = Depends(get_current_user)):
    deductions = await db.deductions.find({"project_id": project_id}, {"_id": 0}).to_list(1000)
    for d in deductions:
        if isinstance(d.get("created_at"), str):
            d["created_at"] = datetime.fromisoformat(d["created_at"])
    return deductions


@router.post("/deductions")
async def create_deduction(deduction_input: DeductionCreate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Deductions have their own 4-step approval chain (PP → PH → GM → CRE-notify → Client),
    # so they are NOT gated by the FE lock. They can be added independently at any point.
    deduction = DeductionItem(
        project_id=deduction_input.project_id,
        description=deduction_input.description,
        amount=deduction_input.amount,
        remarks=deduction_input.remarks,
        name=deduction_input.name,
        qty=deduction_input.qty,
        unit=deduction_input.unit,
        price=deduction_input.price,
    )
    deduction_dict = deduction.model_dump()
    deduction_dict["created_at"] = deduction_dict["created_at"].isoformat()
    # Seed chain state so the inline UI surfaces the right buttons.
    deduction_dict["approval_status"] = "created"
    deduction_dict["approval_history"] = []
    if deduction_input.section_id:
        deduction_dict["section_id"] = deduction_input.section_id

    await db.deductions.insert_one(deduction_dict)
    await create_audit_log(user.user_id, "create", "deduction", deduction.deduction_id, {"description": deduction.description})
    return deduction


@router.patch("/deductions/{deduction_id}")
async def update_deduction(deduction_id: str, update_data: DeductionUpdate, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    # Deduction edits are gated by the per-row approval_status (see chain below),
    # NOT by the FE lock. Once GM approves a deduction it becomes client-pending
    # and edits require Super Admin override (handled in chain code if needed).

    update_dict = {k: v for k, v in update_data.model_dump().items() if v is not None}

    await db.deductions.update_one({"deduction_id": deduction_id}, {"$set": update_dict})
    await create_audit_log(user.user_id, "update", "deduction", deduction_id, update_dict)
    return {"message": "Deduction updated"}


@router.delete("/deductions/{deduction_id}")
async def delete_deduction(deduction_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    # Same rationale as create/patch — gated by row chain, not FE lock.
    existing = await db.deductions.find_one({"deduction_id": deduction_id}, {"_id": 0, "approval_status": 1, "client_approval_status": 1})
    if existing and (existing.get("approval_status") in ("awaiting_client", "client_approved") or existing.get("client_approval_status") == "client_approved"):
        if user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=423, detail="Deduction is awaiting client / client-approved. Only Super Admin can delete now.")

    await db.deductions.delete_one({"deduction_id": deduction_id})
    await create_audit_log(user.user_id, "delete", "deduction", deduction_id, {})
    return {"message": "Deduction deleted"}


# ==================== DEDUCTION 4-STEP APPROVAL CHAIN ====================
# Mirrors Additional Cost chain but the final hop is CRE-notification (no CRE
# action) → Client Approve. State machine identical:
#   created → ph_review → gm_review → awaiting_client → client_approved/rejected
# Rejections at PH or GM bounce the row back to `rejected` and require the
# Planning Person to resubmit. Endpoints follow the same naming so the frontend
# can reuse handlers with a `kind` switch if/when refactored.

async def _set_deduction_status(deduction_id: str, new_status: str, by_user_id: str, reason: str = None, extra_set: dict = None):
    now = datetime.now(timezone.utc).isoformat()
    history_entry = {"action": new_status, "by": by_user_id, "at": now}
    if reason:
        history_entry["reason"] = reason
    update_doc = {"$set": {"approval_status": new_status, "approval_status_updated_at": now, **(extra_set or {})},
                  "$push": {"approval_history": history_entry}}
    await db.deductions.update_one({"deduction_id": deduction_id}, update_doc)


@router.post("/deductions/{deduction_id}/submit-for-review")
async def submit_deduction_for_ph_review(deduction_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can submit")
    d = await db.deductions.find_one({"deduction_id": deduction_id}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Deduction not found")
    if d.get("approval_status") not in (None, "created", "rejected"):
        raise HTTPException(status_code=400, detail=f"Cannot submit — current status: {d.get('approval_status')}")
    await _set_deduction_status(deduction_id, "ph_review", user.user_id)
    await _notify_role("planning", f"Deduction ready for Planning Head review: {d.get('description', '')[:60]}", kind="deduction", project_id=d["project_id"], section_id=d.get("section_id"))
    return {"message": "Submitted to Planning Head", "approval_status": "ph_review"}


@router.post("/deductions/{deduction_id}/ph-approve")
async def ph_approve_deduction(deduction_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head")
    d = await db.deductions.find_one({"deduction_id": deduction_id}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Deduction not found")
    if d.get("approval_status") != "ph_review":
        raise HTTPException(status_code=400, detail="Not awaiting Planning Head")
    await _set_deduction_status(deduction_id, "gm_review", user.user_id)
    await _notify_role("general_manager", f"Deduction ready for GM review: {d.get('description', '')[:60]}", kind="deduction", project_id=d["project_id"], section_id=d.get("section_id"))
    return {"message": "Forwarded to GM", "approval_status": "gm_review"}


@router.post("/deductions/{deduction_id}/ph-reject")
async def ph_reject_deduction(deduction_id: str, body: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Reason required")
    await _set_deduction_status(deduction_id, "rejected", user.user_id, reason=reason, extra_set={"rejection_reason": reason, "rejected_at_step": "planning_head"})
    await _notify_role(["planning_person", "planning"], "Deduction rejected by Planning Head — please revise", kind="deduction", item_id=deduction_id)
    return {"message": "Rejected", "approval_status": "rejected"}


@router.post("/deductions/{deduction_id}/gm-approve")
async def gm_approve_deduction(deduction_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM")
    d = await db.deductions.find_one({"deduction_id": deduction_id}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Deduction not found")
    if d.get("approval_status") != "gm_review":
        raise HTTPException(status_code=400, detail="Not awaiting GM")
    now = datetime.now(timezone.utc).isoformat()
    await _set_deduction_status(deduction_id, "awaiting_client", user.user_id, extra_set={
        "client_approval_status": "pending_client",
        "client_approval_sent_at": now,
        "client_approval_sent_by": user.user_id,
    })
    # CRE is NOTIFIED (informational), client is asked to approve.
    handoff = await _hand_to_client(
        "deduction", d["project_id"], d.get("section_id"),
        f"Deduction: {(d.get('description') or '')[:60]}",
    )
    return {"message": "GM approved — visible to Client (CRE notified)", "approval_status": "awaiting_client", **handoff}


@router.post("/deductions/{deduction_id}/gm-reject")
async def gm_reject_deduction(deduction_id: str, body: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Reason required")
    await _set_deduction_status(deduction_id, "rejected", user.user_id, reason=reason, extra_set={"rejection_reason": reason, "rejected_at_step": "general_manager"})
    await _notify_role(["planning_person", "planning"], "Deduction rejected by GM — please revise", kind="deduction", item_id=deduction_id)
    return {"message": "Rejected", "approval_status": "rejected"}


async def _get_deduction_for_client_decision(deduction_id: str, user: User) -> dict:
    """Load a deduction the client may decide on: it must be waiting on the
    client and, for a client login, belong to one of their own projects."""
    d = await db.deductions.find_one({"deduction_id": deduction_id}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Deduction not found")
    if user.role == UserRole.CLIENT:
        owns = await db.projects.find_one(
            {"project_id": d.get("project_id"), "client_user_id": user.user_id}, {"_id": 0, "project_id": 1},
        )
        if not owns:
            raise HTTPException(status_code=403, detail="You can only decide on your own project")
    if d.get("client_approval_status") != "pending_client":
        raise HTTPException(status_code=400, detail="Not pending client approval")
    return d


@router.post("/deductions/{deduction_id}/client-approve")
async def client_approve_deduction(deduction_id: str, user: User = Depends(get_current_user)):
    # Called from the client portal — client role only. Mirrors additional cost client decision.
    if user.role != UserRole.CLIENT:
        # Allow super_admin to record approval on client's behalf
        if user.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Client only")
    d = await _get_deduction_for_client_decision(deduction_id, user)
    now = datetime.now(timezone.utc).isoformat()
    await _set_deduction_status(deduction_id, "client_approved", user.user_id, extra_set={
        "client_approval_status": "client_approved",
        "client_approved_at": now,
    })
    await _notify_role(["planning_person", "planning", "general_manager", "cre"], f"Client approved a Deduction: {d.get('description', '')[:60]}", kind="deduction", project_id=d["project_id"], section_id=d.get("section_id"))
    return {"message": "Client approved", "approval_status": "client_approved"}


@router.post("/deductions/{deduction_id}/client-reject")
async def client_reject_deduction(deduction_id: str, body: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.CLIENT, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Client only")
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Reason required")
    await _get_deduction_for_client_decision(deduction_id, user)
    await _set_deduction_status(deduction_id, "rejected", user.user_id, reason=reason, extra_set={
        "client_approval_status": "client_rejected",
        "client_rejection_reason": reason,
        "rejected_at_step": "client",
    })
    await _notify_role(["planning_person", "planning"], "Client rejected a Deduction — please revise", kind="deduction", item_id=deduction_id)
    return {"message": "Client rejected", "approval_status": "rejected"}


# ==================== DEDUCTION SECTIONS (folders) ====================
# Mirrors addition_sections — same UX. Sections group `deductions` rows
# inside a project. Each section can carry file attachments. Deleting a
# section moves its rows back to "Ungrouped" (clears `section_id`).

class DeductionSectionInput(BaseModel):
    title: str


@router.get("/projects/{project_id}/deduction-sections")
async def list_deduction_sections(project_id: str, user: User = Depends(get_current_user)):
    sections = await db.deduction_sections.find(
        {"project_id": project_id}, {"_id": 0},
    ).sort("created_at", 1).to_list(200)
    return sections


@router.post("/projects/{project_id}/deduction-sections")
async def create_deduction_section(project_id: str, body: DeductionSectionInput, user: User = Depends(get_current_user)):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    section_id = f"dsec_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "section_id": section_id,
        "project_id": project_id,
        "title": title,
        "attachments": [],
        "created_at": now,
        "created_by": user.user_id,
        "updated_at": now,
    }
    await db.deduction_sections.insert_one(doc)
    doc.pop("_id", None)
    await create_audit_log(user.user_id, "create", "deduction_section", section_id, {"title": title})
    return doc


@router.patch("/projects/{project_id}/deduction-sections/{section_id}")
async def update_deduction_section(project_id: str, section_id: str, body: DeductionSectionInput, user: User = Depends(get_current_user)):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")
    res = await db.deduction_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$set": {"title": title, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Section not found")
    return {"message": "Section updated", "section_id": section_id, "title": title}


@router.delete("/projects/{project_id}/deduction-sections/{section_id}")
async def delete_deduction_section(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    section = await db.deduction_sections.find_one(
        {"section_id": section_id, "project_id": project_id}, {"_id": 0}
    )
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    # Move children back to "ungrouped" (clear their section_id) — no data loss.
    await db.deductions.update_many(
        {"project_id": project_id, "section_id": section_id},
        {"$set": {"section_id": None}},
    )
    await db.deduction_sections.delete_one({"section_id": section_id, "project_id": project_id})
    await create_audit_log(user.user_id, "delete", "deduction_section", section_id, {"title": section.get("title")})
    return {"message": "Section deleted; child deductions moved to Ungrouped"}


# ── Section-level batch chain endpoints (mirror additional_costs batch) ──
@router.post("/projects/{project_id}/deduction-sections/{section_id}/submit-for-review")
async def section_submit_deductions_for_ph_review(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING_PERSON, UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can submit")
    items = await db.deductions.find({"project_id": project_id, "section_id": section_id}, {"_id": 0, "deduction_id": 1, "approval_status": 1}).to_list(500)
    if not items:
        raise HTTPException(status_code=404, detail="No deductions in section")
    moved = 0
    for it in items:
        if it.get("approval_status") in (None, "created", "rejected"):
            await _set_deduction_status(it["deduction_id"], "ph_review", user.user_id)
            moved += 1
    if moved:
        await _notify_role("planning", f"{moved} deduction items in a section sent for Planning Head review", kind="deduction", project_id=project_id, section_id=section_id)
    return {"message": f"Submitted {moved} items", "count": moved}


@router.post("/projects/{project_id}/deduction-sections/{section_id}/ph-approve")
async def section_ph_approve_deductions(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning Head")
    items = await db.deductions.find({"project_id": project_id, "section_id": section_id, "approval_status": "ph_review"}, {"_id": 0, "deduction_id": 1}).to_list(500)
    for it in items:
        await _set_deduction_status(it["deduction_id"], "gm_review", user.user_id)
    if items:
        await _notify_role("general_manager", f"{len(items)} deduction items batch-approved by PH — GM review", kind="deduction", project_id=project_id, section_id=section_id)
    return {"message": f"PH approved {len(items)} items", "count": len(items)}


@router.post("/projects/{project_id}/deduction-sections/{section_id}/gm-approve")
async def section_gm_approve_deductions(project_id: str, section_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.GENERAL_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only GM")
    items = await db.deductions.find({"project_id": project_id, "section_id": section_id, "approval_status": "gm_review"}, {"_id": 0, "deduction_id": 1, "description": 1}).to_list(500)
    now = datetime.now(timezone.utc).isoformat()
    for it in items:
        await _set_deduction_status(it["deduction_id"], "awaiting_client", user.user_id, extra_set={
            "client_approval_status": "pending_client",
            "client_approval_sent_at": now,
            "client_approval_sent_by": user.user_id,
        })
    handoff = {}
    if items:
        handoff = await _hand_to_client("deduction", project_id, section_id, f"{len(items)} Deduction(s)")
    return {"message": f"GM approved {len(items)} items", "count": len(items), **handoff}


# ── Deduction Section Attachments (mirror addition_section attachments) ──
@router.post("/projects/{project_id}/deduction-sections/{section_id}/attachments")
async def upload_deduction_section_attachment(
    project_id: str,
    section_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    section = await db.deduction_sections.find_one(
        {"section_id": section_id, "project_id": project_id}, {"_id": 0}
    )
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    BLOCKED_EXT = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'msi', 'dll'}
    ext = file.filename.split(".")[-1].lower() if file.filename and "." in file.filename else "bin"
    if ext in BLOCKED_EXT:
        raise HTTPException(status_code=400, detail=f"File type '.{ext}' is not allowed.")
    contents = await file.read()
    if len(contents) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum 50MB.")
    from core.storage import put_object, APP_NAME, MIME_TYPES
    content_type = file.content_type or MIME_TYPES.get(ext, "application/octet-stream")
    file_id = str(uuid.uuid4())
    storage_path = f"{APP_NAME}/deduction_section/{user.user_id}/{file_id}.{ext}"
    storage_size = len(contents)
    try:
        result = put_object(storage_path, contents, content_type)
        storage_path = result.get("path", storage_path)
        storage_size = result.get("size", storage_size)
    except Exception as e:
        # Same fallback as additional section attachments — GridFS when external object storage is unavailable.
        logger.warning(f"Object storage upload failed ({e}); falling back to GridFS for {file_id}")
        try:
            gf_id = await fs.upload_from_stream(file.filename, contents, metadata={"contentType": content_type, "uploaded_by": user.user_id, "scope": "deduction_section"})
            storage_path = f"gridfs://{str(gf_id)}"
        except Exception as ge:
            logger.error(f"GridFS fallback failed for deduction section attachment: {ge}")
            raise HTTPException(status_code=500, detail="File upload failed")
    file_record = {
        "file_id": file_id,
        "storage_path": storage_path,
        "original_filename": file.filename,
        "content_type": content_type,
        "size": storage_size,
        "category": "deduction_section",
        "project_id": project_id,
        "uploaded_by": user.user_id,
        "uploaded_by_name": user.name,
        "description": f"Attachment for deduction section {section_id}",
        "is_deleted": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.files.insert_one(file_record)
    att = {
        "file_id": file_id,
        "filename": file.filename,
        "content_type": content_type,
        "size": file_record["size"],
        "uploaded_by": user.user_id,
        "uploaded_at": file_record["created_at"],
    }
    await db.deduction_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$push": {"attachments": att}, "$set": {"updated_at": att["uploaded_at"]}},
    )
    await create_audit_log(user.user_id, "upload", "deduction_section_attachment", section_id, {"filename": file.filename})
    return att


@router.delete("/projects/{project_id}/deduction-sections/{section_id}/attachments/{file_id}")
async def delete_deduction_section_attachment(
    project_id: str,
    section_id: str,
    file_id: str,
    user: User = Depends(get_current_user),
):
    if user.role not in SECTION_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    res = await db.deduction_sections.update_one(
        {"section_id": section_id, "project_id": project_id},
        {"$pull": {"attachments": {"file_id": file_id}}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Section not found")
    try:
        await db.files.update_one({"file_id": file_id}, {"$set": {"is_deleted": True}})
    except Exception:
        pass
    return {"message": "Attachment removed"}


# ==================== BULK ITEM ENDPOINTS WITH VERIFICATION/APPROVAL WORKFLOW ====================

class BulkScopeItemInput(BaseModel):
    item_name: str
    quantity: float = 1
    unit: str = "Nos"
    unit_rate: float
    remarks: Optional[str] = None


class BulkScopeCreate(BaseModel):
    project_id: str
    items: List[BulkScopeItemInput]


class BulkPaymentStageInput(BaseModel):
    stage_name: str
    percentage: float = 0
    amount: float
    due_date: Optional[str] = None
    notes: Optional[str] = None  # Provenance marker (e.g., "From RE: <project_name>") so we can detect already-converted stages


class BulkPaymentCreate(BaseModel):
    project_id: str
    items: List[BulkPaymentStageInput]


class BulkAdditionInput(BaseModel):
    description: str
    estimated_amount: float
    name: Optional[str] = None
    qty: Optional[float] = None
    unit: Optional[str] = None
    price: Optional[float] = None
    remarks: Optional[str] = None
    section_id: Optional[str] = None  # Optional grouping into an addition_sections doc


class BulkAdditionCreate(BaseModel):
    project_id: str
    items: List[BulkAdditionInput]


class BulkDeductionInput(BaseModel):
    description: str
    amount: float
    remarks: Optional[str] = None
    name: Optional[str] = None
    qty: Optional[float] = None
    price: Optional[float] = None


class BulkDeductionCreate(BaseModel):
    project_id: str
    items: List[BulkDeductionInput]


# Bulk create scope items
@router.post("/scope-items/bulk")
async def create_bulk_scope_items(
    data: BulkScopeCreate,
    user: User = Depends(get_current_user)
):
    """Create multiple scope items at once (pending verification)"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    created_items = []
    for item in data.items:
        if not item.item_name or not item.unit_rate:
            continue  # Skip empty rows
        
        scope_item = ScopeItem(
            project_id=data.project_id,
            item_name=item.item_name,
            quantity=item.quantity,
            unit=item.unit,
            unit_rate=item.unit_rate,
            total_amount=item.quantity * item.unit_rate,
            remarks=item.remarks,
            workflow_status="approved",
            created_by=user.user_id
        )
        scope_dict = scope_item.model_dump()
        scope_dict["created_at"] = scope_dict["created_at"].isoformat()
        await db.scope_items.insert_one(scope_dict)
        scope_dict.pop("_id", None)
        created_items.append(scope_dict)
    
    await create_audit_log(user.user_id, "bulk_create", "scope_items", data.project_id, {"count": len(created_items)})
    return {"message": f"Created {len(created_items)} scope items", "items": created_items}


# Bulk create payment stages
@router.post("/payment-stages/bulk")
async def create_bulk_payment_stages(
    data: BulkPaymentCreate,
    user: User = Depends(get_current_user)
):
    """Create multiple payment stages at once (pending verification)"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Get project for total value
    project = await db.projects.find_one({"project_id": data.project_id}, {"_id": 0, "total_value": 1})
    total_value = (project.get("total_value", 0) or 0) if project else 0

    # Get existing percentage total
    existing_stages = await db.payment_stages.find(
        {"project_id": data.project_id}, {"_id": 0, "percentage": 1}
    ).to_list(200)
    existing_pct = sum(s.get("percentage", 0) for s in existing_stages)

    # Calculate new total percentage
    valid_items = [item for item in data.items if item.stage_name and (item.percentage or item.amount)]
    new_pct = sum(item.percentage or 0 for item in valid_items)

    if existing_pct + new_pct > 100:
        remaining = round(100 - existing_pct, 2)
        raise HTTPException(
            status_code=400,
            detail=f"Total would be {existing_pct + new_pct}%. Only {remaining}% remaining. Reduce percentages."
        )

    created_items = []
    for item in valid_items:
        pct = item.percentage or 0
        amount = round((total_value * pct) / 100) if total_value > 0 and pct > 0 else (item.amount or 0)
        
        stage = PaymentStage(
            project_id=data.project_id,
            stage_name=item.stage_name,
            percentage=pct,
            amount=amount,
            due_date=datetime.fromisoformat(item.due_date) if item.due_date else None,
            workflow_status="approved",
            created_by=user.user_id
        )
        stage_dict = stage.model_dump()
        stage_dict["created_at"] = stage_dict["created_at"].isoformat()
        if stage_dict.get("due_date"):
            stage_dict["due_date"] = stage_dict["due_date"].isoformat()
        if item.notes:
            stage_dict["notes"] = item.notes
        stage_dict["is_advance"] = item.stage_name.lower().startswith("advance")
        await db.payment_stages.insert_one(stage_dict)
        stage_dict.pop("_id", None)
        created_items.append(stage_dict)
    
    await create_audit_log(user.user_id, "bulk_create", "payment_stages", data.project_id, {"count": len(created_items)})
    return {"message": f"Created {len(created_items)} payment stages", "items": created_items}


# Bulk create additions
@router.post("/additional-costs/bulk")
async def create_bulk_additions(
    data: BulkAdditionCreate,
    user: User = Depends(get_current_user)
):
    """Create multiple additions at once (pending verification)"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    created_items = []
    for item in data.items:
        if not item.description or not item.estimated_amount:
            continue  # Skip empty rows
        
        addition = AdditionalCostItem(
            project_id=data.project_id,
            description=item.description,
            estimated_amount=item.estimated_amount,
            name=item.name,
            qty=item.qty,
            unit=item.unit,
            price=item.price,
            remarks=item.remarks,
            section_id=item.section_id,
            workflow_status="approved",
            created_by=user.user_id
        )
        add_dict = addition.model_dump()
        add_dict["created_at"] = add_dict["created_at"].isoformat()
        await db.additional_costs.insert_one(add_dict)
        add_dict.pop("_id", None)
        created_items.append(add_dict)
    
    await create_audit_log(user.user_id, "bulk_create", "additional_costs", data.project_id, {"count": len(created_items)})
    return {"message": f"Created {len(created_items)} additions", "items": created_items}


# Bulk create deductions
@router.post("/deductions/bulk")
async def create_bulk_deductions(
    data: BulkDeductionCreate,
    user: User = Depends(get_current_user)
):
    """Create multiple deductions at once (pending verification)"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    created_items = []
    for item in data.items:
        if not item.description or not item.amount:
            continue  # Skip empty rows
        
        deduction = DeductionItem(
            project_id=data.project_id,
            description=item.description,
            amount=item.amount,
            remarks=item.remarks,
            name=item.name,
            qty=item.qty,
            price=item.price,
            workflow_status="approved",
            created_by=user.user_id
        )
        ded_dict = deduction.model_dump()
        ded_dict["created_at"] = ded_dict["created_at"].isoformat()
        await db.deductions.insert_one(ded_dict)
        ded_dict.pop("_id", None)
        created_items.append(ded_dict)
    
    await create_audit_log(user.user_id, "bulk_create", "deductions", data.project_id, {"count": len(created_items)})
    return {"message": f"Created {len(created_items)} deductions", "items": created_items}


# Verification endpoints - requires typing "VERIFY"
class VerifyRequest(BaseModel):
    item_ids: List[str]
    verification_code: str  # Must be "VERIFY"


@router.post("/scope-items/verify")
async def verify_scope_items(data: VerifyRequest, user: User = Depends(get_current_user)):
    """Verify scope items - requires typing VERIFY"""
    # RBAC: Only CRE, Accountant, Planning, Admin can verify
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.CRE, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only CRE, Accountant, Planning, or Admin can verify items")
    if data.verification_code != "VERIFY":
        raise HTTPException(status_code=400, detail="Invalid verification code. Type 'VERIFY' exactly.")
    
    result = await db.scope_items.update_many(
        {"scope_id": {"$in": data.item_ids}, "workflow_status": "draft"},
        {"$set": {"workflow_status": "pending_approval", "verified_by": user.user_id}}
    )
    await create_audit_log(user.user_id, "verify", "scope_items", ",".join(data.item_ids), {"count": result.modified_count})
    
    # Notify super admin
    admins = await db.users.find({"role": "super_admin"}, {"_id": 0}).to_list(100)
    for admin in admins:
        await create_notification(admin["user_id"], f"{result.modified_count} scope items pending your approval")
    
    return {"message": f"Verified {result.modified_count} scope items"}


@router.post("/payment-stages/verify")
async def verify_payment_stages(data: VerifyRequest, user: User = Depends(get_current_user)):
    """Verify payment stages - requires typing VERIFY"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.CRE, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only CRE, Accountant, Planning, or Admin can verify items")
    if data.verification_code != "VERIFY":
        raise HTTPException(status_code=400, detail="Invalid verification code. Type 'VERIFY' exactly.")
    
    result = await db.payment_stages.update_many(
        {"stage_id": {"$in": data.item_ids}, "workflow_status": "draft"},
        {"$set": {"workflow_status": "pending_approval", "verified_by": user.user_id}}
    )
    await create_audit_log(user.user_id, "verify", "payment_stages", ",".join(data.item_ids), {"count": result.modified_count})
    
    # Notify super admin
    admins = await db.users.find({"role": "super_admin"}, {"_id": 0}).to_list(100)
    for admin in admins:
        await create_notification(admin["user_id"], f"{result.modified_count} payment stages pending your approval")
    
    return {"message": f"Verified {result.modified_count} payment stages"}


@router.post("/additional-costs/verify")
async def verify_additions(data: VerifyRequest, user: User = Depends(get_current_user)):
    """Verify additions - requires typing VERIFY"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.CRE, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only CRE, Accountant, Planning, or Admin can verify items")
    if data.verification_code != "VERIFY":
        raise HTTPException(status_code=400, detail="Invalid verification code. Type 'VERIFY' exactly.")
    
    result = await db.additional_costs.update_many(
        {"cost_id": {"$in": data.item_ids}, "workflow_status": "draft"},
        {"$set": {"workflow_status": "pending_approval", "verified_by": user.user_id}}
    )
    await create_audit_log(user.user_id, "verify", "additional_costs", ",".join(data.item_ids), {"count": result.modified_count})
    
    # Notify super admin
    admins = await db.users.find({"role": "super_admin"}, {"_id": 0}).to_list(100)
    for admin in admins:
        await create_notification(admin["user_id"], f"{result.modified_count} additions pending your approval")
    
    return {"message": f"Verified {result.modified_count} additions"}


@router.post("/deductions/verify")
async def verify_deductions(data: VerifyRequest, user: User = Depends(get_current_user)):
    """Verify deductions - requires typing VERIFY"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.CRE, UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only CRE, Accountant, Planning, or Admin can verify items")
    if data.verification_code != "VERIFY":
        raise HTTPException(status_code=400, detail="Invalid verification code. Type 'VERIFY' exactly.")
    
    result = await db.deductions.update_many(
        {"deduction_id": {"$in": data.item_ids}, "workflow_status": "draft"},
        {"$set": {"workflow_status": "pending_approval", "verified_by": user.user_id}}
    )
    await create_audit_log(user.user_id, "verify", "deductions", ",".join(data.item_ids), {"count": result.modified_count})
    
    # Notify super admin
    admins = await db.users.find({"role": "super_admin"}, {"_id": 0}).to_list(100)
    for admin in admins:
        await create_notification(admin["user_id"], f"{result.modified_count} deductions pending your approval")
    
    return {"message": f"Verified {result.modified_count} deductions"}


# Approval endpoints - Super Admin only
class ApprovalRequest(BaseModel):
    item_ids: List[str]
    action: str  # approve or reject


@router.post("/scope-items/approve")
async def approve_scope_items(data: ApprovalRequest, user: User = Depends(get_current_user)):
    """Approve or reject scope items - Super Admin only"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can approve items")
    
    new_status = "approved" if data.action == "approve" else "rejected"
    result = await db.scope_items.update_many(
        {"scope_id": {"$in": data.item_ids}, "workflow_status": "pending_approval"},
        {"$set": {"workflow_status": new_status, "approved_by": user.user_id}}
    )
    await create_audit_log(user.user_id, data.action, "scope_items", ",".join(data.item_ids), {"count": result.modified_count})
    return {"message": f"{data.action.title()}d {result.modified_count} scope items"}


@router.post("/payment-stages/approve")
async def approve_payment_stages(data: ApprovalRequest, user: User = Depends(get_current_user)):
    """Approve or reject payment stages - Super Admin only"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can approve items")
    
    new_status = "approved" if data.action == "approve" else "rejected"
    result = await db.payment_stages.update_many(
        {"stage_id": {"$in": data.item_ids}, "workflow_status": "pending_approval"},
        {"$set": {"workflow_status": new_status, "approved_by": user.user_id}}
    )
    await create_audit_log(user.user_id, data.action, "payment_stages", ",".join(data.item_ids), {"count": result.modified_count})
    return {"message": f"{data.action.title()}d {result.modified_count} payment stages"}


@router.post("/additional-costs/approve")
async def approve_additions(data: ApprovalRequest, user: User = Depends(get_current_user)):
    """Approve or reject additions - Super Admin only"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can approve items")
    
    new_status = "approved" if data.action == "approve" else "rejected"
    result = await db.additional_costs.update_many(
        {"cost_id": {"$in": data.item_ids}, "workflow_status": "pending_approval"},
        {"$set": {"workflow_status": new_status, "approved_by": user.user_id}}
    )
    await create_audit_log(user.user_id, data.action, "additional_costs", ",".join(data.item_ids), {"count": result.modified_count})
    return {"message": f"{data.action.title()}d {result.modified_count} additions"}


@router.post("/deductions/approve")
async def approve_deductions(data: ApprovalRequest, user: User = Depends(get_current_user)):
    """Approve or reject deductions - Super Admin only"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can approve items")
    
    new_status = "approved" if data.action == "approve" else "rejected"
    result = await db.deductions.update_many(
        {"deduction_id": {"$in": data.item_ids}, "workflow_status": "pending_approval"},
        {"$set": {"workflow_status": new_status, "approved_by": user.user_id}}
    )
    await create_audit_log(user.user_id, data.action, "deductions", ",".join(data.item_ids), {"count": result.modified_count})
    return {"message": f"{data.action.title()}d {result.modified_count} deductions"}


# Get pending approvals for dashboard
@router.get("/approvals/pending")
async def get_pending_approvals(user: User = Depends(get_current_user)):
    """Get all pending approvals - Super Admin only"""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can view pending approvals")
    
    scope_items = await db.scope_items.find({"workflow_status": "pending_approval"}, {"_id": 0}).to_list(1000)
    payment_stages = await db.payment_stages.find({"workflow_status": "pending_approval"}, {"_id": 0}).to_list(1000)
    additions = await db.additional_costs.find({"workflow_status": "pending_approval"}, {"_id": 0}).to_list(1000)
    deductions = await db.deductions.find({"workflow_status": "pending_approval"}, {"_id": 0}).to_list(1000)
    
    return {
        "scope_items": scope_items,
        "payment_stages": payment_stages,
        "additions": additions,
        "deductions": deductions,
        "total_count": len(scope_items) + len(payment_stages) + len(additions) + len(deductions)
    }




# ==================== PROJECT STAGES & TEMPLATES ====================

class ProjectStageCreate(BaseModel):
    stage_name: str
    start_date: Optional[str] = None
    target_date: Optional[str] = None
    duration_days: Optional[int] = None
    actual_start_date: Optional[str] = None
    actual_finish_date: Optional[str] = None
    actual_duration_days: Optional[int] = None
    progress: Optional[int] = None
    hindrances: Optional[str] = None
    status: str = "yet_to_start"  # yet_to_start, started, finished
    remarks: Optional[str] = None
    order: Optional[int] = None
    sl_no: Optional[str] = None             # e.g. "PO1", "FW1" — display code from template
    section_title: Optional[str] = None     # bold group title (e.g. "Foundation work")
    is_section_header: Optional[bool] = None  # True for non-task header rows
    depends_on: Optional[str] = None        # Predecessor stage_id (or sl_no)
    hindrance_type: Optional[str] = None    # 'internal' | 'external' | 'neutral'
    hindrance_reason: Optional[str] = None  # e.g. 'Drawing', 'Rain', 'Others'
    hindrance_delay_days: Optional[int] = None  # how many days this hindrance pushed the schedule by

class ProjectStageUpdate(BaseModel):
    stage_name: Optional[str] = None
    start_date: Optional[str] = None
    target_date: Optional[str] = None
    duration_days: Optional[int] = None
    actual_start_date: Optional[str] = None
    actual_finish_date: Optional[str] = None
    actual_duration_days: Optional[int] = None
    progress: Optional[int] = None       # 0–100
    hindrances: Optional[str] = None      # delays / blockers (replaces "remarks" semantically)
    status: Optional[str] = None
    remarks: Optional[str] = None         # kept for backward compatibility
    order: Optional[int] = None
    sl_no: Optional[str] = None
    section_title: Optional[str] = None
    is_section_header: Optional[bool] = None
    depends_on: Optional[str] = None
    hindrance_type: Optional[str] = None
    hindrance_reason: Optional[str] = None
    hindrance_delay_days: Optional[int] = None

class StageTemplateCreate(BaseModel):
    template_name: str
    stages: List[ProjectStageCreate]

@router.get("/projects/{project_id}/project-stages")
async def get_project_stages(project_id: str, user: User = Depends(get_current_user)):
    stages = await db.project_stages.find(
        {"project_id": project_id}, {"_id": 0}
    ).sort("order", 1).to_list(500)
    return stages

@router.post("/projects/{project_id}/project-stages/reorder")
async def reorder_project_stages(project_id: str, request: Request, user: User = Depends(get_current_user)):
    """Reorder project construction stages"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    body = await request.json()
    stage_ids = body.get("stage_ids", [])
    if not stage_ids:
        raise HTTPException(status_code=400, detail="stage_ids required")
    updates = [db.project_stages.update_one({"stage_id": sid}, {"$set": {"order": i}}) for i, sid in enumerate(stage_ids)]
    await asyncio.gather(*updates)
    return {"message": "Stages reordered"}



@router.post("/projects/{project_id}/project-stages")
async def add_project_stage(project_id: str, data: ProjectStageCreate, user: User = Depends(get_current_user)):
    project = await db.projects.find_one({"project_id": project_id})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    count = await db.project_stages.count_documents({"project_id": project_id})
    
    stage = {
        "stage_id": f"pstg_{uuid.uuid4().hex[:12]}",
        "project_id": project_id,
        "stage_name": data.stage_name,
        "start_date": data.start_date,
        "target_date": data.target_date,
        "duration_days": data.duration_days,
        "actual_start_date": data.actual_start_date,
        "actual_finish_date": data.actual_finish_date,
        "actual_duration_days": data.actual_duration_days,
        "progress": data.progress if data.progress is not None else 0,
        "hindrances": data.hindrances,
        "status": data.status,
        "remarks": data.remarks,
        "order": data.order if data.order is not None else count + 1,
        "sl_no": data.sl_no,
        "section_title": data.section_title,
        "is_section_header": bool(data.is_section_header) if data.is_section_header is not None else False,
        "depends_on": data.depends_on,
        "hindrance_type": data.hindrance_type,
        "hindrance_reason": data.hindrance_reason,
        "hindrance_delay_days": data.hindrance_delay_days,
        "created_by": user.user_id,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.project_stages.insert_one(stage)
    stage.pop("_id", None)
    return stage

@router.post("/projects/{project_id}/project-stages/bulk")
async def add_project_stages_bulk(project_id: str, stages: List[ProjectStageCreate], user: User = Depends(get_current_user)):
    project = await db.projects.find_one({"project_id": project_id})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    existing = await db.project_stages.count_documents({"project_id": project_id})
    docs = []
    for i, s in enumerate(stages):
        if not s.stage_name.strip():
            continue
        doc = {
            "stage_id": f"pstg_{uuid.uuid4().hex[:12]}",
            "project_id": project_id,
            "stage_name": s.stage_name,
            "start_date": s.start_date,
            "target_date": s.target_date,
            "duration_days": s.duration_days,
            "actual_start_date": s.actual_start_date,
            "actual_finish_date": s.actual_finish_date,
            "actual_duration_days": s.actual_duration_days,
            "progress": s.progress if s.progress is not None else 0,
            "hindrances": s.hindrances,
            "status": s.status or "yet_to_start",
            "remarks": s.remarks,
            "order": existing + i + 1,
            "sl_no": s.sl_no,
            "section_title": s.section_title,
            "is_section_header": bool(s.is_section_header) if s.is_section_header is not None else False,
            "depends_on": s.depends_on,
            "hindrance_type": s.hindrance_type,
            "hindrance_reason": s.hindrance_reason,
            "hindrance_delay_days": s.hindrance_delay_days,
            "created_by": user.user_id,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        docs.append(doc)
    
    if docs:
        await db.project_stages.insert_many(docs)
        for d in docs:
            d.pop("_id", None)
    
    return {"message": f"Added {len(docs)} stages", "stages": docs}

@router.patch("/projects/{project_id}/project-stages/{stage_id}")
async def update_project_stage(project_id: str, stage_id: str, data: ProjectStageUpdate, user: User = Depends(get_current_user)):
    updates = {k: v for k, v in data.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    
    # Capture the human-friendly fields that changed so the UI can show
    # "Last edited: Planned Start, Hindrance · by Diwakar on 14 May 2026 4:12 PM"
    FIELD_LABELS = {
        "stage_name": "Stage name", "start_date": "Planned Start", "target_date": "Planned Finish",
        "duration_days": "Duration", "actual_start_date": "Actual Start",
        "actual_finish_date": "Actual Finish", "progress": "Progress", "hindrances": "Hindrance notes",
        "hindrance_type": "Hindrance type", "hindrance_reason": "Hindrance reason",
        "depends_on": "Depends on", "status": "Status", "remarks": "Remarks",
        "sl_no": "Sl.No", "section_title": "Section",
    }
    changed_labels = sorted({FIELD_LABELS[k] for k in updates.keys() if k in FIELD_LABELS})
    now_iso = datetime.now(timezone.utc).isoformat()
    updates["updated_by"] = user.user_id
    updates["updated_by_name"] = user.name
    updates["updated_at"] = now_iso
    updates["last_changed_fields"] = changed_labels
    
    # Build a per-field before/after snapshot so the Timeline can show
    # "Progress: 0% → 30%" etc.
    existing = await db.project_stages.find_one(
        {"stage_id": stage_id, "project_id": project_id},
        {"_id": 0},
    ) or {}
    changes_detailed = []
    for k in list(updates.keys()):
        if k in {"updated_by", "updated_by_name", "updated_at", "last_changed_fields"}:
            continue
        before = existing.get(k)
        after = updates[k]
        if before != after:
            changes_detailed.append({"field": k, "label": FIELD_LABELS.get(k, k), "from": before, "to": after})
    history_entry = {
        "at": now_iso,
        "by": user.user_id,
        "by_name": user.name,
        "changes": changes_detailed,
    }
    
    result = await db.project_stages.update_one(
        {"stage_id": stage_id, "project_id": project_id},
        {"$set": updates, "$push": {"edit_history": {"$each": [history_entry], "$slice": -200}}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Stage not found")
    return {"message": "Stage updated"}


class InsertStageInput(BaseModel):
    after_stage_id: Optional[str] = None  # None → insert at top
    stage: ProjectStageCreate


@router.post("/projects/{project_id}/project-stages/insert")
async def insert_project_stage(project_id: str, body: InsertStageInput, user: User = Depends(get_current_user)):
    """Insert a new stage anywhere in the existing order, automatically shifting
    every subsequent stage's `order` down by 1 so the table stays consistent."""
    # Determine target order
    if body.after_stage_id:
        anchor = await db.project_stages.find_one(
            {"stage_id": body.after_stage_id, "project_id": project_id},
            {"_id": 0, "order": 1},
        )
        if not anchor:
            raise HTTPException(status_code=404, detail="Anchor stage not found")
        new_order = (anchor.get("order") or 0) + 1
    else:
        new_order = 1
    
    # Shift every existing stage with order >= new_order down by 1
    await db.project_stages.update_many(
        {"project_id": project_id, "order": {"$gte": new_order}},
        {"$inc": {"order": 1}},
    )
    
    now_iso = datetime.now(timezone.utc).isoformat()
    new_stage = {
        "stage_id": f"pstg_{uuid.uuid4().hex[:12]}",
        "project_id": project_id,
        "stage_name": body.stage.stage_name,
        "start_date": body.stage.start_date,
        "target_date": body.stage.target_date,
        "duration_days": body.stage.duration_days,
        "actual_start_date": body.stage.actual_start_date,
        "actual_finish_date": body.stage.actual_finish_date,
        "progress": body.stage.progress if body.stage.progress is not None else 0,
        "hindrances": body.stage.hindrances,
        "status": body.stage.status or "yet_to_start",
        "remarks": body.stage.remarks,
        "order": new_order,
        "sl_no": body.stage.sl_no,
        "section_title": body.stage.section_title,
        "is_section_header": bool(body.stage.is_section_header) if body.stage.is_section_header is not None else False,
        "depends_on": body.stage.depends_on,
        "hindrance_type": body.stage.hindrance_type,
        "hindrance_reason": body.stage.hindrance_reason,
        "created_by": user.user_id,
        "created_at": now_iso,
        "updated_by": user.user_id,
        "updated_by_name": user.name,
        "updated_at": now_iso,
        "last_changed_fields": ["Created"],
    }
    await db.project_stages.insert_one(new_stage)
    new_stage.pop("_id", None)
    return new_stage

@router.delete("/projects/{project_id}/project-stages/{stage_id}")
async def delete_project_stage(project_id: str, stage_id: str, user: User = Depends(get_current_user)):
    result = await db.project_stages.delete_one({"stage_id": stage_id, "project_id": project_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Stage not found")
    return {"message": "Stage deleted"}

# ---- Stage Templates ----

@router.get("/stage-templates")
async def get_stage_templates(user: User = Depends(get_current_user)):
    templates = await db.stage_templates.find({}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return templates

@router.post("/stage-templates")
async def create_stage_template(data: StageTemplateCreate, user: User = Depends(get_current_user)):
    existing = await db.stage_templates.find_one({"template_name": data.template_name})
    if existing:
        # Update existing template
        await db.stage_templates.update_one(
            {"template_name": data.template_name},
            {"$set": {
                "stages": [s.model_dump() for s in data.stages if s.stage_name.strip()],
                "updated_by": user.user_id,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }}
        )
        return {"message": f"Template '{data.template_name}' updated"}
    
    template = {
        "template_id": f"tmpl_{uuid.uuid4().hex[:8]}",
        "template_name": data.template_name,
        "stages": [s.model_dump() for s in data.stages if s.stage_name.strip()],
        "created_by": user.user_id,
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.stage_templates.insert_one(template)
    template.pop("_id", None)
    return {"message": f"Template '{data.template_name}' created", "template": template}

@router.get("/stage-templates/{template_name}")
async def get_stage_template(template_name: str, user: User = Depends(get_current_user)):
    template = await db.stage_templates.find_one({"template_name": template_name}, {"_id": 0})
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return template



# ==================== PROJECT TEAM, MATERIALS, LABOURS ====================

@router.get("/projects/{project_id}/team")
async def get_project_team(project_id: str, user: User = Depends(get_current_user)):
    """Get team members assigned to a project"""
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    team_data = project.get("team", {})
    team = {}
    roles = ["architect", "project_manager", "sr_site_engineer", "site_engineer", "cre", "qc", "procurement", "planning_person"]
    
    for role in roles:
        user_id = team_data.get(role)
        # Backfill planning_person from the legacy `assigned_planning_person_id` field
        if role == "planning_person" and not user_id:
            user_id = project.get("assigned_planning_person_id")
        if user_id:
            u = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
            if u:
                team[role] = {"user_id": u["user_id"], "name": u.get("name", ""), "phone": u.get("phone", ""), "email": u.get("email", ""), "role": u.get("role", "")}
            else:
                team[role] = None
        else:
            team[role] = None

    return team


@router.patch("/projects/{project_id}/team")
async def update_project_team(project_id: str, request: Request, user: User = Depends(get_current_user)):
    """Assign team members to a project by role.

    Side-effects:
    • Updates `project.team[role]` map (legacy field used by ProjectDetail UI).
    • Mirrors site_engineer / sr_site_engineer / associate_pm assignments into the
      `site_engineer_assignments` collection so the Site Engineer / Sr SE / Associate PM
      dashboards (`GET /api/site-engineer/my-projects`) actually show the project.
    • Deactivates the previous user's assignment for that role on the project.
    • Sends an in-app notification to the newly-assigned user.
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Only Planning/Admin can assign team")
    
    project = await db.projects.find_one({"project_id": project_id})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    body = await request.json()
    valid_roles = ["architect", "project_manager", "sr_site_engineer", "site_engineer", "cre", "qc", "procurement", "planning_person"]
    # Roles that must mirror into `site_engineer_assignments`
    SE_LIKE_ROLES = {"site_engineer", "sr_site_engineer", "associate_pm"}

    existing_team = project.get("team", {}) or {}
    team = dict(existing_team)
    for role in valid_roles:
        if role in body:
            team[role] = body[role] if body[role] else None

    # Mirror planning_person assignment into the top-level project fields used by
    # the planning-person scoped queries (`assigned_planning_person_id`).
    pp_extra_set: Dict[str, Any] = {}
    pp_extra_unset: Dict[str, Any] = {}
    if "planning_person" in body:
        new_pp_id = body.get("planning_person") or None
        old_pp_id = existing_team.get("planning_person") or project.get("assigned_planning_person_id")
        if new_pp_id:
            pp_user = await db.users.find_one(
                {"user_id": new_pp_id, **holding(UserRole.PLANNING_PERSON.value), "is_active": {"$ne": False}},
                {"_id": 0, "user_id": 1, "name": 1},
            )
            if pp_user:
                pp_extra_set["assigned_planning_person_id"] = pp_user["user_id"]
                pp_extra_set["assigned_planning_person_name"] = pp_user.get("name") or ""
                pp_extra_set["assigned_planning_person_at"] = datetime.now(timezone.utc).isoformat()
                pp_extra_set["assigned_planning_person_by"] = user.user_id
                pp_extra_set["assigned_planning_person_by_name"] = user.name
                if old_pp_id and old_pp_id != new_pp_id:
                    try:
                        await create_notification(old_pp_id, f"You have been removed from project: {project.get('name')}")
                    except Exception:
                        pass
                try:
                    await create_notification(new_pp_id, f"You have been assigned to project: {project.get('name')}")
                except Exception:
                    pass
        else:
            pp_extra_unset = {"assigned_planning_person_id": "", "assigned_planning_person_name": "", "assigned_planning_person_at": ""}

    update_doc: Dict[str, Any] = {"$set": {"team": team, "updated_at": datetime.now(timezone.utc).isoformat(), **pp_extra_set}}
    if pp_extra_unset:
        update_doc["$unset"] = pp_extra_unset
    await db.projects.update_one({"project_id": project_id}, update_doc)

    # Mirror SE-like role changes into site_engineer_assignments + notify
    project_name = project.get("name") or project.get("project_name") or project_id
    for role in valid_roles:
        if role not in SE_LIKE_ROLES or role not in body:
            continue
        old_user_id = existing_team.get(role)
        new_user_id = team.get(role)

        # 1) Deactivate old assignment when the role-assignee changes
        if old_user_id and old_user_id != new_user_id:
            await db.site_engineer_assignments.update_many(
                {"project_id": project_id, "user_id": old_user_id, "is_active": True},
                {"$set": {
                    "is_active": False,
                    "removed_by": user.user_id,
                    "removed_at": datetime.now(timezone.utc).isoformat(),
                }},
            )

        # 2) Ensure an active assignment exists for the new user (idempotent — also backfills legacy)
        if new_user_id:
            target_user = await db.users.find_one({"user_id": new_user_id}, {"_id": 0, "user_id": 1, "name": 1, "role": 1, "extra_roles": 1})
            if not target_user:
                continue
            existing_assignment = await db.site_engineer_assignments.find_one({
                "project_id": project_id,
                "user_id": new_user_id,
                "is_active": True,
            }, {"_id": 0})
            if not existing_assignment:
                await db.site_engineer_assignments.insert_one({
                    "assignment_id": f"sea_{uuid.uuid4().hex[:12]}",
                    "user_id": new_user_id,
                    "user_name": target_user.get("name", ""),
                    "user_role": role if roles_of(target_user) == role else target_user.get("role", role),
                    "project_id": project_id,
                    "project_name": project_name,
                    "assigned_by": user.user_id,
                    "assigned_by_name": getattr(user, "name", None),
                    "is_active": True,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                })
                # Maintain legacy shortcut for site_engineer role
                if role == "site_engineer":
                    await db.projects.update_one(
                        {"project_id": project_id},
                        {"$set": {"assigned_se": new_user_id, "assigned_se_name": target_user.get("name", "")}},
                    )
                # Notify only on a true change (skip when backfilling the same user)
                if old_user_id != new_user_id:
                    try:
                        await create_notification(new_user_id, f"You have been assigned to project: {project_name}")
                    except Exception:
                        pass

        # 3) If new_user_id is None and old_user_id existed, also clear legacy shortcut for site_engineer
        if role == "site_engineer" and old_user_id and not new_user_id:
            await db.projects.update_one(
                {"project_id": project_id},
                {"$unset": {"assigned_se": "", "assigned_se_name": ""}},
            )

    return {"message": "Team updated"}


COST_VIEW_ROLES = (UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROCUREMENT, UserRole.CRE)


@router.get("/projects/{project_id}/materials-summary")
async def get_project_materials(project_id: str, user: User = Depends(get_current_user)):
    """Get all material requests for a project with summary stats"""
    # PMs do not see costs, unless another role they hold does
    is_pm = user.limited_to("project_manager", "associate_pm", wider=COST_VIEW_ROLES)

    materials = await db.material_requests.find(
        {"project_id": project_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)

    # Compute stats
    total_requests = len(materials)
    requested = sum(1 for m in materials if m.get("status") == "requested")
    pm_approved = sum(1 for m in materials if m.get("status") == "pm_approved")
    delivered = sum(1 for m in materials if m.get("status") in ["received_partial", "delivered", "received"])
    approved = sum(1 for m in materials if m.get("status") in ["accounts_approved", "payment_approved"])
    in_progress = total_requests - requested - delivered - approved

    total_cost = 0
    if not is_pm:
        total_cost = sum(float(m.get("total_amount", 0) or 0) for m in materials)

    # Strip financial fields for PM
    clean_materials = []
    for m in materials:
        item = {
            "request_id": m.get("request_id"),
            "material_name": m.get("material_name"),
            "quantity": m.get("quantity"),
            "unit": m.get("unit"),
            "stage": m.get("stage"),
            "status": m.get("status"),
            "remarks": m.get("remarks"),
            "site_engineer_name": m.get("site_engineer_name"),
            "vendor_name": m.get("vendor_name"),
            "required_date": m.get("required_date"),
            "expected_delivery": m.get("expected_delivery"),
            "received_qty": m.get("received_qty"),
            "created_at": m.get("created_at"),
        }
        if not is_pm:
            item["unit_rate"] = m.get("unit_rate")
            item["total_amount"] = m.get("total_amount")
        clean_materials.append(item)

    summary = {
        "total_requests": total_requests,
        "requested": requested,
        "pm_approved": pm_approved,
        "in_progress": in_progress,
        "delivered": delivered,
        "approved": approved,
    }
    if not is_pm:
        summary["total_cost"] = total_cost

    return {"summary": summary, "materials": clean_materials}


@router.get("/projects/{project_id}/labours-summary")
async def get_project_labours(project_id: str, user: User = Depends(get_current_user)):
    """Get all labour requests for a project with summary stats"""
    # PMs do not see costs, unless another role they hold does
    is_pm = user.limited_to("project_manager", "associate_pm", wider=COST_VIEW_ROLES)

    labours = await db.labour_expenses.find(
        {"project_id": project_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)

    total = len(labours)
    requested = sum(1 for l in labours if l.get("status") == "requested")
    approved = sum(1 for l in labours if l.get("status") in ["accounts_approved", "payment_approved", "pm_approved"])
    total_workers = sum(int(l.get("num_workers", 0) or 0) for l in labours)
    total_days = sum(int(l.get("num_days", 0) or 0) for l in labours)

    total_cost = 0
    if not is_pm:
        total_cost = sum(float(l.get("total_amount", 0) or 0) for l in labours)

    # Strip financial fields for PM
    clean_labours = []
    for l in labours:
        item = {
            "labour_expense_id": l.get("labour_expense_id"),
            "contractor_name": l.get("contractor_name"),
            "description": l.get("description"),
            "labour_type": l.get("labour_type"),
            "num_workers": l.get("num_workers"),
            "num_days": l.get("num_days"),
            "status": l.get("status"),
            "requested_by_name": l.get("requested_by_name"),
            "work_order_id": l.get("work_order_id"),
            "created_at": l.get("created_at"),
        }
        if not is_pm:
            item["daily_rate"] = l.get("daily_rate")
            item["total_amount"] = l.get("total_amount")
        clean_labours.append(item)

    summary = {
        "total": total,
        "requested": requested,
        "approved": approved,
        "total_workers": total_workers,
        "total_days": total_days,
    }
    if not is_pm:
        summary["total_cost"] = total_cost

    return {"summary": summary, "labours": clean_labours}



# ==================== WORK ORDERS ====================

class WorkOrderScopeItem(BaseModel):
    name: str
    unit: str = "nos"
    quantity: float = 1
    unit_rate: float = 0

class WorkOrderStage(BaseModel):
    name: str
    type: str = "percentage"  # percentage or amount
    value: float = 0
    source: Optional[str] = None  # 'additional' for auto-derived stages from additional_work; None for user-defined
class WorkOrderAdditionalItem(BaseModel):
    description: str
    unit: str = "nos"
    quantity: float = 1
    unit_rate: float = 0
    # Claim category — `claimable` means the company will pass this contractor
    # variation cost on to the client (a matching Client Portal addition is
    # expected). `non_claimable` means the company absorbs the cost (no Client
    # Portal sync). Defaults to `claimable` for backward-compat with rows
    # created before this field existed.
    claim_type: Optional[str] = "claimable"
    # Locked items cannot have a RAB raised against them. Planning toggles
    # this when work is approved to go ahead. Defaults to locked so newly
    # created items require an explicit unlock.
    is_locked: Optional[bool] = True

class WorkOrderDeductionItem(BaseModel):
    description: str
    unit: str = "nos"
    quantity: float = 1
    unit_rate: float = 0

class LabourRates(BaseModel):
    skilled: float = 0
    semi_skilled: float = 0
    unskilled: float = 0

class WorkOrderCreate(BaseModel):
    contractor_id: str
    contractor_name: Optional[str] = None
    contractor_type: Optional[str] = None
    scope_items: List[WorkOrderScopeItem] = []
    stages: List[WorkOrderStage] = []
    additional_work: List[WorkOrderAdditionalItem] = []
    deductions: List[WorkOrderDeductionItem] = []
    labour_rates: Optional[LabourRates] = None
    notes: Optional[str] = ""


# ── Work Order Templates ──────────────────────────────────────────────────
# Global library of reusable Work Order blueprints. Snapshots Scope + Stages
# + Additional + (optional) Notes & Labour Rates so a Planning user can spin
# up a new WO without re-typing everything. Templates are project-agnostic —
# contractor_id is NEVER persisted into a template.
WO_TEMPLATE_EDIT_ROLES = [
    UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER,
    UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.CRE,
]


class WorkOrderTemplateInput(BaseModel):
    name: str
    contractor_type: Optional[str] = None  # informational only — doesn't gate visibility
    description: Optional[str] = ""
    scope_items: List[WorkOrderScopeItem] = []
    stages: List[WorkOrderStage] = []
    additional_work: List[WorkOrderAdditionalItem] = []
    deductions: List[WorkOrderDeductionItem] = []
    labour_rates: Optional[LabourRates] = None
    notes: Optional[str] = ""


@router.get("/wo-templates")
async def list_wo_templates(user: User = Depends(get_current_user)):
    """All saved Work Order templates (global)."""
    rows = await db.wo_templates.find({"is_active": {"$ne": False}}, {"_id": 0}).sort("name", 1).to_list(500)
    return rows


@router.post("/wo-templates")
async def create_wo_template(body: WorkOrderTemplateInput, user: User = Depends(get_current_user)):
    if user.role not in WO_TEMPLATE_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    template_id = f"wotpl_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "template_id": template_id,
        "name": name,
        "contractor_type": body.contractor_type or "",
        "description": body.description or "",
        "scope_items": [s.dict() for s in body.scope_items],
        "stages": [s.dict() for s in body.stages],
        "additional_work": [a.dict() for a in body.additional_work],
        "deductions": [d.dict() for d in body.deductions],
        "labour_rates": body.labour_rates.dict() if body.labour_rates else None,
        "notes": body.notes or "",
        "is_active": True,
        "created_at": now,
        "updated_at": now,
        "created_by": user.user_id,
        "created_by_name": user.name,
    }
    await db.wo_templates.insert_one(doc)
    doc.pop("_id", None)
    await create_audit_log(user.user_id, "create", "wo_template", template_id, {"name": name})
    return doc


@router.delete("/wo-templates/{template_id}")
async def delete_wo_template(template_id: str, user: User = Depends(get_current_user)):
    if user.role not in WO_TEMPLATE_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    res = await db.wo_templates.delete_one({"template_id": template_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    await create_audit_log(user.user_id, "delete", "wo_template", template_id, {})
    return {"message": "Template deleted"}


@router.patch("/wo-templates/{template_id}")
async def update_wo_template(template_id: str, body: WorkOrderTemplateInput, user: User = Depends(get_current_user)):
    """Replace the contents of a template (Scope, Stages, Additional, etc.).
    Used by the inline edit flow on the Use Template dialog."""
    if user.role not in WO_TEMPLATE_EDIT_ROLES:
        raise HTTPException(status_code=403, detail="Permission denied")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    update = {
        "name": name,
        "contractor_type": body.contractor_type or "",
        "description": body.description or "",
        "scope_items": [s.dict() for s in body.scope_items],
        "stages": [s.dict() for s in body.stages],
        "additional_work": [a.dict() for a in body.additional_work],
        "deductions": [d.dict() for d in body.deductions],
        "labour_rates": body.labour_rates.dict() if body.labour_rates else None,
        "notes": body.notes or "",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    res = await db.wo_templates.update_one({"template_id": template_id}, {"$set": update})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    await create_audit_log(user.user_id, "update", "wo_template", template_id, {"name": name})
    doc = await db.wo_templates.find_one({"template_id": template_id}, {"_id": 0})
    return doc


@router.get("/projects/{project_id}/work-orders")
async def get_project_work_orders(project_id: str, user: User = Depends(get_current_user)):
    """Get all work orders for a project"""
    orders = await db.project_work_orders.find({"project_id": project_id, "is_active": {"$ne": False}}, {"_id": 0}).sort("created_at", -1).to_list(500)
    from routes.site_ops import attach_advance_summary_to_work_orders
    await attach_advance_summary_to_work_orders(project_id, orders)
    return orders

@router.get("/projects/{project_id}/work-orders/{work_order_id}")
async def get_project_work_order(project_id: str, work_order_id: str, user: User = Depends(get_current_user)):
    """Get a single work order"""
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    from routes.site_ops import attach_advance_summary_to_work_orders
    await attach_advance_summary_to_work_orders(project_id, [wo])
    return wo

@router.post("/projects/{project_id}/work-orders")
async def create_project_work_order(project_id: str, data: WorkOrderCreate, user: User = Depends(get_current_user)):
    """Create a new work order with scope, stages, and additional work"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "project_id": 1, "name": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    contractor = await db.contractors.find_one({"contractor_id": data.contractor_id}, {"_id": 0})
    if not contractor:
        # Fall back to the new labour-contractors collection — both shapes are
        # supported by the WO dropdown so look in both before 404'ing.
        contractor = await db.labour_contractors.find_one({"contractor_id": data.contractor_id}, {"_id": 0})
    if not contractor:
        raise HTTPException(status_code=404, detail="Contractor not found")

    scope_total = sum((s.quantity or 0) * (s.unit_rate or 0) for s in data.scope_items)
    additional_total = sum((a.quantity or 0) * (a.unit_rate or 0) for a in data.additional_work)
    deduction_total = sum((d.quantity or 0) * (d.unit_rate or 0) for d in (data.deductions or []))

    scope_items = []
    for s in data.scope_items:
        scope_items.append({
            "name": s.name, "unit": s.unit, "quantity": s.quantity,
            "unit_rate": s.unit_rate, "total": round(s.quantity * s.unit_rate, 2)
        })
    
    stages = []
    for st in data.stages:
        amt = st.value if st.type == "amount" else round(scope_total * st.value / 100, 2)
        stages.append({
            "stage_id": f"wos_{uuid.uuid4().hex[:6]}",
            "name": st.name, "type": st.type, "value": st.value, "amount": amt,
            "source": st.source or None,
            "status": "pending",
            "requested_by": None, "requested_at": None,
            "pm_approved_by": None, "pm_approved_at": None,
            "planning_approved_by": None, "planning_approved_at": None,
            "accountant_approved_by": None, "accountant_approved_at": None,
            "approved_amount": None, "rejection_reason": None,
        })
    
    additional = []
    for a in data.additional_work:
        additional.append({
            "description": a.description, "unit": a.unit, "quantity": a.quantity,
            "unit_rate": a.unit_rate, "total": round(a.quantity * a.unit_rate, 2),
            "claim_type": a.claim_type or "claimable",
            "is_locked": True if a.is_locked is None else bool(a.is_locked),
        })

    deductions_list = []
    for d in (data.deductions or []):
        deductions_list.append({
            "description": d.description, "unit": d.unit, "quantity": d.quantity,
            "unit_rate": d.unit_rate, "total": round(d.quantity * d.unit_rate, 2)
        })

    wo = {
        "work_order_id": f"wo_{uuid.uuid4().hex[:8]}",
        "work_order_number": await _next_work_order_number(),
        "project_id": project_id,
        "project_name": project.get("name", ""),
        "contractor_id": data.contractor_id,
        "contractor_name": contractor.get("name", data.contractor_name or ""),
        "contractor_type": (contractor.get("work_types") or [None])[0] or contractor.get("contractor_type") or data.contractor_type or "",
        "scope_items": scope_items,
        "scope_total": round(scope_total, 2),
        "stages": stages,
        "additional_work": additional,
        "additional_total": round(additional_total, 2),
        "deductions": deductions_list,
        "deduction_total": round(deduction_total, 2),
        "total_value": round(scope_total + additional_total - deduction_total, 2),
        "paid_amount": 0,
        "notes": data.notes or "",
        "labour_rates": data.labour_rates.model_dump() if data.labour_rates else {"skilled": 0, "semi_skilled": 0, "unskilled": 0},
        "status": "active",
        "is_active": True,
        "created_by": user.user_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.project_work_orders.insert_one(wo)
    wo.pop("_id", None)
    return {"work_order_id": wo["work_order_id"], "message": "Work order created", "total_value": wo["total_value"]}

@router.patch("/projects/{project_id}/work-orders/{work_order_id}/labour-rates")
async def update_work_order_labour_rates(project_id: str, work_order_id: str, data: dict, user: User = Depends(get_current_user)):
    """Feb 28 2026 — Update ONLY the labour day rates (skilled / semi /
    unskilled) for a work order without touching scope items, stages,
    additional work, deductions or notes. Used when a Planner edits the
    DLR rates from the WO edit dialog and expects nothing else to change.
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Permission denied")
    rates = data.get("labour_rates") or {}
    update = {
        "labour_rates": {
            "skilled": float(rates.get("skilled") or 0),
            "semi_skilled": float(rates.get("semi_skilled") or 0),
            "unskilled": float(rates.get("unskilled") or 0),
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if "notes" in data and data.get("notes") is not None:
        update["notes"] = data.get("notes") or ""
    result = await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": update}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Work order not found")
    return {"message": "Labour rates updated"}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}")
async def update_project_work_order(project_id: str, work_order_id: str, data: WorkOrderCreate, user: User = Depends(get_current_user)):
    """Update a work order"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    scope_total = sum((s.quantity or 0) * (s.unit_rate or 0) for s in data.scope_items)
    additional_total = sum((a.quantity or 0) * (a.unit_rate or 0) for a in data.additional_work)
    deduction_total = sum((d.quantity or 0) * (d.unit_rate or 0) for d in (data.deductions or []))

    scope_items = [{"name": s.name, "unit": s.unit, "quantity": s.quantity, "unit_rate": s.unit_rate, "total": round(s.quantity * s.unit_rate, 2)} for s in data.scope_items]

    # Preserve existing stage statuses if they haven't changed
    existing_wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    existing_stages_map = {}
    if existing_wo:
        for es in existing_wo.get("stages", []):
            existing_stages_map[es.get("name", "")] = es

    stages = []
    for st in data.stages:
        amt = st.value if st.type == "amount" else round(scope_total * st.value / 100, 2)
        existing = existing_stages_map.get(st.name, {})
        stages.append({
            "stage_id": existing.get("stage_id", f"wos_{uuid.uuid4().hex[:6]}"),
            "name": st.name, "type": st.type, "value": st.value, "amount": amt,
            "source": st.source or existing.get("source") or None,
            "status": existing.get("status", "pending"),
            "requested_by": existing.get("requested_by"), "requested_at": existing.get("requested_at"),
            "pm_approved_by": existing.get("pm_approved_by"), "pm_approved_at": existing.get("pm_approved_at"),
            "planning_approved_by": existing.get("planning_approved_by"), "planning_approved_at": existing.get("planning_approved_at"),
            "accountant_approved_by": existing.get("accountant_approved_by"), "accountant_approved_at": existing.get("accountant_approved_at"),
            "approved_amount": existing.get("approved_amount"), "rejection_reason": existing.get("rejection_reason"),
        })
    additional = [{"description": a.description, "unit": a.unit, "quantity": a.quantity, "unit_rate": a.unit_rate, "total": round(a.quantity * a.unit_rate, 2), "claim_type": a.claim_type or "claimable", "is_locked": True if a.is_locked is None else bool(a.is_locked)} for a in data.additional_work]
    deductions_list = [{"description": d.description, "unit": d.unit, "quantity": d.quantity, "unit_rate": d.unit_rate, "total": round(d.quantity * d.unit_rate, 2)} for d in (data.deductions or [])]

    contractor = await db.contractors.find_one({"contractor_id": data.contractor_id}, {"_id": 0, "name": 1, "contractor_type": 1, "work_types": 1})
    if not contractor:
        contractor = await db.labour_contractors.find_one({"contractor_id": data.contractor_id}, {"_id": 0, "name": 1, "contractor_type": 1, "work_types": 1})

    derived_type = ""
    if contractor:
        derived_type = (contractor.get("work_types") or [None])[0] or contractor.get("contractor_type") or ""

    update = {
        "contractor_id": data.contractor_id,
        "contractor_name": contractor.get("name", "") if contractor else data.contractor_name or "",
        "contractor_type": derived_type or data.contractor_type or "",
        "scope_items": scope_items, "scope_total": round(scope_total, 2),
        "stages": stages,
        "additional_work": additional, "additional_total": round(additional_total, 2),
        "deductions": deductions_list, "deduction_total": round(deduction_total, 2),
        "total_value": round(scope_total + additional_total - deduction_total, 2),
        "notes": data.notes or "",
        "labour_rates": data.labour_rates.model_dump() if data.labour_rates else {"skilled": 0, "semi_skilled": 0, "unskilled": 0},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    result = await db.project_work_orders.update_one({"work_order_id": work_order_id, "project_id": project_id}, {"$set": update})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Work order not found")
    return {"message": "Work order updated"}

@router.delete("/projects/{project_id}/work-orders/{work_order_id}")
async def delete_project_work_order(project_id: str, work_order_id: str, user: User = Depends(get_current_user)):
    """Soft delete a work order"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")
    result = await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Work order not found")
    return {"message": "Work order deleted"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/reset-rab-counter")
async def reset_rab_counter(project_id: str, work_order_id: str, user: User = Depends(get_current_user)):
    """Renumber every payment_request in this WO so RAB numbers start from
    RAB-01 again — used when a previous WO for the same contractor was
    deleted but its leftover RAB count is still bleeding into the new WO
    (e.g. new WO's first RAB shows up as "RAB-11" instead of "RAB-01").

    Allowed: Super Admin / Project Manager / Planning / Site Engineer
    (anyone who can raise or own a RAB on this site).
    """
    if user.role not in [
        UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER,
        UserRole.PLANNING, UserRole.PLANNING_PERSON,
        UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER,
    ]:
        raise HTTPException(status_code=403, detail="Permission denied")

    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id, "is_active": True},
        {"_id": 0},
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Active work order not found")

    # ── Gather every payment_request across all stages.
    # Multi-stage RABs share the same `rab_group_id` and must keep the same
    # new number; standalone RABs get their own.
    flat = []  # list of (sort_key, st_index, pr_index, pr)
    for st_idx, st in enumerate(wo.get("stages") or []):
        for pr_idx, pr in enumerate(st.get("payment_requests") or []):
            flat.append((pr.get("requested_at") or "", st_idx, pr_idx, pr))
    flat.sort(key=lambda x: (x[0], x[1], x[2]))

    # Assign new RAB numbers grouped by rab_group_id (multi-stage RABs share).
    group_to_new: Dict[str, str] = {}
    singleton_counter = 0
    old_to_new: Dict[str, str] = {}

    next_seq = 0
    for _, st_idx, pr_idx, pr in flat:
        group_id = pr.get("rab_group_id")
        if group_id and group_id in group_to_new:
            new_num = group_to_new[group_id]
        else:
            next_seq += 1
            new_num = f"RAB-{next_seq:02d}"
            if group_id:
                group_to_new[group_id] = new_num
        old_num = pr.get("rab_number")
        if old_num and old_num != new_num:
            old_to_new[old_num] = new_num
        # Mutate in place
        wo["stages"][st_idx]["payment_requests"][pr_idx]["rab_number"] = new_num

    if not old_to_new:
        return {"message": "No RAB renumbering needed — already starts at RAB-01.", "renumbered": 0, "mapping": {}}

    # Persist the rewritten stages
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": datetime.now(timezone.utc).isoformat()}},
    )

    # Audit
    await create_audit_log(
        user.user_id, "rab_counter_reset", "work_order", work_order_id,
        {"project_id": project_id, "mapping": old_to_new},
    )

    return {
        "message": f"Renumbered {len(old_to_new)} RAB(s) starting from RAB-01.",
        "renumbered": len(old_to_new),
        "mapping": old_to_new,
    }

# ==================== WORK ORDER PAYMENT APPROVAL PIPELINE ====================

@router.get("/projects/{project_id}/work-orders/{work_order_id}/dlrs-for-rab")
async def dlrs_for_rab(
    project_id: str,
    work_order_id: str,
    from_date: str = Query(...),
    to_date: str = Query(...),
    user: User = Depends(get_current_user),
):
    """Return DLR rows + skilled/semi-skilled/unskilled rollup for a date range.

    Used by the Site Engineer "Request RAB" form: once the SE picks From/To
    dates, the popup shows every DLR that falls in that window with totals.
    The window is inclusive on both ends. DLRs that are project-level (no
    `work_order_id`) are included so legacy data isn't lost.
    """
    if from_date > to_date:
        raise HTTPException(status_code=400, detail="from_date must be <= to_date")

    cursor = db.daily_labour_reports.find(
        {
            "project_id": project_id,
            "date": {"$gte": from_date, "$lte": to_date},
            "$or": [
                {"work_order_id": work_order_id},
                {"work_order_id": None},
                {"work_order_id": {"$exists": False}},
            ],
        },
        {"_id": 0},
    ).sort("date", 1)
    dlrs = await cursor.to_list(500)

    def bucket(t):
        """Map an arbitrary labour `type` string into one of the three skill
        buckets the UI expects. Falls back to skilled for ambiguous tags."""
        if not t:
            return "skilled"
        s = str(t).strip().lower()
        if s in ("unskilled",) or s in ("helper", "labour", "coolie", "labourer", "mazdoor"):
            return "unskilled"
        if "semi" in s or s in ("painter helper",):
            return "semi_skilled"
        return "skilled"

    rows = []
    grand = {
        "skilled": 0, "semi_skilled": 0, "unskilled": 0,
        "skilled_cost": 0, "semi_skilled_cost": 0, "unskilled_cost": 0,
        "total_workers": 0, "total_cost": 0,
    }
    for d in dlrs:
        b = {"skilled": 0, "semi_skilled": 0, "unskilled": 0}
        bcost = {"skilled": 0.0, "semi_skilled": 0.0, "unskilled": 0.0}
        for e in (d.get("entries") or []):
            key = bucket(e.get("type"))
            cnt = int(e.get("count") or 0)
            rate = float(e.get("rate") or 0)
            b[key] += cnt
            bcost[key] += cnt * rate
        tot = b["skilled"] + b["semi_skilled"] + b["unskilled"]
        # Prefer stored total_cost when it matches; fall back to computed.
        stored_cost = float(d.get("total_cost") or 0)
        computed_cost = bcost["skilled"] + bcost["semi_skilled"] + bcost["unskilled"]
        cost = stored_cost if stored_cost > 0 else computed_cost
        # Per-bucket average daily rate (weighted, in case multiple labour
        # types collapse into the same skill bucket with different rates).
        def avg_rate(cnt, amt):
            return round(amt / cnt, 2) if cnt else 0
        rows.append({
            "report_id": d.get("report_id"),
            "date": d.get("date"),
            "notes": d.get("notes", ""),
            "reported_by_name": d.get("reported_by_name"),
            "skilled": b["skilled"],
            "semi_skilled": b["semi_skilled"],
            "unskilled": b["unskilled"],
            "skilled_rate": avg_rate(b["skilled"], bcost["skilled"]),
            "semi_skilled_rate": avg_rate(b["semi_skilled"], bcost["semi_skilled"]),
            "unskilled_rate": avg_rate(b["unskilled"], bcost["unskilled"]),
            "skilled_cost": round(bcost["skilled"], 2),
            "semi_skilled_cost": round(bcost["semi_skilled"], 2),
            "unskilled_cost": round(bcost["unskilled"], 2),
            "total_workers": tot,
            "total_cost": cost,
            "entries": d.get("entries") or [],
        })
        for k in b:
            grand[k] += b[k]
        grand["skilled_cost"] += bcost["skilled"]
        grand["semi_skilled_cost"] += bcost["semi_skilled"]
        grand["unskilled_cost"] += bcost["unskilled"]
        grand["total_workers"] += tot
        grand["total_cost"] += cost

    # Inclusive day-count between from_date and to_date.
    try:
        d1 = datetime.fromisoformat(from_date).date()
        d2 = datetime.fromisoformat(to_date).date()
        total_days = (d2 - d1).days + 1
    except Exception:
        total_days = len(rows)

    return {
        "rows": rows,
        "totals": grand,
        "from_date": from_date,
        "to_date": to_date,
        "days_with_dlr": len(rows),
        "total_days_in_range": total_days,
    }


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/request-payment")
async def wo_request_stage_payment(project_id: str, work_order_id: str, stage_id: str, data: dict, user: User = Depends(get_current_user)):
    """Site Engineer requests PARTIAL payment for a stage. Can be called multiple times until stage total is paid."""
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Site Engineers can request payments")
    
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    request_amount = data.get("amount")
    if request_amount is None or request_amount == "":
        raise HTTPException(status_code=400, detail="Amount is required")
    try:
        request_amount = float(request_amount)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Amount must be a number")
    if request_amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    auto_amount = False  # SE always provides amount now
    
    now = datetime.now(timezone.utc).isoformat()
    updated = False
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            if not stage.get("is_open"):
                raise HTTPException(status_code=400, detail="Stage not opened by Planning yet")
            if stage.get("stage_status") == "finished":
                raise HTTPException(status_code=400, detail="Stage is finished, no more payment requests allowed")
            
            # Initialize payment_requests array if not present
            if "payment_requests" not in stage:
                stage["payment_requests"] = []
            
            # Calculate already released + pending amounts
            released = sum(pr.get("approved_amount", 0) for pr in stage["payment_requests"] if pr.get("status") == "approved")
            pending = sum(pr.get("amount", 0) for pr in stage["payment_requests"] if pr.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
            stage_total = stage.get("amount", 0)
            balance = stage_total - released - pending
            # Hard cap: SE can raise multiple RABs but the sum across all
            # of them must never exceed the stage total. Any prior overflow
            # behaviour is now explicitly disallowed at the source.
            if request_amount > balance + 0.01:
                raise HTTPException(
                    status_code=400,
                    detail=f"Amount ₹{request_amount:,.0f} exceeds remaining stage balance ₹{balance:,.0f} (Total ₹{stage_total:,.0f})."
                )
            
            # RAB (Running Account Bill) number: increments per (PROJECT, VENDOR)
            # so each contractor on the same site has their own continuous
            # sequence (e.g. Contractor A: RAB-01, RAB-02 … Contractor B: RAB-01, RAB-02).
            # The counter spans Stages + Claimable + Non-Claimable additional work
            # — all RABs raised against this contractor in this project share one counter.
            # NOTE: Existing project-wide RABs (from before this change) are
            # preserved; the new per-vendor counter simply picks up from
            # max(existing per-vendor #) + 1.
            current_contractor_id = wo.get("contractor_id")
            # Counter scope: only ACTIVE WOs for this (project, contractor)
            # — soft-deleted WOs are excluded so their leftover RAB numbers
            # don't bleed into a freshly-created WO. The Site Engineer also
            # has a "Reset RAB Counter" button on the WO view for manual
            # re-numbering when needed.
            vendor_query = {"project_id": project_id, "is_active": {"$ne": False}}
            if current_contractor_id:
                vendor_query["contractor_id"] = current_contractor_id
            all_wos_for_count = await db.project_work_orders.find(
                vendor_query,
                {"_id": 0, "stages": 1},
            ).to_list(1000)
            existing_rabs = set()
            for w in all_wos_for_count:
                for st in (w.get("stages") or []):
                    for p in (st.get("payment_requests") or []):
                        if p.get("rab_number"):
                            existing_rabs.add(p["rab_number"])
            rab_count = len(existing_rabs) + 1
            rab_number = f"RAB-{rab_count:02d}"
            import uuid
            payment_req = {
                "request_id": f"pr_{uuid.uuid4().hex[:8]}",
                "rab_number": rab_number,
                "amount": request_amount,
                # NEW 4-step approval chain: PM → QC → Planning → Accountant.
                # No more auto-skip. Site Engineer raise lands in PM's queue.
                "status": "requested",
                "requested_by": user.user_id,
                "requested_by_name": user.name,
                "requested_at": now,
                "pm_approved_by": None, "pm_approved_by_name": None, "pm_approved_at": None, "pm_notes": None,
                "qc_approved_by": None, "qc_approved_by_name": None, "qc_approved_at": None, "qc_notes": None,
                "planning_approved_by": None, "planning_approved_by_name": None, "planning_approved_at": None,
                "rejected_by_role": None, "rejected_by_name": None, "rejection_reason": None, "rejected_at": None,
                "notes": data.get("notes", ""),
                "dlr_summary": data.get("dlr_summary", ""),
                # Period this RAB covers — `from_date` auto-fills from the
                # stage open date for RAB-01 and from the previous RAB's
                # to_date + 1 for subsequent ones. The SE may edit from_date.
                # to_date is always SE-chosen. Both are YYYY-MM-DD strings.
                "from_date": data.get("from_date") or None,
                "to_date": data.get("to_date") or None,
                # Optional commentary when the SE-entered amount differs from
                # the summed DLR cost in the same billing window — purely
                # informational (no validation), surfaced for PM/Planning when
                # reviewing the RAB.
                "excess_dlr_reason": (data.get("excess_dlr_reason") or "").strip() or None,
                "se_exceeds_balance": request_amount > balance + 0.01,
                "se_balance_at_request": balance,
            }
            stage["payment_requests"].append(payment_req)
            
            # Update stage amounts
            stage["amount_released"] = released
            stage["amount_pending"] = pending + request_amount
            
            # Set stage to in_progress if still pending
            if stage.get("status") == "pending":
                stage["status"] = "in_progress"
                stage["stage_status"] = "in_progress"
            
            updated = True
            break
    
    if not updated:
        raise HTTPException(status_code=404, detail="Stage not found")
    
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )
    
    # Notify PM team (first step in chain: SE → PM → QC → Planning → Accountant)
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "team": 1, "name": 1})
    pm_users = await db.users.find({**holding([UserRole.PROJECT_MANAGER.value, UserRole.SUPER_ADMIN.value]), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(20)
    for pu in pm_users:
        try:
            notif = Notification(
                user_id=pu.get("user_id"),
                title=f"New {rab_number} — Payment Request",
                message=f"₹{request_amount:,.0f} stage payment requested for {wo.get('contractor_name', '')} in {(project or {}).get('name', '')}",
                link=f"/pm-dashboard"
            )
            notif_dict = notif.model_dump()
            notif_dict["created_at"] = notif_dict["created_at"].isoformat()
            await db.notifications.insert_one(notif_dict)
        except Exception:
            pass
    
    return {"message": "Payment requested successfully", "request_id": payment_req["request_id"], "rab_number": rab_number}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/additional")
async def add_additional_item(
    project_id: str,
    work_order_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Append a single additional_work item to a WO. Used by the inline
    "Add Item" button inside Claimable / Non-Claimable sub-tabs.
    Body: { description, unit, quantity, unit_rate, claim_type }."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Not authorised to add additional items")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    description = (data.get("description") or "").strip()
    if not description:
        raise HTTPException(status_code=400, detail="Description is required")
    try:
        qty = float(data.get("quantity") or 0)
        rate = float(data.get("unit_rate") or 0)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Quantity and rate must be numbers")
    claim_type = data.get("claim_type") or "claimable"
    if claim_type not in ("claimable", "non_claimable", "rework", "rework_se", "rework_client"):
        claim_type = "claimable"
    # Resolve section: if section_id provided, validate it; otherwise leave null.
    section_id = data.get("section_id")
    section_name = None
    if section_id:
        sec = next((s for s in (wo.get("additional_sections") or []) if s.get("section_id") == section_id), None)
        if not sec:
            raise HTTPException(status_code=400, detail="Invalid section_id")
        section_name = sec.get("name")
        # Item inherits section's lock state on create.
        item_locked = bool(sec.get("is_locked", True))
    else:
        item_locked = True
    new_item = {
        "description": description,
        "unit": data.get("unit") or "nos",
        "quantity": qty,
        "unit_rate": rate,
        "total": round(qty * rate, 2),
        "claim_type": claim_type,
        "section_id": section_id,
        "section_name": section_name,
        "is_locked": item_locked,
    }
    items = (wo.get("additional_work") or []) + [new_item]
    new_total = sum(float(i.get("total") or 0) for i in items)
    scope_total = float(wo.get("scope_total") or 0)
    deduction_total = float(wo.get("deduction_total") or 0)
    wo["additional_work"] = items
    update_set = {
        "additional_work": items,
        "additional_total": round(new_total, 2),
        "total_value": round(scope_total + new_total - deduction_total, 2),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    # Refresh the section's auto-stage amount so SE sees the new total immediately.
    if section_id:
        update_set["stages"] = _sync_section_stage(wo, section_id)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": update_set},
    )
    return {"message": "Additional item added", "item": new_item, "additional_total": round(new_total, 2)}


# ── Add a Scope Item to an existing Work Order ─────────────────────────
@router.post("/projects/{project_id}/work-orders/{work_order_id}/scope-items")
async def add_wo_scope_item(
    project_id: str,
    work_order_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning adds a new line item to the WO's Scope tab. Recomputes
    scope_total and total_value so the contract header stays in sync."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can add scope items")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    qty = float(data.get("quantity") or 0)
    rate = float(data.get("unit_rate") or 0)
    new_item = {
        "name": name,
        "unit": data.get("unit") or "nos",
        "quantity": qty,
        "unit_rate": rate,
        "total": round(qty * rate, 2),
    }
    scope_items = (wo.get("scope_items") or []) + [new_item]
    scope_total = sum(float(s.get("total") or 0) for s in scope_items)
    additional_total = float(wo.get("additional_total") or 0)
    deduction_total = float(wo.get("deduction_total") or 0)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {
            "scope_items": scope_items,
            "scope_total": round(scope_total, 2),
            "total_value": round(scope_total + additional_total - deduction_total, 2),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"message": "Scope item added", "item": new_item, "scope_total": round(scope_total, 2)}


# ── Delete a Scope Item from an existing Work Order ────────────────────
@router.delete("/projects/{project_id}/work-orders/{work_order_id}/scope-items/{item_index}")
async def delete_wo_scope_item(
    project_id: str,
    work_order_id: str,
    item_index: int,
    user: User = Depends(get_current_user),
):
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can delete scope items")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    scope_items = wo.get("scope_items") or []
    if item_index < 0 or item_index >= len(scope_items):
        raise HTTPException(status_code=404, detail="Scope item not found")
    scope_items.pop(item_index)
    scope_total = sum(float(s.get("total") or 0) for s in scope_items)
    additional_total = float(wo.get("additional_total") or 0)
    deduction_total = float(wo.get("deduction_total") or 0)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {
            "scope_items": scope_items,
            "scope_total": round(scope_total, 2),
            "total_value": round(scope_total + additional_total - deduction_total, 2),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"message": "Scope item deleted", "scope_total": round(scope_total, 2)}


# ── Add a Stage to an existing Work Order ──────────────────────────────
@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages")
async def add_wo_stage(
    project_id: str,
    work_order_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning adds a new payment stage to the WO. The stage is created
    LOCKED so Planning has to explicitly Open it before SE can request a RAB."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can add stages")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Stage name is required")
    amount = float(data.get("amount") or 0)
    stage_type = (data.get("type") or "fixed").lower()
    if stage_type not in ("fixed", "percentage"):
        stage_type = "fixed"
    value = float(data.get("value") or 0)
    if stage_type == "percentage":
        # Percentage stages bill against the total contract value.
        amount = round((float(wo.get("total_value") or 0) * value) / 100.0, 2)
    from uuid import uuid4
    stages = wo.get("stages") or []
    new_stage = {
        "stage_id": f"stg_{uuid4().hex[:12]}",
        "stage_label": f"S{len([s for s in stages if not s.get('is_addition')]) + 1}",
        "name": name,
        "stage_name": name,
        "type": stage_type,
        "value": value if stage_type == "percentage" else None,
        "amount": amount,
        "scheduled_amount": amount,
        "is_open": False,
        "status": "locked",
        "payment_requests": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user.user_id,
    }
    stages.append(new_stage)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": "Stage added", "stage": new_stage}


# ── Edit a Stage's name/amount on an existing Work Order ──────────────
@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}")
async def edit_wo_stage(
    project_id: str,
    work_order_id: str,
    stage_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning edits a stage's name and/or amount. The amount can't be
    changed once the stage has any RAB (payment_requests) against it, since
    that would silently invalidate already-released/balance figures — only
    the name is editable at that point."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can edit stages")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    stages = wo.get("stages") or []
    target = next((s for s in stages if s.get("stage_id") == stage_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Stage not found")
    if target.get("linked_section_id"):
        raise HTTPException(status_code=400, detail="This stage is auto-generated from an Additional section — edit the section instead")

    if "name" in data:
        name = (data.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Stage name is required")
        target["name"] = name
        target["stage_name"] = name

    if "amount" in data:
        if target.get("payment_requests"):
            raise HTTPException(status_code=400, detail="Cannot change the amount of a stage that already has RAB requests")
        target["amount"] = float(data.get("amount") or 0)
        target["scheduled_amount"] = target["amount"]

    target["updated_at"] = datetime.now(timezone.utc).isoformat()
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": "Stage updated", "stage": target}


# ── Delete a Stage from an existing Work Order ─────────────────────────
@router.delete("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}")
async def delete_wo_stage(
    project_id: str,
    work_order_id: str,
    stage_id: str,
    user: User = Depends(get_current_user),
):
    """Planning deletes a stage. Refuses if the stage has ANY payment_requests
    (released or in-flight) to keep historical RABs safe."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can delete stages")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    stages = wo.get("stages") or []
    target = next((s for s in stages if s.get("stage_id") == stage_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Stage not found")
    if target.get("payment_requests"):
        raise HTTPException(status_code=400, detail="Cannot delete a stage that already has RAB requests")
    if target.get("linked_section_id"):
        raise HTTPException(status_code=400, detail="This stage is auto-generated from an Additional section — delete the section instead")
    stages = [s for s in stages if s.get("stage_id") != stage_id]
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": "Stage deleted"}



# ── Helper: keep one auto-stage per Additional Section in sync ────────
# An Additional Section translates to ONE stage in wo.stages with
# `linked_section_id` set (NOT `linked_additional_index`). The stage's
# amount mirrors the sum of all items in the section, its name mirrors
# the section's name, and `is_open` mirrors `not section.is_locked`.
# Items inside a section therefore do NOT get individual stages — the
# section IS the stage from a contractor billing perspective. The user
# request (Feb 16 2026) was: "section title should come in SE — when
# locked show locked, when unlocked open Additional RAB Request popup".
def _sync_section_stage(wo: dict, section_id: str) -> list:
    """Mutates and returns wo['stages']. Idempotent — call after any
    item add/edit/delete or section lock toggle for that section."""
    from uuid import uuid4
    section = next((s for s in (wo.get("additional_sections") or []) if s.get("section_id") == section_id), None)
    stages = wo.get("stages") or []
    items = wo.get("additional_work") or []
    sec_items = [it for it in items if it.get("section_id") == section_id]
    # Section deleted → drop its stage entirely IF no payment_requests on it.
    if not section:
        kept = []
        for st in stages:
            if st.get("linked_section_id") == section_id:
                if st.get("payment_requests"):
                    # Preserve so historical RABs aren't orphaned; just close it.
                    st["is_open"] = False
                    kept.append(st)
                # else drop
            else:
                kept.append(st)
        return kept
    amount = sum(
        float(it.get("total") or (float(it.get("quantity") or 0) * float(it.get("unit_rate") or 0)))
        for it in sec_items
        # Only UNLOCKED items contribute to the section's billable amount.
        # When Planning unlocks the section, every item defaults to unlocked
        # (cascade in toggle_additional_section_lock). Planning can then
        # individually re-lock specific items to exclude them from billing.
        if not it.get("is_locked", False)
    )
    section_name = section.get("name") or section.get("title") or "Additional Work"
    claim_type = section.get("claim_type") or "claimable"
    is_open = not bool(section.get("is_locked", True))
    # Drop legacy per-item auto-stages for items in this section (only when
    # they carry no payment_requests — never orphan a historical RAB).
    cleaned = []
    sec_item_indices = {i for i, it in enumerate(items) if it.get("section_id") == section_id}
    for st in stages:
        lai = st.get("linked_additional_index")
        if isinstance(lai, int) and lai in sec_item_indices and not st.get("linked_section_id"):
            if st.get("payment_requests"):
                # Keep historical, but close it so it doesn't double-bill alongside the section stage.
                st["is_open"] = False
                cleaned.append(st)
            # else drop the legacy stage
        else:
            cleaned.append(st)
    # Find/create the section's stage
    section_stage = next((st for st in cleaned if st.get("linked_section_id") == section_id), None)
    if section_stage is None:
        section_stage = {
            "stage_id": f"stg_{uuid4().hex[:12]}",
            "stage_label": f"SEC-{section_id[-6:]}",
            "name": section_name,
            "stage_name": section_name,
            "amount": amount,
            "scheduled_amount": amount,
            "is_open": is_open,
            "is_addition": True,
            "is_section_addition": True,
            "claim_type": claim_type,
            "linked_section_id": section_id,
            "payment_requests": [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        cleaned.append(section_stage)
    else:
        section_stage["name"] = section_name
        section_stage["stage_name"] = section_name
        section_stage["amount"] = amount
        section_stage["scheduled_amount"] = amount
        section_stage["is_open"] = is_open
        section_stage["is_addition"] = True
        section_stage["is_section_addition"] = True
        section_stage["claim_type"] = claim_type
    return cleaned


@router.post("/projects/{project_id}/work-orders/{work_order_id}/additional/sections")
async def create_additional_section(
    project_id: str,
    work_order_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning creates a new Additional Section inside a sub-tab.
    Body: { name, claim_type }. Section names must be unique within (wo, claim_type)."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Not authorised")
    name = (data.get("name") or "").strip()
    claim_type = data.get("claim_type") or "claimable"
    if not name:
        raise HTTPException(status_code=400, detail="Section name is required")
    if claim_type not in ("claimable", "non_claimable", "rework", "rework_se", "rework_client"):
        claim_type = "claimable"
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    sections = wo.get("additional_sections") or []
    dup = next((s for s in sections if s.get("name", "").lower() == name.lower() and s.get("claim_type") == claim_type), None)
    if dup:
        raise HTTPException(status_code=400, detail=f"Section '{name}' already exists in this tab")
    from uuid import uuid4
    section = {
        "section_id": f"sec_{uuid4().hex[:12]}",
        "name": name,
        "claim_type": claim_type,
        "is_locked": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    sections.append(section)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"additional_sections": sections, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": "Section created", "section": section}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/additional/sections/{section_id}/lock")
async def toggle_additional_section_lock(
    project_id: str,
    work_order_id: str,
    section_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning toggles lock on a section. All items in the section inherit the lock state.
    The section is represented as ONE auto-stage in wo.stages (named after the section);
    `_sync_section_stage` keeps that single stage's amount + open flag in lock-step with
    the section state. Body: { is_locked: bool }."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can lock/unlock sections")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    sections = wo.get("additional_sections") or []
    sec = next((s for s in sections if s.get("section_id") == section_id), None)
    if not sec:
        raise HTTPException(status_code=404, detail="Section not found")
    new_state = bool(data.get("is_locked", True))
    sec["is_locked"] = new_state
    # Cascade to all items belonging to this section (UI cue only — section stage drives RAB visibility).
    items = wo.get("additional_work") or []
    for it in items:
        if it.get("section_id") == section_id:
            it["is_locked"] = new_state
    wo["additional_sections"] = sections
    wo["additional_work"] = items
    stages = _sync_section_stage(wo, section_id)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"additional_sections": sections, "additional_work": items, "stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": f"Section {'locked' if new_state else 'unlocked'}", "is_locked": new_state}


@router.delete("/projects/{project_id}/work-orders/{work_order_id}/additional/sections/{section_id}")
async def delete_additional_section(
    project_id: str,
    work_order_id: str,
    section_id: str,
    user: User = Depends(get_current_user),
):
    """Planning deletes a section. All items in the section move to "Ungrouped"."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can delete sections")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    sections = [s for s in (wo.get("additional_sections") or []) if s.get("section_id") != section_id]
    items = wo.get("additional_work") or []
    for it in items:
        if it.get("section_id") == section_id:
            it["section_id"] = None
            it["section_name"] = None
    wo["additional_sections"] = sections
    wo["additional_work"] = items
    # Drop / close the section's auto-stage (sync helper handles both cases).
    stages = _sync_section_stage(wo, section_id)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"additional_sections": sections, "additional_work": items, "stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": "Section deleted; items moved to Ungrouped"}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/additional/{item_index}/lock")
async def toggle_additional_item_lock(
    project_id: str,
    work_order_id: str,
    item_index: int,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Planning toggles lock/unlock on a specific additional_work item.
    Locked items block SE from raising RABs against them. Body: { is_locked: bool }."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can lock/unlock additional items")
    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0}
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    items = wo.get("additional_work") or []
    if item_index < 0 or item_index >= len(items):
        raise HTTPException(status_code=404, detail="Additional item not found")
    new_state = bool(data.get("is_locked", True))

    # Items inside an Additional Section: gate the per-item unlock on the
    # parent section's lock state. Planning's flow is: first unlock the
    # section, only THEN can individual items be unlocked. Locking an item
    # is always allowed (it's a tighter constraint). After mutation, sync
    # the section's auto-stage so its amount reflects only unlocked items.
    item = items[item_index]
    section_id = item.get("section_id")
    if section_id:
        sec = next((s for s in (wo.get("additional_sections") or []) if s.get("section_id") == section_id), None)
        if not new_state and sec and sec.get("is_locked", True):
            raise HTTPException(status_code=400, detail="Unlock the parent section first before unlocking individual items")
        items[item_index]["is_locked"] = new_state
        wo["additional_work"] = items
        stages = _sync_section_stage(wo, section_id)
        await db.project_work_orders.update_one(
            {"work_order_id": work_order_id, "project_id": project_id},
            {"$set": {"additional_work": items, "stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
        )
        return {"message": f"Additional item {'locked' if new_state else 'unlocked'}", "is_locked": new_state}

    items[item_index]["is_locked"] = new_state
    item = items[item_index]

    # Make the additional item visible (or hidden) on the Site Engineer board
    # by ensuring a matching stage exists in `wo.stages` whose `is_open` flag
    # mirrors the lock state. The stage is identified by `linked_additional_index`
    # so re-toggles don't create duplicate stages.
    stages = wo.get("stages") or []
    linked_idx = None
    for si, st in enumerate(stages):
        if st.get("linked_additional_index") == item_index:
            linked_idx = si
            break
    if not new_state:  # UNLOCKING → make stage open & visible to SE
        amount = float(item.get("total") or (float(item.get("quantity") or 0) * float(item.get("unit_rate") or 0)))
        if linked_idx is None:
            # Create a new stage tied to this additional item.
            from uuid import uuid4
            stages.append({
                "stage_id": f"stg_{uuid4().hex[:12]}",
                "stage_label": f"A{item_index + 1}",
                "stage_name": item.get("description") or "Additional Work",
                "amount": amount,
                "scheduled_amount": amount,
                "is_open": True,
                "is_addition": True,
                "claim_type": item.get("claim_type") or "claimable",
                "linked_additional_index": item_index,
                "payment_requests": [],
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        else:
            stages[linked_idx]["is_open"] = True
            # Keep amount in sync in case Planning updated rate/qty afterward
            stages[linked_idx]["amount"] = amount
            stages[linked_idx]["scheduled_amount"] = amount
    else:  # LOCKING → keep stage but mark it closed so SE can't raise RAB
        if linked_idx is not None:
            stages[linked_idx]["is_open"] = False

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"additional_work": items, "stages": stages, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"message": f"Additional item {'locked' if new_state else 'unlocked'}", "is_locked": new_state}


@router.delete("/projects/{project_id}/work-orders/{work_order_id}/additional/{item_index}")
async def delete_additional_item(
    project_id: str,
    work_order_id: str,
    item_index: int,
    user: User = Depends(get_current_user),
):
    """Delete a single additional_work item. Also removes its linked auto-stage."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Not authorised")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    items = wo.get("additional_work") or []
    if item_index < 0 or item_index >= len(items):
        raise HTTPException(status_code=404, detail="Item not found")
    deleted = items.pop(item_index)
    deleted_section_id = deleted.get("section_id")
    # Remove linked auto-stage; shift linked_additional_index on remaining stages.
    stages = wo.get("stages") or []
    new_stages = []
    for st in stages:
        lai = st.get("linked_additional_index")
        if lai == item_index:
            continue  # drop linked stage
        if isinstance(lai, int) and lai > item_index:
            st["linked_additional_index"] = lai - 1
        new_stages.append(st)
    new_total = sum(float(i.get("total") or 0) for i in items)
    scope_total = float(wo.get("scope_total") or 0)
    deduction_total = float(wo.get("deduction_total") or 0)
    wo["additional_work"] = items
    wo["stages"] = new_stages
    if deleted_section_id:
        new_stages = _sync_section_stage(wo, deleted_section_id)
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {
            "additional_work": items,
            "stages": new_stages,
            "additional_total": round(new_total, 2),
            "total_value": round(scope_total + new_total - deduction_total, 2),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"message": "Item deleted"}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/additional/{item_index}")
async def edit_additional_item(
    project_id: str,
    work_order_id: str,
    item_index: int,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Edit a single additional_work item's description / unit / quantity / unit_rate."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.CRE]:
        raise HTTPException(status_code=403, detail="Not authorised")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    items = wo.get("additional_work") or []
    if item_index < 0 or item_index >= len(items):
        raise HTTPException(status_code=404, detail="Item not found")
    it = items[item_index]
    if "description" in data:
        desc = (data.get("description") or "").strip()
        if not desc:
            raise HTTPException(status_code=400, detail="Description cannot be empty")
        it["description"] = desc
    if "unit" in data:
        it["unit"] = data.get("unit") or "nos"
    if "quantity" in data:
        try: it["quantity"] = float(data.get("quantity") or 0)
        except (ValueError, TypeError): raise HTTPException(status_code=400, detail="Invalid quantity")
    if "unit_rate" in data:
        try: it["unit_rate"] = float(data.get("unit_rate") or 0)
        except (ValueError, TypeError): raise HTTPException(status_code=400, detail="Invalid rate")
    it["total"] = round(float(it.get("quantity") or 0) * float(it.get("unit_rate") or 0), 2)
    # Sync linked auto-stage amount (legacy per-item path; section-level sync runs below).
    stages = wo.get("stages") or []
    for st in stages:
        if st.get("linked_additional_index") == item_index:
            st["amount"] = it["total"]
            st["scheduled_amount"] = it["total"]
            if it.get("description"):
                st["stage_name"] = it["description"]
    new_total = sum(float(i.get("total") or 0) for i in items)
    scope_total = float(wo.get("scope_total") or 0)
    deduction_total = float(wo.get("deduction_total") or 0)
    wo["additional_work"] = items
    wo["stages"] = stages
    # Refresh the section's auto-stage amount when this item belongs to a section.
    if it.get("section_id"):
        stages = _sync_section_stage(wo, it["section_id"])
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {
            "additional_work": items,
            "stages": stages,
            "additional_total": round(new_total, 2),
            "total_value": round(scope_total + new_total - deduction_total, 2),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"message": "Item updated", "item": it}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/multi-stage-request-payment")
async def create_multi_stage_rab(
    project_id: str,
    work_order_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """Create a single RAB that spans multiple stages of the same work order.

    Body:
        allocations: [{ stage_id, amount }]    — required, ≥ 1 entry
        notes, from_date, to_date, excess_dlr_reason — optional

    Behaviour:
        • One `rab_number` (project-wide sequence) + one `rab_group_id` are
          generated and shared across every created payment_request.
        • Each allocation row becomes its own payment_request inside the
          corresponding stage's `payment_requests` array — preserving the
          per-stage balance accounting + cashbook posting later.
        • PM / QC / Planning approval cascades across siblings (see
          `_find_pr_and_update`), so the multi-stage RAB feels like a single
          bill from the contractor's perspective.
    """
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Site Engineer / Sr. Site Engineer / Super Admin can raise a RAB")
    allocations = data.get("allocations") or []
    if not isinstance(allocations, list) or not allocations:
        raise HTTPException(status_code=400, detail="`allocations` must be a non-empty list")

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    # Validate per-stage balance + open status
    stage_by_id = {s.get("stage_id"): s for s in (wo.get("stages") or [])}
    cleaned = []
    for alloc in allocations:
        sid = alloc.get("stage_id")
        amt = float(alloc.get("amount") or 0)
        if not sid or amt <= 0:
            continue
        st = stage_by_id.get(sid)
        if not st:
            raise HTTPException(status_code=404, detail=f"Stage {sid} not found in work order")
        if not st.get("is_open"):
            raise HTTPException(status_code=400, detail=f"Stage '{st.get('name')}' is not yet opened by Planning")
        released = sum(p.get("approved_amount", 0) for p in (st.get("payment_requests") or []) if p.get("status") == "approved")
        pending = sum(p.get("amount", 0) for p in (st.get("payment_requests") or []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
        balance = (st.get("amount") or 0) - released - pending
        if amt > balance + 0.01:
            raise HTTPException(status_code=400, detail=f"'{st.get('name')}': ₹{amt:,.0f} exceeds remaining balance ₹{balance:,.0f}")
        cleaned.append((sid, amt))
    if not cleaned:
        raise HTTPException(status_code=400, detail="No valid allocation rows after validation")

    # Generate ONE rab_number for the entire group (per-vendor distinct counter)
    # Scope to ACTIVE WOs only — soft-deleted WOs do not contribute counts.
    current_contractor_id = wo.get("contractor_id")
    vendor_query = {"project_id": project_id, "is_active": {"$ne": False}}
    if current_contractor_id:
        vendor_query["contractor_id"] = current_contractor_id
    all_wos_for_count = await db.project_work_orders.find(
        vendor_query,
        {"_id": 0, "stages": 1},
    ).to_list(1000)
    existing_rabs = set()
    for w in all_wos_for_count:
        for st in (w.get("stages") or []):
            for p in (st.get("payment_requests") or []):
                if p.get("rab_number"):
                    existing_rabs.add(p["rab_number"])
    rab_count = len(existing_rabs) + 1
    rab_number = f"RAB-{rab_count:02d}"

    import uuid as _uuid
    now = datetime.now(timezone.utc).isoformat()
    rab_group_id = f"rg_{_uuid.uuid4().hex[:10]}"
    notes = data.get("notes", "")
    from_date = data.get("from_date") or None
    to_date = data.get("to_date") or None
    excess_dlr_reason = (data.get("excess_dlr_reason") or "").strip() or None

    created_request_ids = []
    for sid, amt in cleaned:
        st = stage_by_id[sid]
        pr = {
            "request_id": f"pr_{_uuid.uuid4().hex[:8]}",
            "rab_number": rab_number,
            "rab_group_id": rab_group_id,
            "amount": amt,
            "status": "requested",
            "requested_by": user.user_id,
            "requested_by_name": user.name,
            "requested_at": now,
            "pm_approved_by": None, "pm_approved_by_name": None, "pm_approved_at": None, "pm_notes": None,
            "qc_approved_by": None, "qc_approved_by_name": None, "qc_approved_at": None, "qc_notes": None,
            "planning_approved_by": None, "planning_approved_by_name": None, "planning_approved_at": None,
            "rejected_by_role": None, "rejected_by_name": None, "rejection_reason": None, "rejected_at": None,
            "notes": notes,
            "from_date": from_date,
            "to_date": to_date,
            "excess_dlr_reason": excess_dlr_reason,
        }
        st.setdefault("payment_requests", []).append(pr)
        # Refresh per-stage counters
        st["amount_released"] = sum(p.get("approved_amount", 0) for p in st["payment_requests"] if p.get("status") == "approved")
        st["amount_pending"] = sum(p.get("amount", 0) for p in st["payment_requests"] if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
        if st.get("status") == "pending":
            st["status"] = "in_progress"
            st["stage_status"] = "in_progress"
        created_request_ids.append(pr["request_id"])

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )

    # Notify PM team — single notification for the grouped RAB
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
    total_amt = sum(a for _, a in cleaned)
    pm_users = await db.users.find({**holding([UserRole.PROJECT_MANAGER.value, UserRole.SUPER_ADMIN.value]), "is_active": {"$ne": False}}, {"_id": 0, "user_id": 1}).to_list(20)
    for pu in pm_users:
        try:
            notif = Notification(
                user_id=pu.get("user_id"),
                title=f"New {rab_number} — Multi-Stage Payment Request",
                message=f"₹{total_amt:,.0f} across {len(cleaned)} stages for {wo.get('contractor_name', '')} in {(project or {}).get('name', '')}",
                link="/pm-dashboard",
            )
            nd = notif.model_dump()
            nd["created_at"] = nd["created_at"].isoformat()
            await db.notifications.insert_one(nd)
        except Exception:
            pass

    return {
        "message": "Multi-stage RAB submitted",
        "rab_number": rab_number,
        "rab_group_id": rab_group_id,
        "request_ids": created_request_ids,
        "total_amount": total_amt,
        "stages": len(cleaned),
    }


@router.get("/planning-head/workorder-approvals")
async def list_workorder_internal_approvals(user: User = Depends(get_current_user)):
    """Read-only status view (Planning Dashboard > Approvals > Internal tab):
    every Work Order with a locked Additional Work item still awaiting
    Planning's unlock decision. RAB (stage payment request) bills are
    intentionally excluded — every stage payment request carries a RAB
    number the moment it's raised, and this view is scoped to what's
    specifically pending with Planning, not the full SE -> PM -> QC ->
    Planning -> Accountant payment chain. No actions here — Planning unlocks
    from the Work Order's own page; this is purely a cross-project "what's
    stuck" view.
    """
    if user.role not in [UserRole.PLANNING, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can access this")

    wos = await db.project_work_orders.find({}, {"_id": 0}).to_list(5000)
    project_ids = {w.get("project_id") for w in wos if w.get("project_id")}
    # "Live" = same definition Planning's own All Projects list uses: handed
    # over from CRE (sent_to_planning_at set), in a real pipeline status, not
    # archived, not soft-deleted. Excludes demo/draft/onboarding-test and
    # deleted projects that never went through the real CRE -> Planning
    # handover but still have leftover work orders.
    projects = await db.projects.find(
        {
            "project_id": {"$in": list(project_ids)},
            "sent_to_planning_at": {"$exists": True, "$ne": None},
            "planning_status": {"$in": ["new", "active", "delivered"]},
            "$and": [
                {"$or": [{"is_archived": {"$exists": False}}, {"is_archived": False}]},
                {"$or": [{"is_deleted": {"$exists": False}}, {"is_deleted": False}]},
            ],
        },
        {"_id": 0, "project_id": 1, "name": 1, "team": 1, "assigned_planning_person_id": 1},
    ).to_list(len(project_ids) or 1)
    project_map = {p["project_id"]: p.get("name") for p in projects}
    team_map = {p["project_id"]: (p.get("team") or {}) for p in projects}
    planning_person_map = {p["project_id"]: p.get("assigned_planning_person_id") for p in projects}

    # PM/QC/Planning Person are assigned per-project (team.project_manager /
    # team.qc / assigned_planning_person_id) — resolve the actual person so
    # "Pending With" can show a name, not just a role. The "Planning" stage
    # can ALSO be actioned by any Planning Head (role=planning, no per-
    # project assignment exists for that role) — when this project has a
    # specifically assigned Planning Person, name that person and label it
    # "Planning Person" instead of the ambiguous shared "Planning" label so
    # it's clear who's actually on the hook. Accountant has no per-project
    # assignment either, so it stays a plain role label.
    resolvable_user_ids = {
        t.get("project_manager") for t in team_map.values() if t.get("project_manager")
    } | {
        t.get("qc") for t in team_map.values() if t.get("qc")
    } | {
        pid for pid in planning_person_map.values() if pid
    }
    user_name_map = {}
    if resolvable_user_ids:
        user_docs = await db.users.find(
            {"user_id": {"$in": list(resolvable_user_ids)}}, {"_id": 0, "user_id": 1, "name": 1}
        ).to_list(len(resolvable_user_ids))
        user_name_map = {u["user_id"]: u.get("name") for u in user_docs}

    def _pending_with(role, team, planning_person_id):
        """Returns (label, name) — label overrides the raw role name when we
        can be more specific (e.g. "Planning Person" instead of "Planning")."""
        if role == "PM":
            return "PM", user_name_map.get(team.get("project_manager"))
        if role == "QC":
            return "QC", user_name_map.get(team.get("qc"))
        if role == "Planning":
            pp_name = user_name_map.get(planning_person_id)
            if pp_name:
                return "Planning Person", pp_name
            return "Planning Head", None
        return role, None

    rows = []
    for wo in wos:
        if wo.get("project_id") not in project_map:
            continue  # not a live Planning project — skip (demo/draft/archived)
        team = team_map.get(wo.get("project_id"), {})
        planning_person_id = planning_person_map.get(wo.get("project_id"))
        # RAB (stage payment request) rows intentionally excluded here — see
        # docstring above. Only locked Additional Work items (still awaiting
        # Planning's unlock) are surfaced.
        pending_items = []
        for item in (wo.get("additional_work") or []):
            if item.get("is_locked") is False:
                continue  # already unlocked — no longer "pending" anything
            label, name = _pending_with("Planning", team, planning_person_id)
            pending_items.append({
                "kind": "additional_work",
                "stage_name": item.get("description") or "Additional Work",
                "amount": round(float(item.get("quantity") or 0) * float(item.get("unit_rate") or 0), 2),
                "status": "locked",
                "pending_with": label,
                "pending_with_name": name,
                "requested_at": None,
                "requested_by_name": None,
                "rab_number": None,
            })
        if not pending_items:
            continue
        rows.append({
            "work_order_id": wo.get("work_order_id"),
            "work_order_number": wo.get("work_order_number") or wo.get("work_order_id"),
            "project_id": wo.get("project_id"),
            "project_name": project_map.get(wo.get("project_id"), ""),
            "contractor_name": wo.get("contractor_name") or "",
            "contract_total": float(wo.get("total_amount") or wo.get("amount") or 0),
            "pending_count": len(pending_items),
            "pending_items": pending_items,
            "oldest_pending_with": pending_items[0]["pending_with"],
            "oldest_pending_with_name": pending_items[0]["pending_with_name"],
            "oldest_pending_since": pending_items[0]["requested_at"],
        })
    rows.sort(key=lambda r: str(r.get("oldest_pending_since") or ""))
    return rows


@router.get("/projects/{project_id}/work-orders/{work_order_id}/rab-chain")
async def wo_rab_chain(project_id: str, work_order_id: str, user: User = Depends(get_current_user)):
    """Return the full RAB ladder for a work order so the View popup can show:
       header   – vendor / WO / contract total + balance overall
       per RAB  – number, stage name, requested + released amount, status,
                  full approval timeline (SE → PM → QC → Planning → Accountant)
                  and the running closing balance AFTER that RAB cleared.

    Includes ALL payment_requests across every stage of the WO, sorted by
    requested_at so the chronological RAB-01, RAB-02, ... ladder is intact.
    """
    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"_id": 0},
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})

    # Walk every stage's payment_requests and flatten with stage context
    flat = []
    for stg in (wo.get("stages") or []):
        stage_name = stg.get("name") or stg.get("stage_name") or stg.get("title") or "Stage"
        stage_amount = float(stg.get("amount") or 0)
        for pr in (stg.get("payment_requests") or []):
            flat.append({
                "stage_id": stg.get("stage_id"),
                "stage_name": stage_name,
                "stage_amount": stage_amount,
                **pr,
            })

    # Sort chronologically — the rab_number suffix matches insertion order.
    def _sort_key(r):
        return str(r.get("requested_at") or "")
    flat.sort(key=_sort_key)

    contract_total = float(wo.get("total_amount") or wo.get("amount") or sum(
        float(s.get("amount") or 0) for s in (wo.get("stages") or [])
    ))

    # Display numbering rule (user spec):
    #   • Approved RABs are numbered RAB-01, RAB-02, ... in release order.
    #   • Rejected RABs are NOT counted (they don't take a number).
    #   • Pending / in-flight RABs occupy the NEXT slot AFTER the last approved
    #     one in chronological request order (so if the user sees RAB-01 paid
    #     and a new request goes in, that request shows as RAB-02 — and if a
    #     later RAB-02 gets rejected, the queue shifts up automatically).
    REJECTED_STATES = {"rejected", "accountant_rejected", "se_rework_rejected"}

    # Group multi-stage RABs that share a `rab_group_id` (raised via the
    # /multi-stage-request-payment endpoint) so the SE Total RAB's / PM
    # dashboard show them as a SINGLE bill row instead of one per stage.
    # Singletons (no rab_group_id) keep one-row-per-payment_request behaviour.
    groups = []  # ordered: list of dicts {key, members:[flat rows]}
    group_index = {}
    for r in flat:
        gid = r.get("rab_group_id") or f"_single_{r.get('request_id')}"
        if gid in group_index:
            groups[group_index[gid]]["members"].append(r)
        else:
            group_index[gid] = len(groups)
            groups.append({"key": gid, "members": [r]})

    rabs = []
    cumulative_released = 0.0
    # Per-stage running total of what's actually been released so far —
    # mirrors `cumulative_released` but tracked per stage_id so each row in
    # a multi-stage RAB's breakdown can show its own Stage Total / Released /
    # Balance instead of just the combined bill-level figures.
    stage_cumulative_released = {}
    next_number = 0  # incremented for every non-rejected RAB GROUP
    for grp in groups:
        members = grp["members"]
        primary = members[0]
        status = primary.get("status") or "requested"
        # Aggregate amounts across all members of this RAB
        requested = sum(float(m.get("amount") or 0) for m in members)
        released = sum(float(m.get("approved_amount") or 0) for m in members)
        if status == "approved":
            cumulative_released += released
            for m in members:
                sid = m.get("stage_id")
                stage_cumulative_released[sid] = stage_cumulative_released.get(sid, 0.0) + float(m.get("approved_amount") or 0)
        closing_balance = contract_total - cumulative_released
        if status in REJECTED_STATES:
            display_rab = "—"
        else:
            next_number += 1
            # Prefer the project-wide stored rab_number (set when the RAB was
            # raised) so SE Total RAB's and PM Dashboard show the SAME number
            # for the same bill. Fall back to chronological numbering only
            # for legacy rows that never got a stored number.
            display_rab = primary.get("rab_number") or f"RAB-{next_number:02d}"

        is_multi = len(members) > 1
        # Combined stage label for display + per-stage breakdown payload
        if is_multi:
            stage_names_list = [m.get("stage_name") or "Stage" for m in members]
            stage_label = " + ".join(stage_names_list)
        else:
            stage_label = primary.get("stage_name")

        stage_breakdown = [
            {
                "stage_id": m.get("stage_id"),
                "stage_name": m.get("stage_name"),
                "request_id": m.get("request_id"),
                "stage_amount": float(m.get("stage_amount") or 0),
                "requested_amount": float(m.get("amount") or 0),
                "approved_amount": float(m.get("approved_amount") or 0),
                "stage_balance": max(0.0, float(m.get("stage_amount") or 0) - stage_cumulative_released.get(m.get("stage_id"), 0.0)),
                "status": m.get("status"),
            }
            for m in members
        ]

        rabs.append({
            "request_id": primary.get("request_id"),
            "request_ids": [m.get("request_id") for m in members],
            "rab_number": display_rab,
            "stored_rab_number": primary.get("rab_number") or "",
            "rab_group_id": primary.get("rab_group_id"),
            "is_multi_stage": is_multi,
            "stage_breakdown": stage_breakdown,
            "stage_id": primary.get("stage_id"),
            "stage_name": stage_label,
            "stage_amount": primary.get("stage_amount"),
            "requested_amount": requested,
            "approved_amount": released,
            "status": status,
            "notes": primary.get("notes") or "",
            "dlr_summary": primary.get("dlr_summary") or "",
            "rejection_reason": primary.get("rejection_reason"),
            "rejected_by_role": primary.get("rejected_by_role"),
            "rejected_by_name": primary.get("rejected_by_name"),
            "rejected_at": primary.get("rejected_at"),
            "se_exceeds_balance": primary.get("se_exceeds_balance", False),
            "from_date": primary.get("from_date"),
            "to_date": primary.get("to_date"),
            "excess_dlr_reason": primary.get("excess_dlr_reason"),
            "timeline": [
                {"role": "Site Engineer", "name": primary.get("requested_by_name"), "at": primary.get("requested_at"), "notes": primary.get("notes") or ""},
                {"role": "PM",            "name": primary.get("pm_approved_by_name"), "at": primary.get("pm_approved_at"), "notes": primary.get("pm_notes") or ""},
                {"role": "QC",            "name": primary.get("qc_approved_by_name"), "at": primary.get("qc_approved_at"), "notes": primary.get("qc_notes") or ""},
                {"role": "Planning",      "name": primary.get("planning_approved_by_name"), "at": primary.get("planning_approved_at"), "notes": primary.get("planning_notes") or ""},
                {"role": "Accountant",    "name": primary.get("released_by_name") or primary.get("accountant_approved_by_name"), "at": primary.get("released_at") or primary.get("accountant_approved_at"), "notes": primary.get("release_notes") or ""},
            ],
            "released_at": primary.get("released_at"),
            "cumulative_released_after": round(cumulative_released, 2),
            "closing_balance_after": round(closing_balance, 2),
        })

    return {
        "project_id": project_id,
        "project_name": (project or {}).get("name", ""),
        "work_order_id": work_order_id,
        "work_order_number": wo.get("work_order_number") or "",
        "contractor_id": wo.get("contractor_id"),
        "contractor_name": wo.get("contractor_name") or "",
        "scope_of_work": wo.get("scope_of_work") or wo.get("description") or "",
        "contract_total": round(contract_total, 2),
        "total_released": round(cumulative_released, 2),
        "balance_after_all": round(contract_total - cumulative_released, 2),
        "rab_count": len(rabs),
        "rabs": rabs,
    }



@router.get("/projects/{project_id}/work-orders/{work_order_id}/rabs/{request_id}/pdf")
async def wo_rab_pdf(project_id: str, work_order_id: str, request_id: str, user: User = Depends(get_current_user)):
    """Generate a single-page Running Account Bill PDF for the given RAB.

    Pulls the WO + the specific RAB by request_id, walks the WO once to
    compute the running closing balance up to and including this RAB, and
    builds a PDF with header (vendor/WO/contract totals), the current RAB
    block (stage, requested/released, closing balance), and the approval
    trail (SE → PM → QC → Planning → Accountant timestamps + signatures).
    """
    from fpdf import FPDF
    from fastapi.responses import StreamingResponse
    from io import BytesIO

    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"_id": 0},
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})

    # Flatten & sort so we can compute running balance up to THIS RAB
    flat = []
    for stg in (wo.get("stages") or []):
        for pr in (stg.get("payment_requests") or []):
            flat.append({"stage_name": stg.get("stage_name") or "Stage", "stage_amount": float(stg.get("amount") or 0), **pr})
    flat.sort(key=lambda r: str(r.get("requested_at") or ""))

    REJECTED_STATES = {"rejected", "accountant_rejected", "se_rework_rejected"}
    target = None
    target_index = None
    cumulative = 0.0
    next_number = 0
    for r in flat:
        status = r.get("status") or "requested"
        if status == "approved":
            cumulative += float(r.get("approved_amount") or 0)
        if status not in REJECTED_STATES:
            next_number += 1
            this_number = next_number
        else:
            this_number = None
        if r.get("request_id") == request_id:
            target = r
            target_index = this_number or 0
            target_cumulative = cumulative
            break
    if not target:
        raise HTTPException(status_code=404, detail="RAB not found")

    contract_total = float(wo.get("total_amount") or wo.get("amount") or sum(float(s.get("amount") or 0) for s in (wo.get("stages") or [])))
    closing = contract_total - target_cumulative

    def _fmt_inr(n):
        return f"INR {float(n or 0):,.0f}"

    def _fmt_dt(iso):
        if not iso:
            return "-"
        try:
            return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %b %Y %H:%M")
        except Exception:
            return str(iso)[:10]

    def _pdf_safe(s):
        """Helvetica (fpdf2's core font) only supports Latin-1. Names/notes
        typed on-site often carry smart quotes, em-dashes, emoji, or non-Latin
        script — any of which raises FPDFUnicodeEncodingException and 500s
        the whole download. Normalize common smart punctuation to ASCII, then
        drop anything else outside Latin-1 instead of crashing.
        """
        if not s:
            return s
        s = str(s)
        for bad, good in {
            "‘": "'", "’": "'", "“": '"', "”": '"',
            "–": "-", "—": "-", "…": "...", " ": " ",
        }.items():
            s = s.replace(bad, good)
        return s.encode("latin-1", errors="ignore").decode("latin-1")

    pdf = FPDF(format="A4", unit="mm")
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    rab_no = f"RAB-{target_index:02d}"
    # Header band
    pdf.set_fill_color(96, 39, 176)  # violet
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 12, f"Running Account Bill - {rab_no}", ln=1, fill=True, align="C")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(2)

    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, f"Project: {_pdf_safe((project or {}).get('name', '-'))}", ln=1)
    pdf.cell(0, 5, f"Work Order: {_pdf_safe(wo.get('work_order_number') or work_order_id)}", ln=1)
    pdf.cell(0, 5, f"Vendor: {_pdf_safe(wo.get('contractor_name', '-'))}", ln=1)
    pdf.cell(0, 5, f"Scope: {_pdf_safe((wo.get('scope_of_work') or wo.get('description') or '-'))[:120]}", ln=1)
    pdf.ln(2)

    # Contract summary tile
    pdf.set_fill_color(243, 244, 246)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(60, 7, "Contract Total", fill=True, border=1)
    pdf.cell(45, 7, "Released So Far", fill=True, border=1)
    pdf.cell(45, 7, "Balance After This RAB", fill=True, border=1, ln=1)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(60, 8, _fmt_inr(contract_total), border=1)
    pdf.cell(45, 8, _fmt_inr(target_cumulative), border=1)
    pdf.cell(45, 8, _fmt_inr(closing), border=1, ln=1)
    pdf.ln(4)

    # RAB block
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, f"{rab_no} - {_pdf_safe(target.get('stage_name', '-'))}", ln=1)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(50, 6, "Stage Amount", border=1)
    pdf.cell(50, 6, _fmt_inr(target.get('stage_amount')), border=1, ln=1)
    pdf.cell(50, 6, "Requested", border=1)
    pdf.cell(50, 6, _fmt_inr(target.get('amount')), border=1, ln=1)
    pdf.cell(50, 6, "Released", border=1)
    pdf.cell(50, 6, _fmt_inr(target.get('approved_amount')) if target.get('status') == 'approved' else 'Pending', border=1, ln=1)
    pdf.cell(50, 6, "Closing Balance (after this RAB)", border=1)
    pdf.cell(50, 6, _fmt_inr(closing), border=1, ln=1)
    if target.get("notes"):
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(0, 5, f"Notes: {_pdf_safe(target.get('notes'))}")
    pdf.ln(3)

    # Billing window + DLR rollup section. Mirrors the on-screen RAB popup
    # so the printed bill carries the same audit context (DLR cost, RAB
    # amount, variance and the SE-entered excess reason if any).
    from_d = target.get("from_date")
    to_d = target.get("to_date")
    if from_d or to_d:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "Billing Window & DLR", ln=1)
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(50, 6, "From Date", border=1)
        pdf.cell(50, 6, _fmt_dt(from_d) if from_d else "-", border=1)
        pdf.cell(50, 6, "To Date", border=1)
        pdf.cell(45, 6, _fmt_dt(to_d) if to_d else "-", border=1, ln=1)

        # Roll the DLRs up server-side so the PDF doesn't depend on the
        # frontend having fetched them. Same filter as /dlrs-for-rab.
        dlr_total = 0.0
        try:
            if from_d and to_d:
                dlr_cursor = db.daily_labour_reports.find({
                    "project_id": project_id,
                    "date": {"$gte": from_d, "$lte": to_d},
                    "$or": [
                        {"work_order_id": work_order_id},
                        {"work_order_id": None},
                        {"work_order_id": {"$exists": False}},
                    ],
                }, {"_id": 0, "total_cost": 1, "entries": 1})
                async for d in dlr_cursor:
                    stored = float(d.get("total_cost") or 0)
                    if stored:
                        dlr_total += stored
                    else:
                        for e in (d.get("entries") or []):
                            dlr_total += int(e.get("count") or 0) * float(e.get("rate") or 0)
        except Exception as e:
            logger.error(f"PDF DLR rollup failed: {e}")
            dlr_total = 0.0

        released_amt = float(target.get("approved_amount") or target.get("amount") or 0)
        variance = released_amt - dlr_total
        pdf.cell(50, 6, "Released / Requested", border=1)
        pdf.cell(50, 6, _fmt_inr(released_amt), border=1)
        pdf.cell(50, 6, "DLR Total", border=1)
        pdf.cell(45, 6, _fmt_inr(dlr_total), border=1, ln=1)

        label = "Excess (over DLR)" if variance > 0 else ("Short of DLR" if variance < 0 else "Match")
        pdf.cell(50, 6, label, border=1)
        pdf.cell(145, 6, _fmt_inr(abs(variance)), border=1, ln=1)

        excess_reason = (target.get("excess_dlr_reason") or "").strip()
        if excess_reason:
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(0, 6, "Excess / Variance Reason:", ln=1)
            pdf.set_font("Helvetica", "I", 9)
            pdf.multi_cell(0, 5, _pdf_safe(excess_reason))
        pdf.ln(3)

    # Approval trail
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "Approval Trail", ln=1)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(243, 244, 246)
    pdf.cell(35, 6, "Role", fill=True, border=1)
    pdf.cell(60, 6, "Name", fill=True, border=1)
    pdf.cell(50, 6, "Approved At", fill=True, border=1)
    pdf.cell(45, 6, "Signature", fill=True, border=1, ln=1)
    pdf.set_font("Helvetica", "", 8)
    trail = [
        ("Site Engineer", target.get("requested_by_name"),       target.get("requested_at")),
        ("PM",            target.get("pm_approved_by_name"),      target.get("pm_approved_at")),
        ("QC",            target.get("qc_approved_by_name"),      target.get("qc_approved_at")),
        ("Planning",      target.get("planning_approved_by_name"),target.get("planning_approved_at")),
        ("Accountant",    target.get("released_by_name") or target.get("accountant_approved_by_name"), target.get("released_at") or target.get("accountant_approved_at")),
    ]
    for role_name, person, at in trail:
        person = _pdf_safe(person)
        pdf.cell(35, 7, role_name, border=1)
        pdf.cell(60, 7, person or "-", border=1)
        pdf.cell(50, 7, _fmt_dt(at), border=1)
        # Signature column: short stylised name as auto-signature when approved.
        if person and at:
            pdf.set_font("Helvetica", "I", 9)
            pdf.cell(45, 7, f"/{person.split()[0][:12]}/", border=1, ln=1)
            pdf.set_font("Helvetica", "", 8)
        else:
            pdf.cell(45, 7, "Pending", border=1, ln=1)

    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 7)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 4, f"Generated on {datetime.now(timezone.utc).strftime('%d %b %Y %H:%M UTC')} by {_pdf_safe(user.name)}", ln=1, align="R")

    # Stream out
    buf = BytesIO()
    pdf.output(buf)
    buf.seek(0)
    # Content-Disposition header values must be Latin-1 encodable — sanitize
    # the vendor name here too (separately from the PDF body) so a non-Latin
    # contractor name doesn't crash the response instead of the PDF itself.
    safe_vendor = (_pdf_safe(wo.get('contractor_name')) or 'vendor').replace(' ', '_')
    filename = f"{rab_no}_{safe_vendor}.pdf"
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/finish")
async def wo_finish_stage(project_id: str, work_order_id: str, stage_id: str, data: dict, user: User = Depends(get_current_user)):
    """Site Engineer marks a stage's WORK as complete with remarks.

    The stage moves to a "finished" state ONLY when BOTH conditions are true:
      - work_complete = true (this endpoint sets it)
      - released amount >= stage.amount (payment fully done)

    If only payment is done → bucket = "Payment Done · Work Pending"
    If only work_complete → bucket = "Work Done · Payment Pending"
    Both true → bucket = "Finished"
    """
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Site Engineers can mark stages complete")
    
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    now = datetime.now(timezone.utc).isoformat()
    remarks = (data.get("remarks") or "").strip()
    if not remarks:
        raise HTTPException(status_code=400, detail="Work-complete remarks are required")
    
    updated = False
    new_status = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            # Check for pending payment requests — these block finish until they're released or rejected.
            pending_prs = [pr for pr in stage.get("payment_requests", []) if pr.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"]]
            if pending_prs:
                raise HTTPException(status_code=400, detail=f"Cannot mark complete — {len(pending_prs)} payment request(s) still pending Planning/Accountant action")

            # Mark work complete (independent of payment)
            stage["work_complete"] = True
            stage["work_complete_at"] = now
            stage["work_complete_by"] = user.user_id
            stage["work_complete_by_name"] = user.name
            stage["work_complete_remarks"] = remarks

            # Compute payment-done flag
            released = sum(pr.get("approved_amount", 0) for pr in stage.get("payment_requests", []) if pr.get("status") == "approved")
            stage_amount = float(stage.get("amount") or 0)
            payment_done = stage_amount > 0 and released >= stage_amount

            if payment_done:
                stage["stage_status"] = "finished"
                stage["status"] = "completed"
                stage["finished_at"] = now
                stage["finished_remarks"] = remarks
                stage["finished_by"] = user.user_id
                new_status = "finished"
            else:
                # Work done but balance still owed — stage stays "open" so the SE/Accountant
                # can release the balance, while the work-complete flags drive bucketing.
                new_status = "work_done_pending_payment"
            updated = True
            break
    
    if not updated:
        raise HTTPException(status_code=404, detail="Stage not found")
    
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )
    return {"message": "Stage work marked complete", "status": new_status}


@router.get("/planning/labour-stage-requests")
async def planning_labour_stage_requests(status: str = "new", user: User = Depends(get_current_user)):
    """Planning queue: list all WO stage payment requests grouped by status.
    status values:
      - 'new'      → qc_approved (QC has cleared it, awaiting Planning's final approval)
      - 'forwarded'→ planning_approved (already forwarded to Accountant)
      - 'all'      → every non-finalised request in Planning's purview
    """
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    target_statuses = {
        "new": ["qc_approved"],
        "forwarded": ["planning_approved"],
        "all": ["qc_approved", "planning_approved"],
    }.get(status, ["qc_approved"])

    # Pull all active work orders that have at least one matching payment request
    work_orders = await db.project_work_orders.find(
        {"is_active": {"$ne": False}, "stages.payment_requests.status": {"$in": target_statuses}},
        {"_id": 0}
    ).to_list(500)

    # Build flat list of requests
    project_ids = list({wo.get("project_id") for wo in work_orders if wo.get("project_id")})
    projects = {p["project_id"]: p for p in await db.projects.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "name": 1, "team": 1}
    ).to_list(500)}

    # Resolve site-engineer names from team
    engineer_ids = []
    for p in projects.values():
        team = p.get("team") or {}
        for k in ("site_engineer", "sr_site_engineer"):
            if team.get(k):
                engineer_ids.append(team[k])
    user_lookup = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": engineer_ids}}, {"_id": 0, "user_id": 1, "name": 1}
    ).to_list(500)} if engineer_ids else {}

    out = []
    for wo in work_orders:
        proj = projects.get(wo.get("project_id"), {})
        team = proj.get("team") or {}
        se_id = team.get("site_engineer") or team.get("sr_site_engineer")
        se_name = (user_lookup.get(se_id) or {}).get("name", "—")
        for stage in wo.get("stages", []):
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("status") not in target_statuses:
                    continue
                # Recompute summary so the popup is accurate
                released = sum(p.get("approved_amount", 0) for p in stage.get("payment_requests", []) if p.get("status") == "approved")
                pending = sum(p.get("amount", 0) for p in stage.get("payment_requests", []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
                stage_total = stage.get("amount", 0)
                carryover_ded = float(stage.get("carryover_deduction", 0))
                stage_idx_ = wo.get("stages", []).index(stage)
                next_stage_obj = wo["stages"][stage_idx_ + 1] if stage_idx_ + 1 < len(wo["stages"]) else None
                next_stage_capacity = 0
                if next_stage_obj:
                    ns_rel = sum(p.get("approved_amount", 0) for p in (next_stage_obj.get("payment_requests") or []) if p.get("status") == "approved")
                    next_stage_capacity = max(0, float(next_stage_obj.get("amount", 0)) - ns_rel - float(next_stage_obj.get("carryover_deduction", 0)))
                out.append({
                    "request_id": pr.get("request_id"),
                    "rab_number": pr.get("rab_number"),
                    "rab_group_id": pr.get("rab_group_id"),
                    "status": pr.get("status"),
                    "amount": pr.get("amount", 0),
                    "notes": pr.get("notes", ""),
                    "requested_at": pr.get("requested_at"),
                    "requested_by_name": pr.get("requested_by_name", se_name),
                    "site_engineer_name": se_name,
                    "project_id": wo.get("project_id"),
                    "project_name": proj.get("name") or wo.get("project_name", ""),
                    "work_order_id": wo.get("work_order_id"),
                    "contractor_id": wo.get("contractor_id"),
                    "contractor_name": wo.get("contractor_name", ""),
                    "contractor_type": wo.get("contractor_type", ""),
                    "stage_id": stage.get("stage_id"),
                    "stage_name": stage.get("name", ""),
                    "stage_amount": stage_total,
                    "stage_released": released,
                    "stage_pending": pending,
                    "stage_carryover_deduction": carryover_ded,
                    "stage_balance": max(0, stage_total - released - pending - carryover_ded + pr.get("amount", 0)),
                    "se_exceeds_balance": pr.get("se_exceeds_balance", False),
                    "se_balance_at_request": pr.get("se_balance_at_request", 0),
                    "next_stage_name": (next_stage_obj or {}).get("name"),
                    "next_stage_capacity": next_stage_capacity,
                    "wo_total_value": wo.get("total_value", 0),
                    "wo_paid_amount": wo.get("paid_amount", 0),
                })

    # Sort newest first
    out.sort(key=lambda r: r.get("requested_at") or "", reverse=True)
    return {"count": len(out), "requests": out}




# =====================================================================
# LABOUR PAYMENT REQUEST — MULTI-STEP APPROVAL CHAIN
#   SE raises → PM review → QC review → Planning review → Accountant pays
#   Reject at any step sends RAB back to the PREVIOUS approver (status field).
# =====================================================================
async def _list_labour_stage_requests(target_statuses: list):
    """Shared helper: returns a flat list of labour stage payment requests
    matching ANY of the supplied statuses with enriched project/contractor/SE
    context. Used by PM, QC, Planning, Accountant, and SE-rework queues so
    every role sees the same shape."""
    work_orders = await db.project_work_orders.find(
        {"is_active": {"$ne": False}, "stages.payment_requests.status": {"$in": target_statuses}},
        {"_id": 0}
    ).to_list(500)
    project_ids = list({wo.get("project_id") for wo in work_orders if wo.get("project_id")})
    projects = {p["project_id"]: p for p in await db.projects.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "name": 1, "team": 1}
    ).to_list(500)}
    engineer_ids = []
    for p in projects.values():
        team = p.get("team") or {}
        for k in ("site_engineer", "sr_site_engineer"):
            if team.get(k):
                engineer_ids.append(team[k])
    user_lookup = {u["user_id"]: u for u in await db.users.find(
        {"user_id": {"$in": engineer_ids}}, {"_id": 0, "user_id": 1, "name": 1}
    ).to_list(500)} if engineer_ids else {}
    out = []
    for wo in work_orders:
        proj = projects.get(wo.get("project_id"), {})
        team = proj.get("team") or {}
        se_id = team.get("site_engineer") or team.get("sr_site_engineer")
        se_name = (user_lookup.get(se_id) or {}).get("name", "—")
        for stage in wo.get("stages", []):
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("status") not in target_statuses:
                    continue
                released = sum(p.get("approved_amount", 0) for p in stage.get("payment_requests", []) if p.get("status") == "approved")
                pending = sum(p.get("amount", 0) for p in stage.get("payment_requests", []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
                stage_total = stage.get("amount", 0)
                carryover_ded = float(stage.get("carryover_deduction", 0))
                stage_idx_ = wo.get("stages", []).index(stage)
                next_stage_obj = wo["stages"][stage_idx_ + 1] if stage_idx_ + 1 < len(wo["stages"]) else None
                next_stage_capacity = 0
                if next_stage_obj:
                    ns_rel = sum(p.get("approved_amount", 0) for p in (next_stage_obj.get("payment_requests") or []) if p.get("status") == "approved")
                    next_stage_capacity = max(0, float(next_stage_obj.get("amount", 0)) - ns_rel - float(next_stage_obj.get("carryover_deduction", 0)))
                out.append({
                    "request_id": pr.get("request_id"),
                    "rab_number": pr.get("rab_number"),
                    "rab_group_id": pr.get("rab_group_id"),
                    "status": pr.get("status"),
                    "amount": pr.get("amount", 0),
                    "notes": pr.get("notes", ""),
                    "dlr_summary": pr.get("dlr_summary", ""),
                    "requested_at": pr.get("requested_at"),
                    "requested_by_name": pr.get("requested_by_name", se_name),
                    "site_engineer_name": se_name,
                    "pm_approved_by_name": pr.get("pm_approved_by_name"),
                    "pm_approved_at": pr.get("pm_approved_at"),
                    "pm_notes": pr.get("pm_notes"),
                    "qc_approved_by_name": pr.get("qc_approved_by_name"),
                    "qc_approved_at": pr.get("qc_approved_at"),
                    "qc_notes": pr.get("qc_notes"),
                    "planning_approved_by_name": pr.get("planning_approved_by_name"),
                    "planning_approved_at": pr.get("planning_approved_at"),
                    "planning_notes": pr.get("planning_notes"),
                    "rejected_by_role": pr.get("rejected_by_role"),
                    "rejected_by_name": pr.get("rejected_by_name"),
                    "rejection_reason": pr.get("rejection_reason"),
                    "rejected_at": pr.get("rejected_at"),
                    "project_id": wo.get("project_id"),
                    "project_name": proj.get("name") or wo.get("project_name", ""),
                    "work_order_id": wo.get("work_order_id"),
                    "contractor_id": wo.get("contractor_id"),
                    "contractor_name": wo.get("contractor_name", ""),
                    "contractor_type": wo.get("contractor_type", ""),
                    "stage_id": stage.get("stage_id"),
                    "stage_name": stage.get("name", ""),
                    "stage_amount": stage_total,
                    "stage_released": released,
                    "stage_pending": pending,
                    "stage_carryover_deduction": carryover_ded,
                    "stage_balance": max(0, stage_total - released - pending - carryover_ded + pr.get("amount", 0)),
                    "se_exceeds_balance": pr.get("se_exceeds_balance", False),
                    "se_balance_at_request": pr.get("se_balance_at_request", 0),
                    "next_stage_name": (next_stage_obj or {}).get("name"),
                    "next_stage_capacity": next_stage_capacity,
                    "wo_total_value": wo.get("total_value", 0),
                    "wo_paid_amount": wo.get("paid_amount", 0),
                })
    out.sort(key=lambda r: r.get("requested_at") or "", reverse=True)
    return out


async def _notify_users_by_role(roles: list, title: str, message: str, link: str):
    """Push a notification to every active user holding one of the given roles."""
    try:
        users = await db.users.find(
            {**holding(roles), "is_active": {"$ne": False}},
            {"_id": 0, "user_id": 1}
        ).to_list(50)
        for u in users:
            notif = Notification(
                user_id=u.get("user_id"),
                title=title,
                message=message,
                link=link,
            )
            notif_dict = notif.model_dump()
            notif_dict["created_at"] = notif_dict["created_at"].isoformat()
            await db.notifications.insert_one(notif_dict)
    except Exception:
        pass


@router.get("/pm/labour-stage-requests")
async def pm_labour_stage_requests(status: str = "new", user: User = Depends(get_current_user)):
    """PM queue. status:
      - new       → requested (SE just raised it)
      - forwarded → pm_approved (moved to QC)
      - all       → requested + pm_approved

    Feb 19 2026 — Scoped to projects where this PM is assigned
    (`team.project_manager` slot or legacy `assigned_pm`). Super Admin /
    General Manager still see everything.
    """
    if user.role not in [UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    target = {
        "new": ["requested"],
        "forwarded": ["pm_approved"],
        "all": ["requested", "pm_approved"],
    }.get(status, ["requested"])
    rows = await _list_labour_stage_requests(target)
    if user.role == UserRole.PROJECT_MANAGER:
        assigned = await db.projects.find(
            {"$or": [
                {"team.project_manager": user.user_id},
                {"team.associate_pm": user.user_id},
                {"assigned_pm": user.user_id},
            ]},
            {"_id": 0, "project_id": 1}
        ).to_list(None)
        allowed = {p["project_id"] for p in assigned if p.get("project_id")}
        rows = [r for r in rows if r.get("project_id") in allowed]
    return {"count": len(rows), "requests": rows}


@router.get("/qc/labour-stage-requests")
async def qc_labour_stage_requests(status: str = "new", user: User = Depends(get_current_user)):
    """QC queue. status:
      - new       → pm_approved (PM cleared, awaiting QC)
      - forwarded → qc_approved (moved to Planning)
      - all       → pm_approved + qc_approved
    """
    if user.role not in [UserRole.QUALITY_CHECK, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    target = {
        "new": ["pm_approved"],
        "forwarded": ["qc_approved"],
        "all": ["pm_approved", "qc_approved"],
    }.get(status, ["pm_approved"])
    rows = await _list_labour_stage_requests(target)
    return {"count": len(rows), "requests": rows}


@router.get("/qc/projects")
async def qc_assigned_projects(user: User = Depends(get_current_user)):
    """List projects assigned to the current QC user (or all for super_admin).
    Planning assigns QC via `team.qc` on the project doc."""
    if user.role not in [UserRole.QUALITY_CHECK, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    query = {"$or": [{"is_archived": {"$exists": False}}, {"is_archived": False}]}
    if user.role == UserRole.QUALITY_CHECK:
        query["team.qc"] = user.user_id
    projects = await db.projects.find(
        query,
        {"_id": 0, "project_id": 1, "name": 1, "client_name": 1, "client_phone": 1,
         "location": 1, "status": 1, "team": 1, "created_at": 1, "project_code": 1},
    ).sort("created_at", -1).to_list(500)
    return projects


@router.get("/site-engineer/labour-stage-requests")
async def se_labour_stage_requests(status: str = "rework", user: User = Depends(get_current_user)):
    """Site Engineer queue. status:
      - rework  → se_rework (PM rejected, needs SE re-submission)
      - mine    → every non-approved request the SE submitted
    """
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    target = {
        "rework": ["se_rework"],
        "mine": ["se_rework", "requested", "pm_approved", "qc_approved", "planning_approved"],
    }.get(status, ["se_rework"])
    rows = await _list_labour_stage_requests(target)
    # SE only sees their own
    if user.role != UserRole.SUPER_ADMIN:
        rows = [r for r in rows if r.get("requested_by_name") == user.name or r.get("site_engineer_name") == user.name]
    return {"count": len(rows), "requests": rows}


async def _find_pr_and_update(work_order_id: str, stage_id: str, request_id: str, expected_status: list, mutate):
    """Helper: load WO, find the request, validate status, run mutate(pr, wo, stage), persist.

    Multi-stage RAB cascade: if the targeted payment_request belongs to a
    multi-stage RAB (shared `rab_group_id`), the same `mutate` is applied to
    every sibling payment_request inside this work order that is also in one
    of the `expected_status` values. This keeps a multi-stage RAB moving
    through PM → QC → Planning approvals as a single bill.
    """
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    target_stage = None
    target_pr = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            target_stage = stage
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("request_id") == request_id:
                    target_pr = pr
                    break
            break
    if not target_pr:
        raise HTTPException(status_code=404, detail="Payment request not found")
    if target_pr.get("status") not in expected_status:
        raise HTTPException(status_code=400, detail=f"Request is in '{target_pr.get('status')}' state — cannot perform this action")
    mutate(target_pr, wo, target_stage)

    # Cascade to siblings of the same multi-stage RAB.
    group_id = target_pr.get("rab_group_id")
    if group_id:
        for st in wo.get("stages") or []:
            for sib in st.get("payment_requests") or []:
                if sib is target_pr:
                    continue
                if sib.get("rab_group_id") == group_id and sib.get("status") in expected_status:
                    mutate(sib, wo, st)

    # Refresh per-stage counters for every stage in the WO — siblings may live
    # in other stages so we can't restrict the recomputation to target_stage.
    for st in wo.get("stages") or []:
        st["amount_released"] = sum(p.get("approved_amount", 0) for p in st.get("payment_requests", []) if p.get("status") == "approved")
        st["amount_pending"] = sum(p.get("amount", 0) for p in st.get("payment_requests", []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id},
        {"$set": {"stages": wo["stages"], "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    return target_pr

@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}")
async def edit_stage_payment_request(
    project_id: str,
    work_order_id: str,
    stage_id: str,
    request_id: str,
    data: dict,
    user: User = Depends(get_current_user),
):
    """SE / Sr.SE / Planning / Super Admin edit a pending RAB request.
    Only allowed while the request is still in flight ('requested' / rejected
    states that the SE can resubmit). Once PM / QC / Planning / Accountant
    has acted, the amount is locked — they have to reject + SE re-submits.

    Body: { amount?: float, notes?: str }"""
    if user.role not in [
        UserRole.SITE_ENGINEER,
        UserRole.SR_SITE_ENGINEER,
        UserRole.ASSOCIATE_PM,
        UserRole.PLANNING,
        UserRole.PLANNING_PERSON,
        UserRole.SUPER_ADMIN,
    ]:
        raise HTTPException(status_code=403, detail="Permission denied")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    target_pr = None
    target_stage = None
    for s in wo.get("stages") or []:
        if s.get("stage_id") != stage_id:
            continue
        for p in s.get("payment_requests") or []:
            if p.get("request_id") == request_id:
                target_pr = p
                target_stage = s
                break
        break
    if not target_pr:
        raise HTTPException(status_code=404, detail="RAB request not found")
    # Feb 20 2026 — `se_rework` (Returned to SE) also editable: SE clicked
    # Edit pencil from Total RAB's tab on a returned bill and the backend
    # refused. Same `request_id` is preserved on update, so RAB-X stays
    # RAB-X (no new RAB-Y).
    editable_statuses = {"requested", "se_rework", "pm_rejected", "qc_rejected", "planning_rejected", "accountant_rejected"}
    if target_pr.get("status") not in editable_statuses:
        raise HTTPException(status_code=400, detail=f"Cannot edit a RAB in '{target_pr.get('status')}' status — needs a rejection first")
    # Feb 20 2026 — Allow PATCH for multi-stage siblings. Each sibling PR is
    # patched individually by the frontend so the same `rab_number` and
    # `rab_group_id` stay intact (the previous block forced SE to
    # delete & resubmit, breaking the user's "edit RAB-1 stays RAB-1" flow).
    # Each call edits ONE sibling's amount; consistency across siblings is
    # the frontend's responsibility (it iterates through `stage_breakdown`).

    new_amount = data.get("amount")
    new_notes = data.get("notes")
    new_stage_id = data.get("target_stage_id")
    if new_stage_id is not None:
        try:
            new_stage_id = str(new_stage_id).strip() or None
        except Exception:
            new_stage_id = None
    if new_amount is not None:
        try:
            new_amount = float(new_amount)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="amount must be numeric")
        if new_amount <= 0:
            raise HTTPException(status_code=400, detail="amount must be > 0")
        target_pr["amount"] = round(new_amount, 2)
        target_pr["requested_amount"] = round(new_amount, 2)
    if new_notes is not None:
        target_pr["notes"] = (new_notes or "").strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    target_pr["edited_at"] = now_iso
    target_pr["edited_by"] = user.user_id
    target_pr["edited_by_name"] = user.name

    # Bug fix (Jul 13 2026): this generic edit endpoint only ever touched
    # amount/notes/stage — a RAB returned to the SE (`se_rework`, or one of
    # the legacy per-role rejected statuses) kept that status forever after
    # being "edited" here, so it silently never reached the PM's queue even
    # though the SE's "Resubmit to PM" button reported success. The dedicated
    # /se-resubmit endpoint already does this correctly for the non-edit-
    # pencil flow; mirror the same status reset here so BOTH paths actually
    # resubmit.
    was_returned = target_pr.get("status") in {"se_rework", "pm_rejected", "qc_rejected", "planning_rejected", "accountant_rejected"}
    if was_returned:
        target_pr["status"] = "requested"
        target_pr["resubmitted_by"] = user.user_id
        target_pr["resubmitted_by_name"] = user.name
        target_pr["resubmitted_at"] = now_iso
        target_pr["rejected_by_role"] = None
        target_pr["rejected_by_name"] = None
        target_pr["rejection_reason"] = None
        target_pr["rejected_at"] = None

    # ── Stage move: if SE picks a different open stage, lift the
    # payment_request out of the old stage and append to the new one.
    # Both stages' rollups need to refresh.
    new_stage = None
    if new_stage_id and new_stage_id != stage_id:
        new_stage = next((s for s in (wo.get("stages") or []) if s.get("stage_id") == new_stage_id), None)
        if not new_stage:
            raise HTTPException(status_code=404, detail="Target stage not found")
        if not new_stage.get("is_open"):
            raise HTTPException(status_code=400, detail="Target stage is locked")
        # Detach from old stage
        target_stage["payment_requests"] = [p for p in (target_stage.get("payment_requests") or []) if p.get("request_id") != request_id]
        # Attach to new stage
        target_pr["stage_id"] = new_stage_id
        new_stage.setdefault("payment_requests", []).append(target_pr)

    # Refresh rollups on every affected stage
    affected = [target_stage] + ([new_stage] if new_stage else [])
    for st in affected:
        st["amount_pending"] = sum(
            float(p.get("amount", 0)) for p in (st.get("payment_requests") or [])
            if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"]
        )

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo.get("stages"), "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    if was_returned:
        await create_audit_log(user.user_id, "se_resubmit", "labour_payment_request", request_id, {"rab": target_pr.get("rab_number")})
        try:
            await _notify_users_by_role(
                [UserRole.PROJECT_MANAGER.value, UserRole.SUPER_ADMIN.value],
                f"{target_pr.get('rab_number', 'RAB')} — Resubmitted",
                f"SE resubmitted {target_pr.get('rab_number', 'RAB')} ₹{target_pr.get('amount', 0):,.0f} — awaiting PM review",
                "/pm-dashboard",
            )
        except Exception:
            pass
    return {"message": ("RAB request resubmitted — awaiting PM review" if was_returned else "RAB request updated"), "request": {
        "request_id": request_id,
        "amount": target_pr.get("amount"),
        "notes": target_pr.get("notes"),
        "stage_id": target_pr.get("stage_id"),
        "status": target_pr.get("status"),
    }}



@router.delete("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}")
async def delete_stage_payment_request(
    project_id: str,
    work_order_id: str,
    stage_id: str,
    request_id: str,
    cascade: bool = True,
    user: User = Depends(get_current_user),
):
    """Delete a single payment_request from a work-order stage's history.

    Allowed roles: PM, Planning, Planning Head, Accountant, Super Admin, Site Engineer.
    Refuses if the request is already `approved` (released by accountant) —
    in that case the accountant must reverse the cashbook expense first
    (which auto-reverts the PR to `planning_approved`).

    Query params:
      • cascade (default true): if the PR belongs to a multi-stage RAB
        (`rab_group_id` set), cascade-delete every sibling PR across the
        WO so the whole group disappears. Set to `false` to delete ONLY
        the single sibling — used when SE edits a multi-stage RAB and
        unchecks one stage (the surviving siblings keep the same
        rab_number).
    """
    if user.role not in [
        UserRole.PROJECT_MANAGER,
        UserRole.PLANNING,
        UserRole.PLANNING_PERSON,
        UserRole.ACCOUNTANT,
        UserRole.SUPER_ADMIN,
        UserRole.SITE_ENGINEER,
        UserRole.SR_SITE_ENGINEER,
    ]:
        raise HTTPException(status_code=403, detail="Permission denied")
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0, "stages": 1})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    target_pr = None
    for s in wo.get("stages") or []:
        if s.get("stage_id") != stage_id:
            continue
        for p in s.get("payment_requests") or []:
            if p.get("request_id") == request_id:
                target_pr = p
                break
        break
    if not target_pr:
        raise HTTPException(status_code=404, detail="Payment request not found")
    if target_pr.get("status") == "approved" and user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=423, detail="Already released by Accountant. Delete the matching expense in Main Account to reverse this first.")

    # Multi-stage RAB cascade: if this PR belongs to a `rab_group_id`, also
    # collect every sibling PR across other stages of the same WO so the
    # whole bill is removed in one shot (the SE Total RAB's table now
    # presents the group as a single row, so deleting one must delete all).
    # Skipped when `cascade=false` — used by the SE multi-stage RAB editor
    # to remove a single stage from an existing multi-stage RAB.
    group_id = target_pr.get("rab_group_id")
    sibling_targets = [{"stage_id": stage_id, "request_id": request_id}]
    if group_id and cascade:
        for s in wo.get("stages") or []:
            for p in s.get("payment_requests") or []:
                if p.get("rab_group_id") == group_id and p.get("request_id") != request_id:
                    sibling_targets.append({"stage_id": s.get("stage_id"), "request_id": p.get("request_id")})

    for tgt in sibling_targets:
        await db.project_work_orders.update_one(
            {"work_order_id": work_order_id, "stages.stage_id": tgt["stage_id"]},
            {"$pull": {"stages.$.payment_requests": {"request_id": tgt["request_id"]}}},
        )

    # Cascade purge: nuke every downstream row keyed by this RAB's request_id
    # so the Expense board, Cashbook and Direct Expense tab stay consistent.
    # For multi-stage RABs, this includes every sibling request_id too.
    all_request_ids = [t["request_id"] for t in sibling_targets]
    link_match = {"$or": [
        {"request_id": {"$in": all_request_ids}},
        {"payment_request_id": {"$in": all_request_ids}},
        {"rab_request_id": {"$in": all_request_ids}},
        {"source_id": {"$in": all_request_ids}},
        {"ref_id": {"$in": all_request_ids}},
    ]}
    purged = {"recorded_expenses": 0, "labour_expenses": 0, "cashbook_entries": 0}
    try:
        r1 = await db.recorded_expenses.delete_many(link_match)
        purged["recorded_expenses"] = r1.deleted_count
    except Exception as e:
        logger.error(f"Failed to purge recorded_expenses for RAB {request_id}: {e}")
    try:
        r2 = await db.labour_expenses.delete_many(link_match)
        purged["labour_expenses"] = r2.deleted_count
    except Exception as e:
        logger.error(f"Failed to purge labour_expenses for RAB {request_id}: {e}")
    try:
        r3 = await db.cashbook_entries.delete_many(link_match)
        purged["cashbook_entries"] = r3.deleted_count
    except Exception as e:
        logger.error(f"Failed to purge cashbook_entries for RAB {request_id}: {e}")

    await create_audit_log(
        user.user_id, "delete", "wo_payment_request", request_id,
        {
            "work_order_id": work_order_id,
            "stage_id": stage_id,
            "amount": target_pr.get("approved_amount") or target_pr.get("amount"),
            "purged": purged,
        },
    )
    return {
        "message": "Payment request deleted",
        "purged": purged,
    }




@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/pm-approve")
async def pm_approve_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict = None, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Project Manager / Super Admin can approve at this step")
    notes = (data or {}).get("notes", "") if isinstance(data, dict) else ""
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "pm_approved"
        pr["pm_approved_by"] = user.user_id
        pr["pm_approved_by_name"] = user.name
        pr["pm_approved_at"] = now
        pr["pm_notes"] = notes
        pr["rejected_by_role"] = None; pr["rejection_reason"] = None
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["requested"], mutate)
    await create_audit_log(user.user_id, "pm_approve", "labour_payment_request", request_id, {"rab": pr.get("rab_number")})
    await _notify_users_by_role([UserRole.QUALITY_CHECK.value, UserRole.SUPER_ADMIN.value],
        f"{pr.get('rab_number','RAB')} — QC Review",
        f"PM approved {pr.get('rab_number','RAB')} ₹{pr.get('amount',0):,.0f} — awaiting QC review",
        "/qc-dashboard")
    return {"message": f"{pr.get('rab_number','RAB')} forwarded to QC", "status": "pm_approved"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/pm-reject")
async def pm_reject_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    reason = (data or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required")
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "se_rework"  # back to Site Engineer
        pr["rejected_by_role"] = "project_manager"
        pr["rejected_by_name"] = user.name
        pr["rejected_at"] = now
        pr["rejection_reason"] = reason
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["requested"], mutate)
    await create_audit_log(user.user_id, "pm_reject", "labour_payment_request", request_id, {"rab": pr.get("rab_number"), "reason": reason})
    # Notify the original Site Engineer
    try:
        wo = await db.project_work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0, "project_id": 1})
        proj = await db.projects.find_one({"project_id": (wo or {}).get("project_id")}, {"_id": 0, "team": 1, "name": 1}) if wo else None
        team = (proj or {}).get("team") or {}
        se_id = team.get("site_engineer") or team.get("sr_site_engineer")
        if se_id:
            await create_notification(se_id, f"{pr.get('rab_number','RAB')} — Returned for Re-work", f"PM rejected your payment request. Reason: {reason}", link="/site-engineer")
    except Exception:
        pass
    return {"message": f"{pr.get('rab_number','RAB')} returned to Site Engineer", "status": "se_rework"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/qc-approve")
async def qc_approve_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict = None, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.QUALITY_CHECK, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only QC / Super Admin can approve at this step")
    notes = (data or {}).get("notes", "") if isinstance(data, dict) else ""
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "qc_approved"
        pr["qc_approved_by"] = user.user_id
        pr["qc_approved_by_name"] = user.name
        pr["qc_approved_at"] = now
        pr["qc_notes"] = notes
        pr["rejected_by_role"] = None; pr["rejection_reason"] = None
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["pm_approved"], mutate)
    await create_audit_log(user.user_id, "qc_approve", "labour_payment_request", request_id, {"rab": pr.get("rab_number")})
    await _notify_users_by_role([UserRole.PLANNING.value, UserRole.PLANNING_PERSON.value, UserRole.SUPER_ADMIN.value],
        f"{pr.get('rab_number','RAB')} — Planning Review",
        f"QC approved {pr.get('rab_number','RAB')} ₹{pr.get('amount',0):,.0f} — awaiting Planning review",
        "/planning-board")
    return {"message": f"{pr.get('rab_number','RAB')} forwarded to Planning", "status": "qc_approved"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/qc-reject")
async def qc_reject_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.QUALITY_CHECK, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    reason = (data or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required")
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "requested"  # back to PM
        pr["rejected_by_role"] = "quality_check"
        pr["rejected_by_name"] = user.name
        pr["rejected_at"] = now
        pr["rejection_reason"] = reason
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["pm_approved"], mutate)
    await create_audit_log(user.user_id, "qc_reject", "labour_payment_request", request_id, {"rab": pr.get("rab_number"), "reason": reason})
    return {"message": f"{pr.get('rab_number','RAB')} returned to PM", "status": "requested"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/planning-approve")
async def planning_approve_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict = None, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can approve at this step")
    notes = (data or {}).get("notes", "") if isinstance(data, dict) else ""
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "planning_approved"
        pr["planning_approved_by"] = user.user_id
        pr["planning_approved_by_name"] = user.name
        pr["planning_approved_at"] = now
        pr["planning_notes"] = notes
        pr["rejected_by_role"] = None; pr["rejection_reason"] = None
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["qc_approved"], mutate)
    await create_audit_log(user.user_id, "planning_approve", "labour_payment_request", request_id, {"rab": pr.get("rab_number")})
    await _notify_users_by_role([UserRole.ACCOUNTANT.value, UserRole.SUPER_ADMIN.value],
        f"{pr.get('rab_number','RAB')} — Awaiting Accountant",
        f"Planning approved {pr.get('rab_number','RAB')} ₹{pr.get('amount',0):,.0f} — ready for payment release",
        "/accounts-board")
    return {"message": f"{pr.get('rab_number','RAB')} forwarded to Accountant", "status": "planning_approved"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/planning-reject")
async def planning_reject_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    reason = (data or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required")
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "pm_approved"  # back to QC
        pr["rejected_by_role"] = "planning"
        pr["rejected_by_name"] = user.name
        pr["rejected_at"] = now
        pr["rejection_reason"] = reason
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["qc_approved"], mutate)
    await create_audit_log(user.user_id, "planning_reject", "labour_payment_request", request_id, {"rab": pr.get("rab_number"), "reason": reason})
    return {"message": f"{pr.get('rab_number','RAB')} returned to QC", "status": "pm_approved"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/accountant-reject")
async def accountant_reject_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.ACCOUNTANT, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    reason = (data or {}).get("reason", "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Rejection reason is required")
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        pr["status"] = "qc_approved"  # back to Planning
        pr["rejected_by_role"] = "accountant"
        pr["rejected_by_name"] = user.name
        pr["rejected_at"] = now
        pr["rejection_reason"] = reason
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["planning_approved"], mutate)
    await create_audit_log(user.user_id, "accountant_reject", "labour_payment_request", request_id, {"rab": pr.get("rab_number"), "reason": reason})
    await _notify_users_by_role([UserRole.PLANNING.value, UserRole.PLANNING_PERSON.value, UserRole.SUPER_ADMIN.value],
        f"{pr.get('rab_number','RAB')} — Returned by Accountant",
        f"Accountant rejected {pr.get('rab_number','RAB')}. Reason: {reason}",
        "/planning-board")
    return {"message": f"{pr.get('rab_number','RAB')} returned to Planning", "status": "qc_approved"}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/payment-requests/{request_id}/se-resubmit")
async def se_resubmit_labour_payment(project_id: str, work_order_id: str, stage_id: str, request_id: str, data: dict, user: User = Depends(get_current_user)):
    """Site Engineer edits a PM-rejected RAB (status `se_rework`) and resubmits.
    Body may include amount, notes, dlr_summary. Status flips back to `requested`."""
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Site Engineers can resubmit")
    new_amount = data.get("amount")
    new_notes = data.get("notes")
    new_dlr = data.get("dlr_summary")
    now = datetime.now(timezone.utc).isoformat()
    def mutate(pr, _wo, _st):
        if new_amount is not None and new_amount != "":
            try:
                amt = float(new_amount)
                if amt <= 0:
                    raise HTTPException(status_code=400, detail="Amount must be positive")
                # Same stage-balance cap as the initial request. Excludes the
                # row being resubmitted from the pending tally.
                released = sum(p.get("approved_amount", 0) for p in (_st.get("payment_requests") or []) if p.get("status") == "approved")
                pending = sum(p.get("amount", 0) for p in (_st.get("payment_requests") or []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"] and p.get("request_id") != pr.get("request_id"))
                cap = (_st.get("amount", 0) or 0) - released - pending
                if amt > cap + 0.01:
                    raise HTTPException(status_code=400, detail=f"Amount ₹{amt:,.0f} exceeds remaining stage balance ₹{cap:,.0f}.")
                pr["amount"] = amt
            except HTTPException:
                raise
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="Amount must be a number")
        if new_notes is not None:
            pr["notes"] = new_notes
        if new_dlr is not None:
            pr["dlr_summary"] = new_dlr
        if data.get("excess_dlr_reason") is not None:
            pr["excess_dlr_reason"] = (data.get("excess_dlr_reason") or "").strip() or None
        # Resubmit can also update the RAB billing window (from/to date) — SE
        # may have picked a wider window after re-running the DLR summary.
        if data.get("from_date") is not None:
            pr["from_date"] = data.get("from_date") or None
        if data.get("to_date") is not None:
            pr["to_date"] = data.get("to_date") or None
        pr["status"] = "requested"
        pr["resubmitted_by"] = user.user_id
        pr["resubmitted_by_name"] = user.name
        pr["resubmitted_at"] = now
        pr["rejected_by_role"] = None
        pr["rejection_reason"] = None
        pr["rejected_at"] = None
    pr = await _find_pr_and_update(work_order_id, stage_id, request_id, ["se_rework"], mutate)
    await create_audit_log(user.user_id, "se_resubmit", "labour_payment_request", request_id, {"rab": pr.get("rab_number")})
    await _notify_users_by_role([UserRole.PROJECT_MANAGER.value, UserRole.SUPER_ADMIN.value],
        f"{pr.get('rab_number','RAB')} — Resubmitted",
        f"SE resubmitted {pr.get('rab_number','RAB')} ₹{pr.get('amount',0):,.0f} — awaiting PM review",
        "/pm-dashboard")
    return {"message": f"{pr.get('rab_number','RAB')} resubmitted to PM", "status": "requested"}


# =====================================================================
# CONTRACTOR SUSPENSE / EXTRA CREDIT — visible only to Accountant, Planning, Super Admin
# =====================================================================
async def _get_contractor_suspense_balance(contractor_id: str) -> float:
    """Return the LIVE suspense balance for a contractor.

    Feb 28 2026 — Rule change per user's request:
    Only ledger entries whose `reference_id` (payment_request) still has a
    LIVE labour `recorded_expense` are counted. `expense_delete_reversal` and
    manual heal rows are excluded — they exist purely to compensate for
    deleted expenses, and once we drop those deleted-expense debits, the
    reversals must be dropped too (else we double-count).
    """
    if not contractor_id:
        return 0.0
    # 1. Live payment_request IDs for this contractor from recorded_expenses.
    live_pr_ids: set = set()
    _EXCLUDED = {"rejected", "accountant_rejected", "accounts_rejected", "under_correction", "cheque_bounced"}
    async for exp in db.recorded_expenses.find(
        {"category": "labour", "contractor_id": contractor_id},
        {"_id": 0, "request_id": 1, "linked_request_ids": 1, "status": 1, "is_deleted": 1},
    ):
        if (exp.get("status") or "").lower() in _EXCLUDED:
            continue
        if exp.get("is_deleted"):
            continue
        if exp.get("request_id"):
            live_pr_ids.add(exp["request_id"])
        for pr in (exp.get("linked_request_ids") or []):
            live_pr_ids.add(pr)
    # 2. Sum ledger rows filtered by live reference_id.
    total = 0.0
    async for row in db.contractor_suspense_ledger.find(
        {"contractor_id": contractor_id},
        {"_id": 0, "amount": 1, "type": 1, "movement": 1, "source_type": 1, "reference_id": 1},
    ):
        st = (row.get("source_type") or "").lower()
        # Skip pure compensation rows — they only exist to offset deleted debits.
        if st.startswith("expense_delete_reversal") or st.startswith("susp_heal"):
            continue
        ref = row.get("reference_id")
        if not ref or ref not in live_pr_ids:
            continue  # orphan — its release expense no longer exists
        amt = float(row.get("amount") or 0)
        mv = (row.get("type") or row.get("movement") or "").lower()
        total += amt if mv == "credit" else -amt
    return total


@router.get("/contractors/{contractor_id}/suspense")
async def get_contractor_suspense(contractor_id: str, user: User = Depends(get_current_user)):
    """Returns suspense balance + ledger for a contractor."""
    if user.role not in [UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER, UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    balance = await _get_contractor_suspense_balance(contractor_id)
    # SE only gets the balance, not the ledger
    if user.limited_to(UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, wider=[UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON]):
        return {"contractor_id": contractor_id, "balance": balance, "ledger": []}
    ledger = await db.contractor_suspense_ledger.find(
        {"contractor_id": contractor_id}, {"_id": 0}
    ).sort("date", -1).limit(200).to_list(200)
    return {"contractor_id": contractor_id, "balance": balance, "ledger": ledger}


@router.get("/accountant/labour-payments")
async def accountant_labour_payments(status: str = "pending", user: User = Depends(get_current_user)):
    """Accountant queue: stage payment requests forwarded by Planning.
    status:
      - pending  → planning_approved (awaiting accountant action)
      - released → approved (already paid)
      - all      → both pending and released (Feb 20 2026)
    """
    if user.role not in [UserRole.ACCOUNTANT, UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Permission denied")

    target_statuses = {
        "pending": ["planning_approved"],
        "released": ["approved"],
        "all": ["planning_approved", "approved"],
    }.get(status, ["planning_approved"])
    work_orders = await db.project_work_orders.find(
        {"is_active": {"$ne": False}, "stages.payment_requests.status": {"$in": target_statuses}},
        {"_id": 0}
    ).to_list(500)

    project_ids = list({wo.get("project_id") for wo in work_orders if wo.get("project_id")})
    projects = {p["project_id"]: p for p in await db.projects.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "name": 1, "team": 1}
    ).to_list(500)}

    # Pre-fetch suspense balances per contractor
    contractor_ids = list({wo.get("contractor_id") for wo in work_orders if wo.get("contractor_id")})
    suspense_map = {}
    for cid in contractor_ids:
        suspense_map[cid] = await _get_contractor_suspense_balance(cid)

    out = []
    # Feb 20 2026 — Bundle RAB-group siblings into ONE row so multi-stage
    # bills (e.g. Mrs Abinaya RAB-05 Additional Cost 1+2, Subramani-Puzhal
    # RAB-01 Adavance+Upto-basement) show as a single "2-STAGE BILL" entry
    # in the Accountant queue — matching the Site Engineer view and the
    # release dialog which already handles siblings via `rab_group_id`.
    # When a group has mixed statuses (one planning_approved + one already
    # `approved`), we still emit ONE row, show the full breakdown so the
    # accountant sees the bigger bill context, but the action-amount is
    # only the still-pending portion.
    emitted_groups: set = set()
    for wo in work_orders:
        proj = projects.get(wo.get("project_id"), {})
        team = proj.get("team") or {}
        se_id = team.get("site_engineer") or team.get("sr_site_engineer")
        se_user = await db.users.find_one({"user_id": se_id}, {"_id": 0, "name": 1}) if se_id else None
        se_name = (se_user or {}).get("name", "—")
        for stage in wo.get("stages", []):
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("status") not in target_statuses:
                    continue
                # Multi-stage bundling — only emit one row per (wo, group).
                group_id = pr.get("rab_group_id")
                if group_id:
                    grp_key = (wo.get("work_order_id"), group_id)
                    if grp_key in emitted_groups:
                        continue
                    # Collect ALL siblings (regardless of status) for breakdown.
                    siblings = []
                    pending_amount = 0.0
                    primary_pr = None
                    primary_stage = None
                    for st2 in wo.get("stages", []):
                        for pr2 in st2.get("payment_requests", []) or []:
                            if pr2.get("rab_group_id") != group_id:
                                continue
                            sb = {
                                "request_id": pr2.get("request_id"),
                                "stage_id": st2.get("stage_id"),
                                "stage_name": st2.get("name"),
                                "amount": float(pr2.get("amount", 0) or 0),
                                "status": pr2.get("status"),
                                "released_amount": float(pr2.get("approved_amount", 0) or 0) if pr2.get("status") == "approved" else 0.0,
                            }
                            siblings.append(sb)
                            if pr2.get("status") in target_statuses:
                                pending_amount += sb["amount"]
                                if primary_pr is None:
                                    primary_pr = pr2
                                    primary_stage = st2
                    if primary_pr is None:
                        primary_pr = pr
                        primary_stage = stage
                    emitted_groups.add(grp_key)
                    released_total = sum(p.get("approved_amount", 0) for p in primary_stage.get("payment_requests", []) if p.get("status") == "approved")
                    stage_total = primary_stage.get("amount", 0)
                    # Feb 20 2026 — `amount` now reflects the FULL bill total
                    # (sum of all siblings) so the Accountant Queue layout
                    # mirrors the Site Engineer view's "Requested ₹30,000"
                    # column for multi-stage bills. The combined stage name
                    # ("Adavance + Upto basement level") mirrors the SE
                    # "STAGE" header. `pending_amount` is kept separately
                    # so the UI can still show "to-release" splits.
                    bill_total = sum(s["amount"] for s in siblings)
                    combined_stage_name = " + ".join(s["stage_name"] for s in siblings if s.get("stage_name"))
                    out.append({
                        "request_id": primary_pr.get("request_id"),
                        "rab_number": primary_pr.get("rab_number"),
                        "rab_group_id": group_id,
                        "status": primary_pr.get("status"),
                        "amount": bill_total,
                        "bill_total": bill_total,
                        "pending_amount": pending_amount,
                        "original_amount": primary_pr.get("original_amount", primary_pr.get("amount", 0)),
                        "planning_amount_changed": primary_pr.get("planning_amount_changed", False),
                        "planning_change_reason": primary_pr.get("planning_change_reason", ""),
                        "planning_notes": primary_pr.get("planning_notes", ""),
                        "notes": primary_pr.get("notes", ""),
                        "requested_at": primary_pr.get("requested_at"),
                        "planning_approved_at": primary_pr.get("planning_approved_at"),
                        "site_engineer_name": se_name,
                        "project_id": wo.get("project_id"),
                        "project_name": proj.get("name") or wo.get("project_name", ""),
                        "work_order_id": wo.get("work_order_id"),
                        "contractor_id": wo.get("contractor_id"),
                        "contractor_name": wo.get("contractor_name", ""),
                        "contractor_type": wo.get("contractor_type", ""),
                        "stage_id": primary_stage.get("stage_id"),
                        "stage_name": combined_stage_name or primary_stage.get("name", ""),
                        "stage_amount": stage_total,
                        "stage_released": released_total,
                        "stage_pending": pending_amount,
                        "stage_balance": max(0, stage_total - released_total),
                        "wo_total_value": wo.get("total_value", 0),
                        "wo_paid_amount": wo.get("paid_amount", 0),
                        "suspense_balance": suspense_map.get(wo.get("contractor_id"), 0.0),
                        # Bundled-bill payload that the frontend already
                        # knows how to render (`is_multi_stage` switches the
                        # row layout to show 2-STAGE BILL badge + breakdown).
                        "is_multi_stage": len(siblings) > 1,
                        "stage_breakdown": siblings,
                    })
                    continue

                # Single-stage RAB — original per-PR row.
                released_total = sum(p.get("approved_amount", 0) for p in stage.get("payment_requests", []) if p.get("status") == "approved")
                pending_total = sum(p.get("amount", 0) for p in stage.get("payment_requests", []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
                stage_total = stage.get("amount", 0)
                out.append({
                    "request_id": pr.get("request_id"),
                    "rab_number": pr.get("rab_number"),
                    "rab_group_id": pr.get("rab_group_id"),
                    "status": pr.get("status"),
                    "amount": pr.get("amount", 0),
                    "original_amount": pr.get("original_amount", pr.get("amount", 0)),
                    "planning_amount_changed": pr.get("planning_amount_changed", False),
                    "planning_change_reason": pr.get("planning_change_reason", ""),
                    "planning_notes": pr.get("planning_notes", ""),
                    "notes": pr.get("notes", ""),
                    "requested_at": pr.get("requested_at"),
                    "planning_approved_at": pr.get("planning_approved_at"),
                    "site_engineer_name": se_name,
                    "project_id": wo.get("project_id"),
                    "project_name": proj.get("name") or wo.get("project_name", ""),
                    "work_order_id": wo.get("work_order_id"),
                    "contractor_id": wo.get("contractor_id"),
                    "contractor_name": wo.get("contractor_name", ""),
                    "contractor_type": wo.get("contractor_type", ""),
                    "stage_id": stage.get("stage_id"),
                    "stage_name": stage.get("name", ""),
                    "stage_amount": stage_total,
                    "stage_released": released_total,
                    "stage_pending": pending_total,
                    "stage_balance": max(0, stage_total - released_total),
                    "wo_total_value": wo.get("total_value", 0),
                    "wo_paid_amount": wo.get("paid_amount", 0),
                    "suspense_balance": suspense_map.get(wo.get("contractor_id"), 0.0),
                    "is_multi_stage": False,
                    "stage_breakdown": [],
                })
    out.sort(key=lambda r: r.get("planning_approved_at") or r.get("requested_at") or "", reverse=True)
    return {"count": len(out), "requests": out}


@router.get("/accountant/labour-rab/{request_id}/pay-context")
async def accountant_labour_rab_pay_context(request_id: str, work_order_id: str, stage_id: str, user: User = Depends(get_current_user)):
    """Returns full bill detail + suspense + active/inactive HDFC cheques for a labour RAB.
    Used by the new Accountant Release dialog (Labour Payments tab)."""
    if user.role not in [UserRole.ACCOUNTANT, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    target_stage = None
    target_pr = None
    for st in wo.get("stages", []):
        if st.get("stage_id") == stage_id:
            target_stage = st
            for pr in (st.get("payment_requests") or []):
                if pr.get("request_id") == request_id:
                    target_pr = pr
                    break
            break
    if not target_pr or not target_stage:
        raise HTTPException(status_code=404, detail="RAB not found")

    bill_amount = float(target_pr.get("amount", 0) or 0)
    contractor_id = wo.get("contractor_id")
    contractor_name = wo.get("contractor_name", "")
    project = await db.projects.find_one({"project_id": wo.get("project_id")}, {"_id": 0, "name": 1, "team": 1}) or {}

    # ── Multi-stage bill detection: find all siblings that share the
    # `rab_group_id`. The Accountant releases the entire group in ONE go,
    # so we aggregate bill_amount across siblings and expose the
    # per-stage breakdown for the UI to show.
    rab_group_id = target_pr.get("rab_group_id")
    siblings = []  # each: {request_id, stage_id, stage_name, amount, status}
    if rab_group_id:
        for st in wo.get("stages", []):
            for pr in (st.get("payment_requests") or []):
                if pr.get("rab_group_id") == rab_group_id and pr.get("status") == "planning_approved":
                    siblings.append({
                        "request_id": pr.get("request_id"),
                        "stage_id": st.get("stage_id"),
                        "stage_name": st.get("name"),
                        "amount": float(pr.get("amount", 0) or 0),
                        "status": pr.get("status"),
                    })
    if not siblings:
        # Single-stage RAB — treat the target itself as the only sibling so
        # downstream consumers see a uniform shape.
        siblings = [{
            "request_id": request_id,
            "stage_id": stage_id,
            "stage_name": target_stage.get("name"),
            "amount": bill_amount,
            "status": target_pr.get("status"),
        }]
    is_multi_stage_bill = len(siblings) > 1
    total_bill_amount = sum(s["amount"] for s in siblings) if is_multi_stage_bill else bill_amount

    # Contractor suspense balance
    suspense_balance = await _get_contractor_suspense_balance(contractor_id) if contractor_id else 0.0

    # Prior RABs for the same WO (all stages) — for context. Exclude
    # siblings of the multi-stage bill we're about to release.
    sibling_request_ids = {s["request_id"] for s in siblings}
    prior_rabs = []
    for st in (wo.get("stages") or []):
        for pr in (st.get("payment_requests") or []):
            if pr.get("request_id") in sibling_request_ids:
                continue
            prior_rabs.append({
                "request_id": pr.get("request_id"),
                "rab_number": pr.get("rab_number"),
                "stage_name": st.get("name"),
                "amount": pr.get("amount", 0),
                "approved_amount": pr.get("approved_amount", 0),
                "status": pr.get("status"),
                "requested_at": pr.get("requested_at"),
                "released_at": (pr.get("payment_record") or {}).get("released_at"),
                "method": (pr.get("payment_record") or {}).get("method"),
            })
    prior_rabs.sort(key=lambda r: r.get("requested_at") or "")

    # Stage totals
    released = sum(float(p.get("approved_amount", 0) or 0) for p in (target_stage.get("payment_requests") or []) if p.get("status") == "approved")
    pending_other = sum(float(p.get("amount", 0) or 0) for p in (target_stage.get("payment_requests") or []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"] and p.get("request_id") != request_id)
    stage_total = float(target_stage.get("amount", 0) or 0)
    stage_balance = max(0.0, stage_total - released - pending_other - bill_amount)

    # Feb 20 2026 — Drop the HDFC-only bank filter at user's request:
    # any opened incoming cheque (any bank) should be selectable for Labour
    # RAB release. Status filter aligned with the Material accountant flow.
    # 340 legacy cheques have no `is_opened` field at all → treat as locked
    # (the CRE open-cheque workflow was added later than these legacy rows).
    # Feb 28 2026 — also exclude `deleted` and `disabled` cheques (Cheque
    # Management already hides them; they must never reappear as pickable).
    _excluded_status = ["bounced", "cancelled", "cleared", "rejected", "deleted", "disabled"]
    active_cheques = await db.cheques.find({
        "cheque_type": "incoming",
        "is_opened": True,
        "status": {"$nin": _excluded_status},
        "$or": [{"used_for_expense_id": {"$exists": False}}, {"used_for_expense_id": None}],
    }, {"_id": 0}).sort("cheque_date", -1).to_list(200)
    inactive_cheques = await db.cheques.find({
        "cheque_type": "incoming",
        "$or": [
            {"is_opened": False},
            {"is_opened": {"$exists": False}},
            {"is_opened": None},
        ],
        "status": {"$nin": _excluded_status},
        # And not already used for an expense:
        "used_for_expense_id": {"$in": [None]} if False else {"$exists": False},
    }, {"_id": 0}).sort("cheque_date", -1).to_list(500)
    # The `$or` for used_for_expense_id can't co-exist with the outer `$or`
    # in a single dict literal in Python — easiest to refilter in-memory.
    inactive_cheques = [c for c in inactive_cheques if not c.get("used_for_expense_id")]

    # Enrich with project_name
    project_cache = {}
    for ch in (active_cheques + inactive_cheques):
        pid = ch.get("project_id")
        if pid and pid not in project_cache:
            p = await db.projects.find_one({"project_id": pid}, {"_id": 0, "name": 1})
            project_cache[pid] = (p or {}).get("name")
        if pid:
            ch["project_name"] = project_cache.get(pid) or ch.get("project_name")

    payable_after_suspense = max(0.0, total_bill_amount - suspense_balance)
    suspense_to_apply = min(suspense_balance, total_bill_amount)

    return {
        "request": {
            "request_id": request_id,
            "rab_number": target_pr.get("rab_number"),
            "rab_group_id": rab_group_id,
            "is_multi_stage_bill": is_multi_stage_bill,
            "siblings": siblings,
            "amount": total_bill_amount,  # aggregated when multi-stage so dialog shows the right payable
            "primary_amount": bill_amount,
            "status": target_pr.get("status"),
            "notes": target_pr.get("notes"),
            "dlr_summary": target_pr.get("dlr_summary"),
            "requested_at": target_pr.get("requested_at"),
            "requested_by_name": target_pr.get("requested_by_name"),
            "pm_approved_by_name": target_pr.get("pm_approved_by_name"),
            "pm_approved_at": target_pr.get("pm_approved_at"),
            "pm_notes": target_pr.get("pm_notes"),
            "qc_approved_by_name": target_pr.get("qc_approved_by_name"),
            "qc_approved_at": target_pr.get("qc_approved_at"),
            "qc_notes": target_pr.get("qc_notes"),
            "planning_approved_by_name": target_pr.get("planning_approved_by_name"),
            "planning_approved_at": target_pr.get("planning_approved_at"),
            "planning_notes": target_pr.get("planning_notes"),
            # Feb 28 2026 — Expose the historical payment_record so the
            # Accountant "View" mode on a released RAB can show the legs/
            # method/UTR/cheques instead of an empty entry form.
            "payment_record": target_pr.get("payment_record") or {},
            "approved_amount": target_pr.get("approved_amount"),
        },
        "stage": {
            "stage_id": stage_id,
            "stage_name": target_stage.get("name"),
            "stage_total": stage_total,
            "released": released,
            "pending_other": pending_other,
            "balance_after_this": stage_balance,
        },
        "work_order": {
            "work_order_id": work_order_id,
            "contractor_id": contractor_id,
            "contractor_name": contractor_name,
            "contractor_type": wo.get("contractor_type"),
            "total_value": wo.get("total_value", 0),
            "paid_amount": wo.get("paid_amount", 0),
        },
        "project": {
            "project_id": wo.get("project_id"),
            "project_name": project.get("name"),
        },
        "suspense": {
            "vendor_balance": suspense_balance,
            "credit_to_apply": suspense_to_apply,
        },
        "payable_after_suspense": payable_after_suspense,
        "prior_rabs": prior_rabs,
        "active_cheques": active_cheques,
        "inactive_cheques": inactive_cheques,
    }


@router.post("/accountant/labour-payments/{request_id}/release")
async def accountant_release_labour_payment(request_id: str, data: dict, user: User = Depends(get_current_user)):
    """Accountant releases a planning-approved payment.
    Body:
      - work_order_id, stage_id (required)
      - payment_method: 'cash' | 'bank' | 'cheque'
      - bank_amount: amount being released to contractor in this transaction (= approved_amount by default)
      - cheque_amount (optional, only for cheque mode): if greater than approved_amount, the extra goes into suspense
      - use_suspense_amount (optional): subtract this from contractor's suspense balance (debits suspense, contractor receives it)
      - bank_ref, cheque_no, payment_date, notes
    """
    if user.role not in [UserRole.ACCOUNTANT, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Accountant / Super Admin can release labour payments")

    work_order_id = data.get("work_order_id")
    stage_id = data.get("stage_id")
    if not (work_order_id and stage_id):
        raise HTTPException(status_code=400, detail="work_order_id and stage_id are required")

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    payment_method = (data.get("payment_method") or "bank").lower()
    # Aligned with Income side (MultiPaymentInput): cash, cheque, current_account, savings_account
    # Legacy values 'bank' and 'savings' kept for backward compatibility.
    METHOD_ALIASES = {"bank": "current_account", "savings": "savings_account"}
    payment_method = METHOD_ALIASES.get(payment_method, payment_method)
    if payment_method not in ("cash", "cheque", "current_account", "savings_account"):
        raise HTTPException(status_code=400, detail="Invalid payment method")

    cheque_no = data.get("cheque_no", "")
    cheque_ids = data.get("cheque_ids") or []  # NEW: list of CRE-opened cheques to consume
    bank_ref = data.get("bank_ref", "")
    payment_date = data.get("payment_date") or datetime.now(timezone.utc).isoformat()
    notes = data.get("notes", "")
    use_suspense = float(data.get("use_suspense_amount") or 0)
    cheque_amount_input = data.get("cheque_amount")

    # ── MULTI-MODE PAYMENT SUPPORT (Feb 2026) ─────────────────────────────
    # If the client passes `payment_entries: [{method, amount, bank_ref?,
    # cheque_ids?}]` the Accountant is splitting one approval across
    # multiple modes (e.g. ₹10K cheque + ₹4.4K cash + ₹5K HDFC).
    # We validate the sum, then iterate: each entry creates its own
    # recorded_expense + consumes its own cheques. The legacy single-mode
    # `payment_method` / `cheque_ids` body still works (we synthesize a
    # single-entry list below).
    payment_entries_raw = data.get("payment_entries")
    # Feb 20 2026 — Multi-mode is also engaged when the client sends an
    # empty `payment_entries: []` (this is the "100% suspense covers the
    # bill" case — no cash/cheque rows needed). Without this, an empty list
    # would fall through to the legacy synth branch which requires a
    # non-empty `payment_method`, causing a 400 even though the math is fine.
    multi_mode = isinstance(payment_entries_raw, list)
    if not multi_mode:
        # Legacy single-mode body → synthesize one entry so downstream loop
        # handles both code paths uniformly.
        synth_amount = None
        if payment_method == "cheque" and cheque_amount_input not in (None, ""):
            try:
                synth_amount = float(cheque_amount_input)
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="Invalid cheque amount")
        payment_entries_list = [{
            "method": payment_method,
            "amount": synth_amount,  # may be None → filled later from approved_amount - use_suspense
            "bank_ref": bank_ref,
            "cheque_ids": cheque_ids,
        }]
    else:
        payment_entries_list = []
        for e in payment_entries_raw:
            m = (e.get("method") or "").lower()
            m = {"bank": "current_account", "savings": "savings_account"}.get(m, m)
            if m not in ("cash", "cheque", "current_account", "savings_account", "direct_transfer", "escrow"):
                raise HTTPException(status_code=400, detail=f"Invalid method in entry: {m}")
            try:
                a = float(e.get("amount") or 0)
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="Each entry must have a numeric amount")
            if a <= 0:
                raise HTTPException(status_code=400, detail="Each entry amount must be > 0")
            payment_entries_list.append({
                "method": m,
                "amount": a,
                "bank_ref": (e.get("bank_ref") or "").strip(),
                "cheque_ids": e.get("cheque_ids") or [],
            })

    now = datetime.now(timezone.utc).isoformat()
    target_pr = None
    target_stage = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            target_stage = stage
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("request_id") == request_id and pr.get("status") == "planning_approved":
                    target_pr = pr
                    break
            break
    if not target_pr:
        raise HTTPException(status_code=404, detail="No matching planning-approved request found")

    # ── Multi-stage bill: if the client passed `sibling_request_ids` (or
    # we can detect siblings via `rab_group_id`) we release the WHOLE
    # group as ONE bill — one cashbook entry, one set of payment_entries,
    # but each sibling's payment_request gets marked approved individually
    # so the per-stage ledger stays correct.
    sibling_ids_from_client = data.get("sibling_request_ids") or []
    rab_group_id = target_pr.get("rab_group_id")
    siblings_refs = []  # list of (stage_dict, pr_dict)
    if rab_group_id or sibling_ids_from_client:
        for stg in wo.get("stages", []):
            for pr in stg.get("payment_requests", []) or []:
                if pr.get("status") != "planning_approved":
                    continue
                match = False
                if rab_group_id and pr.get("rab_group_id") == rab_group_id:
                    match = True
                elif pr.get("request_id") in sibling_ids_from_client:
                    match = True
                if match:
                    siblings_refs.append((stg, pr))
    if not siblings_refs:
        siblings_refs = [(target_stage, target_pr)]
    is_multi_stage_bill = len(siblings_refs) > 1

    approved_amount = sum(float(pr.get("amount", 0)) for _, pr in siblings_refs)

    # Handle suspense usage
    contractor_id = wo.get("contractor_id")
    if use_suspense > 0:
        current_suspense = await _get_contractor_suspense_balance(contractor_id)
        if use_suspense > current_suspense + 0.01:
            raise HTTPException(status_code=400, detail=f"Insufficient suspense balance (₹{current_suspense:,.0f})")

    # For cheque mode: if cheque_amount > approved_amount → diff credits suspense
    cheque_excess = 0.0
    cheque_amount = approved_amount
    if payment_method == "cheque" and cheque_amount_input not in (None, ""):
        try:
            cheque_amount = float(cheque_amount_input)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid cheque amount")
        if cheque_amount < approved_amount - 0.01:
            raise HTTPException(status_code=400, detail="Cheque amount cannot be less than approved amount")
        cheque_excess = max(0.0, cheque_amount - approved_amount)

    # ── MULTI-MODE VALIDATION & CHEQUE CONSUMPTION ────────────────────────
    # When `payment_entries` arrived from the client, fill in default amount on
    # the synthesized single entry (for legacy callers) and validate that the
    # sum of all entry amounts equals (approved − suspense used). For each
    # cheque entry, fetch and validate its cheques, auto-compute amount if the
    # row left it blank (sum of picked cheques).
    payable_target = approved_amount - use_suspense
    # Synthesize amount for legacy single-mode call if missing
    if not multi_mode and payment_entries_list[0]["amount"] is None:
        payment_entries_list[0]["amount"] = payable_target

    # Pre-fetch every cheque referenced across entries — single bulk query.
    all_cheque_ids = []
    for e in payment_entries_list:
        if e["method"] == "cheque":
            all_cheque_ids.extend(e["cheque_ids"] or [])
    if len(all_cheque_ids) != len(set(all_cheque_ids)):
        raise HTTPException(status_code=400, detail="The same cheque cannot be used across two payment entries")
    cheques_by_id = {}
    if all_cheque_ids:
        docs = await db.cheques.find({"cheque_id": {"$in": all_cheque_ids}}, {"_id": 0}).to_list(len(all_cheque_ids))
        if len(docs) != len(all_cheque_ids):
            raise HTTPException(status_code=400, detail="One or more selected cheques not found")
        for ch in docs:
            if ch.get("status") in ("deleted", "disabled", "cancelled", "bounced", "cleared", "rejected"):
                raise HTTPException(status_code=400, detail=f"Cheque {ch.get('cheque_number')} is {ch.get('status')} and cannot be used")
            if ch.get("used_for_expense_id"):
                raise HTTPException(status_code=400, detail=f"Cheque {ch.get('cheque_number')} already used")
            if not ch.get("is_opened"):
                raise HTTPException(status_code=400, detail=f"Cheque {ch.get('cheque_number')} not yet opened by CRE")
            cheques_by_id[ch["cheque_id"]] = ch

    # Auto-sum cheque-row amounts from their picked cheques (multi-mode only).
    # Feb 20 2026 — Only auto-fill when client left it blank. If the client
    # explicitly sent `amount < sum(cheques)`, treat the diff as suspense
    # excess (extra cheque value beyond bill → credited to contractor
    # suspense). This is the "₹1,00,000 cheque vs ₹60,672 bill" flow.
    if multi_mode:
        for e in payment_entries_list:
            if e["method"] == "cheque" and e["cheque_ids"]:
                cheque_sum = sum(float(cheques_by_id[cid].get("amount") or 0) for cid in e["cheque_ids"])
                if e.get("amount") in (None, "", 0):
                    e["amount"] = cheque_sum
                else:
                    try:
                        provided = float(e["amount"])
                    except (TypeError, ValueError):
                        provided = 0.0
                    if provided > cheque_sum + 0.01:
                        raise HTTPException(status_code=400, detail=f"Row amount ({provided}) cannot exceed picked cheques total ({cheque_sum})")
                    e["amount"] = provided

    entries_sum = sum(e["amount"] for e in payment_entries_list)
    if abs(entries_sum - payable_target) > 0.5:
        raise HTTPException(
            status_code=400,
            detail=f"Sum of payment entries (₹{entries_sum:,.0f}) does not match payable (₹{payable_target:,.0f})"
        )

    # Aggregate cheque excess across all cheque rows (each row may slightly overshoot).
    selected_cheque_docs = []
    cheque_no_aggregated = []
    cheque_amount_total = 0.0
    for e in payment_entries_list:
        if e["method"] == "cheque" and e["cheque_ids"]:
            for cid in e["cheque_ids"]:
                ch = cheques_by_id[cid]
                selected_cheque_docs.append(ch)
                cheque_amount_total += float(ch.get("amount") or 0)
                if ch.get("cheque_number"):
                    cheque_no_aggregated.append(ch["cheque_number"])
    if not multi_mode and payment_method == "cheque" and cheque_ids:
        # Preserve legacy cheque_excess calc for single-mode-with-cheques path
        cheque_amount = cheque_amount_total
        cheque_excess = max(0.0, cheque_amount_total - approved_amount)
        if not cheque_no:
            cheque_no = ", ".join(cheque_no_aggregated)
    elif multi_mode:
        # Multi-mode: cheque_excess is the overflow above each cheque row's declared amount
        excess = 0.0
        for e in payment_entries_list:
            if e["method"] == "cheque" and e["cheque_ids"]:
                row_cheque_total = sum(float(cheques_by_id[cid].get("amount") or 0) for cid in e["cheque_ids"])
                excess += max(0.0, row_cheque_total - e["amount"])
        cheque_excess = excess
        cheque_amount = cheque_amount_total
        cheque_no = ", ".join(cheque_no_aggregated)

    # Payment record (one logical record shared across all siblings)
    payment_record = {
        "request_id": request_id,
        "rab_group_id": rab_group_id,
        "sibling_request_ids": [pr.get("request_id") for _, pr in siblings_refs],
        "is_multi_stage_bill": is_multi_stage_bill,
        "method": payment_method if not multi_mode else "multi",
        "approved_amount": approved_amount,
        "cheque_amount": cheque_amount if cheque_amount_total > 0 else None,
        "cheque_no": cheque_no if cheque_no else None,
        "cheque_ids": [ch.get("cheque_id") for ch in selected_cheque_docs] or None,
        "bank_ref": bank_ref if (not multi_mode and payment_method in ("current_account", "savings_account")) else None,
        "use_suspense_amount": use_suspense,
        "suspense_credited": cheque_excess,
        "payment_date": payment_date,
        "notes": notes,
        "released_by": user.user_id,
        "released_by_name": user.name,
        "released_at": now,
        "payment_entries": payment_entries_list,  # Always present for downstream consumers
    }

    # Mark each sibling request as approved + update its stage's released/pending rollups.
    affected_stage_ids = set()
    affected_stage_names = []
    for stg, pr in siblings_refs:
        pr["status"] = "approved"
        pr["approved_amount"] = float(pr.get("amount", 0))
        pr["accountant_approved_by"] = user.user_id
        pr["accountant_approved_at"] = now
        pr["accountant_notes"] = notes
        pr["payment_record"] = payment_record  # all siblings reference the same logical payment
        affected_stage_ids.add(stg.get("stage_id"))
        if stg.get("name"):
            affected_stage_names.append(stg.get("name"))
    for stg in wo.get("stages", []):
        if stg.get("stage_id") in affected_stage_ids:
            stg["amount_released"] = sum(p.get("approved_amount", 0) for p in stg.get("payment_requests", []) if p.get("status") == "approved")
            stg["amount_pending"] = sum(p.get("amount", 0) for p in stg.get("payment_requests", []) if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])

    # Update WO totals
    wo["paid_amount"] = float(wo.get("paid_amount", 0)) + approved_amount

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id},
        {"$set": {"stages": wo["stages"], "paid_amount": wo["paid_amount"], "updated_at": now}}
    )

    # Suspense ledger entries
    # (>0.5 epsilon avoids writing spurious near-zero float-noise entries
    # that render as a meaningless "Suspense ₹0" line in the Activity
    # Timeline — mirrors the Material Vendor payment-approval fix.)
    if cheque_excess > 0.5:
        await db.contractor_suspense_ledger.insert_one({
            "ledger_id": f"sl_{uuid.uuid4().hex[:8]}",
            "contractor_id": contractor_id,
            "contractor_name": wo.get("contractor_name", ""),
            "project_id": wo.get("project_id"),
            "amount": cheque_excess,
            "type": "credit",
            "source_type": "cheque_excess",
            "reference_id": request_id,
            "cheque_no": cheque_no,
            "date": now,
            "notes": f"Cheque {cheque_no} excess from approved ₹{approved_amount:,.0f}",
            "created_by": user.user_id,
            "created_by_name": user.name,
        })
    if use_suspense > 0.5:
        await db.contractor_suspense_ledger.insert_one({
            "ledger_id": f"sl_{uuid.uuid4().hex[:8]}",
            "contractor_id": contractor_id,
            "contractor_name": wo.get("contractor_name", ""),
            "project_id": wo.get("project_id"),
            "amount": use_suspense,
            "type": "debit",
            "source_type": "release",
            "reference_id": request_id,
            "date": now,
            "notes": f"Suspense applied to {target_stage.get('name', '')} payment",
            "created_by": user.user_id,
            "created_by_name": user.name,
        })

    # Record expense in cashbook so it shows up in Accountant Expense ledger / project P&L.
    # Cash outflow = approved_amount - use_suspense (suspense usage is a non-cash settlement)
    cash_paid = max(0.0, approved_amount - use_suspense)
    expense_id = f"exp_{uuid.uuid4().hex[:12]}"
    # Feb 19 2026 — When the Accountant uses the multi-mode dialog, the top-level
    # `payment_method` is empty (defaults to "bank" → current_account above) but
    # the actual method(s) live in `payment_entries`. Override here so the cashbook
    # row shows the real mode (or "multi" when split across several).
    if multi_mode and payment_entries_list:
        methods_used = {e["method"] for e in payment_entries_list}
        effective_method = next(iter(methods_used)) if len(methods_used) == 1 else "multi"
    else:
        effective_method = payment_method
    cashbook_method_map = {
        "bank": "bank_transfer",
        "current_account": "current_account",
        "savings_account": "savings_account",
        "cash": "cash",
        "cheque": "cheque",
        "direct_transfer": "direct_transfer",
        "escrow": "escrow",
    }
    project_doc = await db.projects.find_one({"project_id": wo.get("project_id")}, {"_id": 0, "name": 1})
    # Feb 20 2026 — Multi-mode releases now create ONE recorded_expense PER
    # payment_entry so the Cashbook Expense list shows the true split (e.g.
    # Anbu Demo Dr ₹99,993 bill = ₹75,568 Suspense + ₹24,425 across 2 Cash
    # entries, instead of a single misleading cash row).
    # Rules:
    #   • Each `payment_entry` (cheque/cash/savings/etc.) → its own row with
    #     amount = entry.amount and the entry's payment_method.
    #   • If suspense was applied (`use_suspense > 0`) → a SEPARATE row is
    #     emitted with payment_method = "cheque" (because the suspense
    #     originated from a cheque-excess credit) and description tagged
    #     "Suspense applied to <stage>".
    if multi_mode and (use_suspense > 0 or (payment_entries_list and len(payment_entries_list) > 0)):
        rows_to_insert = []
        # Suspense row first so it appears at the top of the labour list.
        if use_suspense and use_suspense > 0:
            rows_to_insert.append({
                "method": "cheque",
                "amount": float(use_suspense),
                "is_suspense": True,
                "ent": {},
            })
        for ent in payment_entries_list:
            rows_to_insert.append({
                "method": ent.get("method", "cash"),
                "amount": float(ent.get("amount") or 0),
                "is_suspense": False,
                "ent": ent,
            })
        for idx, info in enumerate(rows_to_insert):
            row_method = info["method"]
            row_amount = info["amount"]
            row_suspense = info["amount"] if info["is_suspense"] else 0.0
            ent = info["ent"]
            row_expense_id = expense_id if idx == 0 else f"exp_{uuid.uuid4().hex[:12]}"
            row_entry = {
                "expense_id": row_expense_id,
                "project_id": wo.get("project_id"),
                "project_name": (project_doc or {}).get("name", ""),
                "category": "labour",
                "expense_type": "labour",
                "description": (
                    (f"{wo.get('contractor_name', '')} - " + (" + ".join(affected_stage_names) if is_multi_stage_bill else target_stage.get('name', '')))
                    + (" · Suspense applied" if info["is_suspense"] else "")
                ),
                "amount": row_amount,
                "cash_paid": 0.0 if info["is_suspense"] else row_amount,
                "approved_amount": approved_amount,
                "suspense_applied": row_suspense,
                "payment_method": cashbook_method_map.get(row_method, row_method),
                "transaction_id": (ent.get("bank_ref") if ent else "") or ((ent.get("cheque_ids", [None])[0] if (ent and ent.get("cheque_ids")) else "")),
                # Aug 11 2026 — must be the printed cheque NUMBER (what the
                # Transaction Details popup's "Cheque No" row reads), not the
                # internal cheque_id — this previously stored the raw
                # "chq_xxxxxxxx" reference, which is meaningless to a human
                # and never matched the `cheque_number` field the frontend
                # actually displays (Yuvaraj ₹3,600 "Stage - 7" case).
                "cheque_no": (
                    ", ".join(cheques_by_id[cid].get("cheque_number") or cid for cid in ent.get("cheque_ids", []))
                    if (ent and row_method == "cheque" and not info["is_suspense"] and ent.get("cheque_ids")) else None
                ),
                "cheque_amount": float(ent.get("amount") or 0) if (ent and row_method == "cheque" and not info["is_suspense"]) else None,
                "bank_ref": ent.get("bank_ref") if (ent and row_method in ("bank", "current_account", "savings_account")) else None,
                "vendor_name": wo.get("contractor_name", ""),
                "contractor_id": contractor_id,
                "contractor_type": wo.get("contractor_type", ""),
                "work_order_id": work_order_id,
                "stage_id": stage_id,
                "stage_name": (" + ".join(affected_stage_names) if is_multi_stage_bill else target_stage.get("name", "")),
                "is_multi_stage_bill": is_multi_stage_bill,
                "rab_group_id": rab_group_id,
                "linked_request_ids": [pr.get("request_id") for _, pr in siblings_refs],
                "stage_breakdown": [
                    {"stage_id": stg.get("stage_id"), "stage_name": stg.get("name"), "amount": float(pr.get("amount", 0)), "request_id": pr.get("request_id")}
                    for stg, pr in siblings_refs
                ],
                "request_id": request_id,
                "request_type": "labour_stage_payment",
                "remarks": notes,
                "status": "approved",
                "source": "wo_stage_release",
                "split_index": idx,
                "split_total": len(rows_to_insert),
                "release_group_id": expense_id,
                "recorded_by": user.user_id,
                "recorded_by_name": user.name,
                "created_at": now,
                "approved_at": now,
                "approved_by": user.user_id,
                "payment_date": payment_date,
            }
            await db.recorded_expenses.insert_one(row_entry)
        # Skip the legacy single-row insert below.
        skip_legacy_cashbook_insert = True
    else:
        skip_legacy_cashbook_insert = False

    cashbook_entry = {
        "expense_id": expense_id,
        "project_id": wo.get("project_id"),
        "project_name": (project_doc or {}).get("name", ""),
        "category": "labour",
        "expense_type": "labour",
        "description": (
            f"{wo.get('contractor_name', '')} - {' + '.join(affected_stage_names)}"
            if is_multi_stage_bill else
            f"{wo.get('contractor_name', '')} - {target_stage.get('name', '')}"
        ),
        # Feb 20 2026 — `amount` now records the full APPROVED labour
        # expense (₹X), not just the cash-paid portion. Suspense was already
        # captured as a credit when the cheque excess landed in the ledger,
        # so when that suspense is later applied to a new bill it must still
        # show up as labour expense to keep the labour-expense list complete
        # (otherwise the suspense-funded portion vanishes from Expense >
        # Labour entries, exactly what Appala Naidu ₹39,328 case exhibited).
        "amount": approved_amount,
        "cash_paid": cash_paid,
        "approved_amount": approved_amount,
        "suspense_applied": use_suspense,
        "payment_method": cashbook_method_map.get(effective_method, effective_method),
        "transaction_id": bank_ref or cheque_no or "",
        "cheque_no": cheque_no if payment_method == "cheque" else None,
        "cheque_amount": cheque_amount if payment_method == "cheque" else None,
        "bank_ref": bank_ref if payment_method in ("bank", "current_account", "savings_account") else None,
        "vendor_name": wo.get("contractor_name", ""),
        "contractor_id": contractor_id,
        "contractor_type": wo.get("contractor_type", ""),
        "work_order_id": work_order_id,
        "stage_id": stage_id,
        "stage_name": (
            " + ".join(affected_stage_names) if is_multi_stage_bill else target_stage.get("name", "")
        ),
        "is_multi_stage_bill": is_multi_stage_bill,
        "rab_group_id": rab_group_id,
        "linked_request_ids": [pr.get("request_id") for _, pr in siblings_refs],
        "stage_breakdown": [
            {"stage_id": stg.get("stage_id"), "stage_name": stg.get("name"), "amount": float(pr.get("amount", 0)), "request_id": pr.get("request_id")}
            for stg, pr in siblings_refs
        ],
        "request_id": request_id,
        "request_type": "labour_stage_payment",
        "remarks": notes,
        "status": "approved",
        "source": "wo_stage_release",
        "recorded_by": user.user_id,
        "recorded_by_name": user.name,
        "created_at": now,
        "approved_at": now,
        "approved_by": user.user_id,
        "payment_date": payment_date,
    }
    if not skip_legacy_cashbook_insert:
        await db.recorded_expenses.insert_one(cashbook_entry)

    # Mark each selected cheque as consumed (links to this expense; CRE/Accountant
    # views can show "Used for RAB-XX · Contractor"). Idempotent on retries.
    if selected_cheque_docs:
        for ch in selected_cheque_docs:
            await db.cheques.update_one(
                {"cheque_id": ch.get("cheque_id")},
                {"$set": {
                    "used_for_expense_id": expense_id,
                    "used_for_request_id": request_id,
                    "used_for_rab_number": target_pr.get("rab_number"),
                    "used_for_contractor_name": wo.get("contractor_name", ""),
                    "used_at": now,
                    "used_by": user.user_id,
                    "used_by_name": user.name,
                }}
            )

    # Auto-create a labour Payment Schedule entry for tracking on the project's
    # Payment Schedule view. Idempotent: keyed off (project_id, request_id).
    try:
        existing_ps = await db.payment_stages.find_one({"project_id": wo.get("project_id"), "rab_request_id": request_id}, {"_id": 0})
        if not existing_ps:
            ps_id = f"ps_rab_{uuid.uuid4().hex[:10]}"
            await db.payment_stages.insert_one({
                "stage_id": ps_id,
                "project_id": wo.get("project_id"),
                "project_name": (project_doc or {}).get("name", ""),
                "stage_name": f"{target_pr.get('rab_number','RAB')} · {wo.get('contractor_name','')} · {target_stage.get('name','')}",
                "amount": approved_amount,
                "due_date": payment_date,
                "status": "paid",
                "workflow_status": "paid",
                "category": "labour",
                "kind": "labour_rab",
                "rab_request_id": request_id,
                "rab_number": target_pr.get("rab_number"),
                "work_order_id": work_order_id,
                "labour_stage_id": stage_id,
                "contractor_id": contractor_id,
                "contractor_name": wo.get("contractor_name", ""),
                "expense_id": expense_id,
                "payment_method": cashbook_method_map.get(payment_method, payment_method),
                "is_locked": True,
                "is_auto_generated": True,
                "paid_at": now,
                "paid_by": user.user_id,
                "paid_by_name": user.name,
                "created_at": now,
                "updated_at": now,
            })
    except Exception as e:
        logger.warning(f"Failed to auto-create payment_stages entry for {request_id}: {e}")

    # Notify SE that payment is released
    try:
        proj_team_doc = await db.projects.find_one({"project_id": wo.get("project_id")}, {"_id": 0, "team": 1})
        team_obj = (proj_team_doc or {}).get("team") or {}
        se_id = team_obj.get("site_engineer") or team_obj.get("sr_site_engineer")
        if se_id:
            await create_notification(se_id, f"{target_pr.get('rab_number','RAB')} — Payment Released",
                f"₹{approved_amount:,.0f} released for {wo.get('contractor_name','')} - {target_stage.get('name','')}",
                link="/site-engineer")
    except Exception:
        pass

    return {
        "message": "Payment released",
        "approved_amount": approved_amount,
        "expense_id": expense_id,
        "cash_paid": cash_paid,
        "cheque_excess_to_suspense": cheque_excess,
        "suspense_used": use_suspense,
    }


@router.get("/labour-contractor-payments/summary")
async def labour_contractor_payment_summary(user: User = Depends(get_current_user)):
    """Cross-project payment summary per contractor — accountant/planning/super-admin only."""
    if user.role not in [UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    work_orders = await db.project_work_orders.find({"is_active": {"$ne": False}}, {"_id": 0}).to_list(2000)
    proj_ids = list({wo.get("project_id") for wo in work_orders})
    # Feb 28 2026 — exclude soft-deleted projects (is_deleted=true) so their
    # work-order rows disappear from Contractor Summary. Previously the query
    # returned every project regardless of delete state, letting rows like
    # "Swathi 60L G+2" and "Mani Demo Project - Onbording" persist after
    # deletion.
    projects = {
        p["project_id"]: p
        for p in await db.projects.find(
            {
                "project_id": {"$in": proj_ids},
                "is_deleted": {"$ne": True},
                "deleted": {"$ne": True},
                "status": {"$ne": "deleted"},
            },
            {"_id": 0, "project_id": 1, "name": 1},
        ).to_list(2000)
    }
    # Load contractor master so we can hide inactive/deleted entries from the
    # summary (they still linger in old work orders otherwise). Feb 28 2026.
    inactive_contractors = await db.labour_contractors.find(
        {"$or": [{"is_active": False}, {"is_deleted": True}, {"deleted": True}, {"status": "deleted"}]},
        {"_id": 0, "contractor_id": 1, "name": 1},
    ).to_list(500)
    inactive_ids = {c.get("contractor_id") for c in inactive_contractors if c.get("contractor_id")}
    inactive_names = {(c.get("name") or "").strip().lower() for c in inactive_contractors if c.get("name")}

    # Drop orphan work orders whose project no longer exists in db.projects.
    # These slip in when a project is hard-deleted but its work-order docs are
    # left behind, causing rows like "Kumar Masonry Works → (no project)" to
    # surface in the Contractor Summary.
    live_pids = set(projects.keys())
    work_orders = [wo for wo in work_orders if wo.get("project_id") in live_pids]

    by_contractor = {}
    for wo in work_orders:
        cid = wo.get("contractor_id") or wo.get("contractor_name")
        if not cid:
            continue
        # Skip work orders belonging to deleted / inactive contractors.
        if wo.get("contractor_id") in inactive_ids:
            continue
        if (wo.get("contractor_name") or "").strip().lower() in inactive_names and not wo.get("contractor_id"):
            continue
        bucket = by_contractor.setdefault(cid, {
            "contractor_id": wo.get("contractor_id"),
            "contractor_name": wo.get("contractor_name", ""),
            "contractor_type": wo.get("contractor_type", ""),
            "projects": [],
            "total_value": 0.0,
            "paid_amount": 0.0,
            "pending_amount": 0.0,
        })
        proj_name = (projects.get(wo.get("project_id")) or {}).get("name") or wo.get("project_name", "")
        if proj_name and proj_name not in bucket["projects"]:
            bucket["projects"].append(proj_name)
        bucket["total_value"] += float(wo.get("total_value", 0))
        for stage in wo.get("stages", []):
            for pr in stage.get("payment_requests", []) or []:
                if pr.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"]:
                    bucket["pending_amount"] += float(pr.get("amount", 0))

    # Feb 28 2026 — Compute paid_amount from recorded_expenses (source of truth
    # in the Cashbook) rather than the cached wo.paid_amount which can drift
    # after reversals / cheque bounces / manual adjustments. Every approved
    # labour recorded_expense whose project is still live counts.
    _EXCLUDED_STATUSES = {"rejected", "accountant_rejected", "accounts_rejected", "under_correction", "cheque_bounced"}
    labour_expenses = await db.recorded_expenses.find(
        {"category": "labour"},
        {"_id": 0, "contractor_id": 1, "contractor_name": 1, "vendor_name": 1, "amount": 1, "project_id": 1, "status": 1},
    ).to_list(10000)
    for rx in labour_expenses:
        if (rx.get("status") or "").lower() in _EXCLUDED_STATUSES:
            continue
        pid = rx.get("project_id")
        if pid and pid not in live_pids:
            continue  # drop payments to deleted projects
        cid = rx.get("contractor_id") or rx.get("contractor_name") or rx.get("vendor_name")
        if not cid or cid not in by_contractor:
            # Match by name when contractor_id not stored on the expense.
            name_lc = (rx.get("contractor_name") or rx.get("vendor_name") or "").strip().lower()
            if name_lc:
                for bucket in by_contractor.values():
                    if (bucket.get("contractor_name") or "").strip().lower() == name_lc:
                        bucket["paid_amount"] += float(rx.get("amount") or 0)
                        break
            continue
        by_contractor[cid]["paid_amount"] += float(rx.get("amount") or 0)

    rows = []
    for cid, bucket in by_contractor.items():
        bucket["balance"] = bucket["total_value"] - bucket["paid_amount"]
        bucket["suspense_balance"] = await _get_contractor_suspense_balance(bucket.get("contractor_id"))
        rows.append(bucket)
    rows.sort(key=lambda r: r.get("contractor_name", "").lower())
    return {"count": len(rows), "rows": rows}


@router.get("/labour-contractor-payments/{contractor_id}/ledger")
async def labour_contractor_payment_ledger(contractor_id: str, user: User = Depends(get_current_user)):
    """Comprehensive activity timeline for a single contractor — mirrors
    /material-vendor-payments/{key}/ledger. Combines:
      • Work Orders issued (per project)
      • Payment requests still pending in the queue
      • Payments released (recorded_expenses / labour category)
      • Suspense entries (signed — +credit / −debit)
    Sorted newest first. Feb 28 2026.
    """
    if user.role not in [UserRole.ACCOUNTANT, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    contractor = await db.labour_contractors.find_one({"contractor_id": contractor_id}, {"_id": 0})
    contractor_name = (contractor or {}).get("name") or contractor_id
    name_lc = (contractor_name or "").strip().lower()

    # Live projects only — hide entries from soft-deleted projects.
    projects_list = await db.projects.find(
        {
            "is_deleted": {"$ne": True},
            "deleted": {"$ne": True},
            "status": {"$ne": "deleted"},
        },
        {"_id": 0, "project_id": 1, "name": 1},
    ).to_list(2000)
    project_map = {p["project_id"]: p.get("name") for p in projects_list}
    live_pids = set(project_map.keys())

    def _project_ok(pid: Optional[str]) -> bool:
        return not pid or pid in live_pids

    def _match_contractor(doc: Dict[str, Any]) -> bool:
        if doc.get("contractor_id") and doc.get("contractor_id") == contractor_id:
            return True
        cname = (doc.get("contractor_name") or doc.get("vendor_name") or "").strip().lower()
        return bool(name_lc) and cname == name_lc

    (work_orders, recorded_payments, suspense_entries) = await asyncio.gather(
        db.project_work_orders.find({"is_active": {"$ne": False}}, {"_id": 0}).to_list(2000),
        db.recorded_expenses.find({"category": "labour"}, {"_id": 0}).to_list(5000),
        # Labour suspense lives in `contractor_suspense_ledger`. We filter it
        # further below (only entries whose reference_id → live expense).
        db.contractor_suspense_ledger.find({}, {"_id": 0}).to_list(5000),
    )

    # Feb 28 2026 — Compute live payment_request IDs for THIS contractor from
    # the labour recorded_expenses so we can drop orphan suspense rows whose
    # underlying release-expense no longer exists.
    _CTR_LIVE_PRS: set = set()
    _EXCL_STATUS = {"rejected", "accountant_rejected", "accounts_rejected", "under_correction", "cheque_bounced"}
    for exp in recorded_payments:
        if not _match_contractor(exp):
            continue
        if (exp.get("status") or "").lower() in _EXCL_STATUS or exp.get("is_deleted"):
            continue
        if exp.get("request_id"):
            _CTR_LIVE_PRS.add(exp["request_id"])
        for pr in (exp.get("linked_request_ids") or []):
            _CTR_LIVE_PRS.add(pr)

    _EXCLUDED_EXPENSE_STATUSES = {"rejected", "accountant_rejected", "accounts_rejected", "under_correction", "cheque_bounced"}
    timeline: List[Dict[str, Any]] = []

    for wo in work_orders:
        if not _match_contractor(wo):
            continue
        if not _project_ok(wo.get("project_id")):
            continue
        proj_name = project_map.get(wo.get("project_id")) or wo.get("project_name", "")
        timeline.append({
            "date": wo.get("created_at") or wo.get("issued_at"),
            "type": "wo",
            "source_type": "work_order",
            "amount": float(wo.get("total_value") or 0),
            "project": proj_name,
            "status": wo.get("status"),
            "reference": wo.get("work_order_id"),
            "notes": f"Work Order — {len(wo.get('stages', []))} stage(s)",
        })
        for stage in wo.get("stages", []) or []:
            for pr in stage.get("payment_requests", []) or []:
                status = (pr.get("status") or "").lower()
                # pending requests
                if status in ("requested", "pm_approved", "qc_approved", "planning_approved"):
                    # Feb 28 2026 — Surface WHERE the request is stuck so
                    # accountants can chase the right person.
                    _pending_with_map = {
                        "requested": "PM",
                        "pm_approved": "QC",
                        "qc_approved": "Planning",
                        "planning_approved": "Accountant",
                    }
                    pending_with = _pending_with_map.get(status, status.replace("_", " ").title())
                    timeline.append({
                        "date": pr.get("requested_at") or pr.get("created_at"),
                        "type": "request",
                        "source_type": "payment_request",
                        "amount": float(pr.get("amount") or 0),
                        "project": proj_name,
                        "status": status,
                        "pending_with": pending_with,
                        "reference": pr.get("request_id"),
                        "notes": f"Stage: {stage.get('name') or stage.get('stage_name') or '—'} — pending with {pending_with}",
                    })

    for rx in recorded_payments:
        if not _match_contractor(rx):
            continue
        if not _project_ok(rx.get("project_id")):
            continue
        if (rx.get("status") or "").lower() in _EXCLUDED_EXPENSE_STATUSES:
            continue
        proj_name = rx.get("project_name") or project_map.get(rx.get("project_id"), "")
        timeline.append({
            "date": rx.get("payment_date") or rx.get("created_at"),
            "type": "payment",
            "source_type": "recorded_expense",
            "amount": float(rx.get("amount") or 0),
            "project": proj_name,
            "status": rx.get("status"),
            "payment_mode": rx.get("payment_method") or rx.get("payment_mode"),
            "reference": rx.get("cheque_number") or rx.get("reference_number") or rx.get("expense_id"),
            "notes": rx.get("description") or "Labour payment",
        })

    for se in suspense_entries:
        if not _match_contractor(se):
            continue
        if not _project_ok(se.get("project_id")):
            continue
        # Feb 28 2026 — only show entries backed by a live recorded_expense.
        st = (se.get("source_type") or "").lower()
        if st.startswith("expense_delete_reversal") or st.startswith("susp_heal"):
            continue
        ref = se.get("reference_id")
        if not ref or ref not in _CTR_LIVE_PRS:
            continue
        # contractor_suspense_ledger rows have `type: credit | debit` (unsigned
        # amount). Convert to signed: credit = +ve (we owe contractor), debit
        # = -ve (contractor spent from credit).
        raw_type = (se.get("type") or se.get("movement") or "").lower()
        raw_amt = float(se.get("amount") or 0)
        # Skip near-zero float-noise entries — they show up as a meaningless
        # "Suspense ₹0" line in the Activity Timeline (mirrors the Material
        # Vendor ledger fix).
        if abs(raw_amt) < 0.5:
            continue
        signed = raw_amt if raw_type == "credit" else -raw_amt
        # Jul 31 2026 — Every contractor suspense credit in this flow
        # originates from a cheque-excess (see the release handler above,
        # which only ever writes source_type="cheque_excess" credits), so
        # "Mode: Cheque" is accurate for both the credit and any debit that
        # later draws on it — mirrors the Material Vendor Mode fix.
        st_source = (se.get("source_type") or "").lower()
        _mode = "cheque" if st_source in ("cheque_excess", "release") else None
        timeline.append({
            "date": se.get("date") or se.get("created_at"),
            "type": "suspense",
            "source_type": se.get("source_type") or "suspense_entry",
            "amount": signed,
            "project": project_map.get(se.get("project_id"), "") or se.get("project_name", ""),
            "status": raw_type,
            "payment_mode": _mode,
            "reference": se.get("cheque_no"),
            "notes": se.get("notes") or se.get("description") or se.get("remarks") or ("Suspense " + raw_type),
            "reference": se.get("cheque_no") or se.get("reference_id") or se.get("ledger_id"),
        })

    timeline.sort(key=lambda l: (l.get("date") or ""), reverse=True)
    return {"ledger": timeline, "count": len(timeline), "contractor_name": contractor_name}




@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/open")
async def wo_open_stage(project_id: str, work_order_id: str, stage_id: str, user: User = Depends(get_current_user)):
    """Planning opens a stage so Site Engineer can request payment for it."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can open stages")

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    now = datetime.now(timezone.utc).isoformat()
    updated = False
    target_stage_name = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            stage["is_open"] = True
            stage["opened_by"] = user.user_id
            stage["opened_by_name"] = user.name
            stage["opened_at"] = now
            # Clear any pending open-request
            stage["open_requested"] = False
            stage["open_request_resolved_at"] = now
            target_stage_name = stage.get("name")
            updated = True
            break

    if not updated:
        raise HTTPException(status_code=404, detail="Stage not found")

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )
    # Mirror into legacy labour_work_orders (SE WorkOrderTab data source) — match by stage_name.
    if target_stage_name:
        await _mirror_stage_open_state(project_id, target_stage_name, is_open=True, user=user, now=now)
    return {"message": "Stage opened for Site Engineer"}


async def _mirror_stage_open_state(project_id: str, stage_name: str, is_open: bool, user: User, now: str) -> None:
    """Match a stage by name across labour_work_orders (legacy SE-facing) and toggle is_open."""
    legacy_wos = await db.labour_work_orders.find({"project_id": project_id}, {"_id": 0}).to_list(200)
    for lwo in legacy_wos:
        changed = False
        for st in lwo.get("payment_stages") or []:
            if (st.get("stage_name") or "").strip().lower() == (stage_name or "").strip().lower():
                st["is_open"] = is_open
                if is_open:
                    st["opened_by_name"] = user.name
                    st["opened_at"] = now
                else:
                    st["locked_by_name"] = user.name
                    st["locked_at"] = now
                changed = True
        if changed:
            await db.labour_work_orders.update_one(
                {"work_order_id": lwo["work_order_id"], "project_id": project_id},
                {"$set": {"payment_stages": lwo["payment_stages"], "updated_at": now}}
            )


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/lock")
async def wo_lock_stage(project_id: str, work_order_id: str, stage_id: str, user: User = Depends(get_current_user)):
    """Planning locks a previously-opened stage so it disappears from SE view."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can lock stages")

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    now = datetime.now(timezone.utc).isoformat()
    updated = False
    target_stage_name = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            if stage.get("status") == "approved":
                raise HTTPException(status_code=400, detail="Approved (paid) stage cannot be locked")
            stage["is_open"] = False
            stage["locked_by"] = user.user_id
            stage["locked_by_name"] = user.name
            stage["locked_at"] = now
            target_stage_name = stage.get("name")
            updated = True
            break

    if not updated:
        raise HTTPException(status_code=404, detail="Stage not found")

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )
    if target_stage_name:
        await _mirror_stage_open_state(project_id, target_stage_name, is_open=False, user=user, now=now)
    return {"message": "Stage locked"}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/request-open")
async def wo_request_stage_open(project_id: str, work_order_id: str, stage_id: str, data: dict = None, user: User = Depends(get_current_user)):
    """Site Engineer requests Planning to open this stage."""
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.PROJECT_MANAGER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    data = data or {}

    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    now = datetime.now(timezone.utc).isoformat()
    target_stage = None
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            target_stage = stage
            if stage.get("is_open"):
                raise HTTPException(status_code=400, detail="Stage is already open")
            stage["open_requested"] = True
            stage["open_requested_by"] = user.user_id
            stage["open_requested_by_name"] = user.name
            stage["open_requested_at"] = now
            stage["open_request_notes"] = data.get("notes", "")
            break
    if not target_stage:
        raise HTTPException(status_code=404, detail="Stage not found")

    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )

    # Notify Planning team
    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
    planning_users = await db.users.find(
        {**holding([UserRole.PLANNING.value, UserRole.SUPER_ADMIN.value]), "is_active": {"$ne": False}},
        {"_id": 0, "user_id": 1}
    ).to_list(20)
    for pu in planning_users:
        try:
            notif = Notification(
                user_id=pu.get("user_id"),
                title="Stage Open Request",
                message=f"{user.name} requested to open '{target_stage.get('name','')}' for {wo.get('contractor_name','')} ({(project or {}).get('name','')})",
                link=f"/planning-board",
            )
            notif_dict = notif.model_dump()
            notif_dict["created_at"] = notif_dict["created_at"].isoformat()
            await db.notifications.insert_one(notif_dict)
        except Exception:
            pass

    return {"message": "Open request sent to Planning"}


@router.get("/planning/stage-open-requests")
async def planning_stage_open_requests(user: User = Depends(get_current_user)):
    """Planning queue of stages that Site Engineers want opened."""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN, UserRole.GENERAL_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    work_orders = await db.project_work_orders.find(
        {"is_active": {"$ne": False}, "stages.open_requested": True},
        {"_id": 0}
    ).to_list(500)

    project_ids = list({wo.get("project_id") for wo in work_orders if wo.get("project_id")})
    projects = {p["project_id"]: p for p in await db.projects.find(
        {"project_id": {"$in": project_ids}}, {"_id": 0, "project_id": 1, "name": 1}
    ).to_list(500)}

    out = []
    for wo in work_orders:
        proj = projects.get(wo.get("project_id"), {})
        for stage in wo.get("stages", []) or []:
            if not stage.get("open_requested") or stage.get("is_open"):
                continue
            out.append({
                "project_id": wo.get("project_id"),
                "project_name": proj.get("name") or wo.get("project_name", ""),
                "work_order_id": wo.get("work_order_id"),
                "contractor_name": wo.get("contractor_name", ""),
                "contractor_type": wo.get("contractor_type", ""),
                "stage_id": stage.get("stage_id"),
                "stage_name": stage.get("name", ""),
                "stage_amount": stage.get("amount", 0),
                "requested_by_name": stage.get("open_requested_by_name", ""),
                "requested_at": stage.get("open_requested_at"),
                "notes": stage.get("open_request_notes", ""),
            })
    out.sort(key=lambda r: r.get("requested_at") or "", reverse=True)
    return {"count": len(out), "requests": out}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/approve")
async def wo_approve_stage(project_id: str, work_order_id: str, stage_id: str, data: dict, user: User = Depends(get_current_user)):
    """4-level approval for a specific payment request within a stage: SE Request -> PM Approve -> Planning Approve -> Accountant Process"""
    allowed = [UserRole.PROJECT_MANAGER, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.ACCOUNTANT, UserRole.SUPER_ADMIN]
    if user.role not in allowed:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    now = datetime.now(timezone.utc).isoformat()
    action = data.get("action", "approve")
    request_id = data.get("request_id")  # specific payment request to approve
    
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            # New system: work with payment_requests array
            if stage.get("payment_requests"):
                target_pr = None
                if request_id:
                    target_pr = next((pr for pr in stage["payment_requests"] if pr.get("request_id") == request_id), None)
                else:
                    # Find the first request in the appropriate status for this approver
                    status_map = {
                        UserRole.PROJECT_MANAGER: "requested",
                        UserRole.PLANNING: "pm_approved",
                        UserRole.ACCOUNTANT: "planning_approved",
                    }
                    target_statuses = [status for role, status in status_map.items() if user.role == role]
                    if target_statuses:
                        target_pr = next((pr for pr in stage["payment_requests"] if pr.get("status") in target_statuses), None)
                    elif user.role == UserRole.SUPER_ADMIN:
                        target_pr = next((pr for pr in stage["payment_requests"] if pr.get("status") not in ["approved", "rejected"]), None)
                
                if not target_pr:
                    raise HTTPException(status_code=400, detail="No matching payment request found for your role")
                
                if action == "reject":
                    target_pr["status"] = "rejected"
                    target_pr["rejection_reason"] = data.get("notes", f"Rejected by {user.role}")
                    target_pr["rejected_by"] = user.user_id
                    target_pr["rejected_at"] = now
                elif action == "approve":
                    current = target_pr["status"]
                    if user.role == UserRole.PROJECT_MANAGER and current == "requested":
                        target_pr["status"] = "pm_approved"
                        target_pr["pm_approved_by"] = user.user_id
                        target_pr["pm_approved_at"] = now
                        target_pr["pm_notes"] = data.get("notes", "")
                    elif user.role == UserRole.PLANNING and current == "pm_approved":
                        # Planning may approve a different amount with reason.
                        # If approved_amount exceeds the available balance, the overflow is auto-deducted from the NEXT stage.
                        approved_amount = data.get("approved_amount")
                        try:
                            approved_amount = float(approved_amount) if approved_amount not in (None, "") else target_pr.get("amount", 0)
                        except (ValueError, TypeError):
                            approved_amount = target_pr.get("amount", 0)
                        if approved_amount <= 0:
                            raise HTTPException(status_code=400, detail="Approved amount must be positive")

                        # Compute current stage balance for overflow detection
                        released_so_far = sum(p.get("approved_amount", 0) for p in stage["payment_requests"] if p.get("status") == "approved")
                        pending_so_far = sum(p.get("amount", 0) for p in stage["payment_requests"] if p.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"] and p.get("request_id") != target_pr.get("request_id"))
                        carryover = float(stage.get("carryover_deduction", 0))
                        stage_balance = float(stage.get("amount", 0)) - released_so_far - pending_so_far - carryover
                        overflow = max(0.0, approved_amount - stage_balance)

                        if overflow > 0.01:
                            # Find next stage (by order in array)
                            stage_idx = wo["stages"].index(stage)
                            next_stage = wo["stages"][stage_idx + 1] if stage_idx + 1 < len(wo["stages"]) else None
                            if not next_stage:
                                raise HTTPException(status_code=400, detail="No next stage to absorb the overflow. Cannot approve more than total work order balance.")
                            # Validate next stage capacity
                            ns_released = sum(p.get("approved_amount", 0) for p in (next_stage.get("payment_requests") or []) if p.get("status") == "approved")
                            ns_carry = float(next_stage.get("carryover_deduction", 0))
                            ns_capacity = float(next_stage.get("amount", 0)) - ns_released - ns_carry
                            if overflow > ns_capacity + 0.01:
                                raise HTTPException(status_code=400, detail=f"Overflow ₹{overflow:,.0f} exceeds next stage's capacity ₹{ns_capacity:,.0f}")
                            # Deduct from next stage
                            next_stage["carryover_deduction"] = ns_carry + overflow
                            target_pr["overflow_to_next_stage"] = overflow
                            target_pr["overflow_target_stage_id"] = next_stage.get("stage_id")
                            target_pr["overflow_target_stage_name"] = next_stage.get("name")
                            target_pr["exceeds_balance"] = True

                        target_pr["status"] = "planning_approved"
                        target_pr["original_amount"] = target_pr.get("amount", 0)
                        target_pr["amount"] = approved_amount
                        target_pr["planning_approved_amount"] = approved_amount
                        if abs(approved_amount - target_pr.get("original_amount", 0)) > 0.01:
                            target_pr["planning_amount_changed"] = True
                            target_pr["planning_change_reason"] = data.get("notes", "")
                        target_pr["planning_approved_by"] = user.user_id
                        target_pr["planning_approved_at"] = now
                        target_pr["planning_notes"] = data.get("notes", "")
                    elif user.role == UserRole.ACCOUNTANT and current == "planning_approved":
                        approved_amount = data.get("approved_amount", target_pr.get("amount", 0))
                        target_pr["status"] = "approved"
                        target_pr["approved_amount"] = approved_amount
                        target_pr["accountant_approved_by"] = user.user_id
                        target_pr["accountant_approved_at"] = now
                        target_pr["accountant_notes"] = data.get("notes", "")
                        wo["paid_amount"] = wo.get("paid_amount", 0) + approved_amount
                        # Update stage released amount
                        stage["amount_released"] = sum(pr.get("approved_amount", 0) for pr in stage["payment_requests"] if pr.get("status") == "approved")
                    elif user.role == UserRole.SUPER_ADMIN:
                        approved_amount = data.get("approved_amount", target_pr.get("amount", 0))
                        target_pr["status"] = "approved"
                        target_pr["approved_amount"] = approved_amount
                        target_pr["accountant_approved_by"] = user.user_id
                        target_pr["accountant_approved_at"] = now
                        wo["paid_amount"] = wo.get("paid_amount", 0) + approved_amount
                        stage["amount_released"] = sum(pr.get("approved_amount", 0) for pr in stage["payment_requests"] if pr.get("status") == "approved")
                    else:
                        raise HTTPException(status_code=400, detail=f"Cannot {action} request in '{current}' status with role '{user.role}'")
                
                # Recalc pending
                stage["amount_pending"] = sum(pr.get("amount", 0) for pr in stage["payment_requests"] if pr.get("status") in ["requested", "pm_approved", "qc_approved", "planning_approved"])
                break
            else:
                # Legacy: single stage status (backward compatible)
                current = stage["status"]
                if action == "reject":
                    stage["status"] = "rejected"
                    stage["rejection_reason"] = data.get("notes", f"Rejected by {user.role}")
                    stage["rejected_by"] = user.user_id
                    stage["rejected_at"] = now
                    break
                if action == "approve":
                    if user.role == UserRole.PROJECT_MANAGER and current == "requested":
                        stage["status"] = "pm_approved"
                        stage["pm_approved_by"] = user.user_id
                        stage["pm_approved_at"] = now
                        stage["pm_notes"] = data.get("notes", "")
                    elif user.role == UserRole.PLANNING and current == "pm_approved":
                        stage["status"] = "planning_approved"
                        stage["planning_approved_by"] = user.user_id
                        stage["planning_approved_at"] = now
                        stage["planning_notes"] = data.get("notes", "")
                    elif user.role == UserRole.ACCOUNTANT and current == "planning_approved":
                        approved_amount = data.get("approved_amount", stage.get("amount", 0))
                        stage["status"] = "approved"
                        stage["approved_amount"] = approved_amount
                        stage["accountant_approved_by"] = user.user_id
                        stage["accountant_approved_at"] = now
                        stage["accountant_notes"] = data.get("notes", "")
                        wo["paid_amount"] = wo.get("paid_amount", 0) + approved_amount
                    elif user.role == UserRole.SUPER_ADMIN:
                        approved_amount = data.get("approved_amount", stage.get("amount", 0))
                        stage["status"] = "approved"
                        stage["approved_amount"] = approved_amount
                        wo["paid_amount"] = wo.get("paid_amount", 0) + approved_amount
                    else:
                        raise HTTPException(status_code=400, detail=f"Cannot {action} stage in '{current}' status with role '{user.role}'")
                break
    
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "paid_amount": wo.get("paid_amount", 0), "updated_at": now}}
    )
    return {"message": f"Stage payment request {action}d successfully"}


@router.patch("/projects/{project_id}/work-orders/{work_order_id}/stages/{stage_id}/revert")
async def wo_revert_rejected_stage(project_id: str, work_order_id: str, stage_id: str, user: User = Depends(get_current_user)):
    """Revert a rejected stage back to pending so SE can re-request"""
    if user.role not in [UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")
    
    wo = await db.project_work_orders.find_one({"work_order_id": work_order_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    
    now = datetime.now(timezone.utc).isoformat()
    for stage in wo.get("stages", []):
        if stage.get("stage_id") == stage_id:
            if stage["status"] != "rejected":
                raise HTTPException(status_code=400, detail="Stage is not rejected")
            stage["status"] = "pending"
            stage["requested_by"] = None
            stage["requested_at"] = None
            stage["rejection_reason"] = None
            stage["rejected_by"] = None
            stage["rejected_at"] = None
            break
    
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {"stages": wo["stages"], "updated_at": now}}
    )
    return {"message": "Stage reverted to pending"}


# Legacy distinct-string endpoint removed — the authoritative
# /api/contractor-types now lives in routes/procurement.py and returns
# full objects { type_id, name, description, contractor_count }.


# ==================== WORK ORDER FREEZE & REASSIGN ====================
# (resend / random / hashlib / SENDER_EMAIL are initialised at the top of the module)


class FreezeReassignRequest(BaseModel):
    otp: str
    new_contractor_id: str
    scope_items: List[WorkOrderScopeItem] = []
    stages: List[WorkOrderStage] = []
    additional_work: List[WorkOrderAdditionalItem] = []
    notes: Optional[str] = ""


@router.post("/projects/{project_id}/work-orders/{work_order_id}/freeze/send-otp")
async def wo_freeze_send_otp(project_id: str, work_order_id: str, user: User = Depends(get_current_user)):
    """Send OTP to current Planning user's email to authorize freeze"""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Only Planning can freeze work orders")

    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id, "is_active": {"$ne": False}}, {"_id": 0}
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    if wo.get("status") == "frozen":
        raise HTTPException(status_code=400, detail="Work order is already frozen")

    # Check if there are any non-paid stages to carry over
    balance_stages = [s for s in wo.get("stages", []) if s.get("status") != "approved"]
    if not balance_stages:
        raise HTTPException(status_code=400, detail="No balance stages to reassign — all stages are already paid")

    otp_code = str(random.randint(100000, 999999))
    otp_hash = hashlib.sha256(otp_code.encode()).hexdigest()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    # Store OTP
    await db.freeze_otps.delete_many({"user_id": user.user_id, "work_order_id": work_order_id})
    await db.freeze_otps.insert_one({
        "user_id": user.user_id,
        "work_order_id": work_order_id,
        "project_id": project_id,
        "otp_hash": otp_hash,
        "expires_at": expires_at.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat()
    })

    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "email": 1, "name": 1})
    user_email = (user_doc or {}).get("email", "")
    user_name = (user_doc or {}).get("name", "User")

    if resend.api_key and user_email:
        try:
            params = {
                "from": SENDER_EMAIL,
                "to": [user_email],
                "subject": f"Work Order Freeze OTP - {wo.get('contractor_name', '')}",
                "html": f"""
                <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto;">
                    <div style="background: #1F2937; padding: 16px; text-align: center;">
                        <h2 style="margin: 0; color: #FBBF24;">ConstructionOS</h2>
                    </div>
                    <div style="padding: 24px; background: #fff; border: 1px solid #E5E7EB;">
                        <p style="color: #1F2937;">Hi {user_name},</p>
                        <p style="color: #4B5563;">You requested to <strong>freeze</strong> work order for <strong>{wo.get('contractor_name', '')}</strong>.</p>
                        <div style="text-align: center; margin: 24px 0; padding: 16px; background: #FEF3C7; border-radius: 8px;">
                            <p style="margin: 0; color: #92400E; font-size: 13px;">Your OTP Code</p>
                            <p style="margin: 8px 0 0; font-size: 32px; font-weight: bold; letter-spacing: 6px; color: #1F2937;">{otp_code}</p>
                        </div>
                        <p style="color: #9CA3AF; font-size: 12px;">This OTP expires in 10 minutes. If you did not request this, please ignore.</p>
                    </div>
                </div>
                """
            }
            await asyncio.to_thread(resend.Emails.send, params)
            logger.info(f"Freeze OTP sent to {user_email}")
        except Exception as e:
            logger.error(f"Failed to send freeze OTP email: {e}")

    masked_email = user_email[:3] + "***" + user_email[user_email.index("@"):] if user_email and "@" in user_email else "your email"
    return {"message": f"OTP sent to {masked_email}", "expires_in": 600}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/freeze/verify-otp")
async def wo_freeze_verify_otp(project_id: str, work_order_id: str, data: dict, user: User = Depends(get_current_user)):
    """Verify OTP for freeze authorization"""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")

    otp_code = data.get("otp", "")
    if not otp_code:
        raise HTTPException(status_code=400, detail="OTP is required")

    otp_hash = hashlib.sha256(otp_code.encode()).hexdigest()
    record = await db.freeze_otps.find_one({
        "user_id": user.user_id,
        "work_order_id": work_order_id,
        "project_id": project_id,
        "otp_hash": otp_hash
    }, {"_id": 0})

    if not record:
        raise HTTPException(status_code=400, detail="Invalid OTP")

    if datetime.fromisoformat(record["expires_at"]) < datetime.now(timezone.utc):
        await db.freeze_otps.delete_many({"user_id": user.user_id, "work_order_id": work_order_id})
        raise HTTPException(status_code=400, detail="OTP has expired. Please request a new one.")

    return {"message": "OTP verified", "verified": True}


@router.post("/projects/{project_id}/work-orders/{work_order_id}/freeze/reassign")
async def wo_freeze_and_reassign(project_id: str, work_order_id: str, data: FreezeReassignRequest, user: User = Depends(get_current_user)):
    """Freeze current WO and create new WO with balance stages for new contractor"""
    if user.role not in [UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.SUPER_ADMIN]:
        raise HTTPException(status_code=403, detail="Permission denied")

    # Verify OTP again
    otp_hash = hashlib.sha256(data.otp.encode()).hexdigest()
    otp_record = await db.freeze_otps.find_one({
        "user_id": user.user_id,
        "work_order_id": work_order_id,
        "project_id": project_id,
        "otp_hash": otp_hash
    }, {"_id": 0})
    if not otp_record:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP. Please re-verify.")
    if datetime.fromisoformat(otp_record["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="OTP expired. Please request a new one.")

    # Get current work order
    wo = await db.project_work_orders.find_one(
        {"work_order_id": work_order_id, "project_id": project_id, "is_active": {"$ne": False}}, {"_id": 0}
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")
    if wo.get("status") == "frozen":
        raise HTTPException(status_code=400, detail="Work order is already frozen")

    # Get new contractor
    new_contractor = await db.contractors.find_one({"contractor_id": data.new_contractor_id}, {"_id": 0})
    if not new_contractor:
        raise HTTPException(status_code=404, detail="New contractor not found")

    now = datetime.now(timezone.utc).isoformat()

    # === FREEZE original work order ===
    await db.project_work_orders.update_one(
        {"work_order_id": work_order_id, "project_id": project_id},
        {"$set": {
            "status": "frozen",
            "frozen_at": now,
            "frozen_by": user.user_id,
            "frozen_reason": data.notes or "Contractor replaced",
            "updated_at": now
        }}
    )

    # === CREATE new work order from balance data ===
    scope_total = sum((s.quantity or 0) * (s.unit_rate or 0) for s in data.scope_items)
    additional_total = sum((a.quantity or 0) * (a.unit_rate or 0) for a in data.additional_work)

    scope_items = [{"name": s.name, "unit": s.unit, "quantity": s.quantity, "unit_rate": s.unit_rate, "total": round(s.quantity * s.unit_rate, 2)} for s in data.scope_items]

    stages = []
    for st in data.stages:
        amt = st.value if st.type == "amount" else round(scope_total * st.value / 100, 2)
        stages.append({
            "stage_id": f"wos_{uuid.uuid4().hex[:6]}",
            "name": st.name, "type": st.type, "value": st.value, "amount": amt,
            "status": "pending",
            "requested_by": None, "requested_at": None,
            "pm_approved_by": None, "pm_approved_at": None,
            "planning_approved_by": None, "planning_approved_at": None,
            "accountant_approved_by": None, "accountant_approved_at": None,
            "approved_amount": None, "rejection_reason": None,
        })

    additional = [{"description": a.description, "unit": a.unit, "quantity": a.quantity, "unit_rate": a.unit_rate, "total": round(a.quantity * a.unit_rate, 2)} for a in data.additional_work]

    new_wo = {
        "work_order_id": f"wo_{uuid.uuid4().hex[:8]}",
        "project_id": project_id,
        "project_name": wo.get("project_name", ""),
        "contractor_id": data.new_contractor_id,
        "contractor_name": new_contractor.get("name", ""),
        "contractor_type": new_contractor.get("contractor_type", ""),
        "scope_items": scope_items,
        "scope_total": round(scope_total, 2),
        "stages": stages,
        "additional_work": additional,
        "additional_total": round(additional_total, 2),
        "total_value": round(scope_total + additional_total, 2),
        "paid_amount": 0,
        "notes": data.notes or "",
        "status": "active",
        "is_active": True,
        "reassigned_from": work_order_id,
        "reassigned_contractor": wo.get("contractor_name", ""),
        "created_by": user.user_id,
        "created_at": now,
        "updated_at": now,
    }
    await db.project_work_orders.insert_one(new_wo)
    new_wo.pop("_id", None)

    # Cleanup OTP
    await db.freeze_otps.delete_many({"user_id": user.user_id, "work_order_id": work_order_id})

    return {
        "message": "Work order frozen and reassigned successfully",
        "frozen_work_order_id": work_order_id,
        "new_work_order_id": new_wo["work_order_id"],
        "new_contractor": new_contractor.get("name", ""),
        "balance_stages": len(stages)
    }



# ==================== DAILY LABOUR REPORT (DLR) ====================

class DLREntry(BaseModel):
    type: str  # skilled, semi_skilled, unskilled
    count: int = 0
    day_value: float = 1.0  # 0.5, 1.0, 1.5
    rate_per_day: float = 0.0

class DLRCreate(BaseModel):
    date: str  # YYYY-MM-DD
    entries: List[DLREntry] = []
    notes: Optional[str] = ""
    stage_id: Optional[str] = None
    stage_name: Optional[str] = None
    work_summary: Optional[str] = ""
    date_remark: Optional[str] = ""  # required when DLR Date Module is in "custom" mode AND date != today

@router.post("/projects/{project_id}/work-orders/{wo_id}/dlr")
async def create_dlr(project_id: str, wo_id: str, data: DLRCreate, user: User = Depends(get_current_user)):
    """Site Engineer records daily labour attendance for a work order"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER]:
        raise HTTPException(status_code=403, detail="Only site engineers can record DLR")

    wo = await db.project_work_orders.find_one({"work_order_id": wo_id, "project_id": project_id}, {"_id": 0})
    if not wo:
        raise HTTPException(status_code=404, detail="Work order not found")

    # ---- DLR Date Module enforcement ----
    # Super Admin sets the mode globally:
    #   - "ontime": SE may ONLY record DLR for today (date picker locked client-side too)
    #   - "custom": SE may pick any date but must enter a date_remark explaining the back-date
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    date_remark = (data.date_remark or "").strip()
    if user.role != UserRole.SUPER_ADMIN:
        mode_doc = await db.module_settings.find_one({"module": "dlr_date"}, {"_id": 0}) or {}
        dlr_mode = mode_doc.get("mode") if mode_doc.get("mode") in ("ontime", "custom") else "ontime"
        if dlr_mode == "ontime" and data.date != today:
            raise HTTPException(status_code=400, detail="DLR can only be recorded for today's date. Ask Super Admin to enable Custom DLR mode for back-dated entries.")
        if dlr_mode == "custom" and data.date != today and not date_remark:
            raise HTTPException(status_code=400, detail="Date Remark is required when recording DLR for a date other than today.")

    # Check duplicate for same date + work order
    existing = await db.daily_labour_reports.find_one({
        "work_order_id": wo_id, "date": data.date
    })
    if existing:
        raise HTTPException(status_code=400, detail=f"DLR already recorded for {data.date}. Delete the existing entry first.")

    now = datetime.now(timezone.utc).isoformat()
    entries = []
    total_workers = 0
    total_day_units = 0.0
    total_cost = 0.0

    for e in data.entries:
        if e.count <= 0:
            continue
        cost = round(e.count * e.day_value * e.rate_per_day, 2)
        day_units = round(e.count * e.day_value, 2)
        entries.append({
            "type": e.type,
            "count": e.count,
            "day_value": e.day_value,
            "rate_per_day": e.rate_per_day,
            "day_units": day_units,
            "total_cost": cost,
        })
        total_workers += e.count
        total_day_units += day_units
        total_cost += cost

    # Zero workers is allowed — e.g. a day with no labour on site but the SE
    # still wants to log the DPR stage/work-summary. Stage + Work Summary
    # below stay mandatory either way.

    # Mandatory: Stage + Work Summary (DPR fields unified into DLR)
    stage_id = (data.stage_id or "").strip()
    stage_name = (data.stage_name or "").strip()
    work_summary = (data.work_summary or "").strip()
    if not stage_id or not stage_name:
        raise HTTPException(status_code=400, detail="Current Project Stage is required")
    if not work_summary:
        raise HTTPException(status_code=400, detail="Work Summary is required")

    # Feb 12 2026 — Work-order stages live INLINE on the WO doc (under
    # `project_work_orders.stages[]` with stage_id like "wos_*"), NOT in the
    # `payment_stages` collection. Previously we queried `payment_stages` here
    # and rejected every WO DLR with "stage does not belong to this work
    # order". Validate against the WO's own stages first; fall back to
    # `payment_stages` for legacy callers and to `project_stages` for older
    # mobile builds that still send a project-level id.
    wo_stages = (wo.get("stages") or [])
    inline_stage = next((s for s in wo_stages if s.get("stage_id") == stage_id), None)
    stage_doc = None
    if inline_stage:
        stage_doc = {"name": inline_stage.get("name") or inline_stage.get("stage_name")}
    else:
        stage_doc = await db.payment_stages.find_one(
            {"stage_id": stage_id, "work_order_id": wo_id},
            {"_id": 0, "name": 1, "stage_name": 1},
        )
    if not stage_doc:
        # Fall back to the project-level schedule for legacy callers that
        # still send a project_stages id (older mobile builds).
        stage_doc = await db.project_stages.find_one(
            {"stage_id": stage_id, "project_id": project_id}, {"_id": 0, "stage_name": 1}
        )
    if not stage_doc:
        raise HTTPException(status_code=400, detail="Selected stage does not belong to this work order")
    stage_name = stage_doc.get("name") or stage_doc.get("stage_name") or stage_name

    dlr = {
        "dlr_id": f"dlr_{uuid.uuid4().hex[:8]}",
        "project_id": project_id,
        "work_order_id": wo_id,
        "contractor_id": wo.get("contractor_id", ""),
        "contractor_name": wo.get("contractor_name", ""),
        "date": data.date,
        "entries": entries,
        "total_workers": total_workers,
        "total_day_units": round(total_day_units, 2),
        "total_cost": round(total_cost, 2),
        "notes": data.notes or "",
        "stage_id": stage_id,
        "stage_name": stage_name,
        "work_summary": work_summary,
        "date_remark": date_remark if data.date != today else "",
        "created_by": user.user_id,
        "created_by_name": user.name,
        "created_at": now,
    }
    await db.daily_labour_reports.insert_one(dlr)
    dlr.pop("_id", None)

    # Mirror to daily_progress (DPR) collection for unified reporting under
    # Planning. Uses the DLR's Work Summary at creation time; if the SE adds
    # a dedicated DPR Summary later via the PATCH endpoint below, that
    # summary overrides in the mirror.
    try:
        project_doc = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
        dpr_entry = {
            "progress_id": f"dp_{uuid.uuid4().hex[:12]}",
            "project_id": project_id,
            "project_name": project_doc.get("name") if project_doc else "",
            "site_engineer_id": user.user_id,
            "site_engineer_name": user.name,
            "date": data.date,
            "day": datetime.strptime(data.date, "%Y-%m-%d").strftime("%A") if data.date else "",
            "summary": work_summary,
            "current_stage": stage_name,
            "stage_id": stage_id,
            "source": "dlr",
            "dlr_id": dlr["dlr_id"],
            "work_order_id": wo_id,
            "created_at": now,
        }
        await db.daily_progress.insert_one(dpr_entry)
    except Exception as _e:
        # DPR mirror failure should not block DLR creation
        pass

    return dlr


@router.patch("/projects/{project_id}/work-orders/{wo_id}/dlr/{dlr_id}/dpr")
async def upsert_dlr_dpr(project_id: str, wo_id: str, dlr_id: str, request: Request, user: User = Depends(get_current_user)):
    """Add or update the evening DPR Summary on an existing DLR entry.

    Feb 28 2026 — DPR is a separate DAILY EVENING record captured against a
    DLR entry. Stored in `dpr_summary` field (distinct from `work_summary`
    entered in the morning). Also refreshes the daily_progress mirror using
    the DPR summary when set (falls back to work_summary otherwise).
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")

    body = await request.json()
    summary = (body.get("dpr_summary") or body.get("summary") or "").strip()
    if not summary:
        raise HTTPException(status_code=400, detail="DPR Summary cannot be empty")

    dlr = await db.daily_labour_reports.find_one({"dlr_id": dlr_id, "project_id": project_id, "work_order_id": wo_id})
    if not dlr:
        raise HTTPException(status_code=404, detail="DLR not found")

    now = datetime.now(timezone.utc).isoformat()
    await db.daily_labour_reports.update_one(
        {"dlr_id": dlr_id},
        {"$set": {"dpr_summary": summary, "dpr_updated_at": now, "dpr_updated_by": user.user_id, "dpr_updated_by_name": user.name}},
    )

    # Refresh daily_progress mirror using the new DPR summary
    existing_dpr = await db.daily_progress.find_one({"dlr_id": dlr_id})
    if existing_dpr:
        await db.daily_progress.update_one({"dlr_id": dlr_id}, {"$set": {"summary": summary, "updated_at": now}})
    else:
        project_doc = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1})
        await db.daily_progress.insert_one({
            "progress_id": f"dp_{uuid.uuid4().hex[:12]}",
            "project_id": project_id,
            "project_name": project_doc.get("name") if project_doc else "",
            "site_engineer_id": dlr.get("created_by"),
            "site_engineer_name": dlr.get("created_by_name"),
            "date": dlr.get("date"),
            "day": datetime.strptime(dlr["date"], "%Y-%m-%d").strftime("%A") if dlr.get("date") else "",
            "summary": summary,
            "current_stage": dlr.get("stage_name"),
            "stage_id": dlr.get("stage_id"),
            "source": "dlr",
            "dlr_id": dlr_id,
            "work_order_id": wo_id,
            "created_at": now,
        })

    return {"message": "DPR Summary saved", "dlr_id": dlr_id, "dpr_summary": summary}


@router.get("/projects/{project_id}/work-orders/{wo_id}/dlr")
async def get_wo_dlr(
    project_id: str,
    wo_id: str,
    date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    """Get DLR entries for a specific work order.

    Filters:
      • `date` — exact-day match (legacy, kept for backwards compatibility).
      • `date_from` / `date_to` — inclusive range (preferred for the UI date
        picker). When both are absent the full list is returned.
    """
    query = {"project_id": project_id, "work_order_id": wo_id}
    if date:
        query["date"] = date
    elif date_from or date_to:
        rng = {}
        if date_from:
            rng["$gte"] = date_from
        if date_to:
            rng["$lte"] = date_to
        query["date"] = rng
    entries = await db.daily_labour_reports.find(query, {"_id": 0}).sort("date", -1).to_list(500)
    return entries


@router.delete("/projects/{project_id}/work-orders/{wo_id}/dlr/{dlr_id}")
async def delete_dlr(project_id: str, wo_id: str, dlr_id: str, user: User = Depends(get_current_user)):
    """Delete a DLR entry"""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.SITE_ENGINEER, UserRole.SR_SITE_ENGINEER, UserRole.PROJECT_MANAGER]:
        raise HTTPException(status_code=403, detail="Permission denied")
    result = await db.daily_labour_reports.delete_one({"dlr_id": dlr_id, "project_id": project_id, "work_order_id": wo_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="DLR not found")
    # Remove mirrored DPR entry (if any)
    await db.daily_progress.delete_many({"dlr_id": dlr_id})
    return {"message": "DLR deleted"}


@router.get("/projects/{project_id}/dlr/summary")
async def get_project_dlr_summary(
    project_id: str,
    date: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    """Get DLR summary for entire project - grouped by contractor and date.

    Supports either a single `date` or a `date_from`/`date_to` range
    (used by the Site Engineer DLR & DPR filter).
    """
    query = {"project_id": project_id}
    if date:
        query["date"] = date
    elif date_from or date_to:
        rng: Dict[str, Any] = {}
        if date_from:
            rng["$gte"] = date_from
        if date_to:
            rng["$lte"] = date_to
        if rng:
            query["date"] = rng
    entries = await db.daily_labour_reports.find(query, {"_id": 0}).sort("date", -1).to_list(1000)

    total_workers = sum(e.get("total_workers", 0) for e in entries)
    total_cost = sum(e.get("total_cost", 0) for e in entries)
    total_day_units = sum(e.get("total_day_units", 0) for e in entries)

    by_contractor = {}
    for e in entries:
        cname = e.get("contractor_name", "Unknown")
        if cname not in by_contractor:
            by_contractor[cname] = {"workers": 0, "cost": 0, "day_units": 0, "days": 0}
        by_contractor[cname]["workers"] += e.get("total_workers", 0)
        by_contractor[cname]["cost"] += e.get("total_cost", 0)
        by_contractor[cname]["day_units"] += e.get("total_day_units", 0)
        by_contractor[cname]["days"] += 1

    return {
        "project_id": project_id,
        "date_filter": date,
        "total_entries": len(entries),
        "total_workers": total_workers,
        "total_day_units": round(total_day_units, 2),
        "total_cost": round(total_cost, 2),
        "by_contractor": by_contractor,
        "entries": entries,
    }



# ==================== PAYMENT SCHEDULE TEMPLATES ====================

class PaymentTemplateRow(BaseModel):
    stage_name: str
    percentage: float = 0
    notes: Optional[str] = ""


class PaymentTemplateInput(BaseModel):
    template_name: str
    description: Optional[str] = ""
    rows: List[PaymentTemplateRow] = []


@router.get("/payment-schedule-templates")
async def list_payment_schedule_templates(user: User = Depends(get_current_user)):
    """List all saved Payment Schedule templates."""
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.GENERAL_MANAGER, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Permission denied")
    docs = await db.payment_schedule_templates.find({}, {"_id": 0}).sort("created_at", 1).to_list(100)
    return docs


@router.post("/payment-schedule-templates")
async def create_payment_schedule_template(data: PaymentTemplateInput, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Super Admin / Planning can create templates")
    if not data.template_name.strip():
        raise HTTPException(status_code=400, detail="Template name is required")
    now = datetime.now(timezone.utc).isoformat()
    doc = {
        "template_id": f"pst_{uuid.uuid4().hex[:10]}",
        "template_name": data.template_name.strip(),
        "description": data.description or "",
        "rows": [r.model_dump() for r in data.rows],
        "created_by": user.user_id,
        "created_at": now,
        "updated_at": now,
    }
    await db.payment_schedule_templates.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.patch("/payment-schedule-templates/{template_id}")
async def update_payment_schedule_template(template_id: str, data: PaymentTemplateInput, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Super Admin / Planning can update templates")
    existing = await db.payment_schedule_templates.find_one({"template_id": template_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Template not found")
    await db.payment_schedule_templates.update_one(
        {"template_id": template_id},
        {"$set": {
            "template_name": data.template_name.strip(),
            "description": data.description or "",
            "rows": [r.model_dump() for r in data.rows],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    return {"message": "Template updated", "template_id": template_id}


@router.delete("/payment-schedule-templates/{template_id}")
async def delete_payment_schedule_template(template_id: str, user: User = Depends(get_current_user)):
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON]:
        raise HTTPException(status_code=403, detail="Only Super Admin / Planning can delete templates")
    res = await db.payment_schedule_templates.delete_one({"template_id": template_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"message": "Template deleted"}


class ApplyTemplateInput(BaseModel):
    template_id: str
    mode: str = "append"  # "replace" or "append"


@router.post("/projects/{project_id}/apply-payment-template")
async def apply_payment_template_to_project(project_id: str, data: ApplyTemplateInput, user: User = Depends(get_current_user)):
    """Apply a saved Payment Schedule template to a project.
    mode='replace' deletes all existing pending payment_stages first.
    mode='append'  keeps existing rows and validates total ≤ 100%.
    """
    if user.role not in [UserRole.SUPER_ADMIN, UserRole.PLANNING, UserRole.PLANNING_PERSON, UserRole.PROJECT_MANAGER, UserRole.ACCOUNTANT]:
        raise HTTPException(status_code=403, detail="Permission denied")

    tpl = await db.payment_schedule_templates.find_one({"template_id": data.template_id}, {"_id": 0})
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    rows = tpl.get("rows", [])
    if not rows:
        raise HTTPException(status_code=400, detail="Template has no rows")

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "total_value": 1})
    total_value = (project.get("total_value", 0) or 0) if project else 0

    # Replace mode: delete all stages that have NOT been collected yet AND
    # are not the advance / sales-auto-collected row (so the Sales advance always
    # stays at the top of the schedule).
    if data.mode == "replace":
        await db.payment_stages.delete_many({
            "project_id": project_id,
            "$or": [
                {"status": {"$in": ["pending", "requested"]}},
                {"status": {"$exists": False}},
            ],
            "amount_received": {"$in": [0, None]},
            "is_advance": {"$ne": True},
            "linked_income_id": {"$in": [None, "", False]},
        })

    existing = await db.payment_stages.find({"project_id": project_id}, {"_id": 0, "percentage": 1}).to_list(500)
    existing_pct = sum(s.get("percentage", 0) or 0 for s in existing)
    new_pct = sum((r.get("percentage") or 0) for r in rows)
    if existing_pct + new_pct > 100.01:
        raise HTTPException(
            status_code=400,
            detail=f"Total would exceed 100% (existing {existing_pct}% + template {new_pct}%). Use 'Replace' mode or delete some existing rows first.",
        )

    created = []
    now_iso = datetime.now(timezone.utc).isoformat()
    first_advance_stage_id = None  # Track the FIRST is_advance stage we create
    for r in rows:
        pct = float(r.get("percentage") or 0)
        amount = round((total_value * pct) / 100) if total_value > 0 and pct > 0 else 0
        is_adv = (r.get("stage_name", "") or "").lower().startswith("advance")
        stage_dict = {
            "stage_id": f"ps_{uuid.uuid4().hex[:10]}",
            "project_id": project_id,
            "stage_name": r.get("stage_name", ""),
            "percentage": pct,
            "amount": amount,
            "amount_received": 0,
            "status": "pending",
            "workflow_status": "approved",
            "notes": r.get("notes", ""),
            "is_advance": is_adv,
            "created_by": user.user_id,
            "created_at": now_iso,
        }
        await db.payment_stages.insert_one(stage_dict)
        if is_adv and not first_advance_stage_id:
            first_advance_stage_id = stage_dict["stage_id"]
        stage_dict.pop("_id", None)
        created.append(stage_dict)

    # Auto-rescue orphan Sales token advance incomes by linking them to the
    # newly-created advance stage. Catches two cases on project setup:
    #   1. Income has NULL payment_stage_id (no materialize was ever called)
    #   2. Income's payment_stage_id points to a deleted stage (e.g. a
    #      previously materialized advance stage that was removed via the
    #      Payment Schedule UI — the original Mr Achyuth bug).
    if first_advance_stage_id:
        existing_stage_ids = {
            s["stage_id"] async for s in db.payment_stages.find(
                {"project_id": project_id}, {"_id": 0, "stage_id": 1}
            )
        }
        adv_incomes = await db.income.find(
            {"project_id": project_id, "category": "advance_payment"},
            {"_id": 0, "income_id": 1, "payment_stage_id": 1, "amount": 1},
        ).sort("payment_date", 1).to_list(50)
        # Find first orphan advance income to attach as `linked_income_id`
        chosen_link_id = None
        for adv in adv_incomes:
            psid = adv.get("payment_stage_id")
            if psid in (None, "", False) or psid not in existing_stage_ids:
                await db.income.update_one(
                    {"income_id": adv["income_id"]},
                    {"$set": {"payment_stage_id": first_advance_stage_id}},
                )
                if chosen_link_id is None:
                    chosen_link_id = adv["income_id"]
        if chosen_link_id:
            await db.payment_stages.update_one(
                {"stage_id": first_advance_stage_id, "linked_income_id": {"$in": [None, "", False]}},
                {"$set": {"linked_income_id": chosen_link_id}},
            )

    return {"message": f"Applied template '{tpl.get('template_name')}'", "created": len(created), "mode": data.mode}

# ==================== END PAYMENT SCHEDULE TEMPLATES ====================

# ==================== PROJECT MODULE PERMISSIONS (Super Admin) ====================
# Per-user toggles controlling which Project Detail tabs are visible/accessible.
# Stored on the user document as `project_tab_permissions: {<tab_key>: bool}`.
# Missing keys default to TRUE — i.e. existing users see all tabs until explicitly restricted.

PROJECT_TAB_KEYS = [
    "rough-estimate",       # Estimate
    "scope",                # Final Estimate
    "payments",             # Payment Schedule
    "labours",              # Work Order (Labour)
    "materials",            # Materials
    "payment-summary",      # Payment Summary
    "team",                 # Team
    "construction-stage",   # Pre-Construction Stages
    "project-stages",       # Stages - Project Stages
    "documents",            # Documents
]

PROJECT_TAB_LABELS = {
    "rough-estimate": "Estimate",
    "scope": "Final Estimate",
    "payments": "Payment Schedule",
    "labours": "Work Order (Labour)",
    "materials": "Materials",
    "payment-summary": "Payment Summary",
    "team": "Team",
    "construction-stage": "Pre-Construction Stages",
    "project-stages": "Stages - Project Stages",
    "documents": "Documents",
}

# Roles that ever touch the Project Detail UI. Sales/CRM-only roles are excluded.
_PROJECT_MODULE_ROLES = {
    "super_admin", "gm", "general_manager", "project_manager", "planning",
    "planning_person", "procurement", "accountant", "quality_check",
    "site_engineer", "site_supervisor", "cre", "client_relations_executive",
    "architect", "super_architect", "interior_designer",
}


@router.get("/admin/project-module/users")
async def list_project_module_users(user: User = Depends(get_current_user)):
    """List every active user that can touch the Project Detail page along
    with their current per-tab permission overrides. Super Admin / Super Architect only."""
    if user.role not in ("super_admin", "super_architect"):
        raise HTTPException(status_code=403, detail="Super Admin only")

    users = await db.users.find(
        {"is_active": {"$ne": False}},
        {"_id": 0, "user_id": 1, "name": 1, "email": 1, "role": 1, "extra_roles": 1, "designation": 1, "project_tab_permissions": 1, "created_at": 1},
    ).sort("name", 1).to_list(2000)

    # Always include every project tab key — defaulting to True when missing so
    # the UI can render a complete toggle list out of the box.
    enriched = []
    for u in users:
        # Surface a friendly bucket — designation > role fallback.
        u["display_role"] = u.get("designation") or u.get("role")
        # Hide pure-sales roles entirely; this module is for project management.
        if not any(roles_of(u) == r for r in _PROJECT_MODULE_ROLES):
            continue
        perms = u.get("project_tab_permissions") or {}
        u["project_tab_permissions"] = {k: bool(perms.get(k, True)) for k in PROJECT_TAB_KEYS}
        enriched.append(u)

    return {
        "users": enriched,
        "tabs": [{"key": k, "label": PROJECT_TAB_LABELS[k]} for k in PROJECT_TAB_KEYS],
    }


@router.get("/admin/project-module/me")
async def get_my_project_tab_permissions(user: User = Depends(get_current_user)):
    """Endpoint used by ProjectDetail to fetch the current user's effective
    tab permissions. Super Admin always returns all-true."""
    if user.role == "super_admin":
        return {k: True for k in PROJECT_TAB_KEYS}
    u = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "project_tab_permissions": 1})
    perms = (u or {}).get("project_tab_permissions") or {}
    return {k: bool(perms.get(k, True)) for k in PROJECT_TAB_KEYS}


@router.put("/admin/project-module/users/{target_user_id}/permissions")
async def update_project_module_permissions(
    target_user_id: str,
    body: dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Save a user's tab toggle map. Requires Super Admin password
    confirmation in the body (`{password, permissions}`)."""
    if user.role not in ("super_admin", "super_architect"):
        raise HTTPException(status_code=403, detail="Super Admin only")
    from routes.auth import verify_password as _verify_pw

    password = (body.get("password") or "").strip()
    if not password:
        raise HTTPException(status_code=400, detail="Super Admin password required")
    admin_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 1, "hashed_password": 1})
    pw_hash = (admin_doc or {}).get("password_hash") or (admin_doc or {}).get("hashed_password")
    if not pw_hash or not _verify_pw(password, pw_hash):
        raise HTTPException(status_code=401, detail="Invalid Super Admin password")

    perms = body.get("permissions") or {}
    # Only persist known keys to keep the user document clean.
    clean = {k: bool(perms.get(k, True)) for k in PROJECT_TAB_KEYS}

    target = await db.users.find_one({"user_id": target_user_id}, {"_id": 0, "user_id": 1, "name": 1, "role": 1})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    await db.users.update_one(
        {"user_id": target_user_id},
        {"$set": {
            "project_tab_permissions": clean,
            "project_tab_permissions_updated_at": datetime.now(timezone.utc).isoformat(),
            "project_tab_permissions_updated_by": user.user_id,
        }},
    )
    await create_audit_log(user.user_id, "update", "user_project_permissions", target_user_id, {"permissions": clean})
    return {"message": f"Permissions updated for {target.get('name')}", "permissions": clean}

# ==================== END PROJECT MODULE PERMISSIONS ====================

# ==================== WORKFLOW MASTER (Super Admin) ====================
# Per-role main menu visibility + order, persisted in db.role_menu_config.
# Frontend boards read via /admin/workflow-master/me to dynamically hide tabs.

WORKFLOW_ROLE_CATALOG = {
    "cre": {
        "label": "CRE",
        "menus": [
            {"key": "payment_schedule",   "label": "Payment Schedule"},
            {"key": "final_estimate",     "label": "Final Estimate"},
            {"key": "pre_construction",   "label": "Pre Construction"},
            {"key": "cheques",            "label": "Cheque Management"},
            {"key": "dt_requests",        "label": "DT Requests"},
            {"key": "additional_costs",   "label": "Additional Costs"},
            {"key": "client_logins",      "label": "Client Logins"},
        ],
    },
    "planning": {
        "label": "Planning",
        "menus": [
            {"key": "dashboard",          "label": "Dashboard"},
            {"key": "approvals",          "label": "Approvals"},
            {"key": "projects",           "label": "Projects"},
            {"key": "contractors",        "label": "Contractors"},
            {"key": "vendors",            "label": "Vendors"},
            {"key": "materials",          "label": "Materials"},
        ],
    },
    "planning_person": {
        "label": "Planning Person",
        "menus": [
            {"key": "dashboard",          "label": "Dashboard"},
            {"key": "approvals",          "label": "Approvals"},
            {"key": "projects",           "label": "Projects"},
            {"key": "materials",          "label": "Materials"},
        ],
    },
    "procurement": {
        "label": "Procurement",
        "menus": [
            {"key": "requests",           "label": "Material Requests"},
            {"key": "credit_ledger",      "label": "Credit Ledger"},
            {"key": "vendors",            "label": "Vendors"},
            {"key": "purchase_orders",    "label": "Purchase Orders"},
        ],
    },
    "accountant": {
        "label": "Accountant",
        "menus": [
            {"key": "approvals",          "label": "Approvals"},
            {"key": "cashbook",           "label": "Cashbook"},
            {"key": "payments",           "label": "Payments"},
            {"key": "cheques",            "label": "Cheques"},
            {"key": "vendor_suspense",    "label": "Vendor Suspense"},
            {"key": "payment_schedule",   "label": "Payment Schedule"},
        ],
    },
    "site_engineer": {
        "label": "Site Engineer",
        "menus": [
            {"key": "my_projects",        "label": "My Projects"},
            {"key": "work_orders",        "label": "Work Orders"},
            {"key": "materials",          "label": "Materials"},
            {"key": "attendance",         "label": "Attendance"},
            {"key": "dlr",                "label": "DLR"},
        ],
    },
    "project_manager": {
        "label": "Project Manager",
        "menus": [
            {"key": "my_projects",        "label": "My Projects"},
            {"key": "approvals",          "label": "Approvals"},
            {"key": "petty_cash",         "label": "Petty Cash"},
            {"key": "team",               "label": "Team"},
        ],
    },
    "gm": {
        "label": "General Manager",
        "menus": [
            {"key": "dashboard",          "label": "Dashboard"},
            {"key": "approvals",          "label": "Approvals"},
            {"key": "projects",           "label": "Projects"},
            {"key": "reports",            "label": "Reports"},
        ],
    },
    "general_manager": {
        "label": "General Manager",
        "menus": [
            {"key": "dashboard",          "label": "Dashboard"},
            {"key": "approvals",          "label": "Approvals"},
            {"key": "projects",           "label": "Projects"},
            {"key": "reports",            "label": "Reports"},
        ],
    },
    "quality_check": {
        "label": "Quality Check",
        "menus": [
            {"key": "stages",             "label": "Project Stages"},
        ],
    },
    "architect": {
        "label": "Architect",
        "menus": [
            {"key": "projects",           "label": "Projects"},
            {"key": "documents",          "label": "Documents"},
        ],
    },
    "super_architect": {
        "label": "Super Architect",
        "menus": [
            {"key": "dashboard",          "label": "Dashboard"},
            {"key": "projects",           "label": "Projects"},
            {"key": "drawings",           "label": "Drawings"},
            {"key": "documents",          "label": "Documents"},
            {"key": "team",               "label": "Team"},
            {"key": "approvals",          "label": "Approvals"},
        ],
    },
    "interior_designer": {
        "label": "Interior Designer",
        "menus": [
            {"key": "projects",           "label": "Projects"},
            {"key": "documents",          "label": "Documents"},
        ],
    },
}


async def _merged_role_config(role: str):
    """Merge persisted overrides on top of the seeded catalog. Always returns
    the FULL menu list (with default `enabled=True`) ordered per stored order
    or seeded order."""
    seed = WORKFLOW_ROLE_CATALOG.get(role)
    if not seed:
        return None
    saved = await db.role_menu_config.find_one({"role": role}, {"_id": 0})
    saved_menus = (saved or {}).get("menus") or []
    saved_map = {m.get("key"): m for m in saved_menus}
    # Walk in stored order first (for menus that exist in both), then append
    # any newly-introduced seed keys at the end.
    seen = set()
    ordered = []
    for m in saved_menus:
        key = m.get("key")
        seed_entry = next((s for s in seed["menus"] if s["key"] == key), None)
        if not seed_entry:
            continue  # stale stored entry, drop it
        ordered.append({"key": key, "label": seed_entry["label"], "enabled": bool(m.get("enabled", True))})
        seen.add(key)
    for s in seed["menus"]:
        if s["key"] not in seen:
            override = saved_map.get(s["key"]) or {}
            ordered.append({"key": s["key"], "label": s["label"], "enabled": bool(override.get("enabled", True))})
    return {"role": role, "label": seed["label"], "menus": ordered}


@router.get("/admin/workflow-master/roles")
async def workflow_master_list_roles(user: User = Depends(get_current_user)):
    if user.role not in ("super_admin", "super_architect"):
        raise HTTPException(status_code=403, detail="Super Admin only")
    out = []
    for role_key in WORKFLOW_ROLE_CATALOG.keys():
        cfg = await _merged_role_config(role_key)
        if cfg:
            out.append(cfg)
    return {"roles": out}


@router.get("/admin/workflow-master/me")
async def workflow_master_my_menus(role: Optional[str] = None, user: User = Depends(get_current_user)):
    """Effective menu list for the calling user's main role, or for `role` when
    they hold it (a board asks for its own role's menus)."""
    cfg = await _merged_role_config(role if role and user.role == role else user.role.value)
    if not cfg:
        return {"menus": []}
    return {"role": cfg["role"], "menus": cfg["menus"]}


@router.put("/admin/workflow-master/roles/{role}")
async def workflow_master_save_role(
    role: str,
    body: dict = Body(...),
    user: User = Depends(get_current_user),
):
    if user.role not in ("super_admin", "super_architect"):
        raise HTTPException(status_code=403, detail="Super Admin only")
    if role not in WORKFLOW_ROLE_CATALOG:
        raise HTTPException(status_code=404, detail="Unknown role")
    password = (body.get("password") or "").strip()
    if not password:
        raise HTTPException(status_code=400, detail="Super Admin password required")
    from routes.auth import verify_password as _verify_pw
    admin = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 1, "hashed_password": 1})
    pw_hash = (admin or {}).get("password_hash") or (admin or {}).get("hashed_password")
    if not pw_hash or not _verify_pw(password, pw_hash):
        raise HTTPException(status_code=401, detail="Invalid Super Admin password")

    incoming = body.get("menus") or []
    valid_keys = {m["key"] for m in WORKFLOW_ROLE_CATALOG[role]["menus"]}
    clean = []
    for m in incoming:
        k = m.get("key")
        if k in valid_keys:
            clean.append({"key": k, "enabled": bool(m.get("enabled", True))})

    await db.role_menu_config.update_one(
        {"role": role},
        {"$set": {
            "role": role,
            "menus": clean,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "updated_by": user.user_id,
        }},
        upsert=True,
    )
    await create_audit_log(user.user_id, "update", "role_menu_config", role, {"menus": clean})
    return {"message": f"Workflow saved for {WORKFLOW_ROLE_CATALOG[role]['label']}", "menus": clean}

# ==================== END WORKFLOW MASTER ====================


# ==================== PERMANENT PROJECT WIPE (Super Admin only) ====================
# Feb 19 2026 — Hard delete a project and ALL its associated records. The
# user must type "DELETE" in the confirmation modal before this fires.
# Returns a per-collection count of removed docs for the audit log.

class ProjectWipeRequest(BaseModel):
    confirmation: str = Field(..., description='Must equal "DELETE" (case-sensitive) to proceed')

# Collections that store data scoped to a project via `project_id`.
PROJECT_SCOPED_COLLECTIONS = [
    "payment_stages", "work_order_stages", "work_orders", "work_order_assignments",
    "additional_costs", "addition_sections", "deductions", "deduction_sections",
    "income", "income_entries", "project_income",
    "expenses", "direct_expenses", "recorded_expenses", "material_expenses",
    "labour_expenses", "vendor_service_expenses",
    "cheques", "cheque_suspense",
    "cashbook_entries", "cashflow_ledger",
    "material_requests", "material_receipts", "project_materials",
    "purchase_orders", "purchase_orders_v",
    "documents", "files", "design_files", "site_photos", "site_plans",
    "daily_progress", "daily_labour_reports", "curing_video_records",
    "site_engineer_assignments", "se_attendance", "se_location_pings",
    "boq_items", "scope_items", "site_stages", "project_stages",
    "transit_tracking", "site_receipts",
    "monthly_schedule_entries", "indirect_cost_allocations",
    "transactions", "payment_records", "payments",
    "approval_requests", "project_commitments", "project_vendor_assignments",
    "user_app_completed_projects", "user_app_ongoing_projects", "user_app_upcoming_projects",
    "user_app_home_tours", "user_app_testimonials",
    "suspense_entries", "suspense_transactions",
    "labour_attendance", "labour_advance_requests", "labour_work_orders",
    "project_carry_forwards", "project_work_orders",
    "credit_ledger", "vendor_credit_ledger", "contractor_suspense_ledger",
    "notifications",
    "financial_audit_logs",
    "client_portal_access",
]

@router.delete("/projects/{project_id}/permanent-wipe")
async def permanent_wipe_project(
    project_id: str,
    body: ProjectWipeRequest,
    user: User = Depends(get_current_user),
):
    """Hard-delete a project and every record referencing it. SUPER_ADMIN only."""
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Only Super Admin can permanently delete projects")
    if body.confirmation != "DELETE":
        raise HTTPException(status_code=400, detail='Type "DELETE" to confirm permanent deletion')

    project = await db.projects.find_one({"project_id": project_id}, {"_id": 0, "name": 1, "project_id": 1})
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    project_name = project.get("name", "")
    deleted: Dict[str, int] = {}
    existing = await db.list_collection_names()

    for coll in PROJECT_SCOPED_COLLECTIONS:
        if coll not in existing:
            continue
        try:
            res = await db[coll].delete_many({"project_id": project_id})
            if res.deleted_count:
                deleted[coll] = res.deleted_count
        except Exception as e:
            logging.warning(f"[wipe] failed to clear {coll} for {project_id}: {e}")

    # Lead row attached to this project (if any)
    if "leads" in existing:
        try:
            res = await db.leads.delete_many({"converted_project_id": project_id})
            if res.deleted_count:
                deleted["leads"] = res.deleted_count
        except Exception:
            pass

    # Finally the project doc itself
    proj_res = await db.projects.delete_one({"project_id": project_id})
    deleted["projects"] = proj_res.deleted_count

    # Audit
    await create_audit_log(
        user.user_id, "permanent_wipe", "project", project_id,
        {"project_name": project_name, "deleted": deleted},
    )

    total = sum(deleted.values())
    return {
        "message": f'Project "{project_name}" and {total} associated record(s) permanently deleted.',
        "project_id": project_id,
        "project_name": project_name,
        "deleted_counts": deleted,
        "total_deleted": total,
    }
# ==================== END PERMANENT WIPE ====================
