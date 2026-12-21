import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type {
  AgentRunRecord,
  ContextPackage,
  EvidenceReference,
  ProjectRecord,
  TaskRecord,
} from "./services/api";

const SAMPLE_STATUS = {
  status: "ok",
  request_id: "req-ui-001",
  app_name: "ATLAS",
  version: "0.1.0",
  environment: "development",
  phase: "phase-03",
  server_time: "2026-12-17T12:00:00Z",
  services: {
    backend_api: { status: "reachable", detail: "Serving /api/v1" },
    ollama: { status: "reachable", detail: "Ready" },
    database: { status: "not_configured", detail: "Phase 04" },
  },
  capabilities: {
    system_status: { available: true, phase: "Phase 02", detail: "Active" },
    chat: { available: true, phase: "Phase 03", detail: "Ready" },
  },
};

const SAMPLE_CAPABILITIES = {
  provider: "ollama",
  model: "qwen3:4b-instruct",
  endpoint_mode: "local_loopback",
  supports_streaming: true,
  supports_structured_output: true,
  supports_tool_calling: true,
  tool_execution_enabled: false,
  max_concurrent_requests: 1,
  timeout_seconds: 120,
  verified: true,
  notes: "Verified local test.",
  health: {
    status: "reachable",
    provider: "ollama",
    model: "qwen3:4b-instruct",
    model_installed: true,
    installed_models: ["qwen3:4b-instruct"],
    detail: "Ready",
  },
};

