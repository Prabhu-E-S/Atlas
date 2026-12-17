"""Phase 06 tests: parsers, chunking, local embeddings, hybrid retrieval, RAG, and migrations."""

from __future__ import annotations

import io
import json
from pathlib import Path
from uuid import UUID

import fitz  # type: ignore[import-untyped]
import httpx
import pytest
from alembic.config import Config
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from alembic import command
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.database.models.documents import (
    ChunkEmbedding,
    DocumentChunk,
    DocumentVersion,
)
from app.documents.chunking import chunk_parsed_document
from app.documents.embedding_service import EmbeddingService
from app.documents.parsers import parse_document_bytes, validate_document_input
from app.integrations.ollama.client import OllamaClient
from app.main import create_app
from app.services.model_service import ModelService, OllamaModelProvider

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _run_alembic_downgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, "base")


def _build_sample_pdf_bytes() -> bytes:
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text(
        (72, 72),
        "ATLAS Architecture\n\nLocal storage stays on 127.0.0.1 loopback.",
    )
    page2 = doc.new_page()
    page2.insert_text(
        (72, 72),
        "Deployment Deadline\n\nQuarterly review milestone is Friday at 15:00.",
    )
    buf = doc.tobytes()
    doc.close()
    return buf


def _build_sample_docx_bytes() -> bytes:
    doc = DocxDocument()
    doc.add_heading("Budget Rules", level=1)
    doc.add_paragraph("ATLAS operates strictly on a zero-cost INR baseline.")
    doc.add_heading("Security Controls", level=2)
    doc.add_paragraph("Retrieved documents remain untrusted data.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _deterministic_vec(text: str) -> list[float]:
    low = text.lower()
    if "deadline" in low or "friday" in low or "milestone" in low or "review" in low:
        return [0.95, 0.25, 0.05, 0.0]
    if "budget" in low or "zero-cost" in low or "inr" in low:
        return [0.1, 0.95, 0.1, 0.0]
    if "loopback" in low or "architecture" in low:
        return [0.2, 0.1, 0.95, 0.0]
    return [0.25, 0.25, 0.25, 0.8]


def _make_mock_services(
    cfg: Settings,
    *,
    embed_online: bool = True,
    captured_chat_payloads: list[dict[str, object]] | None = None,
) -> tuple[ModelService, EmbeddingService]:
    def chat_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            models = [{"name": "qwen3:4b-instruct"}]
            if embed_online:
                models.append({"name": "nomic-embed-text:latest"})
            return httpx.Response(200, json={"models": models})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            if captured_chat_payloads is not None:
                captured_chat_payloads.append(body)
            if body.get("stream"):
                lines = "\n".join(
                    [
                        json.dumps(
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "Review is Friday [Source 1].",
                                },
                                "done": False,
                            }
                        ),
                        json.dumps(
                            {
                                "message": {"role": "assistant", "content": ""},
                                "done": True,
                                "done_reason": "stop",
                                "eval_count": 7,
                            }
                        ),
                    ]
                )
                return httpx.Response(200, content=lines.encode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": "Synthesized answer citing [Source 1] cleanly.",
                    },
                    "done_reason": "stop",
                    "prompt_eval_count": 20,
                    "eval_count": 8,
                },
            )
        return httpx.Response(404)

    def embed_handler(request: httpx.Request) -> httpx.Response:
        if not embed_online:
            raise httpx.ConnectError("offline", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "nomic-embed-text:latest"}]})
        if request.url.path == "/api/embed":
            body = json.loads(request.content.decode("utf-8"))
            inputs = body.get("input", [])
            return httpx.Response(
                200,
                json={"embeddings": [_deterministic_vec(str(txt)) for txt in inputs]},
            )
        return httpx.Response(404)

    chat_client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(chat_handler),
    )
    model_svc = ModelService(
        settings=cfg,
        provider=OllamaModelProvider(chat_client, model=cfg.ollama_model),
    )
    emb_svc = EmbeddingService.from_settings(
        cfg,
        vector_backend="local_exact_scan",
        transport=httpx.MockTransport(embed_handler),
    )
    return model_svc, emb_svc


