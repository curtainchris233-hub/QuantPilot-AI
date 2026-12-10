import {
  fetchEngineSubscriptionTriggers,
  type Bar,
  type EngineSignalMarkerItem,
  type EngineSignalTriggerItem,
  type EngineSubscriptionTriggersResponse,
} from "@/lib/api";

/**
 * The trigger API accepts at most 500 rows per request. Read the complete chart
 * window in explicit pages, while keeping a finite guard against a broken cursor
 * or an unexpectedly large account.
 */
export const STRATEGY_ALERT_PAGE_SIZE = 500;
export const STRATEGY_ALERT_MAX_PAGES = 20;
export const STRATEGY_ALERT_MAX_TRIGGERS = 10_000;

export type StrategyAlertQuery = {
  symbol?: string;
  start?: string;
  end?: string;
};

export type StrategyAlertPageFetcher = (
  subscriptionId: number,
  params: StrategyAlertQuery & { limit: number; offset: number },
) => Promise<EngineSubscriptionTriggersResponse>;

export type StrategyAlertFetchResult = {
  triggers: EngineSignalTriggerItem[];
  total: number;
  loaded: number;
  pages: number;
  truncated: boolean;
  guardReason: "PAGE_LIMIT" | "ITEM_LIMIT" | null;
};

/**
 * Fetch every trigger row in the visible date range. If the defensive cap is
 * reached, return the rows already read together with explicit truncation state
 * so the chart can disclose it instead of silently presenting a partial result.
 */
export async function fetchStrategyAlertTriggerRange(
  subscriptionId: number,
  query: StrategyAlertQuery,
  fetchPage: StrategyAlertPageFetcher = fetchEngineSubscriptionTriggers,
  options: {
    pageSize?: number;
    maxPages?: number;
    maxTriggers?: number;
  } = {},
): Promise<StrategyAlertFetchResult> {
  const pageSize = Math.max(1, Math.floor(options.pageSize ?? STRATEGY_ALERT_PAGE_SIZE));
  const maxPages = Math.max(1, Math.floor(options.maxPages ?? STRATEGY_ALERT_MAX_PAGES));
  const maxTriggers = Math.max(1, Math.floor(options.maxTriggers ?? STRATEGY_ALERT_MAX_TRIGGERS));
  const rows = new Map<string, EngineSignalTriggerItem>();
  let total = 0;
  let offset = 0;
  let pages = 0;
  let hasMore = true;
  let guardReason: StrategyAlertFetchResult["guardReason"] = null;

  while (pages < maxPages && rows.size < maxTriggers) {
    const page = await fetchPage(subscriptionId, {
      ...query,
      limit: Math.min(pageSize, maxTriggers - rows.size),
      offset,
    });
    pages += 1;
    total = Math.max(total, Number(page.total) || 0);
    hasMore = Boolean(page.has_more);

    const returned = Array.isArray(page.triggers) ? page.triggers : [];
    const before = rows.size;
    for (const trigger of returned) {
      if (rows.size >= maxTriggers) break;
      rows.set(String(trigger.id), trigger);
    }
    const added = rows.size - before;

    if (!hasMore || returned.length === 0 || added === 0) break;
    if (total > 0 && offset + returned.length >= total) {
      hasMore = false;
      break;
    }
    offset += returned.length;
  }

  if (rows.size >= maxTriggers && (hasMore || rows.size < total)) {
    guardReason = "ITEM_LIMIT";
  } else if (pages >= maxPages && (hasMore || rows.size < total)) {
    guardReason = "PAGE_LIMIT";
  }

  const triggers = Array.from(rows.values());
  return {
    triggers,
    total: Math.max(total, triggers.length),
    loaded: triggers.length,
    pages,
    truncated: guardReason !== null || (total > 0 && triggers.length < total),
    guardReason,
  };
}

type ChartIntervalKind = "intraday" | "day" | "week" | "month";
type TriggerIntervalKind = ChartIntervalKind | "unknown";

type ParsedBar = {
  bar: Bar;
  index: number;
  timestamp: number | null;
  dayKey: string;
  weekKey: string;
  monthKey: string;
};

type ParsedTrigger = {
  trigger: EngineSignalTriggerItem;
  rawDate: string;
  timestamp: number | null;
  dayKey: string;
  weekKey: string;
  monthKey: string;
};

export type StrategyAlertMappingResult = {
  markers: EngineSignalMarkerItem[];
  loadedTriggerCount: number;
  matchedTriggerCount: number;
  unmatchedTriggerCount: number;
  groupedMarkerCount: number;
};

