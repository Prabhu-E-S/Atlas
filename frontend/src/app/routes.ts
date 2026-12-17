export type RouteId =
  | "overview"
  | "ask"
  | "projects"
  | "inbox"
  | "calendar"
  | "research"
  | "tasks"
  | "activity"
  | "settings";

export type NavGroup = "MAIN" | "WORKSPACE" | "SYSTEM";

export interface AppRoute {
  id: RouteId;
  path: string;
  label: string;
  group: NavGroup;
  phase: string;
  implemented: boolean;
  summary: string;
  prerequisites: string;
}

export const APP_ROUTES: AppRoute[] = [
  {
    id: "overview",
    path: "/",
    label: "Overview",
    group: "MAIN",
    phase: "Phase 02",
    implemented: true,
    summary:
      "Live local workspace status, service reachability, and honest capability overview.",
    prerequisites: "Phase 01–02 FastAPI shell and Vite React client.",
  },
  {
    id: "ask",
    path: "/ask",
    label: "Ask ATLAS",
    group: "MAIN",
    phase: "Phase 03",
    implemented: false,
    summary:
      "Streaming chat interface backed by your local Ollama model and ModelService.",
    prerequisites: "Phase 03 local AI inference and Phase 04 persistent conversations.",
  },
  {
    id: "projects",
    path: "/projects",
    label: "Projects",
    group: "MAIN",
    phase: "Phase 05",
    implemented: false,
    summary:
      "Canonical local projects linked to tasks, decisions, and read-only GitHub repositories.",
    prerequisites: "Phase 04 PostgreSQL storage, Phase 05 context engine, and Phase 10 GitHub sync.",
  },
  {
    id: "tasks",
    path: "/tasks",
    label: "Tasks",
    group: "MAIN",
    phase: "Phase 05",
    implemented: false,
    summary:
      "Structured commitments, due dates, priorities, source evidence links, and controlled action plans.",
    prerequisites: "Phase 05 structured context engine and Phase 12 controlled execution.",
  },
  {
    id: "inbox",
    path: "/inbox",
    label: "Inbox",
    group: "WORKSPACE",
    phase: "Phase 11",
    implemented: false,
    summary:
      "Read-only Gmail summary view with evidence-linked candidate action item extraction.",
    prerequisites: "Phase 05 provenance records and Phase 11 read-only Google OAuth.",
  },
  {
    id: "calendar",
    path: "/calendar",
    label: "Calendar",
    group: "WORKSPACE",
    phase: "Phase 11",
    implemented: false,
    summary:
      "Timezone-aware upcoming events, deadlines, and schedule conflict visibility.",
    prerequisites: "Phase 05 events model and Phase 11 read-only Google Calendar sync.",
  },
  {
    id: "research",
    path: "/research",
    label: "Research",
    group: "WORKSPACE",
    phase: "Phase 06",
    implemented: false,
    summary:
      "User-selected local document library, chunk retrieval, and page/section citations.",
    prerequisites: "Phase 06 local document parser pipeline and local embeddings.",
  },
  {
    id: "activity",
    path: "/activity",
    label: "Activity",
    group: "SYSTEM",
    phase: "Phase 08",
    implemented: false,
    summary:
      "Audit trail of workflow runs, harness tool calls, sync jobs, and pending approvals.",
    prerequisites: "Phase 07 agent harness audit logs, Phase 08 LangGraph, and Phase 13 scheduler.",
  },
  {
    id: "settings",
    path: "/settings",
    label: "Settings",
    group: "SYSTEM",
    phase: "Phase 02",
    implemented: true,
    summary:
      "Live backend status diagnostics, service reachability, and future local configuration areas.",
    prerequisites: "Phase 02 system status endpoint; full controls added in Phases 03–15.",
  },
];

export function matchRoute(pathname: string): AppRoute {
  const normalized =
    pathname === "/" ? "/" : pathname.replace(/\/+$/, "").toLowerCase();
  return (
    APP_ROUTES.find((route) => route.path === normalized) ?? APP_ROUTES[0]
  );
}

