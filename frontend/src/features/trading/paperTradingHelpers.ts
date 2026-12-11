/**
 * 06 模拟交易 /trading — 影子策略组合页面的数据聚合与真实口径换算。
 *
 * 原则：
 * - 只做「已有真实字段的合并与折算」，不补 0、不造曲线。缺失即 null，由 UI 显示「不可用」。
 * - 每套影子策略（EngineDeployment）是独立虚拟账本：原币币种 + FX 折算率来自
 *   `/api/engine/autopilot/status`（`account_currency` / `equity_usd` / `usd_cny_rate`），
 *   合并净值 = 各账本逐日净值按同一折算率求和（未产生交易/净值的账本按当前净值常量计入）。
 * - 收益、回撤、波动、VaR 均为真实序列的数学结果，并标注样本口径。
 */

import type {
  EngineAutopilotStatusResponse,
  EngineDeploymentItem,
  EngineShadowArenaResponse,
  EngineShadowMonitorFeedResponse,
  EngineVirtualAccountResponse,
  RiskPolicyData,
} from "@/lib/api";
import { labelUniversePoolZh } from "@/lib/copy";

/* ---------------------------------- types ---------------------------------- */

/** 组合展示范围：全部账本 vs 仅已产生交易/净值序列的账本。 */
export type FleetScope = "all" | "traded";

/** 含真实折算率的部署视图。 */
export type FleetDeployment = EngineDeploymentItem & {
  /** Stable runtime identity derived from backend deployment + immutable version IDs. */
  instanceLabel: string;
  /** 账本原币（USD/HKD/CNY…）。 */
  currency: string;
  /** 1 单位原币折合 USD；无法从后端字段推出时为 null（不猜汇率）。 */
  toUsd: number | null;
  equityUsd: number | null;
  initialUsd: number | null;
  /** 是否已有逐日净值序列（total_evaluations > 0）。 */
  hasLedger: boolean;
};

export type FleetAccountState = {
  deploymentId: number;
  /** 真实逐日净值（后端 virtual-account 返回，原币）。 */
  curve: EngineVirtualAccountResponse["equity_curve"];
  /** 持仓（原币）。 */
  positions: EngineVirtualAccountResponse["positions"];
  orders: EngineVirtualAccountResponse["orders"];
  disclosures: string[];
  /** 账本仍无任何交易/评估：仅按当前净值计入组合，不做逐日曲线插值。 */
  constantLedger: boolean;
};

export type MergedCurvePoint = {
  date: string;
  equityUsd: number;
  equityDisplay: number;
  cashUsd: number;
  holdingsUsd: number;
};

export type HoldingRow = {
  key: string;
  symbol: string;
  market: string;
  marketLabel: string;
  currency: string;
  quantity: number;
  avgEntryPrice: number;
  lastPrice: number;
  marketValueNative: number;
  marketValueDisplay: number;
  unrealizedPnlDisplay: number;
  unrealizedPct: number | null;
  weightPct: number;
  strategyName: string;
  deploymentId: number;
  lastBuyDate: string | null;
};

export type TradeRow = {
  id: string;
  timeLabel: string;
  sortKey: string;
  symbol: string;
  side: "BUY" | "SELL" | string;
  quantity: number;
  priceNative: number;
  notionalDisplay: number;
  currency: string;
  strategyName: string;
  status: string;
  reasonZh: string | null;
};

export type StrategyRow = {
  id: number;
  name: string;
  deploymentId: number;
  versionId: number;
  versionTag: string;
  instanceLabel: string;
  typeLabel: string;
  classification: string;
  returnPct: number;
  windowPct: number | null;
  spark: number[];
  status: string;
  statusLabel: string;
  allocationPct: number;
  maxDrawdownPct: number | null;
  trades: number;
  evaluations: number;
  hasCurve: boolean;
  watermark: string | null;
  rank: number | null;
  tierLabel: string | null;
  fitness: number | null;
};

export type AllocationSlice = {
  key: string;
  label: string;
  valueDisplay: number;
  pct: number;
  color: string;
};

export type RiskMetric = {
  key: string;
  label: string;
  value: string;
  tone: "up" | "down" | "neutral" | "caution";
  hint?: string;
};

export type SimulatedRiskContract = {
  scope: "SIMULATED_PORTFOLIO_LEDGER";
  interval: "1D";
  returnSamples: number;
  startDate: string | null;
  endDate: string | null;
  annualizationPeriods: 252;
  maxDrawdownMethod: "PEAK_TO_TROUGH_ON_MERGED_NET_EQUITY";
  maxDrawdownInitialCapitalIncluded: boolean;
  tailRiskStatus: "AVAILABLE" | "INSUFFICIENT_SAMPLE" | "NO_SAMPLE";
  tailRiskMinimumSamples: number;
  feesIncluded: true;
  fxConversionApplied: boolean;
};

export const RISK_VOL_MIN_SAMPLES = 20;
export const RISK_TAIL_MIN_SAMPLES = 60;

