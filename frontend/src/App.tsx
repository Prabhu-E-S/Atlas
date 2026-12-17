import { AppShell } from "./app/AppShell";
import { RouterProvider, useRouter } from "./app/router";
import { NotImplementedView } from "./features/placeholders/NotImplementedView";
import { OverviewDashboard } from "./features/system/OverviewDashboard";
import { SettingsSystemView } from "./features/system/SettingsSystemView";
import { SystemStatusProvider } from "./features/system/SystemStatusContext";

function ActiveRouteView() {
  const { currentRoute } = useRouter();

  if (currentRoute.id === "overview") {
    return <OverviewDashboard />;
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
