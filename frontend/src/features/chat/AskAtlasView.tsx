import { ArrowCounterClockwise } from "@phosphor-icons/react/dist/icons/ArrowCounterClockwise";
import { BookOpen } from "@phosphor-icons/react/dist/icons/BookOpen";
import { Cpu } from "@phosphor-icons/react/dist/icons/Cpu";
import { PaperPlaneRight } from "@phosphor-icons/react/dist/icons/PaperPlaneRight";
import { Plus } from "@phosphor-icons/react/dist/icons/Plus";
import { StopCircle } from "@phosphor-icons/react/dist/icons/StopCircle";
import { Trash } from "@phosphor-icons/react/dist/icons/Trash";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiClientError,
  deleteConversation,
  fetchConversationDetail,
  fetchConversations,
  fetchModelCapabilities,
  streamChatMessage,
  type ChatHistoryItem,
  type ConversationSummary,
  type DocumentCitation,
  type ProviderCapabilityRecord,
} from "../../services/api";

interface TranscriptMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "streaming" | "stopped" | "incomplete" | "error";
  model?: string;
  durationMs?: number;
  tokens?: number | null;
  citations?: DocumentCitation[];
}

const MAX_INPUT_CHARS = 8000;
const CONVERSATION_PAGE_SIZE = 20;

const STARTER_PROMPTS = [
  "Summarize the core design of a local-first assistant.",
  "List 3 benefits of keeping AI inference on loopback.",
  "Return a 3-item JSON checklist with id and task.",
];

