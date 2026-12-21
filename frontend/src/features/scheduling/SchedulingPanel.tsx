import { useCallback, useEffect, useState } from "react";
import { fetchSchedules, saveSchedule, runSchedule, type ScheduleState } from "../../services/api";
import { useSystemStatus } from "../system/SystemStatusContext";

const kinds = ["daily_briefing", "weekly_review", "deadline_scan", "github_sync", "gmail_sync", "calendar_sync", "integration_health_check"];
export function SchedulingPanel({ controls = false }: { controls?: boolean }) {
  const { data: system } = useSystemStatus();
  const ready = Boolean(system?.capabilities.scheduling?.available);
  const [data, setData] = useState<ScheduleState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState("daily_briefing");
  const [cron, setCron] = useState("0 9 * * *");
  const [zone, setZone] = useState("Asia/Kolkata");
  const [editing, setEditing] = useState<string>();
  const load = useCallback(async () => {
    try { setData(await fetchSchedules()); setError(""); }
    catch (e) { setError(e instanceof Error ? e.message : "Unable to load schedules."); }
  }, []);
  useEffect(() => {
    if (!ready) return;
    void load(); const timer = setInterval(() => void load(), 15000);
    return () => clearInterval(timer);
  }, [ready, load]);
  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    try { await fn(); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Schedule action failed."); }
    finally { setBusy(false); }
  }
  if (!ready) return null;
  return <section className="atlas-card atlas-scheduling" aria-label="Scheduled intelligence">
    <h2>Scheduled intelligence</h2>
    <p>{data?.notice ?? "Loading schedules…"}</p>
    {error && <p role="alert">{error}</p>}
    {data && <p role="status">Scheduler {data.running ? "running" : "stopped"}{data.error ? ` — ${data.error}` : ""}</p>}
    {controls && <form onSubmit={e => { e.preventDefault(); void act(async () => {
      await saveSchedule(editing ? {schedule_expression: cron, timezone: zone} :
        {job_type: kind, schedule_expression: cron, timezone: zone, enabled: true}, editing);
      setEditing(undefined);
    }); }}>
      <label>Job type<select value={kind} disabled={Boolean(editing)} onChange={e => setKind(e.target.value)}>
        {kinds.map(k => <option key={k}>{k}</option>)}</select></label>
      <label>Cron schedule<input required value={cron} onChange={e => setCron(e.target.value)} /></label>
      <label>Timezone<input required value={zone} onChange={e => setZone(e.target.value)} /></label>
      <p>Five fields: minute, hour, day, month, weekday. Monday=0; named weekdays are supported.</p>
      <button className="atlas-btn atlas-btn-light" disabled={busy}>{editing ? "Save schedule" : "Add schedule"}</button>
      {editing && <button type="button" onClick={() => setEditing(undefined)}>Cancel edit</button>}
    </form>}
    {data?.jobs.length === 0 && <p>No schedules configured. Add one in Settings to begin.</p>}
    {controls && data?.jobs.map(j => <article key={j.id}>
      <h3>{j.job_type.replaceAll("_", " ")}</h3>
      <p>{j.schedule_expression} · {j.timezone} · {j.enabled ? "Enabled" : "Paused"}</p>
      <p>Next: {j.next_run_at ? new Date(j.next_run_at).toLocaleString() : "Not scheduled"}</p>
      <button disabled={busy || !j.enabled} onClick={() => void act(() => runSchedule(j.id))}>Run now</button>{" "}
      <button disabled={busy} onClick={() => void act(() => saveSchedule({enabled: !j.enabled}, j.id))}>{j.enabled ? "Pause" : "Resume"}</button>{" "}
      <button disabled={busy} onClick={() => { setEditing(j.id); setKind(j.job_type); setCron(j.schedule_expression); setZone(j.timezone); }}>Edit schedule</button>
    </article>)}
    <h3>Recent runs and notifications</h3>
    {data?.runs.length === 0 && <p>No runs yet.</p>}
    {data?.runs.slice(0, 20).map(r => <details key={r.id}>
      <summary>{data.jobs.find(j => j.id === r.job_id)?.job_type.replaceAll("_", " ") ?? "Job"} — {r.status} · {new Date(r.created_at).toLocaleString()}</summary>
      <p>Attempt {r.attempt_count}{r.last_error ? ` · ${r.last_error}` : ""}</p>
      {r.next_attempt_at && <p>Retry after {new Date(r.next_attempt_at).toLocaleString()}</p>}
      {controls && r.status === "error" && <button disabled={busy} onClick={() => void act(() => runSchedule(r.job_id))}>Retry safe job</button>}
      {r.result?.generated_at && <p>Generated {new Date(r.result.generated_at).toLocaleString()}</p>}
      {r.result?.sections?.map(s => <div key={s.title}><h4>{s.title}</h4>{s.items.length === 0 && <p>No matching records.</p>}
        {s.items.map((i, n) => <p key={n}>{i.title} — {i.summary}<br /><small>{i.source_refs.join(" · ")}</small></p>)}</div>)}
      {r.result?.entries?.map((i, n) => <p key={n}>{i.title} — {i.status}<br /><small>{i.source_refs.join(" · ")}</small></p>)}
    </details>)}
    <button className="atlas-btn atlas-btn-light" disabled={busy} onClick={() => void load()}>Refresh schedules</button>
  </section>;
}