export type FleetAggregate = {
  displayCurrency: "CNY" | "USD";
  cnyRate: number | null;
  scope: FleetScope;
  /** 计入组合的账本数 / 有逐日账本的账本数。 */
  ledgerCount: number;
  totalCount: number;
  /** 真实合并净值序列（按日，已折算）。 */
  curve: MergedCurvePoint[];
  initialDisplay: number | null;
  equityDisplay: number | null;
  equityUsd: number | null;
  cashDisplay: number | null;
  holdingsDisplay: number | null;
  dayPnlDisplay: number | null;
  dayPnlPct: number | null;
  cumulativePnlDisplay: number | null;
  cumulativePnlPct: number | null;
  positionRatioPct: number | null;
  cashRatioPct: number | null;
  holdings: HoldingRow[];
  trades: TradeRow[];
  strategies: StrategyRow[];
  allocation: AllocationSlice[];
  riskMetrics: RiskMetric[];
  /** 组合最大回撤（%）真实计算值（以初始资金为峰值起点）。 */
  maxDrawdownPct: number | null;
  /** 单策略最深回撤（%）。 */
  worstStrategyDrawdownPct: number | null;
  annualizedVolPct: number | null;
  var95Pct: number | null;
  riskContract: SimulatedRiskContract;
  topHoldings: HoldingRow[];
  top3ConcentrationPct: number | null;
  /** 真实成交流水总数（后端统计，不是当前样本行数）。 */
  totalFilledTrades: number;
  rejectedOrders: number;
  guardianAlerts: number;
  runningCount: number;
  failedLedgerIds: number[];
  disclosures: string[];
  watermarkDate: string | null;
  asOf: string | null;
};

export type RiskAlertRow = {
  key: string;
  severity: "高" | "中" | "低";
  title: string;
  detail: string;
  timeLabel: string;
  tone: "negative" | "caution" | "accent";
};

/* ------------------------------- formatting -------------------------------- */

export const DISPLAY_CURRENCY_SYMBOL: Record<"CNY" | "USD", string> = {
  CNY: "¥",
  USD: "$",
};

export function money(value: number | null | undefined, currency: "CNY" | "USD", digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  const sign = value < 0 ? "-" : "";
  return `${sign}${DISPLAY_CURRENCY_SYMBOL[currency]}${Math.abs(value).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

export function compactMoney(value: number | null | undefined, currency: "CNY" | "USD"): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  const abs = Math.abs(value);
  const sym = DISPLAY_CURRENCY_SYMBOL[currency];
  const sign = value < 0 ? "-" : "";
  if (abs >= 1e8) return `${sign}${sym}${(abs / 1e8).toFixed(2)} 亿`;
  if (abs >= 1e4) return `${sign}${sym}${(abs / 1e4).toFixed(2)} 万`;
  return `${sign}${sym}${abs.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
}

export function pct(value: number | null | undefined, digits = 2, signed = true): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  const sign = signed && value > 0 ? "+" : "";
  return `${sign}${value.toFixed(digits)}%`;
}

export function signedMoney(value: number | null | undefined, currency: "CNY" | "USD", digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  return `${value > 0 ? "+" : ""}${money(value, currency, digits)}`;
}

