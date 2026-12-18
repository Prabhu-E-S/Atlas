import { AppShell } from "./app/AppShell";
import { RouterProvider, useRouter } from "./app/router";
import { ActivityView } from "./features/activity/ActivityView";
import { CalendarView } from "./features/calendar/CalendarView";
import { AskAtlasView } from "./features/chat/AskAtlasView";
import { InboxView } from "./features/inbox/InboxView";
import { NotImplementedView } from "./features/placeholders/NotImplementedView";
import { ProjectsView } from "./features/projects/ProjectsView";
import { ResearchView } from "./features/research/ResearchView";
import { OverviewDashboard } from "./features/system/OverviewDashboard";
import { SettingsSystemView } from "./features/system/SettingsSystemView";
import { SystemStatusProvider } from "./features/system/SystemStatusContext";
import { TasksView } from "./features/tasks/TasksView";

function ActiveRouteView() {
  const { currentRoute } = useRouter();

  if (currentRoute.id === "overview") {
    return <OverviewDashboard />;
  }
  if (currentRoute.id === "ask") {
    return <AskAtlasView />;
  }
  if (currentRoute.id === "projects") {
    return <ProjectsView />;
  }
  if (currentRoute.id === "tasks") {
    return <TasksView />;
  }
  if (currentRoute.id === "inbox") {
    return <InboxView />;
  }
  if (currentRoute.id === "calendar") {
    return <CalendarView />;
  }
  if (currentRoute.id === "research") {
    return <ResearchView />;
  }
  if (currentRoute.id === "activity") {
    return <ActivityView />;
  }
  if (currentRoute.id === "settings") {
    return <SettingsSystemView />;
  }
  return <NotImplementedView route={currentRoute} />;
}

export function App() {
  return (
    <RouterProvider>
      <SystemStatusProvider>
        <AppShell>
          <ActiveRouteView />
        </AppShell>
      </SystemStatusProvider>
    </RouterProvider>
  );
}

export default App;