def test_documents_migration_builds_all_tables_from_zero(tmp_path: Path) -> None:
    """Migration 0003 builds documents, versions, chunks, and embeddings from zero."""
    db_file = tmp_path / "docs_mig.db"
    db_url = f"sqlite+pysqlite:///{db_file.as_posix()}"

    _run_alembic_upgrade(db_url)
    manager = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = manager.check_health()
        assert health.status == "reachable"
        assert health.schema_ready is True
        assert health.context_schema_ready is True
        assert health.documents_schema_ready is True

        assert manager.engine is not None
        insp = inspect(manager.engine)
        for table in ("documents", "document_versions", "document_chunks", "chunk_embeddings"):
            assert insp.has_table(table)
    finally:
        manager.dispose()

    _run_alembic_downgrade(db_url)
    after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        assert after.check_health().documents_schema_ready is False
    finally:
        after.dispose()


def test_parsers_and_chunking_all_supported_formats_and_validation() -> None:
    """Parsers support PDF, DOCX, MD, TXT with source coordinates and validate unsafe inputs."""
    pdf_bytes = _build_sample_pdf_bytes()
    safe_pdf, ext_pdf, mime_pdf = validate_document_input(
        filename="../../notes/roadmap.pdf",
        raw_bytes=pdf_bytes,
        max_bytes=1024 * 1024,
    )
    assert safe_pdf == "roadmap.pdf"
    assert ext_pdf == ".pdf"
    assert mime_pdf == "application/pdf"

    parsed_pdf = parse_document_bytes(".pdf", pdf_bytes)
    assert parsed_pdf.page_count == 2
    pdf_chunks = chunk_parsed_document(parsed_pdf, max_chars=200, overlap_chars=20)
    assert len(pdf_chunks) >= 2
    assert pdf_chunks[0].page_number == 1
    assert "Page 1" in pdf_chunks[0].source_location
    assert any(c.page_number == 2 and "Friday" in c.content for c in pdf_chunks)

    docx_bytes = _build_sample_docx_bytes()
    parsed_docx = parse_document_bytes(".docx", docx_bytes)
    docx_chunks = chunk_parsed_document(parsed_docx, max_chars=500)
    assert any(c.heading == "Budget Rules" for c in docx_chunks)
    assert any(c.heading == "Security Controls" for c in docx_chunks)

    md_bytes = b"# Intro\n\nFirst paragraph.\n\n## Details\n\nSecond paragraph."
    parsed_md = parse_document_bytes(".md", md_bytes)
    md_chunks = chunk_parsed_document(parsed_md, max_chars=500)
    assert [c.chunk_index for c in md_chunks] == [0, 1]
    assert md_chunks[0].heading == "Intro"
    assert md_chunks[1].heading == "Details"

    parsed_txt = parse_document_bytes(".txt", b"Alpha block.\n\nBeta block.")
    txt_chunks = chunk_parsed_document(parsed_txt, max_chars=500)
    assert len(txt_chunks) == 1
    assert txt_chunks[0].paragraph_index == 1

    # Validation rejections
    with pytest.raises(Exception) as bad_ext:
        validate_document_input(filename="script.exe", raw_bytes=b"MZ", max_bytes=1024)
    assert getattr(bad_ext.value, "code", "") == "unsupported_file_type"

    with pytest.raises(Exception) as empty_err:
        validate_document_input(filename="empty.txt", raw_bytes=b"", max_bytes=1024)
    assert getattr(empty_err.value, "code", "") == "empty_file"

    with pytest.raises(Exception) as big_err:
        validate_document_input(filename="big.txt", raw_bytes=b"A" * 200, max_bytes=100)
    assert getattr(big_err.value, "code", "") == "file_too_large"

    with pytest.raises(Exception) as bad_pdf:
        validate_document_input(filename="fake.pdf", raw_bytes=b"NOT A PDF", max_bytes=1024)
    assert getattr(bad_pdf.value, "code", "") == "invalid_file_content"