/** 后端 ISO（UTC）→ 北京时间「YYYY-MM-DD HH:mm（北京）」。 */
export function beijingDateTime(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const parts = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

export function timeOnlyLabel(iso?: string | null): string {
  const full = beijingDateTime(iso);
  return full ? full.slice(11) : "";
}

export function dateShortLabel(raw?: string | null): string {
  const value = (raw || "").trim();
  if (/^\d{4}-\d{2}-\d{2}/.test(value)) return `${value.slice(5, 10)}`;
  return value || "—";
}

const MARKET_LABELS: Record<string, string> = {
  US: "美股",
  us: "美股",
  us_equity: "美股",
  HK: "港股",
  hk: "港股",
  CN: "A股",
  cn: "A股",
  a_share: "A股",
  CRYPTO: "加密",
  crypto: "加密",
};

export function marketLabelZh(market?: string | null): string {
  const key = (market || "").trim();
  return MARKET_LABELS[key] || MARKET_LABELS[key.toUpperCase()] || key || "不可用";
}

export function currencyOfMarket(market?: string | null): string {
  const key = (market || "").toUpperCase();
  if (key === "HK") return "HKD";
  if (key === "CN") return "CNY";
  if (key === "CRYPTO") return "USDT";
  return "USD";
}

export function statusLabelZh(status: string): string {
  switch (status) {
    case "RUNNING":
      return "运行中";
    case "PAUSED":
      return "已暂停";
    case "DATA_BLOCKED":
      return "数据受阻塞";
    case "STOPPED":
      return "已停止";
    default:
      return status || "不可用";
  }
}

export function strategyTypeLabel(universeRef?: string | null, classification?: string | null): string {
  const raw = String(universeRef || "").trim();
  const key = raw.toLowerCase();
  let pool: string;
  if (key.startsWith("watchlist:")) pool = "当前观察池";
  else if (key === "custom") pool = "自定义标的";
  else pool = labelUniversePoolZh(raw) || "核心股票池";
  if (classification === "RESEARCH_OBSERVE") return `${pool} · 研究观察`;
  return pool;
}

/* ------------------------------ fleet building ----------------------------- */

/**
 * 把 `/api/engine/autopilot/status` 的部署列表转成带折算率的账本视图。
 * 折算率只接受后端给出的 `equity_usd / current_equity` 或原币为 USD；
 * 其余情况返回 null，由调用方显示「不可用」，不猜汇率。
 */
export function buildFleet(
  status: EngineAutopilotStatusResponse | null | undefined,
): { deployments: FleetDeployment[]; cnyRate: number | null } {
  if (!status) return { deployments: [], cnyRate: null };
  const uniqueDeployments = Array.from(
    new Map((status.deployments || []).map((dep) => [dep.id, dep])).values(),
  );
  const deployments = uniqueDeployments.map((dep) => toFleetDeployment(dep));
  let cnyRate: number | null = null;
  if (typeof status.usd_cny_rate === "number" && status.usd_cny_rate > 0) {
    cnyRate = status.usd_cny_rate;
  } else if (
    typeof status.total_equity_cny === "number" &&
    typeof status.total_equity === "number" &&
    status.total_equity > 0
  ) {
    cnyRate = status.total_equity_cny / status.total_equity;
  }
  return { deployments, cnyRate };
}

export function strategyInstanceLabel(
  deployment: Pick<EngineDeploymentItem, "id" | "version_id">,
): string {
  return `实例 D${deployment.id} · 版本 V${deployment.version_id}`;
}

function toFleetDeployment(dep: EngineDeploymentItem): FleetDeployment {
  const currency = (dep.account_currency || "USD").toUpperCase();
  const equity = Number.isFinite(dep.current_equity) ? dep.current_equity : null;
  let toUsd: number | null = null;
  if (typeof dep.equity_usd === "number" && equity !== null && equity > 0) {
    toUsd = dep.equity_usd / equity;
  } else if (currency === "USD") {
    toUsd = 1;
  }
  const initial = Number.isFinite(dep.initial_capital) ? dep.initial_capital : null;
  return {
    ...dep,
    instanceLabel: strategyInstanceLabel(dep),
    currency,
    toUsd,
    equityUsd: toUsd !== null && equity !== null ? equity * toUsd : null,
    initialUsd: toUsd !== null && initial !== null ? initial * toUsd : null,
    hasLedger: Number(dep.total_evaluations) > 0,
  };
}

export function deploymentsInScope(deployments: FleetDeployment[], scope: FleetScope): FleetDeployment[] {
  if (scope === "all") return deployments;
  return deployments.filter(
    (dep) => dep.hasLedger || Number(dep.total_virtual_trades) > 0 || Number(dep.total_evaluations) > 0,
  );
}

/** 限制并发的小工具：影子账本逐个请求，避免一次打满 20 个连接。 */
export async function mapWithConcurrency<T, R>(
  items: T[],
  limit: number,
  worker: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let cursor = 0;
  const runners = Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, async () => {
    while (cursor < items.length) {
      const index = cursor;
      cursor += 1;
      results[index] = await worker(items[index], index);
    }
  });
  await Promise.all(runners);
  return results;
}

/* ------------------------------- aggregation ------------------------------- */

function sortedUniqueDates(accounts: FleetAccountState[]): string[] {
  const dates = new Set<string>();
  for (const account of accounts) {
    for (const point of account.curve) {
      if (point?.date) dates.add(point.date);
    }
  }
  return Array.from(dates).sort();
}

function lastCurvePointOnOrBefore(
  curve: EngineVirtualAccountResponse["equity_curve"],
  date: string,
): EngineVirtualAccountResponse["equity_curve"][number] | null {
  let hit: EngineVirtualAccountResponse["equity_curve"][number] | null = null;
  for (const point of curve) {
    if (point.date <= date) hit = point;
    else break;
  }
  return hit;
}

function stdev(values: number[]): number | null {
  if (values.length < 2) return null;
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  const variance = values.reduce((acc, v) => acc + (v - mean) ** 2, 0) / (values.length - 1);
  return Math.sqrt(Math.max(0, variance));
}

function percentile(values: number[], q: number): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const pos = (sorted.length - 1) * q;
  const base = Math.floor(pos);
  const rest = pos - base;
  const next = sorted[Math.min(base + 1, sorted.length - 1)];
  return sorted[base] + rest * (next - sorted[base]);
}

/** 组合最大回撤：返回负数百分比；有效初始资金会作为首个峰值。 */
export function maxDrawdownFromInitial(equity: number[], initial: number | null): number | null {
  if (equity.length === 0) return null;
  let peak = initial !== null && Number.isFinite(initial) && initial > 0 ? initial : equity[0];
  let worst = 0;
  for (const value of equity) {
    if (value > peak) peak = value;
    if (peak > 0) worst = Math.min(worst, (value / peak - 1) * 100);
  }
  return Number.isFinite(worst) ? worst : null;
}

const MARKET_COLORS: Record<string, string> = {
  US: "#0071E3",
  HK: "#A855F7",
  CN: "#16A34A",
  CRYPTO: "#F59E0B",
  现金: "#94A3B8",
};

const DISPLAY_ALLOCATION_ORDER = ["US", "HK", "CN", "CRYPTO", "现金"];

export function buildFleetAggregate(input: {
  deployments: FleetDeployment[];
  accounts: Record<number, FleetAccountState | null>;
  cnyRate: number | null;
  status: EngineAutopilotStatusResponse | null;
  arena: EngineShadowArenaResponse | null;
  scope: FleetScope;
  failedLedgerIds: number[];
}): FleetAggregate {
  const { deployments, accounts, status, arena, failedLedgerIds } = input;
  const cnyRate = input.cnyRate;
  const displayCurrency: "CNY" | "USD" = cnyRate !== null ? "CNY" : "USD";
  const toDisplay = (usd: number | null): number | null => {
    if (usd === null || !Number.isFinite(usd)) return null;
    return cnyRate !== null ? usd * cnyRate : usd;
  };

  const ledgerDeployments = deployments.filter((dep) => dep.toUsd !== null);
  const initialUsdValues = ledgerDeployments
    .map((dep) => dep.initialUsd)
    .filter((v): v is number => v !== null && Number.isFinite(v));
  const initialUsd =
    initialUsdValues.length === ledgerDeployments.length && initialUsdValues.length > 0
      ? initialUsdValues.reduce((a, b) => a + b, 0)
      : null;
  const equityUsdValues = ledgerDeployments
    .map((dep) => dep.equityUsd)
    .filter((v): v is number => v !== null && Number.isFinite(v));
  const equityUsd =
    equityUsdValues.length === ledgerDeployments.length && equityUsdValues.length > 0
      ? equityUsdValues.reduce((a, b) => a + b, 0)
      : null;

  const accountStates = deployments.map((dep) => ({
    dep,
    account: accounts[dep.id] ?? null,
  }));
  const datedStates = accountStates.filter(
    (item) => item.account && item.account.curve.length > 0 && item.dep.toUsd !== null,
  );
  const dates = sortedUniqueDates(datedStates.map((item) => item.account as FleetAccountState));

  const curve: MergedCurvePoint[] = [];
  for (const date of dates) {
    let totalUsd = 0;
    let cashUsd = 0;
    let holdingsUsd = 0;
    for (const { dep, account } of accountStates) {
      if (dep.toUsd === null) continue;
      if (account && account.curve.length > 0) {
        const point = lastCurvePointOnOrBefore(account.curve, date);
        if (point) {
          totalUsd += point.equity * dep.toUsd;
          cashUsd += point.cash * dep.toUsd;
          holdingsUsd += point.holdings_value * dep.toUsd;
        } else if (dep.initialUsd !== null) {
          // 账本首日之前：资金已到账但尚无估值流水，按初始资金（全现金）计入。
          totalUsd += dep.initialUsd;
          cashUsd += dep.initialUsd;
        }
        continue;
      }
      if (dep.equityUsd !== null) {
        // 尚无任何评估/交易的账本：真实净值恒等于当前净值（无交易），按常量计入。
        totalUsd += dep.equityUsd;
        cashUsd += dep.equityUsd;
      }
    }
    curve.push({
      date,
      equityUsd: totalUsd,
      equityDisplay: toDisplay(totalUsd) ?? 0,
      cashUsd,
      holdingsUsd,
    });
  }

  const lastPoint = curve.length > 0 ? curve[curve.length - 1] : null;
  const prevPoint = curve.length > 1 ? curve[curve.length - 2] : null;
  const cashUsd = lastPoint ? lastPoint.cashUsd : null;
  const holdingsUsd = lastPoint ? lastPoint.holdingsUsd : null;
  const dayPnlUsd = lastPoint && prevPoint ? lastPoint.equityUsd - prevPoint.equityUsd : null;

  const dayPnlDisplay = toDisplay(dayPnlUsd);
  const dayPnlPct =
    dayPnlUsd !== null && prevPoint && prevPoint.equityUsd > 0
      ? (dayPnlUsd / prevPoint.equityUsd) * 100
      : null;
  const cumulativePnlUsd = lastPoint && initialUsd !== null ? lastPoint.equityUsd - initialUsd : null;
  const cumulativePnlDisplay = toDisplay(cumulativePnlUsd);
  const cumulativePnlPct =
    cumulativePnlUsd !== null && initialUsd !== null && initialUsd > 0
      ? (cumulativePnlUsd / initialUsd) * 100
      : null;

  const totalDisplay = toDisplay(lastPoint ? lastPoint.equityUsd : equityUsd);
  const holdingsDisplay = toDisplay(holdingsUsd);
  const cashDisplay = toDisplay(cashUsd);

  /* -------- holdings -------- */
  const holdings: HoldingRow[] = [];
  for (const { dep, account } of accountStates) {
    if (!account || dep.toUsd === null) continue;
    for (const pos of account.positions) {
      const marketValueNative = Number(pos.market_value) || 0;
      const marketValueDisplay = toDisplay(marketValueNative * dep.toUsd) ?? 0;
      const weightBase = totalDisplay && totalDisplay > 0 ? totalDisplay : null;
      holdings.push({
        key: `${dep.id}-${pos.symbol}-${pos.market}`,
        symbol: pos.symbol,
        market: pos.market,
        marketLabel: marketLabelZh(pos.market),
        currency: pos.currency || dep.currency,
        quantity: Number(pos.quantity) || 0,
        avgEntryPrice: Number(pos.avg_entry_price) || 0,
        lastPrice: Number(pos.last_price) || 0,
        marketValueNative,
        marketValueDisplay,
        unrealizedPnlDisplay: toDisplay((Number(pos.unrealized_pnl) || 0) * dep.toUsd) ?? 0,
        unrealizedPct:
          Number.isFinite(pos.unrealized_pnl) &&
          Number.isFinite(pos.avg_entry_price) &&
          Number.isFinite(pos.quantity) &&
          pos.avg_entry_price > 0 &&
          pos.quantity > 0
            ? (Number(pos.unrealized_pnl) / (Number(pos.avg_entry_price) * Number(pos.quantity))) * 100
            : null,
        weightPct: weightBase && weightBase > 0 ? (marketValueDisplay / weightBase) * 100 : 0,
        strategyName: dep.name_zh,
        deploymentId: dep.id,
        lastBuyDate: pos.last_buy_date ?? null,
      });
    }
  }
  holdings.sort((a, b) => b.marketValueDisplay - a.marketValueDisplay);

  /* -------- trades -------- */
  // 优先使用各影子账本自身的真实成交流水（virtual-account.orders，含逐笔成交价与原因）；
  // 总览接口的 recent_orders 混有已下线账本的历史订单，只在账本流水缺失时兜底。
  const trades: TradeRow[] = [];
  let filledOrderCount = 0;
  for (const { dep, account } of accountStates) {
    if (!account || dep.toUsd === null) continue;
    for (const order of account.orders) {
      if (order.status !== "FILLED" && order.status !== "PARTIALLY_FILLED") continue;
      filledOrderCount += 1;
      trades.push({
        id: order.order_uid || `${dep.id}-${order.id}`,
        timeLabel: dateShortLabel(order.filled_bar_date || order.signal_bar_date),
        sortKey: (order.filled_bar_date || order.signal_bar_date || "").slice(0, 10),
        symbol: order.symbol,
        side: order.side,
        quantity: Number(order.filled_qty) || 0,
        priceNative: Number(order.fill_price ?? order.reference_close_price) || 0,
        notionalDisplay: toDisplay((Number(order.notional) || 0) * dep.toUsd) ?? 0,
        currency: dep.currency,
        strategyName: dep.name_zh,
        status: order.status,
        reasonZh: order.reason_zh ?? null,
      });
    }
  }
  if (trades.length === 0) {
    const deploymentById = new Map(deployments.map((dep) => [dep.id, dep]));
    for (const order of status?.recent_orders ?? []) {
      const dep = deploymentById.get(order.deployment_id);
      if (!dep || dep.toUsd === null) continue;
      if (order.status !== "FILLED" && order.status !== "PARTIALLY_FILLED") continue;
      filledOrderCount += 1;
      trades.push({
        id: order.order_uid || String(order.id),
        timeLabel: dateShortLabel(order.filled_bar_date || order.signal_bar_date),
        sortKey: (order.filled_bar_date || order.signal_bar_date || "").slice(0, 10),
        symbol: order.symbol,
        side: order.side,
        quantity: Number(order.filled_qty) || 0,
        priceNative: Number(order.fill_price ?? order.reference_close_price) || 0,
        notionalDisplay: toDisplay((Number(order.notional) || 0) * dep.toUsd) ?? 0,
        currency: dep.currency,
        strategyName: order.deployment_name_zh || dep.name_zh,
        status: order.status,
        reasonZh: order.reason_zh ?? null,
      });
    }
  }
  trades.sort((a, b) => (a.sortKey < b.sortKey ? 1 : a.sortKey > b.sortKey ? -1 : 0));

  /* -------- strategy rows -------- */
  const arenaById = new Map((arena?.leaderboard ?? []).map((item) => [item.id, item]));
  const totalInitialUsd = initialUsd;
  const strategies: StrategyRow[] = deployments
    .filter((dep) => dep.toUsd !== null)
    .map((dep) => {
      const account = accounts[dep.id] ?? null;
      const curve = account?.curve ?? [];
      const spark = curve.map((point) => point.equity * (dep.toUsd as number));
      const first = curve.length > 0 ? curve[0].equity : null;
      const last = curve.length > 0 ? curve[curve.length - 1].equity : null;
      const windowPct =
        first !== null && last !== null && first > 0 && curve.length >= 2 ? (last / first - 1) * 100 : null;
      const arenaItem = arenaById.get(dep.id);
      const allocationPct =
        dep.initialUsd !== null && totalInitialUsd && totalInitialUsd > 0
          ? (dep.initialUsd / totalInitialUsd) * 100
          : 0;
      return {
        id: dep.id,
        name: dep.name_zh,
        deploymentId: dep.id,
        versionId: dep.version_id,
        versionTag: dep.version_tag,
        instanceLabel: dep.instanceLabel,
        typeLabel: strategyTypeLabel(dep.universe_ref, dep.classification),
        classification: dep.classification,
        returnPct: Number(dep.total_return_pct) || 0,
        windowPct,
        spark,
        status: dep.status,
        statusLabel: statusLabelZh(dep.status),
        allocationPct,
        maxDrawdownPct:
          dep.hasLedger &&
          typeof dep.max_drawdown_pct === "number" &&
          Number.isFinite(dep.max_drawdown_pct)
            ? dep.max_drawdown_pct
            : null,
        trades: Number(dep.total_virtual_trades) || 0,
        evaluations: Number(dep.total_evaluations) || 0,
        hasCurve: curve.length >= 2,
        watermark: dep.last_watermark_date ?? null,
        rank: arenaItem?.rank ?? null,
        tierLabel: arenaItem?.arena_tier_label_zh ?? null,
        fitness:
          arenaItem?.fitness_score != null && Number.isFinite(Number(arenaItem.fitness_score))
            ? Number(arenaItem.fitness_score)
            : null,
      };
    })
    .sort((a, b) => b.allocationPct - a.allocationPct);

  /* -------- allocation -------- */
  const allocationMap = new Map<string, number>();
  let allocatedValue = 0;
  for (const row of holdings) {
    const key = (row.market || "US").toUpperCase();
    allocationMap.set(key, (allocationMap.get(key) ?? 0) + row.marketValueDisplay);
    allocatedValue += row.marketValueDisplay;
  }
  const totalForAllocation =
    totalDisplay !== null && totalDisplay > 0 ? totalDisplay : investedPlusCash(allocatedValue, cashDisplay);
  if (cashDisplay !== null && cashDisplay > 0) {
    allocationMap.set("现金", cashDisplay);
  }
  const allocationSum = Array.from(allocationMap.values()).reduce((a, b) => a + b, 0);
  const denom = totalForAllocation && totalForAllocation > 0 ? totalForAllocation : allocationSum;
  const allocation: AllocationSlice[] = DISPLAY_ALLOCATION_ORDER.filter((key) => (allocationMap.get(key) ?? 0) > 0.005).map(
    (key) => {
      const valueDisplay = allocationMap.get(key) ?? 0;
      return {
        key,
        label: key === "现金" ? "现金" : marketLabelZh(key),
        valueDisplay,
        pct: denom > 0 ? (valueDisplay / denom) * 100 : 0,
        color: MARKET_COLORS[key] ?? "#94A3B8",
      };
    },
  );

  /* -------- risk metrics -------- */
  const equitySeries = curve.map((point) => point.equityUsd);
  const returns: number[] = [];
  for (let i = 1; i < equitySeries.length; i += 1) {
    const prev = equitySeries[i - 1];
    if (prev > 0) returns.push(equitySeries[i] / prev - 1);
  }
  const dailyStd = stdev(returns);
  const annualizedVolPct =
    dailyStd !== null && returns.length >= RISK_VOL_MIN_SAMPLES ? dailyStd * Math.sqrt(252) * 100 : null;
  const tailRiskAvailable = returns.length >= RISK_TAIL_MIN_SAMPLES;
  const var95 = tailRiskAvailable ? percentile(returns, 0.05) : null;
  const var95Pct = var95 !== null ? var95 * 100 : null;
  const maxDrawdownInitialCapitalIncluded =
    initialUsd !== null && Number.isFinite(initialUsd) && initialUsd > 0;
  const maxDrawdownPct = maxDrawdownFromInitial(equitySeries, initialUsd);
  const drawdownComparableDeployments = deployments.filter(
    (dep) => dep.toUsd !== null && (dep.hasLedger || (accounts[dep.id]?.curve.length ?? 0) >= 2),
  );
  const strategyDrawdowns = drawdownComparableDeployments
    .map((dep) => dep.max_drawdown_pct)
    .filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  const worstStrategyDrawdownPct =
    strategyDrawdowns.length > 0 ? Math.max(...strategyDrawdowns) : null;
  const tailRiskStatus: SimulatedRiskContract["tailRiskStatus"] =
    returns.length === 0
      ? "NO_SAMPLE"
      : tailRiskAvailable
        ? "AVAILABLE"
        : "INSUFFICIENT_SAMPLE";
  const riskContract: SimulatedRiskContract = {
    scope: "SIMULATED_PORTFOLIO_LEDGER",
    interval: "1D",
    returnSamples: returns.length,
    startDate: curve.length > 0 ? curve[0].date : null,
    endDate: curve.length > 0 ? curve[curve.length - 1].date : null,
    annualizationPeriods: 252,
    maxDrawdownMethod: "PEAK_TO_TROUGH_ON_MERGED_NET_EQUITY",
    maxDrawdownInitialCapitalIncluded,
    tailRiskStatus,
    tailRiskMinimumSamples: RISK_TAIL_MIN_SAMPLES,
    feesIncluded: true,
    fxConversionApplied: cnyRate !== null,
  };
  const guardianAlerts = Number(status?.guardian_alert_count) || 0;
  const rejectedOrders = Number(status?.rejected_orders_count) || 0;
  const runningCount = Number(status?.running_count) || 0;
  const totalFilledTrades =
    filledOrderCount > 0
      ? filledOrderCount
      : deployments.reduce((acc, dep) => acc + (Number(dep.total_virtual_trades) || 0), 0);
  const watermarkDate = status?.latest_watermark_date ?? null;

  const riskMetrics: RiskMetric[] = [
    {
      key: "cumulative",
      label: "累计收益率",
      value: pct(cumulativePnlPct),
      tone: toneOf(cumulativePnlPct),
      hint: "合并净值相对初始资金",
    },
    {
      key: "max_dd",
      label: "组合最大回撤",
      value: maxDrawdownPct === null ? "历史不足" : pct(maxDrawdownPct, 2, false),
      tone: maxDrawdownPct === null ? "neutral" : "down",
      hint: "以初始资金为峰值起点",
    },
    {
      key: "worst_dd",
      label: "单策略最深回撤",
      value:
        worstStrategyDrawdownPct === null
          ? "历史不足"
          : pct(-Math.abs(worstStrategyDrawdownPct), 2, false),
      tone: worstStrategyDrawdownPct === null ? "neutral" : "down",
      hint: "取各模拟策略最大回撤字段的真实最大值；全部缺失时显示历史不足",
    },
    {
      key: "vol",
      label: "年化波动率",
      value:
        annualizedVolPct === null
          ? returns.length < RISK_VOL_MIN_SAMPLES
            ? "历史不足"
            : "不可用"
          : `${annualizedVolPct.toFixed(2)}%`,
      tone: "neutral",
      hint:
        returns.length < RISK_VOL_MIN_SAMPLES
          ? `历史不足：${returns.length} 个收益样本，至少需 ${RISK_VOL_MIN_SAMPLES} 个`
          : `${returns.length} 个日收益样本 × √252`,
    },
    {
      key: "var",
      label: "VaR（95%）",
      value:
        var95Pct === null
          ? tailRiskStatus === "NO_SAMPLE"
            ? "无样本"
            : "历史不足"
          : pct(var95Pct, 2, false),
      tone: var95Pct === null ? "neutral" : "down",
      hint:
        tailRiskStatus === "NO_SAMPLE"
          ? "无收益样本，不能判定低风险"
          : tailRiskAvailable
            ? `历史 5% 分位（单日），${returns.length} 个样本`
            : `历史不足：${returns.length}/${RISK_TAIL_MIN_SAMPLES} 个日收益样本`,
    },
    {
      key: "guardian",
      label: "守护预警",
      value: `${guardianAlerts} 套`,
      tone: guardianAlerts > 0 ? "caution" : "neutral",
      hint: `运行 ${runningCount} 套 · 拦截 ${rejectedOrders} 笔`,
    },
  ];

  const topHoldings = holdings.slice(0, 5);
  const top3 = holdings.slice(0, 3).reduce((acc, row) => acc + row.marketValueDisplay, 0);
  const top3ConcentrationPct =
    totalDisplay && totalDisplay > 0 ? (top3 / totalDisplay) * 100 : null;

  const disclosures = Array.from(
    new Set(
      deployments
        .flatMap((dep) => accounts[dep.id]?.disclosures ?? [])
        .filter((text) => Boolean(text)),
    ),
  );

  return {
    displayCurrency,
    cnyRate,
    scope: input.scope,
    ledgerCount: datedStates.length,
    totalCount: deployments.length,
    curve,
    initialDisplay: toDisplay(initialUsd),
    equityDisplay: totalDisplay,
    equityUsd,
    cashDisplay,
    holdingsDisplay,
    dayPnlDisplay,
    dayPnlPct,
    cumulativePnlDisplay,
    cumulativePnlPct,
    positionRatioPct:
      holdingsDisplay !== null && totalDisplay && totalDisplay > 0
        ? (holdingsDisplay / totalDisplay) * 100
        : null,
    cashRatioPct:
      cashDisplay !== null && totalDisplay && totalDisplay > 0 ? (cashDisplay / totalDisplay) * 100 : null,
    holdings,
    trades,
    strategies,
    allocation,
    riskMetrics,
    maxDrawdownPct,
    worstStrategyDrawdownPct,
    annualizedVolPct,
    var95Pct,
    riskContract,
    topHoldings,
    top3ConcentrationPct,
    totalFilledTrades,
    rejectedOrders,
    guardianAlerts,
    runningCount,
    failedLedgerIds,
    disclosures,
    watermarkDate,
    asOf: status?.last_evaluated_at ?? null,
  };
}

