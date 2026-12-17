import { ArrowCounterClockwise } from "@phosphor-icons/react/dist/icons/ArrowCounterClockwise";
import { Cpu } from "@phosphor-icons/react/dist/icons/Cpu";
import { PaperPlaneRight } from "@phosphor-icons/react/dist/icons/PaperPlaneRight";
import { StopCircle } from "@phosphor-icons/react/dist/icons/StopCircle";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiClientError,
  fetchModelCapabilities,
  streamChatMessage,
  type ChatHistoryItem,
  type ProviderCapabilityRecord,
} from "../../services/api";

interface TranscriptMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "streaming" | "stopped" | "error";
  model?: string;
  durationMs?: number;
  tokens?: number | null;
}

const MAX_INPUT_CHARS = 8000;

const STARTER_PROMPTS = [
  "Summarize the core design of a local-first assistant.",
  "List 3 benefits of keeping AI inference on loopback.",
  "Return a 3-item JSON checklist with id and task.",
];

export function AskAtlasView() {
  const [capabilities, setCapabilities] =
    useState<ProviderCapabilityRecord | null>(null);
  const [capError, setCapError] = useState<string | null>(null);
  const [messages, setMessages] = useState<TranscriptMessage[]>([]);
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

  useEffect(() => {
    const controller = new AbortController();
    void loadCapabilities(controller.signal);
    return () => controller.abort();
  }, [loadCapabilities]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView?.({ behavior: "auto" });
  }, [messages]);

  const handleStop = () => {
    abortControllerRef.current?.abort();
  };

  const handleClear = () => {
    if (isStreaming) return;
    setMessages([]);
    setStreamError(null);
    setConversationId(undefined);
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
    }
  };

  const modelOnline = capabilities?.health.status === "reachable";

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Ask ATLAS</h1>
          <p className="atlas-page-subtitle">
            Local session chat • Tools disabled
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
              onClick={handleClear}
              disabled={isStreaming}
            >
              <ArrowCounterClockwise size={14} />
              Clear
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
            <span className="atlas-error-banner-title">Generation failed</span>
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

      <section className="atlas-chat-shell" aria-label="Chat workspace">
        <div className="atlas-chat-transcript" aria-live="polite">
          {messages.length === 0 ? (
            <div className="atlas-chat-empty">
              <p className="atlas-empty-title">Start a local conversation</p>
              <p className="atlas-empty-desc">
                Messages run locally on your machine via FastAPI and Ollama.
                Responses are unsaved in this session.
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
            <span className="atlas-tag-muted">
              {draft.length} / {MAX_INPUT_CHARS}
            </span>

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
  );
}
