import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiClientError,
  fetchSystemStatus,
  type SystemStatusResponse,
} from "../../services/api";

export type LoadStatus = "loading" | "ready" | "error";

interface SystemStatusContextValue {
  loadStatus: LoadStatus;
  data: SystemStatusResponse | null;
  error: ApiClientError | null;
  latencyMs: number | null;
  lastCheckedAt: string | null;
  refresh: () => void;
}

const SystemStatusContext = createContext<SystemStatusContextValue | null>(
  null,
);

export function SystemStatusProvider({ children }: { children: ReactNode }) {
  const [loadStatus, setLoadStatus] = useState<LoadStatus>("loading");
  const [data, setData] = useState<SystemStatusResponse | null>(null);
  const [error, setError] = useState<ApiClientError | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [lastCheckedAt, setLastCheckedAt] = useState<string | null>(null);
  const activeControllerRef = useRef<AbortController | null>(null);

  const runCheck = useCallback(async () => {
    activeControllerRef.current?.abort();
    const controller = new AbortController();
    activeControllerRef.current = controller;

    setLoadStatus("loading");
    setError(null);

    try {
      const result = await fetchSystemStatus({ signal: controller.signal });
      if (controller.signal.aborted) {
        return;
      }
      setData(result.data);
      setLatencyMs(result.latencyMs);
      setLastCheckedAt(new Date().toLocaleTimeString());
      setLoadStatus("ready");
    } catch (err) {
      if (err instanceof ApiClientError && err.isAborted) {
        return;
      }
      const normalized =
        err instanceof ApiClientError
          ? err
          : new ApiClientError({
              code: "unknown_error",
              message: "Unexpected error checking local backend.",
            });
      setError(normalized);
      setLoadStatus("error");
      setLastCheckedAt(new Date().toLocaleTimeString());
    }
  }, []);

  useEffect(() => {
    void runCheck();
    return () => {
      activeControllerRef.current?.abort();
    };
  }, [runCheck]);

  const refresh = useCallback(() => {
    void runCheck();
  }, [runCheck]);

  const value = useMemo(
    () => ({
      loadStatus,
      data,
      error,
      latencyMs,
      lastCheckedAt,
      refresh,
    }),
    [loadStatus, data, error, latencyMs, lastCheckedAt, refresh],
  );

  return (
    <SystemStatusContext.Provider value={value}>
      {children}
    </SystemStatusContext.Provider>
  );
}

export function useSystemStatus(): SystemStatusContextValue {
  const ctx = useContext(SystemStatusContext);
  if (!ctx) {
    throw new Error("useSystemStatus must be used inside SystemStatusProvider");
  }
  return ctx;
}

