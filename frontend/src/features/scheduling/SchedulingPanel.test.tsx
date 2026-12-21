import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { SchedulingPanel } from "./SchedulingPanel";
import { fetchSchedules, runSchedule, saveSchedule } from "../../services/api";
vi.mock("../system/SystemStatusContext", () => ({useSystemStatus: () => ({data: {capabilities: {scheduling: {available: true}}}})}));
vi.mock("../../services/api", () => ({fetchSchedules: vi.fn(), runSchedule: vi.fn(), saveSchedule: vi.fn()}));
beforeEach(() => {
 vi.clearAllMocks();
 vi.mocked(fetchSchedules).mockResolvedValue({jobs: [{id: "one", job_type: "daily_briefing", enabled: true,
 schedule_expression: "0 9 * * *", timezone: "Asia/Kolkata", next_run_at: null}],
 runs: [{id: "run", job_id: "one", status: "success", attempt_count: 1, last_error: null,
 created_at: "2026-12-20T10:00:00Z", next_attempt_at: null, result: {sections: [{title: "Tasks", items: [{title: "Real task", summary: "Due soon", source_refs: ["task:fixture"]}]}]}}],
 running: true, error: null, notice: "Runs only while awake."});
});
it("shows persisted evidence and explicit schedule controls", async () => {
 render(<SchedulingPanel controls />);
 expect(await screen.findByText("Runs only while awake.")).toBeInTheDocument();
 expect(screen.getByText("task:fixture")).toBeInTheDocument();
 fireEvent.click(screen.getByText("Pause"));
 await waitFor(() => expect(saveSchedule).toHaveBeenCalledWith({enabled: false}, "one"));
 await waitFor(() => expect(screen.getByText("Run now")).not.toBeDisabled());
 fireEvent.click(screen.getByText("Run now"));
 await waitFor(() => expect(runSchedule).toHaveBeenCalledWith("one"));
});
it("shows API failures without claiming successful scheduling", async () => {
 vi.mocked(fetchSchedules).mockRejectedValue(new Error("Database offline"));
 render(<SchedulingPanel />);
 expect(await screen.findByRole("alert")).toHaveTextContent("Database offline");
 expect(screen.queryByText("Scheduler running")).not.toBeInTheDocument();
});
