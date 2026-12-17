import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { Bell } from "@phosphor-icons/react/dist/icons/Bell";
import { CalendarBlank } from "@phosphor-icons/react/dist/icons/CalendarBlank";
import { ChatCircleText } from "@phosphor-icons/react/dist/icons/ChatCircleText";
import { CheckSquare } from "@phosphor-icons/react/dist/icons/CheckSquare";
import { EnvelopeSimple } from "@phosphor-icons/react/dist/icons/EnvelopeSimple";
import { FileMagnifyingGlass } from "@phosphor-icons/react/dist/icons/FileMagnifyingGlass";
import { FolderSimple } from "@phosphor-icons/react/dist/icons/FolderSimple";
import { GearSix } from "@phosphor-icons/react/dist/icons/GearSix";
import { MagnifyingGlass } from "@phosphor-icons/react/dist/icons/MagnifyingGlass";
import { Pulse } from "@phosphor-icons/react/dist/icons/Pulse";
import { SquaresFour } from "@phosphor-icons/react/dist/icons/SquaresFour";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSystemStatus } from "../features/system/SystemStatusContext";
import { useRouter } from "./router";
import { APP_ROUTES, type AppRoute, type NavGroup, type RouteId } from "./routes";

function RouteIcon({ id }: { id: RouteId }) {
  switch (id) {
    case "overview":
      return <SquaresFour size={18} weight="duotone" />;
    case "ask":
      return <ChatCircleText size={18} weight="duotone" />;
    case "projects":
      return <FolderSimple size={18} weight="duotone" />;
    case "tasks":
      return <CheckSquare size={18} weight="duotone" />;
    case "inbox":
      return <EnvelopeSimple size={18} weight="duotone" />;
    case "calendar":
      return <CalendarBlank size={18} weight="duotone" />;
    case "research":
      return <FileMagnifyingGlass size={18} weight="duotone" />;
    case "activity":
      return <Pulse size={18} weight="duotone" />;
    case "settings":
      return <GearSix size={18} weight="duotone" />;
  }
}

const GROUP_ORDER: NavGroup[] = ["MAIN", "WORKSPACE", "SYSTEM"];

