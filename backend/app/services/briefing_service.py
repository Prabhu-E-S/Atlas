"""Bounded, evidence-backed summaries of synchronized records, with local date windows."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.database.models.knowledge import CalendarEvent, SourceRecord, Task
from app.scheduler.triggers import utc
from app.schemas.scheduling import Briefing, BriefingItem, BriefingSection


class DailyBriefingService:
    def __init__(self, db_manager):
        self._db = db_manager

    def generate_daily_briefing(self):
        return self.generate(kind="daily")

    def generate_weekly_review(self):
        return self.generate(kind="weekly")

    def generate(self, *, kind: Literal["daily", "weekly"], timezone="Asia/Kolkata", now=None):
        now = utc(now or datetime.now(UTC))

        local = now.astimezone(ZoneInfo(timezone))

        start = local.replace(hour=0, minute=0, second=0, microsecond=0)

        end = start + timedelta(days=1 if kind == "daily" else 7)

        since = now - timedelta(days=1 if kind == "daily" else 7)

        with self._db.session_scope() as session:
            tasks = session.scalars(
                select(Task)
                .where(Task.status.notin_(["done", "cancelled"]))
                .order_by(Task.due_at, Task.id)
                .limit(50)
            ).all()

            events = session.scalars(
                select(CalendarEvent)
                .where(
                    CalendarEvent.status != "cancelled",
                    CalendarEvent.end_at >= utc(start),
                    CalendarEvent.start_at < utc(end),
                )
                .order_by(CalendarEvent.start_at)
                .limit(30)
            ).all()

            sources = session.scalars(
                select(SourceRecord)
                .where(
                    SourceRecord.freshness_status == "current",
                    SourceRecord.observed_at >= since,
                    SourceRecord.source_type.in_(
                        ["gmail", "github_pr", "github_issue", "github_commit"]
                    ),
                )
                .order_by(SourceRecord.observed_at.desc())
                .limit(40)
            ).all()

            def item(row, type_):
                refs = [f"{type_}:{row.id}"]

                if getattr(row, "source_record_id", None):
                    refs.append(f"source_record:{row.source_record_id}")

                return BriefingItem(
                    title=row.title or "Untitled",
                    summary=(
                        f"Due {utc(row.due_at).isoformat()}"
                        if type_ == "task" and row.due_at
                        else f"Starts {utc(row.start_at).isoformat()}"
                        if type_ == "calendar_event"
                        else (
                            str(
                                (row.metadata_json or {}).get("snippet")
                                or (row.metadata_json or {}).get("excerpt")
                                or ""
                            )[:300]
                            + f" — Observed {utc(row.observed_at).isoformat()}"
                        )
                        if type_ == "source_record"
                        else "No due date"
                    ),
                    source_refs=refs,
                )

            sections = [
                BriefingSection(title="Open commitments", items=[item(t, "task") for t in tasks]),
                BriefingSection(
                    title="Upcoming events", items=[item(e, "calendar_event") for e in events]
                ),
                BriefingSection(
                    title="Recent mail and GitHub activity",
                    items=[item(s, "source_record") for s in sources],
                ),
            ]

        return Briefing(kind=kind, generated_at=now, sections=sections)
