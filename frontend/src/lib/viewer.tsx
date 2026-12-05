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
import {
  resolveAccessCapabilities,
  type AccessRole,
  type AccessTier,
  type NormalizedAccessCapabilities,
} from "@/lib/accessCapabilities";
import {
  deriveHealthStatus,
  type UnifiedHealthState,
} from "@/lib/healthStatus";

export { deriveHealthStatus } from "@/lib/healthStatus";
export type { UnifiedHealthState } from "@/lib/healthStatus";

export const HEALTH_CHANGED_EVENT = "qp:health-changed";

export type ViewerRole = AccessRole;
export type RuntimeMode = "local_research" | "cloud" | "development";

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
  /** Role-separated management capabilities. */
  canManageCloud: boolean;
  canManagePaperAccount: boolean;
  liveChannelEnabled: boolean;
  /** Backend-confirmed live capability, kept separate from the UI's hard lock. */
  canExecuteLive: boolean;
  /** This frontend never exposes a real-order action. */
  canPlaceRealOrders: false;
  requiresSecondConfirmation: boolean;
  liveRestrictionReason: string;
  /** Legacy aliases retained for older panels. */
  canMutate: boolean;
  canMutateLocalResearch: boolean;
  isOffline: boolean;
  isVisitor: boolean;
  user: ViewerUser;
  health: SystemHealth | null;
  healthStatus: UnifiedHealthState;
  healthStatusLabelZh: string;
  healthImpactNoteZh: string;
  lastHealthCheckedAt: string | null;
  healthError: string | null;
  sessionError: string | null;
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
  canManageCloud: false,
  canManagePaperAccount: false,
  liveChannelEnabled: false,
  canExecuteLive: false,
  canPlaceRealOrders: false,
  requiresSecondConfirmation: true,
  liveRestrictionReason: "LIVE_CAPABILITY_UNVERIFIED",
  canMutate: false,
  canMutateLocalResearch: false,
  isOffline: false,
  isVisitor: false,
  user: null,
  health: null,
  healthStatus: "checking",
  healthStatusLabelZh: "正在检测服务状态…",
  healthImpactNoteZh: "正在核对后端与数据源连接。",
  lastHealthCheckedAt: null,
  healthError: null,
  sessionError: null,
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

