"""Allow-listed read-only Gmail and Google Calendar tools for Communication & Planning agents."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.database.engine import DatabaseManager
from app.database.models.integrations import ExternalObjectMap
from app.database.models.knowledge import CalendarEvent, Project, SourceRecord
from app.harness.definitions import ToolDefinition, ToolExecutionContext, ToolHandlerResult
from app.harness.registry import ToolRegistry
from app.integrations.calendar.normalizers import as_utc, detect_event_conflicts


class SearchEmailMetadataInput(BaseModel):
    """Schema for searching locally synced read-only Gmail messages."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=200)
    project_id: UUID | None = None
    limit: int = Field(default=8, ge=1, le=20)


class GetEmailMessageDetailInput(BaseModel):
    """Schema for retrieving a synced Gmail message snippet and bounded excerpt."""

    model_config = ConfigDict(extra="forbid")

    source_record_id: UUID | None = None
    external_id: str | None = Field(default=None, max_length=255)


class ListCalendarEventsInput(BaseModel):
    """Schema for querying synced Google Calendar events with timezone & overlap info."""

    model_config = ConfigDict(extra="forbid")

    window_days: int = Field(default=14, ge=1, le=60)
    project_id: UUID | None = None
    include_past_days: int = Field(default=1, ge=0, le=14)
    limit: int = Field(default=20, ge=1, le=50)


class FindScheduleWindowsInput(BaseModel):
    """Schema for finding open focus windows between busy timed calendar events."""

    model_config = ConfigDict(extra="forbid")

    days_ahead: int = Field(default=5, ge=1, le=14)
    min_minutes: int = Field(default=60, ge=15, le=480)
    workday_start_hour: int = Field(default=9, ge=0, le=22)
    workday_end_hour: int = Field(default=18, ge=1, le=23)


