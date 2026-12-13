import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

export type WorkspaceId =
  | "today"
  | "research"
  | "strategy"
  | "market"
  | "portfolio"
  | "settings";

export type PortfolioSubTab = "opportunities" | "books" | "journal";

export interface ParsedRoute {
  readonly rawPath: string;
  readonly pathname: string;
  readonly canonicalPath: string;
  readonly redirectedFrom: string | null;
  readonly workspace: WorkspaceId;
  readonly symbol: string;
  readonly portfolioTab: PortfolioSubTab;
  readonly search: string;
  readonly query: Record<string, string>;
}

export const DEFAULT_SYMBOL = "NVDA";

/**
 * Lossless legacy 1.x -> 2.0 route redirect table.
 * Query parameters (such as `?tf=1d&replay_cutoff_utc=...`) are always preserved.
 */
export const LEGACY_REDIRECT_MAP: Readonly<Record<string, string>> = Object.freeze({
  "/screener": "/market",
  "/signals": "/opportunities",
  "/trading": "/portfolio",
  "/trend": `/stock/${DEFAULT_SYMBOL}`,
  "/research": `/stock/${DEFAULT_SYMBOL}`,
  "/predictions": "/opportunities",
});

export function normalizePathname(raw: string): string {
  const trimmed = (raw || "/").trim();
  if (!trimmed || trimmed === "/") return "/";
  const withLead = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  const collapsed = withLead.replace(/\/{2,}/g, "/");
  return collapsed.length > 1 && collapsed.endsWith("/") ? collapsed.slice(0, -1) : collapsed;
}

export function sanitizeSymbolParam(raw: string | undefined, fallback = DEFAULT_SYMBOL): string {
  if (!raw) return fallback;
  let decoded = raw;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    decoded = raw;
  }
  const cleaned = decoded.trim().toUpperCase().replace(/[^A-Z0-9._-]/g, "");
  return cleaned.length > 0 && cleaned.length <= 24 ? cleaned : fallback;
}

function parseQueryRecord(search: string): Record<string, string> {
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const out: Record<string, string> = {};
  params.forEach((val, key) => {
    out[key] = val;
  });
  return out;
}

/**
 * Pure, deterministic route resolver for QuantPilot AI 2.0 `6+1` canonical routes
 * and lossless 1.x redirects. Safe to call in Node tests and Electron `app://` origins.
 */
