"""Versioned /api/v1 router assembling endpoint modules."""

from fastapi import APIRouter

from app.api.v1 import (
    action_plans,
    agent_runs,
    approvals,
    chat,
    context,
    conversations,
    documents,
    github,
    google,
    projects,
    schedules,
    search,
    system,
    tasks,
)

api_v1_router = APIRouter()
api_v1_router.include_router(system.router)
api_v1_router.include_router(search.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(conversations.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(context.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(approvals.router)
api_v1_router.include_router(agent_runs.router)
api_v1_router.include_router(github.router)
api_v1_router.include_router(google.router)
api_v1_router.include_router(action_plans.router)


api_v1_router.include_router(schedules.router)
