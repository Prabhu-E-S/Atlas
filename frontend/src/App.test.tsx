import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type {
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
    expect(screen.getByText(/Not Implemented Yet/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Back to Overview/i }));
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
});
