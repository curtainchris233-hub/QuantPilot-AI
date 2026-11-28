"use client";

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
import { ApiError, fetchHealth, type SystemHealth } from "@/lib/api";

export type ViewerRole = "admin" | "local_owner" | "public";
export type AccessTier =
  | "CHECKING"
  | "LOCAL_RESEARCH"
  | "LOCAL_DEV"
  | "ADMIN"
  | "PUBLIC_READ_ONLY";
export type RuntimeMode = "local_research" | "cloud" | "development";
export type UnifiedHealthState =
  | "checking"
  | "ok"
  | "degraded"
  | "stale"
  | "restricted"
  | "offline";

export type ViewerUser = {
  name?: string | null;
  email?: string | null;
  role?: string | null;
} | null;

export type ViewerContextValue = {
  ready: boolean;
  role: ViewerRole;
  accessTier: AccessTier;
  runtimeMode: RuntimeMode;
  gatewayAuthEnabled: boolean;
  canAccessPrivate: boolean;
  canMutate: boolean;
  canMutateLocalResearch: boolean;
  canExecuteLive: boolean;
  isOffline: boolean;
  isVisitor: boolean;
  user: ViewerUser;
  health: SystemHealth | null;
  healthStatus: UnifiedHealthState;
  healthStatusLabelZh: string;
  healthImpactNoteZh: string;
  lastHealthCheckedAt: string | null;
  healthError: string | null;
  refreshViewer: () => Promise<void>;
  refreshHealth: () => Promise<void>;
};

const DEFAULT_VIEWER: ViewerContextValue = {
  ready: false,
  role: "public",
  accessTier: "CHECKING",
  runtimeMode: "development",
  gatewayAuthEnabled: true,
  canAccessPrivate: false,
  canMutate: false,
  canMutateLocalResearch: false,
  canExecuteLive: false,
  isOffline: false,
  isVisitor: false,
  user: null,
  health: null,
  healthStatus: "checking",
  healthStatusLabelZh: "正在检测服务状态…",
  healthImpactNoteZh: "正在核对后端与数据源连接。",
  lastHealthCheckedAt: null,
  healthError: null,
  refreshViewer: async () => {},
  refreshHealth: async () => {},
};

const ViewerContext = createContext<ViewerContextValue>(DEFAULT_VIEWER);

function normalizeRuntimeMode(raw?: string | null): RuntimeMode {
  const s = (raw || "").trim().toLowerCase().replace(/-/g, "_");
  if (s === "local_research") return "local_research";
  if (s === "cloud" || s === "production" || s === "prod") return "cloud";
  return "development";
}

function deriveHealthStatus(
  health: SystemHealth | null,
  consecutiveFailures: number,
  restrictedError: boolean,
  lastOkMs: number | null,
  navigatorOffline: boolean,
): { state: UnifiedHealthState; label: string; impact: string } {
  if (navigatorOffline) {
    return {
      state: "offline",
      label: "离线快照模式",
      impact: "当前网络已断开，已切换为本地缓存快照只读/研究视图，实时行情更新与云端同步暂不可用。",
    };
  }
  if (restrictedError) {
    return {
      state: "restricted",
      label: "公开只读 · 诊断受限",
      impact: "公共行情、研报、选股与回测正常可用；内部运行诊断仅向管理员开放。",
    };
  }
  if (!health) {
    if (consecutiveFailures > 0) {
      return {
        state: "offline",
        label: "后端服务不可达",
        impact: "实时行情、研报与回测请求暂时无法连接量化引擎，请点击排查或稍后重试。",
      };
    }
    return {
      state: "checking",
      label: "正在检测服务状态…",
      impact: "正在核对数据库、行情源与后台任务连接。",
    };
  }

  if (consecutiveFailures >= 2) {
    return {
      state: "offline",
      label: "后端连接中断",
      impact: "连续多次探针失败，当前保留上次快照，实时操作暂不可用。",
    };
  }

  if (consecutiveFailures === 1 || (lastOkMs !== null && Date.now() - lastOkMs > 180_000)) {
    return {
      state: "stale",
      label: "状态快照待刷新",
      impact: "最近一次探针超时或快照已超过 3 分钟，已保留上次有效健康记录以防误报抖动。",
    };
  }

  const subV2 = health.subsystems_v2;
  const mktStatus = String(
    subV2?.data_feeds?.status || health.subsystems?.market_data?.status || "",
  ).toUpperCase();
  const schedStatus = String(
    subV2?.background_scan?.status || health.subsystems?.scheduler_worker?.status || "",
  ).toUpperCase();
  const anySubDegraded = mktStatus === "DEGRADED" || schedStatus === "DEGRADED";

  if (!health.database_connected || health.status !== "HEALTHY" || anySubDegraded) {
    return {
      state: "degraded",
      label: "部分子系统降级",
      impact: !health.database_connected
        ? "数据库连接异常，历史缓存与私有记录受影响。"
        : mktStatus === "DEGRADED"
          ? "部分上游行情源处于冷却降级，系统已自动切换备用源或缓存快照。"
          : "后台定时调度心跳延迟，前台公开研究与回测仍可正常使用。",
    };
  }

  return {
    state: "ok",
    label: "系统运行正常",
    impact: "行情网关、数据库与风控服务在线。",
  };
}

