"""Phase 13 integration tests use isolated SQLite databases, never personal data."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings
from app.core.errors import AtlasAPIError
from app.database.engine import DatabaseManager
from app.database.models.knowledge import CalendarEvent, SourceRecord, Task
from app.database.models.scheduling import JobRun, ScheduledJob
from app.main import create_app
from app.scheduler.engine import SchedulerEngine
from app.scheduler.triggers import next_run, utc
from app.services.briefing_service import DailyBriefingService
from app.services.deadline_service import DeadlineService
from tests.test_action_execution import _run_alembic_downgrade, _run_alembic_upgrade


@pytest.fixture
def db(tmp_path):
    url = f"sqlite+pysqlite:///{(tmp_path / 'scheduler.db').as_posix()}"
    _run_alembic_upgrade(url)
    manager = DatabaseManager(database_url=url, allow_sqlite=True)
    yield manager
    manager.dispose()


def add_job(db, kind="daily_briefing", due=None):
    with db.session_scope() as s:
        job = ScheduledJob(
            job_key=str(datetime.now(UTC)),
            job_type=kind,
            schedule_expression="0 9 * * *",
            timezone="Asia/Kolkata",
            enabled=True,
            next_run_at=due or datetime.now(UTC) - timedelta(days=3),
        )
        s.add(job)
        s.flush()
        return job.id


def test_migration_lifecycle_and_lease(db):
    assert db.check_health().scheduling_schema_ready
    a = SchedulerEngine(SimpleNamespace(db_manager=db))
    b = SchedulerEngine(SimpleNamespace(db_manager=db))
    now = datetime.now(UTC)
    assert a.acquire(now)
    assert not b.acquire(now)
    assert b.acquire(now + timedelta(seconds=601))

    async def lifecycle():
        a.start()
        a.start()
        assert len(a.timer.get_jobs()) == 1
        await a.stop()
        assert a.timer is None

    asyncio.run(lifecycle())
    url = f"sqlite+pysqlite:///{db.engine.url.database}"
    _run_alembic_downgrade(url, "0009_action_plans")
    assert not db.check_health().scheduling_schema_ready
    _run_alembic_upgrade(url)
    assert db.check_health().scheduling_schema_ready


def test_misfire_dedup_persistence_and_crash_recovery(db):
    job_id = add_job(db)
    engine = SchedulerEngine(SimpleNamespace(db_manager=db))
    asyncio.run(engine.tick())
    asyncio.run(engine.tick())
    with db.session_scope() as s:
        runs = s.scalars(select(JobRun)).all()
        assert len(runs) == 1 and runs[0].status == "success"
        assert runs[0].result["kind"] == "daily"
        assert utc(s.get(ScheduledJob, job_id).next_run_at) > datetime.now(UTC)
        runs[0].status = "running"
    asyncio.run(SchedulerEngine(SimpleNamespace(db_manager=db)).tick())
    with db.session_scope() as s:
        assert s.scalar(select(JobRun)).last_error == "interrupted_run"


def test_rate_limit_bounded_retry_no_busy_loop(db, monkeypatch):
    add_job(db, "gmail_sync")
    calls = []

    async def fail(state, job):
        calls.append(1)
        raise AtlasAPIError(code="private", message="SECRET CONTENT", status_code=429)

    monkeypatch.setattr("app.scheduler.engine.dispatch", fail)
    engine = SchedulerEngine(SimpleNamespace(db_manager=db))
    asyncio.run(engine.tick())
    asyncio.run(engine.tick())
    assert len(calls) == 1
    for _attempt in range(2):
        with db.session_scope() as s:
            r = s.scalar(select(JobRun))
            assert "SECRET" not in (r.last_error or "")
            r.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
        asyncio.run(engine.tick())
    with db.session_scope() as s:
        r = s.scalar(select(JobRun))
        assert r.status == "error" and r.attempt_count == 3


def test_briefings_provenance_windows_and_deadline_filters(db):
    now = datetime(2026, 12, 20, 20, tzinfo=UTC)
    with db.session_scope() as s:
        source = SourceRecord(
            source_type="gmail",
            external_id="fixture",
            title="Evidence",
            observed_at=now - timedelta(days=3),
        )
        s.add(source)
        s.flush()
        s.add(Task(title="Done", status="done", due_at=now - timedelta(days=1)))
        s.add(
            Task(
                title="Due",
                status="todo",
                due_at=now + timedelta(hours=1),
                source_record_id=source.id,
            )
        )
        s.add(
            CalendarEvent(
                title="All day", all_day=True, start_at=now, end_at=now + timedelta(days=1)
            )
        )
        s.add(
            CalendarEvent(
                title="Cancelled", status="cancelled", start_at=now, end_at=now + timedelta(hours=1)
            )
        )
    svc = DailyBriefingService(db)
    daily = svc.generate(kind="daily", now=now)
    weekly = svc.generate(kind="weekly", now=now)
    assert not daily.sections[-1].items
    assert weekly.sections[-1].items[0].title == "Evidence"
    assert all(i.source_refs for sec in weekly.sections for i in sec.items)
    entries = DeadlineService(db).scan(now=now).entries
    assert {e.title for e in entries} == {"Due", "All day"}
    assert len(next(e for e in entries if e.title == "Due").source_refs) == 2


def test_timezone_cron_validation():
    after = datetime(2026, 12, 20, tzinfo=UTC)
    assert next_run("0 9 * * *", "Asia/Kolkata", after).hour == 3
    before_dst = datetime(2026, 3, 7, 15, tzinfo=UTC)
    after_dst = next_run("0 9 * * *", "America/New_York", before_dst)
    assert after_dst.hour == 13
    for cron, zone in [("*/0 * * * *", "UTC"), ("0 9 * * *", "not/a_zone")]:
        with pytest.raises(AtlasAPIError):
            next_run(cron, zone)


def test_api_controls_validation_and_pause(db, tmp_path):
    app = create_app(
        Settings(
            app_env="test",
            data_dir=tmp_path,
            database_url=f"sqlite+pysqlite:///{db.engine.url.database}",
        ),
        db_manager=db,
    )
    client = TestClient(app)
    assert client.get("/api/v1/schedules").json()["jobs"] == []
    payload = {"job_type": "daily_briefing", "schedule_expression": "0 9 * * *"}
    assert (
        client.post(
            "/api/v1/schedules", json={**payload, "configuration": {"shell": "bad"}}
        ).status_code
        == 422
    )
    assert (
        client.post("/api/v1/schedules", json={**payload, "job_type": "send_email"}).status_code
        == 422
    )
    job = client.post("/api/v1/schedules", json=payload).json()
    path = f"/api/v1/schedules/{job['id']}"
    assert client.post(path + "/run").status_code == 202
    assert client.patch(path, json={"enabled": False}).status_code == 200
    asyncio.run(app.state.scheduler.tick())
    assert client.get("/api/v1/schedules").json()["runs"][0]["status"] == "skipped"
    assert client.post(path + "/run").status_code == 409
    assert client.patch(path, json={"enabled": True, "timezone": "Asia/Kolkata"}).status_code == 200
    assert client.patch(path, json={"schedule_expression": "nonsense"}).status_code == 422
    assert client.post(path + "/run").status_code == 202
    asyncio.run(app.state.scheduler.tick())
    assert client.get("/api/v1/schedules").json()["runs"][0]["status"] == "success"


def test_fixed_handlers_and_provider_failure_classification(db):
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from app.scheduler.handlers import dispatch

    run = SimpleNamespace(id=uuid4(), status="completed")
    state = SimpleNamespace(
        db_manager=db,
        github_sync_service=SimpleNamespace(sync_selected=AsyncMock(return_value=[run])),
        gmail_sync_service=SimpleNamespace(sync=AsyncMock(return_value=(run, 0, []))),
        google_calendar_sync_service=SimpleNamespace(sync=AsyncMock(return_value=(run, []))),
    )
    for kind in ["github_sync", "gmail_sync", "calendar_sync"]:
        result = asyncio.run(dispatch(state, SimpleNamespace(job_type=kind)))
        assert result["sync_runs"] == [str(run.id)]
    run.status = "rate_limited"
    with pytest.raises(AtlasAPIError) as error:
        asyncio.run(dispatch(state, SimpleNamespace(job_type="gmail_sync")))
    assert error.value.status_code == 429
    with pytest.raises(AtlasAPIError):
        asyncio.run(dispatch(state, SimpleNamespace(job_type="send_email")))


def test_concurrent_dispatch_and_calendar_conflict(db, monkeypatch):
    add_job(db)
    calls = []

    async def slow(state, job):
        calls.append(job.id)
        await asyncio.sleep(0.05)
        return {"ok": True}

    monkeypatch.setattr("app.scheduler.engine.dispatch", slow)
    state = SimpleNamespace(db_manager=db)

    async def concurrently():
        await asyncio.gather(SchedulerEngine(state).tick(), SchedulerEngine(state).tick())

    asyncio.run(concurrently())
    assert len(calls) == 1
    now = datetime.now(UTC)
    with db.session_scope() as s:
        for title in ["One", "Two"]:
            s.add(
                CalendarEvent(
                    title=title, start_at=now + timedelta(hours=1), end_at=now + timedelta(hours=2)
                )
            )
    result = DeadlineService(db).scan(now=now)
    conflicts = [e for e in result.entries if e.status == "conflict"]
    assert len(conflicts) == 1 and len(conflicts[0].source_refs) == 2
