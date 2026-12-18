"""Normalizers converting Google Calendar API v3 events into ATLAS CalendarEvent rows."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, slots=True)
class NormalizedCalendarEvent:
    """Canonical ATLAS representation of a synced Google Calendar event."""

    external_id: str
    title: str
    description: str | None
    start_at: datetime
    end_at: datetime
    timezone: str | None
    is_all_day: bool
    location: str | None
    html_url: str | None
    recurrence_rule: str | None
    status: str
    attendees: list[str]
    updated_at: datetime | None
    content_hash: str

    def to_metadata(self) -> dict[str, Any]:
        """Return SourceRecord metadata tagged as untrusted external input."""
        return {
            "provider": "google_calendar",
            "external_id": self.external_id,
            "title": self.title,
            "description": self.description,
            "start_at": self.start_at.isoformat(),
            "end_at": self.end_at.isoformat(),
            "timezone": self.timezone,
            "is_all_day": self.is_all_day,
            "location": self.location,
            "html_url": self.html_url,
            "recurrence_rule": self.recurrence_rule,
            "status": self.status,
            "attendees": self.attendees,
            "untrusted_origin": True,
        }


def as_utc(dt: datetime) -> datetime:
    """Ensure datetime is timezone-aware UTC (safe across PostgreSQL and SQLite)."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _parse_bound(
    obj: dict[str, Any] | None,
    *,
    fallback_tz: str | None,
    is_end: bool = False,
) -> tuple[datetime | None, bool, str | None]:
    if not isinstance(obj, dict):
        return None, False, fallback_tz

    tz_name = str(obj.get("timeZone") or fallback_tz or "").strip() or None
    date_time_raw = obj.get("dateTime")
    if isinstance(date_time_raw, str) and date_time_raw.strip():
        dt = datetime.fromisoformat(date_time_raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            if tz_name:
                try:
                    dt = dt.replace(tzinfo=ZoneInfo(tz_name))
                except ZoneInfoNotFoundError:
                    dt = dt.replace(tzinfo=UTC)
            else:
                dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC), False, tz_name

    date_raw = obj.get("date")
    if isinstance(date_raw, str) and date_raw.strip():
        d = date.fromisoformat(date_raw.strip())
        dt = datetime.combine(d, time.min, tzinfo=UTC)
        return dt, True, tz_name or "UTC"

    if is_end:
        return None, False, tz_name
    return None, False, tz_name


def normalize_calendar_event(
    raw: dict[str, Any],
    *,
    calendar_timezone: str | None = None,
) -> NormalizedCalendarEvent | None:
    """Normalize a Google Calendar event supporting timed+TZ, all-day, and RRULE metadata."""
    external_id = str(raw.get("id") or "").strip()
    if not external_id:
        return None

    status_raw = str(raw.get("status") or "confirmed").strip().lower()
    if status_raw not in {"confirmed", "tentative", "cancelled"}:
        status_raw = "confirmed"

    start_at, is_all_day, tz_name = _parse_bound(
        raw.get("start"),
        fallback_tz=calendar_timezone,
        is_end=False,
    )
    end_at, end_all_day, end_tz = _parse_bound(
        raw.get("end"),
        fallback_tz=tz_name or calendar_timezone,
        is_end=True,
    )
    is_all_day = is_all_day or end_all_day
    tz_effective = tz_name or end_tz or calendar_timezone or "UTC"

    if start_at is None:
        updated_raw = raw.get("updated")
        if isinstance(updated_raw, str):
            start_at = as_utc(datetime.fromisoformat(updated_raw.replace("Z", "+00:00")))
        else:
            start_at = datetime.now(UTC)
    if end_at is None:
        end_at = start_at + (timedelta(days=1) if is_all_day else timedelta(hours=1))
    if end_at < start_at:
        end_at = start_at

    title = str(raw.get("summary") or "(Untitled event)").strip()[:300]
    desc_raw = raw.get("description")
    description = str(desc_raw).strip()[:2000] if desc_raw else None
    location_raw = raw.get("location")
    location = str(location_raw).strip()[:300] if location_raw else None
    html_url = str(raw.get("htmlLink") or "").strip()[:1024] or None

    recurrence_items = [
        str(rule).strip()
        for rule in raw.get("recurrence", [])
        if isinstance(rule, str) and str(rule).strip()
    ]
    recurrence_rule = "; ".join(recurrence_items)[:500] if recurrence_items else None
    if not recurrence_rule and raw.get("recurringEventId"):
        recurrence_rule = f"INSTANCE_OF:{raw['recurringEventId']}"[:500]

    attendees: list[str] = []
    for att in raw.get("attendees", []):
        if isinstance(att, dict):
            label = str(att.get("email") or att.get("displayName") or "").strip()
            if label:
                attendees.append(label)
    attendees = attendees[:25]

    updated_at: datetime | None = None
    if isinstance(raw.get("updated"), str):
        try:
            updated_at = as_utc(datetime.fromisoformat(raw["updated"].replace("Z", "+00:00")))
        except ValueError:
            updated_at = None

    hash_payload = json.dumps(
        {
            "id": external_id,
            "title": title,
            "description": description,
            "start_at": start_at.isoformat(),
            "end_at": end_at.isoformat(),
            "timezone": tz_effective,
            "is_all_day": is_all_day,
            "location": location,
            "recurrence_rule": recurrence_rule,
            "status": status_raw,
            "attendees": attendees,
        },
        sort_keys=True,
    )
    content_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()

    return NormalizedCalendarEvent(
        external_id=external_id,
        title=title,
        description=description,
        start_at=start_at,
        end_at=end_at,
        timezone=tz_effective,
        is_all_day=is_all_day,
        location=location,
        html_url=html_url,
        recurrence_rule=recurrence_rule,
        status=status_raw,
        attendees=attendees,
        updated_at=updated_at,
        content_hash=content_hash,
    )


def detect_event_conflicts(
    events: list[tuple[Any, datetime, datetime, bool, str]],
) -> dict[Any, list[Any]]:
    """Return mapping of event ID -> overlapping timed non-cancelled event IDs."""
    conflicts: dict[Any, list[Any]] = {ev_id: [] for ev_id, *_ in events}
    timed = [
        (ev_id, as_utc(start), as_utc(end))
        for ev_id, start, end, is_all_day, status_val in events
        if not is_all_day and status_val != "cancelled" and as_utc(end) > as_utc(start)
    ]
    for i, (id_a, start_a, end_a) in enumerate(timed):
        for id_b, start_b, end_b in timed[i + 1 :]:
            if start_a < end_b and start_b < end_a:
                conflicts[id_a].append(id_b)
                conflicts[id_b].append(id_a)
    return conflicts
