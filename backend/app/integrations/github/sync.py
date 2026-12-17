"""Incremental read-only GitHub sync, project mapping, and connection lifecycle service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from fastapi import status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.evidence import EvidenceLink
from app.database.models.integrations import (
    ExternalObjectMap,
    GitHubRepositoryConfig,
    IntegrationConnection,
    IntegrationSyncRun,
)
from app.database.models.knowledge import Project, SourceRecord
from app.integrations.credentials import CredentialStore, InMemoryCredentialBackend
from app.integrations.github.client import GitHubClient, GitHubClientError
from app.integrations.github.normalizers import (
    NormalizedGitHubObject,
    normalize_commit,
    normalize_issue,
    normalize_pull_request,
    normalize_repository,
)
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.integrations import (
    GitHubRepositoryListResponse,
    GitHubRepositoryRecord,
    GitHubRepositorySelectionRequest,
    GitHubStatusResponse,
    GitHubSyncedObjectSummary,
    GitHubSyncRunListResponse,
    GitHubSyncRunRecord,
    ProjectGitHubActivityResponse,
)

_GITHUB_PROVIDER = "github"
_GITHUB_PAT_ACCOUNT = "github_pat"
_STALE_THRESHOLD = timedelta(hours=24)

_PERMISSIONS_GUIDANCE = [
    "Use a Fine-grained personal access token scoped ONLY to selected repositories.",
    (
        "Grant Read-only Repository permissions: Contents (Read), Issues (Read), "
        "Pull requests (Read), Metadata (Read)."
    ),
    (
        "Do NOT enable write permissions for Phase 10; ATLAS stores tokens in "
        "Windows Credential Manager and never logs or exposes them."
    ),
]


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _is_repo_stale(repo: GitHubRepositoryConfig, now: datetime) -> bool:
    if not repo.is_selected:
        return False
    if repo.last_sync_status in {"stale", "error"}:
        return True
    last = _as_utc(repo.last_synced_at)
    if last is None:
        return False
    return (now - last) > _STALE_THRESHOLD


class GitHubSyncService:
    """Orchestrates read-only GitHub PAT validation, repo allow-lists, and incremental sync."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        credential_store: CredentialStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        if credential_store is not None:
            self._creds = credential_store
        elif settings.app_env == "test":
            self._creds = CredentialStore(
                data_dir=settings.data_dir,
                prefer_os_keyring=False,
                backend=InMemoryCredentialBackend(),
            )
        else:
            self._creds = CredentialStore(data_dir=settings.data_dir, prefer_os_keyring=True)
        self._transport = transport

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def _make_client(self, token: str) -> GitHubClient:
        return GitHubClient(
            token=token,
            base_url=self._settings.github_api_base_url,
            api_version=self._settings.github_api_version,
            timeout_seconds=self._settings.github_timeout_seconds,
            transport=self._transport,
        )

    def _to_repo_record(
        self,
        repo: GitHubRepositoryConfig,
        project_names: dict[UUID, str],
        now: datetime,
    ) -> GitHubRepositoryRecord:
        effective_status = repo.last_sync_status
        if repo.is_selected and effective_status == "ok" and _is_repo_stale(repo, now):
            effective_status = "stale"
        return GitHubRepositoryRecord(
            id=repo.id,
            full_name=repo.full_name,
            repo_external_id=repo.repo_external_id,
            html_url=repo.html_url,
            default_branch=repo.default_branch,
            description=repo.description,
            is_private=repo.is_private,
            is_selected=repo.is_selected,
            linked_project_id=repo.linked_project_id,
            linked_project_name=(
                project_names.get(repo.linked_project_id) if repo.linked_project_id else None
            ),
            sync_cursor_updated_at=_as_utc(repo.sync_cursor_updated_at),
            last_synced_at=_as_utc(repo.last_synced_at),
            last_sync_status=effective_status,  # type: ignore[arg-type]
            last_error=repo.last_error,
            open_issues_count=repo.open_issues_count,
            open_prs_count=repo.open_prs_count,
            recent_commits_count=repo.recent_commits_count,
        )

    def _to_sync_run_record(self, row: IntegrationSyncRun) -> GitHubSyncRunRecord:
        return GitHubSyncRunRecord(
            id=row.id,
            provider=row.provider,
            repository_full_name=row.repository_full_name,
            status=row.status,  # type: ignore[arg-type]
            sync_mode=row.sync_mode,
            items_fetched=row.items_fetched,
            items_upserted=row.items_upserted,
            items_skipped=row.items_skipped,
            cursor_before=_as_utc(row.cursor_before),
            cursor_after=_as_utc(row.cursor_after),
            error_code=row.error_code,
            error_detail=row.error_detail,
            started_at=_as_utc(row.started_at) or datetime.now(UTC),
            completed_at=_as_utc(row.completed_at),
        )

    def get_status(self) -> GitHubStatusResponse:
        """Return safe non-secret connection status, repo counts, and freshness."""
        cred_summary = self._creds.summarize(provider=_GITHUB_PROVIDER, account=_GITHUB_PAT_ACCOUNT)
        health = self._db.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            return GitHubStatusResponse(
                connected=False,
                status="disconnected",
                credential_hint=cred_summary.masked_hint,
                credential_backend=cred_summary.backend,
                permissions_guidance=_PERMISSIONS_GUIDANCE,
            )

        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GITHUB_PROVIDER
                )
            )
            repos = list(session.scalars(select(GitHubRepositoryConfig)).all())
            selected = [r for r in repos if r.is_selected]
            synced = [r for r in selected if r.last_synced_at is not None]
            any_stale = any(_is_repo_stale(r, now) for r in selected)

            if conn is None or conn.status == "disconnected" or not cred_summary.configured:
                return GitHubStatusResponse(
                    connected=False,
                    status="disconnected",
                    account_label=conn.account_label if conn else None,
                    credential_hint=cred_summary.masked_hint,
                    credential_backend=cred_summary.backend,
                    discovered_repo_count=len(repos),
                    selected_repo_count=len(selected),
                    synced_repo_count=len(synced),
                    stale=False,
                    last_synced_at=_as_utc(conn.last_synced_at) if conn else None,
                    last_error=conn.last_error if conn else None,
                    permissions_guidance=_PERMISSIONS_GUIDANCE,
                )

            effective_status = conn.status
            if effective_status == "connected" and any_stale:
                effective_status = "stale"

            return GitHubStatusResponse(
                connected=True,
                status=effective_status,  # type: ignore[arg-type]
                account_label=conn.account_label,
                auth_mode=conn.auth_mode,
                credential_hint=cred_summary.masked_hint,
                credential_backend=cred_summary.backend,
                discovered_repo_count=len(repos),
                selected_repo_count=len(selected),
                synced_repo_count=len(synced),
                stale=any_stale,
                last_validated_at=_as_utc(conn.last_validated_at),
                last_synced_at=_as_utc(conn.last_synced_at),
                last_error=conn.last_error,
                permissions_guidance=_PERMISSIONS_GUIDANCE,
            )

    async def connect_pat(self, personal_access_token: str) -> GitHubStatusResponse:
        """Validate fine-grained PAT via read-only GET /user, store in OS vault, discover repos."""
        self._ensure_ready()
        token = personal_access_token.strip()
        client = self._make_client(token)
        viewer = await client.get_viewer()
        repos_payload = await client.list_accessible_repos(max_items=60)

        cred_ref, _backend = self._creds.save(
            provider=_GITHUB_PROVIDER,
            account=_GITHUB_PAT_ACCOUNT,
            secret=token,
        )
        now = datetime.now(UTC)
        account_login = str(viewer.get("login") or "github-user")

        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GITHUB_PROVIDER
                )
            )
            if conn is None:
                conn = IntegrationConnection(
                    provider=_GITHUB_PROVIDER,
                    account_label=account_login,
                    auth_mode="fine_grained_pat",
                    credential_ref=cred_ref,
                    status="connected",
                    selected_scopes_json=[],
                    metadata_json={"viewer_id": viewer.get("id")},
                    last_validated_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.add(conn)
                session.flush()
            else:
                conn.account_label = account_login
                conn.credential_ref = cred_ref
                conn.status = "connected"
                conn.last_validated_at = now
                conn.last_error = None
                conn.updated_at = now

            existing_by_name = {
                r.full_name: r
                for r in session.scalars(
                    select(GitHubRepositoryConfig).where(
                        GitHubRepositoryConfig.connection_id == conn.id
                    )
                ).all()
            }

            for item in repos_payload:
                full_name = str(item.get("full_name") or "").strip()
                if not full_name:
                    continue
                existing = existing_by_name.get(full_name)
                if existing is None:
                    # NEVER auto-select all accessible repositories by default.
                    session.add(
                        GitHubRepositoryConfig(
                            connection_id=conn.id,
                            full_name=full_name,
                            repo_external_id=str(item.get("id") or full_name),
                            html_url=str(item.get("html_url") or f"https://github.com/{full_name}"),
                            default_branch=item.get("default_branch"),
                            description=(str(item.get("description") or "")[:400] or None),
                            is_private=bool(item.get("private", False)),
                            is_selected=False,
                            last_sync_status="idle",
                            created_at=now,
                            updated_at=now,
                        )
                    )
                else:
                    existing.html_url = str(
                        item.get("html_url") or f"https://github.com/{full_name}"
                    )
                    existing.default_branch = item.get("default_branch")
                    existing.description = str(item.get("description") or "")[:400] or None
                    existing.is_private = bool(item.get("private", False))
                    existing.updated_at = now

        return self.get_status()

    def disconnect(self) -> GitHubStatusResponse:
        """Delete stored GitHub token and mark integration disconnected cleanly."""
        self._ensure_ready()
        self._creds.delete(provider=_GITHUB_PROVIDER, account=_GITHUB_PAT_ACCOUNT)
        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GITHUB_PROVIDER
                )
            )
            if conn is not None:
                conn.status = "disconnected"
                conn.credential_ref = None
                conn.last_error = None
                conn.updated_at = now
        return self.get_status()

    def list_repositories(self, *, selected_only: bool = False) -> GitHubRepositoryListResponse:
        """Return discovered/selected GitHub repositories and their linked project names."""
        self._ensure_ready()
        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            stmt = select(GitHubRepositoryConfig).order_by(
                GitHubRepositoryConfig.is_selected.desc(),
                GitHubRepositoryConfig.full_name.asc(),
            )
            if selected_only:
                stmt = stmt.where(GitHubRepositoryConfig.is_selected.is_(True))
            repos = list(session.scalars(stmt).all())
            project_ids = [r.linked_project_id for r in repos if r.linked_project_id is not None]
            project_names: dict[UUID, str] = {}
            if project_ids:
                for p in session.scalars(select(Project).where(Project.id.in_(project_ids))).all():
                    project_names[p.id] = p.name
            records = [self._to_repo_record(r, project_names, now) for r in repos]
            return GitHubRepositoryListResponse(
                items=records,
                total=len(records),
                selected_count=sum(1 for r in records if r.is_selected),
            )

    def update_repository_selection(
        self, payload: GitHubRepositorySelectionRequest
    ) -> GitHubRepositoryListResponse:
        """Update repository allow-list selection and project mappings cleanly."""
        self._ensure_ready()
        now = datetime.now(UTC)
        try:
            with self._db.session_scope() as session:
                know_repo = KnowledgeRepository(session)
                conn = session.scalar(
                    select(IntegrationConnection).where(
                        IntegrationConnection.provider == _GITHUB_PROVIDER
                    )
                )
                for item in payload.items:
                    repo_row = session.get(GitHubRepositoryConfig, item.repository_id)
                    if repo_row is None:
                        raise AtlasAPIError(
                            code="github_repo_not_found",
                            message=f"GitHub repository config '{item.repository_id}' not found.",
                            status_code=status.HTTP_404_NOT_FOUND,
                        )
                    target_project_id = item.linked_project_id
                    if item.create_project_name and item.create_project_name.strip():
                        created_proj = know_repo.create_project(
                            name=item.create_project_name.strip(),
                            description=f"Linked to GitHub repository {repo_row.full_name}.",
                            status="active",
                            start_date=None,
                            target_date=None,
                        )
                        target_project_id = created_proj.id
                    elif (
                        target_project_id is not None
                        and know_repo.get_project(target_project_id) is None
                    ):
                        raise AtlasAPIError(
                            code="project_not_found",
                            message=f"Project '{target_project_id}' was not found.",
                            status_code=status.HTTP_404_NOT_FOUND,
                        )

                    repo_row.is_selected = item.is_selected
                    repo_row.linked_project_id = target_project_id
                    repo_row.updated_at = now

                if conn is not None:
                    selected_names = list(
                        session.scalars(
                            select(GitHubRepositoryConfig.full_name).where(
                                GitHubRepositoryConfig.connection_id == conn.id,
                                GitHubRepositoryConfig.is_selected.is_(True),
                            )
                        ).all()
                    )
                    conn.selected_scopes_json = selected_names
                    conn.updated_at = now
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to update GitHub repository selection.") from exc

        return self.list_repositories(selected_only=False)

    def _upsert_normalized_object(
        self,
        *,
        session: Any,
        know_repo: KnowledgeRepository,
        item: NormalizedGitHubObject,
        linked_project_id: UUID | None,
        now: datetime,
    ) -> bool:
        """Upsert SourceRecord + ExternalObjectMap + optional Project EvidenceLink cleanly.

        Returns True when inserted/updated, False when skipped due to matching content_hash.
        """
        existing_map = session.scalar(
            select(ExternalObjectMap).where(
                ExternalObjectMap.provider == _GITHUB_PROVIDER,
                ExternalObjectMap.object_type == item.object_type,
                ExternalObjectMap.external_id == item.external_id,
            )
        )
        if existing_map is not None and existing_map.content_hash == item.content_hash:
            existing_map.last_synced_at = now
            existing_map.updated_at = now
            if linked_project_id and existing_map.local_project_id != linked_project_id:
                existing_map.local_project_id = linked_project_id
            src_row = know_repo.get_source_record(existing_map.source_record_id)
            if src_row is not None:
                src_row.observed_at = now
                src_row.freshness_status = "current"
            if linked_project_id and item.object_type in {"repository", "issue", "pull_request"}:
                self._ensure_project_evidence_link(
                    session=session,
                    know_repo=know_repo,
                    project_id=linked_project_id,
                    source_record_id=existing_map.source_record_id,
                    excerpt_ref=item.html_url,
                )
            return False

        src = know_repo.upsert_source_record(
            source_type=item.source_type,
            external_id=item.external_id,
            uri=item.html_url,
            title=item.title,
            content_hash=item.content_hash,
            source_updated_at=item.provider_updated_at,
            freshness_status="current",
            metadata=item.metadata,
        )
        if existing_map is None:
            session.add(
                ExternalObjectMap(
                    provider=_GITHUB_PROVIDER,
                    object_type=item.object_type,
                    external_id=item.external_id,
                    repository_full_name=item.repository_full_name,
                    html_url=item.html_url,
                    source_record_id=src.id,
                    local_project_id=linked_project_id,
                    content_hash=item.content_hash,
                    provider_updated_at=item.provider_updated_at,
                    last_synced_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            existing_map.source_record_id = src.id
            existing_map.local_project_id = linked_project_id
            existing_map.html_url = item.html_url
            existing_map.content_hash = item.content_hash
            existing_map.provider_updated_at = item.provider_updated_at
            existing_map.last_synced_at = now
            existing_map.updated_at = now

        if linked_project_id and item.object_type in {"repository", "issue", "pull_request"}:
            self._ensure_project_evidence_link(
                session=session,
                know_repo=know_repo,
                project_id=linked_project_id,
                source_record_id=src.id,
                excerpt_ref=item.html_url,
            )
        return True

    @staticmethod
    def _ensure_project_evidence_link(
        *,
        session: Any,
        know_repo: KnowledgeRepository,
        project_id: UUID,
        source_record_id: UUID,
        excerpt_ref: str,
    ) -> None:
        existing = session.scalar(
            select(EvidenceLink).where(
                EvidenceLink.record_type == "project",
                EvidenceLink.record_id == project_id,
                EvidenceLink.source_record_id == source_record_id,
            )
        )
        if existing is None:
            know_repo.create_evidence_link(
                record_type="project",
                record_id=project_id,
                source_record_id=source_record_id,
                excerpt_ref=excerpt_ref[:500],
                extraction_method="provider_sync",
                confidence=0.95,
            )

    async def sync_selected(
        self, *, repository_ids: list[UUID] | None = None
    ) -> list[GitHubSyncRunRecord]:
        """Run bounded incremental read-only sync for allow-listed repositories only."""
        self._ensure_ready()
        token = self._creds.load(provider=_GITHUB_PROVIDER, account=_GITHUB_PAT_ACCOUNT)
        if not token:
            raise AtlasAPIError(
                code="github_not_connected",
                message="Configure a read-only GitHub PAT in Settings before syncing.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GITHUB_PROVIDER
                )
            )
            if conn is None:
                raise AtlasAPIError(
                    code="github_not_connected",
                    message="GitHub integration is not initialized.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            conn_id = conn.id
            if repository_ids:
                requested = list(
                    session.scalars(
                        select(GitHubRepositoryConfig).where(
                            GitHubRepositoryConfig.id.in_(repository_ids)
                        )
                    ).all()
                )
                if len(requested) != len(set(repository_ids)):
                    raise AtlasAPIError(
                        code="github_repo_not_found",
                        message="One or more requested repositories were not found.",
                        status_code=status.HTTP_404_NOT_FOUND,
                    )
                if any(not r.is_selected for r in requested):
                    raise AtlasAPIError(
                        code="github_repo_not_allowlisted",
                        message=(
                            "Refused sync for repository outside the user's selected allow-list."
                        ),
                        status_code=status.HTTP_403_FORBIDDEN,
                    )
                target_repos = requested
            else:
                target_repos = list(
                    session.scalars(
                        select(GitHubRepositoryConfig).where(
                            GitHubRepositoryConfig.is_selected.is_(True)
                        )
                    ).all()
                )

        if not target_repos:
            raise AtlasAPIError(
                code="github_no_repositories_selected",
                message="Select at least one GitHub repository before running sync.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        client = self._make_client(token)
        runs_out: list[GitHubSyncRunRecord] = []
        max_items = self._settings.github_sync_max_items_per_repo

        for repo in target_repos:
            now = datetime.now(UTC)
            cursor_before = _as_utc(repo.sync_cursor_updated_at)
            sync_mode = "incremental" if cursor_before is not None else "initial"
            since = cursor_before or (now - timedelta(days=self._settings.github_sync_initial_days))

            with self._db.session_scope() as session:
                run_row = IntegrationSyncRun(
                    connection_id=conn_id,
                    provider=_GITHUB_PROVIDER,
                    repository_full_name=repo.full_name,
                    status="running",
                    sync_mode=sync_mode,
                    items_fetched=0,
                    items_upserted=0,
                    items_skipped=0,
                    cursor_before=cursor_before,
                    started_at=now,
                )
                session.add(run_row)
                session.flush()
                run_id = run_row.id

            try:
                repo_json = await client.get_repository(repo.full_name)
                issues_json = await client.list_issues(
                    repo.full_name, since=since, max_items=max_items
                )
                prs_json = await client.list_pull_requests(
                    repo.full_name, since=since, max_items=max_items
                )
                commits_json = await client.list_commits(
                    repo.full_name, since=since, max_items=min(30, max_items)
                )

                normalized: list[NormalizedGitHubObject] = [normalize_repository(repo_json)]
                for it in issues_json:
                    normalized.append(normalize_issue(repo.full_name, it))
                for pr in prs_json:
                    normalized.append(normalize_pull_request(repo.full_name, pr))
                for cm in commits_json:
                    normalized.append(normalize_commit(repo.full_name, cm))

                fetched_count = len(normalized)
                upserted_count = 0
                skipped_count = 0
                max_updated = cursor_before
                finished_at = datetime.now(UTC)

                with self._db.session_scope() as session:
                    know_repo = KnowledgeRepository(session)
                    db_repo = session.get(GitHubRepositoryConfig, repo.id)
                    linked_pid = db_repo.linked_project_id if db_repo else None

                    for obj in normalized:
                        changed = self._upsert_normalized_object(
                            session=session,
                            know_repo=know_repo,
                            item=obj,
                            linked_project_id=linked_pid,
                            now=finished_at,
                        )
                        if changed:
                            upserted_count += 1
                        else:
                            skipped_count += 1
                        if obj.provider_updated_at is not None and (
                            max_updated is None or obj.provider_updated_at > max_updated
                        ):
                            max_updated = obj.provider_updated_at

                    cursor_after = max_updated or finished_at
                    mapped_rows = session.execute(
                        select(ExternalObjectMap.object_type, SourceRecord.metadata_json)
                        .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
                        .where(
                            ExternalObjectMap.provider == _GITHUB_PROVIDER,
                            ExternalObjectMap.repository_full_name == repo.full_name,
                        )
                    ).all()
                    open_issues = sum(
                        1
                        for ot, meta in mapped_rows
                        if ot == "issue" and (meta or {}).get("state") == "open"
                    )
                    open_prs = sum(
                        1
                        for ot, meta in mapped_rows
                        if ot == "pull_request" and (meta or {}).get("state") == "open"
                    )
                    commits_total = sum(1 for ot, _meta in mapped_rows if ot == "commit")

                    if db_repo is not None:
                        db_repo.sync_cursor_updated_at = cursor_after
                        db_repo.last_synced_at = finished_at
                        db_repo.last_sync_status = "ok"
                        db_repo.last_error = None
                        db_repo.open_issues_count = open_issues
                        db_repo.open_prs_count = open_prs
                        db_repo.recent_commits_count = commits_total
                        db_repo.updated_at = finished_at

                    conn_row = session.get(IntegrationConnection, conn_id)
                    if conn_row is not None:
                        conn_row.status = "connected"
                        conn_row.last_synced_at = finished_at
                        conn_row.last_error = None
                        conn_row.updated_at = finished_at

                    run_db = session.get(IntegrationSyncRun, run_id)
                    assert run_db is not None
                    run_db.status = "completed"
                    run_db.items_fetched = fetched_count
                    run_db.items_upserted = upserted_count
                    run_db.items_skipped = skipped_count
                    run_db.cursor_after = cursor_after
                    run_db.completed_at = finished_at
                    runs_out.append(self._to_sync_run_record(run_db))
            except GitHubClientError as exc:
                failed_at = datetime.now(UTC)
                with self._db.session_scope() as session:
                    db_repo = session.get(GitHubRepositoryConfig, repo.id)
                    if db_repo is not None:
                        db_repo.last_sync_status = "error"
                        db_repo.last_error = exc.message
                        db_repo.updated_at = failed_at
                    conn_row = session.get(IntegrationConnection, conn_id)
                    if conn_row is not None:
                        conn_row.status = "error"
                        conn_row.last_error = exc.message
                        conn_row.updated_at = failed_at
                    run_db = session.get(IntegrationSyncRun, run_id)
                    assert run_db is not None
                    run_db.status = (
                        "rate_limited" if exc.code == "github_rate_limited" else "failed"
                    )
                    run_db.error_code = exc.code
                    run_db.error_detail = exc.message
                    run_db.completed_at = failed_at
                    runs_out.append(self._to_sync_run_record(run_db))

        return runs_out

    def list_sync_runs(self, *, limit: int = 25, offset: int = 0) -> GitHubSyncRunListResponse:
        """List recent GitHub synchronization runs for audit & staleness inspection."""
        self._ensure_ready()
        with self._db.session_scope() as session:
            stmt = (
                select(IntegrationSyncRun)
                .where(IntegrationSyncRun.provider == _GITHUB_PROVIDER)
                .order_by(IntegrationSyncRun.started_at.desc())
                .limit(limit)
                .offset(offset)
            )
            rows = list(session.scalars(stmt).all())
            all_rows = list(
                session.scalars(
                    select(IntegrationSyncRun.id).where(
                        IntegrationSyncRun.provider == _GITHUB_PROVIDER
                    )
                ).all()
            )
            items = [self._to_sync_run_record(r) for r in rows]
            return GitHubSyncRunListResponse(
                items=items,
                total=len(all_rows),
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < len(all_rows),
            )

    def get_project_github_activity(self, project_id: UUID) -> ProjectGitHubActivityResponse:
        """Return mapped GitHub repositories and latest synced objects for a project."""
        self._ensure_ready()
        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            proj = session.get(Project, project_id)
            if proj is None:
                raise AtlasAPIError(
                    code="project_not_found",
                    message=f"Project '{project_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            repos = list(
                session.scalars(
                    select(GitHubRepositoryConfig).where(
                        GitHubRepositoryConfig.linked_project_id == project_id,
                        GitHubRepositoryConfig.is_selected.is_(True),
                    )
                ).all()
            )
            repo_names = [r.full_name for r in repos]
            items_out: list[GitHubSyncedObjectSummary] = []
            if repo_names:
                rows = session.execute(
                    select(ExternalObjectMap, SourceRecord)
                    .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
                    .where(
                        ExternalObjectMap.provider == _GITHUB_PROVIDER,
                        ExternalObjectMap.repository_full_name.in_(repo_names),
                        ExternalObjectMap.object_type != "repository",
                    )
                    .order_by(
                        ExternalObjectMap.provider_updated_at.is_(None),
                        ExternalObjectMap.provider_updated_at.desc(),
                    )
                    .limit(15)
                ).all()
                for obj_map, src in rows:
                    meta = src.metadata_json or {}
                    items_out.append(
                        GitHubSyncedObjectSummary(
                            object_type=obj_map.object_type,
                            external_id=obj_map.external_id,
                            repository_full_name=obj_map.repository_full_name,
                            title=src.title or obj_map.external_id,
                            html_url=obj_map.html_url,
                            state=meta.get("state"),
                            author=meta.get("author"),
                            freshness_status=src.freshness_status,
                            provider_updated_at=_as_utc(obj_map.provider_updated_at),
                            metadata=meta,
                        )
                    )

            repo_recs = [self._to_repo_record(r, {project_id: proj.name}, now) for r in repos]
            latest_sync = max(
                (r.last_synced_at for r in repo_recs if r.last_synced_at is not None),
                default=None,
            )
            return ProjectGitHubActivityResponse(
                project_id=project_id,
                repositories=repo_recs,
                recent_items=items_out,
                last_synced_at=latest_sync,
                stale=any(_is_repo_stale(r, now) for r in repos),
            )