def register_google_tools(registry: ToolRegistry, db_manager: DatabaseManager) -> None:
    """Register strictly read-only Phase 11 Gmail & Calendar tools before registry freeze."""

    def _search_email_metadata_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, SearchEmailMetadataInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.google_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "messages": []},
                source_refs=["atlas://integrations/google/unavailable"],
            )

        q_lower = args.query.strip().lower()
        with db_manager.session_scope() as session:
            stmt = (
                select(SourceRecord, ExternalObjectMap)
                .join(
                    ExternalObjectMap,
                    (ExternalObjectMap.source_record_id == SourceRecord.id)
                    & (ExternalObjectMap.provider == "google")
                    & (ExternalObjectMap.object_type == "gmail_message"),
                )
                .where(
                    SourceRecord.source_type == "gmail",
                    SourceRecord.freshness_status != "unavailable",
                )
            )
            if args.project_id is not None:
                stmt = stmt.where(ExternalObjectMap.local_project_id == args.project_id)
            rows = session.execute(
                stmt.order_by(
                    SourceRecord.source_updated_at.desc().nulls_last(),
                    SourceRecord.observed_at.desc(),
                ).limit(args.limit * 3)
            ).all()

            results = []
            refs: list[str] = []
            for src, mapping in rows:
                meta = src.metadata_json or {}
                hay = " ".join(
                    [
                        str(src.title or ""),
                        str(meta.get("sender") or ""),
                        str(meta.get("snippet") or ""),
                        str(meta.get("body_excerpt") or ""),
                    ]
                ).lower()
                if q_lower and q_lower not in hay:
                    continue
                ref = f"gmail://{src.external_id or src.id}"
                refs.append(ref)
                results.append(
                    {
                        "source_record_id": str(src.id),
                        "external_id": src.external_id,
                        "subject": src.title,
                        "sender": meta.get("sender"),
                        "received_at": (
                            src.source_updated_at.isoformat() if src.source_updated_at else None
                        ),
                        "snippet": meta.get("snippet"),
                        "linked_project_id": (
                            str(mapping.local_project_id)
                            if mapping and mapping.local_project_id
                            else None
                        ),
                        "suggested_project_name": meta.get("suggested_project_name"),
                        "match_reason": meta.get("match_reason"),
                        "untrusted_origin": True,
                        "ref": ref,
                    }
                )
                if len(results) >= args.limit:
                    break
        return ToolHandlerResult(
            data={"messages": results, "untrusted_origin": True},
            source_refs=refs[:20],
        )

    def _get_email_message_detail_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, GetEmailMessageDetailInput)
        if args.source_record_id is None and not args.external_id:
            return ToolHandlerResult(
                data={"found": False, "error": "Provide source_record_id or external_id."},
                source_refs=[],
            )
        health = db_manager.check_health()
        if health.status != "reachable" or not health.google_schema_ready:
            return ToolHandlerResult(
                data={"found": False, "database_status": health.status},
                source_refs=["atlas://integrations/google/unavailable"],
            )

        with db_manager.session_scope() as session:
            src: SourceRecord | None = None
            if args.source_record_id is not None:
                src = session.get(SourceRecord, args.source_record_id)
            elif args.external_id:
                src = session.scalar(
                    select(SourceRecord).where(
                        SourceRecord.source_type == "gmail",
                        SourceRecord.external_id == args.external_id.strip(),
                    )
                )
            if src is None or src.source_type != "gmail":
                return ToolHandlerResult(data={"found": False}, source_refs=[])

            meta = src.metadata_json or {}
            ref = f"gmail://{src.external_id or src.id}"
            return ToolHandlerResult(
                data={
                    "found": True,
                    "source_record_id": str(src.id),
                    "external_id": src.external_id,
                    "subject": src.title,
                    "sender": meta.get("sender"),
                    "recipients": meta.get("recipients", []),
                    "received_at": (
                        src.source_updated_at.isoformat() if src.source_updated_at else None
                    ),
                    "snippet": meta.get("snippet"),
                    "body_excerpt": meta.get("body_excerpt"),
                    "labels": meta.get("labels", []),
                    "has_attachments": bool(meta.get("has_attachments", False)),
                    "html_url": src.uri,
                    "untrusted_origin": True,
                },
                source_refs=[ref],
            )

    def _list_calendar_events_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, ListCalendarEventsInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.google_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "events": []},
                source_refs=["atlas://integrations/google/unavailable"],
            )

        now = datetime.now(UTC)
        start_after = now - timedelta(days=args.include_past_days)
        end_before = now + timedelta(days=args.window_days)

        with db_manager.session_scope() as session:
            stmt = (
                select(CalendarEvent)
                .where(
                    CalendarEvent.status != "cancelled",
                    CalendarEvent.end_at >= start_after,
                    CalendarEvent.start_at <= end_before,
                )
                .order_by(CalendarEvent.start_at.asc())
                .limit(args.limit)
            )
            if args.project_id is not None:
                stmt = stmt.where(CalendarEvent.project_id == args.project_id)
            rows = list(session.scalars(stmt).all())

            project_ids = {ev.project_id for ev in rows if ev.project_id is not None}
            project_names: dict[UUID, str] = {}
            if project_ids:
                proj_rows = session.scalars(
                    select(Project).where(Project.id.in_(project_ids))
                ).all()
                project_names = {p.id: p.name for p in proj_rows}

            conflicts = detect_event_conflicts(
                [(ev.id, ev.start_at, ev.end_at, ev.all_day, ev.status) for ev in rows]
            )
            events_out = []
            refs: list[str] = []
            for ev in rows:
                ref = f"gcal://{ev.external_id or ev.id}"
                refs.append(ref)
                ev_conflicts = conflicts.get(ev.id, [])
                events_out.append(
                    {
                        "id": str(ev.id),
                        "title": ev.title,
                        "start_at": as_utc(ev.start_at).isoformat(),
                        "end_at": as_utc(ev.end_at).isoformat(),
                        "timezone": ev.timezone_name,
                        "is_all_day": ev.all_day,
                        "location": ev.location,
                        "recurrence_rule": ev.recurrence_rule,
                        "status": ev.status,
                        "project_name": (
                            project_names.get(ev.project_id) if ev.project_id else None
                        ),
                        "has_conflict": len(ev_conflicts) > 0,
                        "untrusted_origin": True,
                        "ref": ref,
                    }
                )
        return ToolHandlerResult(
            data={
                "events": events_out,
                "conflict_count": sum(1 for item in events_out if item["has_conflict"]),
                "untrusted_origin": True,
            },
            source_refs=refs[:20],
        )

    def _find_schedule_windows_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, FindScheduleWindowsInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.google_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "free_windows": []},
                source_refs=["atlas://integrations/google/unavailable"],
            )

        now = datetime.now(UTC)
        end_horizon = now + timedelta(days=args.days_ahead)
        with db_manager.session_scope() as session:
            events = list(
                session.scalars(
                    select(CalendarEvent)
                    .where(
                        CalendarEvent.status != "cancelled",
                        CalendarEvent.all_day.is_(False),
                        CalendarEvent.end_at >= now,
                        CalendarEvent.start_at <= end_horizon,
                    )
                    .order_by(CalendarEvent.start_at.asc())
                ).all()
            )

        windows: list[dict[str, object]] = []
        min_delta = timedelta(minutes=args.min_minutes)
        start_hr = min(args.workday_start_hour, args.workday_end_hour - 1)
        end_hr = max(args.workday_end_hour, start_hr + 1)

        for day_offset in range(args.days_ahead):
            day = (now + timedelta(days=day_offset)).date()
            day_start = max(now, datetime.combine(day, time(hour=start_hr), tzinfo=UTC))
            day_end = datetime.combine(day, time(hour=end_hr), tzinfo=UTC)
            if day_end <= day_start:
                continue

            day_busy = sorted(
                [
                    (max(day_start, as_utc(ev.start_at)), min(day_end, as_utc(ev.end_at)))
                    for ev in events
                    if as_utc(ev.end_at) > day_start and as_utc(ev.start_at) < day_end
                ],
                key=lambda pair: pair[0],
            )
            cursor = day_start
            for b_start, b_end in day_busy:
                if b_start - cursor >= min_delta:
                    mins = int((b_start - cursor).total_seconds() // 60)
                    windows.append(
                        {
                            "start_at": cursor.isoformat(),
                            "end_at": b_start.isoformat(),
                            "duration_minutes": mins,
                        }
                    )
                if b_end > cursor:
                    cursor = b_end
            if day_end - cursor >= min_delta:
                mins = int((day_end - cursor).total_seconds() // 60)
                windows.append(
                    {
                        "start_at": cursor.isoformat(),
                        "end_at": day_end.isoformat(),
                        "duration_minutes": mins,
                    }
                )
            if len(windows) >= 15:
                break

        return ToolHandlerResult(
            data={
                "free_windows": windows[:15],
                "busy_events_evaluated": len(events),
                "min_minutes": args.min_minutes,
            },
            source_refs=["atlas://calendar/schedule_windows"],
        )

    registry.register(
        ToolDefinition(
            name="search_email_metadata",
            description=(
                "Read-only search across synced Gmail subject, sender, and snippet records."
            ),
            input_schema=SearchEmailMetadataInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="communication_agent",
            handler=_search_email_metadata_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_email_message_detail",
            description="Read-only retrieval of one synced Gmail message header and body excerpt.",
            input_schema=GetEmailMessageDetailInput,
            permission_class="read_only",
            timeout_seconds=5.0,
            max_output_chars=8192,
            idempotent=True,
            owner="communication_agent",
            handler=_get_email_message_detail_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_calendar_events",
            description=(
                "Read-only lookup of synced Google Calendar events, timezones, and conflicts."
            ),
            input_schema=ListCalendarEventsInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="planning_agent",
            handler=_list_calendar_events_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="find_schedule_windows",
            description=(
                "Read-only finder returning open focus windows across synced calendar commitments."
            ),
            input_schema=FindScheduleWindowsInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="planning_agent",
            handler=_find_schedule_windows_handler,
        )
    )
