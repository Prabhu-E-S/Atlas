"""Chat inference, persistence orchestration, and capability endpoints."""

from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import (
    get_conversation_service,
    get_model_service,
    get_retrieval_service,
)
from app.core.errors import DatabaseUnavailableError, resolve_request_id
from app.documents.document_service import build_rag_system_prompt
from app.documents.retrieval_service import RetrievalService
from app.schemas.chat import ChatRequest, ChatResponse, ProviderCapabilityRecord
from app.schemas.documents import DocumentCitation
from app.services.conversation_service import ConversationService
from app.services.model_service import ModelService, StreamOutcome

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
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
    retrieval_service: RetrievalService = Depends(get_retrieval_service),  # noqa: B008
) -> ChatResponse | StreamingResponse:
    """Persist user turn, stream or complete model output, and persist assistant turn."""
    request_id = resolve_request_id(request)
    model_service.validate_input(payload)
    model_service.ensure_slot_available()

    db_health = conversation_service.health()
    use_persistence = db_health.status == "reachable" and db_health.schema_ready

    if db_health.status == "unavailable" or (
        db_health.status == "reachable" and not db_health.schema_ready
    ):
        raise DatabaseUnavailableError(db_health.detail)

    if not use_persistence and payload.conversation_id is not None:
        raise DatabaseUnavailableError(db_health.detail)

    effective_payload = payload
    persisted_conv_id: str | None = None
    citations: list[DocumentCitation] = []
    system_prompt_override: str | None = None

    if payload.use_documents:
        search_res = await retrieval_service.search(
            query=payload.content,
            limit=4,
            project_id=payload.document_project_id,
            document_ids=payload.document_ids,
        )
        citations = search_res.matches
        system_prompt_override = build_rag_system_prompt(citations)

    serialized_citations = [c.model_dump(mode="json") for c in citations]

    if use_persistence:
        persisted_conv_id, db_history = conversation_service.prepare_chat_turn(
            conversation_id=payload.conversation_id,
            user_content=payload.content,
        )
        effective_payload = payload.model_copy(
            update={"conversation_id": persisted_conv_id, "history": db_history}
        )

    if not effective_payload.stream:
        try:
            response = await model_service.generate(
                request_id=request_id,
                payload=effective_payload,
                system_prompt_override=system_prompt_override,
            )
        except Exception as exc:
            if use_persistence and persisted_conv_id is not None:
                conversation_service.record_assistant_turn(
                    conversation_id=persisted_conv_id,
                    content="",
                    status="error",
                    metadata={"error_code": getattr(exc, "code", "model_error")},
                )
            raise

        if citations:
            response = response.model_copy(update={"citations": citations})

        if use_persistence and persisted_conv_id is not None:
            meta: dict[str, Any] = {
                "model": response.model,
                "finish_reason": response.finish_reason,
                "completion_tokens": response.completion_tokens,
                "duration_ms": response.duration_ms,
            }
            if serialized_citations:
                meta["citations"] = serialized_citations
            conversation_service.record_assistant_turn(
                conversation_id=persisted_conv_id,
                content=response.content,
                status="completed",
                metadata=meta,
            )
        return response

    conversation_id, messages, max_tokens, slot = model_service.prepare_stream(
        request_id=request_id,
        payload=effective_payload,
        system_prompt_override=system_prompt_override,
    )
    outcome = StreamOutcome(chunks=[])

    async def tracked_sse_stream() -> AsyncIterator[str]:
        extra_end: dict[str, object] | None = (
            {"citations": serialized_citations} if serialized_citations else None
        )
        event_stream = model_service.stream_events(
            request_id=request_id,
            conversation_id=conversation_id,
            messages=messages,
            max_tokens=max_tokens,
            temperature=effective_payload.options.temperature,
            slot=slot,
            is_disconnected=request.is_disconnected,
            outcome=outcome,
            extra_end_fields=extra_end,
        )
        try:
            async for sse_frame in event_stream:
                yield sse_frame
        finally:
            if hasattr(event_stream, "aclose"):
                try:
                    await event_stream.aclose()
                except Exception:
                    pass

            if use_persistence and persisted_conv_id is not None:
                if outcome.completed:
                    meta_end: dict[str, Any] = {
                        "model": model_service.model_name,
                        "finish_reason": outcome.finish_reason,
                        "completion_tokens": outcome.completion_tokens,
                        "duration_ms": outcome.duration_ms,
                    }
                    if serialized_citations:
                        meta_end["citations"] = serialized_citations
                    conversation_service.record_assistant_turn(
                        conversation_id=persisted_conv_id,
                        content=outcome.text,
                        status="completed",
                        metadata=meta_end,
                    )
                elif outcome.text.strip():
                    partial_status = "error" if outcome.errored else "incomplete"
                    conversation_service.record_assistant_turn(
                        conversation_id=persisted_conv_id,
                        content=outcome.text,
                        status=partial_status,
                        metadata={
                            "partial": True,
                            "error_code": outcome.error_code,
                        },
                    )

    try:
        return StreamingResponse(
            tracked_sse_stream(),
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
