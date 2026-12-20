"""Validated cron triggers; numeric weekdays follow APScheduler (Monday=0)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger

from app.core.errors import AtlasAPIError


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def next_run(expression: str, timezone: str, after: datetime | None = None) -> datetime:
    try:
        trigger = CronTrigger.from_crontab(expression, timezone=ZoneInfo(timezone))
        result = trigger.get_next_fire_time(
            None, utc(after or datetime.now(UTC)) + timedelta(seconds=1)
        )
        if result is None:
            raise ValueError("No future occurrence")
        return result.astimezone(UTC)
    except (ValueError, KeyError) as exc:
        raise AtlasAPIError(
            code="invalid_schedule",
            message="Use a valid five-field cron and IANA timezone.",
            status_code=422,
        ) from exc
