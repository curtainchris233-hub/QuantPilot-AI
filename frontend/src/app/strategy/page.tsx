"use client";

import dynamic from "next/dynamic";
import { Suspense } from "react";
import clsx from "clsx";
import {
  Bot,
  FlaskConical,
  GitCompareArrows,
  Layers,
  LineChart,
  ListTodo,
  Rocket,
  ShieldCheck,
} from "lucide-react";
import { normalizeSymbolInput } from "@/lib/format";
import { AiStrategyCopilotPanel } from "@/components/AiStrategyCopilotPanel";
import { MotionPanel } from "@/components/motion";
import { Badge, Button, Card, LoadingBlock, PageHead, SegmentedTabs } from "@/components/ui";
import { DENSE_TABLE, type LabTab } from "@/features/strategy/strategyHelpers";
import { useStrategyLabState } from "@/features/strategy/useStrategyLabState";

const AsyncJobsDrawer = dynamic(
  () => import("@/components/AsyncJobsDrawer").then((m) => m.AsyncJobsDrawer),
  { ssr: false },
);
const SyncConflictModal = dynamic(
  () => import("@/components/SyncConflictModal").then((m) => m.SyncConflictModal),
  { ssr: false },
);
const StrategyExecutionForm = dynamic(
  () => import("@/features/strategy/StrategyExecutionForm").then((m) => m.StrategyExecutionForm),
  { loading: () => <LoadingBlock label="正在加载策略参数面板…" rows={3} /> },
);
const StrategyDiagnosticsTabs = dynamic(
  () => import("@/features/strategy/StrategyDiagnosticsTabs").then((m) => m.StrategyDiagnosticsTabs),
  { loading: () => <LoadingBlock label="正在加载回测诊断结果…" rows={4} /> },
);
const CashParkingPanel = dynamic(
  () => import("@/components/CashParkingPanel").then((m) => m.CashParkingPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载现金停泊防守分析…" rows={4} /> },
);
const StrategyResearchCenterPanel = dynamic(
  () => import("@/components/StrategyResearchCenterPanel").then((m) => m.StrategyResearchCenterPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略严选与防过拟合验证中心…" rows={5} /> },
);
const StrategyRobustnessPanel = dynamic(
  () => import("@/components/StrategyRobustnessPanel").then((m) => m.StrategyRobustnessPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载参数高原与稳健性压测…" rows={5} /> },
);
const UnifiedStrategyStudioPanel = dynamic(
  () => import("@/components/UnifiedStrategyStudioPanel").then((m) => m.UnifiedStrategyStudioPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载统一策略工作室…" rows={5} /> },
);
const PortfolioBacktestEvolutionPanel = dynamic(
  () =>
    import("@/components/PortfolioBacktestEvolutionPanel").then(
      (m) => m.PortfolioBacktestEvolutionPanel,
    ),
  { ssr: false, loading: () => <LoadingBlock label="正在加载组合回测与进化面板…" rows={5} /> },
);
const FactorResearchLabPanel = dynamic(
  () => import("@/components/FactorResearchLabPanel").then((m) => m.FactorResearchLabPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载因子研究实验室…" rows={5} /> },
);

function StrategyLabInner() {
  const sl = useStrategyLabState();
  const {
    router,
    canAccessPrivate,
    canMutateLocalResearch,
    runtimeMode,
    accessTier,
    initialPrompt,
    tab,
    primaryTab,
    isSingleDiagnosticGroup,
    portfolioPrefill,
    setPortfolioPrefill,
    strategies,
    form,
    patch,
    showAdvanced,
    setShowAdvanced,
    result,
    filledDefaults,
    wfSplits,
    setWfSplits,
    wfState,
    batchSymbols,
    setBatchSymbols,
    batchState,
    fillingWatchlist,
    watchGroups,
    deployingShadow,
    jobsDrawerOpen,
    setJobsDrawerOpen,
    syncModalOpen,
    setSyncModalOpen,
    queuingJob,
    currentMarket,
    groupedStrategies,
    selectedStrategy,
    advancedSummary,
    handleTabChange,
    loadStrategies,
    commonExecPayload,
    runSingle,
    runWalkForward,
    runBatch,
    fillBatchFromWatchlist,
    handleFormSubmit,
    deployToShadow,
    handleQueueAsyncJob,
  } = sl;

  return (
    <div className={`min-w-0 space-y-3 overflow-x-clip ${DENSE_TABLE}`}>
      <PageHead
        stage="策略与执行 · 写策略与验证"
        title="策略中心"
        subtitle="用大白话写下交易想法，系统自动转为可执行规则并完成含真实费率与双倍成本回测，验证通过即可一键投入自动影子盘。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setJobsDrawerOpen(true)}
              icon={<ListTodo className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              运行任务
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setSyncModalOpen(true)}
              icon={<GitCompareArrows className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              云端同步
            </Button>
            <Button variant="primary" size="sm" href="/trading" icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}>
              前往自动影子盘 →
            </Button>
          </div>
        }
      />

      <Card className="p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
          <div className="text-micro font-semibold text-ink">策略四步验证路线（点任意步骤直达对应工作区）</div>
          <div className="flex flex-wrap items-center gap-1 text-nano text-muted">
            <span>状态流转：</span>
            <Badge tone="neutral">证据不足</Badge>
            <span>→</span>
            <Badge tone="negative">需要改进</Badge>
            <span>→</span>
            <Badge tone="caution">可进入模拟</Badge>
            <span>→</span>
            <Badge tone="accent">模拟观察中</Badge>
            <span>→</span>
            <Badge tone="positive">可发正式提醒</Badge>
            <span>/</span>
            <Badge tone="neutral">已暂停</Badge>
          </div>
        </div>

        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <button
            type="button"
            onClick={() => handleTabChange(tab === "copilot" ? "studio" : "copilot")}
            className={clsx(
              "pressable rounded-control border p-2.5 text-left transition-colors duration-fast",
              tab === "copilot" || tab === "single" || tab === "studio" || tab === "factors"
                ? "border-accent/55 bg-accentSoft/45"
                : "border-line bg-panelAlt/40 hover:border-accent/35",
            )}
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>① 选规则跑历史回测</span>
              <Badge tone="neutral">第 1 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              用大白话生成、选内置模板或组合选股因子，按真实手续费与次日开盘价检验历史表现。
            </p>
          </button>

          <button
            type="button"
            onClick={() => handleTabChange("portfolio")}
            className={clsx(
              "pressable rounded-control border p-2.5 text-left transition-colors duration-fast",
              tab === "portfolio" || tab === "walk_forward" || tab === "robustness"
                ? "border-accent/55 bg-accentSoft/45"
                : "border-line bg-panelAlt/40 hover:border-accent/35",
            )}
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>② 样本外与双倍成本抗压</span>
              <Badge tone="caution">第 2 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              通过未来区间防过拟合验证与双倍手续费压测，筛掉只靠运气好看的假高收益。
            </p>
          </button>

          <button
            type="button"
            onClick={() => router.push("/trading")}
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>③ 前向独立虚拟盘模拟</span>
              <Badge tone="accent">第 3 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              一键投入自动影子盘，每天按新收盘行情模拟下单、记录收益并在榜单优胜劣汰。
            </p>
          </button>

          <button
            type="button"
            onClick={() => router.push("/signals")}
            className="pressable rounded-control border border-line bg-panelAlt/40 p-2.5 text-left transition-colors duration-fast hover:border-accent/35"
          >
            <div className="flex items-center justify-between gap-1 text-label font-semibold text-ink">
              <span>④ 正式提醒与守护暂停</span>
              <Badge tone="positive">第 4 步</Badge>
            </div>
            <p className="mt-1 text-nano text-muted">
              精选买卖与止损机会直发邮箱提醒；回撤超线自动暂停开新仓，全程不碰真钱。
            </p>
          </button>
        </div>
      </Card>

      <div className="space-y-2">
        <SegmentedTabs
          ariaLabel="策略中心模式"
          size="md"
          variant="frosted"
          value={primaryTab === "governance" ? "studio" : primaryTab}
          onChange={(nextPrimary) => handleTabChange(nextPrimary)}
          items={[
            { id: "copilot", label: "AI 一句话写策略", icon: <Bot className="h-3.5 w-3.5" aria-hidden /> },
            { id: "portfolio", label: "多股组合回测与优化", icon: <Layers className="h-3.5 w-3.5" aria-hidden /> },
            { id: "single", label: "单股深度回测", icon: <LineChart className="h-3.5 w-3.5" aria-hidden /> },
            { id: "factors", label: "选股因子检验", icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden /> },
            { id: "studio", label: "策略模板与档案", icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> },
          ]}
        />

        {tab === "studio" || tab === "governance" ? (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano"
            aria-label="策略模板与历史档案切换"
          >
            <span className="font-medium text-muted">子视图：</span>
            <button
              type="button"
              onClick={() => handleTabChange("studio")}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                tab === "studio"
                  ? "border-accent bg-accent text-white"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              策略模板与规则库
            </button>
            <button
              type="button"
              onClick={() => handleTabChange("governance")}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                tab === "governance"
                  ? "border-accent bg-accent text-white"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              历史版本与检验档案
            </button>
          </div>
        ) : null}

        {isSingleDiagnosticGroup ? (
          <details
            open={tab !== "single"}
            className="rounded-control border border-line bg-panelAlt/45 px-3 py-1.5 text-nano"
          >
            <summary className="cursor-pointer select-none font-medium text-inkSoft hover:text-ink">
              展开进阶稳健性检验工具（未来行情滚动检验 / 参数稳健与随机压测 / 大盘均线避险 / 多股对比配仓）
            </summary>
            <div className="mt-2 flex flex-wrap items-center gap-1.5 pb-0.5" aria-label="单股与进阶稳健性诊断子工具">
              {(
                [
                  { id: "single" as LabTab, label: "单股深度回测" },
                  { id: "walk_forward" as LabTab, label: "未来行情滚动检验" },
                  { id: "robustness" as LabTab, label: "参数稳健与随机压测" },
                  { id: "cash_parking" as LabTab, label: "大盘均线避险轮动" },
                  { id: "batch" as LabTab, label: "多股对比与分散配仓" },
                ] as const
              ).map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  onClick={() => handleTabChange(sub.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-1 font-medium transition-colors duration-fast",
                    tab === sub.id
                      ? "border-accent bg-accent text-white"
                      : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                  )}
                >
                  {sub.label}
                </button>
              ))}
            </div>
          </details>
        ) : null}
      </div>

      {tab !== "copilot" && tab !== "studio" && tab !== "factors" && tab !== "portfolio" ? (
        <StrategyExecutionForm
          tab={tab}
          form={form}
          patch={patch}
          strategies={strategies}
          loadStrategies={loadStrategies}
          groupedStrategies={groupedStrategies}
          selectedStrategy={selectedStrategy}
          currentMarket={currentMarket}
          wfSplits={wfSplits}
          setWfSplits={setWfSplits}
          batchSymbols={batchSymbols}
          setBatchSymbols={setBatchSymbols}
          canAccessPrivate={canAccessPrivate}
          fillingWatchlist={fillingWatchlist}
          fillBatchFromWatchlist={fillBatchFromWatchlist}
          watchGroups={watchGroups}
          showAdvanced={showAdvanced}
          setShowAdvanced={setShowAdvanced}
          advancedSummary={advancedSummary}
          queuingJob={queuingJob}
          handleQueueAsyncJob={handleQueueAsyncJob}
          handleFormSubmit={handleFormSubmit}
          singleLoading={result.state === "loading"}
          wfLoading={wfState.state === "loading"}
          batchLoading={batchState.state === "loading"}
        />
      ) : null}

      <MotionPanel panelKey={tab} className="space-y-3">
        {tab === "copilot" ? (
          <AiStrategyCopilotPanel
            initialPrompt={initialPrompt}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

        {tab === "studio" ? (
          <UnifiedStrategyStudioPanel
            defaultSymbol={normalizeSymbolInput(form.symbol) || "NVDA"}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

        {tab === "factors" ? (
          <FactorResearchLabPanel
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        ) : null}

        {tab === "portfolio" ? (
          <PortfolioBacktestEvolutionPanel
            prefill={portfolioPrefill}
            onPrefillConsumed={() => setPortfolioPrefill(null)}
          />
        ) : null}

        {tab === "governance" ? (
          <StrategyResearchCenterPanel
            symbol={normalizeSymbolInput(form.symbol) || "AAPL"}
            strategyId={form.strategy_id}
            period={form.period}
            initialCapital={commonExecPayload(form).initial_capital}
            commission={commonExecPayload(form).commission}
            slippagePct={commonExecPayload(form).slippage_pct}
            stopLossPct={commonExecPayload(form).stop_loss_pct}
            takeProfitPct={commonExecPayload(form).take_profit_pct}
            cooldownBars={commonExecPayload(form).cooldown_bars}
          />
        ) : null}

        {tab === "single" || tab === "walk_forward" || tab === "batch" ? (
          <StrategyDiagnosticsTabs
            tab={tab}
            symbol={form.symbol}
            result={result}
            filledDefaults={filledDefaults}
            wfState={wfState}
            batchState={batchState}
            canAccessPrivate={canAccessPrivate}
            deployingShadow={deployingShadow}
            runSingle={() => runSingle()}
            runWalkForward={runWalkForward}
            runBatch={runBatch}
            deployToShadow={deployToShadow}
            onSwitchTab={handleTabChange}
          />
        ) : null}

        {tab === "cash_parking" ? (
          <CashParkingPanel
            symbol={form.symbol}
            strategyId={form.strategy_id}
            period={form.period}
            execPayload={commonExecPayload()}
          />
        ) : null}

        {tab === "robustness" ? (
          <StrategyRobustnessPanel
            symbol={form.symbol}
            strategyId={form.strategy_id}
            period={form.period}
            initialCapital={commonExecPayload().initial_capital}
            commission={commonExecPayload().commission}
            slippagePct={commonExecPayload().slippage_pct}
            stopLossPct={commonExecPayload().stop_loss_pct}
            takeProfitPct={commonExecPayload().take_profit_pct}
            cooldownBars={commonExecPayload().cooldown_bars}
            preloadedTrades={result.state === "ready" ? result.data.trades : undefined}
          />
        ) : null}
      </MotionPanel>

      <AsyncJobsDrawer
        open={jobsDrawerOpen}
        onClose={() => setJobsDrawerOpen(false)}
        canMutate={canMutateLocalResearch}
        scope={accessTier}
      />

      <SyncConflictModal
        open={syncModalOpen}
        onClose={() => setSyncModalOpen(false)}
        runtimeMode={runtimeMode}
      />
    </div>
  );
}

export default function StrategyPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <PageHead
            stage="策略执行 · 研究与验真"
            title="策略中心"
            subtitle="用大白话写策略、组合与单股深度回测、因子检验及 2× 交易成本压测，先验证再投入模拟交易（影子盘）。"
          />
          <LoadingBlock label="正在初始化策略中心…" rows={5} />
        </div>
      }
    >
      <StrategyLabInner />
    </Suspense>
  );
}