export function ViewerCapabilitiesProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [role, setRole] = useState<ViewerRole>("public");
  const [accessTier, setAccessTier] = useState<AccessTier>("CHECKING");
  const [runtimeMode, setRuntimeMode] = useState<RuntimeMode>("development");
  const [gatewayAuthEnabled, setGatewayAuthEnabled] = useState(true);
  const [canAccessPrivate, setCanAccessPrivate] = useState(false);
  const [canMutate, setCanMutate] = useState(false);
  const [canMutateLocalResearch, setCanMutateLocalResearch] = useState(false);
  const [accessCapabilities, setAccessCapabilities] = useState<NormalizedAccessCapabilities>(
    () => resolveAccessCapabilities(null),
  );
  const [navigatorOffline, setNavigatorOffline] = useState(false);
  const [user, setUser] = useState<ViewerUser>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);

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
      if (!res.ok) {
        let detail = "";
        try {
          const body = (await res.json()) as { detail?: unknown; message?: unknown };
          const candidate =
            typeof body.detail === "string"
              ? body.detail
              : typeof body.message === "string"
                ? body.message
                : "";
          detail = candidate ? `：${candidate}` : "";
        } catch {
          detail = "";
        }
        setSessionError(`会话与权限读取失败（HTTP ${res.status}）${detail}`);
        setRole("public");
        setAccessTier("PUBLIC_READ_ONLY");
        setCanAccessPrivate(false);
        setCanMutate(false);
        setCanMutateLocalResearch(false);
        setAccessCapabilities(resolveAccessCapabilities(null));
        setUser(null);
        return;
      }

      const data = (await res.json()) as {
        gateway_auth_enabled?: boolean;
        role?: ViewerRole;
        runtime_mode?: string;
        can_access_private?: boolean;
        can_mutate?: boolean;
        can_mutate_local_research?: boolean;
        can_manage_cloud?: boolean;
        can_manage_paper_account?: boolean;
        live_channel_enabled?: boolean;
        can_execute_live?: boolean;
        can_submit_live_order?: boolean;
        requires_second_confirmation?: boolean;
        live_restriction_reason?: string | null;
        access_tier?: AccessTier;
        user?: ViewerUser;
      };
      const authOn = Boolean(data.gateway_auth_enabled);
      const mode = normalizeRuntimeMode(data.runtime_mode);
      const priv = Boolean(data.can_access_private);
      const nextRole: ViewerRole =
        data.role === "admin" || data.role === "local_owner" || data.role === "public"
          ? data.role
          : "public";
      const capabilities = resolveAccessCapabilities(data, {
        role: nextRole,
        authenticated: priv,
      });
      const mut =
        data.can_mutate !== undefined
          ? Boolean(data.can_mutate)
          : capabilities.canManagePaperAccount;

      setGatewayAuthEnabled(authOn);
      setRuntimeMode(mode);
      setCanAccessPrivate(priv);
      setCanMutate(mut);
      setCanMutateLocalResearch(
        data.can_mutate_local_research !== undefined
          ? Boolean(data.can_mutate_local_research)
          : mut,
      );
      setAccessCapabilities(capabilities);
      setRole(nextRole);
      setAccessTier(
        data.access_tier ||
          (mode === "local_research"
            ? "LOCAL_RESEARCH"
            : !authOn
              ? "LOCAL_DEV"
              : priv
                ? "ADMIN"
                : "PUBLIC_READ_ONLY"),
      );
      setUser(data.user || null);
      setSessionError(null);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "无法连接会话状态接口，权限按最低级别处理。";
      setSessionError(`会话与权限读取失败：${message}`);
      setRole("public");
      setAccessTier("PUBLIC_READ_ONLY");
      setCanAccessPrivate(false);
      setCanMutate(false);
      setCanMutateLocalResearch(false);
      setAccessCapabilities(resolveAccessCapabilities(null));
      setUser(null);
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
      if (typeof window !== "undefined") {
        window.dispatchEvent(
          new CustomEvent<SystemHealth>(HEALTH_CHANGED_EVENT, { detail: data }),
        );
      }

      if (data.runtime_mode) {
        setRuntimeMode(normalizeRuntimeMode(data.runtime_mode));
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
      canManageCloud: accessCapabilities.canManageCloud,
      canManagePaperAccount: accessCapabilities.canManagePaperAccount,
      liveChannelEnabled: accessCapabilities.liveChannelEnabled,
      canExecuteLive: accessCapabilities.canExecuteLive,
      canPlaceRealOrders: false,
      requiresSecondConfirmation: accessCapabilities.requiresSecondConfirmation,
      liveRestrictionReason: accessCapabilities.liveRestrictionReason,
      canMutate,
      canMutateLocalResearch,
      isOffline: navigatorOffline || derivedHealth.state === "offline",
      isVisitor: ready && !canAccessPrivate,
      user,
      health,
      healthStatus: derivedHealth.state,
      healthStatusLabelZh: derivedHealth.label,
      healthImpactNoteZh: derivedHealth.impact,
      lastHealthCheckedAt,
      healthError,
      sessionError,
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
      accessCapabilities,
      canMutate,
      canMutateLocalResearch,
      navigatorOffline,
      user,
      health,
      derivedHealth,
      lastHealthCheckedAt,
      healthError,
      sessionError,
      refreshViewer,
      refreshHealth,
    ],
  );

  return <ViewerContext.Provider value={value}>{children}</ViewerContext.Provider>;
}

export function useViewer(): ViewerContextValue {
  return useContext(ViewerContext);
}
