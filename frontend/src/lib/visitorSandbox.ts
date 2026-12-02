/**
 * Browser-local stateless strategy sandbox for unauthenticated cloud visitors (SEC-02).
 * Allows public visitors to try strategy synthesis & quant blueprints locally in their own browser
 * without mutating the shared cloud shadow database.
 */

export const VISITOR_SANDBOX_STORAGE_KEY = "qp.visitorShadowSandbox.v1";

export interface VisitorSandboxStrategy {
  id: string;
  name_zh: string;
  symbol?: string;
  universe_ref: string;
  benchmark_symbol?: string;
  source_code?: string;
  prompt?: string;
  max_allowed_dd_pct: number;
  created_at: string;
}

export function readVisitorShadowStrategies(): VisitorSandboxStrategy[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(VISITOR_SANDBOX_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as VisitorSandboxStrategy[]) : [];
  } catch {
    return [];
  }
}

export function saveVisitorShadowStrategy(
  item: Omit<VisitorSandboxStrategy, "id" | "created_at">,
): VisitorSandboxStrategy {
  const entry: VisitorSandboxStrategy = {
    ...item,
    id: `local-${Date.now().toString(36)}`,
    created_at: new Date().toISOString(),
  };
  if (typeof window !== "undefined") {
    try {
      const prev = readVisitorShadowStrategies();
      const next = [entry, ...prev].slice(0, 20);
      window.localStorage.setItem(VISITOR_SANDBOX_STORAGE_KEY, JSON.stringify(next));
    } catch {
      /* ignore quota errors */
    }
  }
  return entry;
}
