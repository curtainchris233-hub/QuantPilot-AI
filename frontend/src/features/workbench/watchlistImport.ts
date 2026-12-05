const STATUS_LABELS: Record<string, string> = {
  NEW: "新增",
  EXISTS: "已存在",
  UNRESOLVED: "待识别",
  PENDING_QUOTE_PERMISSION: "待行情权限",
  INVALID: "无效",
  DUPLICATE: "源内重复",
  APPLIED: "已应用",
  NOOP: "无变化",
  FAILED: "失败",
};

export type WatchlistImportTone = "positive" | "caution" | "negative" | "neutral";

export function watchlistImportStatusLabel(status: unknown): string {
  const key = String(status || "").trim().toUpperCase();
  return STATUS_LABELS[key] || (key || "未知");
}

export function watchlistImportStatusTone(status: unknown): WatchlistImportTone {
  const key = String(status || "").toUpperCase();
  if (key === "NEW" || key === "APPLIED" || key === "NOOP") return "positive";
  if (key === "UNRESOLVED" || key === "PENDING_QUOTE_PERMISSION" || key === "EXISTS") {
    return "caution";
  }
  if (key === "INVALID" || key === "DUPLICATE" || key === "FAILED") return "negative";
  return "neutral";
}

export function watchlistImportCountEntries(
  counts: Record<string, number> | undefined,
): Array<[string, number]> {
  if (!counts) return [];
  return Object.entries(counts)
    .filter(([, value]) => Number.isFinite(value))
    .map(([key, value]) => [key, Number(value)] as [string, number]);
}