export function AskAtlasView() {
  const [capabilities, setCapabilities] =
    useState<ProviderCapabilityRecord | null>(null);
  const [capError, setCapError] = useState<string | null>(null);

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [hasMoreConversations, setHasMoreConversations] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyNotice, setHistoryNotice] = useState<string | null>(null);
  const [persistenceActive, setPersistenceActive] = useState(false);

  const [messages, setMessages] = useState<TranscriptMessage[]>([]);
  const [loadingThread, setLoadingThread] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [useDocuments, setUseDocuments] = useState(false);
  const [draft, setDraft] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | undefined>(
    undefined,
  );

  const abortControllerRef = useRef<AbortController | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);

  const loadCapabilities = useCallback(async (signal?: AbortSignal) => {
    try {
      setCapError(null);
      const record = await fetchModelCapabilities({ signal });
      setCapabilities(record);
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setCapError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to check local model status.",
      );
    }
  }, []);

  const loadConversationList = useCallback(
    async (offset = 0, append = false, signal?: AbortSignal) => {
      if (!append) setHistoryLoading(true);
      try {
        const res = await fetchConversations(
          { limit: CONVERSATION_PAGE_SIZE, offset },
          { signal },
        );
        setPersistenceActive(true);
        setHistoryNotice(null);
        setHasMoreConversations(res.has_more);
        setConversations((prev) =>
          append ? [...prev, ...res.items] : res.items,
        );
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setPersistenceActive(false);
        setHistoryNotice(
          err instanceof ApiClientError
            ? err.message
            : "Conversation history unavailable.",
        );
      } finally {
        setHistoryLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadCapabilities(controller.signal);
    void loadConversationList(0, false, controller.signal);
    return () => controller.abort();
  }, [loadCapabilities, loadConversationList]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView?.({ behavior: "auto" });
  }, [messages]);

  const handleSelectConversation = async (id: string) => {
    if (isStreaming || id === conversationId) return;
    setLoadingThread(true);
    setStreamError(null);
    try {
      const detail = await fetchConversationDetail(id, { limit: 100, offset: 0 });
      setConversationId(detail.conversation.id);
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          status: m.status === "completed" ? "complete" : m.status,
          model: m.metadata?.model,
          durationMs: m.metadata?.duration_ms,
          tokens: m.metadata?.completion_tokens,
          citations: m.metadata?.citations,
        })),
      );
    } catch (err) {
      setStreamError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Failed to load conversation.",
      );
    } finally {
      setLoadingThread(false);
    }
  };

  const handleStop = () => {
    abortControllerRef.current?.abort();
  };

  const handleNewChat = () => {
    if (isStreaming) return;
    setMessages([]);
    setStreamError(null);
    setConversationId(undefined);
  };

  const handleDeleteConversation = async (id: string) => {
    if (isStreaming || loadingThread || deletingId) return;
    setDeletingId(id);
    setStreamError(null);
    try {
      await deleteConversation(id);
      setConversations((prev) => prev.filter((item) => item.id !== id));
      if (conversationId === id) {
        setConversationId(undefined);
        setMessages([]);
      }
    } catch (err) {
      setStreamError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Failed to delete conversation.",
      );
    } finally {
      setDeletingId(null);
    }
  };

  const sendMessage = async (rawText?: string) => {
    const text = (rawText ?? draft).trim();
    if (!text || isStreaming) return;
    if (text.length > MAX_INPUT_CHARS) {
      setStreamError(`Message exceeds ${MAX_INPUT_CHARS} characters.`);
      return;
    }

    const history: ChatHistoryItem[] = messages
      .filter((m) => m.status === "complete" && m.content.trim().length > 0)
      .slice(-12)
      .map((m) => ({ role: m.role, content: m.content }));

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now() + 1}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: text, status: "complete" },
      {
        id: assistantMsgId,
        role: "assistant",
        content: "",
        status: "streaming",
        model: capabilities?.model,
      },
    ]);

    if (!rawText) {
      setDraft("");
    }
    setStreamError(null);
    setIsStreaming(true);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    let streamFailed = false;

    try {
      await streamChatMessage(
        {
          conversation_id: conversationId,
          content: text,
          history,
          use_documents: useDocuments,
        },
        {
          onStart: (ev) => {
            setConversationId(ev.conversation_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, model: ev.model } : m,
              ),
            );
          },
          onToken: (delta) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, content: m.content + delta }
                  : m,
              ),
            );
          },
          onEnd: (ev) => {
            setConversationId(ev.conversation_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? {
                      ...m,
                      status: "complete",
                      model: ev.model,
                      durationMs: ev.duration_ms,
                      tokens: ev.completion_tokens,
                      citations: ev.citations,
                    }
                  : m,
              ),
            );
          },
          onError: (err) => {
            streamFailed = true;
            setStreamError(`${err.message} (${err.code})`);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, status: "error" } : m,
              ),
            );
          },
        },
        { signal: controller.signal },
      );

      if (!streamFailed) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId && m.status === "streaming"
              ? { ...m, status: "complete" }
              : m,
          ),
        );
      }
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, status: "stopped" } : m,
          ),
        );
      } else {
        const message =
          err instanceof ApiClientError
            ? `${err.message} (${err.code})`
            : "Local inference failed.";
        setStreamError(message);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantMsgId ? { ...m, status: "error" } : m,
          ),
        );
      }
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      setIsStreaming(false);
      if (persistenceActive) {
        void loadConversationList(0, false);
      }
    }
  };

  const modelOnline = capabilities?.health.status === "reachable";

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Ask ATLAS</h1>
          <p className="atlas-page-subtitle">
            {persistenceActive
              ? "PostgreSQL saved history • Tools disabled"
              : "Session chat • Tools disabled"}
          </p>
        </div>

        <div className="atlas-topbar-actions">
          <span
            className={`atlas-tag ${modelOnline ? "green" : "warm"}`}
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <Cpu size={13} />
            {capabilities
              ? `${capabilities.model} • ${modelOnline ? "Ready" : "Unavailable"}`
              : capError
                ? "Model status unavailable"
                : "Checking model..."}
          </span>

          {messages.length > 0 && (
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={handleNewChat}
              disabled={isStreaming}
            >
              <ArrowCounterClockwise size={14} />
              New Chat
            </button>
          )}
        </div>
      </header>

      {capabilities && !modelOnline && (
        <div className="atlas-error-banner" role="status">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">
              Local model is not reachable
            </span>
            <span className="atlas-error-banner-desc">
              {capabilities.health.detail}
            </span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => void loadCapabilities()}
          >
            Recheck
          </button>
        </div>
      )}

      {streamError && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Request failed</span>
            <span className="atlas-error-banner-desc">{streamError}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => setStreamError(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="atlas-chat-workspace">
        <aside className="atlas-chat-history-panel" aria-label="Saved conversations">
          <div className="atlas-light-header">
            <h2 className="atlas-card-title">History</h2>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              style={{ padding: "5px 11px", fontSize: "0.76rem" }}
              onClick={handleNewChat}
              disabled={isStreaming}
            >
              <Plus size={13} weight="bold" />
              New
            </button>
          </div>

          {historyLoading ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="atlas-skeleton" />
              <div className="atlas-skeleton" style={{ width: "80%" }} />
            </div>
          ) : !persistenceActive ? (
            <div className="atlas-empty-box" style={{ padding: 12 }}>
              <p className="atlas-empty-title" style={{ fontSize: "0.82rem" }}>
                Database not active
              </p>
              <p className="atlas-empty-desc" style={{ fontSize: "0.76rem" }}>
                {historyNotice ?? "Configure PostgreSQL to persist chat history."}
              </p>
              <button
                type="button"
                className="atlas-btn atlas-btn-elevated"
                style={{ padding: "5px 10px", fontSize: "0.75rem", width: "fit-content" }}
                onClick={() => void loadConversationList(0, false)}
              >
                Retry
              </button>
            </div>
          ) : conversations.length === 0 ? (
            <p className="atlas-empty-desc" style={{ fontSize: "0.8rem" }}>
              No saved conversations yet. Send a message to create one.
            </p>
          ) : (
            <div className="atlas-history-list">
              {conversations.map((item) => {
                const isActive = item.id === conversationId;
                const rowBusy = isStreaming || loadingThread || deletingId === item.id;
                return (
                  <div
                    key={item.id}
                    className={`atlas-history-row ${isActive ? "active" : ""}`}
                  >
                    <button
                      type="button"
                      className="atlas-history-select"
                      onClick={() => void handleSelectConversation(item.id)}
                      disabled={rowBusy}
                    >
                      <span className="atlas-history-title">{item.title}</span>
                      <span className="atlas-tag-muted">
                        {item.message_count} msgs
                      </span>
                    </button>
                    <button
                      type="button"
                      className="atlas-history-delete"
                      aria-label={`Delete conversation ${item.title}`}
                      title="Delete conversation"
                      onClick={() => void handleDeleteConversation(item.id)}
                      disabled={rowBusy}
                    >
                      <Trash size={14} weight="bold" />
                    </button>
                  </div>
                );
              })}
              {hasMoreConversations && (
                <button
                  type="button"
                  className="atlas-btn atlas-btn-elevated"
                  style={{ width: "100%", padding: "7px 10px", fontSize: "0.78rem" }}
                  onClick={() =>
                    void loadConversationList(conversations.length, true)
                  }
                >
                  Load more
                </button>
              )}
            </div>
          )}
        </aside>

        <section className="atlas-chat-shell" aria-label="Chat workspace">
          <div className="atlas-chat-transcript" aria-live="polite">
            {loadingThread ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div className="atlas-skeleton" style={{ width: "55%" }} />
                <div className="atlas-skeleton" style={{ width: "80%" }} />
              </div>
            ) : messages.length === 0 ? (
              <div className="atlas-chat-empty">
                <p className="atlas-empty-title">Start a local conversation</p>
                <p className="atlas-empty-desc">
                  {persistenceActive
                    ? "Messages run locally via Ollama and persist in PostgreSQL."
                    : "Messages run locally on your machine via FastAPI and Ollama."}
                </p>
                <div className="atlas-chat-starters">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      className="atlas-chat-chip"
                      onClick={() => void sendMessage(prompt)}
                      disabled={isStreaming}
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg) => (
                <article
                  key={msg.id}
                  className={`atlas-chat-msg ${msg.role}`}
                  aria-label={`${msg.role} message`}
                >
                  <div className="atlas-chat-msg-meta">
                    <span>{msg.role === "user" ? "You" : "ATLAS"}</span>
                    {msg.status === "streaming" && (
                      <span className="atlas-tag green">Streaming</span>
                    )}
                    {msg.status === "stopped" && (
                      <span className="atlas-tag warm">Stopped</span>
                    )}
                    {msg.status === "incomplete" && (
                      <span className="atlas-tag warm">Incomplete</span>
                    )}
                    {msg.status === "error" && (
                      <span className="atlas-tag warm">Error</span>
                    )}
                    {msg.status === "complete" &&
                      msg.role === "assistant" &&
                      msg.durationMs !== undefined && (
                        <span className="atlas-tag-muted">
                          {msg.tokens !== null && msg.tokens !== undefined
                            ? `${msg.tokens} tok • `
                            : ""}
                          {Math.round(msg.durationMs / 100) / 10}s
                        </span>
                      )}
                  </div>

                  <div className="atlas-chat-msg-body">
                    {msg.content ||
                      (msg.status === "streaming" ? "Thinking..." : "")}
                  </div>
                  {msg.citations && msg.citations.length > 0 && (
                    <div
                      className="atlas-chat-citations"
                      aria-label="Cited sources"
                    >
                      {msg.citations.map((cit) => (
                        <span key={cit.chunk_id} className="atlas-tag green">
                          [{cit.citation_label}] {cit.document_title} •{" "}
                          {cit.source_location}
                        </span>
                      ))}
                    </div>
                  )}
                </article>
              ))
            )}
            <div ref={transcriptEndRef} />
          </div>

          <form
            className="atlas-chat-composer"
            onSubmit={(e) => {
              e.preventDefault();
              void sendMessage();
            }}
          >
            <textarea
              className="atlas-chat-textarea"
              rows={2}
              value={draft}
              maxLength={MAX_INPUT_CHARS}
              placeholder="Ask a question to your local model..."
              aria-label="Message input"
              disabled={isStreaming}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendMessage();
                }
              }}
            />

            <div className="atlas-chat-composer-bar">
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <button
                  type="button"
                  aria-pressed={useDocuments}
                  className={`atlas-btn ${
                    useDocuments ? "atlas-btn-light" : "atlas-btn-elevated"
                  }`}
                  style={{ padding: "5px 11px", fontSize: "0.75rem" }}
                  onClick={() => setUseDocuments((prev) => !prev)}
                  disabled={isStreaming}
                >
                  <BookOpen size={13} weight="bold" />
                  {useDocuments ? "Documents: On" : "Use Documents"}
                </button>
                <span className="atlas-tag-muted">
                  {draft.length} / {MAX_INPUT_CHARS}
                </span>
              </div>

              <div className="atlas-topbar-actions">
                {isStreaming ? (
                  <button
                    type="button"
                    className="atlas-btn atlas-btn-warm"
                    onClick={handleStop}
                  >
                    <StopCircle size={16} weight="bold" />
                    Stop
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="atlas-btn atlas-btn-light"
                    disabled={draft.trim().length === 0}
                  >
                    <PaperPlaneRight size={15} weight="bold" />
                    Send
                  </button>
                )}
              </div>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}
