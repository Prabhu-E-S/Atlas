"""Repository layer for Phase 13 scheduling job definitions and run history."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select

from app.core.errors import AtlasAPIError
from app.database.engine import DatabaseManager
from app.database.models.scheduling import ALLOWED_JOB_TYPES, JobRun, ScheduledJob


def _compute_next_run(schedule_expression: str, timezone_name: str) -> datetime:
    """Use the same APScheduler trigger semantics for validation and execution."""
    from app.scheduler.triggers import next_run

    return next_run(schedule_expression, timezone_name)


class SchedulingRepository:
    """Encapsulates queries for scheduled jobs and job run history."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db_manager = db_manager

    # --- Scheduled Jobs ---
    def list_jobs(self, *, limit: int = 25, offset: int = 0) -> tuple[list[ScheduledJob], int]:
        with self._db_manager.session_scope() as session:
            total = int(session.scalar(select(func.count(ScheduledJob.id))) or 0)
            stmt = (
                select(ScheduledJob)
                .order_by(ScheduledJob.updated_at.desc(), ScheduledJob.id.desc())
                .limit(limit)
                .offset(offset)
            )
            jobs = list(session.scalars(stmt).all())
            return jobs, total

    def get_job(self, job_key: str) -> ScheduledJob | None:
        with self._db_manager.session_scope() as session:
            job = session.scalar(select(ScheduledJob).where(ScheduledJob.job_key == job_key))
            return job

    def create_job(
        self,
        *,
        job_key: str,
        job_type: str,
        schedule_expression: str,
        timezone: str = "Asia/Kolkata",
        enabled: bool = True,
        configuration: dict[str, Any] | None = None,
    ) -> ScheduledJob:
        with self._db_manager.session_scope() as session:
            existing = session.scalar(select(ScheduledJob).where(ScheduledJob.job_key == job_key))
            if existing is not None:
                raise AtlasAPIError(
                    code="scheduled_job_exists",
                    message=f"Job key '{job_key}' already exists.",
                    status_code=status.HTTP_409_CONFLICT,
                )
        if job_type not in ALLOWED_JOB_TYPES:
            raise AtlasAPIError(
                code="invalid_job_type",
                message=f"Unknown job type '{job_type}'.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        with self._db_manager.session_scope() as session:
            job = ScheduledJob(
                job_key=job_key,
                job_type=job_type,
                schedule_expression=schedule_expression,
                timezone=timezone,
                enabled=enabled,
                configuration=configuration,
            )
            job.next_run_at = _compute_next_run(schedule_expression, timezone)
            session.add(job)
            session.flush()
            return job

    def update_job(self, job_key: str, **changes: Any) -> ScheduledJob | None:
        allowed_keys = {"schedule_expression", "timezone", "enabled", "configuration"}
        with self._db_manager.session_scope() as session:
            job = session.scalar(select(ScheduledJob).where(ScheduledJob.job_key == job_key))
            if job is None:
                return None
            for key in allowed_keys:
                if key in changes:
                    setattr(job, key, changes[key])
            if "schedule_expression" in changes or "timezone" in changes:
                job.next_run_at = _compute_next_run(job.schedule_expression, job.timezone)
            session.add(job)
            session.flush()
            return job

    def delete_job(self, job_key: str) -> bool:
        with self._db_manager.session_scope() as session:
            job = session.scalar(select(ScheduledJob).where(ScheduledJob.job_key == job_key))
            if job is None:
                return False
            session.delete(job)
            session.flush()
            return True

    # --- Job Runs ---
    def list_runs(
        self,
        *,
        job_id: UUID | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[JobRun], int]:
        with self._db_manager.session_scope() as session:
            count_stmt = select(func.count(JobRun.id))
            stmt = select(JobRun)
            if job_id is not None:
                count_stmt = count_stmt.where(JobRun.job_id == job_id)
                stmt = stmt.where(JobRun.job_id == job_id)
            total = int(session.scalar(count_stmt) or 0)
            stmt = (
                stmt.order_by(JobRun.created_at.desc(), JobRun.id.desc())
                .limit(limit)
                .offset(offset)
            )
            runs = list(session.scalars(stmt).all())
            return runs, total

    def get_run(self, run_id: UUID) -> JobRun | None:
        with self._db_manager.session_scope() as session:
            return session.get(JobRun, run_id)

    def find_run_by_key(self, run_key: str) -> JobRun | None:
        with self._db_manager.session_scope() as session:
            return session.scalar(select(JobRun).where(JobRun.run_key == run_key))

    def save_run(self, run: JobRun) -> None:
        with self._db_manager.session_scope() as session:
            existing = session.scalar(select(JobRun).where(JobRun.run_key == run.run_key))
            if existing is not None:
                existing.job_id = run.job_id
                existing.status = run.status
                existing.attempt_count = run.attempt_count
                existing.started_at = run.started_at
                existing.completed_at = run.completed_at
                existing.duration_ms = run.duration_ms
                existing.last_error = run.last_error
                existing.next_attempt_at = run.next_attempt_at
                existing.created_at = run.created_at
            else:
                session.add(run)
            session.flush()
