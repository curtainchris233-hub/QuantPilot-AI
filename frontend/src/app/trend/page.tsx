"use client";

import { Suspense } from "react";
import dynamic from "next/dynamic";
import { PanelRight, RefreshCw } from "lucide-react";
import { SymbolTabStrip } from "@/components/SymbolTabStrip";
import { ByokTriggerButton } from "@/components/ByokLocalVaultCard";
import { useViewer } from "@/lib/viewer";
import { ConfirmDialog } from "@/components/motion";
import { Button, LoadingBlock, PageHead, Pill, QualityBadge, fmtMoney } from "@/components/ui";
import { useTrendWorkbenchState } from "@/features/trend/useTrendWorkbenchState";
import { TrendWatchlistColumn } from "@/features/trend/TrendWatchlistColumn";
import { TrendCenterStage } from "@/features/trend/TrendCenterStage";
import { TrendVerdictColumn } from "@/features/trend/TrendVerdictColumn";
import { TrendDrawer } from "@/features/trend/TrendDrawer";
import {
  TrendAlertsDrawer,
  TrendPlanDrawer,
  TrendScorecardDrawer,
} from "@/features/trend/TrendPanels";

const DirectionScorecardPanel = dynamic(
  () => import("@/components/DirectionScorecardPanel").then((m) => m.DirectionScorecardPanel),
  {
    loading: () => <div className="glass-subcard min-h-[180px] rounded-subcard p-3" />,
  },
);

function TrendWorkbenchInner() {
  const { accessTier } = useViewer();
  const tw = useTrendWorkbenchState();
  const {
    matchedAnalysis,
    isReplayActive,
    analysisDrawerOpen,
    setAnalysisDrawerOpen,
    refreshing,
    loadAnalysis,
    liveConfirmOpen,
    setLiveConfirmOpen,
    sendingIntent,
    selectedSendAccount,
    sendQty,
    ccy,
    symbol,
    executeSendPlanToRiskQueue,
  } = tw;

  return (
    <div className="min-w-0">
      {/* 页面标题行：标题 + 真实数据状态 + 工作标签（保留多标的快速切换能力） */}
      <div className="mb-2 flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <h1 className="text-h2 font-semibold tracking-tight text-ink">K线趋势</h1>
          {matchedAnalysis ? (
            <QualityBadge
              quality={matchedAnalysis.data_quality.quality_status}
              asOf={matchedAnalysis.data_quality.fetched_at}
            />
          ) : null}
          {isReplayActive ? <Pill tone="caution">历史回放中</Pill> : null}
          <button
            type="button"
            onClick={() => loadAnalysis({ forceRefresh: true })}
            title="刷新走势数据"
            className="pressable inline-flex items-center gap-1 rounded-control px-1.5 py-0.5 text-nano font-medium text-muted hover:bg-panelAlt hover:text-ink"
          >
            <RefreshCw className={refreshing ? "h-3 w-3 animate-spin" : "h-3 w-3"} aria-hidden />
            刷新
          </button>
          <SymbolTabStrip
            activeSymbol={matchedAnalysis?.canonical_symbol || symbol}
            mode="trend"
            onSelectSymbol={tw.selectSymbol}
            className="!rounded-control !py-0.5 min-w-0 max-w-full md:max-w-[460px]"
          />
        </div>
        <div className="flex items-center gap-1">
          {accessTier === "PUBLIC_READ_ONLY" ? <ByokTriggerButton /> : null}
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setAnalysisDrawerOpen(true)}
            className="!min-h-[30px] !px-2.5 !py-1 !text-label xl:hidden"
            icon={<PanelRight className="h-3.5 w-3.5 text-accent" aria-hidden />}
            ariaLabel="打开趋势与动量分析面板"
          >
            趋势与动量
          </Button>
        </div>
      </div>

      {/* 三栏：自选股 18% / K 线与信号 57% / 趋势与动量 25%（1024 起右栏收入抽屉） */}
      <div className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-[232px_minmax(0,1fr)] xl:grid-cols-[minmax(0,18fr)_minmax(0,57fr)_minmax(0,25fr)]">
        <TrendWatchlistColumn tw={tw} />
        <TrendCenterStage tw={tw} />
        <TrendVerdictColumn tw={tw} />
      </div>

      {/* 窄屏（≤1279px）：右栏作为独立抽屉详情 */}
      <TrendDrawer
        open={analysisDrawerOpen}
        onClose={() => setAnalysisDrawerOpen(false)}
        title="趋势与动量"
        description="与主图同一标的、同一周期；切换标的或周期会立即重算。"
        widthClass="sm:max-w-[420px]"
      >
        <TrendVerdictColumn tw={tw} inDrawer />
      </TrendDrawer>

      <TrendPlanDrawer tw={tw} />
      <TrendAlertsDrawer tw={tw} />
      <TrendScorecardDrawer tw={tw} ScorecardPanel={DirectionScorecardPanel} />

      {/* 实盘账户二次确认（原有安全边界，保持不变） */}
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
                {matchedAnalysis.plan.direction === "SHORT" ? "卖出" : "买入"}{" "}
                {matchedAnalysis.canonical_symbol} · 数量 {sendQty} · 止损{" "}
                {matchedAnalysis.plan.stop_loss != null
                  ? fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy)
                  : "—"}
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
        <div className="space-y-3">
          <PageHead
            stage="图表与研究 · 走势与复盘"
            title="K线趋势"
            subtitle="主图、成交量、交易信号与趋势动量分析同步联动。"
          />
          <LoadingBlock label="正在初始化 K 线趋势工作台…" rows={6} />
        </div>
      }
    >
      <TrendWorkbenchInner />
    </Suspense>
  );
}
