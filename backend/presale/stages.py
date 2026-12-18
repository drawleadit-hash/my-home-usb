"""
The way of a lead, in two parts.

Pre-sale: the first calls, until an appointment. A person sends the lead on to Sale.
Sale: from the appointment until the deal is closed and the accountant approves it.
"won" is shown as Project Onboarded. A lead keeps its part (`track`) when it is lost.
"""
from presale.access import Ctx
from presale.store import now_iso

PRESALE = {
    "new_lead": "New Lead", "rnr": "RNR", "new_rnr": "New RNR Leads", "follow_up": "Follow-up",
    "package_sent": "Package Details Send", "appointment": "Appointment Booked", "office_visit": "Office Visit",
}
SALE = {
    "new_appointment": "New Appointment", "sale_office_visit": "Office Visit", "sale_follow_up": "Followup",
    "re_request": "RE - Request", "re_planning": "RE - Planning", "re_client": "RE - Client",
    "land_visit": "Client Land Visit", "projects_visit": "Our Projects Visit", "deal_close": "Deal Close",
    "accountant_approval": "Accountant Approval", "revision": "Revision",
}
CLOSED = {"won": "Project Onboarded", "lost": "Lost"}
STAGES = {**PRESALE, **SALE, **CLOSED}
TRACKS = {"presale": PRESALE, "sale": SALE}
OPEN = [*PRESALE, *SALE]

# Stages a person may move a lead to with one click. The others have their own step:
# Deal Close needs the amount, the accountant approves or sends back to Revision.
FREE = {"presale": list(PRESALE), "sale": [s for s in SALE if s not in ("deal_close", "accountant_approval", "revision")]}

# How far a lead came, for the funnel. Revision is a step back from the accountant.
ORDER = {s: i for i, s in enumerate(OPEN)} | {"revision": len(PRESALE) + list(SALE).index("deal_close"), "won": len(OPEN)}
FUNNEL = ["new_lead", "appointment", "new_appointment", "deal_close", "won"]


def track_of(lead: dict) -> str:
    return lead.get("track") or ("sale" if lead["stage"] in SALE or lead["stage"] == "won" else "presale")


async def set_stage(ctx: Ctx, lead: dict, stage: str, extra: dict = None) -> bool:
    """Moves the lead, unless somebody else moved it in the meantime."""
    change = {"stage": stage, "stage_at": now_iso(), **(extra or {})}
    update = {"$set": change, "$push": {"stage_history": {"stage": stage, "at": now_iso(), "by": ctx.user["name"]}}}
    if stage in ORDER:
        update["$max"] = {"furthest": ORDER[stage]}
    result = await ctx.db.leads.update_one({"lead_id": lead["lead_id"], "stage": lead["stage"]}, update)
    if result.modified_count:
        lead.update(change)
    return bool(result.modified_count)


# ==================== Each company's own stages (designed in Creation) ====================
#
# A company can rename, recolour, reorder and switch off stages, and add its own (key cs_...),
# in the workspace saved by workspace.py. The keys above never change, and LOCKED stages carry
# rules (the first stage, Deal Close, the accountant, Revision, the end), so they stay on.

LOCKED = frozenset({"new_lead", "new_appointment", "deal_close", "accountant_approval", "revision", "won", "lost"})
OWN_STEP = frozenset({"deal_close", "accountant_approval", "revision"})
CUSTOM_KEY = r"^cs_[a-z0-9]{6,12}$"
COLORS = {
    "new_lead": "#64748b", "rnr": "#a16207", "new_rnr": "#ca8a04", "follow_up": "#d97706", "package_sent": "#0891b2",
    "appointment": "#B14E2F", "office_visit": "#7c3aed",
    "new_appointment": "#64748b", "sale_office_visit": "#7c3aed", "sale_follow_up": "#d97706", "re_request": "#0891b2",
    "re_planning": "#0e7490", "re_client": "#155e75", "land_visit": "#65a30d", "projects_visit": "#16a34a",
    "deal_close": "#B14E2F", "accountant_approval": "#c2410c", "revision": "#dc2626", "won": "#15803d", "lost": "#78716c",
}


def default_stages() -> dict:
    row = lambda key, label: {"key": key, "label": label, "color": COLORS.get(key, "#64748b"), "enabled": True}  # noqa: E731
    return {"presale": [row(k, v) for k, v in PRESALE.items()], "sale": [row(k, v) for k, v in SALE.items()],
            "closed": [row(k, v) for k, v in CLOSED.items()]}


class Book:
    """The stages of one company: their order, names and colours. `workspace` may be None (the standard)."""

    def __init__(self, workspace: dict = None):
        saved = (workspace or {}).get("stages") or {}
        standard = default_stages()
        self.rows = {}
        for part, rows in standard.items():
            have = {r["key"]: r for r in saved.get(part) or [] if r.get("key")}
            own = [r for r in saved.get(part) or [] if r.get("key") in have and (r["key"] in STAGES or str(r["key"]).startswith("cs_"))]
            # A built-in stage missing from the saved list still exists, at its usual place at the end.
            own += [r for r in rows if r["key"] not in have]
            self.rows[part] = [{**next((s for s in rows if s["key"] == r["key"]), {}), **r,
                                "enabled": True if r["key"] in LOCKED else bool(r.get("enabled", True))} for r in own]
        self.names = {r["key"]: r["label"] for part in self.rows.values() for r in part}
        self.colors = {r["key"]: r.get("color") or "#64748b" for part in self.rows.values() for r in part}

    def track(self, track: str) -> dict:
        """The stages a lead of this part can be in, in order: {key: name}."""
        return {r["key"]: r["label"] for r in self.rows[track] if r["enabled"]}

    def free(self, track: str) -> list:
        return [k for k in self.track(track) if k not in OWN_STEP]

    def name(self, key: str) -> str:
        return self.names.get(key) or STAGES.get(key) or key

    def public(self) -> dict:
        return {part: [{"key": r["key"], "label": r["label"], "color": r.get("color"), "enabled": r["enabled"],
                        "locked": r["key"] in LOCKED, "custom": r["key"].startswith("cs_")} for r in rows]
                for part, rows in self.rows.items()}


def book(ctx) -> Book:
    return Book(getattr(ctx, "workspace", None))