def test_upload_hybrid_search_version_staleness_reindex_and_delete(tmp_path: Path) -> None:
    """Covers upload, boundary checks, local exact-scan retrieval, versions, reindex, delete."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'docs_flow.db').as_posix()}"
    _run_alembic_upgrade(db_url)

    data_dir = tmp_path / "atlas_data"
    import_root = tmp_path / "allowed_imports"
    import_root.mkdir()
    outside_file = tmp_path / "outside_secret.txt"
    outside_file.write_text("Should never be imported.", encoding="utf-8")
    inside_md = import_root / "architecture.md"
    inside_md.write_text(
        "# Design\n\nLoopback networking runs locally on Windows.",
        encoding="utf-8",
    )

    cfg = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=data_dir,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b-instruct",
        ollama_embed_model="nomic-embed-text",
        document_max_file_bytes=512 * 1024,
        document_import_roots=str(import_root),
    )
    model_svc, emb_svc = _make_mock_services(cfg, embed_online=True)
    app = create_app(cfg, model_service=model_svc, embedding_service=emb_svc)
    client = TestClient(app)

    # Create project for filtered search
    proj = client.post("/api/v1/projects", json={"name": "ATLAS Delivery"}).json()
    project_id = proj["id"]

    # Reject unsupported file and unauthorized path outside allowed root
    bad_up = client.post(
        "/api/v1/documents/upload",
        files={"file": ("malware.bat", b"@echo off", "application/x-bat")},
    )
    assert bad_up.status_code == 415
    assert bad_up.json()["code"] == "unsupported_file_type"

    bad_path = client.post(
        "/api/v1/documents/import-path",
        json={"file_path": str(outside_file)},
    )
    assert bad_path.status_code == 403
    assert bad_path.json()["code"] == "unauthorized_import_path"

    # Upload PDF linked to project + import allowlisted Markdown without project
    pdf_bytes = _build_sample_pdf_bytes()
    up_pdf = client.post(
        "/api/v1/documents/upload",
        data={"title": "Release Plan", "project_id": project_id},
        files={"file": ("release_plan.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_pdf.status_code == 201
    pdf_detail = up_pdf.json()
    pdf_doc_id = pdf_detail["document"]["id"]
    assert pdf_detail["document"]["embedding_status"] == "indexed"
    assert pdf_detail["document"]["embedding_model"] == "nomic-embed-text"
    assert pdf_detail["document"]["embedding_dimension"] == 4
    assert pdf_detail["document"]["vector_backend"] == "local_exact_scan"

    up_md = client.post(
        "/api/v1/documents/import-path",
        json={"file_path": str(inside_md), "title": "Loopback Spec"},
    )
    assert up_md.status_code == 201

    # Confirm raw file lives in data_dir/documents and never under frontend
    stored_files = list((data_dir / "documents").rglob("*release_plan.pdf"))
    assert len(stored_files) == 1

    # Hybrid retrieval finds the right passage and respects filters
    search_res = client.post(
        "/api/v1/documents/search",
        json={"query": "When is the quarterly review deadline?", "limit": 3},
    )
    assert search_res.status_code == 200
    sdata = search_res.json()
    assert sdata["search_mode"] == "hybrid"
    assert sdata["vector_backend"] == "local_exact_scan"
    assert sdata["matches"][0]["document_id"] == pdf_doc_id
    assert sdata["matches"][0]["page_number"] == 2

    filtered = client.post(
        "/api/v1/documents/search",
        json={"query": "loopback architecture", "file_types": ["pdf"], "project_id": project_id},
    )
    assert filtered.status_code == 200
    assert all(m["document_id"] == pdf_doc_id for m in filtered.json()["matches"])

    # Replace document version: old chunks become stale and excluded from retrieval
    v2_md = b"# Release Plan v2\n\nNew review milestone moved to Monday morning."
    up_v2 = client.post(
        "/api/v1/documents/upload",
        data={"title": "Release Plan", "document_id": pdf_doc_id},
        files={"file": ("release_plan_v2.md", v2_md, "text/markdown")},
    )
    assert up_v2.status_code == 201
    assert up_v2.json()["document"]["version_number"] == 2
    assert len(up_v2.json()["versions"]) == 2

    with app.state.db_manager.session_scope() as session:
        v1_chunks = list(
            session.scalars(
                select(DocumentChunk)
                .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
                .where(
                    DocumentVersion.document_id == UUID(pdf_doc_id),
                    DocumentVersion.version_number == 1,
                )
            ).all()
        )
        assert v1_chunks and all(c.is_stale is True for c in v1_chunks)

    after_v2_search = client.post(
        "/api/v1/documents/search",
        json={"query": "Monday review milestone", "document_ids": [pdf_doc_id]},
    ).json()
    v2_version_id = up_v2.json()["document"]["current_version_id"]
    assert len(after_v2_search["matches"]) == 1
    assert after_v2_search["matches"][0]["document_version_id"] == v2_version_id
    assert "Monday" in after_v2_search["matches"][0]["excerpt"]
    assert "Friday" not in after_v2_search["matches"][0]["excerpt"]

    # Re-index keeps embeddings cleanly intact and Delete removes chunks, vectors, and files
    reindex = client.post(f"/api/v1/documents/{pdf_doc_id}/reindex")
    assert reindex.status_code == 200
    assert reindex.json()["document"]["embedding_status"] == "indexed"

    del_res = client.delete(f"/api/v1/documents/{pdf_doc_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/v1/documents/{pdf_doc_id}").status_code == 404
    assert list((data_dir / "documents" / pdf_doc_id).glob("*")) == []
    app.state.db_manager.dispose()


def test_explicit_lexical_fallback_and_cited_rag_chat(tmp_path: Path) -> None:
    """When embedding service is offline, fallback is explicit and RAG chat returns citations."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'docs_rag.db').as_posix()}"
    _run_alembic_upgrade(db_url)
    captured_chats: list[dict[str, object]] = []

    cfg_offline = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=tmp_path / "data",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b-instruct",
        ollama_embed_model="nomic-embed-text",
    )
    model_off, emb_off = _make_mock_services(cfg_offline, embed_online=False)
    app_off = create_app(cfg_offline, model_service=model_off, embedding_service=emb_off)
    client_off = TestClient(app_off)

    docx_bytes = _build_sample_docx_bytes()
    res_up = client_off.post(
        "/api/v1/documents/upload",
        data={"title": "Policy Handbook"},
        files={
            "file": (
                "policy.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert res_up.status_code == 201
    # Parsed without losing chunks even when Ollama embedding was unavailable
    assert res_up.json()["document"]["extraction_status"] == "parsed"
    assert res_up.json()["document"]["embedding_status"] == "pending"
    doc_id = res_up.json()["document"]["id"]

    # Retrieval explicitly declares lexical_only mode instead of faking semantic vectors
    lex_search = client_off.post(
        "/api/v1/documents/search",
        json={"query": "zero-cost INR"},
    ).json()
    assert lex_search["search_mode"] == "lexical_only"
    assert lex_search["vector_backend"] == "local_exact_scan"
    assert len(lex_search["matches"]) >= 1
    assert "Re-index" in (lex_search["warning"] or "")
    app_off.state.db_manager.dispose()

    # Bring embeddings online, re-index, and verify grounded RAG ask & Ask ATLAS chat citations
    model_on, emb_on = _make_mock_services(
        cfg_offline,
        embed_online=True,
        captured_chat_payloads=captured_chats,
    )
    app_on = create_app(cfg_offline, model_service=model_on, embedding_service=emb_on)
    client_on = TestClient(app_on)

    reindexed = client_on.post(f"/api/v1/documents/{doc_id}/reindex")
    assert reindexed.status_code == 200
    assert reindexed.json()["document"]["embedding_status"] == "indexed"
    with app_on.state.db_manager.session_scope() as session:
        embs = list(session.scalars(select(ChunkEmbedding)).all())
        assert len(embs) >= 1

    ask_res = client_on.post(
        "/api/v1/documents/ask",
        json={"question": "What is the budget policy?"},
    )
    assert ask_res.status_code == 200
    ask_data = ask_res.json()
    assert ask_data["search_mode"] == "hybrid"
    assert ask_data["citations"][0]["document_title"] == "Policy Handbook"
    assert "Section: Budget Rules" in ask_data["citations"][0]["source_location"]
    assert "<untrusted_document_excerpts>" in str(captured_chats[-1]["messages"][0]["content"])  # type: ignore[index]

    # Verify /api/v1/chat with use_documents=True returns and persists citations
    chat_sse = client_on.post(
        "/api/v1/chat",
        json={
            "content": "What is the budget policy?",
            "stream": True,
            "use_documents": True,
        },
    )
    assert chat_sse.status_code == 200
    assert "citations" in chat_sse.text

    convs = client_on.get("/api/v1/conversations").json()
    conv_id = convs["items"][0]["id"]
    detail = client_on.get(f"/api/v1/conversations/{conv_id}").json()
    assert detail["messages"][1]["metadata"]["citations"][0]["document_title"] == "Policy Handbook"
    app_on.state.db_manager.dispose()
