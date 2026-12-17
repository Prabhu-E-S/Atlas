import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { WarningCircle } from "@phosphor-icons/react/dist/icons/WarningCircle";
import { useSystemStatus } from "./SystemStatusContext";

export function SystemStatusCard() {
  const { loadStatus, data, error, latencyMs, lastCheckedAt, refresh } =
    useSystemStatus();

  const isReady = loadStatus === "ready" && data !== null;
  const isError = loadStatus === "error";

  const arcColor = isReady
    ? "#10B981"
    : isError
      ? "#EF5F5F"
      : "#F57C31";

  const arcDashOffset = isReady ? 28 : isError ? 132 : 84;

  const mainValue =
    loadStatus === "loading"
      ? "..."
      : isReady && latencyMs !== null
        ? `${latencyMs} ms`
        : "Offline";

  const subLabel =
    loadStatus === "loading"
      ? "Contacting /api/v1/system/status"
      : isReady && data
        ? `API v${data.version} • ${data.environment}`
        : error?.message ?? "Local FastAPI server unreachable";

  return (
    <article className="atlas-card-light" aria-live="polite">
      <div className="atlas-light-header">
        <div>
          <h2 className="atlas-light-title">Backend Runtime</h2>
        </div>
        <div className="atlas-light-controls">
          <button
            type="button"
            className="atlas-light-icon-btn dark"
            onClick={refresh}
            aria-label="Refresh backend status"
            title="Refresh backend status"
          >
            <ArrowsClockwise size={16} weight="bold" />
          </button>
          {isError && (
            <button
              type="button"
              className="atlas-light-icon-btn warm"
              onClick={refresh}
              aria-label="Retry backend connection"
              title="Retry backend connection"
            >
              <WarningCircle size={16} weight="bold" />
            </button>
          )}
        </div>
      </div>

      <div className="atlas-arc-box">
        <svg
          width="176"
          height="100"
          viewBox="0 0 176 100"
          aria-hidden="true"
        >
          <path
            d="M 18 88 A 70 70 0 0 1 158 88"
            fill="none"
            stroke="rgba(19, 20, 22, 0.1)"
            strokeWidth="11"
            strokeLinecap="round"
          />
          <path
            d="M 18 88 A 70 70 0 0 1 158 88"
            fill="none"
            stroke={arcColor}
            strokeWidth="11"
            strokeLinecap="round"
            strokeDasharray="220"
            strokeDashoffset={arcDashOffset}
          />
        </svg>
        <div className="atlas-arc-metric">{mainValue}</div>
        <div className="atlas-arc-sub">{subLabel}</div>
      </div>

      <div className="atlas-light-meta">
        <span>
          {isReady && data
            ? `Status: ${data.status.toUpperCase()}`
            : isError
              ? `Code: ${error?.code ?? "offline"}`
              : "Checking..."}
        </span>
        <span>{lastCheckedAt ? `Checked ${lastCheckedAt}` : "Not checked"}</span>
      </div>
    </article>
  );
}

