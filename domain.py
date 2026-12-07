"""Pure domain validation and helper functions."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from council_portal.config import IST, TIMETABLE_SLOTS


def count_words(text: str) -> int:
    """Count whitespace-delimited words consistently on server and client."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    return len(re.findall(r"\S+", cleaned))


def parse_iso_datetime(iso_str: str) -> datetime:
    dt = datetime.fromisoformat(iso_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt


def now_ist(override_now: datetime | None = None) -> datetime:
    if override_now is not None:
        return override_now.astimezone(IST) if override_now.tzinfo else override_now.replace(tzinfo=IST)
    return datetime.now(IST)


def is_after_cutoff(cutoff_iso: str, current_time: datetime | None = None) -> bool:
    cutoff = parse_iso_datetime(cutoff_iso).astimezone(IST)
    now = now_ist(current_time)
    return now >= cutoff


def validate_date_iso(value: str, field_name: str = "date") -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError as exc:
        raise ValueError(f"Invalid {field_name}: expected YYYY-MM-DD.") from exc


def validate_school_day(d: date) -> None:
    # Weekly timetable runs Monday-Saturday (weekday 0..5); Sunday is 6
    if d.weekday() == 6:
        raise ValueError(f"{d.isoformat()} is a Sunday; school timetable runs Monday-Saturday.")


def validate_slot(slot: str) -> str:
    if slot not in TIMETABLE_SLOTS:
        raise ValueError(f"Invalid slot '{slot}'. Expected one of: {', '.join(TIMETABLE_SLOTS)}.")
    return slot


def validate_safe_external_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("Resource URL is required.")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Resource URL must be a valid http:// or https:// link.")
    return cleaned


def week_monday(target_date: date) -> date:
    return target_date - timedelta(days=target_date.weekday())


def week_dates(monday: date) -> list[date]:
    # Monday through Saturday (6 days)
    return [monday + timedelta(days=i) for i in range(6)]


def normalize_attendee_names(raw: str | list[str]) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = [part.strip() for part in re.split(r"[\n,;]+", raw or "")]
    return [item for item in items if item]
