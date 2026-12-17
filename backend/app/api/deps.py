"""FastAPI dependency providers."""

from fastapi import Request

from app.services.model_service import ModelService


def get_model_service(request: Request) -> ModelService:
    """Return the application-scoped ModelService instance."""
    return request.app.state.model_service  # type: ignore[no-any-return]
