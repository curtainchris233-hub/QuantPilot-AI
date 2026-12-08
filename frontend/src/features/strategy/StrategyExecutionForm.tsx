"use client";

import type { ReactNode } from "react";
import clsx from "clsx";
import {
  FlaskConical,
  Layers,
  ListTodo,
  Play,
  Scale,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import type { Strategy, WatchlistGroup } from "@/lib/api";
import { inferCurrencyFromSymbol } from "@/lib/format";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import { Button, Card, CardHeader, ErrorBlock } from "@/components/ui";
import {
  INPUT_CLS,
  PERIODS,
  SELECT_CLS,
  isStrategyApplicableToMarket,
  type LabTab,
  type LoadState,
  type StrategyForm,
} from "./strategyHelpers";

interface StrategyExecutionFormProps {
  tab: LabTab;
  form: StrategyForm;
  patch: (next: Partial<StrategyForm>) => void;
  strategies: LoadState<Strategy[]>;
  loadStrategies: () => void;
  groupedStrategies: [string, Strategy[]][];
  selectedStrategy?: Strategy;
  currentMarket: "US" | "CN" | "HK" | "CRYPTO";
  wfSplits: string;
  setWfSplits: (v: string) => void;
  batchSymbols: string;
  setBatchSymbols: (v: string) => void;
  canAccessPrivate: boolean;
  fillingWatchlist: boolean;
  fillBatchFromWatchlist: () => void;
  watchGroups: WatchlistGroup[];
  showAdvanced: boolean;
  setShowAdvanced: (fn: (v: boolean) => boolean) => void;
  advancedSummary: string;
  queuingJob: boolean;
  handleQueueAsyncJob: () => void;
  handleFormSubmit: (e: React.FormEvent) => void;
  singleLoading: boolean;
  wfLoading: boolean;
  batchLoading: boolean;
  /** 窄列（25% 参数配置列）模式：内部网格改为单列，避免在 ~300px 里挤成 4 列。 */
  narrow?: boolean;
}

export function StrategyExecutionForm({
  tab,
  form,
  patch,
  strategies,
  loadStrategies,
  groupedStrategies,
  selectedStrategy,
  currentMarket,
  wfSplits,
  setWfSplits,
  batchSymbols,
  setBatchSymbols,
  canAccessPrivate,
  fillingWatchlist,
  fillBatchFromWatchlist,
  watchGroups,
  showAdvanced,
  setShowAdvanced,
  advancedSummary,
  queuingJob,
  handleQueueAsyncJob,
  handleFormSubmit,
  singleLoading,
  wfLoading,
  batchLoading,
  narrow = false,
}: StrategyExecutionFormProps) {
  const { toast } = useToast();

  return (
    <Card>
      <form onSubmit={handleFormSubmit}>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
              {narrow ? "策略与执行参数" : "策略与执行参数（自动按标的所属市场校验策略适用性）"}
            </span>
          }
          description={
            <span className="text-micro text-muted">
              {narrow
                ? "按 Enter 直接运行；美/港/A 股 252 日年化，加密 365 日年化。"
                : "按 Enter 即可直接运行；美/港/A 股按 252 日、加密货币（如 BTC-USDT）按 365 日年化。"}
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              {canAccessPrivate ? (
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  loading={queuingJob}
                  onClick={handleQueueAsyncJob}
                  icon={<ListTodo className="h-3.5 w-3.5" aria-hidden />}
                >
                  加入异步队列
                </Button>
              ) : null}
              {tab === "single" ? (
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  loading={singleLoading}
                  icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                >
                  运行单股深度回测
                </Button>
              ) : tab === "walk_forward" ? (
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  loading={wfLoading}
                  icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
                >
                  运行样本外检验
                </Button>
              ) : tab === "batch" ? (
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  loading={batchLoading}
                  icon={<Scale className="h-3.5 w-3.5" aria-hidden />}
                >
                  扫描并计算风险平价
                </Button>
              ) : null}
            </div>
          }
        />

        {strategies.state === "error" ? (
          <ErrorBlock
            title="策略列表加载失败"
            message={`${strategies.error}${strategies.code ? `（${strategies.code}）` : ""}`}
            onRetry={loadStrategies}
          />
        ) : null}

        <div
          className={clsx(
            "grid gap-2.5 border-t border-line px-3 py-2.5",
            narrow ? "grid-cols-1" : "sm:grid-cols-2 lg:grid-cols-4",
          )}
        >
          {tab === "batch" ? (
            <div className={narrow ? undefined : "sm:col-span-2"}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-label font-medium text-inkSoft">批量标的池（逗号分隔）</span>
                <div className="flex items-center gap-1.5">
                  {canAccessPrivate ? (
                    <button
                      type="button"
                      onClick={fillBatchFromWatchlist}
                      disabled={fillingWatchlist}
                      className="pressable inline-flex items-center gap-1 text-nano font-medium text-accent hover:underline disabled:opacity-50"
                    >
                      <Sparkles className="h-3 w-3" aria-hidden />
                      一键填入自选池
                    </button>
                  ) : null}
                  {batchSymbols ? (
                    <button
                      type="button"
                      onClick={() => setBatchSymbols("")}
                      className="pressable text-nano text-muted hover:text-ink"
                    >
                      清空
                    </button>
                  ) : null}
                </div>
              </div>
              <div className="relative mt-0.5">
                <input
                  className={`${INPUT_CLS} pr-7`}
                  value={batchSymbols}
                  onChange={(e) => setBatchSymbols(e.target.value)}
                  placeholder="如 NVDA, 腾讯, 600519, BTC-USDT"
                />
                {batchSymbols ? (
                  <button
                    type="button"
                    onClick={() => setBatchSymbols("")}
                    aria-label="清空标的池"
                    className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
                  >
                    <X className="h-3.5 w-3.5" aria-hidden />
                  </button>
                ) : null}
              </div>
              {watchGroups.length > 0 ? (
                <div className="mt-1.5 flex max-h-[82px] flex-wrap items-center gap-1 overflow-y-auto pr-0.5">
                  <span className="text-nano text-muted">分组快填：</span>
                  {watchGroups.map((g) => (
                    <button
                      key={g.id}
                      type="button"
                      onClick={() => {
                        if (!g.symbols.length) return;
                        const picked = g.symbols.slice(0, 10);
                        setBatchSymbols(picked.join(", "));
                        toast({
                          tone: "info",
                          title:
                            g.symbols.length > 10
                              ? `已导入「${g.name}」前 10 只代表标的（共 ${g.symbols.length} 只，批量上限 10 只）`
                              : `已导入「${g.name}」分组（${picked.length} 只标的）`,
                          durationMs: 2400,
                        });
                      }}
                      className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
                    >
                      {g.name} ({g.count})
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          ) : (
            <Field label="标的代码" hint={`当前识别：${currentMarket}`}>
              <input
                className={INPUT_CLS}
                value={form.symbol}
                onChange={(e) => patch({ symbol: e.target.value })}
                placeholder="AAPL / 腾讯 / 600519 / BTC-USDT"
              />
            </Field>
          )}

          <Field label="策略引擎" hint="按市场自动禁用错配策略">
            <select
              className={SELECT_CLS}
              value={form.strategy_id}
              title={selectedStrategy?.name || form.strategy_id}
              onChange={(e) => patch({ strategy_id: e.target.value })}
              disabled={strategies.state !== "ready"}
            >
              {groupedStrategies.map(([groupLabel, list]) => (
                <optgroup key={groupLabel} label={groupLabel}>
                  {list.map((s) => {
                    const ok = tab === "batch" || isStrategyApplicableToMarket(s, currentMarket);
                    const marketHint =
                      !ok && s.applicable_markets?.length
                        ? `（仅适用 ${s.applicable_markets.join("/")}）`
                        : "";
                    return (
                      <option key={s.id} value={s.id} disabled={!ok}>
                        {s.name}
                        {marketHint}
                      </option>
                    );
                  })}
                </optgroup>
              ))}
            </select>
          </Field>

          <Field label="回测区间">
            <select
              className={SELECT_CLS}
              value={form.period}
              onChange={(e) => patch({ period: e.target.value })}
            >
              {PERIODS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </Field>

          {tab === "walk_forward" ? (
            <Field label="样本外折数（Folds）" hint="2 ~ 4 折">
              <select
                className={SELECT_CLS}
                value={wfSplits}
                onChange={(e) => setWfSplits(e.target.value)}
              >
                <option value="2">2 折滚动检验</option>
                <option value="3">3 折滚动检验（推荐）</option>
                <option value="4">4 折滚动检验</option>
              </select>
            </Field>
          ) : tab === "single" ? (
            <Field label="初始资金" hint={inferCurrencyFromSymbol(form.symbol)}>
              <input
                className={INPUT_CLS}
                inputMode="decimal"
                value={form.initial_capital}
                onChange={(e) => patch({ initial_capital: e.target.value })}
              />
            </Field>
          ) : null}
        </div>

        {/* Collapsible Advanced Execution & Risk Rules */}
        <div className="border-t border-line/70 px-3 py-2">
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            aria-expanded={showAdvanced}
            className="pressable flex w-full flex-wrap items-center justify-between gap-2 text-left text-micro text-inkSoft hover:text-ink"
          >
            <span className="inline-flex items-center gap-1.5 font-medium">
              <SlidersHorizontal className="h-3.5 w-3.5 text-accent" aria-hidden />
              高级风控与交易成本
              <span className="font-normal text-muted">（{advancedSummary}）</span>
            </span>
            <span className="inline-flex items-center gap-1 text-nano text-accent">
              {showAdvanced ? "收起参数" : "展开微调"}
              <ChevronToggle open={showAdvanced} />
            </span>
          </button>

          <Collapsible open={showAdvanced}>
            <div
              className={clsx(
                "mt-2.5 grid gap-2.5 border-t border-line/60 pt-2.5",
                narrow ? "grid-cols-1" : "sm:grid-cols-2 lg:grid-cols-4",
              )}
            >
              <Field label="手续费 / 滑点%" hint="每笔 / %">
                <div className={narrow ? "grid grid-cols-1 gap-1" : "grid grid-cols-2 gap-1"}>
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.commission}
                    onChange={(e) => patch({ commission: e.target.value })}
                    title="每笔手续费"
                  />
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.slippage_pct}
                    onChange={(e) => patch({ slippage_pct: e.target.value })}
                    title="滑点百分比 %"
                  />
                </div>
              </Field>
              <Field
                label="硬止损 / T2 止盈%"
                hint="留空=回测不设硬止损；部署影子盘时按服务端默认 6% / 15% 生效"
              >
                <div className={narrow ? "grid grid-cols-1 gap-1" : "grid grid-cols-2 gap-1"}>
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.stop_loss_pct}
                    onChange={(e) => patch({ stop_loss_pct: e.target.value })}
                    placeholder="止损%"
                  />
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.take_profit_pct}
                    onChange={(e) => patch({ take_profit_pct: e.target.value })}
                    placeholder="止盈%"
                  />
                </div>
              </Field>
              <Field label="追踪止损% / T1分批%" hint="先平50%保本">
                <div className={narrow ? "grid grid-cols-1 gap-1" : "grid grid-cols-2 gap-1"}>
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.trailing_stop_pct}
                    onChange={(e) => patch({ trailing_stop_pct: e.target.value })}
                    placeholder="追踪%"
                  />
                  <input
                    className={INPUT_CLS}
                    inputMode="decimal"
                    value={form.partial_tp_pct}
                    onChange={(e) => patch({ partial_tp_pct: e.target.value })}
                    placeholder="T1%"
                  />
                </div>
              </Field>
              <Field label="卖出冷静期（根）" hint="防损后接飞刀">
                <div className="grid grid-cols-[minmax(52px,1fr)_auto] items-center gap-1.5">
                  <input
                    className={INPUT_CLS}
                    type="number"
                    min="0"
                    max="30"
                    value={form.cooldown_bars}
                    onChange={(e) => patch({ cooldown_bars: e.target.value })}
                  />
                  <label className="inline-flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-control border border-line bg-panelSolid px-2 py-1.5 text-nano font-medium text-inkSoft hover:border-accent/40">
                    <input
                      type="checkbox"
                      checked={form.closed_bars_only}
                      onChange={(e) => patch({ closed_bars_only: e.target.checked })}
                      className="accent-accent"
                    />
                    闭合K线
                  </label>
                </div>
              </Field>
            </div>
          </Collapsible>
        </div>

        {selectedStrategy ? (
          <div className="border-t border-line px-3 py-1.5 text-micro text-muted">
            {selectedStrategy.description}
            {selectedStrategy.applicable_markets?.length ? (
              <span className="ml-2 text-inkSoft">
                · 适用市场：{selectedStrategy.applicable_markets.join(" / ")}
              </span>
            ) : null}
          </div>
        ) : null}
      </form>
    </Card>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="flex flex-wrap items-baseline justify-between gap-1">
        <span className="text-label font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-micro text-muted">{hint}</span> : null}
      </span>
      <div className="mt-0.5 min-w-0">{children}</div>
    </label>
  );
}
