import type { EngineAutopilotStatusResponse, Portfolio } from "@/lib/api";

export type PaperSummaryLedger = "shadow" | "manual";

export type PortfolioLoadSlice =
  | { state: "loading" }
  | { state: "error"; error: string }
  | { state: "ready"; data: Portfolio };

export type PaperSummaryFleetItem = NonNullable<EngineAutopilotStatusResponse["deployments"]>[number];

export type ResolvedPaperSummary = {
  ledger: PaperSummaryLedger;
  sourceLabel: string;
  ccy: string;
  nav: number | null;
  pnl: number | null;
  pnlLabel: string;
  totalRet: number | null;
  fleetCount: number;
  fleets: PaperSummaryFleetItem[];
  cash: number | null;
  holdingsValue: number | null;
  holdingsCount: number;
  ctaHref: string;
  canToggleManual: boolean;
  canToggleShadow: boolean;
};

function finiteOrNull(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/**
 * Resolve the workbench Paper Trading Summary card strictly from ONE ledger.
 *
 * - `"shadow"`: 100% from `/api/engine/autopilot/status` (shadow strategy fleet),
 *   matching `/trading` primary screen (`PaperTradingDashboard`).
 * - `"manual"`: 100% from `/api/signals/portfolio` (`local_paper` manual ledger),
 *   using a single FX view from `multi_fx_views[baseCurrency]` (or the response's
 *   own `display_currency`).
 *
 * Cross-ledger borrowing and cross-source FX mixing are strictly forbidden:
 * missing metrics stay `null` and render as `"暂无"`.
 */
export function resolvePaperSummary(params: {
  preferredLedger: PaperSummaryLedger | null;
  canAccessPrivate: boolean;
  baseCurrency?: string | null;
  portfolioState: PortfolioLoadSlice;
  autopilotData: EngineAutopilotStatusResponse | null | undefined;
}): ResolvedPaperSummary {
  const { preferredLedger, canAccessPrivate, portfolioState, autopilotData } = params;
  const reqCcy = String(params.baseCurrency || "CNY").toUpperCase();

  const deployments = Array.isArray(autopilotData?.deployments) ? autopilotData.deployments : [];
  const fleetCount = autopilotData?.running_count ?? autopilotData?.fleet_count ?? deployments.length;
  const hasShadowFleets = deployments.length > 0 || fleetCount > 0;
  const hasShadow = Boolean(
    autopilotData &&
      (hasShadowFleets ||
        finiteOrNull(autopilotData.total_equity) !== null ||
        finiteOrNull(autopilotData.total_equity_cny) !== null),
  );
  const hasManual = Boolean(
    canAccessPrivate &&
      portfolioState.state === "ready" &&
      portfolioState.data.account_available !== false,
  );

  let ledger: PaperSummaryLedger;
  if (preferredLedger === "manual" && canAccessPrivate) {
    ledger = "manual";
  } else if (preferredLedger === "shadow") {
    ledger = "shadow";
  } else if (hasShadowFleets) {
    ledger = "shadow";
  } else if (hasManual) {
    ledger = "manual";
  } else {
    ledger = "shadow";
  }

  if (ledger === "manual") {
    if (!canAccessPrivate || portfolioState.state !== "ready" || portfolioState.data.account_available === false) {
      return {
        ledger: "manual",
        sourceLabel: "手工模拟盘",
        ccy: reqCcy,
        nav: null,
        pnl: null,
        pnlLabel: "浮动盈亏",
        totalRet: null,
        fleetCount: 0,
        fleets: [],
        cash: null,
        holdingsValue: null,
        holdingsCount: 0,
        ctaHref: "/trading?tab=orders",
        canToggleManual: canAccessPrivate,
        canToggleShadow: hasShadow,
      };
    }

    const portfolio = portfolioState.data;
    const fxViews = portfolio.multi_fx_views as Record<string, Record<string, unknown>> | undefined;
    const matchedView = fxViews && fxViews[reqCcy] ? fxViews[reqCcy] : null;
    const viewCcy = String(
      matchedView?.display_currency || portfolio.display_currency || reqCcy || "CNY",
    ).toUpperCase();

    const nav = finiteOrNull(matchedView ? matchedView.total_nav : portfolio.total_nav);
    const pnl = finiteOrNull(
      matchedView ? matchedView.total_unrealized_pnl : portfolio.total_unrealized_pnl,
    );
    const totalRet = finiteOrNull(
      matchedView ? matchedView.realized_return_pct : portfolio.realized_return_pct,
    );
    const cash = finiteOrNull(matchedView ? matchedView.cash : portfolio.cash);
    const holdingsValue = finiteOrNull(
      matchedView ? matchedView.holdings_value : portfolio.holdings_value,
    );
    const holdingsCount = Array.isArray(portfolio.holdings) ? portfolio.holdings.length : 0;

    return {
      ledger: "manual",
      sourceLabel: "手工模拟盘",
      ccy: viewCcy,
      nav,
      pnl,
      pnlLabel: "浮动盈亏",
      totalRet,
      fleetCount: 0,
      fleets: [],
      cash,
      holdingsValue,
      holdingsCount,
      ctaHref: "/trading?tab=orders",
      canToggleManual: canAccessPrivate,
      canToggleShadow: hasShadow,
    };
  }

  // Strictly "shadow" ledger (/api/engine/autopilot/status only)
  const displayCcy = reqCcy === "CNY" ? "CNY" : "USD";
  const fxRate = finiteOrNull(autopilotData?.usd_cny_rate);
  const rawEqUsd = finiteOrNull(autopilotData?.total_equity);
  const rawEqCny = finiteOrNull(autopilotData?.total_equity_cny);
  const rawPnlUsd = finiteOrNull(autopilotData?.total_pnl);
  const rawPnlCny = finiteOrNull(autopilotData?.total_pnl_cny);

  const nav =
    displayCcy === "CNY"
      ? rawEqCny ?? (rawEqUsd !== null && fxRate !== null ? Number((rawEqUsd * fxRate).toFixed(2)) : null)
      : rawEqUsd;
  const pnl =
    displayCcy === "CNY"
      ? rawPnlCny ?? (rawPnlUsd !== null && fxRate !== null ? Number((rawPnlUsd * fxRate).toFixed(2)) : null)
      : rawPnlUsd;
  const totalRet = finiteOrNull(autopilotData?.total_return_pct);

  return {
    ledger: "shadow",
    sourceLabel: "影子策略组合",
    ccy: displayCcy,
    nav,
    pnl,
    pnlLabel: canAccessPrivate ? "累计盈亏" : "运行策略",
    totalRet,
    fleetCount,
    fleets: deployments.slice(0, 3),
    cash: null,
    holdingsValue: null,
    holdingsCount: 0,
    ctaHref: "/trading",
    canToggleManual: hasManual,
    canToggleShadow: hasShadow,
  };
}
