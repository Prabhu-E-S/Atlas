"""Incremental read-only Gmail sync service with historyId reset & proposal extraction."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.evidence import EvidenceLink
from app.database.models.integrations import (
    ExternalObjectMap,
    IntegrationSyncRun,
    ProposedTask,
)
from app.database.models.knowledge import Project, SourceRecord, Task
from app.integrations.gmail.client import GmailClient, GmailClientError
from app.integrations.gmail.normalizers import (
    is_primary_inbox_labels,
    normalize_gmail_message,
)
from app.integrations.google.oauth import GoogleOAuthService
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.google import (
    GoogleEmailListResponse,
    GoogleSyncRunRecord,
)
from app.services.action_extraction import (
    ActionExtractionService,
    email_source_to_record,
    suggest_project_match,
)

_GMAIL_READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
_GMAIL_FILTER_VERSION = "primary_inbox_v3"
_PRIMARY_INBOX_QUERY_FILTER = (
    "in:inbox -category:promotions -category:updates -category:social -category:forums"
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class GmailSyncService:
    """Synchronizes bounded read-only Gmail metadata, excerpts, and candidate tasks."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        oauth_service: GoogleOAuthService,
        action_service: ActionExtractionService,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        self._oauth = oauth_service
        self._actions = action_service
        self._client = GmailClient(
            base_url=settings.google_api_base_url,
            timeout_seconds=settings.google_timeout_seconds,
            transport=transport,
        )

    async def _call_with_refresh(self, fn: Any) -> Any:
        token = await self._oauth.get_valid_access_token(required_scope=_GMAIL_READ_SCOPE)
        try:
            return await fn(token)
        except GmailClientError as exc:
            if exc.status_code == 401:
                refreshed = await self._oauth.get_valid_access_token(
                    force_refresh=True,
                    required_scope=_GMAIL_READ_SCOPE,
                )
                return await fn(refreshed)
            raise

    async def sync(
        self,
        *,
        full_resync: bool = False,
        max_messages: int | None = None,
    ) -> tuple[GoogleSyncRunRecord, int, list[str]]:
        """Run bounded or incremental Gmail sync and extract pending ProposedTasks."""
        conn = self._oauth.ensure_connection_row()
        gmail_history_id, _ = self._oauth.get_sync_cursors()
        conn_meta = dict(conn.metadata_json or {}) if conn.metadata_json else {}
        filter_upgrade = conn_meta.get("gmail_filter_version") != _GMAIL_FILTER_VERSION
        sync_mode = (
            "initial"
            if (full_resync or not gmail_history_id or filter_upgrade)
            else "incremental"
        )
        reconcile_full_set = bool(full_resync or filter_upgrade)
        limit_count = min(100, max(1, max_messages or self._settings.gmail_sync_max_messages))
        warnings: list[str] = []
        proposed_created = 0

        try:
            with self._db.session_scope() as session:
                run = IntegrationSyncRun(
                    connection_id=conn.id,
                    provider="gmail",
                    repository_full_name="gmail:inbox",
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
        removed = 0
        new_history_id: str | None = gmail_history_id
        remove_ids: set[str] = set()
        active_inbox_ids: set[str] = set()

        try:
            message_ids: list[str] = []
            if sync_mode == "incremental" and gmail_history_id:
                try:
                    message_ids, history_removals, new_history_id = await self._call_with_refresh(
                        lambda tok: self._client.list_history_changes(
                            tok,
                            start_history_id=gmail_history_id,
                            max_results=limit_count,
                        )
                    )
                    remove_ids.update(history_removals)
                except GmailClientError as exc:
                    if exc.status_code == 404:
                        warnings.append(
                            "Gmail historyId expired; fell back to bounded recent resync."
                        )
                        sync_mode = "initial_fallback"
                        self._oauth.update_sync_metadata(clear_gmail_cursor=True)
                        gmail_history_id = None
                    else:
                        raise

            if sync_mode in {"initial", "initial_fallback"} or gmail_history_id is None:
                # Prioritize unread Primary Inbox messages first, then top up with newest Primary
                # Inbox mail up to limit_count (avoids missing messages under local clock skew).
                unread_cap = min(15, limit_count)
                unread_ids = await self._call_with_refresh(
                    lambda tok: self._client.list_message_ids(
                        tok,
                        query=f"{_PRIMARY_INBOX_QUERY_FILTER} is:unread",
                        max_results=unread_cap,
                    )
                )
                recent_ids = await self._call_with_refresh(
                    lambda tok: self._client.list_message_ids(
                        tok,
                        query=_PRIMARY_INBOX_QUERY_FILTER,
                        max_results=limit_count,
                    )
                )
                combined_ids: list[str] = []
                seen_ids: set[str] = set()
                for mid in [*unread_ids, *recent_ids]:
                    if mid not in seen_ids:
                        seen_ids.add(mid)
                        combined_ids.append(mid)
                        if len(combined_ids) >= limit_count:
                            break
                message_ids = combined_ids
                active_inbox_ids.update(message_ids)
                profile = await self._call_with_refresh(
                    lambda tok: self._client.get_profile(tok)
                )
                if isinstance(profile, dict) and profile.get("historyId"):
                    new_history_id = str(profile["historyId"])

            raw_messages: list[dict[str, Any]] = []
            for msg_id in message_ids:
                try:
                    raw_msg = await self._call_with_refresh(
                        lambda tok, mid=msg_id: self._client.get_message(tok, mid)
                    )
                except GmailClientError as exc:
                    if exc.status_code == 404:
                        # Deleted upstream between listing/history and fetch.
                        remove_ids.add(msg_id)
                        active_inbox_ids.discard(msg_id)
                        continue
                    raise
                raw_messages.append(raw_msg)

            with self._db.session_scope() as session:
                projects = list(session.scalars(select(Project)).all())
                repo = KnowledgeRepository(session)

                for raw_msg in raw_messages:
                    fetched += 1
                    normalized = normalize_gmail_message(raw_msg)
                    if normalized.history_id and new_history_id is None:
                        new_history_id = normalized.history_id

                    if not is_primary_inbox_labels(normalized.labels):
                        remove_ids.add(normalized.external_id)
                        active_inbox_ids.discard(normalized.external_id)
                        skipped += 1
                        continue

                    existing_map = session.scalar(
                        select(ExternalObjectMap).where(
                            ExternalObjectMap.provider == "google",
                            ExternalObjectMap.object_type == "gmail_message",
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
                        f"{normalized.subject} {normalized.sender} {normalized.body_excerpt}"
                    )
                    suggestion = suggest_project_match(text_for_match, projects)
                    meta = normalized.to_metadata()
                    if suggestion.project_id is not None:
                        meta["suggested_project_id"] = str(suggestion.project_id)
                        meta["suggested_project_name"] = suggestion.project_name
                        meta["match_reason"] = suggestion.match_reason

                    source_record = repo.upsert_source_record(
                        source_type="gmail",
                        external_id=normalized.external_id,
                        uri=normalized.html_url,
                        title=normalized.subject,
                        content_hash=normalized.content_hash,
                        source_updated_at=normalized.received_at,
                        freshness_status="current",
                        metadata=meta,
                    )

                    if existing_map is None:
                        existing_map = ExternalObjectMap(
                            provider="google",
                            object_type="gmail_message",
                            external_id=normalized.external_id,
                            repository_full_name="gmail:inbox",
                            html_url=normalized.html_url,
                            source_record_id=source_record.id,
                            local_project_id=None,
                            content_hash=normalized.content_hash,
                            provider_updated_at=normalized.received_at,
                            last_synced_at=_utc_now(),
                        )
                        session.add(existing_map)
                    else:
                        existing_map.source_record_id = source_record.id
                        existing_map.html_url = normalized.html_url
                        existing_map.content_hash = normalized.content_hash
                        existing_map.provider_updated_at = normalized.received_at
                        existing_map.last_synced_at = _utc_now()

                    proposed = self._actions.propose_for_synced_email(
                        session=session,
                        source_record=source_record,
                        normalized=normalized,
                        suggestion=suggestion,
                    )
                    if proposed is not None:
                        proposed_created += 1
                    upserted += 1

                removed = self._prune_stale_gmail_records(
                    session=session,
                    remove_ids=remove_ids,
                    active_inbox_ids=active_inbox_ids,
                    reconcile_full_set=reconcile_full_set,
                )

                run_row = session.get(IntegrationSyncRun, run_id)
                if run_row is not None:
                    run_row.sync_mode = sync_mode
                    run_row.status = "completed"
                    run_row.items_fetched = fetched
                    run_row.items_upserted = upserted
                    run_row.items_skipped = skipped
                    run_row.completed_at = _utc_now()
                session.flush()
                run_record = self._to_run_record(run_row, proposed_created, items_removed=removed)

            self._oauth.update_sync_metadata(
                gmail_history_id=new_history_id,
                gmail_filter_version=_GMAIL_FILTER_VERSION,
                last_synced_at=_utc_now(),
                last_error=None,
            )
            return run_record, proposed_created, warnings

        except AtlasAPIError as exc:
            self._mark_run_failed(run_id, exc.code, exc.message, fetched, upserted, skipped)
            raise
        except GmailClientError as exc:
            run_status = "rate_limited" if exc.error_code == "GMAIL_RATE_LIMITED" else "failed"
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

    def list_messages(
        self,
        *,
        project_id: UUID | None = None,
        query: str | None = None,
        limit: int = 40,
        offset: int = 0,
    ) -> GoogleEmailListResponse:
        """Return synced Gmail messages stored locally in ATLAS."""
        try:
            with self._db.session_scope() as session:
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
                if project_id is not None:
                    stmt = stmt.where(ExternalObjectMap.local_project_id == project_id)

                rows = session.execute(
                    stmt.order_by(
                        SourceRecord.source_updated_at.desc().nulls_last(),
                        SourceRecord.observed_at.desc(),
                    )
                ).all()

                if query and query.strip():
                    q_lower = query.strip().lower()
                    filtered_rows = []
                    for src, mapping in rows:
                        meta = src.metadata_json or {}
                        hay = " ".join(
                            [
                                str(src.title or ""),
                                str(meta.get("sender") or ""),
                                str(meta.get("body_excerpt") or meta.get("snippet") or ""),
                            ]
                        ).lower()
                        if q_lower in hay:
                            filtered_rows.append((src, mapping))
                else:
                    filtered_rows = list(rows)

                total = len(filtered_rows)
                paged = filtered_rows[offset : offset + limit]

                project_ids: set[UUID] = set()
                for src, mapping in paged:
                    if mapping and mapping.local_project_id:
                        project_ids.add(mapping.local_project_id)
                    raw_sug = (src.metadata_json or {}).get("suggested_project_id")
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

                pending_count = int(
                    session.scalar(
                        select(func.count(ProposedTask.id)).where(ProposedTask.status == "pending")
                    )
                    or 0
                )
                items = [
                    email_source_to_record(src, mapping, project_names=project_names)
                    for src, mapping in paged
                ]
                return GoogleEmailListResponse(
                    items=items,
                    total=total,
                    pending_proposed_count=pending_count,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def get_message_detail(self, source_record_id: UUID) -> GoogleEmailListResponse:
        """Fetch one synced email record by source_record_id."""
        with self._db.session_scope() as session:
            src = session.get(SourceRecord, source_record_id)
            if src is None or src.source_type != "gmail":
                raise AtlasAPIError(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="email_source_not_found",
                    message="Synced Gmail message was not found.",
                )
            mapping = session.scalar(
                select(ExternalObjectMap).where(
                    ExternalObjectMap.provider == "google",
                    ExternalObjectMap.object_type == "gmail_message",
                    ExternalObjectMap.source_record_id == src.id,
                )
            )
            proj_ids: set[UUID] = set()
            if mapping and mapping.local_project_id:
                proj_ids.add(mapping.local_project_id)
            raw_sug = (src.metadata_json or {}).get("suggested_project_id")
            if raw_sug:
                try:
                    proj_ids.add(UUID(str(raw_sug)))
                except ValueError:
                    pass
            proj_names: dict[UUID, str] = {}
            if proj_ids:
                proj_rows = session.scalars(
                    select(Project).where(Project.id.in_(proj_ids))
                ).all()
                proj_names = {p.id: p.name for p in proj_rows}
            rec = email_source_to_record(src, mapping, project_names=proj_names)
            return GoogleEmailListResponse(items=[rec], total=1, pending_proposed_count=0)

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
    def _prune_stale_gmail_records(
        *,
        session: Any,
        remove_ids: set[str],
        active_inbox_ids: set[str],
        reconcile_full_set: bool,
    ) -> int:
        """Delete locally cached Gmail rows removed from Primary Inbox or promoted/trashed."""
        rows = session.execute(
            select(ExternalObjectMap, SourceRecord)
            .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
            .where(
                ExternalObjectMap.provider == "google",
                ExternalObjectMap.object_type == "gmail_message",
            )
        ).all()

        removed_count = 0
        for obj_map, src in rows:
            labels = list((src.metadata_json or {}).get("labels") or [])
            non_primary = not is_primary_inbox_labels(labels)
            explicitly_removed = obj_map.external_id in remove_ids
            absent_on_reconcile = reconcile_full_set and (
                obj_map.external_id not in active_inbox_ids
            )
            if not (explicitly_removed or non_primary or absent_on_reconcile):
                continue

            unconfirmed = session.scalars(
                select(ProposedTask).where(
                    ProposedTask.source_record_id == src.id,
                    ProposedTask.status != "confirmed",
                )
            ).all()
            for prop in unconfirmed:
                session.delete(prop)

            has_task_ref = (
                session.scalar(select(Task.id).where(Task.source_record_id == src.id).limit(1))
                is not None
            )
            has_evidence_ref = (
                session.scalar(
                    select(EvidenceLink.id)
                    .where(EvidenceLink.source_record_id == src.id)
                    .limit(1)
                )
                is not None
            )
            has_confirmed_prop = (
                session.scalar(
                    select(ProposedTask.id)
                    .where(
                        ProposedTask.source_record_id == src.id,
                        ProposedTask.status == "confirmed",
                    )
                    .limit(1)
                )
                is not None
            )

            session.delete(obj_map)
            if has_task_ref or has_evidence_ref or has_confirmed_prop:
                src.freshness_status = "unavailable"
            else:
                session.delete(src)
            removed_count += 1

        session.flush()
        return removed_count

    @staticmethod
    def _to_run_record(
        row: IntegrationSyncRun | None,
        proposed_created: int,
        *,
        items_removed: int = 0,
    ) -> GoogleSyncRunRecord:
        if row is None:
            return GoogleSyncRunRecord(
                id=UUID(int=0),
                provider="gmail",
                sync_scope="gmail:inbox",
                status="completed",
                sync_mode="initial",
                items_fetched=0,
                items_upserted=0,
                items_skipped=0,
                items_removed=items_removed,
                proposed_tasks_created=proposed_created,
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
            items_removed=items_removed,
            proposed_tasks_created=proposed_created,
            error_code=row.error_code,
            error_detail=row.error_detail,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )
