import { ArrowRight } from "@phosphor-icons/react/dist/icons/ArrowRight";
import { Brain } from "@phosphor-icons/react/dist/icons/Brain";
import { CalendarBlank } from "@phosphor-icons/react/dist/icons/CalendarBlank";
import { CheckSquare } from "@phosphor-icons/react/dist/icons/CheckSquare";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { FolderSimple } from "@phosphor-icons/react/dist/icons/FolderSimple";
import { GitBranch } from "@phosphor-icons/react/dist/icons/GitBranch";
import { Lightbulb } from "@phosphor-icons/react/dist/icons/Lightbulb";
import { Robot } from "@phosphor-icons/react/dist/icons/Robot";
import { ShieldCheck } from "@phosphor-icons/react/dist/icons/ShieldCheck";
import { Sparkle } from "@phosphor-icons/react/dist/icons/Sparkle";
import { WarningOctagon } from "@phosphor-icons/react/dist/icons/WarningOctagon";
import { useRouter } from "../../app/router";
import type { RouteId } from "../../app/routes";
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
    year: "numeric",
  });
}

interface KpiItem {
  id: RouteId;
  label: string;
  count: string;
  unit: string;
  phase: string;
  detail: string;
  tone: "warm" | "green" | "mint" | "slate";
  icon: "projects" | "tasks" | "memory" | "agents";
}

const KPI_ITEMS: KpiItem[] = [
  {
    id: "projects",
    label: "Projects",
    count: "0",
    unit: "connected",
    phase: "Phase 05 & 10",
    detail: "Structured projects & GitHub links pending",
    tone: "warm",
    icon: "projects",
  },
  {
    id: "tasks",
    label: "Tasks",
    count: "0",
    unit: "tracked",
    phase: "Phase 05 & 12",
    detail: "Task store & controlled plans pending",
    tone: "green",
    icon: "tasks",
  },
  {
    id: "research",
    label: "Documents & Memory",
    count: "0",
    unit: "indexed",
    phase: "Phase 05–06",
    detail: "Provenance records & local RAG pending",
    tone: "mint",
    icon: "memory",
  },
  {
    id: "activity",
    label: "Agents & Harness",
    count: "0",
    unit: "active",
    phase: "Phase 07–09",
    detail: "Tool harness & LangGraph workflows pending",
    tone: "slate",
    icon: "agents",
  },
];

function KpiIcon({ icon }: { icon: KpiItem["icon"] }) {
  switch (icon) {
    case "projects":
      return <FolderSimple size={19} weight="duotone" />;
    case "tasks":
      return <CheckSquare size={19} weight="duotone" />;
    case "memory":
      return <Brain size={19} weight="duotone" />;
    case "agents":
      return <Robot size={19} weight="duotone" />;
  }
}

