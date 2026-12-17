import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { GitBranch } from "@phosphor-icons/react/dist/icons/GitBranch";
import { LockKey } from "@phosphor-icons/react/dist/icons/LockKey";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  connectGitHubToken,
  disconnectGitHub,
  fetchGitHubRepositories,
  fetchGitHubStatus,
  fetchGitHubSyncRuns,
  fetchProjects,
  saveGitHubRepositorySelection,
  syncGitHubRepositories,
  type GitHubRepositoryRecord,
  type GitHubStatusResponse,
  type GitHubSyncRunRecord,
  type ProjectRecord,
} from "../../../services/api";

interface GitHubIntegrationPanelProps {
  integrationsReady: boolean;
}

export function GitHubIntegrationPanel({ integrationsReady }: GitHubIntegrationPanelProps) {
  const [status, setStatus] = useState<GitHubStatusResponse | null>(null);
  const [repos, setRepos] = useState<GitHubRepositoryRecord[]>([]);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [syncRuns, setSyncRuns] = useState<GitHubSyncRunRecord[]>([]);
  const [patInput, setPatInput] = useState("");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const loadGitHubData = useCallback(
    async (signal?: AbortSignal) => {
      if (!integrationsReady) {
        setStatus(null);
        setRepos([]);
        setSyncRuns([]);
        return;
      }
      setPanelError(null);
      try {
        const [st, repoRes, runRes, projRes] = await Promise.all([
          fetchGitHubStatus({ signal }),
          fetchGitHubRepositories({}, { signal }),
          fetchGitHubSyncRuns({ limit: 10, offset: 0 }, { signal }),
          fetchProjects({ limit: 40, offset: 0 }, { signal }),
        ]);
        setStatus(st);
        setRepos(repoRes.items);
        setSyncRuns(runRes.items);
        setProjects(projRes.items);
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setPanelError(
          err instanceof ApiClientError
            ? err.message
            : "Unable to load GitHub integration state.",
        );
      }
    },
    [integrationsReady],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadGitHubData(controller.signal);
    return () => controller.abort();
  }, [loadGitHubData]);

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!patInput.trim() || busyAction) return;
    setBusyAction("connect");
    setPanelError(null);
    try {
      const tokenValue = patInput.trim();
      setPatInput("");
      await connectGitHubToken(tokenValue);
      await loadGitHubData();
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to connect GitHub PAT.",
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
      await disconnectGitHub();
      await loadGitHubData();
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to disconnect GitHub.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const toggleRepo = (repoId: string) => {
    setRepos((prev) =>
      prev.map((r) => (r.id === repoId ? { ...r, is_selected: !r.is_selected } : r)),
    );
  };

  const setRepoProject = (repoId: string, projectId: string) => {
    setRepos((prev) =>
      prev.map((r) =>
        r.id === repoId ? { ...r, linked_project_id: projectId || null } : r,
      ),
    );
  };

  const handleSaveSelection = async () => {
    if (busyAction || repos.length === 0) return;
    setBusyAction("save");
    setPanelError(null);
    try {
      await saveGitHubRepositorySelection(
        repos.map((r) => ({
          repository_id: r.id,
          is_selected: r.is_selected,
          linked_project_id: r.linked_project_id ?? null,
        })),
      );
      await loadGitHubData();
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "Failed to save repository selection.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  const handleSync = async () => {
    if (busyAction) return;
    setBusyAction("sync");
    setPanelError(null);
    try {
      await syncGitHubRepositories();
      await loadGitHubData();
    } catch (err) {
      setPanelError(
        err instanceof ApiClientError ? err.message : "GitHub synchronization failed.",
      );
    } finally {
      setBusyAction(null);
    }
  };

  if (!integrationsReady) {
    return null;
  }

  return (
    <section className="atlas-card" aria-label="GitHub integration">
      <div className="atlas-card-header">
        <div>
          <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <GitBranch size={18} color="var(--accent-warm)" weight="bold" />
            GitHub Read-Only Integration
          </h2>
          <p className="atlas-card-subtitle">
            Fine-grained PAT stored in {status?.credential_backend || "Windows Credential Manager"}; never written to logs, DB, or browser storage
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

      {status && status.permissions_guidance.length > 0 && (
        <div className="atlas-evidence-item">
          <strong style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.84rem" }}>
            <LockKey size={14} weight="bold" />
            Minimum Read-Only Permissions
          </strong>
          {status.permissions_guidance.map((tip, i) => (
            <p key={`tip-${i}`} className="atlas-empty-desc" style={{ marginTop: 4 }}>
              • {tip}
            </p>
          ))}
        </div>
      )}

      <form className="atlas-form-inline" onSubmit={(e) => void handleConnect(e)}>
        <input
          type="password"
          aria-label="GitHub fine-grained PAT"
          placeholder={
            status?.connected
              ? `Connected as ${status.account_label || "user"} (${status.credential_hint || "stored"})`
              : "Paste read-only fine-grained GitHub PAT..."
          }
          value={patInput}
          disabled={busyAction !== null}
          onChange={(e) => setPatInput(e.target.value)}
        />
        <button
          type="submit"
          className="atlas-btn atlas-btn-light"
          disabled={busyAction !== null || !patInput.trim()}
        >
          {busyAction === "connect" ? "Validating..." : "Connect GitHub"}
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
      </form>

      {status?.last_synced_at && (
        <p className="atlas-tag-muted">
          Last synced: {new Date(status.last_synced_at).toLocaleString()} •{" "}
          {status.selected_repo_count} selected repo(s)
          {status.stale ? " (stale — refresh recommended)" : ""}
        </p>
      )}

      {repos.length > 0 && (
        <div className="atlas-briefing-list" aria-label="GitHub repository allow-list">
          <div className="atlas-card-header" style={{ marginBottom: 4 }}>
            <h3 className="atlas-card-title" style={{ fontSize: "0.95rem" }}>
              Repository Allow-List ({repos.filter((r) => r.is_selected).length}/{repos.length} selected)
            </h3>
            <div className="atlas-topbar-actions">
              <button
                type="button"
                className="atlas-btn atlas-btn-elevated"
                disabled={busyAction !== null}
                onClick={() => void handleSaveSelection()}
              >
                {busyAction === "save" ? "Saving..." : "Save Selection"}
              </button>
              <button
                type="button"
                className="atlas-btn atlas-btn-light"
                disabled={busyAction !== null || !repos.some((r) => r.is_selected)}
                onClick={() => void handleSync()}
              >
                <ArrowsClockwise size={14} weight="bold" />
                {busyAction === "sync" ? "Syncing..." : "Sync Selected"}
              </button>
            </div>
          </div>

          {repos.map((repo) => (
            <div key={repo.id} className="atlas-evidence-item">
              <div className="atlas-light-header">
                <label className="atlas-briefing-left" style={{ cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={repo.is_selected}
                    onChange={() => toggleRepo(repo.id)}
                  />
                  <strong style={{ fontSize: "0.86rem" }}>{repo.full_name}</strong>
                </label>
                <span
                  className={`atlas-tag ${
                    repo.last_sync_status === "ok"
                      ? "green"
                      : repo.last_sync_status === "stale" || repo.last_sync_status === "error"
                        ? "warm"
                        : ""
                  }`}
                >
                  {repo.last_sync_status}
                </span>
              </div>

              <div className="atlas-form-inline" style={{ marginTop: 8 }}>
                <select
                  aria-label={`Project link for ${repo.full_name}`}
                  value={repo.linked_project_id || ""}
                  onChange={(e) => setRepoProject(repo.id, e.target.value)}
                >
                  <option value="">No project linked</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
                <span className="atlas-empty-desc">
                  {repo.open_issues_count} open issues • {repo.open_prs_count} open PRs •{" "}
                  {repo.recent_commits_count} commits
                </span>
              </div>
              {repo.last_error && (
                <p className="atlas-empty-desc" style={{ color: "var(--accent-warm)", marginTop: 4 }}>
                  {repo.last_error}
                </p>
              )}
            </div>
          ))}
        </div>
      )}

      {syncRuns.length > 0 && (
        <div className="atlas-briefing-list" aria-label="GitHub sync history">
          <h3 className="atlas-card-title" style={{ fontSize: "0.95rem" }}>
            Sync History ({syncRuns.length})
          </h3>
          {syncRuns.slice(0, 6).map((run) => (
            <div key={run.id} className="atlas-briefing-row">
              <span className="atlas-briefing-left">
                <span className={`atlas-tag ${run.status === "completed" ? "green" : "warm"}`}>
                  {run.status}
                </span>
                <span className="atlas-empty-desc">
                  {run.repository_full_name || "all"} • {run.sync_mode} • fetched{" "}
                  {run.items_fetched} (upserted {run.items_upserted}, skipped {run.items_skipped})
                </span>
              </span>
              <span className="atlas-tag-muted">
                {new Date(run.started_at).toLocaleTimeString()}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
