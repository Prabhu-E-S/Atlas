"""Chat inference and provider capability endpoints for Phase 03."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_model_service
from app.core.errors import resolve_request_id
from app.schemas.chat import ChatRequest, ChatResponse, ProviderCapabilityRecord
from app.services.model_service import ModelService

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/capabilities", response_model=ProviderCapabilityRecord)
async def get_chat_capabilities(
    model_service: ModelService = Depends(get_model_service),  # noqa: B008
) -> ProviderCapabilityRecord:
    """Return verified capabilities and live health for the active local model."""
    return await model_service.get_capability_record()


@router.post("", response_model=ChatResponse)
async def post_chat(
    payload: ChatRequest,
    request: Request,
    model_service: ModelService = Depends(get_model_service),  # noqa: B008
) -> ChatResponse | StreamingResponse:
    """Send a message to the local model and return SSE stream or JSON completion."""
    request_id = resolve_request_id(request)

    if not payload.stream:
        return await model_service.generate(request_id=request_id, payload=payload)

    conversation_id, messages, max_tokens, slot = model_service.prepare_stream(
        request_id=request_id,
        payload=payload,
    )

    try:
        event_stream = model_service.stream_events(
            request_id=request_id,
            conversation_id=conversation_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=payload.options.temperature,
            slot=slot,
            is_disconnected=request.is_disconnected,
        )
        return StreamingResponse(
            event_stream,
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "X-Request-ID": request_id,
            },
        )
    except Exception:
        slot.release()
        raise