export function OverviewDashboard() {
  const { navigate } = useRouter();
  const { loadStatus, data, error, refresh } = useSystemStatus();

  const capabilities = data ? Object.entries(data.capabilities) : [];
  const activeCount = capabilities.filter(([, cap]) => cap.available).length;
  const totalCount = capabilities.length || 8;
  const ringRatio = totalCount > 0 ? activeCount / totalCount : 0;
  const ringCircumference = 2 * Math.PI * 52;
  const ringStrokeOffset = ringCircumference * (1 - ringRatio);

  const services = data ? Object.entries(data.services) : [];

  return (
    <div className="atlas-content">
      <header className="atlas-hero-row">
        <div>
          <h1 className="atlas-page-title">{getGreeting()}</h1>
          <p className="atlas-page-subtitle">
            Local personal intelligence workspace — live shell and API boundary.
          </p>
        </div>
        <div className="atlas-hero-meta">
          <span className="atlas-date-label">{formatToday()}</span>
          <span className="atlas-phase-pill">
            {data ? data.phase.toUpperCase() : "PHASE 02"}
          </span>
        </div>
      </header>

      {loadStatus === "error" && error && (
        <div className="atlas-error-banner" role="alert">
          <div className="atlas-error-banner-text">
            <span className="atlas-error-banner-title">
              Backend connection unavailable ({error.code})
            </span>
            <span className="atlas-error-banner-desc">
              {error.message}
              {error.requestId ? ` (Request ID: ${error.requestId})` : ""}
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

      {/* Top 4 KPI Cards (matching UI image.jpg row + Content image.png metrics, 0 fake counts) */}
      <section aria-label="Workspace summary metrics" className="atlas-bento-kpi-row">
        {KPI_ITEMS.map((item) => (
          <a
            key={item.id}
            href={`/${item.id === "overview" ? "" : item.id}`}
            onClick={(e) => {
              e.preventDefault();
              navigate(item.id);
            }}
            className="atlas-kpi-card"
          >
            <div className="atlas-kpi-top">
              <span className={`atlas-kpi-badge ${item.tone}`}>
                <KpiIcon icon={item.icon} />
              </span>
              <span className="atlas-tag">{item.phase}</span>
            </div>
            <div className="atlas-kpi-value-row">
              <span className="atlas-kpi-value">{item.count}</span>
              <span className="atlas-kpi-unit">{item.unit}</span>
            </div>
            <div>
              <p className="atlas-kpi-label">{item.label}</p>
              <p className="atlas-kpi-sub">{item.detail}</p>
            </div>
          </a>
        ))}
      </section>

      {/* Middle Row: Daily Briefing (Content image) + Capability Readiness Ring (UI image) */}
      <section className="atlas-bento-mid-row" aria-label="Briefing and readiness">
        <article className="atlas-card">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">Daily Briefing</h2>
              <p className="atlas-card-subtitle">
                Cross-source feed populates once integrations and scheduling are enabled.
              </p>
            </div>
            <span className="atlas-tag">Proactive in Phase 13</span>
          </div>

          <div className="atlas-briefing-list">
            <div className="atlas-briefing-row">
              <div className="atlas-briefing-left">
                <span className="atlas-briefing-icon">
                  <CalendarBlank size={17} />
                </span>
                <div>
                  <p className="atlas-briefing-title">Upcoming Events</p>
                  <p className="atlas-briefing-desc">
                    Google Calendar read-only sync is not connected yet (Phase 11).
                  </p>
                </div>
              </div>
              <a
                href="/calendar"
                className="atlas-card-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("calendar");
                }}
              >
                Open <ArrowRight size={13} />
              </a>
            </div>

            <div className="atlas-briefing-row">
              <div className="atlas-briefing-left">
                <span className="atlas-briefing-icon">
                  <EnvelopeSimple size={17} />
                </span>
                <div>
                  <p className="atlas-briefing-title">Important Emails</p>
                  <p className="atlas-briefing-desc">
                    Read-only Gmail inbox sync is not connected yet (Phase 11).
                  </p>
                </div>
              </div>
              <a
                href="/inbox"
                className="atlas-card-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("inbox");
                }}
              >
                Open <ArrowRight size={13} />
              </a>
            </div>

            <div className="atlas-briefing-row">
              <div className="atlas-briefing-left">
                <span className="atlas-briefing-icon">
                  <GitBranch size={17} />
                </span>
                <div>
                  <p className="atlas-briefing-title">GitHub Activity</p>
                  <p className="atlas-briefing-desc">
                    Selected repository sync and PR links connect in Phase 10.
                  </p>
                </div>
              </div>
              <a
                href="/projects"
                className="atlas-card-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("projects");
                }}
              >
                Open <ArrowRight size={13} />
              </a>
            </div>

            <div className="atlas-briefing-row">
              <div className="atlas-briefing-left">
                <span className="atlas-briefing-icon">
                  <WarningOctagon size={17} />
                </span>
                <div>
                  <p className="atlas-briefing-title">Tasks & Deadlines</p>
                  <p className="atlas-briefing-desc">
                    No database-backed tasks yet; structured context arrives in Phase 05.
                  </p>
                </div>
              </div>
              <a
                href="/tasks"
                className="atlas-card-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("tasks");
                }}
              >
                Open <ArrowRight size={13} />
              </a>
            </div>

            <div className="atlas-briefing-row">
              <div className="atlas-briefing-left">
                <span className="atlas-briefing-icon">
                  <Lightbulb size={17} />
                </span>
                <div>
                  <p className="atlas-briefing-title">Local Model & Documents</p>
                  <p className="atlas-briefing-desc">
                    Ollama inference connects in Phase 03; local RAG in Phase 06.
                  </p>
                </div>
              </div>
              <a
                href="/ask"
                className="atlas-card-link"
                onClick={(e) => {
                  e.preventDefault();
                  navigate("ask");
                }}
              >
                Open <ArrowRight size={13} />
              </a>
            </div>
          </div>
        </article>

        {/* Capability Readiness Card (mirrors UI image.jpg ring card, backed by real /api/v1/system/status) */}
        <article className="atlas-card">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">System Readiness</h2>
              <p className="atlas-card-subtitle">
                Live telemetry from /api/v1/system/status
              </p>
            </div>
            <a
              href="/settings"
              className="atlas-card-link"
              onClick={(e) => {
                e.preventDefault();
                navigate("settings");
              }}
            >
              Details <ArrowRight size={13} />
            </a>
          </div>

          {loadStatus === "loading" && !data ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="atlas-skeleton" style={{ height: 140 }} />
              <div className="atlas-skeleton" style={{ width: "80%" }} />
              <div className="atlas-skeleton" style={{ width: "65%" }} />
            </div>
          ) : (
            <>
              <div className="atlas-ring-wrap">
                <svg className="atlas-ring-svg" viewBox="0 0 132 132" aria-label="Capability readiness ratio">
                  <circle
                    cx="66"
                    cy="66"
                    r="52"
                    fill="none"
                    stroke="var(--bg-elevated)"
                    strokeWidth="12"
                  />
                  <circle
                    cx="66"
                    cy="66"
                    r="52"
                    fill="none"
                    stroke="var(--accent-green-primary)"
                    strokeWidth="12"
                    strokeLinecap="round"
                    strokeDasharray={ringCircumference}
                    strokeDashoffset={ringStrokeOffset}
                    transform="rotate(-90 66 66)"
                  />
                  <text
                    x="66"
                    y="62"
                    textAnchor="middle"
                    fill="var(--text-primary)"
                    fontSize="18"
                    fontWeight="700"
                    fontFamily="var(--font-mono)"
                  >
                    {data ? `${activeCount}/${totalCount}` : "—"}
                  </text>
                  <text
                    x="66"
                    y="80"
                    textAnchor="middle"
                    fill="var(--text-muted)"
                    fontSize="10"
                  >
                    modules active
                  </text>
                </svg>
              </div>

              <div className="atlas-legend-list">
                {services.length > 0 ? (
                  services.map(([key, svc]) => {
                    const color =
                      svc.status === "reachable"
                        ? "var(--accent-green-primary)"
                        : svc.status === "not_configured"
                          ? "var(--accent-warm)"
                          : "var(--accent-danger)";
                    return (
                      <div key={key} className="atlas-legend-row">
                        <span className="atlas-legend-left">
                          <span
                            className="atlas-swatch"
                            style={{ backgroundColor: color }}
                          />
                          <span>{key.replace("_", " ")}</span>
                        </span>
                        <span
                          style={{
                            fontFamily: "var(--font-mono)",
                            fontSize: "0.75rem",
                            color: "var(--text-primary)",
                          }}
                        >
                          {svc.status}
                        </span>
                      </div>
                    );
                  })
                ) : (
                  <p className="atlas-card-subtitle">
                    Backend status unavailable. Retry when FastAPI is running.
                  </p>
                )}
              </div>
            </>
          )}
        </article>
      </section>

      {/* Bottom Row: Pure White Runtime Card + Charcoal Approvals/Projects Empty Card + Emerald Gradient Insight Card */}
      <section className="atlas-bento-bottom-row" aria-label="Runtime status and guidance">
        <SystemStatusCard />

        <article className="atlas-card">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">Pending Approvals & Activity</h2>
              <p className="atlas-card-subtitle">
                Server-enforced harness actions & recent runs
              </p>
            </div>
            <ShieldCheck size={20} color="var(--accent-warm)" />
          </div>

          <div className="atlas-empty-box">
            <p className="atlas-empty-title">No tool actions or approvals queued</p>
            <p className="atlas-empty-desc">
              ATLAS separates reasoning from execution. No external write or
              shell tool exists in Phase 02; the allow-listed agent harness and
              payload-hash approval queue arrive in Phases 07 and 12.
            </p>
          </div>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: "auto" }}>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={() => navigate("activity")}
            >
              Inspect Activity
            </button>
            <button
              type="button"
              className="atlas-btn atlas-btn-elevated"
              onClick={() => navigate("tasks")}
            >
              Tasks View
            </button>
          </div>
        </article>

        <article className="atlas-card-ai-gradient">
          <div className="atlas-card-header">
            <span className="atlas-ai-pill">
              <Sparkle size={14} weight="fill" />
              ATLAS Workspace Guide
            </span>
          </div>

          <div className="atlas-ai-message-box">
            {loadStatus === "ready" && data ? (
              <>
                FastAPI <strong>/api/v1</strong> boundary is live and returning
                typed status ({data.version}). Next milestone:{" "}
                <strong>Phase 03</strong> connects local Ollama inference for{" "}
                <strong>Ask ATLAS</strong>.
              </>
            ) : loadStatus === "loading" ? (
              <>Connecting to the local FastAPI service on 127.0.0.1:8000...</>
            ) : (
              <>
                Local backend is offline. Start FastAPI with{" "}
                <code>.\scripts\dev.ps1</code> and retry to verify the{" "}
                <code>/api/v1/system/status</code> boundary.
              </>
            )}
          </div>

          <div className="atlas-ai-actions">
            <button
              type="button"
              className="atlas-btn atlas-btn-dark"
              onClick={refresh}
            >
              {loadStatus === "error" ? "Retry Backend Check" : "Verify System Status"}
            </button>
            <button
              type="button"
              className="atlas-btn atlas-btn-light"
              onClick={() => navigate("settings")}
            >
              Open System Diagnostics
            </button>
          </div>
        </article>
      </section>
    </div>
  );
}