function investedPlusCash(invested: number, cashDisplay: number | null): number | null {
  if (invested <= 0 && cashDisplay === null) return null;
  return invested + (cashDisplay ?? 0);
}

function toneOf(value: number | null): "up" | "down" | "neutral" {
  if (value === null || !Number.isFinite(value)) return "neutral";
  if (value > 0) return "up";
  if (value < 0) return "down";
  return "neutral";
}

/* -------------------------------- alerts ---------------------------------- */

const LEVEL_SEVERITY: Record<string, { severity: "高" | "中" | "低"; tone: "negative" | "caution" | "accent" }> = {
  L1: { severity: "高", tone: "negative" },
  L2: { severity: "中", tone: "caution" },
  L3: { severity: "低", tone: "accent" },
};

/**
 * 风险预警来源：后端实时巡检（L1 风控离场 / L3 量价异动观察）+ 组合回撤读数。
 * 不把 L2 调仓机会混入「风险预警」，避免未触发/机会与风险混淆。
 */
export function buildRiskAlerts(
  feed: EngineShadowMonitorFeedResponse | null | undefined,
  aggregate: FleetAggregate | null,
): RiskAlertRow[] {
  const rows: RiskAlertRow[] = [];
  const items = feed?.items ?? [];
  for (const item of items) {
    if (item.level === "L2") continue;
    const meta = LEVEL_SEVERITY[item.level] ?? LEVEL_SEVERITY.L3;
    const compactTitle = (item.title_zh || "").split("（")[0].trim() || item.title_zh;
    rows.push({
      key: item.event_id,
      severity: meta.severity,
      title: compactTitle,
      detail: item.reason_zh,
      timeLabel: dateShortLabel(item.bar_date),
      tone: meta.tone,
    });
  }
  if (aggregate) {
    if (aggregate.maxDrawdownPct !== null && aggregate.maxDrawdownPct < -0.5) {
      rows.push({
        key: "portfolio-drawdown",
        severity: Math.abs(aggregate.maxDrawdownPct) >= 5 ? "中" : "低",
        title: `组合回撤 ${pct(aggregate.maxDrawdownPct, 2, false)}（初始资金起算）`,
        detail: aggregate.worstStrategyDrawdownPct
          ? `单策略最深回撤 ${pct(-aggregate.worstStrategyDrawdownPct, 2, false)}；守护预警 ${aggregate.guardianAlerts} 套。`
          : `守护预警 ${aggregate.guardianAlerts} 套。`,
        timeLabel: dateShortLabel(aggregate.watermarkDate),
        tone: Math.abs(aggregate.maxDrawdownPct) >= 5 ? "caution" : "accent",
      });
    }
    if (aggregate.guardianAlerts > 0) {
      rows.push({
        key: "guardian",
        severity: "中",
        title: `${aggregate.guardianAlerts} 套策略进入守护观察`,
        detail: "守护状态来自后端部署字段，可在「账户与风控管理」查看逐策略原因。",
        timeLabel: dateShortLabel(aggregate.watermarkDate),
        tone: "caution",
      });
    }
  }
  const order = { 高: 0, 中: 1, 低: 2 } as const;
  return rows.sort((a, b) => order[a.severity] - order[b.severity]).slice(0, 6);
}

