import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { Clock } from "@phosphor-icons/react/dist/icons/Clock";
import { getApiBaseUrl } from "../../services/api";
import { useSystemStatus } from "./SystemStatusContext";

export function SettingsSystemView() {
  const { loadStatus, data, error, latencyMs, lastCheckedAt, refresh } =
    useSystemStatus();

  return (
    <div className="atlas-content">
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
    </div>
  );
}
