import { useCallback, useEffect, useState } from "react";

type BackendState = "checking" | "available" | "unavailable";

interface HealthResponse {
  status: string;
  service: string;
  version: string;
}

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export function App() {
  const [backendState, setBackendState] = useState<BackendState>("checking");
  const [serviceVersion, setServiceVersion] = useState<string | null>(null);
  const [lastChecked, setLastChecked] = useState<string | null>(null);

  const checkBackend = useCallback(async (signal?: AbortSignal) => {
    setBackendState("checking");
    try {
      const response = await fetch(`${API_BASE_URL}/health/live`, {
        method: "GET",
        signal,
      });
      if (!response.ok) {
        setBackendState("unavailable");
        setServiceVersion(null);
        return;
      }
      const data = (await response.json()) as HealthResponse;
      if (data.status === "ok") {
        setBackendState("available");
        setServiceVersion(data.version);
      } else {
        setBackendState("unavailable");
        setServiceVersion(null);
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setBackendState("unavailable");
      setServiceVersion(null);
    } finally {
      setLastChecked(new Date().toLocaleTimeString());
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void checkBackend(controller.signal);
    return () => controller.abort();
  }, [checkBackend]);

  const statusLabel =
    backendState === "checking"
      ? "Checking local backend..."
      : backendState === "available"
        ? "Backend available"
        : "Backend unavailable";

  return (
    <div className="atlas-shell">
      <nav className="atlas-nav" aria-label="Primary navigation">
        <div className="atlas-brand">
          <span className="atlas-brand-title">ATLAS</span>
          <span className="atlas-brand-subtitle">
            Local Personal Intelligence
          </span>
        </div>
        <ul className="atlas-nav-list">
          <li className="atlas-nav-item">Workspace Status</li>
        </ul>
        <p className="atlas-nav-note">
          Phase 01 foundation shell. Feature views are added in later phases.
        </p>
      </nav>

      <main className="atlas-main">
        <header className="atlas-header">
          <h1>ATLAS Foundation Shell</h1>
        </header>

        <section className="atlas-card" aria-live="polite">
          <h2>Local Backend Status</h2>
          <div className="atlas-status-row">
            <span className={`atlas-dot ${backendState}`} aria-hidden="true" />
            <strong>{statusLabel}</strong>
          </div>
          {serviceVersion && (
            <p className="atlas-muted">API version: {serviceVersion}</p>
          )}
          {lastChecked && (
            <p className="atlas-muted">Last checked: {lastChecked}</p>
          )}
          {backendState === "unavailable" && (
            <p className="atlas-muted">
              Start the local FastAPI server to connect.
            </p>
          )}
          <button
            type="button"
            className="atlas-button"
            onClick={() => void checkBackend()}
          >
            Refresh status
          </button>
        </section>
      </main>
    </div>
  );
}

export default App;