/* ------------------------------ policy banner ------------------------------ */

export type LiveLockState = {
  /** 实盘是否明确处于关闭状态（true=关闭，false=已解锁，null=数据缺失）。 */
  liveLocked: boolean | null;
  /** 被风控急停锁定。 */
  killSwitchActive: boolean;
  /** 当前执行模式中文。 */
  modeLabel: string;
  modeTone: "positive" | "negative" | "caution" | "accent";
  note: string;
};

export function resolveLiveLock(
  policy: RiskPolicyData | null | undefined,
  status: EngineAutopilotStatusResponse | null | undefined,
): LiveLockState {
  const policyLocked =
    policy === null || policy === undefined
      ? null
      : policy.execution_mode !== "LIVE_AUTO" && policy.live_unlocked !== true;
  const statusLocked =
    status === null || status === undefined || typeof status.live_trading_locked !== "boolean"
      ? null
      : status.live_trading_locked && status.default_execution_mode !== "LIVE_AUTO";
  let liveLocked: boolean | null;
  if (policyLocked === false || statusLocked === false) liveLocked = false;
  else if (policyLocked === true || statusLocked === true) liveLocked = true;
  else liveLocked = null;

  const killSwitchActive = Boolean(policy?.kill_switch_active);
  const mode = policy?.execution_mode || status?.default_execution_mode || "";
  const modeLabel =
    mode === "SEMI_AUTO"
      ? "半自动人工确认"
      : mode === "LIVE_AUTO"
        ? "受控全自动实盘"
        : mode === "READ_ONLY_PAPER" || mode === "VIRTUAL_PAPER"
          ? "模拟盘（只读 + 模拟）"
          : "不可用";
  const modeTone: LiveLockState["modeTone"] =
    mode === "LIVE_AUTO" ? "negative" : mode === "SEMI_AUTO" ? "caution" : "positive";

  let note = "以现有模拟策略与虚拟账本真实数据为准，不代表真实账户收益。";
  if (liveLocked === false) {
    note = "实盘通道已解锁：本页不提供任何绕过安全锁的入口，请到「账户与风控管理 → 风控与授权」核对。";
  } else if (liveLocked === null) {
    note = "实盘锁定状态未取得：仅展示模拟账本数据，涉及真实资金的操作以风控页为准。";
  } else if (killSwitchActive) {
    note = "全局 Kill-Switch 急停锁定中：仅保留已有持仓与模拟数据查看。";
  }
  return { liveLocked, killSwitchActive, modeLabel, modeTone, note };
}

const NATIVE_SYMBOLS: Record<string, string> = {
  USD: "$",
  HKD: "HK$",
  CNY: "¥",
  USDT: "$",
  USDC: "$",
};

/** 原币价格（不做 CNY 折算，避免与「持仓市值（折算）」混淆口径）。 */
export function priceNative(value: number | null | undefined, currency: string, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  const sym = NATIVE_SYMBOLS[(currency || "").toUpperCase()] ?? "";
  const abs = Math.abs(value);
  const shown = abs >= 1000 ? abs.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits }) : abs.toFixed(digits);
  return `${value < 0 ? "-" : ""}${sym}${shown}`;
}

/** 通用数量格式：加密/美股小数位不同，最多 4 位，去尾零。 */
export function qty(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "不可用";
  return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
}
