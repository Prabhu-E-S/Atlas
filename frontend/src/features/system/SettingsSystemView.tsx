import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { Clock } from "@phosphor-icons/react/dist/icons/Clock";
import { WarningCircle } from "@phosphor-icons/react/dist/icons/WarningCircle";
import { getApiBaseUrl } from "../../services/api";
import { useSystemStatus } from "./SystemStatusContext";

export function SettingsSystemView() {
  const { loadStatus, data, error, latencyMs, lastCheckedAt, refresh } =
    useSystemStatus();

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Settings & System Diagnostics</h1>
          <p className="atlas-page-subtitle">
            Live local service observability from /api/v1/system/status. No
            secrets or environment credentials are exposed to the browser.
          </p>
        </div>
        <button
          type="button"
          className="atlas-btn atlas-btn-light"
          onClick={refresh}
        >
          <ArrowsClockwise size={16} weight="bold" />
          Refresh Status
        </button>
      </header>

      {loadStatus === "error" && error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">
              Unable to load system status ({error.code})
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
            <h2 className="atlas-card-title">API Boundary Diagnostics</h2>
            <p className="atlas-card-subtitle">
              Target endpoint: {getApiBaseUrl()}/api/v1/system/status
            </p>
          </div>
          <span
            className={`atlas-tag ${loadStatus === "ready" ? "green" : "warm"}`}
          >
            {loadStatus === "loading"
              ? "Checking..."
              : loadStatus === "ready"
                ? "Reachable"
                : "Unavailable"}
          </span>
        </div>

        {loadStatus === "loading" && !data ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="atlas-skeleton" />
            <div className="atlas-skeleton" style={{ width: "75%" }} />
          </div>
        ) : data ? (
          <div className="atlas-capability-grid">
            <div className="atlas-capability-item">
              <span className="atlas-kpi-sub">Application Version</span>
              <strong>
                {data.app_name} v{data.version}
              </strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-sub">Environment Mode</span>
              <strong>{data.environment}</strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-sub">Round-trip Latency</span>
              <strong style={{ fontFamily: "var(--font-mono)" }}>
                {latencyMs !== null ? `${latencyMs} ms` : "—"}
              </strong>
            </div>
            <div className="atlas-capability-item">
              <span className="atlas-kpi-sub">Request Correlation ID</span>
              <strong
                style={{ fontFamily: "var(--font-mono)", fontSize: "0.78rem" }}
              >
                {data.request_id}
              </strong>
            </div>
          </div>
        ) : (
          <p className="atlas-empty-desc">
            Start FastAPI locally and click Refresh Status to inspect live
            capabilities. Last attempt: {lastCheckedAt ?? "none"}.
          </p>
        )}
      </section>

      {data && (
        <section className="atlas-card" aria-label="Capability readiness matrix">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">Capability Matrix</h2>
              <p className="atlas-card-subtitle">
                Each module activates only when its phase backend and tests are in place.
              </p>
            </div>
          </div>

          <div className="atlas-capability-grid">
            {Object.entries(data.capabilities).map(([name, cap]) => (
              <div key={name} className="atlas-capability-item">
                <div className="atlas-kpi-top">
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
                    {cap.phase}
                  </span>
                </div>
                <p className="atlas-empty-desc">{cap.detail}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="atlas-card" aria-label="Future settings placeholders">
        <div className="atlas-card-header">
          <div>
            <h2 className="atlas-card-title">Planned Local Configuration</h2>
            <p className="atlas-card-subtitle">
              Controls for Ollama models, integration tokens (OS store),
              scheduler, and database backups unlock in Phases 03–15.
            </p>
          </div>
          <WarningCircle size={20} color="var(--text-muted)" />
        </div>
        <div className="atlas-empty-box">
          <p className="atlas-empty-title">Read-only diagnostics in Phase 02</p>
          <p className="atlas-empty-desc">
            Secrets, OAuth client files, and database connection strings remain
            strictly backend-only in <code>.env</code> and OS credential storage.
          </p>
        </div>
      </section>
    </div>
  );
}

