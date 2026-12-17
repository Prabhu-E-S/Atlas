"""Versioned /api/v1 router assembling endpoint modules."""

from fastapi import APIRouter

from app.api.v1 import chat, system

api_v1_router = APIRouter()
api_v1_router.include_router(system.router)
api_v1_router.include_router(chat.router)