export function ViewerCapabilitiesProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [role, setRole] = useState<ViewerRole>("public");
  const [accessTier, setAccessTier] = useState<AccessTier>("CHECKING");
  const [runtimeMode, setRuntimeMode] = useState<RuntimeMode>("development");
  const [gatewayAuthEnabled, setGatewayAuthEnabled] = useState(true);
  const [canAccessPrivate, setCanAccessPrivate] = useState(false);
  const [canMutate, setCanMutate] = useState(false);
  const [canMutateLocalResearch, setCanMutateLocalResearch] = useState(false);
  const [canExecuteLive, setCanExecuteLive] = useState(false);
  const [navigatorOffline, setNavigatorOffline] = useState(false);
  const [user, setUser] = useState<ViewerUser>(null);

  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [consecutiveFailures, setConsecutiveFailures] = useState(0);
  const [restrictedError, setRestrictedError] = useState(false);
  const [lastHealthCheckedAt, setLastHealthCheckedAt] = useState<string | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const lastOkMsRef = useRef<number | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const syncOnline = () => setNavigatorOffline(window.navigator.onLine === false);
    syncOnline();
    window.addEventListener("online", syncOnline);
    window.addEventListener("offline", syncOnline);
    return () => {
      window.removeEventListener("online", syncOnline);
      window.removeEventListener("offline", syncOnline);
    };
  }, []);

  const refreshViewer = useCallback(async () => {
    try {
      const res = await fetch("/api/qp/session", { cache: "no-store" });
      if (res.ok) {
        const data = (await res.json()) as {
          gateway_auth_enabled?: boolean;
          role?: ViewerRole;
          runtime_mode?: string;
          can_access_private?: boolean;
          can_mutate?: boolean;
          can_mutate_local_research?: boolean;
          can_execute_live?: boolean;
          access_tier?: AccessTier;
          user?: ViewerUser;
        };
        const authOn = Boolean(data.gateway_auth_enabled);
        const mode = normalizeRuntimeMode(data.runtime_mode);
        const isLocalResearch = mode === "local_research" || data.role === "local_owner";
        const priv = Boolean(data.can_access_private);
        const mut = Boolean(data.can_mutate);
        setGatewayAuthEnabled(authOn);
        setRuntimeMode(mode);
        setCanAccessPrivate(priv);
        setCanMutate(mut);
        setCanMutateLocalResearch(
          data.can_mutate_local_research !== undefined ? Boolean(data.can_mutate_local_research) : mut,
        );
        setCanExecuteLive(
          isLocalResearch
            ? false
            : data.can_execute_live !== undefined
              ? Boolean(data.can_execute_live)
              : priv && (data.role === "admin" || !authOn),
        );
        setRole(data.role || (priv ? (authOn ? "admin" : "local_owner") : "public"));
        setAccessTier(
          data.access_tier ||
            (isLocalResearch
              ? "LOCAL_RESEARCH"
              : !authOn
                ? "LOCAL_DEV"
                : priv
                  ? "ADMIN"
                  : "PUBLIC_READ_ONLY"),
        );
        setUser(data.user || null);
      }
    } catch {
      /* keep safe public fallback until health resolves */
    } finally {
      setReady(true);
    }
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const data = await fetchHealth();
      setHealth(data);
      setRestrictedError(false);
      setConsecutiveFailures(0);
      setHealthError(null);
      const checkedIso = data.checked_at || new Date().toISOString();
      setLastHealthCheckedAt(checkedIso);
      lastOkMsRef.current = Date.now();

      if (data.runtime_mode) {
        setRuntimeMode(normalizeRuntimeMode(data.runtime_mode));
      }

      if (data.auth_context) {
        const authOn = Boolean(data.auth_context.gateway_auth_enabled);
        const isLocalOwner =
          data.auth_context.viewer_role === "local_owner" ||
          data.runtime_mode === "local_research" ||
          data.auth_context.access_tier === "LOCAL_RESEARCH";
        const priv = isLocalOwner || !authOn || data.auth_context.viewer_role === "admin";
        setGatewayAuthEnabled(authOn);
        setCanAccessPrivate(priv);
        setCanMutate(priv);
        setCanMutateLocalResearch(priv);
        setCanExecuteLive(
          isLocalOwner
            ? false
            : data.auth_context.can_execute_live !== undefined
              ? Boolean(data.auth_context.can_execute_live)
              : priv && (data.auth_context.viewer_role === "admin" || !authOn),
        );
        setRole(
          isLocalOwner
            ? "local_owner"
            : priv
              ? authOn
                ? "admin"
                : "local_owner"
              : "public",
        );
        setAccessTier(
          (data.auth_context.access_tier as AccessTier) ||
            (isLocalOwner
              ? "LOCAL_RESEARCH"
              : !authOn
                ? "LOCAL_DEV"
                : priv
                  ? "ADMIN"
                  : "PUBLIC_READ_ONLY"),
        );
        setReady(true);
      }
    } catch (err) {
      const apiErr = err as ApiError;
      if (apiErr?.status === 401 || apiErr?.status === 403) {
        // P0-03: 401/403 must NEVER be misreported as backend offline!
        setRestrictedError(true);
        setConsecutiveFailures(0);
        setHealthError(null);
        setLastHealthCheckedAt(new Date().toISOString());
        return;
      }
      setConsecutiveFailures((c) => c + 1);
      setHealthError(apiErr?.message || "后端健康探针连接失败");
    }
  }, []);

  useEffect(() => {
    void refreshViewer();
    void refreshHealth();
    const intervalId = window.setInterval(() => {
      void refreshHealth();
    }, 60_000);
    const onAuthChanged = () => {
      void refreshViewer();
      void refreshHealth();
    };
    window.addEventListener("qp:auth-changed", onAuthChanged);
    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener("qp:auth-changed", onAuthChanged);
    };
  }, [refreshViewer, refreshHealth]);

  const derivedHealth = useMemo(
    () =>
      deriveHealthStatus(
        health,
        consecutiveFailures,
        restrictedError,
        lastOkMsRef.current,
        navigatorOffline,
      ),
    [health, consecutiveFailures, restrictedError, navigatorOffline],
  );

  const value = useMemo<ViewerContextValue>(
    () => ({
      ready,
      role,
      accessTier,
      runtimeMode,
      gatewayAuthEnabled,
      canAccessPrivate,
      canMutate,
      canMutateLocalResearch,
      canExecuteLive,
      isOffline: navigatorOffline || derivedHealth.state === "offline",
      isVisitor: ready && !canAccessPrivate,
      user,
      health,
      healthStatus: derivedHealth.state,
      healthStatusLabelZh: derivedHealth.label,
      healthImpactNoteZh: derivedHealth.impact,
      lastHealthCheckedAt,
      healthError,
      refreshViewer,
      refreshHealth,
    }),
    [
      ready,
      role,
      accessTier,
      runtimeMode,
      gatewayAuthEnabled,
      canAccessPrivate,
      canMutate,
      canMutateLocalResearch,
      canExecuteLive,
      navigatorOffline,
      user,
      health,
      derivedHealth,
      lastHealthCheckedAt,
      healthError,
      refreshViewer,
      refreshHealth,
    ],
  );

  return <ViewerContext.Provider value={value}>{children}</ViewerContext.Provider>;
}

export function useViewer(): ViewerContextValue {
  return useContext(ViewerContext);
}
