import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { FolderSimple } from "@phosphor-icons/react/dist/icons/FolderSimple";
import { Plus } from "@phosphor-icons/react/dist/icons/Plus";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  createDecision,
  createProject,
  fetchProjectContext,
  fetchProjectGitHubActivity,
  fetchProjects,
  type ContextPackage,
  type ProjectGitHubActivityResponse,
  type ProjectRecord,
} from "../../services/api";
import { useSystemStatus } from "../system/SystemStatusContext";
import { EvidencePanel } from "./EvidencePanel";

export function ProjectsView() {
  const { data: systemData } = useSystemStatus();
  const integrationsReady = Boolean(systemData?.capabilities.integrations?.available);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [projectContext, setProjectContext] = useState<ContextPackage | null>(
    null,
  );
  const [githubActivity, setGithubActivity] = useState<ProjectGitHubActivityResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [contextLoading, setContextLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [newTargetDate, setNewTargetDate] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const [decisionTitle, setDecisionTitle] = useState("");
  const [decisionText, setDecisionText] = useState("");
  const [decisionSaving, setDecisionSaving] = useState(false);

  const loadProjects = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchProjects({ limit: 30, offset: 0 }, { signal });
      setProjects(res.items);
      setSelectedId((prev) => prev ?? res.items[0]?.id ?? null);
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to load projects.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadContext = useCallback(async (projectId: string, signal?: AbortSignal) => {
    setContextLoading(true);
    try {
      const pkg = await fetchProjectContext(projectId, { signal });
      setProjectContext(pkg);
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to load project context.",
      );
    } finally {
      setContextLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadProjects(controller.signal);
    return () => controller.abort();
  }, [loadProjects]);

  useEffect(() => {
    if (!selectedId) {
      setProjectContext(null);
      setGithubActivity(null);
      return;
    }
    const controller = new AbortController();
    void loadContext(selectedId, controller.signal);
    if (integrationsReady) {
      void fetchProjectGitHubActivity(selectedId, { signal: controller.signal })
        .then((res) => setGithubActivity(res))
        .catch(() => setGithubActivity(null));
    } else {
      setGithubActivity(null);
    }
    return () => controller.abort();
  }, [selectedId, loadContext, integrationsReady]);

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createProject({
        name: newName.trim(),
        description: newDescription.trim() || undefined,
        target_date: newTargetDate || undefined,
      });
      setNewName("");
      setNewDescription("");
      setNewTargetDate("");
      setShowCreateForm(false);
      await loadProjects();
      setSelectedId(created.id);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to create project.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleAddDecision = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !decisionTitle.trim() || !decisionText.trim()) return;
    setDecisionSaving(true);
    try {
      await createDecision({
        title: decisionTitle.trim(),
        decision_text: decisionText.trim(),
        project_id: selectedId,
      });
      setDecisionTitle("");
      setDecisionText("");
      await loadContext(selectedId);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to save decision.",
      );
    } finally {
      setDecisionSaving(false);
    }
  };

  const selectedProject = projects.find((p) => p.id === selectedId) ?? null;
  const tasksInContext =
    projectContext?.entities.filter((e) => e.entity_type === "task") ?? [];
  const decisionsInContext =
    projectContext?.entities.filter((e) => e.entity_type === "decision") ?? [];

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Projects</h1>
          <p className="atlas-page-subtitle">
            Structured projects, linked tasks, decisions, and provenance
          </p>
        </div>
        <div className="atlas-topbar-actions">
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => void loadProjects()}
          >
            <ArrowsClockwise size={14} weight="bold" />
            Refresh
          </button>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => setShowCreateForm((prev) => !prev)}
          >
            <Plus size={15} weight="bold" />
            New Project
          </button>
        </div>
      </header>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Projects error</span>
            <span className="atlas-error-banner-desc">{error}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => void loadProjects()}
          >
            Retry
          </button>
        </div>
      )}

      {showCreateForm && (
        <form className="atlas-card" onSubmit={(e) => void handleCreateProject(e)}>
          <h2 className="atlas-card-title">Create Project</h2>
          <div className="atlas-form-grid">
            <label className="atlas-field">
              <span>Name</span>
              <input
                type="text"
                required
                value={newName}
                placeholder="e.g. ATLAS Research"
                onChange={(e) => setNewName(e.target.value)}
              />
            </label>
            <label className="atlas-field">
              <span>Target Date</span>
              <input
                type="date"
                value={newTargetDate}
                onChange={(e) => setNewTargetDate(e.target.value)}
              />
            </label>
          </div>
          <label className="atlas-field">
            <span>Description</span>
            <textarea
              rows={2}
              value={newDescription}
              placeholder="Optional project scope"
              onChange={(e) => setNewDescription(e.target.value)}
            />
          </label>
          <div className="atlas-topbar-actions">
            <button
              type="submit"
              className="atlas-btn atlas-btn-light"
              disabled={submitting || !newName.trim()}
            >
              Save Project
            </button>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={() => setShowCreateForm(false)}
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="atlas-split-grid">
        <aside className="atlas-card" aria-label="Projects list">
          <div className="atlas-card-header">
            <h2 className="atlas-card-title">All Projects</h2>
            <span className="atlas-tag">{projects.length}</span>
          </div>

          {loading ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="atlas-skeleton" />
              <div className="atlas-skeleton" style={{ width: "75%" }} />
            </div>
          ) : projects.length === 0 ? (
            <div className="atlas-empty-box">
              <p className="atlas-empty-title">No projects yet</p>
              <p className="atlas-empty-desc">
                Create a project to organize tasks, decisions, and source evidence.
              </p>
            </div>
          ) : (
            <div className="atlas-history-list">
              {projects.map((p) => {
                const active = p.id === selectedId;
                return (
                  <button
                    key={p.id}
                    type="button"
                    className={`atlas-history-item ${active ? "active" : ""}`}
                    onClick={() => setSelectedId(p.id)}
                  >
                    <span
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                      }}
                    >
                      <span className="atlas-history-title">{p.name}</span>
                      {p.review_status !== "clear" && (
                        <span className="atlas-tag warm">{p.review_status}</span>
                      )}
                    </span>
                    <span className="atlas-tag-muted">
                      {p.open_task_count} open / {p.task_count} tasks
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </aside>

        <div className="atlas-equa-left">
          {!selectedProject ? (
            <section className="atlas-card">
              <div className="atlas-empty-box">
                <p className="atlas-empty-title">Select or create a project</p>
                <p className="atlas-empty-desc">
                  Project context shows linked tasks, decision history, and supporting sources.
                </p>
              </div>
            </section>
          ) : (
            <>
              <section className="atlas-card">
                <div className="atlas-card-header">
                  <div>
                    <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <FolderSimple size={18} color="var(--accent-warm)" weight="fill" />
                      {selectedProject.name}
                    </h2>
                    <p className="atlas-card-subtitle">
                      {selectedProject.description || "No description provided."}
                    </p>
                  </div>
                  <span className="atlas-tag green">{selectedProject.status}</span>
                </div>

                {contextLoading ? (
                  <div className="atlas-skeleton" />
                ) : (
                  <div className="atlas-capability-grid">
                    <div className="atlas-capability-item">
                      <span className="atlas-kpi-label" style={{ margin: 0 }}>
                        Linked Tasks
                      </span>
                      <strong>{tasksInContext.length}</strong>
                    </div>
                    <div className="atlas-capability-item">
                      <span className="atlas-kpi-label" style={{ margin: 0 }}>
                        Decisions
                      </span>
                      <strong>{decisionsInContext.length}</strong>
                    </div>
                    <div className="atlas-capability-item">
                      <span className="atlas-kpi-label" style={{ margin: 0 }}>
                        Relationships
                      </span>
                      <strong>{projectContext?.relationships.length ?? 0}</strong>
                    </div>
                  </div>
                )}
              </section>

              <section className="atlas-card">
                <div className="atlas-card-header">
                  <h2 className="atlas-card-title">Decisions & History</h2>
                  <span className="atlas-tag">{decisionsInContext.length}</span>
                </div>

                {decisionsInContext.length === 0 ? (
                  <p className="atlas-empty-desc">No decisions recorded for this project.</p>
                ) : (
                  <div className="atlas-briefing-list">
                    {decisionsInContext.map((d) => (
                      <div key={d.id} className="atlas-evidence-item">
                        <div className="atlas-light-header">
                          <strong style={{ fontSize: "0.86rem" }}>{d.title}</strong>
                          <span
                            className={`atlas-tag ${
                              d.status === "active" ? "green" : "warm"
                            }`}
                          >
                            {d.status}
                          </span>
                        </div>
                        {d.summary && (
                          <p className="atlas-empty-desc" style={{ marginTop: 6 }}>
                            {d.summary}
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                )}

                <form
                  className="atlas-form-inline"
                  onSubmit={(e) => void handleAddDecision(e)}
                >
                  <input
                    type="text"
                    placeholder="Decision title"
                    value={decisionTitle}
                    onChange={(e) => setDecisionTitle(e.target.value)}
                  />
                  <input
                    type="text"
                    placeholder="Decision rationale"
                    value={decisionText}
                    onChange={(e) => setDecisionText(e.target.value)}
                  />
                  <button
                    type="submit"
                    className="atlas-btn atlas-btn-elevated"
                    disabled={
                      decisionSaving ||
                      !decisionTitle.trim() ||
                      !decisionText.trim()
                    }
                  >
                    Add Decision
                  </button>
                </form>
              </section>

              <EvidencePanel
                title="Project Provenance & Evidence"
                evidence={projectContext?.evidence ?? selectedProject.evidence}
                warnings={projectContext?.warnings ?? []}
                conflictNote={selectedProject.conflict_note}
              />

              {integrationsReady && (
                <section className="atlas-card" aria-label="Linked GitHub activity">
                  <div className="atlas-card-header">
                    <div>
                      <h2 className="atlas-card-title">GitHub Repositories &amp; Activity</h2>
                      <p className="atlas-card-subtitle">
                        {githubActivity?.last_synced_at
                          ? `Last synced: ${new Date(githubActivity.last_synced_at).toLocaleString()}`
                          : "Link repositories to this project in Settings"}
                      </p>
                    </div>
                    {githubActivity?.stale && <span className="atlas-tag warm">stale</span>}
                  </div>

                  {!githubActivity || githubActivity.repositories.length === 0 ? (
                    <p className="atlas-empty-desc">
                      No GitHub repositories mapped to this project yet.
                    </p>
                  ) : (
                    <div className="atlas-briefing-list">
                      {githubActivity.repositories.map((repo) => (
                        <div key={repo.id} className="atlas-briefing-row">
                          <span className="atlas-briefing-left">
                            <span className="atlas-tag green">{repo.full_name}</span>
                            <span className="atlas-empty-desc">
                              {repo.open_issues_count} issues • {repo.open_prs_count} PRs •{" "}
                              {repo.recent_commits_count} commits
                            </span>
                          </span>
                          <span className={`atlas-tag ${repo.last_sync_status === "ok" ? "green" : "warm"}`}>
                            {repo.last_sync_status}
                          </span>
                        </div>
                      ))}

                      {githubActivity.recent_items.map((item) => (
                        <div key={item.external_id} className="atlas-evidence-item">
                          <div className="atlas-light-header">
                            <span className="atlas-tag">{item.object_type}</span>
                            <span className="atlas-tag-muted">{item.state || item.freshness_status}</span>
                          </div>
                          {item.html_url ? (
                            <a
                              href={item.html_url}
                              target="_blank"
                              rel="noreferrer"
                              style={{ color: "var(--text-primary)", fontSize: "0.86rem" }}
                            >
                              {item.title}
                            </a>
                          ) : (
                            <p className="atlas-empty-desc">{item.title}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