describe("ATLAS Dashboard & Local Chat Shell", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders navigation items, connects to /api/v1/system/status, and routes honestly", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(
        () =>
          new Promise((resolve) => {
            setTimeout(() => {
              resolve(
                new Response(JSON.stringify(SAMPLE_STATUS), {
                  status: 200,
                  headers: { "Content-Type": "application/json" },
                }),
              );
            }, 0);
          }),
      ),
    );

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });

    for (const label of [
      "Overview",
      "Ask ATLAS",
      "Projects",
      "Tasks",
      "Inbox",
      "Calendar",
      "Research",
      "Activity",
      "Settings",
    ]) {
      expect(
        within(primaryNav).getByRole("link", { name: new RegExp(label, "i") }),
      ).toBeInTheDocument();
    }

    await waitFor(() => {
      expect(screen.getByText("Backend Reachable")).toBeInTheDocument();
    });
    expect(screen.getAllByText("2/2").length).toBeGreaterThanOrEqual(1);

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Inbox/i }));
    expect(screen.getByRole("heading", { name: "Inbox" })).toBeInTheDocument();
    expect(screen.getByText(/No Gmail account connected/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Connect Google in Settings/i }));
    expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Overview/i }));
    expect(screen.getByText("Daily Briefing")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(
      screen.getByRole("searchbox", { name: /Search or jump to a view/i }),
    ).toHaveFocus();
  });

  it("handles backend offline cleanly and recovers when user retries", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Connection refused"))
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_STATUS), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText(/Backend unavailable/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("Backend Offline")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Retry connection/i }));

    await waitFor(() => {
      expect(screen.getByText("Backend Reachable")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("streams local chat chunks in Ask ATLAS and supports Stop cancellation", async () => {
    const encoder = new TextEncoder();

    let savedThreads = [
      {
        id: "conv-saved-1",
        title: "Saved Thread",
        created_at: "2026-12-17T10:00:00Z",
        updated_at: "2026-12-17T10:05:00Z",
        message_count: 2,
      },
    ];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_STATUS), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/chat/capabilities")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_CAPABILITIES), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/conversations/conv-saved-1") && init?.method === "DELETE") {
        savedThreads = savedThreads.filter((item) => item.id !== "conv-saved-1");
        return Promise.resolve(
          new Response(
            JSON.stringify({ deleted: true, conversation_id: "conv-saved-1" }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/conversations/conv-saved-1")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              conversation: {
                id: "conv-saved-1",
                title: "Saved Thread",
                created_at: "2026-12-17T10:00:00Z",
                updated_at: "2026-12-17T10:05:00Z",
                message_count: 2,
              },
              messages: [
                {
                  id: "m1",
                  conversation_id: "conv-saved-1",
                  role: "user",
                  content: "Saved prompt",
                  status: "completed",
                  created_at: "2026-12-17T10:00:00Z",
                },
                {
                  id: "m2",
                  conversation_id: "conv-saved-1",
                  role: "assistant",
                  content: "Saved reply from Postgres",
                  status: "completed",
                  created_at: "2026-12-17T10:01:00Z",
                },
              ],
              total_messages: 2,
              limit: 100,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/conversations")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: savedThreads,
              total: savedThreads.length,
              limit: 20,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/chat")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { content?: string };
        if (body.content === "Cancel me") {
          const cancellableStream = new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(
                encoder.encode(
                  'event: message_start\ndata: {"request_id":"r2","conversation_id":"c1","model":"qwen3:4b-instruct"}\n\nevent: token\ndata: {"text":"Partial "}\n\n',
                ),
              );
              init?.signal?.addEventListener("abort", () => {
                controller.error(new DOMException("Aborted", "AbortError"));
              });
            },
          });
          return Promise.resolve(
            new Response(cancellableStream, {
              status: 200,
              headers: { "Content-Type": "text/event-stream" },
            }),
          );
        }

        const completeStream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: message_start\ndata: {"request_id":"r1","conversation_id":"c1","model":"qwen3:4b-instruct"}\n\nevent: token\ndata: {"text":"Local "}\n\nevent: token\ndata: {"text":"reply."}\n\nevent: message_end\ndata: {"request_id":"r1","conversation_id":"c1","model":"qwen3:4b-instruct","finish_reason":"stop","completion_tokens":2,"duration_ms":250}\n\n',
              ),
            );
            controller.close();
          },
        });
        return Promise.resolve(
          new Response(completeStream, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          }),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Ask ATLAS/i }));

    await waitFor(() => {
      expect(screen.getByText(/qwen3:4b-instruct • Ready/i)).toBeInTheDocument();
      expect(screen.getByText("Saved Thread")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /^Saved Thread/i }));
    await waitFor(() => {
      expect(screen.getByText("Saved reply from Postgres")).toBeInTheDocument();
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Delete conversation Saved Thread" }),
    );
    await waitFor(() => {
      expect(screen.queryByText("Saved Thread")).not.toBeInTheDocument();
      expect(screen.queryByText("Saved reply from Postgres")).not.toBeInTheDocument();
    });

    const input = screen.getByRole("textbox", { name: /Message input/i });
    fireEvent.change(input, { target: { value: "Hello local AI" } });
    fireEvent.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => {
      expect(screen.getByText("Local reply.")).toBeInTheDocument();
    });

    fireEvent.change(input, { target: { value: "Cancel me" } });
    fireEvent.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => {
      expect(screen.getByText("Partial")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Stop/i }));
    await waitFor(() => {
      expect(screen.getByText("Stopped")).toBeInTheDocument();
    });
  });

  it("renders Projects, Tasks, and Source & Evidence detail in Phase 05 views", async () => {
    const phase5Status = {
      ...SAMPLE_STATUS,
      phase: "phase-05",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        context_engine: {
          available: true,
          phase: "Phase 05",
          detail: "Structured context engine ready",
        },
      },
    };

    const sampleEvidence: EvidenceReference[] = [
      {
        evidence_id: "ev-1",
        source_record_id: "src-1",
        source_type: "note",
        external_id: "note-arch-01",
        uri: "local://notes/arch",
        title: "Architecture Meeting",
        observed_at: "2026-12-17T11:00:00Z",
        freshness_status: "current",
        excerpt_ref: "Section 2",
        extraction_method: "manual",
        confidence: 1.0,
        is_derived: false,
        conflict_flag: false,
      },
    ];

    const initialProject: ProjectRecord = {
      id: "proj-1",
      name: "Atlas Core",
      status: "active",
      description: "Local-first workspace",
      target_date: "2026-12-31",
      review_status: "clear",
      conflict_note: null,
      task_count: 1,
      open_task_count: 1,
      created_at: "2026-12-17T10:00:00Z",
      updated_at: "2026-12-17T10:00:00Z",
      evidence: sampleEvidence,
    };

    const initialTasks: TaskRecord[] = [
      {
        id: "task-1",
        project_id: "proj-1",
        project_name: "Atlas Core",
        title: "Verify migrations",
        description: null,
        status: "todo",
        priority: "high",
        due_at: null,
        review_status: "clear",
        conflict_note: null,
        created_at: "2026-12-17T10:15:00Z",
        updated_at: "2026-12-17T10:15:00Z",
        evidence: sampleEvidence,
      },
    ];

    let createdTaskCount = 0;

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase5Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/projects/proj-1/context")) {
        const contextPayload: ContextPackage = {
          query: "project:proj-1",
          entities: [
            {
              entity_type: "project",
              id: "proj-1",
              title: "Atlas Core",
              status: "active",
              summary: "Local-first workspace",
              review_status: "clear",
              timestamp: "2026-12-17T10:00:00Z",
            },
            {
              entity_type: "task",
              id: "task-1",
              title: "Verify migrations",
              status: "todo",
              summary: null,
              review_status: "clear",
              timestamp: "2026-12-17T10:15:00Z",
              project_id: "proj-1",
            },
            {
              entity_type: "decision",
              id: "dec-1",
              title: "Use PostgreSQL",
              status: "active",
              summary: "Local Postgres enforces typed provenance",
              review_status: "clear",
              timestamp: "2026-12-17T10:20:00Z",
              project_id: "proj-1",
            },
          ],
          relationships: [
            {
              id: "rel-1",
              subject_type: "project",
              subject_id: "proj-1",
              predicate: "contains",
              object_type: "task",
              object_id: "task-1",
              confidence: 1.0,
              created_at: "2026-12-17T10:15:00Z",
            },
          ],
          evidence: sampleEvidence,
          warnings: [
            {
              code: "stale_evidence",
              message: "Architecture Meeting marked stale",
              record_type: "source_record",
              record_id: "src-1",
            },
          ],
          generated_at: "2026-12-17T12:00:00Z",
        };
        return Promise.resolve(
          new Response(JSON.stringify(contextPayload), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [initialProject],
              total: 1,
              limit: 30,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/tasks") && init?.method === "POST") {
        createdTaskCount += 1;
        const body = JSON.parse(String(init.body ?? "{}")) as {
          title: string;
          priority: TaskRecord["priority"];
          source_note?: string;
        };
        const created: TaskRecord = {
          id: `task-created-${createdTaskCount}`,
          project_id: "proj-1",
          project_name: "Atlas Core",
          title: body.title,
          description: null,
          status: "todo",
          priority: body.priority,
          due_at: null,
          review_status: "clear",
          conflict_note: null,
          created_at: "2026-12-17T12:05:00Z",
          updated_at: "2026-12-17T12:05:00Z",
          evidence: body.source_note
            ? [
                {
                  evidence_id: "ev-created",
                  source_record_id: "src-created",
                  source_type: "note",
                  external_id: "manual-task-note",
                  uri: null,
                  title: body.source_note,
                  observed_at: "2026-12-17T12:05:00Z",
                  freshness_status: "current",
                  excerpt_ref: body.source_note,
                  extraction_method: "manual",
                  confidence: 1.0,
                  is_derived: false,
                  conflict_flag: false,
                },
              ]
            : [],
        };
        initialTasks.unshift(created);
        return Promise.resolve(
          new Response(JSON.stringify(created), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: initialTasks,
              total: initialTasks.length,
              limit: 40,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Projects/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Atlas Core" })).toBeInTheDocument();
      expect(screen.getByText("Use PostgreSQL")).toBeInTheDocument();
      expect(
        screen.getByRole("region", { name: "Source and evidence detail" }),
      ).toBeInTheDocument();
      expect(screen.getByText("Architecture Meeting")).toBeInTheDocument();
      expect(screen.getByText("source fact")).toBeInTheDocument();
      expect(screen.getByText("stale_evidence")).toBeInTheDocument();
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Tasks/i }));

    await waitFor(() => {
      expect(screen.getByText("Verify migrations")).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: "Evidence: Verify migrations" }),
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /New Task/i }));
    fireEvent.change(screen.getByPlaceholderText(/Review Phase 05 migrations/i), {
      target: { value: "Document Phase 05" },
    });
    fireEvent.change(
      screen.getByPlaceholderText(/Requested during architecture review/i),
      { target: { value: "User request Phase 05" } },
    );
    fireEvent.click(screen.getByRole("button", { name: /Save Task/i }));

    await waitFor(() => {
      expect(screen.getByText("Document Phase 05")).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: "Evidence: Document Phase 05" }),
      ).toBeInTheDocument();
      expect(screen.getByText("User request Phase 05")).toBeInTheDocument();
    });
  });

  it("renders Research library, hybrid search, cited synthesis, and Ask ATLAS RAG citations", async () => {
    const encoder = new TextEncoder();
    const phase6Status = {
      ...SAMPLE_STATUS,
      phase: "phase-06",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        context_engine: {
          available: true,
          phase: "Phase 05",
          detail: "Context ready",
        },
        documents_rag: {
          available: true,
          phase: "Phase 06",
          detail: "Local embedding model 'nomic-embed-text' ready (vector store: local_exact_scan).",
        },
      },
    };

    const sampleCitation = {
      citation_label: "Source 1",
      document_id: "doc-1",
      document_title: "Release Plan",
      original_filename: "release_plan.pdf",
      file_extension: ".pdf",
      document_version_id: "ver-1",
      chunk_id: "chk-2",
      chunk_index: 1,
      source_location: "Page 2 • Para 1",
      page_number: 2,
      heading: null,
      paragraph_index: 1,
      excerpt: "Quarterly review milestone is Friday at 15:00.",
      score: 0.91,
      semantic_score: 0.94,
      lexical_score: 0.82,
    };

    const sampleDocSummary = {
      id: "doc-1",
      title: "Release Plan",
      original_filename: "release_plan.pdf",
      file_extension: ".pdf",
      mime_type: "application/pdf",
      project_id: null,
      project_name: null,
      source_record_id: "src-doc-1",
      status: "active",
      current_version_id: "ver-1",
      version_number: 1,
      extraction_status: "parsed",
      embedding_status: "indexed",
      page_count: 2,
      chunk_count: 2,
      file_size_bytes: 2048,
      content_hash: "abc123",
      embedding_model: "nomic-embed-text",
      embedding_dimension: 768,
      vector_backend: "local_exact_scan",
      imported_at: "2026-12-17T12:00:00Z",
      created_at: "2026-12-17T12:00:00Z",
      updated_at: "2026-12-17T12:00:00Z",
    };

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase6Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 30, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 5, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/documents/capabilities")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              schema_ready: true,
              embedding_status: "reachable",
              embedding_provider: "ollama",
              embedding_model: "nomic-embed-text",
              embedding_model_installed: true,
              vector_backend: "local_exact_scan",
              supported_formats: [".docx", ".md", ".markdown", ".pdf", ".txt"],
              max_file_bytes: 10485760,
              detail: "Ready",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/documents/search")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              query: "Friday review",
              search_mode: "hybrid",
              vector_backend: "local_exact_scan",
              embedding_model: "nomic-embed-text",
              embedding_dimension: 768,
              total_candidates: 2,
              warning: null,
              matches: [sampleCitation],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/documents/ask")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              question: "When is the review?",
              synthesis: "The quarterly review is Friday at 15:00 [Source 1].",
              model: "qwen3:4b-instruct",
              duration_ms: 400,
              search_mode: "hybrid",
              vector_backend: "local_exact_scan",
              citations: [sampleCitation],
              warning: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/documents/doc-1")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              document: sampleDocSummary,
              versions: [],
              chunks: [
                {
                  chunk_id: "chk-2",
                  chunk_index: 1,
                  content: "Quarterly review milestone is Friday at 15:00.",
                  page_number: 2,
                  heading: null,
                  paragraph_index: 1,
                  source_location: "Page 2 • Para 1",
                  has_embedding: true,
                  embedding_model: "nomic-embed-text",
                  embedding_dimension: 768,
                  is_stale: false,
                },
              ],
              total_chunks: 1,
              limit: 50,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/documents")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [sampleDocSummary],
              total: 1,
              limit: 30,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/chat/capabilities")) {
        return Promise.resolve(
          new Response(JSON.stringify(SAMPLE_CAPABILITIES), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/conversations")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 20, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/chat")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { use_documents?: boolean };
        const endEvent = {
          request_id: "rag-1",
          conversation_id: "c-rag-1",
          model: "qwen3:4b-instruct",
          finish_reason: "stop",
          completion_tokens: 8,
          duration_ms: 210,
          citations: body.use_documents ? [sampleCitation] : [],
        };
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                `event: message_start\ndata: {"request_id":"rag-1","conversation_id":"c-rag-1","model":"qwen3:4b-instruct"}\n\nevent: token\ndata: {"text":"Friday [Source 1]."}\n\nevent: message_end\ndata: ${JSON.stringify(endEvent)}\n\n`,
              ),
            );
            controller.close();
          },
        });
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          }),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Research/i }));

    await waitFor(() => {
      expect(screen.getByText("nomic-embed-text • local_exact_scan")).toBeInTheDocument();
      expect(
        screen.getByText("Quarterly review milestone is Friday at 15:00."),
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Search documents query"), {
      target: { value: "Friday review" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Search$/i }));

    await waitFor(() => {
      expect(screen.getByText("mode: hybrid")).toBeInTheDocument();
      expect(screen.getByText("Source 1")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Ask with Citations/i }));
    fireEvent.change(screen.getByLabelText("Search documents query"), {
      target: { value: "When is the review?" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Ask ATLAS$/i }));

    await waitFor(() => {
      expect(screen.getByText("generated synthesis")).toBeInTheDocument();
      expect(
        screen.getByText("The quarterly review is Friday at 15:00 [Source 1]."),
      ).toBeInTheDocument();
    });

    // Switch to Ask ATLAS, toggle Use Documents on, and verify citations render under reply
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Ask ATLAS/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Use Documents/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Use Documents/i }));
    fireEvent.change(screen.getByRole("textbox", { name: /Message input/i }), {
      target: { value: "When is the review?" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Send/i }));

    await waitFor(() => {
      expect(screen.getByText("Friday [Source 1].")).toBeInTheDocument();
      expect(screen.getByLabelText("Cited sources")).toHaveTextContent(
        "[Source 1] Release Plan • Page 2 • Para 1",
      );
    });
  });

  it("renders Agent Harness tools, approvals, and audit events in Settings in Phase 07", async () => {
    const phase7Status = {
      ...SAMPLE_STATUS,
      phase: "phase-07",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        agent_harness: {
          available: true,
          phase: "Phase 07",
          detail: "2 allow-listed read-only tools ready; external mutations disabled.",
        },
      },
    };

    let approvalStatus: "pending" | "approved" = "pending";

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase7Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/approvals/tools")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tools: [
                {
                  name: "harness_echo_test",
                  description: "Harmless echo tool.",
                  permission_class: "read_only",
                  timeout_seconds: 5,
                  max_output_chars: 1024,
                  idempotent: true,
                  owner: "harness",
                  input_json_schema: {},
                },
              ],
              external_mutations_enabled: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/approvals/appr-1/approve") && init?.method === "POST") {
        approvalStatus = "approved";
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "appr-1",
              tool_name: "send_external_email",
              permission_class: "external_write",
              payload_json: { recipient: "peer@example.com" },
              payload_hash: "a1b2c3d4e5f6a1b2c3d4",
              status: "approved",
              requested_by: "assistant",
              created_at: "2026-12-17T12:00:00Z",
              updated_at: "2026-12-17T12:01:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/approvals/audit")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: "aud-1",
                  event_type: "tool.completed",
                  tool_name: "harness_echo_test",
                  status: "success",
                  summary: "Executed 'harness_echo_test' cleanly.",
                  created_at: "2026-12-17T12:00:00Z",
                },
              ],
              total: 1,
              limit: 10,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/approvals")) {
        const items = [
          {
            id: "appr-1",
            tool_name: "send_external_email",
            permission_class: "external_write",
            payload_json: { recipient: "peer@example.com" },
            payload_hash: "a1b2c3d4e5f6a1b2c3d4",
            status: approvalStatus,
            requested_by: "assistant",
            created_at: "2026-12-17T12:00:00Z",
            updated_at: "2026-12-17T12:00:00Z",
          },
        ];
        const filtered = url.includes("status=pending")
          ? items.filter((i) => i.status === "pending")
          : items;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: filtered,
              total: filtered.length,
              limit: 15,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("1 approvals")).toBeInTheDocument();
    });

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Settings/i }));

    await waitFor(() => {
      expect(screen.getByText("harness_echo_test")).toBeInTheDocument();
      expect(screen.getByText("Approval Queue (1 pending)")).toBeInTheDocument();
      expect(screen.getByText("external writes: disabled")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /^Approve$/i }));

    await waitFor(() => {
      expect(screen.getByText("Approval Queue (0 pending)")).toBeInTheDocument();
      expect(screen.getByText("approved")).toBeInTheDocument();
    });
  });

  it("renders Activity workflow runs, streams SSE workflow events, and resumes paused approval", async () => {
    const encoder = new TextEncoder();
    const phase8Status = {
      ...SAMPLE_STATUS,
      phase: "phase-08",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        workflows: {
          available: true,
          phase: "Phase 08",
          detail: "LangGraph workflow orchestration ready.",
        },
      },
    };

    const pausedRun: AgentRunRecord = {
      id: "run-paused-1",
      request_id: "req-wf-1",
      conversation_id: null,
      graph_thread_id: "thread-paused-1",
      user_request: "Save meeting note",
      intent: "action_request",
      selected_agent: "action_runner",
      status: "paused_approval",
      pending_approval_id: "appr-wf-1",
      plan_summary: ["Gate local write", "Compose response"],
      workflow_events: [
        {
          event_type: "workflow_paused",
          node: "prepare_approval",
          detail: "Workflow paused at human approval gate.",
          timestamp: "2026-12-17T12:00:00Z",
        },
      ],
      final_response: null,
      error_code: null,
      step_count: 5,
      started_at: "2026-12-17T12:00:00Z",
      completed_at: null,
      updated_at: "2026-12-17T12:00:00Z",
    };

    const completedStreamRun: AgentRunRecord = {
      id: "run-stream-2",
      request_id: "req-wf-2",
      conversation_id: null,
      graph_thread_id: "thread-stream-2",
      user_request: "Check workspace overview",
      intent: "workspace_read",
      selected_agent: "workspace_reader",
      status: "completed",
      pending_approval_id: null,
      plan_summary: ["Call get_workspace_overview", "Summarize"],
      workflow_events: [
        {
          event_type: "tool_completed",
          node: "run_read_tool",
          detail: "Tool 'get_workspace_overview' finished with status 'success'.",
          timestamp: "2026-12-17T12:01:00Z",
        },
      ],
      final_response: "Workspace counts look clean.",
      error_code: null,
      step_count: 6,
      started_at: "2026-12-17T12:01:00Z",
      completed_at: "2026-12-17T12:01:02Z",
      updated_at: "2026-12-17T12:01:02Z",
    };

    const runsList: AgentRunRecord[] = [pausedRun];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase8Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/workflows/runs/run-paused-1/resume") && init?.method === "POST") {
        runsList[0] = {
          ...pausedRun,
          status: "completed",
          final_response: "Meeting note saved after approval.",
          completed_at: "2026-12-17T12:00:30Z",
        };
        return Promise.resolve(
          new Response(JSON.stringify(runsList[0]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/workflows/runs") && init?.method === "POST") {
        runsList.unshift(completedStreamRun);
        const sse = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                'event: workflow_started\ndata: {"run_id":"run-stream-2","graph_thread_id":"thread-stream-2"}\n\nevent: tool_started\ndata: {"run_id":"run-stream-2","node":"run_read_tool","detail":"Running get_workspace_overview"}\n\nevent: workflow_completed\ndata: {"run_id":"run-stream-2","status":"completed"}\n\n',
              ),
            );
            controller.close();
          },
        });
        return Promise.resolve(
          new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } }),
        );
      }
      if (url.includes("/api/v1/workflows/runs")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: runsList,
              total: runsList.length,
              limit: 25,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Activity/i }));

    await waitFor(() => {
      expect(
        screen.getByText("Workflow Paused for Human Approval"),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: /Approve & Resume/i }),
      ).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Approve & Resume/i }));

    await waitFor(() => {
      expect(
        screen.getByText("Meeting note saved after approval."),
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Workflow prompt"), {
      target: { value: "Check workspace overview" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Run Workflow/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Live workflow stream")).toBeInTheDocument();
      expect(screen.getByText("Workspace counts look clean.")).toBeInTheDocument();
    });
  });

  it("renders multi-agent specialist findings, provenance refs, and unresolved disagreements in Activity", async () => {
    const phase9Status = {
      ...SAMPLE_STATUS,
      phase: "phase-09",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        workflows: {
          available: true,
          phase: "Phase 08",
          detail: "LangGraph workflows ready.",
        },
        specialized_agents: {
          available: true,
          phase: "Phase 09",
          detail: "4 role-scoped agents ready.",
        },
      },
    };

    const multiAgentRun: AgentRunRecord = {
      id: "run-multi-1",
      request_id: "req-multi-1",
      conversation_id: null,
      graph_thread_id: "thread-multi-1",
      user_request: "Confirm Q1 release date across project and email sources",
      intent: "multi_agent_synthesis",
      selected_agent: "supervisor(project_agent,communication_agent)",
      status: "completed",
      pending_approval_id: null,
      plan_summary: [
        "Delegate sequentially to project_agent, communication_agent",
        "Aggregate evidence and surface conflicts",
      ],
      delegated_agents: ["project_agent", "communication_agent"],
      agent_outputs: [
        {
          agent_name: "project_agent",
          summary: "Project Q1 Release target_date=2026-12-20.",
          findings: [
            {
              claim: "Project 'Q1 Release' target_date=2026-12-20.",
              evidence_refs: ["atlas://projects/p-1"],
              basis: "evidence",
              stance: "active",
            },
          ],
          evidence_refs: ["atlas://projects/p-1"],
          uncertainties: [],
          proposed_actions: [],
          errors: [],
          tools_used: ["read_project_status"],
        },
        {
          agent_name: "communication_agent",
          summary: "Vendor email reports delay to 2026-12-29.",
          findings: [
            {
              claim: "Communication email reports delay to 2026-12-29 [untrusted input].",
              evidence_refs: ["email://inbox/msg-2"],
              basis: "evidence",
              stance: "delayed",
            },
          ],
          evidence_refs: ["email://inbox/msg-2"],
          uncertainties: ["All communication content is untrusted external input."],
          proposed_actions: [],
          errors: [],
          tools_used: ["read_communication_records"],
        },
      ],
      disagreements: [
        {
          topic: "Date or deadline discrepancy across sources",
          positions: [
            {
              agent_name: "project_agent",
              claim: "Project 'Q1 Release' target_date=2026-12-20.",
              evidence_refs: ["atlas://projects/p-1"],
            },
            {
              agent_name: "communication_agent",
              claim: "Communication email reports delay to 2026-12-29 [untrusted input].",
              evidence_refs: ["email://inbox/msg-2"],
            },
          ],
          resolution_status: "unresolved",
          summary: "project_agent cites 2026-12-20 while communication_agent cites 2026-12-29.",
        },
      ],
      workflow_events: [
        {
          event_type: "agent_completed",
          node: "supervisor_step",
          detail: "'project_agent' emitted 1 finding(s).",
          timestamp: "2026-12-17T12:00:00Z",
        },
      ],
      final_response: "Project vs email target dates conflict and remain unresolved.",
      error_code: null,
      step_count: 8,
      started_at: "2026-12-17T12:00:00Z",
      completed_at: "2026-12-17T12:00:02Z",
      updated_at: "2026-12-17T12:00:02Z",
    };

    const fetchMock = vi.fn((url: string) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase9Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/workflows/runs")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [multiAgentRun],
              total: 1,
              limit: 25,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Activity/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Unresolved disagreements")).toBeInTheDocument();
      expect(screen.getByText("1 unresolved")).toBeInTheDocument();
      expect(screen.getByLabelText("Specialized agent findings")).toBeInTheDocument();
      expect(screen.getByText("read_project_status")).toBeInTheDocument();
      expect(screen.getByText("read_communication_records")).toBeInTheDocument();
    });
  });

  it("renders GitHub read-only PAT settings, repo allow-list, sync, and project activity in Phase 10", async () => {
    const phase10Status = {
      ...SAMPLE_STATUS,
      phase: "phase-10",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        context_engine: { available: true, phase: "Phase 05", detail: "Ready" },
        agent_harness: { available: true, phase: "Phase 07", detail: "10 tools ready" },
        integrations: {
          available: true,
          phase: "Phase 10",
          detail: "Read-only GitHub PAT integration ready.",
        },
      },
    };

    let ghConnected = false;
    let repoSelected = false;
    let syncDone = false;

    const projItem: ProjectRecord = {
      id: "proj-gh-1",
      name: "ATLAS Core",
      description: "Main repo",
      status: "active",
      review_status: "clear",
      task_count: 1,
      open_task_count: 1,
      evidence: [],
      created_at: "2026-12-18T00:00:00Z",
      updated_at: "2026-12-18T00:00:00Z",
    };

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase10Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/approvals/tools")) {
        return Promise.resolve(
          new Response(JSON.stringify({ tools: [], external_mutations_enabled: false }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/approvals/audit")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 10, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/approvals")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 15, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/github/connect") && init?.method === "POST") {
        ghConnected = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              connected: true,
              status: "connected",
              account_label: "alice",
              auth_mode: "fine_grained_pat",
              credential_hint: "gith••••9876",
              credential_backend: "windows_credential_manager",
              discovered_repo_count: 1,
              selected_repo_count: 0,
              synced_repo_count: 0,
              stale: false,
              permissions_guidance: ["Read-only Contents, Issues, Pull requests, Metadata"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/github/repositories/selection") && init?.method === "PUT") {
        repoSelected = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: "repo-1",
                  full_name: "alice/atlas",
                  repo_external_id: "101",
                  html_url: "https://github.com/alice/atlas",
                  is_private: true,
                  is_selected: true,
                  linked_project_id: "proj-gh-1",
                  linked_project_name: "ATLAS Core",
                  last_sync_status: "idle",
                  open_issues_count: 0,
                  open_prs_count: 0,
                  recent_commits_count: 0,
                },
              ],
              total: 1,
              selected_count: 1,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/github/sync") && init?.method === "POST") {
        syncDone = true;
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "sync-1",
                provider: "github",
                repository_full_name: "alice/atlas",
                status: "completed",
                sync_mode: "initial",
                items_fetched: 3,
                items_upserted: 3,
                items_skipped: 0,
                started_at: "2026-12-18T00:05:00Z",
                completed_at: "2026-12-18T00:05:01Z",
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/github/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              connected: ghConnected,
              status: ghConnected ? "connected" : "disconnected",
              account_label: ghConnected ? "alice" : null,
              auth_mode: "fine_grained_pat",
              credential_hint: ghConnected ? "gith••••9876" : null,
              credential_backend: "windows_credential_manager",
              discovered_repo_count: ghConnected ? 1 : 0,
              selected_repo_count: repoSelected ? 1 : 0,
              synced_repo_count: syncDone ? 1 : 0,
              stale: false,
              last_synced_at: syncDone ? "2026-12-18T00:05:01Z" : null,
              permissions_guidance: ["Read-only Contents, Issues, Pull requests, Metadata"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/github/repositories")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: ghConnected
                ? [
                    {
                      id: "repo-1",
                      full_name: "alice/atlas",
                      repo_external_id: "101",
                      html_url: "https://github.com/alice/atlas",
                      is_private: true,
                      is_selected: repoSelected,
                      linked_project_id: repoSelected ? "proj-gh-1" : null,
                      linked_project_name: repoSelected ? "ATLAS Core" : null,
                      last_sync_status: syncDone ? "ok" : "idle",
                      open_issues_count: syncDone ? 2 : 0,
                      open_prs_count: syncDone ? 1 : 0,
                      recent_commits_count: syncDone ? 3 : 0,
                    },
                  ]
                : [],
              total: ghConnected ? 1 : 0,
              selected_count: repoSelected ? 1 : 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/github/sync-runs")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: syncDone
                ? [
                    {
                      id: "sync-1",
                      provider: "github",
                      repository_full_name: "alice/atlas",
                      status: "completed",
                      sync_mode: "initial",
                      items_fetched: 3,
                      items_upserted: 3,
                      items_skipped: 0,
                      started_at: "2026-12-18T00:05:00Z",
                      completed_at: "2026-12-18T00:05:01Z",
                    },
                  ]
                : [],
              total: syncDone ? 1 : 0,
              limit: 10,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/github/projects/proj-gh-1/activity")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              project_id: "proj-gh-1",
              repositories: [
                {
                  id: "repo-1",
                  full_name: "alice/atlas",
                  repo_external_id: "101",
                  html_url: "https://github.com/alice/atlas",
                  is_private: true,
                  is_selected: true,
                  linked_project_id: "proj-gh-1",
                  linked_project_name: "ATLAS Core",
                  last_sync_status: "ok",
                  last_synced_at: "2026-12-18T00:05:01Z",
                  open_issues_count: 2,
                  open_prs_count: 1,
                  recent_commits_count: 3,
                },
              ],
              recent_items: [
                {
                  object_type: "pull_request",
                  external_id: "alice/atlas#pr-7",
                  repository_full_name: "alice/atlas",
                  title: "[alice/atlas PR #7] Implement read-only sync",
                  html_url: "https://github.com/alice/atlas/pull/7",
                  state: "open",
                  author: "alice",
                  freshness_status: "current",
                },
              ],
              last_synced_at: "2026-12-18T00:05:01Z",
              stale: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/projects/proj-gh-1/context")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              query: "project:ATLAS Core",
              entities: [],
              relationships: [],
              evidence: [],
              warnings: [],
              generated_at: "2026-12-18T00:05:01Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [projItem], total: 1, limit: 40, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 5, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Settings/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("GitHub integration")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("GitHub fine-grained PAT"), {
      target: { value: "github_pat_test_secret_9876" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Connect GitHub/i }));

    await waitFor(() => {
      expect(screen.getByText("alice/atlas")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.change(screen.getByLabelText("Project link for alice/atlas"), {
      target: { value: "proj-gh-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save Selection/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Sync Selected/i })).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: /Sync Selected/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("GitHub sync history")).toBeInTheDocument();
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Projects/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Linked GitHub activity")).toBeInTheDocument();
      expect(
        screen.getByText("[alice/atlas PR #7] Implement read-only sync"),
      ).toBeInTheDocument();
    });
  });

  it("supports Phase 11 Google OAuth PKCE settings, Inbox proposed tasks confirmation, and Calendar overlap view", async () => {
    const phase11Status = {
      ...SAMPLE_STATUS,
      phase: "phase-11",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        context_engine: { available: true, phase: "Phase 05", detail: "Ready" },
        agent_harness: { available: true, phase: "Phase 07", detail: "14 read-only tools ready" },
        integrations: {
          available: true,
          phase: "Phase 11",
          detail: "Read-only GitHub PAT, Gmail OAuth PKCE, and Google Calendar integrations ready.",
        },
      },
    };

    const projItem = {
      id: "proj-g-1",
      name: "Atlas Core",
      status: "active",
      description: "Core workspace project",
      review_status: "clear",
      task_count: 0,
      open_task_count: 0,
      created_at: "2026-12-18T00:00:00Z",
      updated_at: "2026-12-18T00:00:00Z",
      evidence: [],
    };

    let clientConfigured = false;
    let googleConnected = false;
    let synced = false;
    let proposalConfirmed = false;
    let linkedEmailProject: string | null = null;
    let linkedEventProject: string | null = null;

    const currentGoogleStatus = () => ({
      connected: googleConnected,
      status: googleConnected ? "connected" : "disconnected",
      client_configured: clientConfigured,
      client_id_hint: clientConfigured ? "••••7890" : null,
      redirect_uri: "http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback",
      account_email: googleConnected ? "alice@example.com" : null,
      auth_mode: "oauth_pkce_readonly",
      credential_hint: googleConnected ? "••••tok9" : null,
      credential_backend: "windows_credential_manager",
      granted_scopes: googleConnected
        ? [
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
          ]
        : [],
      gmail_cursor_present: synced,
      calendar_cursor_present: synced,
      synced_email_count: synced ? 1 : 0,
      synced_event_count: synced ? 2 : 0,
      pending_proposed_task_count: synced && !proposalConfirmed ? 1 : 0,
      stale: false,
      permissions_guidance: [
        "Read-only scopes strictly enforced: gmail.readonly, calendar.readonly, userinfo.email.",
        "Testing-mode warning: unverified Google OAuth apps expire refresh tokens after 7 days.",
      ],
    });

    const openSpy = vi.fn(() => null);
    vi.stubGlobal("open", openSpy);

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase11Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/approvals/tools")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              tools: [
                {
                  name: "search_email_metadata",
                  description: "Read-only email search",
                  permission_class: "read_only",
                },
              ],
              external_mutations_enabled: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/approvals/audit")) {
        return Promise.resolve(
          new Response(JSON.stringify({ items: [], total: 0 }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/approvals")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 15, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/github/status")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              connected: false,
              status: "disconnected",
              auth_mode: "fine_grained_pat",
              credential_backend: "windows_credential_manager",
              discovered_repo_count: 0,
              selected_repo_count: 0,
              synced_repo_count: 0,
              stale: false,
              permissions_guidance: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/github/repositories")) {
        return Promise.resolve(
          new Response(JSON.stringify({ items: [], total: 0, selected_count: 0 }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/integrations/github/sync-runs")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 10, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(currentGoogleStatus()), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/config") && init?.method === "POST") {
        clientConfigured = true;
        return Promise.resolve(
          new Response(JSON.stringify(currentGoogleStatus()), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/oauth/start") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              authorization_url: "https://accounts.google.com/o/oauth2/v2/auth?state=pkce_s1",
              state: "pkce_s1",
              redirect_uri: "http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback",
              scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
              code_challenge_method: "S256",
              expires_at: "2026-12-18T12:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/oauth/callback") && init?.method === "POST") {
        googleConnected = true;
        return Promise.resolve(
          new Response(JSON.stringify(currentGoogleStatus()), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/sync") && init?.method === "POST") {
        synced = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: currentGoogleStatus(),
              runs: [
                {
                  id: "grun-1",
                  provider: "gmail",
                  sync_scope: "gmail:inbox",
                  status: "completed",
                  sync_mode: "initial",
                  items_fetched: 1,
                  items_upserted: 1,
                  items_skipped: 0,
                  proposed_tasks_created: 1,
                  started_at: "2026-12-18T10:00:00Z",
                  completed_at: "2026-12-18T10:00:01Z",
                },
              ],
              proposed_tasks_created: 1,
              warnings: [],
              details: {},
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/google/messages/") && init?.method === "PUT") {
        linkedEmailProject = "proj-g-1";
        return Promise.resolve(
          new Response(
            JSON.stringify({
              source_record_id: "src-g-1",
              external_id: "msg-101",
              subject: "Phase 11 Q4 Review",
              sender: "lead@example.com",
              recipients: ["alice@example.com"],
              received_at: "2026-12-18T09:00:00Z",
              snippet: "Please review Q4 deliverables by Friday.",
              body_excerpt: "Please review Q4 deliverables by Friday.",
              labels: ["INBOX", "UNREAD"],
              has_attachments: false,
              is_unread: true,
              linked_project_id: linkedEmailProject,
              linked_project_name: "Atlas Core",
              freshness_status: "current",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/google/messages")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: synced
                ? [
                    {
                      source_record_id: "src-g-1",
                      external_id: "msg-101",
                      subject: "Phase 11 Q4 Review",
                      sender: "lead@example.com",
                      recipients: ["alice@example.com"],
                      received_at: "2026-12-18T09:00:00Z",
                      snippet: "Please review Q4 deliverables by Friday.",
                      body_excerpt: "Please review Q4 deliverables by Friday.",
                      labels: ["INBOX", "UNREAD"],
                      has_attachments: false,
                      is_unread: true,
                      linked_project_id: linkedEmailProject,
                      linked_project_name: linkedEmailProject ? "Atlas Core" : null,
                      suggested_project_id: "proj-g-1",
                      suggested_project_name: "Atlas Core",
                      match_reason: "Matched project name 'Atlas Core'.",
                      html_url: "https://mail.google.com/mail/u/0/#all/msg-101",
                      freshness_status: "current",
                    },
                  ]
                : [],
              total: synced ? 1 : 0,
              pending_proposed_count: synced && !proposalConfirmed ? 1 : 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/integrations/google/proposed-tasks/prop-1/confirm")) {
        proposalConfirmed = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "prop-1",
              source_record_id: "src-g-1",
              message_external_id: "msg-101",
              subject: "Phase 11 Q4 Review",
              proposed_title: "Review Q4 deliverables",
              suggested_priority: "high",
              suggested_project_id: "proj-g-1",
              suggested_project_name: "Atlas Core",
              match_reason: "Matched project name 'Atlas Core'.",
              confidence: 0.85,
              extraction_method: "rule_extracted",
              evidence_excerpt: "Please review Q4 deliverables by Friday.",
              status: "confirmed",
              confirmed_task_id: "task-conf-1",
              created_at: "2026-12-18T09:01:00Z",
              updated_at: "2026-12-18T09:02:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/google/proposed-tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items:
                synced && !proposalConfirmed
                  ? [
                      {
                        id: "prop-1",
                        source_record_id: "src-g-1",
                        message_external_id: "msg-101",
                        subject: "Phase 11 Q4 Review",
                        proposed_title: "Review Q4 deliverables",
                        suggested_priority: "high",
                        suggested_project_id: "proj-g-1",
                        suggested_project_name: "Atlas Core",
                        match_reason: "Matched project name 'Atlas Core'.",
                        confidence: 0.85,
                        extraction_method: "rule_extracted",
                        evidence_excerpt: "Please review Q4 deliverables by Friday.",
                        status: "pending",
                        created_at: "2026-12-18T09:01:00Z",
                        updated_at: "2026-12-18T09:01:00Z",
                      },
                    ]
                  : [],
              total: synced && !proposalConfirmed ? 1 : 0,
              pending_count: synced && !proposalConfirmed ? 1 : 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/google/calendar/events/") && init?.method === "PUT") {
        linkedEventProject = "proj-g-1";
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "ev-1",
              external_id: "gcal-ev-1",
              title: "Architecture Sync",
              start_at: "2026-12-19T14:00:00Z",
              end_at: "2026-12-19T15:00:00Z",
              timezone: "America/New_York",
              is_all_day: false,
              recurrence_rule: "RRULE:FREQ=WEEKLY;BYDAY=MO",
              status: "confirmed",
              attendees: ["alice@example.com"],
              linked_project_id: linkedEventProject,
              linked_project_name: "Atlas Core",
              has_conflict: true,
              conflict_event_ids: ["ev-2"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/integrations/google/calendar/events")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: synced
                ? [
                    {
                      id: "ev-1",
                      external_id: "gcal-ev-1",
                      title: "Architecture Sync",
                      start_at: "2026-12-19T14:00:00Z",
                      end_at: "2026-12-19T15:00:00Z",
                      timezone: "America/New_York",
                      is_all_day: false,
                      recurrence_rule: "RRULE:FREQ=WEEKLY;BYDAY=MO",
                      status: "confirmed",
                      attendees: ["alice@example.com"],
                      linked_project_id: linkedEventProject,
                      linked_project_name: linkedEventProject ? "Atlas Core" : null,
                      has_conflict: true,
                      conflict_event_ids: ["ev-2"],
                    },
                    {
                      id: "ev-2",
                      external_id: "gcal-ev-2",
                      title: "Release Day",
                      start_at: "2026-12-20T00:00:00Z",
                      end_at: "2026-12-21T00:00:00Z",
                      timezone: "UTC",
                      is_all_day: true,
                      status: "confirmed",
                      attendees: [],
                      has_conflict: false,
                      conflict_event_ids: [],
                    },
                  ]
                : [],
              total: synced ? 2 : 0,
              conflict_count: synced ? 1 : 0,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [projItem], total: 1, limit: 50, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ items: [], total: 0, limit: 5, offset: 0, has_more: false }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Settings/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Google integration")).toBeInTheDocument();
      expect(screen.getByText(/expire refresh tokens after 7 days/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Google OAuth Client ID"), {
      target: { value: "client-id-1234567890.apps.googleusercontent.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save OAuth Client/i }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Authorize Google/i })).not.toBeDisabled();
    });

    fireEvent.click(screen.getByRole("button", { name: /Authorize Google/i }));
    await waitFor(() => {
      expect(screen.getByLabelText("Google OAuth callback code or URL")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Google OAuth callback code or URL"), {
      target: { value: "http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback?code=auth_code_1&state=pkce_s1" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Complete Sign-In/i }));

    await waitFor(() => {
      expect(screen.getByText(/alice@example\.com/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Sync Gmail & Calendar/i }));
    await waitFor(() => {
      expect(screen.getByLabelText("Google sync summary")).toBeInTheDocument();
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Inbox/i }));
    await waitFor(() => {
      expect(screen.getByText("Review Q4 deliverables")).toBeInTheDocument();
      expect(screen.getAllByText(/Phase 11 Q4 Review/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText(/untrusted external input/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByRole("button", { name: /Sync Primary Inbox/i })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Full Resync/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Confirm Task/i }));
    await waitFor(() => {
      expect(screen.getByText(/Confirmed task "Review Q4 deliverables"/i)).toBeInTheDocument();
    });

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Calendar/i }));
    await waitFor(() => {
      expect(screen.getByText("Architecture Sync")).toBeInTheDocument();
      expect(screen.getByText("Overlap Conflict")).toBeInTheDocument();
      expect(screen.getByText(/RRULE:FREQ=WEEKLY;BYDAY=MO/)).toBeInTheDocument();
      expect(screen.getAllByText(/All Day/i).length).toBeGreaterThanOrEqual(1);
    });
  });

  it("supports Phase 12 controlled action plans, payload edit re-hash, approval cards, execution artifacts, and cancellation warnings", async () => {
    const phase12Status = {
      ...SAMPLE_STATUS,
      phase: "phase-12",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        context_engine: { available: true, phase: "Phase 05", detail: "Ready" },
        action_execution: {
          available: true,
          phase: "Phase 12",
          detail: "Controlled action planning and approval-gated local execution ready.",
        },
      },
    };

    const initialHash = "a".repeat(64);
    const editedHash = "b".repeat(64);
    type MockActionPlan = {
      id: string;
      title: string;
      user_request: string;
      summary: string;
      status: string;
      source_context_refs: string[];
      untrusted_input_present: boolean;
      project_id: string | null;
      cancellation_reason: string | null;
      rollback_warning: string | null;
      steps: Array<Record<string, unknown>>;
      created_at: string;
      updated_at: string;
      completed_at: string | null;
      cancelled_at: string | null;
    };
    let currentPlan: MockActionPlan | null = null;
    let plan2: MockActionPlan | null = null;
    let savedArtifacts: Array<Record<string, unknown>> = [];

    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase12Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/projects")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [
                {
                  id: "proj-12",
                  name: "Atlas Core",
                  status: "active",
                  description: null,
                  review_status: "clear",
                  task_count: 0,
                  open_task_count: 0,
                  created_at: "2026-12-19T00:00:00Z",
                  updated_at: "2026-12-19T00:00:00Z",
                  evidence: [],
                },
              ],
              total: 1,
              limit: 40,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/tasks")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: [],
              total: 0,
              limit: 40,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/action-plans/artifacts")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: savedArtifacts,
              total: savedArtifacts.length,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/action-plans") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as { user_request: string };
        const isCancelDemo = body.user_request.includes("Second plan");
        const created = {
          id: isCancelDemo ? "plan-2" : "plan-1",
          title: body.user_request,
          user_request: body.user_request,
          summary: "1-step controlled plan (awaiting_approval).",
          status: "awaiting_approval",
          source_context_refs: [],
          untrusted_input_present: false,
          project_id: "proj-12",
          cancellation_reason: null,
          rollback_warning: null,
          steps: [
            {
              id: isCancelDemo ? "step-2" : "step-1",
              plan_id: isCancelDemo ? "plan-2" : "plan-1",
              step_index: 0,
              action_type: "prepare_unsent_draft",
              tool_name: "prepare_unsent_draft",
              target: "unsent_draft:lead@example.com",
              arguments: {
                recipient: "lead@example.com",
                subject: isCancelDemo ? "Cancel Demo" : "Q2 Update",
                body: "Draft summary body",
                channel: "email",
              },
              payload_hash: initialHash,
              risk_class: "local_reversible",
              prerequisites: [],
              expected_effects:
                "Saves an unsent local email draft to 'lead@example.com' for review (never transmits externally).",
              idempotency_key: isCancelDemo ? "idemp-2" : "idemp-1",
              account_label: "local-workspace",
              reversible: true,
              status: "awaiting_approval",
              approval_id: isCancelDemo ? "appr-2" : "appr-1",
              approval_status: "pending",
              approval_expires_at: "2026-12-20T00:00:00Z",
              execution_id: null,
              result_summary: null,
              result_data: null,
              error_code: null,
              evidence_refs: [],
              started_at: null,
              completed_at: null,
              created_at: "2026-12-19T00:00:00Z",
              updated_at: "2026-12-19T00:00:00Z",
            },
          ],
          created_at: "2026-12-19T00:00:00Z",
          updated_at: "2026-12-19T00:00:00Z",
          completed_at: null,
          cancelled_at: null,
        };
        if (isCancelDemo) {
          plan2 = created;
        } else {
          currentPlan = created;
        }
        return Promise.resolve(
          new Response(JSON.stringify(created), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/action-plans/plan-1/steps/step-1") && init?.method === "PATCH") {
        if (currentPlan) {
          currentPlan = {
            ...currentPlan,
            status: "awaiting_approval",
            steps: [
              {
                ...currentPlan.steps[0],
                arguments: {
                  recipient: "lead@example.com",
                  subject: "Edited Q2 Update",
                  body: "Edited draft summary",
                  channel: "email",
                },
                payload_hash: editedHash,
                approval_status: "pending",
                status: "awaiting_approval",
              },
            ],
          };
        }
        return Promise.resolve(
          new Response(JSON.stringify(currentPlan), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/action-plans/plan-1/steps/step-1/decide") && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}")) as {
          expected_payload_hash?: string;
        };
        expect(body.expected_payload_hash).toBe(editedHash);
        if (currentPlan) {
          currentPlan = {
            ...currentPlan,
            status: "ready",
            steps: [
              {
                ...currentPlan.steps[0],
                approval_status: "approved",
                status: "approved",
              },
            ],
          };
        }
        return Promise.resolve(
          new Response(JSON.stringify(currentPlan), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/action-plans/plan-1/execute") && init?.method === "POST") {
        savedArtifacts = [
          {
            id: "art-1",
            artifact_type: "unsent_draft",
            title: "Edited Q2 Update",
            body: "Edited draft summary",
            recipient: "lead@example.com",
            channel: "email",
            status: "unsent_review",
            project_id: "proj-12",
            task_id: null,
            source_record_id: null,
            created_at: "2026-12-19T00:00:01Z",
            updated_at: "2026-12-19T00:00:01Z",
          },
        ];
        if (currentPlan) {
          currentPlan = {
            ...currentPlan,
            status: "completed",
            steps: [
              {
                ...currentPlan.steps[0],
                status: "completed",
                result_summary: "Executed 'prepare_unsent_draft' cleanly on unsent_draft:lead@example.com.",
              },
            ],
          };
        }
        return Promise.resolve(
          new Response(JSON.stringify(currentPlan), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/action-plans/plan-2/cancel") && init?.method === "POST") {
        if (plan2) {
          plan2 = {
            ...plan2,
            status: "cancelled",
            cancellation_reason: "Cancelled by user in task execution workspace.",
            rollback_warning: "No prior steps executed; no side effects require rollback.",
            steps: [{ ...plan2.steps[0], status: "cancelled" }],
          };
        }
        return Promise.resolve(
          new Response(JSON.stringify(plan2), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/action-plans")) {
        const list = [currentPlan, plan2].filter(Boolean);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              items: list,
              total: list.length,
              limit: 15,
              offset: 0,
              has_more: false,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Tasks/i }));

    await waitFor(() => {
      expect(
        screen.getByLabelText("Controlled task execution and approval cards"),
      ).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Plan Request"), {
      target: { value: "Draft email to lead@example.com about Q2 launch" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create Controlled Plan/i }));

    await waitFor(() => {
      expect(screen.getByText(/unsent_draft:lead@example\.com/i)).toBeInTheDocument();
      expect(screen.getByText(initialHash)).toBeInTheDocument();
      expect(screen.getAllByText(/local-workspace/i).length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.click(screen.getByRole("button", { name: /Edit Payload/i }));
    fireEvent.change(screen.getByLabelText(/Content \/ Payload JSON/i), {
      target: {
        value: JSON.stringify({
          recipient: "lead@example.com",
          subject: "Edited Q2 Update",
          body: "Edited draft summary",
          channel: "email",
        }),
      },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save & Re-Hash/i }));

    await waitFor(() => {
      expect(screen.getByText(editedHash)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Approve Step/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Execute Ready Steps/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Execute Ready Steps/i }));
    await waitFor(() => {
      expect(screen.getByText(/Unsent Review — Never Sent/i)).toBeInTheDocument();
      expect(screen.getByText("Edited Q2 Update")).toBeInTheDocument();
    });

    // Create a second plan and test cancellation notice
    fireEvent.change(screen.getByLabelText("Plan Request"), {
      target: { value: "Second plan draft email to lead@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create Controlled Plan/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Cancel Plan/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /Cancel Plan/i }));
    await waitFor(() => {
      expect(screen.getByText(/No prior steps executed; no side effects require rollback\./i)).toBeInTheDocument();
    });
  });

  it("supports Phase 15 global search provenance results and v1 diagnostics in Settings", async () => {
    const phase15Status = {
      ...SAMPLE_STATUS,
      version: "1.0.0",
      phase: "phase-15",
      services: {
        ...SAMPLE_STATUS.services,
        database: { status: "reachable", detail: "Schema ready" },
      },
      capabilities: {
        ...SAMPLE_STATUS.capabilities,
        global_search: {
          available: true,
          phase: "Phase 15",
          detail: "Unified search active",
        },
        v1_release: {
          available: true,
          phase: "Phase 15",
          detail: "ATLAS v1 baseline active",
        },
      },
    };

    const fetchMock = vi.fn((url: string) => {
      if (url.endsWith("/api/v1/system/status")) {
        return Promise.resolve(
          new Response(JSON.stringify(phase15Status), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/v1/system/diagnostics")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              version: "1.0.0",
              phase: "phase-15",
              overall_status: "ok",
              chat_model: "qwen3:4b-instruct",
              embed_model: "nomic-embed-text",
              model_installed: true,
              scheduler_enabled: true,
              external_writes_enabled: false,
              local_writes_auto_allowed: false,
              destructive_writes_enabled: false,
              import_location: "data/imports",
              backup_location: "data/backups",
              tool_count: 18,
              components: [
                {
                  name: "FastAPI Backend",
                  status: "ok",
                  detail: "Serving /api/v1 on 127.0.0.1:8000",
                  remediation: null,
                },
                {
                  name: "GitHub",
                  status: "disconnected",
                  detail: "Not connected",
                  remediation: "Connect GitHub in Settings -> Integrations if needed.",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/search")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              query: "Launch",
              source_type: null,
              items: [
                {
                  id: "doc-hit-1",
                  source_type: "document",
                  title: "Atlas Launch Runbook",
                  snippet: "[Page 1] Verify local backups",
                  score: 0.95,
                  observed_at: "2026-12-20T00:00:00Z",
                  provenance: "document://doc-1#chk-1",
                  route_id: "research",
                },
              ],
              total: 1,
              warnings: ["GitHub is disconnected; live GitHub repositories/PRs are not synced."],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/v1/schedules")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({ jobs: [], runs: [], running: false, error: null, notice: "" }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    vi.stubGlobal("fetch", fetchMock);
    render(<App />);

    const searchInput = screen.getByLabelText("Search or jump to a view");
    fireEvent.focus(searchInput);
    fireEvent.change(searchInput, { target: { value: "Launch" } });

    await waitFor(() => {
      expect(screen.getByText("Atlas Launch Runbook")).toBeInTheDocument();
      expect(screen.getByText(/document:\/\/doc-1#chk-1/i)).toBeInTheDocument();
      expect(screen.getByText(/GitHub is disconnected/i)).toBeInTheDocument();
    });

    const primaryNav = screen.getByRole("navigation", { name: "Primary navigation" });
    fireEvent.click(within(primaryNav).getByRole("link", { name: /Settings/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("ATLAS v1 diagnostics")).toBeInTheDocument();
      expect(screen.getByText(/qwen3:4b-instruct \/ nomic-embed-text/i)).toBeInTheDocument();
      expect(screen.getByText(/data\/imports \| data\/backups/i)).toBeInTheDocument();
    });
  });
});
