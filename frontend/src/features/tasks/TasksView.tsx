import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CheckCircle } from "@phosphor-icons/react/dist/icons/CheckCircle";
import { Circle } from "@phosphor-icons/react/dist/icons/Circle";
import { Plus } from "@phosphor-icons/react/dist/icons/Plus";
import { useCallback, useEffect, useState } from "react";
import {
  ApiClientError,
  createTask,
  fetchProjects,
  fetchTasks,
  updateTask,
  type ProjectRecord,
  type TaskRecord,
} from "../../services/api";
import { ActionPlanApprovalPanel } from "../approvals/ActionPlanApprovalPanel";
import { EvidencePanel } from "../projects/EvidencePanel";
import { useSystemStatus } from "../system/SystemStatusContext";

type TaskFilter = "all" | "open" | "conflicting" | "done";

export function TasksView() {
  const { data: systemStatus } = useSystemStatus();
  const actionExecutionReady = Boolean(
    systemStatus?.capabilities.action_execution?.available,
  );
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [filter, setFilter] = useState<TaskFilter>("all");
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState<"low" | "medium" | "high" | "urgent">("medium");
  const [projectId, setProjectId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [sourceNote, setSourceNote] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const [tasksRes, projectsRes] = await Promise.all([
        fetchTasks(
          {
            status: filter === "done" ? "done" : undefined,
            review_status: filter === "conflicting" ? "conflicting" : undefined,
            limit: 40,
            offset: 0,
          },
          { signal },
        ),
        fetchProjects({ limit: 30, offset: 0 }, { signal }),
      ]);
      const filteredItems =
        filter === "open"
          ? tasksRes.items.filter(
              (t) => t.status !== "done" && t.status !== "cancelled",
            )
          : tasksRes.items;
      setTasks(filteredItems);
      setProjects(projectsRes.items);
      setSelectedTaskId((prev) =>
        filteredItems.some((t) => t.id === prev)
          ? prev
          : filteredItems[0]?.id ?? null,
      );
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) return;
      setError(
        err instanceof ApiClientError ? err.message : "Unable to load tasks.",
      );
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    const controller = new AbortController();
    void loadData(controller.signal);
    return () => controller.abort();
  }, [loadData]);

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createTask({
        title: title.trim(),
        priority,
        project_id: projectId || undefined,
        due_at: dueDate ? new Date(`${dueDate}T18:00:00`).toISOString() : undefined,
        source_note: sourceNote.trim() || undefined,
      });
      setTitle("");
      setSourceNote("");
      setDueDate("");
      setShowCreateForm(false);
      await loadData();
      setSelectedTaskId(created.id);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to create task.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleToggleStatus = async (task: TaskRecord) => {
    const nextStatus = task.status === "done" ? "todo" : "done";
    try {
      await updateTask(task.id, { status: nextStatus });
      await loadData();
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to update task.",
      );
    }
  };

  const selectedTask = tasks.find((t) => t.id === selectedTaskId) ?? null;

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">Tasks</h1>
          <p className="atlas-page-subtitle">
            Commitments linked to projects, deadlines, and evidence
          </p>
        </div>
        <div className="atlas-topbar-actions">
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => void loadData()}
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
            New Task
          </button>
        </div>
      </header>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">Tasks error</span>
            <span className="atlas-error-banner-desc">{error}</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => void loadData()}
          >
            Retry
          </button>
        </div>
      )}

      {showCreateForm && (
        <form className="atlas-card" onSubmit={(e) => void handleCreateTask(e)}>
          <h2 className="atlas-card-title">Create Task</h2>
          <div className="atlas-form-grid">
            <label className="atlas-field">
              <span>Title</span>
              <input
                type="text"
                required
                value={title}
                placeholder="e.g. Review Phase 05 migrations"
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label className="atlas-field">
              <span>Priority</span>
              <select
                value={priority}
                onChange={(e) =>
                  setPriority(
                    e.target.value as "low" | "medium" | "high" | "urgent",
                  )
                }
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
                <option value="urgent">Urgent</option>
              </select>
            </label>
            <label className="atlas-field">
              <span>Project</span>
              <select
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
              >
                <option value="">No project</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="atlas-field">
              <span>Due Date</span>
              <input
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
              />
            </label>
          </div>
          <label className="atlas-field">
            <span>Source Note (optional evidence)</span>
            <input
              type="text"
              value={sourceNote}
              placeholder="e.g. Requested during architecture review"
              onChange={(e) => setSourceNote(e.target.value)}
            />
          </label>
          <div className="atlas-topbar-actions">
            <button
              type="submit"
              className="atlas-btn atlas-btn-light"
              disabled={submitting || !title.trim()}
            >
              Save Task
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
        <section className="atlas-card" aria-label="Task list">
          <div className="atlas-card-header">
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {(["all", "open", "conflicting", "done"] as TaskFilter[]).map(
                (tab) => (
                  <button
                    key={tab}
                    type="button"
                    className={`atlas-btn ${
                      filter === tab ? "atlas-btn-light" : "atlas-btn-elevated"
                    }`}
                    style={{ padding: "5px 12px", fontSize: "0.76rem", textTransform: "capitalize" }}
                    onClick={() => setFilter(tab)}
                  >
                    {tab}
                  </button>
                ),
              )}
            </div>
            <span className="atlas-tag">{tasks.length}</span>
          </div>

          {loading ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div className="atlas-skeleton" />
              <div className="atlas-skeleton" style={{ width: "80%" }} />
            </div>
          ) : tasks.length === 0 ? (
            <div className="atlas-empty-box">
              <p className="atlas-empty-title">No tasks found</p>
              <p className="atlas-empty-desc">
                Create a task above to track deadlines and source provenance.
              </p>
            </div>
          ) : (
            <div className="atlas-briefing-list">
              {tasks.map((task) => {
                const isSelected = task.id === selectedTaskId;
                return (
                  <div
                    key={task.id}
                    className={`atlas-task-row ${isSelected ? "active" : ""}`}
                  >
                    <button
                      type="button"
                      className="atlas-task-toggle"
                      aria-label={`Toggle ${task.title}`}
                      onClick={() => void handleToggleStatus(task)}
                    >
                      {task.status === "done" ? (
                        <CheckCircle size={18} color="var(--accent-green-primary)" weight="fill" />
                      ) : (
                        <Circle size={18} color="var(--text-muted)" />
                      )}
                    </button>

                    <button
                      type="button"
                      className="atlas-task-select"
                      onClick={() => setSelectedTaskId(task.id)}
                    >
                      <span className="atlas-briefing-title">{task.title}</span>
                      <span className="atlas-tag-muted">
                        {task.project_name ? `${task.project_name} • ` : ""}
                        {task.priority}
                        {task.due_at
                          ? ` • due ${new Date(task.due_at).toLocaleDateString()}`
                          : ""}
                      </span>
                    </button>

                    <div style={{ display: "flex", gap: 6 }}>
                      {task.review_status !== "clear" && (
                        <span className="atlas-tag warm">{task.review_status}</span>
                      )}
                      <span className="atlas-tag">{task.evidence.length} ev</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <div>
          {selectedTask ? (
            <EvidencePanel
              title={`Evidence: ${selectedTask.title}`}
              evidence={selectedTask.evidence}
              conflictNote={selectedTask.conflict_note}
            />
          ) : (
            <section className="atlas-card">
              <div className="atlas-empty-box">
                <p className="atlas-empty-title">Source & Evidence Detail</p>
                <p className="atlas-empty-desc">
                  Select a task to inspect its linked source records, timestamps, and conflict notes.
                </p>
              </div>
            </section>
          )}
        </div>
      </div>

      <ActionPlanApprovalPanel
        actionExecutionReady={actionExecutionReady}
        projects={projects}
        onPlanExecuted={() => void loadData()}
      />
    </div>
  );
}
