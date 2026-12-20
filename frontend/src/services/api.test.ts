import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClientError, fetchSystemStatus, saveSchedule, streamChatMessage } from "./api";

describe("API client", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("parses valid /api/v1/system/status payload and latency", async () => {
    const mockResponse = {
      status: "ok",
      request_id: "req-12345678",
      app_name: "ATLAS",
      version: "0.1.0",
      environment: "test",
      phase: "phase-02",
      server_time: "2026-12-17T12:00:00Z",
      services: {
        backend_api: { status: "reachable", detail: "OK" },
      },
      capabilities: {
        system_status: { available: true, phase: "Phase 02", detail: "Active" },
      },
    };

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify(mockResponse), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    const result = await fetchSystemStatus();
    expect(result.data.app_name).toBe("ATLAS");
    expect(result.data.request_id).toBe("req-12345678");
    expect(result.latencyMs).toBeGreaterThanOrEqual(1);
  });

  it("normalizes structured backend ErrorResponse envelopes", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            code: "service_unavailable",
            message: "Database not ready.",
            request_id: "req-err-999",
          }),
          {
            status: 503,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    await expect(fetchSystemStatus()).rejects.toMatchObject({
      name: "ApiClientError",
      code: "service_unavailable",
      message: "Database not ready.",
      status: 503,
      requestId: "req-err-999",
    });
  });

  it("normalizes offline network errors without throwing raw exceptions", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );

    await expect(fetchSystemStatus()).rejects.toMatchObject({
      code: "backend_unreachable",
      isNetworkError: true,
    });
  });

  it("supports caller AbortController cancellation", async () => {
    const controller = new AbortController();
    controller.abort();

    await expect(
      fetchSystemStatus({ signal: controller.signal }),
    ).rejects.toBeInstanceOf(ApiClientError);

    await expect(
      fetchSystemStatus({ signal: controller.signal }),
    ).rejects.toMatchObject({
      code: "request_aborted",
      isAborted: true,
    });
  });

  it("enforces request timeout via AbortController", async () => {
    vi.useFakeTimers();

    vi.stubGlobal(
      "fetch",
      vi.fn((_url: string, init?: RequestInit) => {
        return new Promise((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      }),
    );

    const pending = fetchSystemStatus({ timeoutMs: 250 });
    const expectation = expect(pending).rejects.toMatchObject({
      code: "request_timeout",
      isTimeout: true,
    });
    await vi.advanceTimersByTimeAsync(300);
    await expectation;
  });

  it("parses split SSE chunks without dropping or duplicating tokens", async () => {
    const encoder = new TextEncoder();
    const chunks = [
      'event: message_start\ndata: {"request_id":"r1","conversation_id":"c1","model":"qwen3:4b-instruct"}\n\nevent: token\nda',
      'ta: {"text":"Hello "}\n\nevent: token\ndata: {"text":"world"}\n\nevent: message_end\ndata: {"request_id":"r1","conversation_id":"c1","model":"qwen3:4b-instruct","finish_reason":"stop","completion_tokens":2,"duration_ms":42}\n\n',
    ];

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const c of chunks) {
          controller.enqueue(encoder.encode(c));
        }
        controller.close();
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(stream, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        }),
      ),
    );

    const tokens: string[] = [];
    let endedModel = "";

    await streamChatMessage(
      { content: "Hi" },
      {
        onToken: (text) => tokens.push(text),
        onEnd: (ev) => {
          endedModel = ev.model;
        },
      },
    );

    expect(tokens).toEqual(["Hello ", "world"]);
    expect(endedModel).toBe("qwen3:4b-instruct");
  });

  it("handles 429 model_busy error envelope cleanly during chat", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            code: "model_busy",
            message: "Local model is busy.",
            request_id: "req-busy-1",
          }),
          {
            status: 429,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    await expect(
      streamChatMessage({ content: "Hi" }, {}),
    ).rejects.toMatchObject({
      code: "model_busy",
      status: 429,
      requestId: "req-busy-1",
    });
  });
});


it("encodes a schedule as an object once", async () => {
 const payload = {job_type: "daily_briefing", schedule_expression: "0 9 * * *"};
 const mock = vi.fn().mockResolvedValue(new Response(JSON.stringify({id: "one", ...payload})));
 vi.stubGlobal("fetch", mock);
 await saveSchedule(payload);
 expect(JSON.parse(mock.mock.calls[0][1].body)).toEqual(payload);
 vi.unstubAllGlobals();
});
