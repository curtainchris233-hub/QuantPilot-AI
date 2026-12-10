"use client";

import { useState, type ReactNode } from "react";
import clsx from "clsx";
import { ChevronDown, Minus, Play, Plus, RotateCcw, ShieldCheck, Sparkles, StopCircle } from "lucide-react";
import type { EngineLibraryItem, EngineSourceItem, EngineUniverseGroup, LocalJobRecord } from "@/lib/api";
import { Button, Pill } from "@/components/ui";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";

/**
 * 回测配置（左列 25%）
 *
 * 设计基准：04-strategy.png 左侧「回测配置 / 策略参数 / 运行回测」。
 * 全部控件都绑定到真实请求参数（/api/engine/backtest/portfolio 的 payload），没有展示型假控件。
 */
export type PortfolioBacktestConfigPanelProps = {
  templates: EngineLibraryItem[];
  sources: EngineSourceItem[];
  groups: EngineUniverseGroup[];
  strategyChoice: string;
  setStrategyChoice: (value: string) => void;
  inlineDraft: PortfolioDraftPrefill | null;
  universeRef: string;
  setUniverseRef: (value: string) => void;
  benchmarkSymbol: string;
  setBenchmarkSymbol: (value: string) => void;
  period: string;
  setPeriod: (value: string) => void;
  initialCapital: number;
  setInitialCapital: (value: number) => void;
  rebalance: string;
  setRebalance: (value: string) => void;
  topN: number;
  setTopN: (value: number) => void;
  weightScheme: string;
  setWeightScheme: (value: string) => void;
  stopLossPct: number;
  setStopLossPct: (value: number) => void;
  maxSymbols: number;
  setMaxSymbols: (value: number) => void;
  declaredRuleScope: { mode: "limited"; limit: number } | { mode: "full"; limit: null } | null;
  customSymbolsText: string;
  setCustomSymbolsText: (value: string) => void;
  realisticCosts: boolean;
  setRealisticCosts: (value: boolean) => void;
  searchMethod: "adaptive_refine" | "grid" | "random";
  setSearchMethod: (value: "adaptive_refine" | "grid" | "random") => void;
  maxTrials: number;
  setMaxTrials: (value: number) => void;
  runningBacktest: boolean;
  runningEvolution: boolean;
  activeJob: LocalJobRecord | null;
  canMutate: boolean;
  strategyNameZh: string | null;
  resolvedRange: { start: string; end: string } | null;
  onRunBacktest: () => void;
  onRunEvolution: () => void;
  onCancelJob: () => void;
  onReset: () => void;
};

const INPUT =
  "num w-full min-w-0 rounded-control border border-line bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30 disabled:opacity-60";

const SELECT = INPUT + " min-w-[136px] appearance-none pr-7";

const TRIGGER =
  "\n  bg-[url(\"data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%2364748B' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E\")] bg-[length:12px_12px] bg-[right_0.55rem_center] bg-no-repeat";

function FieldRow({
  label,
  hint,
  stacked = false,
  children,
}: {
  label: ReactNode;
  hint?: string;
  stacked?: boolean;
  children: ReactNode;
}) {
  if (stacked) {
    return (
      <div className="space-y-1 py-[5px]">
        <span className="flex min-w-0 items-center gap-1 text-micro text-inkSoft">
          <span className="truncate">{label}</span>
          {hint ? (
            <span
              title={hint}
              aria-label={hint}
              className="inline-flex h-[15px] w-[15px] shrink-0 cursor-help items-center justify-center rounded-full border border-lineStrong text-[10px] font-semibold text-muted"
            >
              i
            </span>
          ) : null}
        </span>
        <div className="min-w-0">{children}</div>
      </div>
    );
  }
  return (
    <div className="flex items-center justify-between gap-2 py-[5px]">
      <span className="flex min-w-0 items-center gap-1 text-micro text-inkSoft">
        <span className="truncate">{label}</span>
        {hint ? (
          <span
            title={hint}
            aria-label={hint}
            className="inline-flex h-[15px] w-[15px] shrink-0 cursor-help items-center justify-center rounded-full border border-lineStrong text-[10px] font-semibold text-muted"
          >
            i
          </span>
        ) : null}
      </span>
      <div className="flex w-[60%] min-w-[144px] shrink-0 items-center justify-end gap-1">{children}</div>
    </div>
  );
}

