"""Allow-listed read-only GitHub tools enforced through the ATLAS harness and repo allow-list."""

from __future__ import annotations

from uuid import UUID

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.errors import AtlasAPIError
from app.database.engine import DatabaseManager
from app.database.models.integrations import ExternalObjectMap, GitHubRepositoryConfig
from app.database.models.knowledge import SourceRecord
from app.harness.definitions import ToolDefinition, ToolExecutionContext, ToolHandlerResult
from app.harness.registry import ToolRegistry


class ListRepositoriesInput(BaseModel):
    """Input schema for listing allow-listed GitHub repositories."""

    model_config = ConfigDict(extra="forbid")

    project_id: UUID | None = None
    limit: int = Field(default=20, ge=1, le=50)


class RepositoryActivityInput(BaseModel):
    """Input schema for reading activity on one allow-listed GitHub repository."""

    model_config = ConfigDict(extra="forbid")

    repository: str = Field(min_length=3, max_length=255)
    limit: int = Field(default=10, ge=1, le=25)


class ListOpenIssuesInput(BaseModel):
    """Input schema for listing open synced GitHub issues."""

    model_config = ConfigDict(extra="forbid")

    repository: str | None = Field(default=None, max_length=255)
    project_id: UUID | None = None
    limit: int = Field(default=12, ge=1, le=25)


class PullRequestSummaryInput(BaseModel):
    """Input schema for summarizing synced GitHub pull requests."""

    model_config = ConfigDict(extra="forbid")

    repository: str | None = Field(default=None, max_length=255)
    project_id: UUID | None = None
    state: str | None = Field(default=None, max_length=20)
    limit: int = Field(default=12, ge=1, le=25)