export function strategyAlertCoverageNotice(
  readState: StrategyAlertFetchResult | null,
  mapping: StrategyAlertMappingResult,
  error: string | null = null,
): string | null {
  if (error) return `规则提醒标记不可用：${error}`;
  if (!readState) return null;
  if (readState.truncated) {
    return `当前图区共有 ${readState.total} 条提醒，已加载 ${readState.loaded} 条；为防止分页失控，其余记录未绘制。`;
  }
  if (mapping.unmatchedTriggerCount > 0) {
    return `已读取 ${mapping.loadedTriggerCount} 条提醒，其中 ${mapping.unmatchedTriggerCount} 条无法对应到当前图区的真实 K 线，未绘制。`;
  }
  return null;
}

function normalizeInterval(raw: string | null | undefined): TriggerIntervalKind {
  const value = String(raw || "").trim().toLowerCase();
  if (value === "15m" || value === "60m" || value === "1h" || value === "4h" || value === "240m") {
    return "intraday";
  }
  if (value === "1d" || value === "day") return "day";
  if (value === "1wk" || value === "1w" || value === "week") return "week";
  if (value === "1mo" || value === "month") return "month";

  // A trigger without an explicit timeframe is inferable only from its label:
  // a clock component means intraday, otherwise it is treated as a daily bar.
  if (/\d{1,2}:\d{2}/.test(value)) return "intraday";
  if (/^\d{4}-\d{2}-\d{2}/.test(value)) return "day";
  return "unknown";
}

function calendarParts(raw: string): { dayKey: string; weekKey: string; monthKey: string } | null {
  const match = raw.trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const utc = new Date(Date.UTC(year, month - 1, day));
  if (
    utc.getUTCFullYear() !== year ||
    utc.getUTCMonth() !== month - 1 ||
    utc.getUTCDate() !== day
  ) {
    return null;
  }
  const mondayOffset = (utc.getUTCDay() + 6) % 7;
  const monday = new Date(utc);
  monday.setUTCDate(utc.getUTCDate() - mondayOffset);
  return {
    dayKey: `${match[1]}-${match[2]}-${match[3]}`,
    weekKey: monday.toISOString().slice(0, 10),
    monthKey: `${match[1]}-${match[2]}`,
  };
}

function parseTimestamp(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const normalized = trimmed.includes("T") ? trimmed : trimmed.replace(" ", "T");
  const withTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized) ? normalized : `${normalized}Z`;
  const parsed = Date.parse(withTimezone);
  return Number.isFinite(parsed) ? parsed : null;
}

function parseBar(bar: Bar, index: number): ParsedBar | null {
  const date = String(bar.date || "").trim();
  const parts = calendarParts(date);
  return parts ? { bar, index, timestamp: parseTimestamp(date), ...parts } : null;
}

function parseTrigger(trigger: EngineSignalTriggerItem): ParsedTrigger | null {
  const rawDate = String(trigger.bar_label || "").trim();
  const parts = calendarParts(rawDate);
  return parts ? { trigger, rawDate, timestamp: parseTimestamp(rawDate), ...parts } : null;
}

function absoluteDistance(a: number | null, b: number | null, fallback: number): number {
  return a === null || b === null ? fallback : Math.abs(a - b);
}

function nearest(candidates: ParsedBar[], trigger: ParsedTrigger): ParsedBar | null {
  if (candidates.length === 0) return null;
  return candidates.reduce((best, candidate) =>
    absoluteDistance(candidate.timestamp, trigger.timestamp, Number.MAX_SAFE_INTEGER) <
    absoluteDistance(best.timestamp, trigger.timestamp, Number.MAX_SAFE_INTEGER)
      ? candidate
      : best,
  );
}

function latest(candidates: ParsedBar[]): ParsedBar | null {
  if (candidates.length === 0) return null;
  return candidates.reduce((best, candidate) =>
    (candidate.timestamp ?? Number.MIN_SAFE_INTEGER) >
    (best.timestamp ?? Number.MIN_SAFE_INTEGER)
      ? candidate
      : best,
  );
}

function maxNearestGapMs(chartKind: ChartIntervalKind, triggerKind: TriggerIntervalKind): number {
  if (chartKind === "month") return 32 * 24 * 60 * 60_000;
  if (chartKind === "week") return 8 * 24 * 60 * 60_000;
  if (triggerKind === "month") return 32 * 24 * 60 * 60_000;
  if (triggerKind === "week") return 8 * 24 * 60 * 60_000;
  if (triggerKind === "day") return 4 * 24 * 60 * 60_000;
  return 24 * 60 * 60_000;
}

function alignOne(
  trigger: ParsedTrigger,
  parsedBars: ParsedBar[],
  chartKind: ChartIntervalKind,
  triggerKind: TriggerIntervalKind,
): ParsedBar | null {
  if (chartKind === "intraday") {
    const sameDay = parsedBars.filter((bar) => bar.dayKey === trigger.dayKey);
    if (sameDay.length > 0) {
      // A coarse-period trigger becomes known with that completed period. On a
      // finer chart it belongs to the last bar of the matching trading day.
      return triggerKind === "intraday" ? nearest(sameDay, trigger) : latest(sameDay);
    }
  } else if (chartKind === "day") {
    const sameDay = parsedBars.filter((bar) => bar.dayKey === trigger.dayKey);
    if (sameDay.length > 0) return nearest(sameDay, trigger);
    if (triggerKind === "week") {
      const sameWeek = parsedBars.filter((bar) => bar.weekKey === trigger.weekKey);
      if (sameWeek.length > 0) return nearest(sameWeek, trigger);
    }
    if (triggerKind === "month") {
      const sameMonth = parsedBars.filter((bar) => bar.monthKey === trigger.monthKey);
      if (sameMonth.length > 0) return nearest(sameMonth, trigger);
    }
  } else if (chartKind === "week") {
    const sameWeek = parsedBars.filter((bar) => bar.weekKey === trigger.weekKey);
    if (sameWeek.length > 0) return nearest(sameWeek, trigger);
  } else {
    const sameMonth = parsedBars.filter((bar) => bar.monthKey === trigger.monthKey);
    if (sameMonth.length > 0) return nearest(sameMonth, trigger);
  }

  const candidate = nearest(parsedBars, trigger);
  if (!candidate) return null;
  const gap = absoluteDistance(candidate.timestamp, trigger.timestamp, Number.MAX_SAFE_INTEGER);
  return gap <= maxNearestGapMs(chartKind, triggerKind) ? candidate : null;
}

/**
 * Map trigger timestamps onto actual bars in the current chart interval. The
 * returned marker date is always copied from a real visible bar, so the chart
 * renderer no longer has to guess whether two differently formatted strings
 * happen to represent the same moment.
 */
export function mapStrategyAlertTriggersToBars(
  triggers: EngineSignalTriggerItem[],
  bars: Bar[],
  chartInterval: string,
): StrategyAlertMappingResult {
  const chartKind = normalizeInterval(chartInterval);
  if (chartKind === "unknown" || bars.length === 0 || triggers.length === 0) {
    return {
      markers: [],
      loadedTriggerCount: triggers.length,
      matchedTriggerCount: 0,
      unmatchedTriggerCount: triggers.length,
      groupedMarkerCount: 0,
    };
  }

  const parsedBars = bars
    .map((bar, index) => parseBar(bar, index))
    .filter((bar): bar is ParsedBar => bar !== null);
  const grouped = new Map<
    string,
    { target: ParsedBar; latest: ParsedTrigger; count: number }
  >();
  let matchedTriggerCount = 0;

  for (const trigger of triggers) {
    const parsedTrigger = parseTrigger(trigger);
    if (!parsedTrigger) continue;
    const triggerKind = normalizeInterval(
      parsedTrigger.trigger.timeframe || parsedTrigger.trigger.bar_label,
    );
    const target = alignOne(parsedTrigger, parsedBars, chartKind, triggerKind);
    if (!target) continue;
    matchedTriggerCount += 1;
    const current = grouped.get(target.bar.date);
    if (!current) {
      grouped.set(target.bar.date, { target, latest: parsedTrigger, count: 1 });
      continue;
    }
    const currentTime = current.latest.timestamp ?? Number.MIN_SAFE_INTEGER;
    const candidateTime = parsedTrigger.timestamp ?? Number.MIN_SAFE_INTEGER;
    grouped.set(target.bar.date, {
      target,
      latest: candidateTime >= currentTime ? parsedTrigger : current.latest,
      count: current.count + 1,
    });
  }

  const markers = Array.from(grouped.values())
    .sort((a, b) => a.target.index - b.target.index)
    .map(({ target, latest: item, count }) => {
      const title = count > 1 ? `${item.trigger.title_zh} · 同日 ${count} 条提醒` : item.trigger.title_zh;
      return {
        signal_id: "strategy_source_alert",
        signal_name_zh: title,
        direction: item.trigger.direction,
        bar_index: target.index,
        bar_date: target.bar.date,
        price: item.trigger.trigger_price ?? target.bar.close,
        rule_plain_zh: item.trigger.reason_zh || item.trigger.title_zh,
        invalidation_hint_zh: item.trigger.invalidation_hint_zh || "",
        config_source: "strategy_source",
      };
    });

  return {
    markers,
    loadedTriggerCount: triggers.length,
    matchedTriggerCount,
    unmatchedTriggerCount: triggers.length - matchedTriggerCount,
    groupedMarkerCount: markers.length,
  };
}