function NumberStepper({
  value,
  min,
  max,
  step = 1,
  suffix,
  onChange,
  label,
}: {
  value: number;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  onChange: (next: number) => void;
  label: string;
}) {
  const clamp = (next: number) => Math.max(min, Math.min(max, next));
  return (
    <div className="flex w-full min-w-0 items-center rounded-control border border-line bg-panelSolid">
      <button
        type="button"
        aria-label={`减少${label}`}
        onClick={() => onChange(clamp(value - step))}
        disabled={value <= min}
        className="pressable inline-flex h-[30px] w-7 shrink-0 items-center justify-center rounded-l-control text-muted hover:bg-panelAlt hover:text-ink disabled:opacity-40"
      >
        <Minus className="h-3.5 w-3.5" aria-hidden />
      </button>
      <input
        aria-label={label}
        type="number"
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(e) => onChange(clamp(Number(e.target.value) || min))}
        className="num h-[30px] w-full min-w-0 border-x border-line bg-transparent px-1 text-center text-label text-ink outline-none focus:bg-accent/5"
      />
      {suffix ? <span className="shrink-0 pr-1 text-nano text-muted">{suffix}</span> : null}
      <button
        type="button"
        aria-label={`增加${label}`}
        onClick={() => onChange(clamp(value + step))}
        disabled={value >= max}
        className="pressable inline-flex h-[30px] w-7 shrink-0 items-center justify-center rounded-r-control text-muted hover:bg-panelAlt hover:text-ink disabled:opacity-40"
      >
        <Plus className="h-3.5 w-3.5" aria-hidden />
      </button>
    </div>
  );
}

function SectionToggle({
  title,
  open,
  onToggle,
  summary,
}: {
  title: string;
  open: boolean;
  onToggle: () => void;
  summary?: string;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      className="pressable flex w-full items-center justify-between gap-2 border-t border-line py-2 text-left"
    >
      <span className="flex min-w-0 items-baseline gap-1.5">
        <span className="text-label font-semibold text-ink">{title}</span>
        {summary && !open ? <span className="truncate text-nano text-muted">（{summary}）</span> : null}
      </span>
      <ChevronDown
        className={clsx("h-4 w-4 shrink-0 text-muted transition-transform duration-fast", open && "rotate-180")}
        aria-hidden
      />
    </button>
  );
}

function currencyForUniverse(universeRef: string): string {
  if (universeRef.startsWith("pool:CN") || universeRef.startsWith("group:cn")) return "CNY";
  if (universeRef.startsWith("pool:HK")) return "HKD";
  if (universeRef.startsWith("pool:CRYPTO")) return "USDT";
  return "USD";
}

