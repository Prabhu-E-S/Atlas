import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { SlidersHorizontal } from "@phosphor-icons/react/dist/icons/SlidersHorizontal";
import { useRouter } from "../../app/router";
import { useSystemStatus } from "./SystemStatusContext";

export function SystemStatusCard() {
  const { navigate } = useRouter();
  const { loadStatus, data, error, latencyMs, refresh } = useSystemStatus();

  const isReady = loadStatus === "ready" && data !== null;
  const isError = loadStatus === "error";

  const arcColor = isReady
    ? "#F57C31"
    : isError
      ? "#EF5F5F"
      : "#8B8E95";

  const arcDashOffset = isReady ? 42 : isError ? 148 : 96;

  const mainValue =
    loadStatus === "loading"
      ? "..."
      : isReady && latencyMs !== null
        ? `${latencyMs} ms`
        : "Offline";

  const subLabel =
    loadStatus === "loading"
      ? "Checking local API"
      : isReady && data
        ? `FastAPI v${data.version} • ${data.status}`
        : error?.message ?? "Local server unreachable";

  return (
    <article className="atlas-card-light" aria-live="polite">
      <div className="atlas-light-header">
        <h2 className="atlas-light-title">API Runtime</h2>
        <div className="atlas-light-controls">
          <button
            type="button"
            className="atlas-light-icon-btn dark"
            onClick={refresh}
            aria-label="Refresh backend status"
            title="Refresh backend status"
          >
            <ArrowsClockwise size={15} weight="bold" />
          </button>
          <button
            type="button"
            className="atlas-light-icon-btn warm"
            onClick={() => navigate("settings")}
            aria-label="Open system diagnostics"
            title="Open system diagnostics"
          >
            <SlidersHorizontal size={15} weight="bold" />
          </button>
        </div>
      </div>

      <div className="atlas-arc-box">
        <svg
          width="180"
          height="104"
          viewBox="0 0 180 104"
          aria-hidden="true"
        >
          <path
            d="M 18 90 A 72 72 0 0 1 162 90"
            fill="none"
            stroke="rgba(19, 20, 22, 0.1)"
            strokeWidth="12"
            strokeLinecap="round"
          />
          <path
            d="M 18 90 A 72 72 0 0 1 162 90"
            fill="none"
            stroke={arcColor}
            strokeWidth="12"
            strokeLinecap="round"
            strokeDasharray="226"
            strokeDashoffset={arcDashOffset}
          />
        </svg>
        <div className="atlas-arc-metric">{mainValue}</div>
        <div className="atlas-arc-sub">{subLabel}</div>
      </div>
    </article>
  );
}
