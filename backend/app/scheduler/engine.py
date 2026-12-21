"""Durable polling scheduler with an atomic database lease and occurrence ledger."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.database.models.scheduling import JobRun, ScheduledJob, SchedulerLease
from app.scheduler.handlers import dispatch
from app.scheduler.triggers import next_run, utc

logger = logging.getLogger("atlas.scheduler")


class SchedulerEngine:
    def __init__(self, state, enabled=True):
        self.state = state
        self.db = state.db_manager
        self.enabled = enabled
        self.owner = str(uuid4())
        self.timer = None
        self.lock = asyncio.Lock()
        self.last_error = None

    def start(self):
        if not self.enabled or self.timer is not None:
            return
        self.timer = AsyncIOScheduler(timezone="UTC")
        self.timer.add_job(
            self.tick,
            "interval",
            seconds=10,
            id="atlas-dispatch",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=30,
            next_run_time=datetime.now(UTC),
        )
        self.timer.start()

    async def stop(self):
        if self.timer is not None:
            self.timer.pause()
            async with self.lock:
                self.timer.shutdown(wait=False)
                self.timer = None
            await asyncio.sleep(0)

    def acquire(self, now):
        # Lease is longer than the hard execution timeout; no second worker can run
        # while a healthy owner is executing. Expiry permits crash recovery.
        with self.db.session_scope() as session:
            claimed = session.execute(
                update(SchedulerLease)
                .where(SchedulerLease.lease_token == "dispatcher", SchedulerLease.expires_at <= now)
                .values(owner=self.owner, acquired_at=now, expires_at=now + timedelta(seconds=600))
            )
            if claimed.rowcount:
                return True
        try:
            with self.db.session_scope() as session:
                session.add(
                    SchedulerLease(
                        lease_token="dispatcher",
                        owner=self.owner,
                        acquired_at=now,
                        expires_at=now + timedelta(seconds=600),
                    )
                )
            return True
        except IntegrityError:
            return False

    async def tick(self):
        if self.lock.locked():
            return
        async with self.lock:
            now = datetime.now(UTC)
            acquired = False
            try:
                if not self.db.check_health().scheduling_schema_ready:
                    self.last_error = "scheduling_schema_unavailable"
                    return
                acquired = self.acquire(now)
                if not acquired:
                    return
                await self._dispatch_one(now)
                self.last_error = None
            except Exception:
                self.last_error = "scheduler_unavailable"
                logger.warning("Scheduler tick failed; inspect database readiness.")
            finally:
                if acquired:
                    try:
                        with self.db.session_scope() as session:
                            session.execute(
                                update(SchedulerLease)
                                .where(
                                    SchedulerLease.lease_token == "dispatcher",
                                    SchedulerLease.owner == self.owner,
                                )
                                .values(expires_at=datetime.now(UTC), released_at=datetime.now(UTC))
                            )
                    except Exception:
                        logger.warning("Scheduler lease release failed; expiry will recover it.")

    async def _dispatch_one(self, now):
        with self.db.session_scope() as session:
            # A previous owner cannot still be healthy after the lease expires.
            session.execute(
                update(JobRun)
                .where(JobRun.status == "running")
                .values(status="error", last_error="interrupted_run", completed_at=now)
            )
            jobs = session.scalars(select(ScheduledJob).where(ScheduledJob.enabled.is_(True))).all()
            for job in jobs:
                if job.next_run_at is not None and utc(job.next_run_at) <= now:
                    key = f"{job.id}:{utc(job.next_run_at).isoformat()}"
                    if not session.scalar(
                        select(JobRun.id).where(
                            JobRun.job_id == job.id, JobRun.status.in_(["pending", "running"])
                        )
                    ):
                        session.add(JobRun(job_id=job.id, run_key=key, status="pending"))
                    job.next_run_at = next_run(job.schedule_expression, job.timezone, now)
            session.flush()
            cooling_types = (
                select(ScheduledJob.job_type)
                .join(JobRun)
                .where(JobRun.status == "pending", JobRun.next_attempt_at > now)
            )
            run = session.scalar(
                select(JobRun)
                .join(ScheduledJob)
                .where(
                    ScheduledJob.job_type.notin_(cooling_types),
                    JobRun.status == "pending",
                    (JobRun.next_attempt_at.is_(None)) | (JobRun.next_attempt_at <= now),
                )
                .order_by(JobRun.created_at)
                .limit(1)
            )
            if run is None:
                return
            job = session.get(ScheduledJob, run.job_id)
            if not job.enabled:
                run.status = "skipped"
                run.completed_at = now
                return
            cooling = session.scalar(
                select(JobRun.id)
                .join(ScheduledJob)
                .where(
                    ScheduledJob.job_type == job.job_type,
                    JobRun.status == "pending",
                    JobRun.next_attempt_at > now,
                )
            )
            if cooling:
                return
            run.status = "running"
            run.started_at = now
            run.attempt_count += 1
            job.last_run_at = now
            run_id = run.id
        result, error, retryable = None, None, False
        try:
            result = await asyncio.wait_for(dispatch(self.state, job), timeout=240)
        except asyncio.CancelledError:
            error = "interrupted_run"
            raise
        except Exception as exc:
            # Never persist raw exception messages or provider responses.
            code = getattr(exc, "code", "job_failed")
            error = (
                "provider_rate_limited"
                if getattr(exc, "status_code", 0) == 429
                else "sync_failed"
                if code == "sync_failed"
                else "job_failed"
            )
            retryable = getattr(exc, "status_code", 0) in {429, 502, 503, 504} or isinstance(
                exc, TimeoutError
            )
        finally:
            with self.db.session_scope() as session:
                row = session.get(JobRun, run_id)
                row.result = result
                row.last_error = error
                row.completed_at = datetime.now(UTC)
                row.duration_ms = int((row.completed_at - now).total_seconds() * 1000)
                row.status = "error" if error else "success"
                row.next_attempt_at = None
                if error and retryable and row.attempt_count < 3:
                    row.status = "pending"
                    # Conservative quota cooldown; never spin or blindly repeat mutations.
                    delay = (
                        3600
                        if error == "provider_rate_limited"
                        else 60 * 2 ** (row.attempt_count - 1)
                    )
                    row.next_attempt_at = row.completed_at + timedelta(seconds=delay)
