import { SchedulingPanel } from "../scheduling/SchedulingPanel";
import { ArrowRight } from "@phosphor-icons/react/dist/icons/ArrowRight";
import { Brain } from "@phosphor-icons/react/dist/icons/Brain";
import { CalendarBlank } from "@phosphor-icons/react/dist/icons/CalendarBlank";
import { CheckSquare } from "@phosphor-icons/react/dist/icons/CheckSquare";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { FolderSimple } from "@phosphor-icons/react/dist/icons/FolderSimple";
import { GitBranch } from "@phosphor-icons/react/dist/icons/GitBranch";
import { ShieldCheck } from "@phosphor-icons/react/dist/icons/ShieldCheck";
import { Sparkle } from "@phosphor-icons/react/dist/icons/Sparkle";
import { useEffect, useState } from "react";
import { useRouter } from "../../app/router";
import {
  fetchApprovals,
  fetchDocuments,
  fetchGitHubStatus,
  fetchGoogleStatus,
  fetchProjects,
  fetchTasks,
  type GitHubStatusResponse,
  type GoogleStatusResponse,
  type TaskRecord,
} from "../../services/api";
import { SystemStatusCard } from "./SystemStatusCard";
import { useSystemStatus } from "./SystemStatusContext";

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function formatToday(): string {
  return new Date().toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export function OverviewDashboard() {
  const { navigate } = useRouter();
  const { loadStatus, data, error, refresh } = useSystemStatus();
  const [projectCount, setProjectCount] = useState<number>(0);
  const [taskCount, setTaskCount] = useState<number>(0);
  const [documentCount, setDocumentCount] = useState<number>(0);
  const [pendingApprovals, setPendingApprovals] = useState<number>(0);
  const [recentTasks, setRecentTasks] = useState<TaskRecord[]>([]);
  const [githubStatus, setGithubStatus] = useState<GitHubStatusResponse | null>(null);
  const [googleStatus, setGoogleStatus] = useState<GoogleStatusResponse | null>(null);

  const contextReady = Boolean(data?.capabilities.context_engine?.available);
  const documentsReady = Boolean(data?.capabilities.documents_rag?.available);
  const harnessReady = Boolean(data?.capabilities.agent_harness?.available);
  const integrationsReady = Boolean(data?.capabilities.integrations?.available);
  const googleReady = Boolean(
    integrationsReady && data?.capabilities.integrations?.phase === "Phase 11",
  );

  useEffect(() => {
    const controller = new AbortController();
    const calls: Array<Promise<unknown>> = [];

    if (contextReady) {
      calls.push(
        fetchProjects({ limit: 1, offset: 0 }, { signal: controller.signal })
          .then((res) => setProjectCount(res.total))
          .catch(() => undefined),
        fetchTasks({ limit: 5, offset: 0 }, { signal: controller.signal })
          .then((res) => {
            setTaskCount(res.total);
            setRecentTasks(res.items);
          })
          .catch(() => undefined),
      );
    } else {
      setProjectCount(0);
      setTaskCount(0);
      setRecentTasks([]);
    }

    if (documentsReady) {
      calls.push(
        fetchDocuments({ limit: 1, offset: 0 }, { signal: controller.signal })
          .then((res) => setDocumentCount(res.total))
          .catch(() => undefined),
      );
    } else {
      setDocumentCount(0);
    }

    if (harnessReady) {
      calls.push(
        fetchApprovals({ status: "pending", limit: 1, offset: 0 }, { signal: controller.signal })
          .then((res) => setPendingApprovals(res.total))
          .catch(() => undefined),
      );
    } else {
      setPendingApprovals(0);
    }

    if (integrationsReady) {
      calls.push(
        fetchGitHubStatus({ signal: controller.signal })
          .then((res) => setGithubStatus(res))
          .catch(() => undefined),
      );
    } else {
      setGithubStatus(null);
    }

    if (googleReady) {
      calls.push(
        fetchGoogleStatus({ signal: controller.signal })
          .then((res) => setGoogleStatus(res))
          .catch(() => undefined),
      );
    } else {
      setGoogleStatus(null);
    }

    if (calls.length > 0) {
      void Promise.all(calls);
    }
    return () => controller.abort();
  }, [contextReady, documentsReady, harnessReady, integrationsReady, googleReady]);

  const capabilities = data ? Object.entries(data.capabilities) : [];
  const activeCount = capabilities.filter(([, cap]) => cap.available).length;
  const totalCount = capabilities.length || 8;
  const ringRatio = totalCount > 0 ? activeCount / totalCount : 0;
  const ringCircumference = 2 * Math.PI * 54;
  const ringStrokeOffset = ringCircumference * (1 - ringRatio);

  const services = data ? Object.entries(data.services) : [];

  const dotSlots =
    capabilities.length > 0
      ? capabilities.map(([name, cap]) => ({
          name,
          active: cap.available,
        }))
      : Array.from({ length: 8 }, (_, idx) => ({
          name: `module-${idx}`,
          active: false,
        }));

  return (
    <div className="atlas-content">
      <SchedulingPanel />
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">{getGreeting()}</h1>
          <p className="atlas-page-subtitle">
            Here&apos;s your workspace overview
          </p>
        </div>
        <span className="atlas-date-label">{formatToday()}</span>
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
            Retry connection
          </button>
        </div>
      )}

      {/* Asymmetric 2-Column Equa Bento Grid */}
      <div className="atlas-equa-grid">
        <div className="atlas-equa-left">
          {/* Row 1: 4 Compact KPI Cards */}
          <section
            aria-label="Workspace summary metrics"
            className="atlas-bento-kpi-row"
          >
            <a
              href="/projects"
              className="atlas-kpi-card"
              onClick={(e) => {
                e.preventDefault();
                navigate("projects");
              }}
            >
              <span className="atlas-kpi-badge warm">
                <FolderSimple size={18} weight="fill" />
              </span>
              <div>
                <div className="atlas-kpi-value-row">
                  <span className="atlas-kpi-value">{projectCount}</span>
                  <span className="atlas-kpi-unit">projects</span>
                </div>
                <p className="atlas-kpi-label">Active</p>
              </div>
            </a>

            <a
              href="/tasks"
              className="atlas-kpi-card"
              onClick={(e) => {
                e.preventDefault();
                navigate("tasks");
              }}
            >
              <span className="atlas-kpi-badge green">
                <CheckSquare size={18} weight="fill" />
              </span>
              <div>
                <div className="atlas-kpi-value-row">
                  <span className="atlas-kpi-value">{taskCount}</span>
                  <span className="atlas-kpi-unit">tasks</span>
                </div>
                <p className="atlas-kpi-label">Open</p>
              </div>
            </a>

            <a
              href="/research"
              className="atlas-kpi-card"
              onClick={(e) => {
                e.preventDefault();
                navigate("research");
              }}
            >
              <span className="atlas-kpi-badge slate">
                <Brain size={18} weight="duotone" />
              </span>
              <div>
                <div className="atlas-kpi-value-row">
                  <span className="atlas-kpi-value">{documentCount}</span>
                  <span className="atlas-kpi-unit">sources</span>
                </div>
                <p className="atlas-kpi-label">Indexed</p>
              </div>
            </a>

            <a
              href="/settings"
              className="atlas-kpi-card"
              onClick={(e) => {
                e.preventDefault();
                navigate("settings");
              }}
            >
              <div>
                <div className="atlas-kpi-value-row">
                  <span className="atlas-kpi-value">
                    {data ? `${activeCount}/${totalCount}` : "0/8"}
                  </span>
                  <span className="atlas-kpi-unit">ready</span>
                </div>
                <p className="atlas-kpi-label">Modules</p>
              </div>
              <div
                className="atlas-dot-matrix"
                aria-label="Active module indicators"
              >
                {dotSlots.map((slot) => (
                  <span
                    key={slot.name}
                    title={slot.name}
                    className={`atlas-matrix-dot ${slot.active ? "active" : ""}`}
                  />
                ))}
              </div>
            </a>
          </section>

          {/* Row 2: Wide Daily Briefing Card (matching Productivity Trends proportions) */}
          <section className="atlas-card" aria-label="Daily Briefing">
            <div className="atlas-card-header">
              <div>
                <h2 className="atlas-card-title">Daily Briefing</h2>
                <p className="atlas-card-subtitle">Connected source summary</p>
              </div>
              <span className="atlas-tag">Idle</span>
            </div>

            <div className="atlas-briefing-split">
              <div className="atlas-briefing-summary-box">
                <div>
                  <div className="atlas-briefing-big">
                    {documentCount}
                    <span>items</span>
                  </div>
                  <p className="atlas-briefing-caption">
                    {documentCount > 0
                      ? `${documentCount} local documents indexed`
                      : "No sources synced yet"}
                  </p>
                </div>
                <span className="atlas-pill-badge">Local workspace</span>
              </div>

              <div className="atlas-briefing-list">
                <a
                  href="/calendar"
                  className="atlas-briefing-row"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("calendar");
                  }}
                >
                  <span className="atlas-briefing-left">
                    <span className="atlas-briefing-icon">
                      <CalendarBlank size={16} />
                    </span>
                    <span className="atlas-briefing-title">Calendar</span>
                  </span>
                  <span className="atlas-briefing-status">
                    {googleStatus?.connected
                      ? googleStatus.stale
                        ? `${googleStatus.synced_event_count} event(s) • stale`
                        : `${googleStatus.synced_event_count} upcoming`
                      : "Not connected"}
                  </span>
                </a>

                <a
                  href="/inbox"
                  className="atlas-briefing-row"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("inbox");
                  }}
                >
                  <span className="atlas-briefing-left">
                    <span className="atlas-briefing-icon">
                      <EnvelopeSimple size={16} />
                    </span>
                    <span className="atlas-briefing-title">Inbox</span>
                  </span>
                  <span className="atlas-briefing-status">
                    {googleStatus?.connected
                      ? `${googleStatus.synced_email_count} synced` +
                        (googleStatus.pending_proposed_task_count > 0
                          ? ` • ${googleStatus.pending_proposed_task_count} proposed`
                          : "")
                      : "Not connected"}
                  </span>
                </a>

                <a
                  href="/projects"
                  className="atlas-briefing-row"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("projects");
                  }}
                >
                  <span className="atlas-briefing-left">
                    <span className="atlas-briefing-icon">
                      <GitBranch size={16} />
                    </span>
                    <span className="atlas-briefing-title">GitHub</span>
                  </span>
                  <span className="atlas-briefing-status">
                    {githubStatus?.connected
                      ? githubStatus.stale
                        ? `${githubStatus.selected_repo_count} repo(s) • stale`
                        : `${githubStatus.selected_repo_count} selected`
                      : "No repositories"}
                  </span>
                </a>

                <a
                  href="/tasks"
                  className="atlas-briefing-row"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("tasks");
                  }}
                >
                  <span className="atlas-briefing-left">
                    <span className="atlas-briefing-icon">
                      <CheckSquare size={16} />
                    </span>
                    <span className="atlas-briefing-title">Tasks</span>
                  </span>
                  <span className="atlas-briefing-status">
                    {taskCount > 0 ? `${taskCount} tracked` : "No open tasks"}
                  </span>
                </a>
              </div>
            </div>
          </section>

          {/* Row 3: High-Contrast White Runtime Card + Queue Card */}
          <div className="atlas-bottom-pair">
            <SystemStatusCard />

            <article className="atlas-card" aria-label="Pending Queue">
              <div className="atlas-card-header">
                <div>
                  <h2 className="atlas-card-title">Reminders & Approvals</h2>
                  <p className="atlas-card-subtitle">What needs attention</p>
                </div>
                <a
                  href="/tasks"
                  className="atlas-card-link"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("tasks");
                  }}
                >
                  View <ArrowRight size={13} />
                </a>
              </div>

              <div className="atlas-inset-item">
                <div>
                  <p className="atlas-inset-title">
                    {recentTasks.length > 0 ? recentTasks[0].title : "Nothing queued"}
                  </p>
                  <p className="atlas-inset-desc">
                    {recentTasks.length > 0
                      ? `${recentTasks[0].priority} priority • ${recentTasks[0].status}`
                      : "Upcoming deadlines and tool approvals will appear here."}
                  </p>
                  <div className="atlas-inset-tags">
                    <span className="atlas-tag-warm">
                      {pendingApprovals} approvals
                    </span>
                    <span className="atlas-tag-muted">{taskCount} tasks</span>
                  </div>
                </div>
                <div className="atlas-inset-icon-box" aria-hidden="true">
                  <ShieldCheck size={20} weight="duotone" />
                </div>
              </div>
            </article>
          </div>
        </div>

        {/* Right Column: Tall Readiness Ring + Solid Emerald Spotlight Card */}
        <div className="atlas-equa-right">
          <article
            className="atlas-card atlas-readiness-card"
            aria-label="System Readiness"
          >
            {loadStatus === "loading" && !data ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div className="atlas-skeleton" style={{ height: 152 }} />
                <div className="atlas-skeleton" style={{ width: "75%" }} />
                <div className="atlas-skeleton" style={{ width: "60%" }} />
              </div>
            ) : (
              <>
                <div className="atlas-ring-wrap">
                  <svg
                    className="atlas-ring-svg"
                    viewBox="0 0 136 136"
                    aria-label="System readiness chart"
                  >
                    <circle
                      cx="68"
                      cy="68"
                      r="54"
                      fill="none"
                      stroke="var(--bg-elevated)"
                      strokeWidth="13"
                    />
                    <circle
                      cx="68"
                      cy="68"
                      r="54"
                      fill="none"
                      stroke="var(--accent-green-primary)"
                      strokeWidth="13"
                      strokeLinecap="round"
                      strokeDasharray={ringCircumference}
                      strokeDashoffset={ringStrokeOffset}
                      transform="rotate(-90 68 68)"
                    />
                    <text
                      x="68"
                      y="64"
                      textAnchor="middle"
                      fill="var(--text-primary)"
                      fontSize="18"
                      fontWeight="700"
                      fontFamily="var(--font-mono)"
                    >
                      {data ? `${activeCount}/${totalCount}` : "—"}
                    </text>
                    <text
                      x="68"
                      y="82"
                      textAnchor="middle"
                      fill="var(--text-muted)"
                      fontSize="10"
                    >
                      Active
                    </text>
                  </svg>
                </div>

                <div>
                  <h2 className="atlas-card-title" style={{ marginBottom: 14 }}>
                    System Readiness
                  </h2>
                  <div className="atlas-legend-list">
                    {services.length > 0 ? (
                      services.map(([key, svc]) => {
                        const swatchColor =
                          svc.status === "reachable"
                            ? "var(--accent-green-primary)"
                            : svc.status === "not_configured"
                              ? "var(--bg-light)"
                              : "var(--accent-danger)";
                        const label =
                          key === "backend_api"
                            ? "Backend API"
                            : key === "ollama"
                              ? "Local Model"
                              : "PostgreSQL";
                        const stateText =
                          svc.status === "reachable"
                            ? "Ready"
                            : svc.status === "not_configured"
                              ? "Pending"
                              : "Offline";
                        return (
                          <div key={key} className="atlas-legend-row">
                            <span className="atlas-legend-left">
                              <span
                                className="atlas-swatch"
                                style={{ backgroundColor: swatchColor }}
                              />
                              <span>{label}</span>
                            </span>
                            <span
                              style={{
                                fontFamily: "var(--font-mono)",
                                fontSize: "0.78rem",
                                color: "var(--text-primary)",
                              }}
                            >
                              {stateText}
                            </span>
                          </div>
                        );
                      })
                    ) : (
                      <p className="atlas-card-subtitle">
                        Unable to read service status.
                      </p>
                    )}
                  </div>
                </div>
              </>
            )}
          </article>

          <article
            className="atlas-card-emerald"
            aria-label="Workspace Status"
          >
            <div className="atlas-emerald-top">
              <span className="atlas-emerald-pill">
                <Sparkle size={13} weight="fill" />
                Workspace
              </span>
              <div className="atlas-emerald-dots" aria-hidden="true">
                <span className="active" />
                <span />
                <span />
              </div>
            </div>

            <div className="atlas-emerald-bubble">
              {loadStatus === "ready" && data ? (
                <>Backend connected on 127.0.0.1. Ready for local setup.</>
              ) : loadStatus === "loading" ? (
                <>Connecting to local backend...</>
              ) : (
                <>Local backend is offline. Start FastAPI and retry.</>
              )}
            </div>

            <div className="atlas-emerald-actions">
              <button
                type="button"
                className="atlas-btn atlas-btn-deep"
                onClick={() => navigate("settings")}
              >
                Diagnostics
              </button>
              <button
                type="button"
                className="atlas-btn atlas-btn-light"
                onClick={refresh}
              >
                {loadStatus === "error" ? "Retry" : "Refresh"}
              </button>
            </div>
          </article>
        </div>
      </div>
    </div>
  );
}