def _assert_repo_in_allowlist(session, repository: str) -> GitHubRepositoryConfig:
    repo = session.scalar(
        select(GitHubRepositoryConfig).where(
            GitHubRepositoryConfig.full_name == repository.strip()
        )
    )
    if repo is None or not repo.is_selected:
        raise AtlasAPIError(
            code="github_repo_not_allowlisted",
            message=f"Repository '{repository}' is not in the user's selected GitHub allow-list.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return repo


def register_github_tools(registry: ToolRegistry, db_manager: DatabaseManager) -> None:
    """Register strictly read-only Phase 10 GitHub harness tools before registry freeze."""

    def _list_repositories_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, ListRepositoriesInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "repositories": []},
                source_refs=["atlas://integrations/github/unavailable"],
            )

        with db_manager.session_scope() as session:
            stmt = select(GitHubRepositoryConfig).where(
                GitHubRepositoryConfig.is_selected.is_(True)
            )
            if args.project_id is not None:
                stmt = stmt.where(GitHubRepositoryConfig.linked_project_id == args.project_id)
            repos = list(
                session.scalars(
                    stmt.order_by(GitHubRepositoryConfig.full_name.asc()).limit(args.limit)
                ).all()
            )
            items = []
            refs: list[str] = []
            for r in repos:
                ref = r.html_url
                refs.append(ref)
                items.append(
                    {
                        "id": str(r.id),
                        "full_name": r.full_name,
                        "linked_project_id": (
                            str(r.linked_project_id) if r.linked_project_id else None
                        ),
                        "last_synced_at": (
                            r.last_synced_at.isoformat() if r.last_synced_at else None
                        ),
                        "last_sync_status": r.last_sync_status,
                        "open_issues_count": r.open_issues_count,
                        "open_prs_count": r.open_prs_count,
                        "recent_commits_count": r.recent_commits_count,
                        "ref": ref,
                    }
                )
        return ToolHandlerResult(
            data={"repositories": items, "count": len(items)},
            source_refs=refs[:20],
        )

    def _get_repository_activity_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, RepositoryActivityInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "activity": []},
                source_refs=["atlas://integrations/github/unavailable"],
            )

        with db_manager.session_scope() as session:
            repo = _assert_repo_in_allowlist(session, args.repository)
            rows = session.execute(
                select(ExternalObjectMap, SourceRecord)
                .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
                .where(
                    ExternalObjectMap.provider == "github",
                    ExternalObjectMap.repository_full_name == repo.full_name,
                    ExternalObjectMap.object_type != "repository",
                )
                .order_by(
                    ExternalObjectMap.provider_updated_at.is_(None),
                    ExternalObjectMap.provider_updated_at.desc(),
                )
                .limit(args.limit)
            ).all()
            activity = []
            refs = [repo.html_url]
            for obj_map, src in rows:
                ref = obj_map.html_url or f"github://{obj_map.external_id}"
                refs.append(ref)
                meta = src.metadata_json or {}
                activity.append(
                    {
                        "object_type": obj_map.object_type,
                        "external_id": obj_map.external_id,
                        "title": src.title,
                        "state": meta.get("state"),
                        "author": meta.get("author"),
                        "updated_at": (
                            obj_map.provider_updated_at.isoformat()
                            if obj_map.provider_updated_at
                            else None
                        ),
                        "ref": ref,
                    }
                )
        return ToolHandlerResult(
            data={
                "repository": repo.full_name,
                "last_synced_at": repo.last_synced_at.isoformat() if repo.last_synced_at else None,
                "last_sync_status": repo.last_sync_status,
                "activity": activity,
            },
            source_refs=refs[:20],
        )

    def _list_open_issues_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, ListOpenIssuesInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "issues": []},
                source_refs=["atlas://integrations/github/unavailable"],
            )

        with db_manager.session_scope() as session:
            allowed_stmt = select(GitHubRepositoryConfig.full_name).where(
                GitHubRepositoryConfig.is_selected.is_(True)
            )
            if args.project_id is not None:
                allowed_stmt = allowed_stmt.where(
                    GitHubRepositoryConfig.linked_project_id == args.project_id
                )
            allowed_names = list(session.scalars(allowed_stmt).all())
            if args.repository:
                repo = _assert_repo_in_allowlist(session, args.repository)
                allowed_names = [repo.full_name]

            if not allowed_names:
                return ToolHandlerResult(data={"issues": []}, source_refs=[])

            rows = session.execute(
                select(ExternalObjectMap, SourceRecord)
                .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
                .where(
                    ExternalObjectMap.provider == "github",
                    ExternalObjectMap.object_type == "issue",
                    ExternalObjectMap.repository_full_name.in_(allowed_names),
                )
                .order_by(
                    ExternalObjectMap.provider_updated_at.is_(None),
                    ExternalObjectMap.provider_updated_at.desc(),
                )
                .limit(args.limit * 2)
            ).all()
            issues = []
            refs: list[str] = []
            for obj_map, src in rows:
                meta = src.metadata_json or {}
                if meta.get("state") != "open":
                    continue
                ref = obj_map.html_url or f"github://{obj_map.external_id}"
                refs.append(ref)
                issues.append(
                    {
                        "external_id": obj_map.external_id,
                        "repository": obj_map.repository_full_name,
                        "title": src.title,
                        "author": meta.get("author"),
                        "labels": meta.get("labels", []),
                        "ref": ref,
                    }
                )
                if len(issues) >= args.limit:
                    break
        return ToolHandlerResult(data={"issues": issues}, source_refs=refs[:20])

    def _get_pull_request_summary_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, PullRequestSummaryInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.github_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "pull_requests": []},
                source_refs=["atlas://integrations/github/unavailable"],
            )

        with db_manager.session_scope() as session:
            allowed_stmt = select(GitHubRepositoryConfig.full_name).where(
                GitHubRepositoryConfig.is_selected.is_(True)
            )
            if args.project_id is not None:
                allowed_stmt = allowed_stmt.where(
                    GitHubRepositoryConfig.linked_project_id == args.project_id
                )
            allowed_names = list(session.scalars(allowed_stmt).all())
            if args.repository:
                repo = _assert_repo_in_allowlist(session, args.repository)
                allowed_names = [repo.full_name]

            if not allowed_names:
                return ToolHandlerResult(data={"pull_requests": []}, source_refs=[])

            rows = session.execute(
                select(ExternalObjectMap, SourceRecord)
                .join(SourceRecord, ExternalObjectMap.source_record_id == SourceRecord.id)
                .where(
                    ExternalObjectMap.provider == "github",
                    ExternalObjectMap.object_type == "pull_request",
                    ExternalObjectMap.repository_full_name.in_(allowed_names),
                )
                .order_by(
                    ExternalObjectMap.provider_updated_at.is_(None),
                    ExternalObjectMap.provider_updated_at.desc(),
                )
                .limit(args.limit * 2)
            ).all()
            prs = []
            refs: list[str] = []
            for obj_map, src in rows:
                meta = src.metadata_json or {}
                pr_state = meta.get("state")
                if args.state and pr_state != args.state:
                    continue
                ref = obj_map.html_url or f"github://{obj_map.external_id}"
                refs.append(ref)
                prs.append(
                    {
                        "external_id": obj_map.external_id,
                        "repository": obj_map.repository_full_name,
                        "title": src.title,
                        "state": pr_state,
                        "draft": bool(meta.get("draft", False)),
                        "author": meta.get("author"),
                        "ref": ref,
                    }
                )
                if len(prs) >= args.limit:
                    break
        return ToolHandlerResult(data={"pull_requests": prs}, source_refs=refs[:20])

    registry.register(
        ToolDefinition(
            name="list_repositories",
            description="Read-only lookup of user-selected GitHub repositories synced into ATLAS.",
            input_schema=ListRepositoriesInput,
            permission_class="read_only",
            timeout_seconds=5.0,
            max_output_chars=8192,
            idempotent=True,
            owner="github_integration",
            handler=_list_repositories_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_repository_activity",
            description=(
                "Read-only issues, pull requests, and commits for an allow-listed GitHub repo."
            ),
            input_schema=RepositoryActivityInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="github_integration",
            handler=_get_repository_activity_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_open_issues",
            description="Read-only list of open synced issues across allow-listed GitHub repos.",
            input_schema=ListOpenIssuesInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="github_integration",
            handler=_list_open_issues_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_pull_request_summary",
            description="Read-only summary of synced pull requests for allow-listed GitHub repos.",
            input_schema=PullRequestSummaryInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="github_integration",
            handler=_get_pull_request_summary_handler,
        )
    )
