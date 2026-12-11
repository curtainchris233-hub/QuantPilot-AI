"use client";

import dynamic from "next/dynamic";
import { Suspense } from "react";
import clsx from "clsx";
import {
  Bot,
  FlaskConical,
  GitCompareArrows,
  LineChart,
  ListTodo,
  Rocket,
  ShieldCheck,
} from "lucide-react";
import { normalizeSymbolInput } from "@/lib/format";
import { AiStrategyCopilotPanel, type StrategyCreateMode } from "@/components/AiStrategyCopilotPanel";
import { ByokTriggerButton } from "@/components/ByokLocalVaultCard";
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
  shadowSessionStatusLabel,
  useStrategyLabState,
} from "@/features/strategy/useStrategyLabState";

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
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略历史版本与检验档案…" rows={5} /> },
);
const StrategyRobustnessPanel = dynamic(
  () => import("@/components/StrategyRobustnessPanel").then((m) => m.StrategyRobustnessPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载成本压力与稳健性检验…" rows={5} /> },
);
const UnifiedStrategyStudioPanel = dynamic(
  () => import("@/components/UnifiedStrategyStudioPanel").then((m) => m.UnifiedStrategyStudioPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略模板与规则库…" rows={5} /> },
);
const PortfolioBacktestEvolutionPanel = dynamic(
  () =>
    import("@/components/PortfolioBacktestEvolutionPanel").then(
      (m) => m.PortfolioBacktestEvolutionPanel,
    ),
  { ssr: false, loading: () => <LoadingBlock label="正在加载多股组合回测面板…" rows={5} /> },
);
const FactorResearchLabPanel = dynamic(
  () => import("@/components/FactorResearchLabPanel").then((m) => m.FactorResearchLabPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载因子研究实验室…" rows={5} /> },
);

/** 四个统一视图（04-策略与回测.png）：我的策略 | 创建策略 | 回测验证 | 高级研究。 */
const PRIMARY_TABS: { id: LabTab; label: string; icon: React.ReactNode }[] = [
  { id: "studio", label: "我的策略", icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden /> },
  { id: "copilot", label: "创建策略", icon: <Bot className="h-3.5 w-3.5" aria-hidden /> },
  { id: "single", label: "回测验证", icon: <LineChart className="h-3.5 w-3.5" aria-hidden /> },
  { id: "factors", label: "高级研究", icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden /> },
];

/** 创建策略 3 个三级子页签。 */
const CREATE_SUB_MODES: { id: StrategyCreateMode; label: string }[] = [
  { id: "nl", label: "自然语言生成" },
  { id: "dsl", label: "可视化条件规则 (DSL)" },
  { id: "sandbox", label: "Python 脚本沙箱" },
];

/** 回测验证 5 个三级验证模式：单股回测、多股组合回测、样本外检验、成本压力测试、多股对比。 */
const SINGLE_SUB_TOOLS: { id: LabTab; label: string }[] = [
  { id: "single", label: "单股回测" },
  { id: "portfolio", label: "多股组合回测" },
  { id: "walk_forward", label: "样本外检验" },
  { id: "robustness", label: "成本压力测试" },
  { id: "batch", label: "多股对比" },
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
    createMode,
    dslSeed,
    sandboxSeed,
    primaryTab,
    portfolioPrefill,
    setPortfolioPrefill,
    strategies,
    form,
    patch,
    showAdvanced,
    setShowAdvanced,
    result,
    singleRequest,
    singleRequestIsStale,
    filledDefaults,
    wfSplits,
    setWfSplits,
    wfState,
    batchSymbols,
    setBatchSymbols,
    batchState,
    robustnessTaskState,
    setRobustnessTaskState,
    fillingWatchlist,
    watchGroups,
    deployingShadow,
    shadowLaunch,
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
    handleCreateModeChange,
    openInCreator,
    launchSingleBacktest,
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
  const wfStep = stepStatusOf(wfState.state);
  const execPayload = commonExecPayload();
  const costAssumptionSummary = `手续费 ${execPayload.commission}/笔 · 滑点 ${(execPayload.slippage_pct * 100).toFixed(2)}%`;
  const resultHeaderSymbol =
    tab === "single" ? normalizeSymbolInput(singleRequest?.symbol || form.symbol) : form.symbol;
  const resultHeaderPeriod = tab === "single" ? singleRequest?.period || form.period : form.period;
  const resultCostAssumptionSummary =
    tab === "single" && singleRequest
      ? `手续费 ${singleRequest.commission ?? 1}/笔 · 滑点 ${((singleRequest.slippage_pct ?? 0) * 100).toFixed(2)}%`
      : costAssumptionSummary;
  const launchedShadow = shadowLaunch.state === "ready" ? shadowLaunch.data : null;
  const paperStepStatus: ValidationStepStatus =
    deployingShadow || shadowLaunch.state === "loading"
      ? "running"
      : shadowLaunch.state === "error"
        ? "failed"
        : launchedShadow?.status === "RUNNING"
          ? "active"
          : launchedShadow?.status === "PAUSED"
            ? "paused"
            : launchedShadow?.status === "KILLED_BY_MORTALITY"
              ? "failed"
              : launchedShadow
                ? "done"
                : "pending";
  const paperStepDetail =
    shadowLaunch.state === "error"
      ? shadowLaunch.error
      : launchedShadow
        ? `${shadowSessionStatusLabel(launchedShadow.status)} · ${launchedShadow.name}`
        : deployingShadow
          ? "正在创建并回查云端影子盘会话"
          : "回测通过后可投入自动影子盘（模拟，不碰真钱）";
  const paperStepHref =
    launchedShadow
      ? `/trading?tab=shadow&session=${launchedShadow.id}`
      : "/trading?tab=shadow";

  const singleSteps: ValidationStep[] = [
    {
      key: "rules",
      label: "创建规则",
      status: selectedStrategy ? "done" : "pending",
      detail: selectedStrategy ? selectedStrategy.name || selectedStrategy.id : "前往「创建策略」或下方选择模板",
      onSelect: () => handleTabChange("copilot"),
    },
    {
      key: "backtest",
      label: "历史回测",
      status: backtestStep,
      detail:
        result.state === "ready"
          ? `${singleRequest?.symbol || result.data.request.symbol} · ${result.data.trades?.length ?? 0} 笔成交（历史模拟，非实盘）`
          : result.state === "error"
            ? result.error
            : result.state === "loading"
              ? "执行中 · 可离开页面"
              : "点击切换至「单股回测」执行",
      onSelect: () => handleTabChange("single"),
    },
    {
      key: "oos",
      label: "样本外验证",
      status: wfStep,
      detail:
        wfState.state === "ready"
          ? "样本外检验已完成"
          : wfState.state === "error"
            ? wfState.error
            : wfState.state === "loading"
              ? "样本外检验执行中"
              : "点击切换至「样本外检验」自动执行",
      onSelect: () => handleTabChange("walk_forward"),
    },
    {
      key: "paper",
      label: "模拟交易",
      status: paperStepStatus,
      detail: paperStepDetail,
      onSelect: () => router.push(paperStepHref),
    },
  ];

  const activeDiagnosticTaskState: BacktestTaskState =
    tab === "walk_forward"
      ? wfTaskState
      : tab === "batch"
        ? batchTaskState
        : tab === "robustness"
          ? robustnessTaskState
          : backtestState;

  return (
    <div className={clsx("min-w-0 space-y-3 overflow-x-clip", DENSE_TABLE)}>
      {/* 标题行：标题 + 真实运行模式 + 口径声明 */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">策略与回测</h1>
          <Pill tone="neutral" title="运行模式来自后端会话，不是装饰文案">
            {runtimeLabel}
          </Pill>
          <Pill tone="caution">仅回测与模拟 · 不连接实盘</Pill>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {accessTier === "PUBLIC_READ_ONLY" ? <ByokTriggerButton /> : null}
          {canAccessPrivate || canMutateLocalResearch ? (
            <>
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
            </>
          ) : null}
          <Button variant="primary" size="sm" href="/trading" icon={<Rocket className="h-3.5 w-3.5" aria-hidden />}>
            模拟交易
          </Button>
        </div>
      </div>

      <section data-design-region="策略入口" aria-label="策略入口" className="glass-card min-w-0 px-3 pt-1">
        <div className="overflow-x-auto">
          <SegmentedTabs
            ariaLabel="策略中心功能入口"
            size="md"
            variant="underline"
            underlineSurface
            className="min-w-max border-b-0"
            value={primaryTab}
            onChange={(nextPrimary) => handleTabChange(nextPrimary)}
            items={PRIMARY_TABS.map((item) => ({ id: item.id, label: item.label, icon: item.icon }))}
          />
        </div>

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

        {tab === "copilot" ? (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-1 py-1.5 text-nano">
            <span className="font-medium text-muted">创建方式：</span>
            {CREATE_SUB_MODES.map((sub) => (
              <button
                key={sub.id}
                type="button"
                onClick={() => handleCreateModeChange(sub.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                  createMode === sub.id
                    ? "border-accent bg-accent text-onAccent"
                    : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                )}
              >
                {sub.label}
              </button>
            ))}
          </div>
        ) : null}

        {isBacktestView ? (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-1 py-1.5 text-nano">
            <span className="font-medium text-muted">回测模式：</span>
            {SINGLE_SUB_TOOLS.map((sub) => (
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

      {tab === "portfolio" ? null : isBacktestView ? (
        <>
          <StrategyValidationFlow steps={singleSteps} />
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
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-caution/30 bg-cautionSoft px-3.5 py-2.5">
                <h2 className="flex flex-wrap items-center gap-1.5 text-lead font-semibold text-ink">
                  回测结果
                  <TaskStatePill state={activeDiagnosticTaskState} />
                  <Pill tone="caution">历史模拟 · 非实盘业绩</Pill>
                </h2>
                <span className="text-nano text-muted">
                  标的：<span className="num text-inkSoft">{resultHeaderSymbol}</span> · 区间{" "}
                  <span className="num text-inkSoft">{resultHeaderPeriod}</span> ·{" "}
                  <span className="num text-inkSoft">{resultCostAssumptionSummary}</span>
                </span>
              </div>
              <MotionPanel panelKey={tab} className="space-y-3">
                {tab === "single" && singleRequestIsStale && singleRequest ? (
                  <Notice tone="warn" title="当前表单已修改，下方结果仍是上一次运行快照">
                    下图与绩效仍对应{" "}
                    <strong className="num text-ink">
                      {singleRequest.symbol} · {singleRequest.strategy_id} · {singleRequest.period}
                    </strong>
                    。请重新运行后再比较新标的、策略或风控参数，避免把旧结果误读成新配置的结果。
                  </Notice>
                ) : null}
                {tab === "single" || tab === "walk_forward" || tab === "batch" ? (
                  <StrategyDiagnosticsTabs
                    tab={tab}
                    symbol={resultHeaderSymbol}
                    period={resultHeaderPeriod}
                    costSummary={resultCostAssumptionSummary}
                    result={result}
                    singleRequest={singleRequest}
                    shadowSession={launchedShadow}
                    filledDefaults={filledDefaults}
                    wfState={wfState}
                    batchState={batchState}
                    canAccessPrivate={canAccessPrivate}
                    deployingShadow={deployingShadow}
                    runSingle={() => void runSingle()}
                    runWalkForward={() => void runWalkForward()}
                    runBatch={() => void runBatch()}
                    deployToShadow={deployToShadow}
                    onSwitchTab={handleTabChange}
                  />
                ) : null}
                {tab === "cash_parking" ? (
                  <CashParkingPanel
                    symbol={form.symbol}
                    strategyId={form.strategy_id}
                    period={form.period}
                    execPayload={execPayload}
                  />
                ) : null}
                {tab === "robustness" ? (
                  <StrategyRobustnessPanel
                    symbol={form.symbol}
                    strategyId={form.strategy_id}
                    period={form.period}
                    initialCapital={execPayload.initial_capital}
                    commission={execPayload.commission}
                    slippagePct={execPayload.slippage_pct}
                    stopLossPct={execPayload.stop_loss_pct}
                    takeProfitPct={execPayload.take_profit_pct}
                    cooldownBars={execPayload.cooldown_bars}
                    preloadedTrades={result.state === "ready" ? result.data.trades : undefined}
                    onTaskStateChange={setRobustnessTaskState}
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
          onSwitchTab={handleTabChange}
        />
      ) : null}

      {tab === "copilot" ? (
        <MotionPanel panelKey={`copilot-${createMode}`}>
          <AiStrategyCopilotPanel
            initialPrompt={initialPrompt}
            createMode={createMode}
            onCreateModeChange={handleCreateModeChange}
            hideModeTabs
            dslSeed={dslSeed}
            sandboxSeed={sandboxSeed}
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
            onSendToSingleBacktest={launchSingleBacktest}
            onEditInCreator={openInCreator}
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
            initialCapital={execPayload.initial_capital}
            commission={execPayload.commission}
            slippagePct={execPayload.slippage_pct}
            stopLossPct={execPayload.stop_loss_pct}
            takeProfitPct={execPayload.take_profit_pct}
            cooldownBars={execPayload.cooldown_bars}
          />
        </MotionPanel>
      ) : null}

      {isBacktestView ? (
        <p className="text-nano leading-relaxed text-muted">
          <Badge tone="neutral">口径说明</Badge>{" "}
          回测结果为历史行情模拟；模拟交易与影子盘为前向虚拟记录，均不代表实盘业绩，不触达真实资金。样本不足 10 笔时统计置信度有限，不展示胜率结论。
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
          <PageHead title="策略与回测" />
          <LoadingBlock label="正在初始化策略与回测工作台…" rows={5} />
        </div>
      }
    >
      <StrategyLabInner />
    </Suspense>
  );
}
