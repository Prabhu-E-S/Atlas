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
import {
  ApiClientError,
  fetchGlobalSearch,
  type GlobalSearchHit,
  type SearchSourceType,
} from "../services/api";
import { useRouter } from "./router";
import { APP_ROUTES, type AppRoute, type NavGroup, type RouteId } from "./routes";

function RouteIcon({ id }: { id: RouteId }) {
  switch (id) {
    case "overview":
      return <SquaresFour size={17} weight="duotone" />;
    case "ask":
      return <ChatCircleText size={17} weight="duotone" />;
    case "projects":
      return <FolderSimple size={17} weight="duotone" />;
    case "tasks":
      return <CheckSquare size={17} weight="duotone" />;
    case "inbox":
      return <EnvelopeSimple size={17} weight="duotone" />;
    case "calendar":
      return <CalendarBlank size={17} weight="duotone" />;
    case "research":
      return <FileMagnifyingGlass size={17} weight="duotone" />;
    case "activity":
      return <Pulse size={17} weight="duotone" />;
    case "settings":
      return <GearSix size={17} weight="duotone" />;
  }
}

const GROUP_ORDER: NavGroup[] = ["MAIN", "WORKSPACE", "SYSTEM"];

export function AppShell({ children }: { children: ReactNode }) {
  const { currentRoute, navigate } = useRouter();
  const { loadStatus, data, refresh } = useSystemStatus();
  const [searchQuery, setSearchQuery] = useState("");
  const [searchFilter, setSearchFilter] = useState<SearchSourceType | "all">("all");
  const [globalHits, setGlobalHits] = useState<GlobalSearchHit[]>([]);
  const [searchWarnings, setSearchWarnings] = useState<string[]>([]);
  const [searchingGlobal, setSearchingGlobal] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [noticesOpen, setNoticesOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const globalSearchReady = Boolean(data?.capabilities.global_search?.available);

  useEffect(() => {
    const cleanQ = searchQuery.trim();
    if (!searchOpen || !globalSearchReady || cleanQ.length < 2) {
      setGlobalHits([]);
      setSearchWarnings([]);
      setSearchingGlobal(false);
      return;
    }
    const controller = new AbortController();
    setSearchingGlobal(true);
    const timer = window.setTimeout(() => {
      void fetchGlobalSearch(
        {
          q: cleanQ,
          source_type: searchFilter === "all" ? undefined : searchFilter,
          limit: 8,
        },
        { signal: controller.signal },
      )
        .then((res) => {
          setGlobalHits(res.items);
          setSearchWarnings(res.warnings);
        })
        .catch((err) => {
          if (err instanceof ApiClientError && err.isAborted) return;
          setGlobalHits([]);
        })
        .finally(() => {
          setSearchingGlobal(false);
        });
    }, 120);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [searchOpen, globalSearchReady, searchQuery, searchFilter]);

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
        route.summary.toLowerCase().includes(q),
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
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
              <circle cx="7" cy="7" r="2.6" fill="#F4F5F7" />
              <circle cx="17" cy="7" r="2.6" fill="#F57C31" />
              <circle cx="7" cy="17" r="2.6" fill="#10B981" />
              <circle cx="17" cy="17" r="2.6" fill="#F4F5F7" />
            </svg>
          </div>
          <span className="atlas-brand-name">ATLAS</span>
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
                          <RouteIcon id={route.id} />
                          <span>{route.label}</span>
                        </a>
                      </li>
                    );
                  })}
                </ul>
              </div>
            );
          })}
        </nav>

        <div className="atlas-sidebar-footer" aria-live="polite">
          <div className="atlas-status-pill">
            <span className={`atlas-status-dot ${statusDotClass}`} />
            <span>{statusHeadline}</span>
          </div>
          <p className="atlas-sidebar-meta">
            {data ? `127.0.0.1 • v${data.version}` : "127.0.0.1 • local"}
          </p>
        </div>
      </aside>

      <div className="atlas-main-wrap">
        <header className="atlas-topbar">
          <form
            className="atlas-search-form"
            role="search"
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                setSearchOpen(false);
              }
            }}
            onSubmit={(e) => {
              e.preventDefault();
              if (globalHits.length > 0) {
                navigate(globalHits[0].route_id);
                setSearchOpen(false);
                setSearchQuery("");
                return;
              }
              if (filteredRoutes.length > 0) {
                handleSelectRoute(filteredRoutes[0]);
              }
            }}
          >
            <span className="atlas-search-icon" aria-hidden="true">
              <MagnifyingGlass size={16} />
            </span>
            <input
              ref={searchInputRef}
              type="search"
              className="atlas-search-input"
              placeholder="Search or jump to a view"
              aria-label="Search or jump to a view"
              value={searchQuery}
              onFocus={() => setSearchOpen(true)}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setSearchOpen(true);
              }}
            />
            <span className="atlas-kbd" aria-hidden="true">
              Ctrl K
            </span>

            {searchOpen && (
              <div
                className="atlas-search-popover"
                role="listbox"
                aria-label="Workspace views"
              >
                {globalSearchReady && (
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                      padding: "6px 10px",
                      borderBottom: "1px solid rgba(255,255,255,0.08)",
                    }}
                  >
                    <span className="atlas-tag-muted">Filter source</span>
                    <select
                      aria-label="Filter global search source"
                      value={searchFilter}
                      onChange={(e) =>
                        setSearchFilter(e.target.value as SearchSourceType | "all")
                      }
                      style={{
                        background: "var(--surface-inset)",
                        color: "var(--text-primary)",
                        border: "1px solid rgba(255,255,255,0.12)",
                        borderRadius: 6,
                        padding: "2px 6px",
                        fontSize: "0.75rem",
                      }}
                    >
                      <option value="all">All Sources</option>
                      <option value="project">Projects</option>
                      <option value="task">Tasks</option>
                      <option value="decision">Decisions</option>
                      <option value="document">Documents</option>
                      <option value="email">Emails</option>
                      <option value="calendar_event">Calendar</option>
                      <option value="github">GitHub</option>
                    </select>
                  </div>
                )}

                {globalSearchReady && searchQuery.trim().length >= 2 && (
                  <div style={{ borderBottom: "1px solid rgba(255,255,255,0.08)" }}>
                    {searchingGlobal ? (
                      <p className="atlas-search-note">Searching workspace...</p>
                    ) : globalHits.length > 0 ? (
                      globalHits.map((hit) => (
                        <button
                          key={`${hit.source_type}-${hit.id}`}
                          type="button"
                          className="atlas-search-item"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            navigate(hit.route_id);
                            setSearchOpen(false);
                            setSearchQuery("");
                          }}
                        >
                          <span style={{ textAlign: "left" }}>
                            <strong style={{ display: "block", fontSize: "0.82rem" }}>
                              {hit.title}
                            </strong>
                            <span
                              className="atlas-tag-muted"
                              style={{ display: "block", fontSize: "0.72rem" }}
                            >
                              {hit.snippet} • {hit.provenance}
                              {hit.observed_at
                                ? ` • ${new Date(hit.observed_at).toLocaleDateString()}`
                                : ""}
                            </span>
                          </span>
                          <span className="atlas-tag green">{hit.source_type}</span>
                        </button>
                      ))
                    ) : (
                      <p className="atlas-search-note">
                        No matching records or documents.
                      </p>
                    )}
                    {searchWarnings.length > 0 && (
                      <p
                        className="atlas-search-note"
                        style={{ color: "var(--accent-warm)", fontSize: "0.72rem" }}
                      >
                        {searchWarnings[0]}
                      </p>
                    )}
                  </div>
                )}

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
                        {route.implemented ? "Ready" : "Pending"}
                      </span>
                    </button>
                  ))
                ) : (
                  <p className="atlas-search-note">No matching views.</p>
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
              Check Status
            </button>
            <button
              type="button"
              className="atlas-icon-btn"
              aria-label="System notices"
              aria-expanded={noticesOpen}
              onClick={() => setNoticesOpen((prev) => !prev)}
            >
              <Bell size={17} />
            </button>
            <div className="atlas-avatar-badge" aria-label="Local workspace">
              AT
            </div>

            {noticesOpen && (
              <div
                className="atlas-search-popover"
                style={{ left: "auto", right: 0, width: 260, padding: 14 }}
                role="dialog"
                aria-label="System notices"
              >
                <p className="atlas-inset-title" style={{ marginBottom: 4 }}>
                  No alerts
                </p>
                <p className="atlas-empty-desc">
                  All scheduled syncs and approvals are idle.
                </p>
              </div>
            )}
          </div>
        </header>

        <main className="atlas-main-panel">{children}</main>
      </div>
    </div>
  );
}