export function resolveRoute(rawPathWithSearch: string, defaultSymbol = DEFAULT_SYMBOL): ParsedRoute {
  const input = (rawPathWithSearch || "/").trim();
  const qIdx = input.indexOf("?");
  const rawPathname = qIdx >= 0 ? input.slice(0, qIdx) : input;
  const search = qIdx >= 0 ? input.slice(qIdx) : "";
  const pathname = normalizePathname(rawPathname);
  const lower = pathname.toLowerCase();
  const query = parseQueryRecord(search);
  const safeDefault = sanitizeSymbolParam(defaultSymbol, DEFAULT_SYMBOL);

  // 1. Exact lossless redirects
  if (lower in LEGACY_REDIRECT_MAP) {
    const target = LEGACY_REDIRECT_MAP[lower];
    const resolved = resolveRoute(`${target}${search}`, safeDefault);
    return {
      ...resolved,
      rawPath: `${pathname}${search}`,
      redirectedFrom: pathname,
    };
  }

  // 2. Prefix legacy redirects (/research/AAPL or /trend/AAPL -> /stock/AAPL)
  if (lower.startsWith("/research/") || lower.startsWith("/trend/")) {
    const seg = pathname.split("/")[2];
    const sym = sanitizeSymbolParam(seg, safeDefault);
    return {
      rawPath: `${pathname}${search}`,
      pathname: `/stock/${sym}`,
      canonicalPath: `/stock/${sym}`,
      redirectedFrom: pathname,
      workspace: "research",
      symbol: sym,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  // 3. Canonical routes
  if (lower === "/" || lower === "/today" || lower === "/index.html") {
    const redirectedFrom = lower === "/" ? null : pathname;
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/",
      canonicalPath: "/",
      redirectedFrom,
      workspace: "today",
      symbol: safeDefault,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  if (lower === "/market") {
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/market",
      canonicalPath: "/market",
      redirectedFrom: null,
      workspace: "market",
      symbol: safeDefault,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  if (lower === "/stock" || lower.startsWith("/stock/")) {
    const seg = pathname.split("/")[2];
    const sym = sanitizeSymbolParam(seg, safeDefault);
    const canonicalPath = `/stock/${sym}`;
    return {
      rawPath: `${pathname}${search}`,
      pathname: canonicalPath,
      canonicalPath,
      redirectedFrom: pathname !== canonicalPath ? pathname : null,
      workspace: "research",
      symbol: sym,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  if (lower === "/strategy" || lower.startsWith("/strategy/")) {
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/strategy",
      canonicalPath: "/strategy",
      redirectedFrom: lower === "/strategy" ? null : pathname,
      workspace: "strategy",
      symbol: safeDefault,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  if (lower === "/opportunities") {
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/opportunities",
      canonicalPath: "/opportunities",
      redirectedFrom: null,
      workspace: "portfolio",
      symbol: safeDefault,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  if (lower === "/portfolio") {
    const tabParam = query.tab;
    const portfolioTab: PortfolioSubTab =
      tabParam === "journal"
        ? "journal"
        : tabParam === "opportunities"
          ? "opportunities"
          : "books";
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/portfolio",
      canonicalPath: "/portfolio",
      redirectedFrom: null,
      workspace: "portfolio",
      symbol: safeDefault,
      portfolioTab,
      search,
      query,
    };
  }

  if (lower === "/settings" || lower.startsWith("/settings/")) {
    return {
      rawPath: `${pathname}${search}`,
      pathname: "/settings",
      canonicalPath: "/settings",
      redirectedFrom: lower === "/settings" ? null : pathname,
      workspace: "settings",
      symbol: safeDefault,
      portfolioTab: "opportunities",
      search,
      query,
    };
  }

  // Fallback unknown routes -> Today brief cleanly
  return {
    rawPath: `${pathname}${search}`,
    pathname: "/",
    canonicalPath: "/",
    redirectedFrom: pathname,
    workspace: "today",
    symbol: safeDefault,
    portfolioTab: "opportunities",
    search,
    query,
  };
}

export function workspaceToPath(
  workspace: WorkspaceId,
  opts?: {
    symbol?: string;
    portfolioTab?: PortfolioSubTab;
    query?: Record<string, string | null | undefined>;
  },
): string {
  let base = "/";
  switch (workspace) {
    case "today":
      base = "/";
      break;
    case "market":
      base = "/market";
      break;
    case "research": {
      const sym = sanitizeSymbolParam(opts?.symbol, DEFAULT_SYMBOL);
      base = `/stock/${encodeURIComponent(sym)}`;
      break;
    }
    case "strategy":
      base = "/strategy";
      break;
    case "portfolio":
      base = opts?.portfolioTab === "books" || opts?.portfolioTab === "journal" ? "/portfolio" : "/opportunities";
      break;
    case "settings":
      base = "/settings";
      break;
  }

  const params = new URLSearchParams();
  if (workspace === "portfolio" && opts?.portfolioTab === "journal") {
    params.set("tab", "journal");
  }
  if (opts?.query) {
    for (const [k, v] of Object.entries(opts.query)) {
      if (v !== undefined && v !== null && v !== "") {
        params.set(k, v);
      }
    }
  }
  const qs = params.toString();
  return qs ? `${base}?${qs}` : base;
}

function readBrowserLocation(): string {
  if (typeof window === "undefined") return "/";
  if (window.location.protocol === "file:") {
    const hash = window.location.hash.replace(/^#/, "");
    return hash || "/";
  }
  return `${window.location.pathname || "/"}${window.location.search || ""}`;
}

function writeBrowserHistory(fullPath: string, mode: "push" | "replace"): void {
  if (typeof window === "undefined") return;
  try {
    if (window.location.protocol === "file:") {
      if (mode === "replace") {
        window.location.replace(`#${fullPath}`);
      } else {
        window.location.hash = fullPath;
      }
      return;
    }
    if (mode === "replace") {
      window.history.replaceState({ path: fullPath }, "", fullPath);
    } else {
      window.history.pushState({ path: fullPath }, "", fullPath);
    }
  } catch {
    // Sandboxed / opaque origin fallback — state still updates in React.
  }
}

export interface RouterContextValue {
  readonly route: ParsedRoute;
  readonly navigate: (to: string, opts?: { replace?: boolean }) => void;
  readonly replace: (to: string) => void;
  readonly openWorkspace: (
    workspace: WorkspaceId,
    opts?: { symbol?: string; portfolioTab?: PortfolioSubTab; query?: Record<string, string | null | undefined> },
  ) => void;
  readonly openSymbol: (symbol: string, query?: Record<string, string | null | undefined>) => void;
  readonly goBack: () => void;
  readonly goForward: () => void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

export function RouterProvider({
  children,
  initialPath,
}: {
  children: React.ReactNode;
  initialPath?: string;
}) {
  const [route, setRoute] = useState<ParsedRoute>(() => {
    const raw = initialPath ?? readBrowserLocation();
    return resolveRoute(raw);
  });

  // Normalize legacy redirect URLs in browser history on initial load without adding history noise
  useEffect(() => {
    if (route.redirectedFrom) {
      const normalizedFull = `${route.canonicalPath}${route.search}`;
      writeBrowserHistory(normalizedFull, "replace");
    }
  }, [route.canonicalPath, route.redirectedFrom, route.search]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPop = () => {
      const next = resolveRoute(readBrowserLocation());
      setRoute(next);
      if (next.redirectedFrom) {
        writeBrowserHistory(`${next.canonicalPath}${next.search}`, "replace");
      }
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("hashchange", onPop);
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("hashchange", onPop);
    };
  }, []);

  const navigate = useCallback((to: string, opts?: { replace?: boolean }) => {
    const next = resolveRoute(to);
    const full = `${next.canonicalPath}${next.search}`;
    writeBrowserHistory(full, opts?.replace ? "replace" : "push");
    setRoute(next);
  }, []);

  const replace = useCallback(
    (to: string) => {
      navigate(to, { replace: true });
    },
    [navigate],
  );

  const openWorkspace = useCallback(
    (
      workspace: WorkspaceId,
      opts?: { symbol?: string; portfolioTab?: PortfolioSubTab; query?: Record<string, string | null | undefined> },
    ) => {
      navigate(workspaceToPath(workspace, opts));
    },
    [navigate],
  );

  const openSymbol = useCallback(
    (symbol: string, query?: Record<string, string | null | undefined>) => {
      navigate(workspaceToPath("research", { symbol, query }));
    },
    [navigate],
  );

  const goBack = useCallback(() => {
    if (typeof window !== "undefined") window.history.back();
  }, []);

  const goForward = useCallback(() => {
    if (typeof window !== "undefined") window.history.forward();
  }, []);

  const value = useMemo<RouterContextValue>(
    () => ({
      route,
      navigate,
      replace,
      openWorkspace,
      openSymbol,
      goBack,
      goForward,
    }),
    [route, navigate, replace, openWorkspace, openSymbol, goBack, goForward],
  );

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter(): RouterContextValue {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error("useRouter must be used inside <RouterProvider>");
  }
  return ctx;
}

export function RouteLink({
  to,
  replace: shouldReplace = false,
  onClick,
  children,
  ...rest
}: Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, "href"> & {
  to: string;
  replace?: boolean;
}) {
  const { navigate } = useRouter();
  const handleClick = (e: React.MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) {
      return;
    }
    e.preventDefault();
    navigate(to, { replace: shouldReplace });
  };

  return (
    <a href={to} onClick={handleClick} {...rest}>
      {children}
    </a>
  );
}
