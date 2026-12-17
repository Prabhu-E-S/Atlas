/**
 * Single typed frontend API client for ATLAS.
 * Enforces configured base URL, request timeouts, AbortController cancellation,
 * SSE stream parsing, and normalized error handling.
 */

export interface FieldError {
  field: string;
  message: string;
}

export interface ApiErrorEnvelope {
  code: string;
  message: string;
  request_id?: string;
  field_errors?: FieldError[];
}

export interface ServiceReachability {
  status: "reachable" | "unavailable" | "not_configured";
  detail: string;
}

export interface CapabilityState {
  available: boolean;
  phase: string;
  detail: string;
}

export interface SystemStatusResponse {
  status: "ok" | "degraded";
  request_id: string;
  app_name: string;
  version: string;
  environment: string;
  phase: string;
  server_time: string;
  services: Record<string, ServiceReachability>;
  capabilities: Record<string, CapabilityState>;
}

export interface SystemStatusResult {
  data: SystemStatusResponse;
  latencyMs: number;
}

export interface ModelHealthStatus {
  status: "reachable" | "unavailable" | "not_configured";
  provider: string;
  model: string;
  model_installed: boolean;
  installed_models: string[];
  detail: string;
}

export interface ProviderCapabilityRecord {
  provider: string;
  model: string;
  endpoint_mode: "local_loopback" | "unconfigured";
  supports_streaming: boolean;
  supports_structured_output: boolean;
  supports_tool_calling: boolean;
  tool_execution_enabled: boolean;
  max_concurrent_requests: number;
  timeout_seconds: number;
  verified: boolean;
  notes: string;
  health: ModelHealthStatus;
}

