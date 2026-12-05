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
import { Badge, Button, LoadingBlock, Notice, PageHead, Pill, SegmentedTabs } from "@/components/ui";
import {
  StrategyValidationFlow,
  type ValidationStep,
  type ValidationStepStatus,
} from "@/features/strategy/StrategyValidationFlow";
import { TaskStatePill, type BacktestTaskState } from "@/features/strategy/StrategyBacktestPanels";
import { DENSE_TABLE, type LabTab } from "@/features/strategy/strategyHelpers";
import {
  isCurrentBacktestTask,
  isCurrentWalkForwardTask,
  walkForwardUnlocksPaper,
} from "@/features/strategy/strategyHelpers";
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

/** 五个功能入口；文案与 04-strategy.png 顶部页签一致，能力与改造前一一对应。 */
const PRIMARY_TABS: { id: LabTab; label: string; icon: React.ReactNode }[] = [
  { id: "copilot", label: "AI写策略", icon: <Bot className="h-3.5 w-3.5" aria-hidden /> },
  { id: "portfolio", label: "多标组合回测", icon: <Layers className="h-3.5 w-3.5" aria-hidden /> },
  { id: "single", label: "单股回测", icon: <LineChart className="h-3.5 w-3.5" aria-hidden /> },
  { id: "factors", label: "因子实验室", icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden /> },
  { id: "studio", label: "策略工坊", icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> },
];

/** 单股回测与进阶稳健性检验（原有能力，仍从「单股回测」页签下方直达）。 */
const SINGLE_SUB_TOOLS: { id: LabTab; label: string }[] = [
  { id: "single", label: "单股深度回测" },
  { id: "walk_forward", label: "未来行情滚动检验" },
  { id: "robustness", label: "参数稳健与随机压测" },
  { id: "cash_parking", label: "大盘均线避险轮动" },
  { id: "batch", label: "多股对比与分散配仓" },
];

function taskStateOf(state: "idle" | "loading" | "ready" | "error"): BacktestTaskState {
  if (state === "loading") return "running";
  if (state === "error") return "failed";
  if (state === "ready") return "done";
  return "idle";
}

