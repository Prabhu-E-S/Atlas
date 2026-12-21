import { SchedulingPanel } from "../scheduling/SchedulingPanel";
import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { Clock } from "@phosphor-icons/react/dist/icons/Clock";
import { ShieldCheck } from "@phosphor-icons/react/dist/icons/ShieldCheck";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  approveHarnessRequest,
  fetchApprovals,
  fetchHarnessAudit,
  fetchHarnessTools,
  fetchSystemDiagnostics,
  getApiBaseUrl,
  rejectHarnessRequest,
  type ApprovalRequestRecord,
  type AuditEventRecord,
  type HarnessToolPublic,
  type SystemDiagnosticsResponse,
} from "../../services/api";
import { ActionPlanApprovalPanel } from "../approvals/ActionPlanApprovalPanel";
import { GitHubIntegrationPanel } from "../settings/integrations/GitHubIntegrationPanel";
import { GoogleIntegrationPanel } from "../settings/integrations/GoogleIntegrationPanel";
import { useSystemStatus } from "./SystemStatusContext";

export function SettingsSystemView() {
  const { loadStatus, data, error, latencyMs, lastCheckedAt, refresh } =
    useSystemStatus();
  const [tools, setTools] = useState<HarnessToolPublic[]>([]);
  const [externalEnabled, setExternalEnabled] = useState(false);
  const [approvals, setApprovals] = useState<ApprovalRequestRecord[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventRecord[]>([]);
  const [harnessError, setHarnessError] = useState<string | null>(null);
  const [decidingId, setDecidingId] = useState<string | null>(null);
  const [diagnostics, setDiagnostics] = useState<SystemDiagnosticsResponse | null>(
    null,
  );

  const harnessReady = Boolean(data?.capabilities.agent_harness?.available);
  const integrationsReady = Boolean(data?.capabilities.integrations?.available);
  const googleReady = Boolean(
    integrationsReady && data?.capabilities.integrations?.phase === "Phase 11",
  );
  const actionExecutionReady = Boolean(
    data?.capabilities.action_execution?.available,
  );
  const v1Ready = Boolean(data?.capabilities.v1_release?.available);

  const loadHarnessState = useCallback(
    async (signal?: AbortSignal) => {
      if (!harnessReady) {
        setTools([]);
        setApprovals([]);
        setAuditEvents([]);
        return;
      }
      setHarnessError(null);
      try {
        const [toolRes, apprRes, auditRes] = await Promise.all([
          fetchHarnessTools({ signal }),
          fetchApprovals({ limit: 15, offset: 0 }, { signal }),
          fetchHarnessAudit({ limit: 10, offset: 0 }, { signal }),
        ]);
        setTools(toolRes.tools);
        setExternalEnabled(toolRes.external_mutations_enabled);
        setApprovals(apprRes.items);
        setAuditEvents(auditRes.items);
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setHarnessError(
          err instanceof ApiClientError
            ? err.message
            : "Unable to load agent harness diagnostics.",
        );
      }
    },
    [harnessReady],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadHarnessState(controller.signal);
    return () => controller.abort();
  }, [loadHarnessState]);

  useEffect(() => {
    if (!v1Ready) return;
    const controller = new AbortController();
    void fetchSystemDiagnostics({ signal: controller.signal })
      .then((res) => setDiagnostics(res))
      .catch(() => {});
    return () => controller.abort();
  }, [v1Ready]);

  const handleDecision = async (
    approvalId: string,
    decision: "approve" | "reject",
  ) => {
    if (decidingId) return;
    setDecidingId(approvalId);
    setHarnessError(null);
    try {
      if (decision === "approve") {
        await approveHarnessRequest(approvalId);
      } else {
        await rejectHarnessRequest(approvalId);
      }
      await loadHarnessState();
    } catch (err) {
      setHarnessError(
        err instanceof ApiClientError ? err.message : "Failed to save decision.",
      );
    } finally {
      setDecidingId(null);
    }
  };

  return (
    <div className="atlas-content">
      <SchedulingPanel controls />
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Settings</h1>
          <p className="atlas-page-subtitle">
            Local service diagnostics and workspace capabilities.
          </p>
        </div>
        <button
          type="button"
          className="atlas-btn atlas-btn-light"
          onClick={refresh}
        >
          <ArrowsClockwise size={15} weight="bold" />
          Refresh
        </button>
      </header>

      {loadStatus === "error" && error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">
              Backend unavailable ({error.code})
            </span>
            <span className="atlas-error-banner-desc">
              {error.message}
              {error.requestId ? ` • Request ID: ${error.requestId}` : ""}
            </span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={refresh}
          >
            Retry
          </button>
        </div>
      )}

      <section className="atlas-card" aria-label="Backend status details">
        <div className="atlas-card-header">
          <div>
            <h2 className="atlas-card-title">API Diagnostics</h2>
            <p className="atlas-card-subtitle">
              {getApiBaseUrl()}/api/v1/system/status
            </p>
          </div>
          <span
            className={`atlas-tag ${loadStatus === "ready" ? "green" : "warm"}`}
          >
            {loadStatus === "loading"
              ? "Checking"
              : loadStatus === "ready"
                ? "Reachable"
                : "Unavailable"}
          </span>
        </div>

        {loadStatus === "loading" && !data ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="atlas-skeleton" />
            <div className="atlas-skeleton" style={{ width: "70%" }} />
          </div>
        ) : data ? (
          <div className="atlas-capability-grid">
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>
                Version
              </span>
              <strong>
                {data.app_name} v{data.version}
              </strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>
                Environment
              </span>
              <strong>{data.environment}</strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>
                Latency
              </span>
              <strong style={{ fontFamily: "var(--font-mono)" }}>
                {latencyMs !== null ? `${latencyMs} ms` : "—"}
              </strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>
                Request ID
              </span>
              <strong
                style={{ fontFamily: "var(--font-mono)", fontSize: "0.78rem" }}
              >
                {data.request_id}
              </strong>
            </div>
          </div>
        ) : (
          <p className="atlas-empty-desc">
            Start the backend and click Refresh. Last attempt:{" "}
            {lastCheckedAt ?? "none"}.
          </p>
        )}
      </section>

      {data && (
        <section className="atlas-card" aria-label="Capability readiness matrix">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">Modules</h2>
              <p className="atlas-card-subtitle">
                Registered local workspace capabilities.
              </p>
            </div>
          </div>

          <div className="atlas-capability-grid">
            {Object.entries(data.capabilities).map(([name, cap]) => (
              <div key={name} className="atlas-capability-item">
                <div className="atlas-light-header">
                  <strong style={{ textTransform: "capitalize" }}>
                    {name.replace("_", " ")}
                  </strong>
                  <span
                    className={`atlas-tag ${cap.available ? "green" : ""}`}
                    style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                  >
                    {cap.available ? (
                      <CheckCircle size={12} weight="fill" />
                    ) : (
                      <Clock size={12} />
                    )}
                    {cap.available ? "Active" : "Pending"}
                  </span>
                </div>
                <p className="atlas-empty-desc">{cap.detail}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {harnessReady && (
        <section className="atlas-card" aria-label="Agent harness controls">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <ShieldCheck size={18} color="var(--accent-green-primary)" weight="fill" />
                Agent Harness &amp; Approvals
              </h2>
              <p className="atlas-card-subtitle">
                Allow-listed tool registry, payload-hash approvals, and redacted audit events
              </p>
            </div>
            <span className={`atlas-tag ${externalEnabled ? "warm" : "green"}`}>
              external writes: {externalEnabled ? "enabled" : "disabled"}
            </span>
          </div>

          {harnessError && (
            <div className="atlas-error-banner" role="alert">
              <span className="atlas-error-banner-desc">{harnessError}</span>
            </div>
          )}

          <div className="atlas-capability-grid">
            {tools.map((t) => (
              <div key={t.name} className="atlas-capability-item">
                <div className="atlas-light-header">
                  <strong style={{ fontFamily: "var(--font-mono)", fontSize: "0.82rem" }}>
                    {t.name}
                  </strong>
                  <span className="atlas-tag green">{t.permission_class}</span>
                </div>
                <p className="atlas-empty-desc">{t.description}</p>
              </div>
            ))}
          </div>

          <div className="atlas-briefing-list">
            <h3 className="atlas-card-title" style={{ fontSize: "0.95rem" }}>
              Approval Queue ({approvals.filter((a) => a.status === "pending").length} pending)
            </h3>
            {approvals.length === 0 ? (
              <p className="atlas-empty-desc">No pending or recent action approvals.</p>
            ) : (
              approvals.map((appr) => (
                <div key={appr.id} className="atlas-evidence-item">
                  <div className="atlas-light-header">
                    <span className="atlas-briefing-left">
                      <strong style={{ fontFamily: "var(--font-mono)", fontSize: "0.82rem" }}>
                        {appr.tool_name}
                      </strong>
                      <span className="atlas-tag">{appr.permission_class}</span>
                    </span>
                    <span className={`atlas-tag ${appr.status === "approved" ? "green" : "warm"}`}>
                      {appr.status}
                    </span>
                  </div>
                  <p className="atlas-tag-muted" style={{ marginTop: 6 }}>
                    hash: {appr.payload_hash.slice(0, 16)}...
                  </p>
                  {appr.status === "pending" && (
                    <div className="atlas-topbar-actions" style={{ marginTop: 8 }}>
                      <button
                        type="button"
                        className="atlas-btn atlas-btn-light"
                        style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                        disabled={decidingId === appr.id}
                        onClick={() => void handleDecision(appr.id, "approve")}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="atlas-btn atlas-btn-elevated"
                        style={{ padding: "5px 12px", fontSize: "0.76rem" }}
                        disabled={decidingId === appr.id}
                        onClick={() => void handleDecision(appr.id, "reject")}
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>

          {auditEvents.length > 0 && (
            <div className="atlas-briefing-list">
              <h3 className="atlas-card-title" style={{ fontSize: "0.95rem" }}>
                Recent Harness Audit Events ({auditEvents.length})
              </h3>
              {auditEvents.slice(0, 5).map((ev) => (
                <div key={ev.id} className="atlas-briefing-row">
                  <span className="atlas-briefing-left">
                    <span className="atlas-tag">{ev.event_type}</span>
                    <span className="atlas-empty-desc">{ev.summary}</span>
                  </span>
                  <span className={`atlas-tag ${ev.status === "success" ? "green" : "warm"}`}>
                    {ev.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <GitHubIntegrationPanel integrationsReady={integrationsReady} />
      <GoogleIntegrationPanel googleReady={googleReady} />
      <ActionPlanApprovalPanel actionExecutionReady={actionExecutionReady} />

      {v1Ready && diagnostics && (
        <section className="atlas-card" aria-label="ATLAS v1 diagnostics">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">v1 Runtime &amp; Policy Diagnostics</h2>
              <p className="atlas-card-subtitle">
                Model, import/backup locations, action safety policies, and remediation status
              </p>
            </div>
            <span className={`atlas-tag ${diagnostics.overall_status === "ok" ? "green" : "warm"}`}>
              v{diagnostics.version} • {diagnostics.overall_status}
            </span>
          </div>

          <div className="atlas-capability-grid" style={{ marginBottom: 14 }}>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>Chat / Embed Models</span>
              <strong>{diagnostics.chat_model} / {diagnostics.embed_model}</strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>Import / Backup Dirs</span>
              <strong>{diagnostics.import_location} | {diagnostics.backup_location}</strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-label" style={{ margin: 0 }}>Action Policy Locks</span>
              <strong>
                ext: {String(diagnostics.external_writes_enabled)} • local_auto:{" "}
                {String(diagnostics.local_writes_auto_allowed)} • destr:{" "}
                {String(diagnostics.destructive_writes_enabled)}
              </strong>
            </div>
          </div>

          <div className="atlas-briefing-list">
            {diagnostics.components.map((comp) => (
              <div key={comp.name} className="atlas-briefing-row">
                <span className="atlas-briefing-left">
                  <strong>{comp.name}</strong>
                  <span className="atlas-empty-desc">
                    {comp.detail}
                    {comp.remediation ? ` — Remediation: ${comp.remediation}` : ""}
                  </span>
                </span>
                <span className={`atlas-tag ${comp.status === "ok" ? "green" : "warm"}`}>
                  {comp.status}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
