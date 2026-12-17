import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const SAMPLE_STATUS = {
  status: "ok",
  request_id: "req-ui-001",
  app_name: "ATLAS",
  version: "0.1.0",
  environment: "development",
  phase: "phase-02",
  server_time: "2026-12-17T12:00:00Z",
  services: {
    backend_api: { status: "reachable", detail: "Serving /api/v1" },
    ollama: { status: "not_configured", detail: "Phase 03" },
    database: { status: "not_configured", detail: "Phase 04" },
  },
  capabilities: {
    system_status: { available: true, phase: "Phase 02", detail: "Active" },
    chat: { available: false, phase: "Phase 03", detail: "Deferred" },
  },
};

describe("ATLAS Phase 02 Dashboard Shell", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders navigation items, connects to /api/v1/system/status, and routes honestly", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(
        () =>
          new Promise((resolve) => {
            setTimeout(() => {
              resolve(
                new Response(JSON.stringify(SAMPLE_STATUS), {
                  status: 200,
                  headers: { "Content-Type": "application/json" },
                }),
              );
            }, 0);
          }),
      ),
    );

    render(<App />);

    const primaryNav = screen.getByRole("navigation", {
      name: "Primary navigation",
    });

    for (const label of [
      "Overview",
      "Ask ATLAS",
      "Projects",
      "Tasks",
      "Inbox",
      "Calendar",
      "Research",
      "Activity",
      "Settings",
    ]) {
      expect(
        within(primaryNav).getByRole("link", { name: new RegExp(label, "i") }),
      ).toBeInTheDocument();
    }

    await waitFor(() => {
      expect(screen.getByText("Backend Reachable")).toBeInTheDocument();
    });
    expect(screen.getAllByText("1/2").length).toBeGreaterThanOrEqual(1);

    fireEvent.click(within(primaryNav).getByRole("link", { name: /Ask ATLAS/i }));
    expect(screen.getByRole("heading", { name: "Ask ATLAS" })).toBeInTheDocument();
    expect(screen.getByText(/Not Implemented Yet/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Back to Overview/i }));
    expect(screen.getByText("Daily Briefing")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    expect(
      screen.getByRole("searchbox", { name: /Search or jump to a view/i }),
    ).toHaveFocus();
  });

  it("handles backend offline cleanly and recovers when user retries", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Connection refused"))
      .mockResolvedValueOnce(
        new Response(JSON.stringify(SAMPLE_STATUS), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    await waitFor(() => {
      expect(
        screen.getByText(/Backend unavailable/i),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("Backend Offline")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Retry connection/i }));

    await waitFor(() => {
      expect(screen.getByText("Backend Reachable")).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