/** 验证流程的步骤状态：与回测四态一一对应（未运行 → pending）。 */
function stepStatusOf(state: "idle" | "loading" | "ready" | "error"): ValidationStepStatus {
  if (state === "loading") return "running";
  if (state === "error") return "failed";
  if (state === "ready") return "done";
  return "pending";
}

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
    shadowSessions,
    referenceError,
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

  const isBacktestView =
    tab === "portfolio" ||
    tab === "single" ||
    tab === "walk_forward" ||
    tab === "batch" ||
    tab === "robustness" ||
    tab === "cash_parking";

  const runtimeLabel = runtimeMode === "local_research" ? "本地研究模式" : "云端托管模式";
  const backtestState = taskStateOf(result.state);
  const wfTaskState = taskStateOf(wfState.state);
  const batchTaskState = taskStateOf(batchState.state);
  const backtestStep = stepStatusOf(result.state);
  const currentBacktestReady = isCurrentBacktestTask(form, result);
  const currentWfReady = isCurrentWalkForwardTask(form, result, wfState, wfSplits);
  const currentWfData =
    currentWfReady && wfState.state === "ready" ? wfState.data : null;
  const wfPassed = walkForwardUnlocksPaper(form, result, wfState, wfSplits);
  const wfStep: ValidationStepStatus =
    wfState.state === "loading"
      ? "running"
      : wfState.state === "error" || (currentWfReady && !wfPassed)
        ? "failed"
        : wfPassed
          ? "done"
          : "pending";
  const matchingShadowCount = currentBacktestReady
    ? shadowSessions.filter(
        (session) =>
          normalizeSymbolInput(session.symbol) === normalizeSymbolInput(form.symbol) &&
          session.strategy_id === form.strategy_id,
      ).length
    : 0;
  const paperStep: ValidationStepStatus = deployingShadow
    ? "running"
    : wfPassed && matchingShadowCount > 0
      ? "done"
      : "pending";

  const singleSteps: ValidationStep[] = [
    {
      key: "rules",
      label: "创建规则",
      status: selectedStrategy ? "done" : "pending",
      detail: selectedStrategy ? selectedStrategy.name || selectedStrategy.id : "先在下方选择内置策略",
    },
    {
      key: "backtest",
      label: "历史回测",
      status: backtestStep,
      detail:
        result.state === "ready"
          ? `${form.symbol} · ${result.data.trades?.length ?? 0} 笔成交（历史模拟，非实盘）`
          : result.state === "error"
            ? result.error
            : result.state === "loading"
              ? "执行中 · 可离开页面"
              : "配置参数后运行回测",
    },
    {
      key: "oos",
      label: "样本外验证",
      status: wfStep,
      detail:
        wfPassed
          ? "未来行情滚动检验已通过"
          : currentWfData
            ? `未通过：${currentWfData.verdict_label}，不能解锁模拟交易`
          : wfState.state === "error"
            ? wfState.error
            : wfState.state === "loading"
              ? "执行中"
              : currentBacktestReady
                ? "尚未运行，切到「未来行情滚动检验」页签执行"
                : "先完成同一标的、策略与区间的历史回测",
      onSelect: currentBacktestReady
        ? () => handleTabChange("walk_forward")
        : undefined,
    },
    {
      key: "paper",
      label: "模拟交易",
      status: paperStep,
      detail: deployingShadow
        ? "正在创建零资金影子盘"
        : wfPassed
          ? matchingShadowCount > 0
            ? `当前策略已有 ${matchingShadowCount} 个影子盘记录（仅虚拟资金）`
            : "样本外已通过，可前往模拟交易创建影子盘（仅虚拟资金）"
          : currentWfReady
            ? "样本外未通过，失败结果不能解锁模拟交易"
            : "先完成并通过样本外验证，失败任务不能解锁模拟交易",
      onSelect: wfPassed ? () => router.push("/trading?tab=shadow") : undefined,
    },
  ];

  return (
    <div className={clsx("min-w-0 space-y-3 overflow-x-clip", DENSE_TABLE)}>
      {/* 标题行：标题 + 真实运行模式 + 口径声明（与 00 工作台同一写法，原图同行为徽标） */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">策略中心</h1>
          <Pill tone="neutral" title="运行模式来自后端会话，不是装饰文案">
            {runtimeLabel}
          </Pill>
          <Pill tone="caution">仅回测与模拟 · 不连接实盘</Pill>
        </div>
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
            前往自动影子盘
          </Button>
        </div>
      </div>

      <section data-design-region="策略入口" aria-label="策略入口" className="glass-card min-w-0 px-3 pt-1">
        <SegmentedTabs
          ariaLabel="策略中心功能入口"
          size="md"
          variant="underline"
          underlineSurface
          className="border-b-0"
          value={primaryTab === "governance" ? "studio" : primaryTab}
          onChange={(nextPrimary) => handleTabChange(nextPrimary)}
          items={PRIMARY_TABS.map((item) => ({ id: item.id, label: item.label, icon: item.icon }))}
        />
        {tab === "studio" || tab === "governance" ? (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-1 py-1.5 text-nano">
            <span className="font-medium text-muted">子视图：</span>
            {[
              { id: "studio" as LabTab, label: "策略模板与规则库" },
              { id: "governance" as LabTab, label: "历史版本与检验档案" },
            ].map((sub) => (
              <button
                key={sub.id}
                type="button"
                onClick={() => handleTabChange(sub.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                  tab === sub.id
                    ? "border-accent bg-accent text-onAccent"
                    : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                )}
              >
                {sub.label}
              </button>
            ))}
          </div>
        ) : null}
      </section>

      {referenceError ? (
        <Notice tone="warn" title="部分策略参考数据未返回">
          <span className="text-micro">
            {referenceError}。页面已清空对应旧列表，不把过期数据当作当前结果。
          </span>
        </Notice>
      ) : null}

      {tab === "portfolio" ? null : isBacktestView ? (
        <>
          <StrategyValidationFlow steps={singleSteps} />
          {isSingleDiagnosticGroup ? (
            <div className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano">
              <span className="font-medium text-muted">进阶稳健性检验：</span>
              {SINGLE_SUB_TOOLS.map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  onClick={() => handleTabChange(sub.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-1 font-medium transition-colors duration-fast",
                    tab === sub.id
                      ? "border-accent bg-accent text-onAccent"
                      : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                  )}
                >
                  {sub.label}
                </button>
              ))}
            </div>
          ) : null}
          <div className="grid min-w-0 items-start gap-3 xl:grid-cols-[minmax(300px,29%)_minmax(0,1fr)]">
            <div data-design-region="回测配置" aria-label="回测配置" className="min-w-0">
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
                narrow
              />
            </div>
            <div data-design-region="回测结果" aria-label="回测结果" className="min-w-0 space-y-3">
              <div className="glass-card flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
                <h2 className="flex flex-wrap items-center gap-1.5 text-lead font-semibold text-ink">
                  回测结果
                  <TaskStatePill
                    state={tab === "walk_forward" ? wfTaskState : tab === "batch" ? batchTaskState : backtestState}
                  />
                  <Pill tone="caution">历史模拟 · 非实盘业绩</Pill>
                </h2>
                <span className="text-nano text-muted">
                  当前标的：<span className="num text-inkSoft">{form.symbol}</span> · 周期{" "}
                  <span className="num text-inkSoft">{form.period}</span>
                </span>
              </div>
              <MotionPanel panelKey={tab} className="space-y-3">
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
                    backtestPermitsSandbox={
                      currentBacktestReady &&
                      result.state === "ready" &&
                      result.data.research_verdict?.can_send_to_shadow_sandbox === true
                    }
                    walkForwardPermitsSandbox={wfPassed}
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
            </div>
          </div>
        </>
      ) : null}

      {tab === "portfolio" ? (
        <PortfolioBacktestEvolutionPanel
          prefill={portfolioPrefill}
          onPrefillConsumed={() => setPortfolioPrefill(null)}
        />
      ) : null}

      {tab === "copilot" ? (
        <MotionPanel panelKey="copilot">
          <AiStrategyCopilotPanel
            initialPrompt={initialPrompt}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        </MotionPanel>
      ) : null}

      {tab === "studio" ? (
        <MotionPanel panelKey="studio">
          <UnifiedStrategyStudioPanel
            defaultSymbol={normalizeSymbolInput(form.symbol) || "NVDA"}
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        </MotionPanel>
      ) : null}

      {tab === "factors" ? (
        <MotionPanel panelKey="factors">
          <FactorResearchLabPanel
            onSendToPortfolio={(draft) => {
              setPortfolioPrefill(draft);
              handleTabChange("portfolio");
            }}
          />
        </MotionPanel>
      ) : null}

      {tab === "governance" ? (
        <MotionPanel panelKey="governance">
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
        </MotionPanel>
      ) : null}

      {isBacktestView ? (
        <p className="text-nano leading-relaxed text-muted">
          <Badge tone="neutral">口径说明</Badge>{" "}
          本页「回测」= 历史行情模拟；「模拟交易 / 自动影子盘」= 前向虚拟盘成交记录；两者都不代表实盘业绩，也不会触达真实资金。
          结论三档：<span className="text-positive">可跟</span> / <span className="text-caution">观察</span> /{" "}
          <span className="text-negative">别碰</span>，样本少于 10 笔不显示胜率。
        </p>
      ) : null}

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
          <PageHead title="策略中心" />
          <LoadingBlock label="正在初始化策略中心…" rows={5} />
        </div>
      }
    >
      <StrategyLabInner />
    </Suspense>
  );
}
