"use client";

/**
 * 06 模拟交易 /trading — 已批准设计的第一屏。
 *
 * 结构（对应 pages.json id=06 的 required_regions）：
 * - 模拟账户：标题 / 模拟账户标识 / 实盘未开启与隔离说明 / 组合范围选择 / 数据更新时间 / 刷新
 * - 第一行：组合净值、组合净值曲线、市场配置、风险指标
 * - 第二行：运行中策略、风险预警
 * - 第三行：模拟持仓（含成交/排行/组合风险页签）、模拟成交
 * 原有账户、委托、风控授权、复盘与自动化能力保留在下方「账户与风控管理」区。
 */

import { useMemo, useState, type ReactNode } from "react";
import clsx from "clsx";
import { Info, RefreshCw, ShieldCheck, TriangleAlert } from "lucide-react";
import { Pill } from "@/components/ui";
import type { RiskPolicyData } from "@/lib/api";
import type { TradingTab } from "./tradingHelpers";
import {
  beijingDateTime,
  resolveLiveLock,
  type FleetScope,
} from "./paperTradingHelpers";
import type { PaperTradingState } from "./usePaperTradingState";
import {
  AllocationCard,
  EquityCurveCard,
  PortfolioNavCard,
  RiskMetricsCard,
} from "./PaperTradingTopCards";
import { RiskAlertsCard, RunningStrategiesCard } from "./PaperTradingStrategyCards";
import { HoldingsAndTabsCard, RecentTradesCard, type PaperTab } from "./PaperTradingBottomCards";

