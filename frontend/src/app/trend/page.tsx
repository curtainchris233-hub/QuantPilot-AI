"use client";

import { Suspense } from "react";
import { BookOpenText, Lock, RefreshCw, Search, Star, TrendingUp, X } from "lucide-react";
import { SymbolTabStrip } from "@/components/SymbolTabStrip";
import { AnimatedNumber, ConfirmDialog, IconSwap } from "@/components/motion";
import {
  Button,
  Card,
  DeltaText,
  LoadingBlock,
  PageHead,
  Pill,
  QualityBadge,
  fmtMoney,
} from "@/components/ui";
import { useTrendWorkbenchState } from "@/features/trend/useTrendWorkbenchState";
import { TrendWatchlistColumn } from "@/features/trend/TrendWatchlistColumn";
import { TrendCenterStage } from "@/features/trend/TrendCenterStage";
import { TrendVerdictColumn } from "@/features/trend/TrendVerdictColumn";
import { stanceTone } from "@/features/trend/trendHelpers";

function TrendWorkbenchInner() {
  const tw = useTrendWorkbenchState();
  const {
    canAccessPrivate,
    symbol,
    searchInput,
    setSearchInput,
    searchErr,
    setSearchErr,
    refreshing,
    watchPending,
    sendingIntent,
    liveConfirmOpen,
    setLiveConfirmOpen,
    matchedAnalysis,
    isReplayActive,
    selectedSendAccount,
    sendQty,
    inWatchlist,
    ccy,
    loadAnalysis,
    selectSymbol,
    handleSearchSubmit,
    handleToggleWatch,
    executeSendPlanToRiskQueue,
  } = tw;

  return (
    <div className="space-y-3">
      <SymbolTabStrip
        activeSymbol={matchedAnalysis?.canonical_symbol || symbol}
        mode="trend"
        onSelectSymbol={selectSymbol}
      />

      <PageHead
        stage="图表与研究 · 走势与复盘"
        title="K 线趋势"
        subtitle="自动识别走势结构与关键买卖观察位，支持多周期联动、叠加策略信号点位与无剧透历史回放。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              href={`/stock/${encodeURIComponent(matchedAnalysis?.canonical_symbol || symbol)}`}
              icon={<TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              个股详情
            </Button>
            <Button
              variant="secondary"
              size="sm"
              href={`/predictions?view=report&symbol=${encodeURIComponent(matchedAnalysis?.canonical_symbol || symbol)}`}
              icon={<BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              AI 研报
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => loadAnalysis({ forceRefresh: true })}
              loading={refreshing}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新走势
            </Button>
          </div>
        }
      />

      {/* Symbol Switcher & Readout Strip */}
      <Card>
        <div className="flex flex-col gap-2.5 p-3 lg:flex-row lg:items-center lg:justify-between">
          <form
            onSubmit={handleSearchSubmit}
            className="flex min-w-0 flex-1 flex-wrap items-center gap-2 sm:flex-nowrap lg:max-w-lg"
            role="search"
          >
            <div className="relative min-w-[160px] flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                id="trend-symbol-input"
                value={searchInput}
                onChange={(e) => {
                  setSearchInput(e.target.value);
                  if (searchErr) setSearchErr(null);
                }}
                placeholder="输入代码或中文名（如 NVDA / 腾讯 / 600519 / BTC-USDT）"
                autoComplete="off"
                spellCheck={false}
                className="h-9 w-full rounded-control border border-lineStrong bg-panelSolid pl-8 pr-8 text-label text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
              />
              {searchInput ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchInput("");
                    setSearchErr(null);
                  }}
                  aria-label="清空输入"
                  className="pressable absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              ) : null}
            </div>
            <Button type="submit" variant="primary" size="sm">
              切换标的
            </Button>
            <Button
              type="button"
              variant={canAccessPrivate && inWatchlist ? "primary" : "secondary"}
              size="sm"
              onClick={handleToggleWatch}
              loading={watchPending}
              aria-pressed={canAccessPrivate ? inWatchlist : undefined}
              title={
                !canAccessPrivate
                  ? "管理员登录后可保存个人自选监测"
                  : inWatchlist
                    ? "已在自选监测池中，点击可移出"
                    : "加入自选监测池，出现新买卖点或中枢突破才提醒"
              }
              icon={
                !canAccessPrivate ? (
                  <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                ) : (
                  <IconSwap
                    active={inWatchlist}
                    className="h-3.5 w-3.5"
                    onIcon={<Star className="h-3.5 w-3.5 fill-current" />}
                    offIcon={<Star className="h-3.5 w-3.5" />}
                  />
                )
              }
            >
              {canAccessPrivate && inWatchlist ? "已监测" : "自选监测"}
            </Button>
          </form>

          {matchedAnalysis ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-micro">
              <div className="flex items-baseline gap-1.5">
                <span className="num text-lead font-semibold text-ink">
                  {matchedAnalysis.canonical_symbol}
                </span>
                <span className="max-w-[160px] truncate text-label text-muted">
                  {matchedAnalysis.name}
                </span>
              </div>
              <div className="flex items-baseline gap-1.5">
                <span className="num text-h3 font-semibold text-ink">
                  <AnimatedNumber
                    value={matchedAnalysis.replay.cutoff_close}
                    format={(v) => fmtMoney(v, 2, ccy)}
                    duration={340}
                  />
                </span>
                <DeltaText value={matchedAnalysis.replay.cutoff_change_pct} />
              </div>
              <Pill tone={stanceTone(matchedAnalysis.resonance.stance)}>
                {matchedAnalysis.resonance.verdict_label}
              </Pill>
              {isReplayActive ? (
                <Pill tone="caution" title="当前处于零未来函数历史回放截断视角">
                  回放截点 · {matchedAnalysis.replay.cutoff_label}
                </Pill>
              ) : (
                <QualityBadge
                  quality={matchedAnalysis.data_quality.quality_status}
                  asOf={matchedAnalysis.data_quality.fetched_at}
                />
              )}
            </div>
          ) : (
            <div className="text-micro text-muted">
              正在同步 <span className="num font-semibold text-ink">{symbol}</span> 结构数据…
            </div>
          )}
        </div>
        {searchErr ? (
          <div className="animate-qp-shake border-t border-line px-3 py-1.5 text-micro text-negative" role="alert">
            {searchErr}
          </div>
        ) : null}
      </Card>

      {/* 3-Column Workbench */}
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[288px_minmax(0,1fr)_336px] xl:items-start">
        <TrendWatchlistColumn tw={tw} />
        <TrendCenterStage tw={tw} />
        <TrendVerdictColumn tw={tw} />
      </div>

      {/* Anti-misclick Confirmation when routing a trend plan to a LIVE account */}
      <ConfirmDialog
        open={liveConfirmOpen}
        tone="danger"
        title="确认将结构计划提交至实盘账户（LIVE）？"
        description={
          matchedAnalysis ? (
            <div className="space-y-1.5">
              <p>
                目标账户：<strong>{selectedSendAccount?.name}</strong>（实盘环境）。
              </p>
              <p className="num">
                {matchedAnalysis.plan.direction === "SHORT" ? "卖出" : "买入"} {matchedAnalysis.canonical_symbol} · 数量{" "}
                {sendQty} · 止损{" "}
                {matchedAnalysis.plan.stop_loss != null ? fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy) : "—"}
              </p>
              <p className="text-micro text-muted">
                系统仍会强制执行硬风控校验；若当前处于「半自动模式」，该单将先进入待人工确认队列。
              </p>
            </div>
          ) : (
            ""
          )
        }
        confirmLabel="确认提交实盘校验"
        cancelLabel="取消"
        loading={sendingIntent}
        onConfirm={executeSendPlanToRiskQueue}
        onCancel={() => setLiveConfirmOpen(false)}
      />
    </div>
  );
}

export default function TrendWorkbenchPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <PageHead
            stage="深度分析 · 走势与回放"
            title="K 线趋势工作台"
            subtitle="多周期走势结构、支撑压力位、买卖信号与历史逐根回放验证。"
          />
          <LoadingBlock label="正在初始化 K 线趋势工作台…" rows={6} />
        </div>
      }
    >
      <TrendWorkbenchInner />
    </Suspense>
  );
}
