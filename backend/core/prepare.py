"""
Gets a database ready for the ERP: indexes, default lead stages and small repairs.

Runs for the ERP's own database and for every company's (core/companies.py) when the
server starts, and once for a company that has just signed up. Safe to repeat.
"""
import logging
import uuid
from datetime import datetime, timezone

from core.database import db as startup_db

logger = logging.getLogger(__name__)


async def prepare_database():
    """Prepares the database of the current company."""
    # ───── Critical performance indexes ─────
    # These are idempotent; MongoDB no-ops if the index already exists.
    # Each index is wrapped individually so a pre-existing conflict on one
    # doesn't abort creation of the rest.
    async def _safe_index(coll, keys, **opts):
        try:
            await coll.create_index(keys, **opts)
        except Exception as ie:
            logger.debug(f"Index {keys} on {coll.name} skipped: {ie}")

    await _safe_index(startup_db.leads, [("stage_type", 1), ("current_stage_id", 1)])
    await _safe_index(startup_db.leads, [("stage_type", 1), ("assigned_to", 1)])
    await _safe_index(startup_db.leads, [("stage_type", 1), ("created_at", -1)])
    await _safe_index(startup_db.leads, [("lead_id", 1)], unique=True)
    await _safe_index(startup_db.leads, [("re_project_id", 1)])
    await _safe_index(startup_db.re_projects, [("status", 1)])
    await _safe_index(startup_db.re_projects, [("re_project_id", 1)], unique=True)
    await _safe_index(startup_db.re_projects, [("lead_id", 1)])
    await _safe_index(startup_db.material_expenses, [("status", 1), ("created_at", -1)])
    await _safe_index(startup_db.material_expenses, [("expense_id", 1)], unique=True)
    await _safe_index(startup_db.labour_expenses, [("status", 1), ("created_at", -1)])
    await _safe_index(startup_db.user_sessions, [("session_token", 1)])
    await _safe_index(startup_db.user_sessions, [("user_id", 1)])
    await _safe_index(startup_db.users, [("email", 1)])
    await _safe_index(startup_db.users, [("role", 1), ("is_active", 1)])
    await _safe_index(startup_db.cheques, [("cheque_type", 1), ("is_opened", 1), ("status", 1)])
    await _safe_index(startup_db.recorded_expenses, [("project_id", 1), ("created_at", -1)])
    await _safe_index(startup_db.income, [("status", 1), ("payment_mode", 1)])
    # Projects collection — heavy queries from Planning Board, CRE, Accountant.
    # These are the biggest perf wins for slow Planning Board loads.
    await _safe_index(startup_db.projects, [("project_id", 1)], unique=True)
    await _safe_index(startup_db.projects, [("planning_status", 1), ("is_archived", 1), ("is_deleted", 1)])
    await _safe_index(startup_db.projects, [("status", 1), ("sent_to_planning_at", 1)])
    await _safe_index(startup_db.projects, [("is_archived", 1), ("archived_at", -1)])
    await _safe_index(startup_db.projects, [("lead_id", 1)])
    await _safe_index(startup_db.projects, [("re_project_id", 1)])
    await _safe_index(startup_db.projects, [("created_at", -1)])
    await _safe_index(startup_db.projects, [("client_phone", 1)])
    # Notifications — user_id lookup on every page (header bell)
    await _safe_index(startup_db.notifications, [("user_id", 1), ("created_at", -1)])
    await _safe_index(startup_db.notifications, [("user_id", 1), ("read", 1)])
    # Material/Labour by project_id (used in delete-blocking + project detail)
    await _safe_index(startup_db.material_requests, [("project_id", 1), ("status", 1)])
    await _safe_index(startup_db.material_expenses, [("project_id", 1)])
    await _safe_index(startup_db.labour_expenses, [("project_id", 1)])
    # Income/Expenses by project_id (used in cashbook + safe-delete check)
    await _safe_index(startup_db.income, [("project_id", 1), ("created_at", -1)])
    await _safe_index(startup_db.expenses, [("project_id", 1), ("created_at", -1)])
    # Aug 6 2026 — /accountant/cashbook-filtered and /accountant/overview
    # query these collections by status + created_at with NO project_id
    # filter (the default "All Projects" view every page load starts on).
    # Every other status-filtered collection here already has a
    # {status, created_at} index except these four — recorded_expenses in
    # particular is the single busiest collection in the app, so an
    # unindexed query against it forces a full collection scan on every
    # Cashbook page load. Measured 25.7s (all-time) / 9.5s (6-day range)
    # before this fix; the 6-day case not scaling down with the date
    # range was the tell that this was a missing-index problem, not a
    # response-size problem.
    await _safe_index(startup_db.recorded_expenses, [("status", 1), ("created_at", -1)])
    await _safe_index(startup_db.income, [("status", 1), ("created_at", -1)])
    await _safe_index(startup_db.material_requests, [("status", 1), ("created_at", -1)])
    await _safe_index(startup_db.direct_expenses, [("status", 1), ("created_at", -1)])
    # Aug 6 2026 — The {status, created_at} indexes above barely moved the
    # needle (25.7s -> 23.3s). The actual query is a 3-branch $or on status
    # ($in [...], $exists:false, null) combined with .sort("created_at").
    # MongoDB generally can't use a compound {status, created_at} index to
    # avoid an in-memory sort across heterogeneous $or branches like that —
    # it needs an index on the sort field itself so it can scan in
    # already-sorted order and apply the (cheap, in-memory) status filter
    # per document as it goes, instead of collecting every match first and
    # sorting the whole result set. Plain single-field index, cheap to
    # maintain, directly targets what was actually slow.
    await _safe_index(startup_db.recorded_expenses, [("created_at", -1)])
    await _safe_index(startup_db.income, [("created_at", -1)])
    await _safe_index(startup_db.material_requests, [("created_at", -1)])
    await _safe_index(startup_db.direct_expenses, [("created_at", -1)])
    await _safe_index(startup_db.material_expenses, [("created_at", -1)])
    await _safe_index(startup_db.labour_expenses, [("created_at", -1)])
    # Remove duplicate lead stages (concurrent first-load requests could each
    # insert the default set), then enforce uniqueness per (stage_type, stage_id).
    try:
        dupes = startup_db.lead_stages.aggregate([
            {"$sort": {"_id": 1}},
            {"$group": {"_id": {"t": "$stage_type", "s": "$stage_id"}, "ids": {"$push": "$_id"}, "n": {"$sum": 1}}},
            {"$match": {"n": {"$gt": 1}}},
        ])
        extra_ids = [oid async for g in dupes for oid in g["ids"][1:]]
        if extra_ids:
            await startup_db.lead_stages.delete_many({"_id": {"$in": extra_ids}})
            logger.info(f"Removed {len(extra_ids)} duplicate lead stages")
    except Exception as de:
        logger.warning(f"Lead stage de-duplication failed (non-fatal): {de}")
    await _safe_index(startup_db.lead_stages, [("stage_type", 1), ("stage_id", 1)], unique=True)
    logger.info("MongoDB indexes verified/created")

    try:
        # Ensure RNR stage exists in pre_sales
        rnr_exists = await startup_db.lead_stages.find_one({"$or": [{"stage_id": "stg_rnr"}, {"name": "RNR", "stage_type": "pre_sales"}]})
        if not rnr_exists:
            pre_sales_stages = await startup_db.lead_stages.count_documents({"stage_type": "pre_sales"})
            if pre_sales_stages > 0:
                await startup_db.lead_stages.insert_one({
                    "stage_id": "stg_rnr", "name": "RNR", "stage_type": "pre_sales",
                    "order": 3, "color": "#ef4444", "is_final": False, "is_active": True,
                    "created_by": "system", "created_at": datetime.now(timezone.utc).isoformat()
                })
                logger.info("Added RNR stage to pre-sales pipeline")

        # Sales stage migration: rename/re-order/deactivate obsolete stages
        try:
            from routes.crm import get_default_sales_stages
            await get_default_sales_stages()
            logger.info("Sales stage migration completed")
        except Exception as e:
            logger.warning(f"Sales stage migration failed (non-fatal): {e}")

        # Backfill `site_engineer_assignments` for projects that have legacy
        # `team.site_engineer / sr_site_engineer / associate_pm` set but no
        # corresponding active assignment doc. Required so SE dashboards (`my-projects`)
        # show projects assigned via /api/projects/{id}/team before this fix landed.
        try:
            backfill_count = 0
            SE_LIKE_ROLES = ("site_engineer", "sr_site_engineer", "associate_pm")
            cursor = startup_db.projects.find(
                {"team": {"$type": "object"}, "is_deleted": {"$ne": True}},
                {"_id": 0, "project_id": 1, "name": 1, "project_name": 1, "team": 1},
            )
            async for proj in cursor:
                team = proj.get("team") or {}
                project_id = proj.get("project_id")
                project_name = proj.get("name") or proj.get("project_name") or project_id
                if not project_id:
                    continue
                for role in SE_LIKE_ROLES:
                    uid = team.get(role)
                    if not uid:
                        continue
                    has_assignment = await startup_db.site_engineer_assignments.find_one(
                        {"project_id": project_id, "user_id": uid, "is_active": True},
                        {"_id": 1},
                    )
                    if has_assignment:
                        continue
                    target_user = await startup_db.users.find_one(
                        {"user_id": uid}, {"_id": 0, "name": 1, "role": 1}
                    )
                    if not target_user:
                        continue
                    await startup_db.site_engineer_assignments.insert_one({
                        "assignment_id": f"sea_{uuid.uuid4().hex[:12]}",
                        "user_id": uid,
                        "user_name": target_user.get("name", ""),
                        "user_role": target_user.get("role", role),
                        "project_id": project_id,
                        "project_name": project_name,
                        "assigned_by": "system_backfill",
                        "assigned_by_name": "System Backfill",
                        "is_active": True,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    })
                    if role == "site_engineer":
                        await startup_db.projects.update_one(
                            {"project_id": project_id},
                            {"$set": {"assigned_se": uid, "assigned_se_name": target_user.get("name", "")}},
                        )
                    backfill_count += 1
            if backfill_count:
                logger.info(f"Backfilled {backfill_count} site_engineer_assignments from project.team data")
        except Exception as e:
            logger.warning(f"SE assignment backfill failed (non-fatal): {e}")
    except Exception as e:
        logger.warning(f"Lead stage preparation failed (non-fatal): {e}")
