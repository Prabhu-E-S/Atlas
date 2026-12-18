import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { LockKey } from "@phosphor-icons/react/dist/icons/LockKey";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  disconnectGoogle,
  fetchGoogleStatus,
  finishGoogleOAuthCallback,
  saveGoogleClientConfig,
  startGoogleOAuth,
  syncGoogleSources,
  type GoogleOAuthStartResponse,
  type GoogleStatusResponse,
  type GoogleSyncExecutionResponse,
} from "../../../services/api";

interface GoogleIntegrationPanelProps {
  googleReady: boolean;
}

function extractCodeFromInput(raw: string, fallbackState: string): { code: string; state: string } {
  const trimmed = raw.trim();
  if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
    try {
      const parsed = new URL(trimmed);
      const qCode = parsed.searchParams.get("code") || "";
      const qState = parsed.searchParams.get("state") || fallbackState;
      return { code: qCode.trim(), state: qState.trim() };
    } catch {
      return { code: trimmed, state: fallbackState };
    }
  }
  return { code: trimmed, state: fallbackState };
}

export function GoogleIntegrationPanel({ googleReady }: GoogleIntegrationPanelProps) {
  const [status, setStatus] = useState<GoogleStatusResponse | null>(null);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [redirectUri, setRedirectUri] = useState("");
  const [pendingFlow, setPendingFlow] = useState<GoogleOAuthStartResponse | null>(null);
  const [callbackInput, setCallbackInput] = useState("");
  const [syncResult, setSyncResult] = useState<GoogleSyncExecutionResponse | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const loadStatusData = useCallback(
    async (signal?: AbortSignal) => {
      if (!googleReady) {
        setStatus(null);
        return;
      }
      setPanelError(null);
      try {
        const res = await fetchGoogleStatus({ signal });
        setStatus(res);
        if (!redirectUri && res.redirect_uri) {
          setRedirectUri(res.redirect_uri);
        }
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setPanelError(
          err instanceof ApiClientError
            ? err.message
            : "Unable to load Google OAuth integration state.",
        );
      }
    },
    [googleReady, redirectUri],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadStatusData(controller.signal);
    return () => controller.abort();
  }, [loadStatusData]);

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!clientId.trim() || busyAction) return;
    setBusyAction("config");
    setPanelError(null);
    try {
      const updated = await saveGoogleClientConfig({
        client_id: clientId.trim(),
        client_secret: clientSecret.trim() || undefined,
        redirect_uri: redirectUri.trim() || undefined,
      });
      setClientSecret("");
      setStatus(updated);
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to save Google client config.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleStartOAuth = async () => {
    if (busyAction) return;
    setBusyAction("oauth_start");
    setPanelError(null);
    try {
      const flow = await startGoogleOAuth({
        redirect_uri: redirectUri.trim() || undefined,
      });
      setPendingFlow(flow);
      if (typeof window !== "undefined" && typeof window.open === "function") {
        window.open(flow.authorization_url, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to start Google OAuth flow.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleCompleteCallback = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!callbackInput.trim() || !pendingFlow || busyAction) return;
    setBusyAction("callback");
    setPanelError(null);
    try {
      const { code, state } = extractCodeFromInput(callbackInput, pendingFlow.state);
      const updated = await finishGoogleOAuthCallback({
        code,
        state: state || pendingFlow.state,
        redirect_uri: pendingFlow.redirect_uri,
      });
      setCallbackInput("");
      setPendingFlow(null);
      setStatus(updated);
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to complete Google authorization.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleSync = async (fullResync = false) => {
    if (busyAction) return;
    setBusyAction(fullResync ? "full_resync" : "sync");
    setPanelError(null);
    try {
      const result = await syncGoogleSources({
        sync_gmail: true,
        sync_calendar: true,
        full_resync: fullResync,
      });
      setSyncResult(result);
      setStatus(result.status);
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Google sync failed.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleDisconnect = async () => {
    if (busyAction) return;
    setBusyAction("disconnect");
    setPanelError(null);
    try {
      const updated = await disconnectGoogle(false);
      setPendingFlow(null);
      setSyncResult(null);
      setStatus(updated);
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to disconnect Google.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  if (!googleReady) {
    return null;
  }

  return (
    <section className="atlas-card" aria-label="Google integration">
      <div className="atlas-card-header">
        <div>
          <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <EnvelopeSimple size={18} color="var(--accent-green)" weight="bold" />
            Google Gmail &amp; Calendar (Read-Only OAuth PKCE)
          </h2>
          <p className="atlas-card-subtitle">
            OAuth client &amp; tokens stored in{" "}
            {status?.credential_backend || "Windows Credential Manager"}; never sent to DB or logs
          </p>
        </div>
        <span
          className={`atlas-tag ${
            status?.status === "connected"
              ? "green"
              : status?.status === "stale" || status?.status === "error"
                ? "warm"
                : ""
          }`}
        >
          {status?.status || "disconnected"}
        </span>
      </div>

      {panelError && (
        <div className="atlas-error-banner" role="alert">
          <span className="atlas-error-banner-desc">{panelError}</span>
        </div>
      )}

      {status?.last_error && !panelError && (
        <div className="atlas-error-banner" role="alert">
          <span className="atlas-error-banner-desc">{status.last_error}</span>
        </div>
      )}

      {status && status.permissions_guidance.length > 0 && (
        <div className="atlas-evidence-item">
          <strong style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.84rem" }}>
            <LockKey size={14} weight="bold" />
            Read-Only Scope Policy &amp; Testing-Mode Notes
          </strong>
          {status.permissions_guidance.map((tip, i) => (
            <p key={`gtip-${i}`} className="atlas-empty-desc" style={{ marginTop: 4 }}>
              • {tip}
            </p>
          ))}
        </div>
      )}

      <form className="atlas-form-inline" onSubmit={(e) => void handleSaveConfig(e)}>
        <input
          type="text"
          aria-label="Google OAuth Client ID"
          placeholder={
            status?.client_configured
              ? `Client ID saved (${status.client_id_hint || "configured"})`
              : "Google Cloud OAuth Client ID..."
          }
          value={clientId}
          disabled={busyAction !== null}
          onChange={(e) => setClientId(e.target.value)}
        />
        <input
          type="password"
          aria-label="Google OAuth Client Secret"
          placeholder="Client Secret (optional for PKCE desktop)"
          value={clientSecret}
          disabled={busyAction !== null}
          onChange={(e) => setClientSecret(e.target.value)}
        />
        <input
          type="text"
          aria-label="Google Loopback Redirect URI"
          placeholder="http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback"
          value={redirectUri}
          disabled={busyAction !== null}
          onChange={(e) => setRedirectUri(e.target.value)}
        />
        <button
          type="submit"
          className="atlas-btn atlas-btn-elevated"
          disabled={busyAction !== null || !clientId.trim()}
        >
          {busyAction === "config" ? "Saving..." : "Save OAuth Client"}
        </button>
      </form>

      <div className="atlas-topbar-actions" style={{ marginTop: 10 }}>
        <button
          type="button"
          className="atlas-btn atlas-btn-light"
          disabled={busyAction !== null || !status?.client_configured}
          onClick={() => void handleStartOAuth()}
        >
          {busyAction === "oauth_start"
            ? "Preparing PKCE..."
            : status?.connected
              ? "Re-Authorize Google"
              : "Authorize Google (Read-Only)"}
        </button>
        <button
          type="button"
          className="atlas-btn atlas-btn-elevated"
          disabled={busyAction !== null || !status?.connected}
          onClick={() => void handleSync(false)}
        >
          <ArrowsClockwise size={14} weight="bold" />
          {busyAction === "sync" ? "Syncing..." : "Sync Gmail & Calendar"}
        </button>
        {status?.connected && (
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            disabled={busyAction !== null}
            onClick={() => void handleSync(true)}
          >
            {busyAction === "full_resync" ? "Resyncing..." : "Full Resync"}
          </button>
        )}
        <button
          type="button"
          className="atlas-btn atlas-btn-elevated"
          disabled={busyAction !== null}
          onClick={() => void loadStatusData()}
        >
          Refresh Status
        </button>
        {status?.connected && (
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            disabled={busyAction !== null}
            onClick={() => void handleDisconnect()}
          >
            Disconnect
          </button>
        )}
      </div>

      {pendingFlow && (
        <div className="atlas-evidence-item" style={{ marginTop: 10 }}>
          <strong style={{ fontSize: "0.84rem" }}>Complete OAuth Authorization</strong>
          <p className="atlas-empty-desc" style={{ marginTop: 4 }}>
            Approve read-only access in the opened Google consent window (
            <a
              href={pendingFlow.authorization_url}
              target="_blank"
              rel="noopener noreferrer"
              style={{ color: "var(--accent-green)" }}
            >
              open consent link
            </a>
            ), then click Refresh Status — or paste the authorization code / callback URL below:
          </p>
          <form
            className="atlas-form-inline"
            style={{ marginTop: 8 }}
            onSubmit={(e) => void handleCompleteCallback(e)}
          >
            <input
              type="text"
              aria-label="Google OAuth callback code or URL"
              placeholder="Paste authorization code or redirected 127.0.0.1 callback URL..."
              value={callbackInput}
              disabled={busyAction !== null}
              onChange={(e) => setCallbackInput(e.target.value)}
            />
            <button
              type="submit"
              className="atlas-btn atlas-btn-light"
              disabled={busyAction !== null || !callbackInput.trim()}
            >
              {busyAction === "callback" ? "Exchanging..." : "Complete Sign-In"}
            </button>
          </form>
        </div>
      )}

      {status?.connected && (
        <div className="atlas-briefing-list" style={{ marginTop: 10 }}>
          <div className="atlas-briefing-row">
            <span className="atlas-briefing-left">
              <span className="atlas-tag green">Account</span>
              <span className="atlas-empty-desc">
                {status.account_email || "Authenticated Google user"} ({status.credential_hint})
              </span>
            </span>
            <span className="atlas-tag-muted">
              {status.synced_email_count} emails • {status.synced_event_count} events •{" "}
              {status.pending_proposed_task_count} pending proposals
            </span>
          </div>
          <div className="atlas-briefing-row">
            <span className="atlas-briefing-left">
              <span className="atlas-tag">Scopes</span>
              <span className="atlas-empty-desc">{status.granted_scopes.join(", ")}</span>
            </span>
            <span className="atlas-tag-muted">
              Cursors: {status.gmail_cursor_present ? "historyId" : "no historyId"} /{" "}
              {status.calendar_cursor_present ? "syncToken" : "no syncToken"}
            </span>
          </div>
        </div>
      )}

      {syncResult && (
        <div className="atlas-briefing-list" style={{ marginTop: 10 }} aria-label="Google sync summary">
          {syncResult.warnings.map((w, i) => (
            <p key={`gwarn-${i}`} className="atlas-empty-desc" style={{ color: "var(--accent-warm)" }}>
              • {w}
            </p>
          ))}
          {syncResult.runs.map((run) => (
            <div key={run.id} className="atlas-briefing-row">
              <span className="atlas-briefing-left">
                <span className={`atlas-tag ${run.status === "completed" ? "green" : "warm"}`}>
                  {run.provider}
                </span>
                <span className="atlas-empty-desc">
                  {run.sync_mode} • fetched {run.items_fetched} (upserted {run.items_upserted},
                  skipped {run.items_skipped}
                  {(run.items_removed ?? 0) > 0 ? `, removed ${run.items_removed}` : ""})
                </span>
              </span>
              <span className="atlas-tag-muted">
                {run.proposed_tasks_created > 0
                  ? `${run.proposed_tasks_created} proposed task(s)`
                  : run.status}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
