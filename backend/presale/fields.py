"""Field types shared by the request models, and small checks on user input."""
import re
from datetime import date, datetime, timezone
from typing import Annotated, List, Optional

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints


class Body(BaseModel):
    """Every request body: unknown fields are refused, numbers must be real numbers."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


def _phone(value: str) -> str:
    value = value.strip()
    if value and not re.fullmatch(r"\+?[\d\s()-]{7,20}", value):
        raise ValueError("Enter a valid phone number")
    if value and not 7 <= len(re.sub(r"\D", "", value)) <= 15:
        raise ValueError("Enter a valid phone number")
    return value


def _email(value: str) -> str:
    value = value.strip().lower()
    if value and not re.fullmatch(r"[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[a-z0-9-]{2,}", value):
        raise ValueError("Enter a valid email address")
    return value


def _day(value: str) -> str:
    return date.fromisoformat(value).isoformat() if value else ""


def _moment(value: str) -> str:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("The time needs a time zone")
    if not 2000 <= moment.year <= 2100:
        raise ValueError("Check the year")
    return moment.astimezone(timezone.utc).isoformat()


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Key = Annotated[str, StringConstraints(max_length=60)]
Phone = Annotated[str, AfterValidator(_phone), Field(max_length=24)]
Email = Annotated[str, AfterValidator(_email), Field(max_length=200)]
Day = Annotated[str, BeforeValidator(lambda v: v or ""), AfterValidator(_day)]
Moment = Annotated[str, AfterValidator(_moment), Field(max_length=40)]
Amount = Annotated[float, Field(ge=0, le=1e11)]
Size = Annotated[float, Field(ge=0, le=1e7)]
Percent = Annotated[float, Field(ge=0, le=100)]
Lines = Annotated[List[Line], Field(max_length=60)]


class Milestone(Body):
    name: Line
    percent: Percent


class Phase(Body):
    name: Line
    duration: Short = ""


def check_schedule(schedule: list):
    total = round(sum(m["percent"] if isinstance(m, dict) else m.percent for m in schedule), 2)
    if schedule and total != 100:
        raise HTTPException(status_code=400, detail=f"The payment stages add up to {total:g}%. They must add up to 100%.")


def phone_key(phone: str) -> str:
    """The last ten digits, so +91 98765 43210 and 9876543210 are the same number."""
    return re.sub(r"\D", "", phone or "")[-10:]


def search_filter(text: Optional[str], fields: List[str]) -> dict:
    text = (text or "").strip()[:80]
    if not text:
        return {}
    pattern = {"$regex": re.escape(text), "$options": "i"}
    return {"$or": [{f: pattern} for f in fields]}


async def page_of(collection, query: dict, sort: list, page: int, size: int, projection: Optional[dict] = None) -> dict:
    total = await collection.count_documents(query)
    rows = await collection.find(query, {"_id": 0, **(projection or {})}).sort(sort).skip((page - 1) * size).limit(size).to_list(size)
    return {"rows": rows, "total": total, "page": page, "size": size}
