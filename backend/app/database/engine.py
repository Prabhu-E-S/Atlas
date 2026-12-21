"""SQLAlchemy engine, session boundaries, loopback validation, and DB health checks."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlparse

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import AtlasAPIError
from app.schemas.conversations import DatabaseHealthStatus

_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class DatabaseConfigurationError(AtlasAPIError):
    """Raised when DATABASE_URL violates local-first security rules."""

    def __init__(self, message: str) -> None:
        super().__init__(
            code="invalid_database_url",
            message=message,
            status_code=500,
        )


def validate_local_database_url(database_url: str, *, allow_sqlite: bool = False) -> str:
    """Validate that PostgreSQL connects strictly to loopback (or SQLite in test mode)."""
    cleaned = database_url.strip()
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()

    if scheme.startswith("sqlite"):
        if not allow_sqlite:
            raise DatabaseConfigurationError(
                "SQLite is permitted only in test mode; configure local PostgreSQL."
            )
        return cleaned

    if not scheme.startswith("postgresql"):
        raise DatabaseConfigurationError(
            "Unsupported database scheme; ATLAS requires local PostgreSQL."
        )

    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_LOCAL_HOSTS:
        raise DatabaseConfigurationError(
            "PostgreSQL host must resolve to loopback (127.0.0.1 or localhost)."
        )

    return cleaned


class DatabaseManager:
    """Owns SQLAlchemy Engine, session factory, transaction boundaries, and readiness."""

    def __init__(
        self,
        *,
        database_url: str | None,
        allow_sqlite: bool = False,
        pool_pre_ping: bool = True,
    ) -> None:
        self._configured = bool(database_url and database_url.strip())
        self._config_error: str | None = None
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None

        if self._configured and database_url:
            try:
                validated_url = validate_local_database_url(
                    database_url,
                    allow_sqlite=allow_sqlite,
                )
                connect_args: dict[str, object] = {}
                if validated_url.startswith("sqlite"):
                    connect_args["check_same_thread"] = False
                elif validated_url.startswith("postgresql"):
                    connect_args["connect_timeout"] = 3

                self._engine = create_engine(
                    validated_url,
                    pool_pre_ping=pool_pre_ping,
                    connect_args=connect_args,
                    future=True,
                )
                self._session_factory = sessionmaker(
                    bind=self._engine,
                    autoflush=False,
                    expire_on_commit=False,
                )
            except DatabaseConfigurationError as exc:
                self._config_error = exc.message

    @property
    def is_configured(self) -> bool:
        return self._configured and self._engine is not None

    @property
    def engine(self) -> Engine | None:
        return self._engine

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """Yield a transactional SQLAlchemy session and clean up safely."""
        if self._session_factory is None:
            raise RuntimeError("Database session factory is not initialized.")
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def check_health(self) -> DatabaseHealthStatus:
        """Check local database connectivity and schema readiness without exposing URLs."""
        if not self._configured:
            return DatabaseHealthStatus(
                status="not_configured",
                schema_ready=False,
                scheduling_schema_ready=False,
                detail="DATABASE_URL is not configured for local PostgreSQL.",
            )

        if self._config_error is not None or self._engine is None:
            return DatabaseHealthStatus(
                status="unavailable",
                schema_ready=False,
                scheduling_schema_ready=False,
                detail=self._config_error or "Database engine failed to initialize.",
            )

        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                inspector = inspect(conn)
                tables = set(inspector.get_table_names())
                agent_run_cols = (
                    {col["name"] for col in inspector.get_columns("agent_runs")}
                    if "agent_runs" in tables
                    else set()
                )
                calendar_cols = (
                    {col["name"] for col in inspector.get_columns("calendar_events")}
                    if "calendar_events" in tables
                    else set()
                )
        except SQLAlchemyError:
            return DatabaseHealthStatus(
                status="unavailable",
                schema_ready=False,
                context_schema_ready=False,
                documents_schema_ready=False,
                harness_schema_ready=False,
                workflows_schema_ready=False,
                agents_schema_ready=False,
                github_schema_ready=False,
                google_schema_ready=False,
                actions_schema_ready=False,
                scheduling_schema_ready=False,
                detail="Local PostgreSQL database is unreachable or refused connection.",
            )

        has_conv_schema = {"conversations", "messages"} <= tables
        has_context_schema = {
            "projects",
            "people",
            "tasks",
            "decisions",
            "calendar_events",
            "source_records",
            "relationships",
            "evidence_links",
        } <= tables
        has_documents_schema = {
            "documents",
            "document_versions",
            "document_chunks",
            "chunk_embeddings",
        } <= tables
        has_harness_schema = {
            "approvals",
            "tool_executions",
            "audit_events",
        } <= tables
        has_workflows_schema = {"agent_runs"} <= tables
        has_agents_schema = has_workflows_schema and (
            {"delegated_agents", "agent_outputs", "disagreements"} <= agent_run_cols
        )
        has_github_schema = {
            "integration_connections",
            "github_repositories",
            "integration_sync_runs",
            "external_object_map",
        } <= tables
        has_google_schema = (
            has_github_schema
            and {"proposed_tasks"} <= tables
            and {"html_url", "recurrence_rule", "status"} <= calendar_cols
        )
        has_actions_schema = {
            "action_plans",
            "action_steps",
            "local_action_artifacts",
        } <= tables
        has_scheduling_schema = {"scheduled_jobs", "job_runs", "scheduler_leases"} <= tables

        if not has_conv_schema:
            return DatabaseHealthStatus(
                status="unavailable",
                schema_ready=False,
                context_schema_ready=False,
                documents_schema_ready=False,
                harness_schema_ready=False,
                workflows_schema_ready=False,
                agents_schema_ready=False,
                github_schema_ready=False,
                google_schema_ready=False,
                actions_schema_ready=False,
                scheduling_schema_ready=has_scheduling_schema,
                detail=(
                    "PostgreSQL connected, but schema migrations are not applied "
                    "(run alembic upgrade head)."
                ),
            )

        if (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
            and has_agents_schema
            and has_github_schema
            and has_google_schema
            and has_actions_schema
            and has_scheduling_schema
        ):
            detail = "Local PostgreSQL is connected and schemas are ready."
        elif (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
            and has_agents_schema
            and has_github_schema
            and has_google_schema
            and has_actions_schema
        ):
            detail = (
                "Local PostgreSQL is connected (Phase 12 action execution; "
                "run alembic upgrade head for Phase 13 scheduling)."
            )
        elif (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
            and has_agents_schema
            and has_github_schema
            and has_google_schema
        ):
            detail = (
                "PostgreSQL connected (integrations ready; "
                "run alembic upgrade head for Phase 12 action execution)."
            )
        elif (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
            and has_agents_schema
            and has_github_schema
        ):
            detail = (
                "PostgreSQL connected (GitHub ready; "
                "run alembic upgrade head for Gmail/Calendar integration)."
            )
        elif (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
            and has_agents_schema
        ):
            detail = (
                "PostgreSQL connected (agents ready; "
                "run alembic upgrade head for GitHub integration)."
            )
        elif (
            has_context_schema
            and has_documents_schema
            and has_harness_schema
            and has_workflows_schema
        ):
            detail = (
                "PostgreSQL connected (workflows ready; "
                "run alembic upgrade head for specialized agents)."
            )
        elif has_context_schema and has_documents_schema and has_harness_schema:
            detail = (
                "PostgreSQL connected (harness ready; run alembic upgrade head for workflows)."
            )
        elif has_context_schema and has_documents_schema:
            detail = (
                "PostgreSQL connected (documents ready; run alembic upgrade head for harness)."
            )
        elif has_context_schema:
            detail = "PostgreSQL connected (context ready; run alembic upgrade head for documents)."
        else:
            detail = "PostgreSQL connected (conversations ready; run alembic upgrade head)."

        return DatabaseHealthStatus(
            status="reachable",
            schema_ready=True,
            context_schema_ready=has_context_schema,
            documents_schema_ready=has_documents_schema,
            harness_schema_ready=has_harness_schema,
            workflows_schema_ready=has_workflows_schema,
            agents_schema_ready=has_agents_schema,
            github_schema_ready=has_github_schema,
            google_schema_ready=has_google_schema,
            actions_schema_ready=has_actions_schema,
            scheduling_schema_ready=has_scheduling_schema,
            detail=detail,
        )

    def dispose(self) -> None:
        """Dispose connection pool cleanly on application shutdown."""
        if self._engine is not None:
            self._engine.dispose()
