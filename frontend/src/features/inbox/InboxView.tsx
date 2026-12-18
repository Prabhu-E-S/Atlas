import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { LinkSimple } from "@phosphor-icons/react/dist/icons/LinkSimple";
import { XCircle } from "@phosphor-icons/react/dist/icons/XCircle";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "../../app/router";
import {
  ApiClientError,
  confirmProposedTask,
  dismissProposedTask,
  fetchGoogleMessages,
  fetchGoogleStatus,
  fetchProjects,
  fetchProposedTasks,
  linkGoogleEmailToProject,
  syncGoogleSources,
  type GoogleEmailMessageRecord,
  type GoogleStatusResponse,
  type ProjectRecord,
  type ProposedTaskRecord,
} from "../../services/api";
import { useSystemStatus } from "../system/SystemStatusContext";

export function InboxView() {
  const { navigate } = useRouter();
  const { data: systemStatus } = useSystemStatus();
  const googleReady = Boolean(
    systemStatus?.capabilities.integrations?.available &&
      systemStatus?.capabilities.integrations?.phase === "Phase 11",
  );

  const [googleStatus, setGoogleStatus] = useState<GoogleStatusResponse | null>(null);
  const [messages, setMessages] = useState<GoogleEmailMessageRecord[]>([]);
  const [proposedTasks, setProposedTasks] = useState<ProposedTaskRecord[]>([]);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedProposalProjects, setSelectedProposalProjects] = useState<Record<string, string>>(
    {},
  );
  const [busyId, setBusyId] = useState<string | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadInbox = useCallback(
    async (signal?: AbortSignal) => {
      if (!googleReady) return;
      setError(null);
      try {
        const [st, msgRes, propRes, projRes] = await Promise.all([
          fetchGoogleStatus({ signal }),
          fetchGoogleMessages({ query: searchQuery.trim() || undefined, limit: 40 }, { signal }),
          fetchProposedTasks({ status_filter: "pending", limit: 30 }, { signal }),
          fetchProjects({ limit: 50, offset: 0 }, { signal }),
        ]);
        setGoogleStatus(st);
        setMessages(msgRes.items);
        setProposedTasks(propRes.items);
        setProjects(projRes.items);
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setError(err instanceof ApiClientError ? err.message : "Failed to load Gmail inbox.");
      }
    },
    [googleReady, searchQuery],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadInbox(controller.signal);
    return () => controller.abort();
  }, [loadInbox]);

  const handleSyncGmail = async (fullResync = false) => {
    if (isSyncing) return;
    setIsSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const res = await syncGoogleSources({
        sync_gmail: true,
        sync_calendar: false,
        full_resync: fullResync,
      });
      const run = res.runs[0];
      const removed = run?.items_removed ?? 0;
      setNotice(
        `Synced Primary Inbox (${run?.items_upserted ?? 0} updated` +
          (removed > 0 ? `, ${removed} removed` : "") +
          `, ${res.proposed_tasks_created} new proposed task(s)).`,
      );
      await loadInbox();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Gmail sync failed.");
    } finally {
      setIsSyncing(false);
    }
  };

  const handleConfirmProposal = async (proposal: ProposedTaskRecord) => {
    if (busyId) return;
    setBusyId(proposal.id);
    setError(null);
    setNotice(null);
    try {
      const chosenProject =
        selectedProposalProjects[proposal.id] !== undefined
          ? selectedProposalProjects[proposal.id] || null
          : proposal.suggested_project_id || null;
      await confirmProposedTask(proposal.id, { project_id: chosenProject });
      setNotice(`Confirmed task "${proposal.proposed_title}" with email evidence provenance.`);
      await loadInbox();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to confirm task.");
    } finally {
      setBusyId(null);
    }
  };

  const handleDismissProposal = async (proposalId: string) => {
    if (busyId) return;
    setBusyId(proposalId);
    setError(null);
    try {
      await dismissProposedTask(proposalId);
      await loadInbox();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to dismiss proposal.");
    } finally {
      setBusyId(null);
    }
  };

  const handleLinkEmail = async (sourceRecordId: string, projectId: string) => {
    if (busyId) return;
    setBusyId(sourceRecordId);
    setError(null);
    try {
      await linkGoogleEmailToProject(sourceRecordId, projectId || null);
      await loadInbox();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to link email to project.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="atlas-page">
      <div className="atlas-welcome-row">
        <div>
          <h1 className="atlas-page-title">Inbox</h1>
          <p className="atlas-welcome-subtitle">
            Read-only Primary Inbox triage &amp; evidence-linked task proposals (Promotions &amp;
            Updates excluded)
          </p>
        </div>
        <div className="atlas-topbar-actions">
          {googleStatus?.connected && (
            <>
              <button
                type="button"
                className="atlas-btn atlas-btn-light"
                disabled={isSyncing}
                onClick={() => void handleSyncGmail(false)}
              >
                <ArrowsClockwise size={14} weight="bold" />
                {isSyncing ? "Syncing..." : "Sync Primary Inbox"}
              </button>
              <button
                type="button"
                className="atlas-btn atlas-btn-elevated"
                disabled={isSyncing}
                onClick={() => void handleSyncGmail(true)}
              >
                Full Resync
              </button>
            </>
          )}
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => navigate("settings")}
          >
            Google Settings
          </button>
        </div>
      </div>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <span className="atlas-error-banner-desc">{error}</span>
        </div>
      )}

      {notice && (
        <div className="atlas-evidence-item">
          <strong style={{ color: "var(--accent-green)", fontSize: "0.85rem" }}>{notice}</strong>
        </div>
      )}

      {!googleStatus?.connected && messages.length === 0 && proposedTasks.length === 0 ? (
        <section className="atlas-card" aria-label="Gmail empty state">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">No Gmail account connected</h2>
              <p className="atlas-card-subtitle">
                Authorize read-only Google OAuth PKCE in Settings to sync inbox snippets and review
                proposed tasks.
              </p>
            </div>
            <span className="atlas-tag">Read-Only</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => navigate("settings")}
          >
            Connect Google in Settings
          </button>
        </section>
      ) : (
        <>
          <section className="atlas-card" aria-label="Proposed email tasks">
            <div className="atlas-card-header">
              <div>
                <h2 className="atlas-card-title">
                  Proposed Action Items ({proposedTasks.length})
                </h2>
                <p className="atlas-card-subtitle">
                  Confirm candidates to create canonical tasks linked back to exact email evidence
                </p>
              </div>
              <span className="atlas-tag warm">Confirmation Required</span>
            </div>

            {proposedTasks.length === 0 ? (
              <p className="atlas-empty-desc">
                No pending action candidates extracted from synced emails.
              </p>
            ) : (
              <div className="atlas-briefing-list">
                {proposedTasks.map((proposal) => {
                  const chosenProject =
                    selectedProposalProjects[proposal.id] !== undefined
                      ? selectedProposalProjects[proposal.id]
                      : proposal.suggested_project_id || "";
                  return (
                    <article key={proposal.id} className="atlas-evidence-item">
                      <div className="atlas-light-header">
                        <strong style={{ fontSize: "0.9rem" }}>{proposal.proposed_title}</strong>
                        <span className="atlas-tag warm">{proposal.suggested_priority}</span>
                      </div>
                      <p className="atlas-empty-desc" style={{ marginTop: 4 }}>
                        Source email: {proposal.subject}
                        {proposal.suggested_due_at
                          ? ` • Suggested due ${new Date(proposal.suggested_due_at).toLocaleDateString()}`
                          : ""}
                      </p>
                      <blockquote
                        style={{
                          margin: "8px 0",
                          padding: "6px 10px",
                          borderLeft: "2px solid var(--accent-green)",
                          background: "rgba(255,255,255,0.03)",
                          fontSize: "0.82rem",
                        }}
                      >
                        &ldquo;{proposal.evidence_excerpt}&rdquo;
                      </blockquote>
                      {proposal.match_reason && (
                        <p className="atlas-tag-muted">Match hint: {proposal.match_reason}</p>
                      )}
                      <div className="atlas-form-inline" style={{ marginTop: 8 }}>
                        <select
                          aria-label={`Project selection for proposal ${proposal.proposed_title}`}
                          value={chosenProject}
                          disabled={busyId === proposal.id}
                          onChange={(e) =>
                            setSelectedProposalProjects((prev) => ({
                              ...prev,
                              [proposal.id]: e.target.value,
                            }))
                          }
                        >
                          <option value="">No project linked</option>
                          {projects.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="atlas-btn atlas-btn-light"
                          disabled={busyId !== null}
                          onClick={() => void handleConfirmProposal(proposal)}
                        >
                          <CheckCircle size={14} weight="bold" />
                          Confirm Task
                        </button>
                        <button
                          type="button"
                          className="atlas-btn atlas-btn-elevated"
                          disabled={busyId !== null}
                          onClick={() => void handleDismissProposal(proposal.id)}
                        >
                          <XCircle size={14} weight="bold" />
                          Dismiss
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          <section className="atlas-card" aria-label="Synced Gmail messages">
            <div className="atlas-card-header">
              <div>
                <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <EnvelopeSimple size={17} />
                  Synced Messages ({messages.length})
                </h2>
                <p className="atlas-card-subtitle">
                  Bounded metadata and excerpts tagged as untrusted external input
                </p>
              </div>
              <input
                type="search"
                aria-label="Search synced emails"
                placeholder="Filter emails by subject or sender..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                style={{ minWidth: 230 }}
              />
            </div>

            {messages.length === 0 ? (
              <p className="atlas-empty-desc">No synced Gmail messages match this filter.</p>
            ) : (
              <div className="atlas-briefing-list">
                {messages.map((msg) => (
                  <article key={msg.source_record_id} className="atlas-evidence-item">
                    <div className="atlas-light-header">
                      <span className="atlas-briefing-left">
                        <strong style={{ fontSize: "0.9rem" }}>{msg.subject}</strong>
                        {msg.is_unread && <span className="atlas-tag green">Unread</span>}
                        {msg.has_attachments && <span className="atlas-tag">Attachment</span>}
                        <span className="atlas-tag">untrusted external input</span>
                      </span>
                      <span className="atlas-tag-muted">
                        {msg.received_at ? new Date(msg.received_at).toLocaleString() : ""}
                      </span>
                    </div>
                    <p className="atlas-tag-muted" style={{ marginTop: 4 }}>
                      From: {msg.sender}
                    </p>
                    <p className="atlas-empty-desc" style={{ marginTop: 6 }}>
                      {msg.body_excerpt || msg.snippet}
                    </p>
                    {msg.match_reason && !msg.linked_project_id && (
                      <p className="atlas-tag-muted" style={{ marginTop: 6 }}>
                        Suggested project ({msg.suggested_project_name}): {msg.match_reason}
                      </p>
                    )}
                    <div className="atlas-form-inline" style={{ marginTop: 8 }}>
                      <span className="atlas-briefing-left">
                        <LinkSimple size={14} />
                        <select
                          aria-label={`Project link for ${msg.subject}`}
                          value={msg.linked_project_id || ""}
                          disabled={busyId === msg.source_record_id}
                          onChange={(e) =>
                            void handleLinkEmail(msg.source_record_id, e.target.value)
                          }
                        >
                          <option value="">No project linked</option>
                          {projects.map((p) => (
                            <option key={p.id} value={p.id}>
                              {p.name}
                            </option>
                          ))}
                        </select>
                      </span>
                      {msg.html_url && (
                        <a
                          href={msg.html_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="atlas-card-link"
                        >
                          Open in Gmail
                        </a>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
