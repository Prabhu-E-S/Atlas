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
  use_documents?: boolean;
  document_project_id?: string;
  document_ids?: string[];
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
  citations?: DocumentCitation[];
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
    citations?: DocumentCitation[];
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

export interface DeleteDecisionResponse {
  deleted: boolean;
}

export interface DocumentCapabilityStatus {
  schema_ready: boolean;
  embedding_status: "reachable" | "unavailable" | "not_configured";
  embedding_provider: string;
  embedding_model: string;
  embedding_model_installed: boolean;
  vector_backend: "local_exact_scan" | "pgvector";
  supported_formats: string[];
  max_file_bytes: number;
  detail: string;
}

export interface DocumentSummary {
  id: string;
  title: string;
  original_filename: string;
  file_extension: string;
  mime_type: string;
  project_id?: string | null;
  project_name?: string | null;
  source_record_id?: string | null;
  status: "active" | "archived";
  current_version_id?: string | null;
  version_number: number;
  extraction_status: string;
  embedding_status: string;
  page_count?: number | null;
  chunk_count: number;
  file_size_bytes: number;
  content_hash?: string | null;
  embedding_model?: string | null;
  embedding_dimension?: number | null;
  vector_backend?: string | null;
  imported_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentSummary[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface DocumentChunkPreview {
  chunk_id: string;
  chunk_index: number;
  content: string;
  page_number?: number | null;
  heading?: string | null;
  paragraph_index?: number | null;
  source_location: string;
  has_embedding: boolean;
  embedding_model?: string | null;
  embedding_dimension?: number | null;
  is_stale: boolean;
}

export interface DocumentVersionSummary {
  id: string;
  version_number: number;
  content_hash: string;
  file_size_bytes: number;
  extraction_status: string;
  parse_error?: string | null;
  embedding_status: string;
  page_count?: number | null;
  is_current: boolean;
  imported_at: string;
}

export interface DocumentDetailResponse {
  document: DocumentSummary;
  versions: DocumentVersionSummary[];
  chunks: DocumentChunkPreview[];
  total_chunks: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface DocumentCitation {
  citation_label: string;
  document_id: string;
  document_title: string;
  original_filename: string;
  file_extension: string;
  document_version_id: string;
  chunk_id: string;
  chunk_index: number;
  source_location: string;
  page_number?: number | null;
  heading?: string | null;
  paragraph_index?: number | null;
  excerpt: string;
  score: number;
  semantic_score: number;
  lexical_score: number;
}

export interface DocumentSearchResponse {
  query: string;
  search_mode: "hybrid" | "lexical_only";
  vector_backend: "local_exact_scan" | "pgvector";
  embedding_model?: string | null;
  embedding_dimension?: number | null;
  total_candidates: number;
  warning?: string | null;
  matches: DocumentCitation[];
}

export interface DocumentAskResponse {
  question: string;
  synthesis: string;
  model: string;
  duration_ms: number;
  search_mode: "hybrid" | "lexical_only";
  vector_backend: "local_exact_scan" | "pgvector";
  citations: DocumentCitation[];
  warning?: string | null;
}

export interface DeleteDocumentResponse {
  deleted: boolean;
  document_id: string;
}

export interface HarnessToolPublic {
  name: string;
  description: string;
  permission_class: "read_only" | "local_write" | "external_write" | "destructive";
  timeout_seconds: number;
  max_output_chars: number;
  idempotent: boolean;
  owner: string;
  input_json_schema: Record<string, unknown>;
}

export interface ToolListResponse {
  tools: HarnessToolPublic[];
  external_mutations_enabled: boolean;
}

export interface ApprovalRequestRecord {
  id: string;
  tool_name: string;
  permission_class: "read_only" | "local_write" | "external_write" | "destructive";
  payload_json: Record<string, unknown>;
  payload_hash: string;
  status: "pending" | "approved" | "rejected" | "expired" | "consumed";
  request_id?: string | null;
  graph_thread_id?: string | null;
  requested_by: string;
  reason?: string | null;
  decision_note?: string | null;
  expires_at?: string | null;
  decided_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalListResponse {
  items: ApprovalRequestRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface AuditEventRecord {
  id: string;
  execution_id?: string | null;
  request_id?: string | null;
  graph_thread_id?: string | null;
  event_type: string;
  tool_name?: string | null;
  status: string;
  policy_decision?: string | null;
  summary: string;
  details_json?: Record<string, unknown> | null;
  created_at: string;
}

export interface AuditListResponse {
  items: AuditEventRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export type WorkflowRunStatus =
  | "running"
  | "paused_approval"
  | "completed"
  | "failed"
  | "rejected";

export interface WorkflowEventEntry {
  event_type: string;
  node: string;
  detail: string;
  timestamp: string;
}

export interface AgentFindingRecord {
  claim: string;
  evidence_refs: string[];
  basis: "evidence" | "inference" | "unavailable";
  stance?: string | null;
  entity_ref?: string | null;
}

export interface ProposedActionRecord {
  tool_name: string;
  reason: string;
  arguments: Record<string, unknown>;
  requires_approval: boolean;
}

export interface StructuredAgentOutputRecord {
  agent_name: string;
  summary: string;
  findings: AgentFindingRecord[];
  evidence_refs: string[];
  uncertainties: string[];
  proposed_actions: ProposedActionRecord[];
  errors: string[];
  tools_used: string[];
}

export interface AgentDisagreementRecord {
  topic: string;
  positions: Array<{
    agent_name: string;
    claim: string;
    evidence_refs?: string[];
    basis?: string;
  }>;
  resolution_status: "unresolved";
  summary: string;
}

export interface AgentRunRecord {
  id: string;
  request_id: string;
  conversation_id?: string | null;
  graph_thread_id: string;
  user_request: string;
  intent?: string | null;
  selected_agent?: string | null;
  status: WorkflowRunStatus;
  pending_approval_id?: string | null;
  plan_summary: string[];
  delegated_agents?: string[];
  agent_outputs?: StructuredAgentOutputRecord[];
  disagreements?: AgentDisagreementRecord[];
  workflow_events: WorkflowEventEntry[];
  final_response?: string | null;
  error_code?: string | null;
  step_count: number;
  started_at: string;
  completed_at?: string | null;
  updated_at: string;
}

export interface AgentRunListResponse {
  items: AgentRunRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface WorkflowStreamHandlers {
  onEvent?: (eventName: string, data: Record<string, unknown>) => void;
}

export interface GitHubStatusResponse {
  connected: boolean;
  status: "connected" | "disconnected" | "error" | "stale";
  account_label?: string | null;
  auth_mode: string;
  credential_hint?: string | null;
  credential_backend: string;
  discovered_repo_count: number;
  selected_repo_count: number;
  synced_repo_count: number;
  stale: boolean;
  last_validated_at?: string | null;
  last_synced_at?: string | null;
  last_error?: string | null;
  permissions_guidance: string[];
}

export interface GitHubRepositoryRecord {
  id: string;
  full_name: string;
  repo_external_id: string;
  html_url: string;
  default_branch?: string | null;
  description?: string | null;
  is_private: boolean;
  is_selected: boolean;
  linked_project_id?: string | null;
  linked_project_name?: string | null;
  sync_cursor_updated_at?: string | null;
  last_synced_at?: string | null;
  last_sync_status: "idle" | "ok" | "stale" | "error";
  last_error?: string | null;
  open_issues_count: number;
  open_prs_count: number;
  recent_commits_count: number;
}

export interface GitHubRepositoryListResponse {
  items: GitHubRepositoryRecord[];
  total: number;
  selected_count: number;
}

export interface GitHubSyncRunRecord {
  id: string;
  provider: string;
  repository_full_name?: string | null;
  status: "running" | "completed" | "partial" | "failed" | "rate_limited";
  sync_mode: string;
  items_fetched: number;
  items_upserted: number;
  items_skipped: number;
  cursor_before?: string | null;
  cursor_after?: string | null;
  error_code?: string | null;
  error_detail?: string | null;
  started_at: string;
  completed_at?: string | null;
}

export interface GitHubSyncRunListResponse {
  items: GitHubSyncRunRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface GitHubSyncedObjectSummary {
  object_type: string;
  external_id: string;
  repository_full_name: string;
  title: string;
  html_url?: string | null;
  state?: string | null;
  author?: string | null;
  freshness_status: string;
  provider_updated_at?: string | null;
}

export interface ProjectGitHubActivityResponse {
  project_id: string;
  repositories: GitHubRepositoryRecord[];
  recent_items: GitHubSyncedObjectSummary[];
  last_synced_at?: string | null;
  stale: boolean;
}

export interface EvidenceReference {
  evidence_id: string;
  source_record_id: string;
  source_type: string;
  external_id: string;
  title?: string | null;
  uri?: string | null;
  observed_at: string;
  source_updated_at?: string | null;
  freshness_status: "current" | "stale" | "unavailable";
  excerpt_ref?: string | null;
  extraction_method: "manual" | "provider_sync" | "rule_extracted" | "model_derived";
  confidence?: number | null;
  is_derived: boolean;
  conflict_flag: boolean;
}

export interface EntityReference {
  entity_type: "project" | "person" | "task" | "decision" | "calendar_event" | "source_record";
  id: string;
  title: string;
  status: string;
  summary?: string | null;
  review_status: "clear" | "conflicting" | "needs_review";
  conflict_note?: string | null;
  timestamp?: string | null;
  project_id?: string | null;
  metadata?: Record<string, unknown> | null;
}

export interface RelationshipReference {
  id: string;
  subject_type: string;
  subject_id: string;
  predicate: string;
  object_type: string;
  object_id: string;
  confidence?: number | null;
  created_at: string;
}

export interface ContextWarning {
  code: "conflict" | "stale_evidence" | "unavailable_evidence" | "derived_fact";
  message: string;
  record_type: string;
  record_id: string;
}

export interface ContextPackage {
  query: string;
  entities: EntityReference[];
  relationships: RelationshipReference[];
  evidence: EvidenceReference[];
  warnings: ContextWarning[];
  generated_at: string;
}

export interface ProjectRecord {
  id: string;
  name: string;
  description?: string | null;
  status: "active" | "paused" | "completed" | "archived";
  start_date?: string | null;
  target_date?: string | null;
  review_status: "clear" | "conflicting" | "needs_review";
  conflict_note?: string | null;
  created_at: string;
  updated_at: string;
  task_count: number;
  open_task_count: number;
  evidence: EvidenceReference[];
}

export interface ProjectListResponse {
  items: ProjectRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface CreateProjectPayload {
  name: string;
  description?: string;
  status?: "active" | "paused" | "completed" | "archived";
  target_date?: string;
}

export interface TaskRecord {
  id: string;
  title: string;
  description?: string | null;
  status: "todo" | "in_progress" | "blocked" | "done" | "cancelled";
  priority: "low" | "medium" | "high" | "urgent";
  due_at?: string | null;
  project_id?: string | null;
  project_name?: string | null;
  source_record_id?: string | null;
  review_status: "clear" | "conflicting" | "needs_review";
  conflict_note?: string | null;
  created_at: string;
  updated_at: string;
  evidence: EvidenceReference[];
}

export interface TaskListResponse {
  items: TaskRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface CreateTaskPayload {
  title: string;
  description?: string;
  priority?: "low" | "medium" | "high" | "urgent";
  due_at?: string;
  project_id?: string;
  source_note?: string;
}

export interface UpdateTaskPayload {
  status?: "todo" | "in_progress" | "blocked" | "done" | "cancelled";
  priority?: "low" | "medium" | "high" | "urgent";
}

export interface CreateDecisionPayload {
  title: string;
  decision_text: string;
  project_id?: string;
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
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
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
    const method = options.method ?? "GET";
    const headers: Record<string, string> = {
      Accept: "application/json",
      ...options.headers,
    };
    let encodedBody: BodyInit | undefined;
    if (options.body instanceof FormData) {
      encodedBody = options.body;
    } else if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      encodedBody = JSON.stringify(options.body);
    }

    const response = await fetch(`${getApiBaseUrl()}${path}`, {
      method,
      headers,
      body: encodedBody,
      signal: controller.signal,
    });

    const latencyMs = Math.max(1, Math.round(performance.now() - startedAt));

    if (!response.ok) {
      throw await parseErrorResponse(response);
    }

    if (response.status === 204) {
      return { data: undefined as T, latencyMs };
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

export interface DeleteConversationResponse {
  deleted: boolean;
  conversation_id: string;
}

export async function deleteConversation(
  conversationId: string,
  options: RequestOptions = {},
): Promise<DeleteConversationResponse> {
  const { data } = await requestJson<DeleteConversationResponse>(
    `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
    {
      ...options,
      method: "DELETE",
    },
  );
  return data;
}

export async function fetchProjects(
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ProjectListResponse> {
  const limit = params.limit ?? 25;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<ProjectListResponse>(
    `/api/v1/projects?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function createProject(
  payload: CreateProjectPayload,
  options: RequestOptions = {},
): Promise<ProjectRecord> {
  const { data } = await requestJson<ProjectRecord>("/api/v1/projects", {
    ...options,
    method: "POST",
    body: payload,
  });
  return data;
}

export async function fetchProjectContext(
  projectId: string,
  options: RequestOptions = {},
): Promise<ContextPackage> {
  const { data } = await requestJson<ContextPackage>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/context`,
    options,
  );
  return data;
}

export async function fetchTasks(
  params: {
    project_id?: string;
    status?: string;
    review_status?: string;
    limit?: number;
    offset?: number;
  } = {},
  options: RequestOptions = {},
): Promise<TaskListResponse> {
  const query = new URLSearchParams();
  query.set("limit", String(params.limit ?? 30));
  query.set("offset", String(params.offset ?? 0));
  if (params.project_id) query.set("project_id", params.project_id);
  if (params.status) query.set("status", params.status);
  if (params.review_status) query.set("review_status", params.review_status);

  const { data } = await requestJson<TaskListResponse>(
    `/api/v1/tasks?${query.toString()}`,
    options,
  );
  return data;
}

export async function createTask(
  payload: CreateTaskPayload,
  options: RequestOptions = {},
): Promise<TaskRecord> {
  const { data } = await requestJson<TaskRecord>("/api/v1/tasks", {
    ...options,
    method: "POST",
    body: payload,
  });
  return data;
}

export async function updateTask(
  taskId: string,
  payload: UpdateTaskPayload,
  options: RequestOptions = {},
): Promise<TaskRecord> {
  const { data } = await requestJson<TaskRecord>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}`,
    {
      ...options,
      method: "PATCH",
      body: payload,
    },
  );
  return data;
}

export async function createDecision(
  payload: CreateDecisionPayload,
  options: RequestOptions = {},
): Promise<EntityReference> {
  const { data } = await requestJson<EntityReference>(
    "/api/v1/context/decisions",
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function fetchDocumentCapabilities(
  options: RequestOptions = {},
): Promise<DocumentCapabilityStatus> {
  const { data } = await requestJson<DocumentCapabilityStatus>(
    "/api/v1/documents/capabilities",
    options,
  );
  return data;
}

export async function fetchDocuments(
  params: { project_id?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<DocumentListResponse> {
  const q = new URLSearchParams();
  if (params.project_id) q.set("project_id", params.project_id);
  q.set("limit", String(params.limit ?? 30));
  q.set("offset", String(params.offset ?? 0));
  const { data } = await requestJson<DocumentListResponse>(
    `/api/v1/documents?${q.toString()}`,
    options,
  );
  return data;
}

export async function uploadDocument(
  payload: {
    file: File;
    title?: string;
    project_id?: string;
    document_id?: string;
  },
  options: RequestOptions = {},
): Promise<DocumentDetailResponse> {
  const form = new FormData();
  form.append("file", payload.file);
  if (payload.title) form.append("title", payload.title);
  if (payload.project_id) form.append("project_id", payload.project_id);
  if (payload.document_id) form.append("document_id", payload.document_id);

  const { data } = await requestJson<DocumentDetailResponse>(
    "/api/v1/documents/upload",
    {
      timeoutMs: 120000,
      ...options,
      method: "POST",
      body: form,
    },
  );
  return data;
}

export async function importLocalPath(
  payload: {
    file_path: string;
    title?: string;
    project_id?: string;
    document_id?: string;
  },
  options: RequestOptions = {},
): Promise<DocumentDetailResponse> {
  const { data } = await requestJson<DocumentDetailResponse>(
    "/api/v1/documents/import-path",
    {
      timeoutMs: 120000,
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function fetchDocumentDetail(
  documentId: string,
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<DocumentDetailResponse> {
  const limit = params.limit ?? 50;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<DocumentDetailResponse>(
    `/api/v1/documents/${encodeURIComponent(documentId)}?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function reindexDocument(
  documentId: string,
  options: RequestOptions = {},
): Promise<DocumentDetailResponse> {
  const { data } = await requestJson<DocumentDetailResponse>(
    `/api/v1/documents/${encodeURIComponent(documentId)}/reindex`,
    {
      timeoutMs: 120000,
      ...options,
      method: "POST",
    },
  );
  return data;
}

export async function deleteDocument(
  documentId: string,
  options: RequestOptions = {},
): Promise<DeleteDocumentResponse> {
  const { data } = await requestJson<DeleteDocumentResponse>(
    `/api/v1/documents/${encodeURIComponent(documentId)}`,
    {
      ...options,
      method: "DELETE",
    },
  );
  return data;
}

export async function searchDocuments(
  payload: {
    query: string;
    limit?: number;
    project_id?: string;
    document_ids?: string[];
    file_types?: string[];
  },
  options: RequestOptions = {},
): Promise<DocumentSearchResponse> {
  const { data } = await requestJson<DocumentSearchResponse>(
    "/api/v1/documents/search",
    {
      timeoutMs: 30000,
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function askDocuments(
  payload: {
    question: string;
    limit?: number;
    project_id?: string;
    document_ids?: string[];
  },
  options: RequestOptions = {},
): Promise<DocumentAskResponse> {
  const { data } = await requestJson<DocumentAskResponse>(
    "/api/v1/documents/ask",
    {
      timeoutMs: DEFAULT_CHAT_TIMEOUT_MS,
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function fetchHarnessTools(
  options: RequestOptions = {},
): Promise<ToolListResponse> {
  const { data } = await requestJson<ToolListResponse>(
    "/api/v1/approvals/tools",
    options,
  );
  return data;
}

export async function fetchApprovals(
  params: { status?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ApprovalListResponse> {
  const q = new URLSearchParams();
  if (params.status) q.set("status", params.status);
  q.set("limit", String(params.limit ?? 30));
  q.set("offset", String(params.offset ?? 0));
  const { data } = await requestJson<ApprovalListResponse>(
    `/api/v1/approvals?${q.toString()}`,
    options,
  );
  return data;
}

export async function approveHarnessRequest(
  approvalId: string,
  note?: string,
  options: RequestOptions = {},
): Promise<ApprovalRequestRecord> {
  const { data } = await requestJson<ApprovalRequestRecord>(
    `/api/v1/approvals/${encodeURIComponent(approvalId)}/approve`,
    {
      ...options,
      method: "POST",
      body: note ? { note } : undefined,
    },
  );
  return data;
}

export async function rejectHarnessRequest(
  approvalId: string,
  note?: string,
  options: RequestOptions = {},
): Promise<ApprovalRequestRecord> {
  const { data } = await requestJson<ApprovalRequestRecord>(
    `/api/v1/approvals/${encodeURIComponent(approvalId)}/reject`,
    {
      ...options,
      method: "POST",
      body: note ? { note } : undefined,
    },
  );
  return data;
}

export async function fetchHarnessAudit(
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<AuditListResponse> {
  const limit = params.limit ?? 20;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<AuditListResponse>(
    `/api/v1/approvals/audit?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function fetchWorkflowRuns(
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<AgentRunListResponse> {
  const limit = params.limit ?? 25;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<AgentRunListResponse>(
    `/api/v1/workflows/runs?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function startWorkflowRun(
  payload: { user_request: string; conversation_id?: string; delegated_agents?: string[] },
  options: RequestOptions = {},
): Promise<AgentRunRecord> {
  const { data } = await requestJson<AgentRunRecord>("/api/v1/workflows/runs", {
    timeoutMs: DEFAULT_CHAT_TIMEOUT_MS,
    ...options,
    method: "POST",
    body: { ...payload, stream: false },
  });
  return data;
}

export async function resumeWorkflowRun(
  runId: string,
  payload: { decision: "approved" | "rejected"; note?: string },
  options: RequestOptions = {},
): Promise<AgentRunRecord> {
  const { data } = await requestJson<AgentRunRecord>(
    `/api/v1/workflows/runs/${encodeURIComponent(runId)}/resume`,
    {
      timeoutMs: DEFAULT_CHAT_TIMEOUT_MS,
      ...options,
      method: "POST",
      body: { ...payload, stream: false },
    },
  );
  return data;
}

export async function streamWorkflowRun(
  payload: { user_request: string; conversation_id?: string; delegated_agents?: string[] },
  handlers: WorkflowStreamHandlers,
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
        message: "Workflow stream cancelled.",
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
    const response = await fetch(`${getApiBaseUrl()}/api/v1/workflows/runs`, {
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
        message: "Backend did not return workflow stream.",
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
      const parsed = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
      handlers.onEvent?.(eventName, parsed);
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let sep = buffer.indexOf("\n\n");
      while (sep !== -1) {
        dispatchBlock(buffer.slice(0, sep));
        buffer = buffer.slice(sep + 2);
        sep = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode().replace(/\r\n/g, "\n");
    if (buffer.trim()) dispatchBlock(buffer);
  } catch (err) {
    if (err instanceof ApiClientError) throw err;
    if (timedOut) {
      throw new ApiClientError({
        code: "request_timeout",
        message: `Workflow timed out after ${Math.round(timeoutMs / 1000)}s.`,
        isTimeout: true,
      });
    }
    if (isAbortError(err)) {
      throw new ApiClientError({
        code: "request_aborted",
        message: "Workflow stream cancelled.",
        isAborted: true,
      });
    }
    throw new ApiClientError({
      code: "backend_unreachable",
      message: "Unable to reach ATLAS workflow endpoint.",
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
        // Closed
      }
    }
  }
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

export async function fetchGitHubStatus(
  options: RequestOptions = {},
): Promise<GitHubStatusResponse> {
  const { data } = await requestJson<GitHubStatusResponse>(
    "/api/v1/integrations/github/status",
    options,
  );
  return data;
}

export async function connectGitHubToken(
  personalAccessToken: string,
  options: RequestOptions = {},
): Promise<GitHubStatusResponse> {
  const { data } = await requestJson<GitHubStatusResponse>(
    "/api/v1/integrations/github/connect",
    {
      timeoutMs: 25000,
      ...options,
      method: "POST",
      body: { personal_access_token: personalAccessToken },
    },
  );
  return data;
}

export async function disconnectGitHub(
  options: RequestOptions = {},
): Promise<GitHubStatusResponse> {
  const { data } = await requestJson<GitHubStatusResponse>(
    "/api/v1/integrations/github/disconnect",
    {
      ...options,
      method: "POST",
    },
  );
  return data;
}

export async function fetchGitHubRepositories(
  params: { selectedOnly?: boolean } = {},
  options: RequestOptions = {},
): Promise<GitHubRepositoryListResponse> {
  const q = params.selectedOnly ? "?selected_only=true" : "";
  const { data } = await requestJson<GitHubRepositoryListResponse>(
    `/api/v1/integrations/github/repositories${q}`,
    options,
  );
  return data;
}

export async function saveGitHubRepositorySelection(
  items: Array<{
    repository_id: string;
    is_selected: boolean;
    linked_project_id?: string | null;
    create_project_name?: string | null;
  }>,
  options: RequestOptions = {},
): Promise<GitHubRepositoryListResponse> {
  const { data } = await requestJson<GitHubRepositoryListResponse>(
    "/api/v1/integrations/github/repositories/selection",
    {
      ...options,
      method: "PUT",
      body: { items },
    },
  );
  return data;
}

export async function syncGitHubRepositories(
  repositoryIds: string[] = [],
  options: RequestOptions = {},
): Promise<GitHubSyncRunRecord[]> {
  const { data } = await requestJson<GitHubSyncRunRecord[]>(
    "/api/v1/integrations/github/sync",
    {
      timeoutMs: 45000,
      ...options,
      method: "POST",
      body: { repository_ids: repositoryIds },
    },
  );
  return data;
}

export async function fetchGitHubSyncRuns(
  params: { limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<GitHubSyncRunListResponse> {
  const limit = params.limit ?? 15;
  const offset = params.offset ?? 0;
  const { data } = await requestJson<GitHubSyncRunListResponse>(
    `/api/v1/integrations/github/sync-runs?limit=${limit}&offset=${offset}`,
    options,
  );
  return data;
}

export async function fetchProjectGitHubActivity(
  projectId: string,
  options: RequestOptions = {},
): Promise<ProjectGitHubActivityResponse> {
  const { data } = await requestJson<ProjectGitHubActivityResponse>(
    `/api/v1/integrations/github/projects/${encodeURIComponent(projectId)}/activity`,
    options,
  );
  return data;
}

export interface GoogleStatusResponse {
  connected: boolean;
  status: "connected" | "disconnected" | "error" | "stale";
  client_configured: boolean;
  client_id_hint?: string | null;
  redirect_uri?: string | null;
  account_email?: string | null;
  auth_mode: string;
  credential_hint?: string | null;
  credential_backend: string;
  granted_scopes: string[];
  token_expires_at?: string | null;
  gmail_cursor_present: boolean;
  calendar_cursor_present: boolean;
  synced_email_count: number;
  synced_event_count: number;
  pending_proposed_task_count: number;
  stale: boolean;
  last_validated_at?: string | null;
  last_synced_at?: string | null;
  last_error?: string | null;
  permissions_guidance: string[];
}

export interface GoogleOAuthStartResponse {
  authorization_url: string;
  state: string;
  redirect_uri: string;
  scopes: string[];
  code_challenge_method: "S256";
  expires_at: string;
}

export interface GoogleEmailMessageRecord {
  source_record_id: string;
  external_id: string;
  thread_id?: string | null;
  subject: string;
  sender: string;
  recipients: string[];
  received_at?: string | null;
  snippet: string;
  body_excerpt: string;
  labels: string[];
  has_attachments: boolean;
  is_unread: boolean;
  linked_project_id?: string | null;
  linked_project_name?: string | null;
  suggested_project_id?: string | null;
  suggested_project_name?: string | null;
  match_reason?: string | null;
  html_url?: string | null;
  freshness_status: string;
}

export interface GoogleEmailListResponse {
  items: GoogleEmailMessageRecord[];
  total: number;
  pending_proposed_count: number;
}

export interface ProposedTaskRecord {
  id: string;
  source_record_id: string;
  message_external_id: string;
  subject: string;
  proposed_title: string;
  proposed_description?: string | null;
  suggested_due_at?: string | null;
  suggested_priority: "low" | "medium" | "high" | "urgent";
  suggested_project_id?: string | null;
  suggested_project_name?: string | null;
  match_reason?: string | null;
  confidence: number;
  extraction_method: string;
  evidence_excerpt: string;
  status: "pending" | "confirmed" | "dismissed";
  confirmed_task_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProposedTaskListResponse {
  items: ProposedTaskRecord[];
  total: number;
  pending_count: number;
}

export interface GoogleCalendarEventRecord {
  id: string;
  source_record_id?: string | null;
  external_id: string;
  title: string;
  description?: string | null;
  start_at: string;
  end_at: string;
  timezone?: string | null;
  is_all_day: boolean;
  location?: string | null;
  html_url?: string | null;
  recurrence_rule?: string | null;
  status: string;
  attendees: string[];
  linked_project_id?: string | null;
  linked_project_name?: string | null;
  suggested_project_id?: string | null;
  suggested_project_name?: string | null;
  match_reason?: string | null;
  has_conflict: boolean;
  conflict_event_ids: string[];
}

export interface GoogleCalendarEventListResponse {
  items: GoogleCalendarEventRecord[];
  total: number;
  conflict_count: number;
}

export interface GoogleSyncRunRecord {
  id: string;
  provider: string;
  sync_scope?: string | null;
  status: "running" | "completed" | "partial" | "failed" | "rate_limited";
  sync_mode: string;
  items_fetched: number;
  items_upserted: number;
  items_skipped: number;
  items_removed?: number;
  proposed_tasks_created: number;
  error_code?: string | null;
  error_detail?: string | null;
  started_at: string;
  completed_at?: string | null;
}

export interface GoogleSyncExecutionResponse {
  status: GoogleStatusResponse;
  runs: GoogleSyncRunRecord[];
  proposed_tasks_created: number;
  warnings: string[];
  details: Record<string, unknown>;
}

export async function fetchGoogleStatus(
  options: RequestOptions = {},
): Promise<GoogleStatusResponse> {
  const { data } = await requestJson<GoogleStatusResponse>(
    "/api/v1/integrations/google/status",
    options,
  );
  return data;
}

export async function saveGoogleClientConfig(
  payload: { client_id: string; client_secret?: string; redirect_uri?: string },
  options: RequestOptions = {},
): Promise<GoogleStatusResponse> {
  const { data } = await requestJson<GoogleStatusResponse>(
    "/api/v1/integrations/google/config",
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function startGoogleOAuth(
  payload: { scopes?: string[]; redirect_uri?: string } = {},
  options: RequestOptions = {},
): Promise<GoogleOAuthStartResponse> {
  const { data } = await requestJson<GoogleOAuthStartResponse>(
    "/api/v1/integrations/google/oauth/start",
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function finishGoogleOAuthCallback(
  payload: { code: string; state: string; redirect_uri?: string },
  options: RequestOptions = {},
): Promise<GoogleStatusResponse> {
  const { data } = await requestJson<GoogleStatusResponse>(
    "/api/v1/integrations/google/oauth/callback",
    {
      timeoutMs: 25000,
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function disconnectGoogle(
  clearClientConfig = false,
  options: RequestOptions = {},
): Promise<GoogleStatusResponse> {
  const { data } = await requestJson<GoogleStatusResponse>(
    "/api/v1/integrations/google/disconnect",
    {
      ...options,
      method: "POST",
      body: { clear_client_config: clearClientConfig },
    },
  );
  return data;
}

export async function syncGoogleSources(
  payload: {
    sync_gmail?: boolean;
    sync_calendar?: boolean;
    full_resync?: boolean;
    max_messages?: number;
  } = {},
  options: RequestOptions = {},
): Promise<GoogleSyncExecutionResponse> {
  const { data } = await requestJson<GoogleSyncExecutionResponse>(
    "/api/v1/integrations/google/sync",
    {
      timeoutMs: 45000,
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function fetchGoogleMessages(
  params: { project_id?: string; query?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<GoogleEmailListResponse> {
  const qs = new URLSearchParams();
  if (params.project_id) qs.set("project_id", params.project_id);
  if (params.query) qs.set("query", params.query);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const { data } = await requestJson<GoogleEmailListResponse>(
    `/api/v1/integrations/google/messages${suffix}`,
    options,
  );
  return data;
}

export async function linkGoogleEmailToProject(
  sourceRecordId: string,
  projectId: string | null,
  options: RequestOptions = {},
): Promise<GoogleEmailMessageRecord> {
  const { data } = await requestJson<GoogleEmailMessageRecord>(
    `/api/v1/integrations/google/messages/${encodeURIComponent(sourceRecordId)}/project`,
    {
      ...options,
      method: "PUT",
      body: { project_id: projectId },
    },
  );
  return data;
}

export async function fetchProposedTasks(
  params: { status_filter?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ProposedTaskListResponse> {
  const qs = new URLSearchParams();
  if (params.status_filter) qs.set("status_filter", params.status_filter);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const { data } = await requestJson<ProposedTaskListResponse>(
    `/api/v1/integrations/google/proposed-tasks${suffix}`,
    options,
  );
  return data;
}

export async function confirmProposedTask(
  proposedTaskId: string,
  payload: {
    title?: string;
    description?: string;
    priority?: "low" | "medium" | "high" | "urgent";
    due_at?: string;
    project_id?: string | null;
  } = {},
  options: RequestOptions = {},
): Promise<ProposedTaskRecord> {
  const { data } = await requestJson<ProposedTaskRecord>(
    `/api/v1/integrations/google/proposed-tasks/${encodeURIComponent(proposedTaskId)}/confirm`,
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function dismissProposedTask(
  proposedTaskId: string,
  options: RequestOptions = {},
): Promise<ProposedTaskRecord> {
  const { data } = await requestJson<ProposedTaskRecord>(
    `/api/v1/integrations/google/proposed-tasks/${encodeURIComponent(proposedTaskId)}/dismiss`,
    {
      ...options,
      method: "POST",
    },
  );
  return data;
}

export async function fetchGoogleCalendarEvents(
  params: {
    start_after?: string;
    end_before?: string;
    project_id?: string;
    include_cancelled?: boolean;
    limit?: number;
  } = {},
  options: RequestOptions = {},
): Promise<GoogleCalendarEventListResponse> {
  const qs = new URLSearchParams();
  if (params.start_after) qs.set("start_after", params.start_after);
  if (params.end_before) qs.set("end_before", params.end_before);
  if (params.project_id) qs.set("project_id", params.project_id);
  if (params.include_cancelled !== undefined) {
    qs.set("include_cancelled", String(params.include_cancelled));
  }
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const { data } = await requestJson<GoogleCalendarEventListResponse>(
    `/api/v1/integrations/google/calendar/events${suffix}`,
    options,
  );
  return data;
}

export async function linkGoogleEventToProject(
  eventId: string,
  projectId: string | null,
  options: RequestOptions = {},
): Promise<GoogleCalendarEventRecord> {
  const { data } = await requestJson<GoogleCalendarEventRecord>(
    `/api/v1/integrations/google/calendar/events/${encodeURIComponent(eventId)}/project`,
    {
      ...options,
      method: "PUT",
      body: { project_id: projectId },
    },
  );
  return data;
}

export type ActionRiskClass =
  | "read_only"
  | "local_reversible"
  | "external_write"
  | "destructive";

export type ActionPlanStatus =
  | "draft"
  | "awaiting_approval"
  | "ready"
  | "running"
  | "completed"
  | "partial"
  | "failed"
  | "cancelled"
  | "outcome_unknown";

export type ActionStepStatus =
  | "pending"
  | "awaiting_approval"
  | "approved"
  | "rejected"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "outcome_unknown"
  | "reconciled";

export interface ActionProposalInput {
  action_type: string;
  tool_name?: string | null;
  target: string;
  arguments: Record<string, unknown>;
  prerequisites?: string[];
  expected_effects: string;
  account_label?: string | null;
  evidence_refs?: string[];
}

export interface ActionStepRecord {
  id: string;
  plan_id: string;
  step_index: number;
  action_type: string;
  tool_name: string;
  target: string;
  arguments: Record<string, unknown>;
  payload_hash: string;
  risk_class: ActionRiskClass;
  prerequisites: string[];
  expected_effects: string;
  idempotency_key: string;
  account_label: string | null;
  reversible: boolean;
  status: ActionStepStatus;
  approval_id: string | null;
  approval_status: string | null;
  approval_expires_at: string | null;
  execution_id: string | null;
  result_summary: string | null;
  result_data: Record<string, unknown> | null;
  error_code: string | null;
  evidence_refs: string[];
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ActionPlanRecord {
  id: string;
  title: string;
  user_request: string;
  summary: string;
  status: ActionPlanStatus;
  source_context_refs: string[];
  untrusted_input_present: boolean;
  project_id: string | null;
  cancellation_reason: string | null;
  rollback_warning: string | null;
  steps: ActionStepRecord[];
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  cancelled_at: string | null;
}

export interface ActionPlanListResponse {
  items: ActionPlanRecord[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface CreateActionPlanPayload {
  user_request: string;
  title?: string | null;
  project_id?: string | null;
  source_context_refs?: string[];
  untrusted_input_present?: boolean;
  proposals?: ActionProposalInput[];
}

export interface UpdateActionStepPayload {
  arguments: Record<string, unknown>;
  target?: string | null;
  expected_effects?: string | null;
}

export interface StepApprovalDecisionPayload {
  decision: "approve" | "reject";
  expected_payload_hash?: string | null;
  note?: string | null;
}

export interface ExecuteActionPlanPayload {
  step_id?: string | null;
  allow_configured_local_writes?: boolean;
}

export interface ReconcileActionStepPayload {
  resolved_status: "completed" | "failed";
  note?: string | null;
  provider_ref?: string | null;
}

export interface CancelActionPlanPayload {
  reason?: string | null;
}

export interface LocalActionArtifactRecord {
  id: string;
  artifact_type: "local_note" | "unsent_draft";
  title: string;
  body: string;
  recipient: string | null;
  channel: string | null;
  status: "saved" | "unsent_review" | "discarded";
  project_id: string | null;
  task_id: string | null;
  source_record_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface LocalActionArtifactListResponse {
  items: LocalActionArtifactRecord[];
  total: number;
}

export async function fetchActionPlans(
  params: { status?: string; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<ActionPlanListResponse> {
  const qs = new URLSearchParams();
  if (params.status) qs.set("status", params.status);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const { data } = await requestJson<ActionPlanListResponse>(
    `/api/v1/action-plans${suffix}`,
    options,
  );
  return data;
}

export async function createActionPlan(
  payload: CreateActionPlanPayload,
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>("/api/v1/action-plans", {
    ...options,
    method: "POST",
    body: payload,
  });
  return data;
}

export async function fetchLocalArtifacts(
  params: { artifact_type?: "local_note" | "unsent_draft"; limit?: number; offset?: number } = {},
  options: RequestOptions = {},
): Promise<LocalActionArtifactListResponse> {
  const qs = new URLSearchParams();
  if (params.artifact_type) qs.set("artifact_type", params.artifact_type);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const { data } = await requestJson<LocalActionArtifactListResponse>(
    `/api/v1/action-plans/artifacts${suffix}`,
    options,
  );
  return data;
}

export async function editActionStep(
  planId: string,
  stepId: string,
  payload: UpdateActionStepPayload,
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>(
    `/api/v1/action-plans/${encodeURIComponent(planId)}/steps/${encodeURIComponent(stepId)}`,
    {
      ...options,
      method: "PATCH",
      body: payload,
    },
  );
  return data;
}

export async function decideActionStep(
  planId: string,
  stepId: string,
  payload: StepApprovalDecisionPayload,
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>(
    `/api/v1/action-plans/${encodeURIComponent(planId)}/steps/${encodeURIComponent(stepId)}/decide`,
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function executeActionPlan(
  planId: string,
  payload: ExecuteActionPlanPayload = {},
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>(
    `/api/v1/action-plans/${encodeURIComponent(planId)}/execute`,
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function reconcileActionStep(
  planId: string,
  stepId: string,
  payload: ReconcileActionStepPayload,
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>(
    `/api/v1/action-plans/${encodeURIComponent(planId)}/steps/${encodeURIComponent(stepId)}/reconcile`,
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export async function cancelActionPlan(
  planId: string,
  payload: CancelActionPlanPayload = {},
  options: RequestOptions = {},
): Promise<ActionPlanRecord> {
  const { data } = await requestJson<ActionPlanRecord>(
    `/api/v1/action-plans/${encodeURIComponent(planId)}/cancel`,
    {
      ...options,
      method: "POST",
      body: payload,
    },
  );
  return data;
}

export interface ScheduleRecord {
  id: string; job_type: string; schedule_expression: string; timezone: string;
  enabled: boolean; next_run_at: string | null;
}
export interface ScheduledRun {
  id: string; job_id: string; status: string; attempt_count: number;
  last_error: string | null; created_at: string; next_attempt_at: string | null;
  result: { generated_at?: string; sections?: Array<{title: string; items: Array<{
    title: string; summary: string; source_refs: string[]}>}>;
    entries?: Array<{title: string; status: string; source_refs: string[]}> } | null;
}
export interface ScheduleState {
  jobs: ScheduleRecord[]; runs: ScheduledRun[]; running: boolean; error: string | null; notice: string;
}
export async function fetchSchedules(options: RequestOptions = {}): Promise<ScheduleState> {
  return (await requestJson<ScheduleState>("/api/v1/schedules", options)).data;
}
export async function saveSchedule(payload: Partial<ScheduleRecord>, id?: string) {
  return (await requestJson<ScheduleRecord>(`/api/v1/schedules${id ? `/${id}` : ""}`,
    {method: id ? "PATCH" : "POST", body: payload})).data;
}
export async function runSchedule(id: string) {
  return (await requestJson<ScheduledRun>(`/api/v1/schedules/${id}/run`, {method: "POST"})).data;
}

export type SearchSourceType =
  | "project"
  | "task"
  | "decision"
  | "calendar_event"
  | "email"
  | "github"
  | "document";

export interface GlobalSearchHit {
  id: string;
  source_type: SearchSourceType;
  title: string;
  snippet: string;
  score: number;
  observed_at: string | null;
  provenance: string;
  route_id: "projects" | "tasks" | "calendar" | "inbox" | "research";
}

export interface GlobalSearchResponse {
  query: string;
  source_type: string | null;
  items: GlobalSearchHit[];
  total: number;
  warnings: string[];
}

export async function fetchGlobalSearch(
  params: { q: string; source_type?: SearchSourceType; limit?: number },
  options: RequestOptions = {},
): Promise<GlobalSearchResponse> {
  const qs = new URLSearchParams({ q: params.q });
  if (params.source_type) qs.set("source_type", params.source_type);
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  const { data } = await requestJson<GlobalSearchResponse>(
    `/api/v1/search?${qs.toString()}`,
    options,
  );
  return data;
}

export interface DiagnosticComponent {
  name: string;
  status: "ok" | "degraded" | "disconnected" | "disabled";
  detail: string;
  remediation: string | null;
}

export interface SystemDiagnosticsResponse {
  version: string;
  phase: string;
  overall_status: "ok" | "degraded";
  chat_model: string;
  embed_model: string;
  model_installed: boolean;
  scheduler_enabled: boolean;
  external_writes_enabled: boolean;
  local_writes_auto_allowed: boolean;
  destructive_writes_enabled: boolean;
  import_location: string;
  backup_location: string;
  tool_count: number;
  components: DiagnosticComponent[];
}

export async function fetchSystemDiagnostics(
  options: RequestOptions = {},
): Promise<SystemDiagnosticsResponse> {
  const { data } = await requestJson<SystemDiagnosticsResponse>(
    "/api/v1/system/diagnostics",
    options,
  );
  return data;
}