export function PortfolioBacktestConfigPanel(props: PortfolioBacktestConfigPanelProps) {
  const {
    templates,
    sources,
    groups,
    strategyChoice,
    setStrategyChoice,
    inlineDraft,
    universeRef,
    setUniverseRef,
    benchmarkSymbol,
    setBenchmarkSymbol,
    period,
    setPeriod,
    initialCapital,
    setInitialCapital,
    rebalance,
    setRebalance,
    topN,
    setTopN,
    weightScheme,
    setWeightScheme,
    stopLossPct,
    setStopLossPct,
    maxSymbols,
    setMaxSymbols,
    declaredRuleScope,
    customSymbolsText,
    setCustomSymbolsText,
    realisticCosts,
    setRealisticCosts,
    searchMethod,
    setSearchMethod,
    maxTrials,
    setMaxTrials,
    runningBacktest,
    runningEvolution,
    activeJob,
    canMutate,
    strategyNameZh,
    resolvedRange,
    onRunBacktest,
    onRunEvolution,
    onCancelJob,
    onReset,
  } = props;

  const [paramsOpen, setParamsOpen] = useState(true);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const currency = currencyForUniverse(universeRef);
  const busy = runningBacktest || runningEvolution;
  const jobRunning = activeJob?.status === "QUEUED" || activeJob?.status === "RUNNING";

  return (
    <section
      data-design-region="回测配置"
      aria-label="回测配置"
      className="glass-card flex min-w-0 flex-col xl:sticky xl:top-[68px] xl:h-full xl:max-h-[calc(100dvh-84px)]"
    >
      <div className="flex items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
        <h2 className="flex items-center gap-1.5 text-lead font-semibold text-ink">
          回测配置
          <Pill tone="neutral">参数真实生效</Pill>
        </h2>
        <button
          type="button"
          onClick={onReset}
          className="pressable inline-flex items-center gap-1 rounded-control px-1.5 py-1 text-micro text-muted hover:bg-panelAlt hover:text-ink"
        >
          <RotateCcw className="h-3.5 w-3.5" aria-hidden />
          重置
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3.5 pb-1 xl:overscroll-contain">
        <FieldRow label="策略模板" hint="来自策略库模板、我保存的自定义策略，或创建策略带入的草案" stacked>
          <select
            aria-label="策略模板"
            value={strategyChoice}
            title={strategyNameZh || strategyChoice}
            onChange={(e) => setStrategyChoice(e.target.value)}
            className={clsx(SELECT, TRIGGER)}
          >
            {inlineDraft ? <option value="inline:draft">当前带入：{inlineDraft.nameZh}</option> : null}
            <optgroup label="跨市场轮动模板">
              {templates
                .filter((t) => t.kind === "dsl_cross_section")
                .map((t) => (
                  <option key={t.id} value={`tpl:${t.id}`}>
                    {t.name_zh}
                  </option>
                ))}
            </optgroup>
            <optgroup label="经典择时模板">
              {templates
                .filter((t) => t.kind !== "dsl_cross_section")
                .map((t) => (
                  <option key={t.id} value={`tpl:${t.id}`}>
                    {t.name_zh}
                  </option>
                ))}
            </optgroup>
            {sources.length > 0 ? (
              <optgroup label="我保存的自定义策略">
                {sources.map((s) => (
                  <option key={s.id} value={`src:${s.id}`}>
                    {s.name_zh}
                  </option>
                ))}
              </optgroup>
            ) : null}
          </select>
        </FieldRow>

        <FieldRow label="股票池" hint={`自选主题分组（${groups.length} 组）或跨市场公共核心池`} stacked>
          <select
            aria-label="股票池"
            value={universeRef}
            onChange={(e) => setUniverseRef(e.target.value)}
            className={clsx(SELECT, TRIGGER)}
          >
            {groups.length > 0 ? (
              <optgroup label={`自选主题分组（${groups.length} 组）`}>
                {groups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.label_zh}（{g.count} 只）
                  </option>
                ))}
              </optgroup>
            ) : null}
            <optgroup label="跨市场公共核心池">
              <option value="pool:US">美股核心池</option>
              <option value="pool:US_BROAD">美股跨行业均衡池</option>
              <option value="pool:US_ETF">美股股债金 ETF 池</option>
              <option value="pool:CN">A 股核心池</option>
              <option value="pool:HK">港股核心池</option>
              <option value="pool:CRYPTO">加密现货核心池</option>
              <option value="watchlist:all">全部自选（自动转后台异步）</option>
            </optgroup>
          </select>
        </FieldRow>

        <FieldRow label="回测区间" hint="回测实际起止日期由真实行情决定，运行完成后显示">
          <select
            aria-label="回测区间"
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
            className={clsx(SELECT, TRIGGER)}
          >
            <option value="1y">近 1 年</option>
            <option value="2y">近 2 年（推荐）</option>
            <option value="3y">近 3 年</option>
            <option value="5y">近 5 年</option>
            <option value="10y">近 10 年</option>
          </select>
        </FieldRow>

        <FieldRow label="初始资金" hint="回测起始本金，所有收益与回撤按此基数计算">
          <div className="flex w-full items-center gap-1">
            <input
              aria-label="初始资金"
              type="number"
              min={10000}
              step={10000}
              value={initialCapital}
              onChange={(e) => setInitialCapital(Math.max(10000, Number(e.target.value) || 100000))}
              className={clsx(INPUT, "text-right")}
            />
            <span className="shrink-0 text-nano text-muted">{currency}</span>
          </div>
        </FieldRow>

        <FieldRow label="交易成本" hint="真实模式含 A 股 T+1/涨跌停/印花税、港股整手、美股滑点与冲击成本">
          <select
            aria-label="交易成本"
            value={realisticCosts ? "realistic" : "basic"}
            onChange={(e) => setRealisticCosts(e.target.value === "realistic")}
            className={clsx(SELECT, TRIGGER)}
          >
            <option value="realistic">真实四市场成本</option>
            <option value="basic">仅基础手续费</option>
          </select>
        </FieldRow>

        <SectionToggle
          title="策略参数"
          open={paramsOpen}
          onToggle={() => setParamsOpen((v) => !v)}
          summary={`持仓 ${topN} 只 · ${rebalance === "daily" ? "每日" : rebalance === "monthly" ? "每月" : "每周"}调仓`}
        />
        {paramsOpen ? (
          <div className="pb-1">
            <FieldRow label="持仓标的数" hint="每期最多持有的标的数量（Top-N）">
              <NumberStepper label="持仓标的数" value={topN} min={1} max={30} onChange={setTopN} />
            </FieldRow>
            <FieldRow label="调仓周期" hint="每周/每月/每日重新计算持仓并调仓">
              <select
                aria-label="调仓周期"
                value={rebalance}
                onChange={(e) => setRebalance(e.target.value)}
                className={clsx(SELECT, TRIGGER)}
              >
                <option value="weekly">每周</option>
                <option value="monthly">每月</option>
                <option value="daily">每日</option>
              </select>
            </FieldRow>
            <FieldRow label="仓位配权" hint="低波动加权 / 等权 / 按策略打分加权">
              <select
                aria-label="仓位配权"
                value={weightScheme}
                onChange={(e) => setWeightScheme(e.target.value)}
                className={clsx(SELECT, TRIGGER)}
              >
                <option value="inverse_vol">低波动加权</option>
                <option value="equal">等权平均</option>
                <option value="score_weighted">按打分加权</option>
              </select>
            </FieldRow>
            <FieldRow label="止损幅度" hint="单票回撤达到该幅度强制离场，0 表示关闭">
              <NumberStepper
                label="止损幅度"
                value={stopLossPct}
                min={0}
                max={40}
                suffix="%"
                onChange={setStopLossPct}
              />
            </FieldRow>
          </div>
        ) : null}

        <SectionToggle
          title="进阶设置"
          open={advancedOpen}
          onToggle={() => setAdvancedOpen((v) => !v)}
          summary={`${
            declaredRuleScope
              ? declaredRuleScope.mode === "full"
                ? "规则全量范围"
                : `规则范围 ${declaredRuleScope.limit} 只`
              : `上限 ${maxSymbols} 只`
          } · 进化 ${maxTrials} 组`}
        />
        {advancedOpen ? (
          <div className="pb-1">
            <FieldRow label="对照基准" hint="净值曲线对比用的基准指数代码">
              <input
                aria-label="对照基准"
                type="text"
                value={benchmarkSymbol}
                onChange={(e) => setBenchmarkSymbol(e.target.value)}
                placeholder="QQQ / SPY"
                className={INPUT}
              />
            </FieldRow>
            <FieldRow
              label="标的数上限"
              hint={
                declaredRuleScope
                  ? "该值由当前策略声明的扫描范围决定，回测、试算和提醒使用同一范围"
                  : "仅用于没有内嵌扫描范围的旧策略；超过 35 只自动转后台异步任务"
              }
            >
              {declaredRuleScope ? (
                <span className="flex h-[30px] w-full items-center justify-end rounded-control border border-line bg-panelAlt px-2.5 text-label text-ink">
                  {declaredRuleScope.mode === "full"
                    ? "全量（超限明确拒绝）"
                    : `规则内前 ${declaredRuleScope.limit} 只`}
                </span>
              ) : (
                <NumberStepper
                  label="标的数上限"
                  value={maxSymbols}
                  min={2}
                  max={200}
                  onChange={setMaxSymbols}
                />
              )}
            </FieldRow>
            <FieldRow label="自定义股票" hint="留空则使用上方股票池；多个代码用逗号分隔">
              <input
                aria-label="自定义股票"
                type="text"
                value={customSymbolsText}
                onChange={(e) => setCustomSymbolsText(e.target.value)}
                placeholder="NVDA, AAPL, MSFT"
                className={INPUT}
              />
            </FieldRow>
            <FieldRow label="进化搜索" hint="防过拟合参数进化使用的搜索算法">
              <select
                aria-label="进化搜索算法"
                value={searchMethod}
                onChange={(e) => setSearchMethod(e.target.value as "adaptive_refine" | "grid" | "random")}
                className={clsx(SELECT, TRIGGER)}
              >
                <option value="adaptive_refine">智能高原加密</option>
                <option value="grid">网格遍历</option>
                <option value="random">随机探索</option>
              </select>
            </FieldRow>
            <FieldRow label="尝试组数" hint="参数进化预算：组数越多越慢，也越不容易被单一参数骗过">
              <select
                aria-label="尝试组数"
                value={String(maxTrials)}
                onChange={(e) => setMaxTrials(Number(e.target.value) || 12)}
                className={clsx(SELECT, TRIGGER)}
              >
                <option value="8">8 组（快速）</option>
                <option value="12">12 组（标准）</option>
                <option value="20">20 组（深度）</option>
                <option value="32">32 组（全面）</option>
              </select>
            </FieldRow>
          </div>
        ) : null}

        <div className="mb-3 rounded-subcard border border-line bg-panelAlt/60 px-2.5 py-1.5 text-nano leading-[17px] text-muted">
          {resolvedRange ? (
            <>
              区间 <span className="num text-inkSoft">{resolvedRange.start}</span> ~{" "}
              <span className="num text-inkSoft">{resolvedRange.end}</span>
            </>
          ) : (
            <>区间以真实历史行情为准，运行后自动显示</>
          )}
          {strategyNameZh ? <span className="mt-0.5 block truncate text-inkSoft">策略：{strategyNameZh}</span> : null}
          {!canMutate ? <span className="block">公开模式可自由回测；固化策略版本与部署模拟盘需登录。</span> : null}
        </div>
      </div>

      <div className="space-y-1.5 border-t border-line bg-panelSolid/95 px-3.5 py-2.5 backdrop-blur xl:sticky xl:bottom-0">
        {jobRunning ? (
          <div className="flex items-center justify-between gap-2 rounded-control bg-accent/8 px-2 py-1 text-nano text-accentStrong">
            <span className="truncate">
              后台任务执行中 {activeJob?.progress_done ?? 0}/{Math.max(1, activeJob?.progress_total ?? 1)} ·
              可离开页面
            </span>
            <button
              type="button"
              onClick={onCancelJob}
              className="pressable inline-flex shrink-0 items-center gap-1 text-negative hover:underline"
            >
              <StopCircle className="h-3.5 w-3.5" aria-hidden />
              取消
            </button>
          </div>
        ) : null}
        <Button
          variant="primary"
          size="md"
          loading={runningBacktest}
          disabled={busy}
          icon={<Play className="h-4 w-4" aria-hidden />}
          onClick={onRunBacktest}
          className="w-full justify-center"
        >
          运行回测
        </Button>
        <Button
          variant="secondary"
          size="sm"
          loading={runningEvolution}
          disabled={busy}
          icon={<Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />}
          onClick={onRunEvolution}
          className="w-full justify-center"
        >
          防过拟合参数进化（三段盲测）
        </Button>
        <p className="truncate text-center text-[10px] leading-[14px] text-muted">
          <ShieldCheck className="mr-0.5 inline h-2.5 w-2.5 align-[-1px]" aria-hidden />
          历史模拟，不代表未来收益，也不等于实盘业绩
        </p>
      </div>
    </section>
  );
}
