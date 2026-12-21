import { SchedulingPanel } from "../scheduling/SchedulingPanel";
import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { ShieldCheck } from "@phosphor-icons/react/dist/icons/ShieldCheck";
import { Sparkle } from "@phosphor-icons/react/dist/icons/Sparkle";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  fetchWorkflowRuns,
  resumeWorkflowRun,
  streamWorkflowRun,
  type AgentRunRecord,
} from "../../services/api";

interface LiveStreamEvent {
  event_type: string;
  detail: string;
}

export function ActivityView() {
  const [runs, setRuns] = useState<AgentRunRecord[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [prompt, setPrompt] = useState("");
  const [running, setRunning] = useState(false);
  const [liveEvents, setLiveEvents] = useState<LiveStreamEvent[]>([]);
  const [resumingId, setResumingId] = useState<string | null>(null);

  const loadRuns = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchWorkflowRuns({ limit: 25, offset: 0 }, { signal });
      setRuns(res.items);
      setSelectedRunId((prev) =>
        res.items.some((r) => r.id === prev) ? prev : res.items[0]?.id ?? null,
      );
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Unable to load LangGraph workflow history.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadRuns(controller.signal);
    return () => controller.abort();
  }, [loadRuns]);

  const handleStartWorkflow = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prompt.trim() || running) return;
    const text = prompt.trim();
    setPrompt("");
    setRunning(true);
    setError(null);
    setLiveEvents([]);

    let streamedRunId: string | null = null;
    try {
      await streamWorkflowRun(
        { user_request: text },
        {
          onEvent: (eventName, data) => {
            if (typeof data.run_id === "string") {
              streamedRunId = data.run_id;
            }
            const detail =
              typeof data.detail === "string"
                ? data.detail
                : typeof data.text === "string"
                  ? data.text
                  : JSON.stringify(data);
            setLiveEvents((prev) => [...prev, { event_type: eventName, detail }]);
          },
        },
      );
      await loadRuns();
      if (streamedRunId) {
        setSelectedRunId(streamedRunId);
      }
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Workflow execution failed.",
      );
    } finally {
      setRunning(false);
    }
  };

  const handleResume = async (
    runId: string,
    decision: "approved" | "rejected",
  ) => {
    if (resumingId) return;
    setResumingId(runId);
    setError(null);
    try {
      const updated = await resumeWorkflowRun(runId, { decision });
      await loadRuns();
      setSelectedRunId(updated.id);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? `${err.message} (${err.code})`
          : "Unable to resume paused workflow.",
      );
    } finally {
      setResumingId(null);
    }
  };

  const selectedRun = runs.find((r) => r.id === selectedRunId) ?? null;

  return (
    <div className="atlas-content">
      <SchedulingPanel />
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Activity</h1>
          <p className="atlas-page-subtitle">
            LangGraph stateful workflows, tool execution timeline, and approval gates
          </p>
        </div>
        <div className="atlas-topbar-actions">
          <span className="atlas-tag green">LangGraph StateGraph</span>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => void loadRuns()}
            disabled={running}
          >
            <ArrowsClockwise size={14} weight="bold" />
            Refresh
          </button>
        </div>
      </header>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Workflow error</span>
            <span className="atlas-error-banner-desc">{error}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => setError(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      <form className="atlas-card" onSubmit={(e) => void handleStartWorkflow(e)}>
        <div className="atlas-card-header">
          <div>
            <h2 className="atlas-card-title">Run Stateful Workflow</h2>
            <p className="atlas-card-subtitle">
              Supervisor delegates sequentially across Project, Research, Planning, and Communication agents inside the harness
            </p>
          </div>
        </div>
        <div className="atlas-research-query-form" style={{ gridTemplateColumns: "1fr auto" }}>
          <input
            type="text"
            aria-label="Workflow prompt"
            placeholder="e.g. Review project blockers, prioritize deadlines, or inspect research docs..."
            value={prompt}
            disabled={running}
            onChange={(e) => setPrompt(e.target.value)}
          />
          <button
            type="submit"
            className="atlas-btn atlas-btn-light"
            disabled={running || !prompt.trim()}
          >
            <Sparkle size={14} weight="bold" />
            {running ? "Running..." : "Run Workflow"}
          </button>
        </div>

        {liveEvents.length > 0 && (
          <div className="atlas-briefing-list" aria-label="Live workflow stream">
            {liveEvents.map((ev, idx) => (
              <div key={`${ev.event_type}-${idx}`} className="atlas-briefing-row">
                <span className="atlas-briefing-left">
                  <span className="atlas-tag green">{ev.event_type}</span>
                  <span className="atlas-empty-desc">{ev.detail}</span>
                </span>
              </div>
            ))}
          </div>
        )}
      </form>

      <div className="atlas-split-grid">
        <aside className="atlas-card" aria-label="Workflow runs">
          <div className="atlas-card-header">
            <h2 className="atlas-card-title">Workflow Runs</h2>
            <span className="atlas-tag">{runs.length}</span>
          </div>

          {loading ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="atlas-skeleton" />
              <div className="atlas-skeleton" style={{ width: "80%" }} />
            </div>
          ) : runs.length === 0 ? (
            <div className="atlas-empty-box">
              <p className="atlas-empty-title">No workflow runs recorded</p>
              <p className="atlas-empty-desc">
                Start a workflow above to trace node transitions, harness calls, and approval interrupts.
              </p>
            </div>
          ) : (
            <div className="atlas-history-list">
              {runs.map((run) => {
                const active = run.id === selectedRunId;
                const badgeClass =
                  run.status === "completed"
                    ? "green"
                    : run.status === "paused_approval"
                      ? "warm"
                      : "";
                return (
                  <button
                    key={run.id}
                    type="button"
                    className={`atlas-history-item ${active ? "active" : ""}`}
                    onClick={() => setSelectedRunId(run.id)}
                  >
                    <span
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                      }}
                    >
                      <span className="atlas-history-title">{run.user_request}</span>
                      <span className={`atlas-tag ${badgeClass}`}>{run.status}</span>
                    </span>
                    <span className="atlas-tag-muted">
                      {run.intent || "pending"} • {run.step_count} steps
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </aside>

        <div className="atlas-equa-left">
          {!selectedRun ? (
            <section className="atlas-card">
              <div className="atlas-empty-box">
                <p className="atlas-empty-title">Workflow Timeline</p>
                <p className="atlas-empty-desc">
                  Select a workflow run to inspect its plan, step trace, and final output.
                </p>
              </div>
            </section>
          ) : (
            <>
              {selectedRun.status === "paused_approval" && (
                <section className="atlas-synthesis-box" role="status" aria-label="Approval gate">
                  <div className="atlas-light-header">
                    <strong style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <ShieldCheck size={17} color="var(--accent-warm)" weight="fill" />
                      Workflow Paused for Human Approval
                    </strong>
                    <span className="atlas-tag warm">paused_approval</span>
                  </div>
                  <p className="atlas-empty-desc">
                    Pending Approval ID: {selectedRun.pending_approval_id || "none"} •
                    Thread: {selectedRun.graph_thread_id}
                  </p>
                  <div className="atlas-topbar-actions">
                    <button
                      type="button"
                      className="atlas-btn atlas-btn-light"
                      disabled={resumingId === selectedRun.id}
                      onClick={() => void handleResume(selectedRun.id, "approved")}
                    >
                      Approve &amp; Resume
                    </button>
                    <button
                      type="button"
                      className="atlas-btn atlas-btn-elevated"
                      disabled={resumingId === selectedRun.id}
                      onClick={() => void handleResume(selectedRun.id, "rejected")}
                    >
                      Reject &amp; Resume
                    </button>
                  </div>
                </section>
              )}

              <section className="atlas-card" aria-label="Run details">
                <div className="atlas-card-header">
                  <div>
                    <h2 className="atlas-card-title">{selectedRun.user_request}</h2>
                    <p className="atlas-card-subtitle">
                      Agent: {selectedRun.selected_agent || "assistant"} • Thread:{" "}
                      {selectedRun.graph_thread_id}
                    </p>
                  </div>
                  <span
                    className={`atlas-tag ${
                      selectedRun.status === "completed" ? "green" : "warm"
                    }`}
                  >
                    {selectedRun.status}
                  </span>
                </div>

                {selectedRun.final_response && (
                  <div className="atlas-evidence-item">
                    <strong style={{ fontSize: "0.84rem" }}>Output</strong>
                    <p className="atlas-chunk-content">{selectedRun.final_response}</p>
                  </div>
                )}

                {selectedRun.disagreements && selectedRun.disagreements.length > 0 && (
                  <section
                    className="atlas-synthesis-box"
                    aria-label="Unresolved disagreements"
                    style={{ borderColor: "var(--accent-warm)" }}
                  >
                    <div className="atlas-light-header">
                      <strong>Unresolved Disagreements</strong>
                      <span className="atlas-tag warm">
                        {selectedRun.disagreements.length} unresolved
                      </span>
                    </div>
                    {selectedRun.disagreements.map((dis, i) => (
                      <div key={`${dis.topic}-${i}`} className="atlas-evidence-item">
                        <strong style={{ fontSize: "0.84rem" }}>{dis.topic}</strong>
                        <p className="atlas-empty-desc">{dis.summary}</p>
                        {dis.positions.map((pos, j) => (
                          <div key={`${pos.agent_name}-${j}`} className="atlas-empty-desc">
                            <strong>{pos.agent_name}:</strong> {pos.claim}
                            {pos.evidence_refs && pos.evidence_refs.length > 0 && (
                              <span> [{pos.evidence_refs.join(", ")}]</span>
                            )}
                          </div>
                        ))}
                      </div>
                    ))}
                  </section>
                )}

                {selectedRun.agent_outputs && selectedRun.agent_outputs.length > 0 && (
                  <section className="atlas-briefing-list" aria-label="Specialized agent findings">
                    <h3 className="atlas-card-title" style={{ fontSize: "0.92rem" }}>
                      Specialized Agents ({selectedRun.agent_outputs.length})
                    </h3>
                    {selectedRun.agent_outputs.map((agent, idx) => (
                      <div key={`${agent.agent_name}-${idx}`} className="atlas-evidence-item">
                        <div className="atlas-card-header" style={{ marginBottom: 6 }}>
                          <strong style={{ fontSize: "0.86rem" }}>{agent.agent_name}</strong>
                          <span className="atlas-tag green">
                            {agent.tools_used.join(", ") || "context_only"}
                          </span>
                        </div>
                        <p className="atlas-empty-desc" style={{ marginBottom: 6 }}>
                          {agent.summary}
                        </p>
                        {agent.findings.map((f, fIdx) => (
                          <div key={`${fIdx}-${f.claim}`} className="atlas-empty-desc">
                            <span className={`atlas-tag ${f.basis === "evidence" ? "green" : ""}`}>
                              {f.basis}
                            </span>{" "}
                            {f.claim}
                            {f.evidence_refs.length > 0 && (
                              <span> ({f.evidence_refs.join(", ")})</span>
                            )}
                          </div>
                        ))}
                        {agent.uncertainties.map((u, uIdx) => (
                          <div key={`unc-${uIdx}`} className="atlas-empty-desc">
                            Uncertainty: {u}
                          </div>
                        ))}
                      </div>
                    ))}
                  </section>
                )}

                {selectedRun.plan_summary.length > 0 && (
                  <div className="atlas-briefing-list">
                    <h3 className="atlas-card-title" style={{ fontSize: "0.92rem" }}>
                      Plan
                    </h3>
                    {selectedRun.plan_summary.map((step, i) => (
                      <div key={`${i}-${step}`} className="atlas-briefing-row">
                        <span className="atlas-empty-desc">
                          {i + 1}. {step}
                        </span>
                      </div>
                    ))}
                  </div>
                )}

                <div className="atlas-briefing-list">
                  <h3 className="atlas-card-title" style={{ fontSize: "0.92rem" }}>
                    Execution Timeline ({selectedRun.workflow_events.length})
                  </h3>
                  {selectedRun.workflow_events.map((ev, i) => (
                    <div key={`${ev.event_type}-${i}`} className="atlas-briefing-row">
                      <span className="atlas-briefing-left">
                        <span className="atlas-tag">{ev.event_type}</span>
                        <span className="atlas-empty-desc">
                          [{ev.node}] {ev.detail}
                        </span>
                      </span>
                    </div>
                  ))}
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