export function AppShell({ children }: { children: ReactNode }) {
  const { currentRoute, navigate } = useRouter();
  const { loadStatus, data, refresh } = useSystemStatus();
  const [searchQuery, setSearchQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [noticesOpen, setNoticesOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInputRef.current?.focus();
        setSearchOpen(true);
      } else if (event.key === "Escape") {
        setSearchOpen(false);
        setNoticesOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const filteredRoutes = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return APP_ROUTES;
    return APP_ROUTES.filter(
      (route) =>
        route.label.toLowerCase().includes(q) ||
        route.summary.toLowerCase().includes(q) ||
        route.phase.toLowerCase().includes(q),
    );
  }, [searchQuery]);

  const statusDotClass =
    loadStatus === "ready"
      ? "reachable"
      : loadStatus === "loading"
        ? "loading"
        : "error";

  const statusHeadline =
    loadStatus === "ready"
      ? "Backend Reachable"
      : loadStatus === "loading"
        ? "Checking Backend..."
        : "Backend Offline";

  const statusSubtext =
    loadStatus === "ready" && data
      ? `API v${data.version} • ${data.phase}`
      : loadStatus === "loading"
        ? "Querying /api/v1/system/status"
        : "Local server unreachable";

  const handleSelectRoute = (route: AppRoute) => {
    navigate(route.id);
    setSearchOpen(false);
    setSearchQuery("");
  };

  return (
    <div className="atlas-shell">
      <aside className="atlas-sidebar" aria-label="Workspace sidebar">
        <div className="atlas-brand">
          <div className="atlas-brand-mark" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
              <path
                d="M12 3L21 19H3L12 3Z"
                stroke="#6EE7B7"
                strokeWidth="2"
                strokeLinejoin="round"
              />
              <path
                d="M12 9L16.5 17H7.5L12 9Z"
                fill="#10B981"
                fillOpacity="0.35"
              />
            </svg>
          </div>
          <div className="atlas-brand-text">
            <span className="atlas-brand-name">ATLAS</span>
            <span className="atlas-brand-sub">Personal Intelligence</span>
          </div>
        </div>

        <nav className="atlas-nav-groups" aria-label="Primary navigation">
          {GROUP_ORDER.map((group) => {
            const routesInGroup = APP_ROUTES.filter((r) => r.group === group);
            return (
              <div key={group}>
                <p className="atlas-nav-group-label">{group}</p>
                <ul className="atlas-nav-list">
                  {routesInGroup.map((route) => {
                    const isCurrent = currentRoute.id === route.id;
                    return (
                      <li key={route.id}>
                        <a
                          href={route.path}
                          aria-current={isCurrent ? "page" : undefined}
                          className="atlas-nav-link"
                          onClick={(e) => {
                            e.preventDefault();
                            navigate(route.id);
                          }}
                        >
                          <span className="atlas-nav-link-main">
                            <RouteIcon id={route.id} />
                            <span>{route.label}</span>
                          </span>
                          {!route.implemented && (
                            <span className="atlas-nav-phase">
                              {route.phase.replace("Phase ", "P")}
                            </span>
                          )}
                        </a>
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
        </nav>

        <div className="atlas-sidebar-footer">
          <div className="atlas-sidebar-status" aria-live="polite">
            <div className="atlas-status-pill">
              <span className={`atlas-status-dot ${statusDotClass}`} />
              <span>{statusHeadline}</span>
            </div>
            <p className="atlas-sidebar-status-sub">{statusSubtext}</p>
          </div>

          <div className="atlas-workspace-badge">
            <div className="atlas-avatar-badge" aria-hidden="true">
              AT
            </div>
            <div className="atlas-workspace-meta">
              <span className="atlas-workspace-title">Local Workspace</span>
              <span className="atlas-workspace-host">127.0.0.1</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="atlas-main-wrap">
        <header className="atlas-topbar">
          <form
            className="atlas-search-form"
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              if (filteredRoutes.length > 0) {
                handleSelectRoute(filteredRoutes[0]);
              }
            }}
          >
            <span className="atlas-search-icon" aria-hidden="true">
              <MagnifyingGlass size={17} />
            </span>
            <input
              ref={searchInputRef}
              type="search"
              className="atlas-search-input"
              placeholder="Jump to workspace view (cross-source search arrives in Phase 06)..."
              aria-label="Jump to workspace view"
              value={searchQuery}
              onFocus={() => setSearchOpen(true)}
              onBlur={() => {
                window.setTimeout(() => setSearchOpen(false), 140);
              }}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setSearchOpen(true);
              }}
            />
            <span className="atlas-kbd" aria-hidden="true">
              Ctrl + K
            </span>

            {searchOpen && (
              <div className="atlas-search-popover" role="listbox" aria-label="Workspace views">
                {filteredRoutes.length > 0 ? (
                  filteredRoutes.map((route) => (
                    <button
                      key={route.id}
                      type="button"
                      className="atlas-search-item"
                      onMouseDown={(e) => {
                        e.preventDefault();
                        handleSelectRoute(route);
                      }}
                    >
                      <span>{route.label}</span>
                      <span className="atlas-tag">
                        {route.implemented ? "Active" : route.phase}
                      </span>
                    </button>
                  ))
                ) : (
                  <p className="atlas-search-note">
                    No matching views. Entity & document search unlocks in Phases 05–06.
                  </p>
                )}
              </div>
            )}
          </form>

          <div className="atlas-topbar-actions" style={{ position: "relative" }}>
            <button
              type="button"
              className="atlas-btn atlas-btn-light"
              onClick={refresh}
            >
              <ArrowsClockwise size={15} weight="bold" />
              Check Systems
            </button>
            <button
              type="button"
              className="atlas-icon-btn"
              aria-label="System notices"
              aria-expanded={noticesOpen}
              onClick={() => setNoticesOpen((prev) => !prev)}
            >
              <Bell size={18} />
            </button>

            {noticesOpen && (
              <div
                className="atlas-search-popover"
                style={{ left: "auto", right: 0, width: 310, padding: 14 }}
                role="dialog"
                aria-label="System notices"
              >
                <p className="atlas-kpi-label" style={{ marginBottom: 6 }}>
                  Phase 02 Shell Notices
                </p>
                <p className="atlas-empty-desc">
                  Only the local FastAPI status boundary is active right now.
                  Proactive notifications and briefings unlock in Phase 13.
                </p>
              </div>
            )}
          </div>
        </header>

        <main>{children}</main>
      </div>
    </div>
  );
}