export function PaperTradingDashboard({
  state,
  policy,
  overviewAccounts,
  refreshing,
  onRefresh,
  onOpenManagement,
}: {
  state: PaperTradingState;
  policy: RiskPolicyData | null;
  overviewAccounts: { environment: string; access_mode: string }[];
  refreshing: boolean;
  onRefresh: () => void;
  onOpenManagement: (tab?: TradingTab) => void;
}) {
  const {
    scope,
    setScope,
    loading,
    ledgerLoading,
    error,
    status,
    arena,
    feed,
    fleet,
    aggregate,
    alerts,
    curveGapReason,
    refresh,
  } = state;
  const [tab, setTab] = useState<PaperTab>("holdings");

  const lock = useMemo(() => resolveLiveLock(policy, status), [policy, status]);
  const accountKinds = useMemo(() => {
    const paper = overviewAccounts.filter((a) => a.environment !== "LIVE").length;
    const live = overviewAccounts.filter((a) => a.environment === "LIVE").length;
    const liveTradable = overviewAccounts.filter(
      (a) => a.environment === "LIVE" && a.access_mode === "TRADE_ENABLED",
    ).length;
    return { paper, live, liveTradable, total: overviewAccounts.length };
  }, [overviewAccounts]);

  const updatedAt = beijingDateTime(aggregate?.asOf);
  const scopeCount = aggregate?.totalCount ?? fleet.length;
  const tradedCount = fleet.filter(
    (dep) => dep.hasLedger || Number(dep.total_virtual_trades) > 0,
  ).length;
  const scopeLabel = scope === "all" ? `${scopeCount} 套账本` : `已交易 ${tradedCount} 套`;
  const feedGenerated = beijingDateTime(feed?.generated_at);
  const feedHeadline = feed?.headline_plain_zh ?? null;

  const openHoldingsTab = (next: PaperTab) => {
    setTab(next);
    if (typeof document !== "undefined") {
      document.getElementById("paper-trading-bottom")?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  return (
    <div className="space-y-3">
      {/* ------------------------------ 模拟账户 ------------------------------ */}
      <section data-design-region="模拟账户" aria-label="模拟账户" className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h1 className="text-h1 font-bold tracking-tight text-ink">模拟交易</h1>
            <Pill tone="accent">虚拟资金</Pill>
            <Pill tone="negative">实盘关闭</Pill>
            <LockBanner lock={lock} />
          </div>

          <div className="flex w-full flex-wrap items-center justify-end gap-2 sm:w-auto">
            <label className="relative inline-flex w-full items-center sm:w-auto">
              <span className="sr-only">模拟组合范围</span>
              <select
                aria-label="模拟组合范围"
                value={scope}
                onChange={(event) => setScope(event.target.value as FleetScope)}
                className="pressable h-8 w-full appearance-none truncate rounded-control border border-lineStrong bg-panelSolid py-1 pl-2.5 pr-7 text-micro font-medium text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30 sm:w-auto sm:min-w-[196px] sm:max-w-[280px]"
              >
                <option value="all">影子策略组合（全部 {scopeCount} 套账本）</option>
                <option value="traded">已产生模拟交易（{tradedCount} 套账本）</option>
              </select>
              <svg
                className="pointer-events-none absolute right-2 h-3 w-3 text-muted"
                viewBox="0 0 12 12"
                fill="none"
                aria-hidden
              >
                <path d="M2.5 4.5 6 8l3.5-3.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
              </svg>
            </label>

            <span className="num whitespace-nowrap text-nano text-muted">
              数据更新：{updatedAt ? `${updatedAt}（北京）` : "不可用"}
              {aggregate?.watermarkDate ? ` · 净值截至 ${aggregate.watermarkDate}` : ""}
            </span>

            <button
              type="button"
              onClick={onRefresh}
              aria-label="刷新模拟交易数据"
              title="刷新模拟交易数据"
              className="pressable inline-flex h-8 w-8 items-center justify-center rounded-control border border-lineStrong bg-panelSolid text-inkSoft transition-colors duration-fast hover:border-accent/45 hover:text-accentStrong focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-60"
              disabled={refreshing}
            >
              <RefreshCw className={clsx("h-3.5 w-3.5", refreshing && "qp-spinner")} aria-hidden />
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-nano text-muted">
          <span className="inline-flex items-center gap-1">
            <ShieldCheck className="h-3 w-3 text-positive" aria-hidden />
            模拟与实盘隔离：影子策略使用 100% 虚拟资金账本
          </span>
          <span className="hidden sm:inline">·</span>
          <span>
            执行模式：<span className="font-medium text-inkSoft">{lock.modeLabel}</span>
          </span>
          <span className="hidden sm:inline">·</span>
          <span>
            账户：<span className="num text-inkSoft">{accountKinds.paper}</span> 个模拟
            {accountKinds.live > 0 ? (
              <>
                {" / "}
                <span className="num text-caution">{accountKinds.live}</span> 个实盘
                {accountKinds.liveTradable > 0 ? (
                  <span className="text-negative">（其中 {accountKinds.liveTradable} 个已开启交易权限）</span>
                ) : (
                  <span>（均未开启交易权限）</span>
                )}
              </>
            ) : null}
          </span>
          <span className="hidden sm:inline">·</span>
          <button
            type="button"
            onClick={() => onOpenManagement("accounts")}
            className="pressable font-medium text-accentStrong hover:underline"
          >
            账户与风控管理 →
          </button>
        </div>

        {error ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-negative/30 bg-negativeSoft/60 px-3 py-1.5 text-micro text-negative">
            <span className="inline-flex items-center gap-1.5">
              <TriangleAlert className="h-3.5 w-3.5 shrink-0" aria-hidden />
              模拟交易总览加载失败：{error}
            </span>
            <button type="button" onClick={() => void refresh()} className="font-semibold underline">
              重试
            </button>
          </div>
        ) : null}
      </section>

      {/* --------------------------- 第一行：净值与风险 --------------------------- */}
      <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-[1.55fr_2.45fr_1.3fr_0.9fr]">
        <PortfolioNavCard
          aggregate={aggregate}
          loading={loading}
          scopeLabel={scopeLabel}
          onRetry={() => void refresh()}
        />
        <EquityCurveCard
          aggregate={aggregate}
          loading={loading || ledgerLoading}
          gapReason={curveGapReason}
          onRetry={() => void refresh()}
        />
        <AllocationCard aggregate={aggregate} loading={loading} />
        <RiskMetricsCard aggregate={aggregate} loading={loading} />
      </div>

      {/* ----------------------------- 第二行：策略与预警 ----------------------------- */}
      <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-[2.75fr_1fr]">
        <RunningStrategiesCard
          aggregate={aggregate}
          loading={loading}
          onOpenAll={() => openHoldingsTab("rank")}
        />
        <RiskAlertsCard
          alerts={alerts}
          loading={loading}
          feedHeadline={feedHeadline}
          generatedAt={feedGenerated ? `${feedGenerated}` : null}
          levelCounts={feed?.active_counts ?? null}
        />
      </div>

      {/* ----------------------------- 第三行：持仓与成交 ----------------------------- */}
      <div id="paper-trading-bottom" className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-[2.75fr_1fr]">
        <HoldingsAndTabsCard
          aggregate={aggregate}
          arena={arena}
          loading={loading || ledgerLoading}
          activeTab={tab}
          onTabChange={setTab}
          onOpenManagement={() => onOpenManagement("portfolio_risk")}
        />
        <RecentTradesCard
          aggregate={aggregate}
          loading={loading}
          onOpenAll={() => openHoldingsTab("trades")}
        />
      </div>
    </div>
  );
}

function LockBanner({ lock }: { lock: ReturnType<typeof resolveLiveLock> }): ReactNode {
  const tone = lock.killSwitchActive
    ? "border-negative/35 bg-negativeSoft/70 text-negative"
    : lock.liveLocked === false
      ? "border-negative/35 bg-negativeSoft/70 text-negative"
      : lock.liveLocked === null
        ? "border-caution/35 bg-cautionSoft/70 text-caution"
        : "border-accent/30 bg-accentSoft/60 text-inkSoft";

  const headline = lock.killSwitchActive
    ? "Kill-Switch 急停锁定中"
    : lock.liveLocked === false
      ? "实盘通道已解锁"
      : lock.liveLocked === null
        ? "实盘锁定状态未取得"
        : "实盘未开启";

  return (
    <span
      className={clsx(
        "inline-flex min-w-0 max-w-full items-start gap-1.5 rounded-[12px] border px-2.5 py-1 text-micro sm:items-center sm:rounded-pill",
        tone,
      )}
      title={lock.note}
    >
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 sm:mt-0" aria-hidden />
      <span className="min-w-0 whitespace-normal break-words sm:truncate" title="实盘未开启：当前为模拟交易，影子策略虚拟账本按真实市场规则撮合，数据不代表真实账户收益。">
        <strong className="font-semibold">{headline}</strong>
        <span className="ml-1 font-normal">（当前为模拟交易，虚拟资金，不代表真实账户收益）</span>
      </span>
    </span>
  );
}
