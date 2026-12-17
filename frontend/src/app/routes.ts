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
}

export const APP_ROUTES: AppRoute[] = [
  {
    id: "overview",
    path: "/",
    label: "Overview",
    group: "MAIN",
    phase: "Phase 02",
    implemented: true,
    summary: "Workspace overview and live backend runtime status.",
  },
  {
    id: "ask",
    path: "/ask",
    label: "Ask ATLAS",
    group: "MAIN",
    phase: "Phase 03",
    implemented: false,
    summary: "Local model chat with streaming responses and source citations.",
  },
  {
    id: "projects",
    path: "/projects",
    label: "Projects",
    group: "MAIN",
    phase: "Phase 05",
    implemented: false,
    summary: "Local projects linked to tasks, decisions, and repositories.",
  },
  {
    id: "tasks",
    path: "/tasks",
    label: "Tasks",
    group: "MAIN",
    phase: "Phase 05",
    implemented: false,
    summary: "Actionable commitments, deadlines, and controlled execution plans.",
  },
  {
    id: "inbox",
    path: "/inbox",
    label: "Inbox",
    group: "WORKSPACE",
    phase: "Phase 11",
    implemented: false,
    summary: "Read-only email triage and extracted action candidates.",
  },
  {
    id: "calendar",
    path: "/calendar",
    label: "Calendar",
    group: "WORKSPACE",
    phase: "Phase 11",
    implemented: false,
    summary: "Upcoming events, deadlines, and schedule conflicts.",
  },
  {
    id: "research",
    path: "/research",
    label: "Research",
    group: "WORKSPACE",
    phase: "Phase 06",
    implemented: false,
    summary: "Local document imports, passage search, and source previews.",
  },
  {
    id: "activity",
    path: "/activity",
    label: "Activity",
    group: "SYSTEM",
    phase: "Phase 08",
    implemented: false,
    summary: "Workflow timeline, sync runs, tool executions, and approvals.",
  },
  {
    id: "settings",
    path: "/settings",
    label: "Settings",
    group: "SYSTEM",
    phase: "Phase 02",
    implemented: true,
    summary: "Local runtime diagnostics and workspace preferences.",
  },
];

export function matchRoute(pathname: string): AppRoute {
  const normalized =
    pathname === "/" ? "/" : pathname.replace(/\/+$/, "").toLowerCase();
  return (
    APP_ROUTES.find((route) => route.path === normalized) ?? APP_ROUTES[0]
  );
}
