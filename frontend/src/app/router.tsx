import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { APP_ROUTES, matchRoute, type AppRoute, type RouteId } from "./routes";

interface RouterContextValue {
  currentRoute: AppRoute;
  navigate: (pathOrId: string | RouteId) => void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

export function RouterProvider({ children }: { children: ReactNode }) {
  const [pathname, setPathname] = useState<string>(() =>
    typeof window !== "undefined" ? window.location.pathname : "/",
  );

  useEffect(() => {
    const onPopState = () => {
      setPathname(window.location.pathname);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback((pathOrId: string | RouteId) => {
    const byId = APP_ROUTES.find((r) => r.id === pathOrId);
    const targetPath = byId ? byId.path : pathOrId;
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
      setPathname(targetPath);
    }
  }, []);

  const currentRoute = useMemo(() => matchRoute(pathname), [pathname]);

  const value = useMemo(
    () => ({ currentRoute, navigate }),
    [currentRoute, navigate],
  );

  return (
    <RouterContext.Provider value={value}>{children}</RouterContext.Provider>
  );
}

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error("useRouter must be used inside RouterProvider");
  }
  return ctx;
}

