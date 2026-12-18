"""Incremental read-only Google Calendar sync service with syncToken 410 recovery."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.integrations import ExternalObjectMap, IntegrationSyncRun
from app.database.models.knowledge import CalendarEvent, Project, SourceRecord
from app.integrations.calendar.client import (
    GoogleCalendarClient,
    GoogleCalendarClientError,
)
from app.integrations.calendar.normalizers import (
    as_utc,
    detect_event_conflicts,
    normalize_calendar_event,
)
from app.integrations.google.oauth import GoogleOAuthService
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.google import (
    GoogleCalendarEventListResponse,
    GoogleCalendarEventRecord,
    GoogleSyncRunRecord,
)
from app.services.action_extraction import suggest_project_match

_CALENDAR_READ_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"


def _utc_now() -> datetime:
    return datetime.now(UTC)


class GoogleCalendarSyncService:
    """Synchronizes bounded read-only Google Calendar events and detects schedule overlaps."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        oauth_service: GoogleOAuthService,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        self._oauth = oauth_service
        self._client = GoogleCalendarClient(
            base_url=settings.google_api_base_url,
            timeout_seconds=settings.google_timeout_seconds,
            transport=transport,
        )

    async def _call_with_refresh(self, fn: Any) -> Any:
        token = await self._oauth.get_valid_access_token(required_scope=_CALENDAR_READ_SCOPE)
        try:
            return await fn(token)
        except GoogleCalendarClientError as exc:
            if exc.status_code == 401:
                refreshed = await self._oauth.get_valid_access_token(
                    force_refresh=True,
                    required_scope=_CALENDAR_READ_SCOPE,
                )
                return await fn(refreshed)
            raise

    async def sync(
        self,
        *,
        full_resync: bool = False,
    ) -> tuple[GoogleSyncRunRecord, list[str]]:
        """Sync primary Google Calendar using syncToken incremental flow or bounded window."""
        conn = self._oauth.ensure_connection_row()
        _, calendar_sync_token = self._oauth.get_sync_cursors()
        sync_mode = "initial" if (full_resync or not calendar_sync_token) else "incremental"
        warnings: list[str] = []

        try:
            with self._db.session_scope() as session:
                run = IntegrationSyncRun(
                    connection_id=conn.id,
                    provider="google_calendar",
                    repository_full_name="calendar:primary",
                    status="running",
                    sync_mode=sync_mode,
                )
                session.add(run)
                session.flush()
                run_id = run.id
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

        fetched = 0
        upserted = 0
        skipped = 0
        next_sync_token: str | None = calendar_sync_token

        try:
            raw_items: list[dict[str, Any]] = []
            cal_tz: str | None = None

            if sync_mode == "incremental" and calendar_sync_token:
                try:
                    raw_items, next_sync_token, cal_tz = await self._call_with_refresh(
                        lambda tok: self._client.list_events(
                            tok,
                            sync_token=calendar_sync_token,
                        )
                    )
                except GoogleCalendarClientError as exc:
                    if exc.status_code == 410:
                        warnings.append(
                            "Google Calendar syncToken expired (410); "
                            "fell back to bounded window sync."
                        )
                        sync_mode = "initial_fallback"
                        self._oauth.update_sync_metadata(clear_calendar_cursor=True)
                        calendar_sync_token = None
                    else:
                        raise

            if sync_mode in {"initial", "initial_fallback"} or calendar_sync_token is None:
                now = _utc_now()
                time_min = now - timedelta(days=max(1, self._settings.calendar_sync_past_days))
                time_max = now + timedelta(days=max(1, self._settings.calendar_sync_future_days))
                raw_items, next_sync_token, cal_tz = await self._call_with_refresh(
                    lambda tok: self._client.list_events(
                        tok,
                        time_min=time_min,
                        time_max=time_max,
                    )
                )

            with self._db.session_scope() as session:
                projects = list(session.scalars(select(Project)).all())
                repo = KnowledgeRepository(session)

                for raw_event in raw_items:
                    normalized = normalize_calendar_event(raw_event, calendar_timezone=cal_tz)
                    if normalized is None:
                        continue
                    fetched += 1

                    existing_map = session.scalar(
                        select(ExternalObjectMap).where(
                            ExternalObjectMap.provider == "google",
                            ExternalObjectMap.object_type == "calendar_event",
                            ExternalObjectMap.external_id == normalized.external_id,
                        )
                    )

                    if (
                        existing_map is not None
                        and existing_map.content_hash == normalized.content_hash
                    ):
                        existing_map.last_synced_at = _utc_now()
                        skipped += 1
                        continue

                    text_for_match = (
                        f"{normalized.title} {normalized.description or ''} "
                        f"{' '.join(normalized.attendees)}"
                    )
                    suggestion = suggest_project_match(text_for_match, projects)
                    meta = normalized.to_metadata()
                    if suggestion.project_id is not None:
                        meta["suggested_project_id"] = str(suggestion.project_id)
                        meta["suggested_project_name"] = suggestion.project_name
                        meta["match_reason"] = suggestion.match_reason

                    source_record = repo.upsert_source_record(
                        source_type="google_calendar",
                        external_id=normalized.external_id,
                        uri=normalized.html_url,
                        title=normalized.title,
                        content_hash=normalized.content_hash,
                        source_updated_at=normalized.updated_at,
                        freshness_status="current",
                        metadata=meta,
                    )

                    cal_row = session.scalar(
                        select(CalendarEvent).where(
                            CalendarEvent.external_id == normalized.external_id
                        )
                    )
                    preserved_project_id = (
                        cal_row.project_id
                        if cal_row is not None and cal_row.project_id is not None
                        else (existing_map.local_project_id if existing_map else None)
                    )

                    if cal_row is None:
                        cal_row = CalendarEvent(
                            external_id=normalized.external_id,
                            title=normalized.title,
                            start_at=normalized.start_at,
                            end_at=normalized.end_at,
                            timezone_name=normalized.timezone or "UTC",
                            all_day=normalized.is_all_day,
                            location=normalized.location,
                            html_url=normalized.html_url,
                            recurrence_rule=normalized.recurrence_rule,
                            status=normalized.status,
                            project_id=preserved_project_id,
                            source_record_id=source_record.id,
                        )
                        session.add(cal_row)
                    else:
                        cal_row.title = normalized.title
                        cal_row.start_at = normalized.start_at
                        cal_row.end_at = normalized.end_at
                        cal_row.timezone_name = normalized.timezone or "UTC"
                        cal_row.all_day = normalized.is_all_day
                        cal_row.location = normalized.location
                        cal_row.html_url = normalized.html_url
                        cal_row.recurrence_rule = normalized.recurrence_rule
                        cal_row.status = normalized.status
                        cal_row.source_record_id = source_record.id
                        cal_row.project_id = preserved_project_id

                    if existing_map is None:
                        existing_map = ExternalObjectMap(
                            provider="google",
                            object_type="calendar_event",
                            external_id=normalized.external_id,
                            repository_full_name="calendar:primary",
                            html_url=normalized.html_url,
                            source_record_id=source_record.id,
                            local_project_id=preserved_project_id,
                            content_hash=normalized.content_hash,
                            provider_updated_at=normalized.updated_at,
                            last_synced_at=_utc_now(),
                        )
                        session.add(existing_map)
                    else:
                        existing_map.source_record_id = source_record.id
                        existing_map.html_url = normalized.html_url
                        existing_map.content_hash = normalized.content_hash
                        existing_map.provider_updated_at = normalized.updated_at
                        existing_map.last_synced_at = _utc_now()

                    upserted += 1

                run_row = session.get(IntegrationSyncRun, run_id)
                if run_row is not None:
                    run_row.sync_mode = sync_mode
                    run_row.status = "completed"
                    run_row.items_fetched = fetched
                    run_row.items_upserted = upserted
                    run_row.items_skipped = skipped
                    run_row.completed_at = _utc_now()
                session.flush()
                run_record = self._to_run_record(run_row)

            self._oauth.update_sync_metadata(
                calendar_sync_token=next_sync_token,
                last_synced_at=_utc_now(),
                last_error=None,
            )
            return run_record, warnings

        except AtlasAPIError as exc:
            self._mark_run_failed(run_id, exc.code, exc.message, fetched, upserted, skipped)
            raise
        except GoogleCalendarClientError as exc:
            run_status = "rate_limited" if exc.error_code == "CALENDAR_RATE_LIMITED" else "failed"
            self._mark_run_failed(
                run_id,
                exc.error_code,
                exc.message,
                fetched,
                upserted,
                skipped,
                run_status=run_status,
            )
            self._oauth.update_sync_metadata(last_error=exc.message, mark_error=True)
            raise AtlasAPIError(
                status_code=exc.status_code,
                code=exc.error_code.lower(),
                message=exc.message,
            ) from exc
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def list_events(
        self,
        *,
        start_after: datetime | None = None,
        end_before: datetime | None = None,
        project_id: UUID | None = None,
        include_cancelled: bool = False,
        limit: int = 100,
    ) -> GoogleCalendarEventListResponse:
        """List synced calendar events chronologically with overlap conflict indicators."""
        try:
            with self._db.session_scope() as session:
                stmt = select(CalendarEvent, SourceRecord).outerjoin(
                    SourceRecord,
                    CalendarEvent.source_record_id == SourceRecord.id,
                )
                if not include_cancelled:
                    stmt = stmt.where(CalendarEvent.status != "cancelled")
                if start_after is not None:
                    stmt = stmt.where(CalendarEvent.end_at >= as_utc(start_after))
                if end_before is not None:
                    stmt = stmt.where(CalendarEvent.start_at <= as_utc(end_before))
                if project_id is not None:
                    stmt = stmt.where(CalendarEvent.project_id == project_id)

                rows = session.execute(
                    stmt.order_by(CalendarEvent.start_at.asc()).limit(limit)
                ).all()

                project_ids: set[UUID] = set()
                for ev, src in rows:
                    if ev.project_id:
                        project_ids.add(ev.project_id)
                    raw_sug = (src.metadata_json or {}).get("suggested_project_id") if src else None
                    if raw_sug:
                        try:
                            project_ids.add(UUID(str(raw_sug)))
                        except ValueError:
                            pass
                project_names: dict[UUID, str] = {}
                if project_ids:
                    proj_rows = session.scalars(
                        select(Project).where(Project.id.in_(project_ids))
                    ).all()
                    project_names = {p.id: p.name for p in proj_rows}

                conflicts = detect_event_conflicts(
                    [
                        (ev.id, ev.start_at, ev.end_at, ev.all_day, ev.status)
                        for ev, _ in rows
                    ]
                )

                items: list[GoogleCalendarEventRecord] = []
                conflict_events = 0
                for ev, src in rows:
                    meta = dict(src.metadata_json or {}) if src and src.metadata_json else {}
                    sug_id: UUID | None = None
                    if meta.get("suggested_project_id"):
                        try:
                            sug_id = UUID(str(meta["suggested_project_id"]))
                        except ValueError:
                            sug_id = None
                    ev_conflicts = conflicts.get(ev.id, [])
                    has_conflict = len(ev_conflicts) > 0
                    if has_conflict:
                        conflict_events += 1

                    items.append(
                        GoogleCalendarEventRecord(
                            id=ev.id,
                            source_record_id=ev.source_record_id,
                            external_id=ev.external_id or str(ev.id),
                            title=ev.title,
                            description=meta.get("description"),
                            start_at=as_utc(ev.start_at),
                            end_at=as_utc(ev.end_at),
                            timezone=ev.timezone_name,
                            is_all_day=ev.all_day,
                            location=ev.location,
                            html_url=ev.html_url,
                            recurrence_rule=ev.recurrence_rule,
                            status=ev.status,
                            attendees=[str(a) for a in meta.get("attendees", []) if a],
                            linked_project_id=ev.project_id,
                            linked_project_name=(
                                project_names.get(ev.project_id) if ev.project_id else None
                            ),
                            suggested_project_id=sug_id,
                            suggested_project_name=(
                                project_names.get(sug_id)
                                if sug_id
                                else meta.get("suggested_project_name")
                            ),
                            match_reason=meta.get("match_reason"),
                            has_conflict=has_conflict,
                            conflict_event_ids=ev_conflicts,
                        )
                    )
                return GoogleCalendarEventListResponse(
                    items=items,
                    total=len(items),
                    conflict_count=conflict_events,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def _mark_run_failed(
        self,
        run_id: UUID,
        error_code: str,
        error_detail: str,
        fetched: int,
        upserted: int,
        skipped: int,
        *,
        run_status: str = "failed",
    ) -> None:
        with self._db.session_scope() as session:
            run_row = session.get(IntegrationSyncRun, run_id)
            if run_row is not None:
                run_row.status = run_status
                run_row.items_fetched = fetched
                run_row.items_upserted = upserted
                run_row.items_skipped = skipped
                run_row.error_code = error_code
                run_row.error_detail = error_detail
                run_row.completed_at = _utc_now()

    @staticmethod
    def _to_run_record(row: IntegrationSyncRun | None) -> GoogleSyncRunRecord:
        if row is None:
            return GoogleSyncRunRecord(
                id=UUID(int=0),
                provider="google_calendar",
                sync_scope="calendar:primary",
                status="completed",
                sync_mode="initial",
                items_fetched=0,
                items_upserted=0,
                items_skipped=0,
                started_at=_utc_now(),
                completed_at=_utc_now(),
            )
        return GoogleSyncRunRecord(
            id=row.id,
            provider=row.provider,
            sync_scope=row.repository_full_name,
            status=row.status,  # type: ignore[arg-type]
            sync_mode=row.sync_mode,
            items_fetched=row.items_fetched,
            items_upserted=row.items_upserted,
            items_skipped=row.items_skipped,
            error_code=row.error_code,
            error_detail=row.error_detail,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )
