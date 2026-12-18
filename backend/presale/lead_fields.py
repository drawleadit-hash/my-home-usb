"""The extra fields on the lead form ("Custom Fields"), chosen by each company.

Every company starts with the fields of the old Pre-Sales form: Budget Range, Project Type,
Square Feet, Expected Timeline and Requirements. Project Type and Square Feet are kept in the
lead's own `project_type` and `area_sqft`, because estimates, filters and reports use them, so
they cannot be removed. The values of the other fields are kept in the lead's `custom_fields`.
"""
import re
from datetime import date
from typing import Annotated, Any, Dict, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints

from presale.access import Ctx, allow, audit, current
from presale.fields import Body, Line
from presale.store import new_id

router = APIRouter()

FieldType = Literal["text", "number", "dropdown", "textarea", "date"]
MAX_FIELDS = 30
LIMITS = {"text": 200, "textarea": 4000}

DEFAULT_FIELDS = [
    {"field_id": "cf_budget", "label": "Budget Range", "field_type": "dropdown",
     "options": ["Under 50L", "50L - 1Cr", "1Cr - 2Cr", "2Cr - 5Cr", "Above 5Cr"]},
    {"field_id": "cf_project_type", "label": "Project Type", "field_type": "dropdown", "options": [], "builtin": "project_type"},
    {"field_id": "cf_sqft", "label": "Square Feet", "field_type": "number", "options": [], "builtin": "area_sqft"},
    {"field_id": "cf_timeline", "label": "Expected Timeline", "field_type": "dropdown",
     "options": ["Immediate", "1-3 months", "3-6 months", "6-12 months", "1+ year"]},
    {"field_id": "cf_requirement", "label": "Requirements", "field_type": "textarea", "options": []},
]


async def get_fields(ctx: Ctx) -> List[dict]:
    saved = await ctx.db.settings.find_one({"_id": "lead_fields"})
    fields = saved["fields"] if saved else [dict(f) for f in DEFAULT_FIELDS]
    # The built-in fields are always there.
    have = {f["field_id"] for f in fields}
    return fields + [dict(f) for f in DEFAULT_FIELDS if f.get("builtin") and f["field_id"] not in have]


async def _save(ctx: Ctx, fields: List[dict]):
    await ctx.db.settings.update_one({"_id": "lead_fields"}, {"$set": {"fields": fields}}, upsert=True)


def clean_values(fields: List[dict], values: Dict[str, Any], old: Dict[str, Any], new: bool = False) -> Dict[str, Any]:
    """The values of the custom fields as they are saved. Unknown and empty ones are left out.
    A choice that was taken out of a list stays on the leads that already have it. A field marked
    required in Creation must be filled on a new lead (older leads are not blocked by it)."""
    found = {}
    for field in fields:
        key = field["field_id"]
        if field.get("builtin"):
            continue
        value = values.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            if field.get("required") and new and not field.get("hidden"):
                raise HTTPException(status_code=400, detail=f"Fill in {field['label']}")
            continue
        kind, label = field["field_type"], field["label"]
        if kind == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{label}: enter a number")
            if not 0 <= value <= 1e11:
                raise HTTPException(status_code=400, detail=f"{label}: check the number")
        elif not isinstance(value, str):
            raise HTTPException(status_code=400, detail=f"{label}: check the value")
        else:
            value = value.strip()
            if kind == "dropdown" and value not in field["options"] and value != old.get(key):
                raise HTTPException(status_code=400, detail=f"{label}: choose from the list")
            if kind == "date":
                try:
                    value = date.fromisoformat(value).isoformat()
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"{label}: check the date")
            if len(value) > LIMITS.get(kind, 200):
                raise HTTPException(status_code=400, detail=f"{label} is too long")
        found[key] = value
    return found


@router.get("/lead-fields")
async def list_fields(ctx: Ctx = Depends(current)):
    return await get_fields(ctx)


Option = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class NewField(Body):
    label: Line
    field_type: FieldType
    options: Annotated[List[Option], Field(max_length=50)] = []


@router.post("/lead-fields")
async def add_field(body: NewField, ctx: Ctx = Depends(allow("settings.manage"))):
    fields = await get_fields(ctx)
    label = re.sub(r"\s+", " ", body.label)[:100]
    if len(fields) >= MAX_FIELDS:
        raise HTTPException(status_code=400, detail=f"A lead can have up to {MAX_FIELDS} fields")
    if any(f["label"].lower() == label.lower() for f in fields):
        raise HTTPException(status_code=400, detail="There is already a field with this name")
    options = list(dict.fromkeys(body.options)) if body.field_type == "dropdown" else []
    if body.field_type == "dropdown" and not options:
        raise HTTPException(status_code=400, detail="Add at least one choice to the list")
    field = {"field_id": new_id("cf"), "label": label, "field_type": body.field_type, "options": options}
    await _save(ctx, fields + [field])
    await audit(ctx, "lead_fields.added", "settings", None, f"Added the lead field {label}")
    return field


@router.delete("/lead-fields/{field_id}")
async def remove_field(field_id: str, ctx: Ctx = Depends(allow("settings.manage"))):
    """The field leaves the form. Leads keep the values they had."""
    fields = await get_fields(ctx)
    field = next((f for f in fields if f["field_id"] == field_id), None)
    if not field:
        raise HTTPException(status_code=404, detail="This field was already removed")
    if field.get("builtin"):
        raise HTTPException(status_code=400, detail=f"{field['label']} is used by estimates and reports, so it stays")
    await _save(ctx, [f for f in fields if f["field_id"] != field_id])
    await audit(ctx, "lead_fields.removed", "settings", None, f"Removed the lead field {field['label']}")
    return {"removed": True}
