import { ArrowsClockwise } from "@phosphor-icons/react/dist/icons/ArrowsClockwise";
import { CalendarBlank } from "@phosphor-icons/react/dist/icons/CalendarBlank";
import { LinkSimple } from "@phosphor-icons/react/dist/icons/LinkSimple";
import { WarningCircle } from "@phosphor-icons/react/dist/icons/WarningCircle";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "../../app/router";
import {
  ApiClientError,
  fetchGoogleCalendarEvents,
  fetchGoogleStatus,
  fetchProjects,
  linkGoogleEventToProject,
  syncGoogleSources,
  type GoogleCalendarEventRecord,
  type GoogleStatusResponse,
  type ProjectRecord,
} from "../../services/api";
import { useSystemStatus } from "../system/SystemStatusContext";

function formatEventWindow(ev: GoogleCalendarEventRecord): string {
  if (ev.is_all_day) {
    return `${new Date(ev.start_at).toLocaleDateString()} • All Day`;
  }
  const startStr = new Date(ev.start_at).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  const endStr = new Date(ev.end_at).toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
  });
  return `${startStr} – ${endStr} (${ev.timezone || "UTC"})`;
}

export function CalendarView() {
  const { navigate } = useRouter();
  const { data: systemStatus } = useSystemStatus();
  const googleReady = Boolean(
    systemStatus?.capabilities.integrations?.available &&
      systemStatus?.capabilities.integrations?.phase === "Phase 11",
  );

  const [googleStatus, setGoogleStatus] = useState<GoogleStatusResponse | null>(null);
  const [events, setEvents] = useState<GoogleCalendarEventRecord[]>([]);
  const [conflictCount, setConflictCount] = useState(0);
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadCalendar = useCallback(
    async (signal?: AbortSignal) => {
      if (!googleReady) return;
      setError(null);
      try {
        const [st, evRes, projRes] = await Promise.all([
          fetchGoogleStatus({ signal }),
          fetchGoogleCalendarEvents({ limit: 80 }, { signal }),
          fetchProjects({ limit: 50, offset: 0 }, { signal }),
        ]);
        setGoogleStatus(st);
        setEvents(evRes.items);
        setConflictCount(evRes.conflict_count);
        setProjects(projRes.items);
      } catch (err) {
        if (err instanceof ApiClientError && err.isAborted) return;
        setError(
          err instanceof ApiClientError ? err.message : "Failed to load calendar events.",
        );
      }
    },
    [googleReady],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadCalendar(controller.signal);
    return () => controller.abort();
  }, [loadCalendar]);

  const handleSyncCalendar = async () => {
    if (isSyncing) return;
    setIsSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const res = await syncGoogleSources({ sync_gmail: false, sync_calendar: true });
      setNotice(
        `Synced Google Calendar cleanly (${res.runs[0]?.items_upserted ?? 0} updated).`,
      );
      await loadCalendar();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Calendar sync failed.");
    } finally {
      setIsSyncing(false);
    }
  };

  const handleLinkProject = async (eventId: string, projectId: string) => {
    if (busyId) return;
    setBusyId(eventId);
    setError(null);
    try {
      await linkGoogleEventToProject(eventId, projectId || null);
      await loadCalendar();
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : "Failed to link calendar event.",
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="atlas-page">
      <div className="atlas-welcome-row">
        <div>
          <h1 className="atlas-page-title">Calendar</h1>
          <p className="atlas-welcome-subtitle">
            Read-only schedule commitments, timezone normalization, recurrence, and overlap checks
          </p>
        </div>
        <div className="atlas-topbar-actions">
          {googleStatus?.connected && (
            <button
              type="button"
              className="atlas-btn atlas-btn-light"
              disabled={isSyncing}
              onClick={() => void handleSyncCalendar()}
            >
              <ArrowsClockwise size={14} weight="bold" />
              {isSyncing ? "Syncing..." : "Sync Calendar"}
            </button>
          )}
          <button
            type="button"
            className="atlas-btn atlas-btn-elevated"
            onClick={() => navigate("settings")}
          >
            Google Settings
          </button>
        </div>
      </div>

      {error && (
        <div className="atlas-error-banner" role="alert">
          <span className="atlas-error-banner-desc">{error}</span>
        </div>
      )}

      {notice && (
        <div className="atlas-evidence-item">
          <strong style={{ color: "var(--accent-green)", fontSize: "0.85rem" }}>{notice}</strong>
        </div>
      )}

      {conflictCount > 0 && (
        <div className="atlas-evidence-item" role="status">
          <strong
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              color: "var(--accent-warm)",
              fontSize: "0.88rem",
            }}
          >
            <WarningCircle size={16} weight="bold" />
            {conflictCount} overlapping timed event(s) detected in your schedule
          </strong>
        </div>
      )}

      {!googleStatus?.connected && events.length === 0 ? (
        <section className="atlas-card" aria-label="Calendar empty state">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title">No Google Calendar connected</h2>
              <p className="atlas-card-subtitle">
                Authorize read-only Google OAuth PKCE in Settings to sync upcoming events, focus
                windows, and schedule conflicts.
              </p>
            </div>
            <span className="atlas-tag">Read-Only</span>
          </div>
          <button
            type="button"
            className="atlas-btn atlas-btn-light"
            onClick={() => navigate("settings")}
          >
            Connect Google in Settings
          </button>
        </section>
      ) : (
        <section className="atlas-card" aria-label="Google Calendar events">
          <div className="atlas-card-header">
            <div>
              <h2 className="atlas-card-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <CalendarBlank size={17} />
                Upcoming &amp; Recent Events ({events.length})
              </h2>
              <p className="atlas-card-subtitle">
                Timezone-aware schedule synced from your primary Google Calendar
              </p>
            </div>
            <span className="atlas-tag">{conflictCount} conflicts</span>
          </div>

          {events.length === 0 ? (
            <p className="atlas-empty-desc">No calendar events found in the configured window.</p>
          ) : (
            <div className="atlas-briefing-list">
              {events.map((ev) => (
                <article key={ev.id} className="atlas-evidence-item">
                  <div className="atlas-light-header">
                    <span className="atlas-briefing-left">
                      <strong style={{ fontSize: "0.9rem" }}>{ev.title}</strong>
                      {ev.is_all_day && <span className="atlas-tag">All Day</span>}
                      {ev.recurrence_rule && <span className="atlas-tag">Recurring</span>}
                      {ev.has_conflict && <span className="atlas-tag warm">Overlap Conflict</span>}
                      {ev.status !== "confirmed" && <span className="atlas-tag">{ev.status}</span>}
                    </span>
                    <span className="atlas-tag-muted">{formatEventWindow(ev)}</span>
                  </div>

                  {ev.location && (
                    <p className="atlas-tag-muted" style={{ marginTop: 4 }}>
                      Location: {ev.location}
                    </p>
                  )}
                  {ev.recurrence_rule && (
                    <p className="atlas-tag-muted" style={{ marginTop: 4 }}>
                      Recurrence: {ev.recurrence_rule}
                    </p>
                  )}
                  {ev.description && (
                    <p className="atlas-empty-desc" style={{ marginTop: 6 }}>
                      {ev.description}
                    </p>
                  )}
                  {ev.attendees.length > 0 && (
                    <p className="atlas-tag-muted" style={{ marginTop: 4 }}>
                      Attendees: {ev.attendees.slice(0, 5).join(", ")}
                    </p>
                  )}
                  {ev.match_reason && !ev.linked_project_id && (
                    <p className="atlas-tag-muted" style={{ marginTop: 4 }}>
                      Suggested project ({ev.suggested_project_name}): {ev.match_reason}
                    </p>
                  )}

                  <div className="atlas-form-inline" style={{ marginTop: 8 }}>
                    <span className="atlas-briefing-left">
                      <LinkSimple size={14} />
                      <select
                        aria-label={`Project link for event ${ev.title}`}
                        value={ev.linked_project_id || ""}
                        disabled={busyId === ev.id}
                        onChange={(e) => void handleLinkProject(ev.id, e.target.value)}
                      >
                        <option value="">No project linked</option>
                        {projects.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </span>
                    {ev.html_url && (
                      <a
                        href={ev.html_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="atlas-card-link"
                      >
                        Open Event
                      </a>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
