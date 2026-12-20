"""Deadline scanning across tasks and calendar events in IST boundaries."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.database.engine import DatabaseManager
from app.database.models.knowledge import CalendarEvent, Task
from app.scheduler.triggers import utc
from app.schemas.scheduling import DeadlineEntry, DeadlineScanResult

IST = ZoneInfo("Asia/Kolkata")


class DeadlineService:
    """Scans tasks and calendar events against an IST-aware horizon."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def scan(
        self, *, horizon_days: int = 7, timezone: str = "Asia/Kolkata", now: datetime | None = None
    ) -> DeadlineScanResult:
        """Scan tasks and calendar events for overdue and upcoming deadlines."""
        zone = ZoneInfo(timezone)
        now_ist = utc(now or datetime.now(UTC)).astimezone(zone)
        horizon_end_ist = now_ist + timedelta(days=horizon_days)
        today_ist = now_ist.date()

        with self._db.session_scope() as session:
            tasks = session.scalars(
                select(Task)
                .where(
                    Task.status.notin_(["done", "cancelled"]), Task.due_at <= utc(horizon_end_ist)
                )
                .order_by(Task.due_at)
                .limit(100)
            ).all()
            events = session.scalars(
                select(CalendarEvent)
                .where(
                    CalendarEvent.status != "cancelled",
                    CalendarEvent.end_at >= utc(now_ist),
                    CalendarEvent.start_at <= utc(horizon_end_ist),
                )
                .order_by(CalendarEvent.start_at)
                .limit(100)
            ).all()

        entries: list[DeadlineEntry] = []
        for t in tasks:
            if t.due_at is None or t.status in {"done", "cancelled"}:
                continue
            due_ist = utc(t.due_at).astimezone(zone)
            status: Literal["overdue", "due_soon"]
            if due_ist < now_ist:
                status = "overdue"
            elif due_ist <= horizon_end_ist:
                status = "due_soon"
            else:
                continue
            entries.append(
                DeadlineEntry(
                    target_type="task",
                    target_id=t.id,
                    title=t.title,
                    due_at=utc(t.due_at),
                    status=status,
                    source_refs=[f"task:{t.id}"]
                    + ([f"source_record:{t.source_record_id}"] if t.source_record_id else []),
                )
            )

        for ev in events:
            if ev.status == "cancelled" or utc(ev.end_at) < utc(now_ist):
                continue
            status: Literal["overdue", "due_soon"]
            if ev.all_day:
                ev_date = utc(ev.start_at).date()
                if ev_date < today_ist:
                    status = "overdue"
                elif ev_date <= horizon_end_ist.date():
                    status = "due_soon"
                else:
                    continue
            else:
                start_ist = utc(ev.start_at).astimezone(zone)
                if start_ist < now_ist:
                    status = "overdue"
                elif start_ist <= horizon_end_ist:
                    status = "due_soon"
                else:
                    continue
            entries.append(
                DeadlineEntry(
                    target_type="calendar_event",
                    target_id=ev.id,
                    title=ev.title,
                    due_at=utc(ev.start_at),
                    status=status,
                    source_refs=[f"calendar_event:{ev.id}"]
                    + ([f"source_record:{ev.source_record_id}"] if ev.source_record_id else []),
                )
            )

        for index, first in enumerate(events):
            for second in events[index + 1 :]:
                if first.all_day or second.all_day:
                    continue
                if utc(first.start_at) < utc(second.end_at) and utc(second.start_at) < utc(
                    first.end_at
                ):
                    entries.append(
                        DeadlineEntry(
                            target_type="calendar_event",
                            target_id=first.id,
                            title=f"Conflict: {first.title} / {second.title}",
                            due_at=utc(first.start_at),
                            status="conflict",
                            source_refs=[
                                f"calendar_event:{first.id}",
                                f"calendar_event:{second.id}",
                            ],
                        )
                    )
                    if len(entries) >= 250:
                        break
            if len(entries) >= 250:
                break
        max_due = datetime.max.replace(tzinfo=UTC)
        entries.sort(key=lambda e: e.due_at or max_due)
        return DeadlineScanResult(
            generated_at=datetime.now(UTC),
            horizon_days=horizon_days,
            entries=entries,
        )
