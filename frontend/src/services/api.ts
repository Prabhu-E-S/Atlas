/**
 * Single typed frontend API client for ATLAS.
 * Enforces configured base URL, request timeouts, AbortController cancellation,
 * and normalized Phase 02 error handling.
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
      let parsed: ApiErrorEnvelope | null = null;
      try {
        parsed = (await response.json()) as ApiErrorEnvelope;
      } catch {
        parsed = null;
      }

      throw new ApiClientError({
        code: parsed?.code || `http_${response.status}`,
        message:
          parsed?.message || `Backend responded with status ${response.status}.`,
        status: response.status,
        requestId:
          parsed?.request_id ?? response.headers.get("X-Request-ID") ?? null,
        fieldErrors: parsed?.field_errors ?? [],
      });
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