export interface ChatHistoryItem {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequestPayload {
  conversation_id?: string;
  content: string;
  history?: ChatHistoryItem[];
  options?: {
    max_tokens?: number;
    temperature?: number;
  };
  stream?: boolean;
}

export interface ChatStartEvent {
  request_id: string;
  conversation_id: string;
  model: string;
}

export interface ChatTokenEvent {
  text: string;
}

export interface ChatEndEvent {
  request_id: string;
  conversation_id: string;
  model: string;
  finish_reason: "stop" | "length";
  completion_tokens: number | null;
  duration_ms: number;
}

export interface ChatStreamHandlers {
  onStart?: (event: ChatStartEvent) => void;
  onToken?: (text: string) => void;
  onEnd?: (event: ChatEndEvent) => void;
  onError?: (error: ApiClientError) => void;
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationListResponse {
  items: ConversationSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface PersistedMessageRecord {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  status: "completed" | "incomplete" | "error";
  created_at: string;
  metadata?: {
    model?: string;
    duration_ms?: number;
    completion_tokens?: number | null;
  } | null;
}

export interface ConversationDetailResponse {
  conversation: ConversationSummary;
  messages: PersistedMessageRecord[];
  total_messages: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export class ApiClientError extends Error {
  readonly code: string;
  readonly status: number | null;
  readonly requestId: string | null;
  readonly fieldErrors: FieldError[];
  readonly isTimeout: boolean;
  readonly isNetworkError: boolean;
  readonly isAborted: boolean;

  constructor(params: {
    code: string;
    message: string;
    status?: number | null;
    requestId?: string | null;
    fieldErrors?: FieldError[];
    isTimeout?: boolean;
    isNetworkError?: boolean;
    isAborted?: boolean;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.code = params.code;
    this.status = params.status ?? null;
    this.requestId = params.requestId ?? null;
    this.fieldErrors = params.fieldErrors ?? [];
    this.isTimeout = params.isTimeout ?? false;
    this.isNetworkError = params.isNetworkError ?? false;
    this.isAborted = params.isAborted ?? false;
  }
}

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";
const DEFAULT_TIMEOUT_MS = 8000;
const DEFAULT_CHAT_TIMEOUT_MS = 120000;

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  return (configured || DEFAULT_API_BASE_URL).replace(/\/+$/, "");
}

export interface RequestOptions {
  signal?: AbortSignal;
  timeoutMs?: number;
  headers?: Record<string, string>;
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}

async function parseErrorResponse(response: Response): Promise<ApiClientError> {
  let parsed: ApiErrorEnvelope | null = null;
  try {
    parsed = (await response.json()) as ApiErrorEnvelope;
  } catch {
    parsed = null;
  }

  return new ApiClientError({
    code: parsed?.code || `http_${response.status}`,
    message:
      parsed?.message || `Backend responded with status ${response.status}.`,
    status: response.status,
    requestId:
      parsed?.request_id ?? response.headers.get("X-Request-ID") ?? null,
    fieldErrors: parsed?.field_errors ?? [],
  });
}

async function requestJson<T>(
  path: string,
  options: RequestOptions = {},
): Promise<{ data: T; latencyMs: number }> {
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    controller.abort();
  };

  if (options.signal) {
    if (options.signal.aborted) {
      throw new ApiClientError({
        code: "request_aborted",
        message: "Request was cancelled.",
        isAborted: true,
      });
    }
    options.signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const startedAt = performance.now();

  try {
    const response = await fetch(`${getApiBaseUrl()}${path}`, {
      method: "GET",
      headers: {
        Accept: "application/json",
        ...options.headers,
      },
      signal: controller.signal,
    });

    const latencyMs = Math.max(1, Math.round(performance.now() - startedAt));

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    const data = (await response.json()) as T;
    return { data, latencyMs };
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (timedOut) {
      throw new ApiClientError({
        code: "request_timeout",
        message: `Local backend timed out after ${timeoutMs} ms.`,
        isTimeout: true,
      });
    }
    if (isAbortError(err)) {
      throw new ApiClientError({
        code: "request_aborted",
        message: "Request was cancelled.",
        isAborted: true,
      });
    }
    throw new ApiClientError({
      code: "backend_unreachable",
      message: "Unable to reach the local ATLAS backend API.",
      isNetworkError: true,
    });
  } finally {
    window.clearTimeout(timer);
    if (options.signal) {
      options.signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export async function fetchSystemStatus(
  options: RequestOptions = {},
): Promise<SystemStatusResult> {
  return requestJson<SystemStatusResponse>("/api/v1/system/status", options);
}

export async function fetchModelCapabilities(
  options: RequestOptions = {},
): Promise<ProviderCapabilityRecord> {
  const { data } = await requestJson<ProviderCapabilityRecord>(
    "/api/v1/chat/capabilities",
    options,
  );
  return data;
}

export async function fetchConversations(
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ConversationListResponse> {
  const limit = params.limit ?? 20;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<ConversationListResponse>(
    `/api/v1/conversations?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function fetchConversationDetail(
  conversationId: string,
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ConversationDetailResponse> {
  const limit = params.limit ?? 50;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<ConversationDetailResponse>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function streamChatMessage(
  payload: ChatRequestPayload,
  handlers: ChatStreamHandlers,
  options: RequestOptions = {},
): Promise<void> {
  const timeoutMs = options.timeoutMs ?? DEFAULT_CHAT_TIMEOUT_MS;
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    controller.abort();
  };

  if (options.signal) {
    if (options.signal.aborted) {
      throw new ApiClientError({
        code: "request_aborted",
        message: "Generation cancelled.",
        isAborted: true,
      });
    }
    options.signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null;

  try {
    const response = await fetch(`${getApiBaseUrl()}/api/v1/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...options.headers,
      },
      body: JSON.stringify({ ...payload, stream: true }),
      signal: controller.signal,
    });

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }
    if (!response.body) {
      throw new ApiClientError({
        code: "empty_stream",
        message: "Backend did not return a response stream.",
      });
    }

    reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    const dispatchBlock = (rawBlock: string) => {
      const normalized = rawBlock.replace(/\r\n/g, "\n").trim();
      if (!normalized) return;

      let eventName = "message";
      const dataLines: string[] = [];

      for (const line of normalized.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice("event:".length).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice("data:".length).trimStart());
        }
      }

      if (dataLines.length === 0) return;
      const jsonText = dataLines.join("\n");
      const parsed = JSON.parse(jsonText) as Record<string, unknown>;

      if (eventName === "message_start") {
        handlers.onStart?.(parsed as unknown as ChatStartEvent);
      } else if (eventName === "token") {
        const text = typeof parsed.text === "string" ? parsed.text : "";
        if (text) {
          handlers.onToken?.(text);
        }
      } else if (eventName === "message_end") {
        handlers.onEnd?.(parsed as unknown as ChatEndEvent);
      } else if (eventName === "error") {
        const err = new ApiClientError({
          code: typeof parsed.code === "string" ? parsed.code : "stream_error",
          message:
            typeof parsed.message === "string"
              ? parsed.message
              : "Model stream error.",
          requestId:
            typeof parsed.request_id === "string" ? parsed.request_id : null,
        });
        handlers.onError?.(err);
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIndex = buffer.indexOf("\n\n");
      while (sepIndex !== -1) {
        const block = buffer.slice(0, sepIndex);
        buffer = buffer.slice(sepIndex + 2);
        dispatchBlock(block);
        sepIndex = buffer.indexOf("\n\n");
      }
    }

    buffer += decoder.decode().replace(/\r\n/g, "\n");
    if (buffer.trim()) {
      dispatchBlock(buffer);
    }
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (timedOut) {
      throw new ApiClientError({
        code: "request_timeout",
        message: `Local model timed out after ${Math.round(timeoutMs / 1000)}s.`,
        isTimeout: true,
      });
    }
    if (isAbortError(err)) {
      throw new ApiClientError({
        code: "request_aborted",
        message: "Generation stopped.",
        isAborted: true,
      });
    }
    throw new ApiClientError({
      code: "backend_unreachable",
      message: "Unable to reach the local ATLAS backend API.",
      isNetworkError: true,
    });
  } finally {
    window.clearTimeout(timer);
    if (options.signal) {
      options.signal.removeEventListener("abort", onExternalAbort);
    }
    if (reader) {
      try {
        await reader.cancel();
      } catch {
        // Reader may already be closed or aborted.
      }
    }
  }
}
