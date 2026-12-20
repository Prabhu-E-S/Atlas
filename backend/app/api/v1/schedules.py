"""Explicit schedule management and persisted dashboard notifications."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.core.errors import AtlasAPIError
from app.database.models.scheduling import JobRun, ScheduledJob
from app.scheduler.triggers import next_run
from app.schemas.scheduling import (
    JobRunResponse,
    ScheduledJobCreate,
    ScheduledJobResponse,
    ScheduledJobUpdate,
)

router = APIRouter(prefix="/schedules", tags=["schedules"])


def ready(request):
    db = request.app.state.db_manager
    if not db.check_health().scheduling_schema_ready:
        raise AtlasAPIError(
            code="scheduling_unavailable",
            message="Apply scheduling migrations first.",
            status_code=503,
        )
    return db


def checked(payload, expression, timezone):
    if payload.configuration not in (None, {}):
        raise AtlasAPIError(
            code="invalid_job_configuration",
            message="Custom job configuration is not supported.",
            status_code=422,
        )
    return next_run(expression, timezone)


@router.get("")
def list_schedules(request: Request):
    db = ready(request)
    engine = request.app.state.scheduler
    with db.session_scope() as session:
        jobs = session.scalars(
            select(ScheduledJob).order_by(ScheduledJob.created_at).limit(100)
        ).all()
        runs = session.scalars(select(JobRun).order_by(JobRun.created_at.desc()).limit(50)).all()
        return {
            "jobs": [ScheduledJobResponse.model_validate(j) for j in jobs],
            "runs": [JobRunResponse.model_validate(r) for r in runs],
            "running": engine.timer is not None,
            "error": engine.last_error,
            "notice": (
                "Jobs run only while ATLAS and this computer are awake. "
                "Missed occurrences coalesce into one catch-up run."
            ),
        }


@router.post("", status_code=201)
def create_schedule(payload: ScheduledJobCreate, request: Request):
    db = ready(request)
    due = checked(payload, payload.schedule_expression, payload.timezone)
    with db.session_scope() as session:
        if len(session.scalars(select(ScheduledJob.id)).all()) >= 100:
            raise AtlasAPIError(
                code="schedule_limit", message="Maximum 100 schedules.", status_code=409
            )
        job = ScheduledJob(job_key=str(uuid4()), **payload.model_dump(), next_run_at=due)
        session.add(job)
        session.flush()
        return ScheduledJobResponse.model_validate(job)


@router.patch("/{job_id}")
def edit_schedule(job_id: UUID, payload: ScheduledJobUpdate, request: Request):
    db = ready(request)
    changes = payload.model_dump(exclude_unset=True)
    if any(v is None for k, v in changes.items() if k != "configuration"):
        raise AtlasAPIError(
            code="invalid_schedule", message="Schedule fields cannot be null.", status_code=422
        )
    with db.session_scope() as session:
        job = session.get(ScheduledJob, job_id)
        if job is None:
            raise AtlasAPIError(
                code="job_not_found", message="Schedule not found.", status_code=404
            )
        due = checked(
            payload,
            changes.get("schedule_expression", job.schedule_expression),
            changes.get("timezone", job.timezone),
        )
        for key, value in changes.items():
            setattr(job, key, value)
        job.next_run_at = due if job.enabled else None
        session.flush()
        return ScheduledJobResponse.model_validate(job)


@router.post("/{job_id}/run", status_code=202)
def run_now(job_id: UUID, request: Request):
    db = ready(request)
    with db.session_scope() as session:
        job = session.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            raise AtlasAPIError(
                code="job_unavailable",
                message="Resume the schedule before running it.",
                status_code=409,
            )
        run = JobRun(
            job_id=job.id,
            run_key=f"manual:{uuid4()}",
            status="pending",
            created_at=datetime.now(UTC),
        )
        session.add(run)
        session.flush()
        return JobRunResponse.model_validate(run)
