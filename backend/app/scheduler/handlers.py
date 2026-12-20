"""Fixed service handlers; schedules cannot provide code or authorize actions."""

from app.core.errors import AtlasAPIError
from app.services.briefing_service import DailyBriefingService
from app.services.deadline_service import DeadlineService


async def dispatch(state, job):
    kind = job.job_type
    if kind in {"daily_briefing", "weekly_review"}:
        svc = DailyBriefingService(state.db_manager)
        return svc.generate(
            kind="daily" if kind == "daily_briefing" else "weekly", timezone=job.timezone
        ).model_dump(mode="json")
    if kind == "deadline_scan":
        return DeadlineService(state.db_manager).scan(timezone=job.timezone).model_dump(mode="json")
    if kind == "integration_health_check":
        return {
            "github": state.github_sync_service.get_status().status,
            "google": state.google_oauth_service.get_status().status,
        }
    if kind == "github_sync":
        runs = await state.github_sync_service.sync_selected()
    elif kind == "gmail_sync":
        run, _, _ = await state.gmail_sync_service.sync()
        runs = [run]
    elif kind == "calendar_sync":
        run, _ = await state.google_calendar_sync_service.sync()
        runs = [run]
    else:
        raise AtlasAPIError(code="unknown_job", message="Unknown scheduled job.", status_code=422)
    if any(r.status != "completed" for r in runs):
        limited = any(r.status == "rate_limited" for r in runs)
        raise AtlasAPIError(
            code="provider_rate_limited" if limited else "sync_failed",
            message="Sync failed; inspect integration status.",
            status_code=429 if limited else 503,
        )
    return {"sync_runs": [str(r.id) for r in runs], "status": "completed"}
