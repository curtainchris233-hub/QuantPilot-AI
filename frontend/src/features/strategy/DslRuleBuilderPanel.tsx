"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CopyPlus, Layers, Play, Plus } from "lucide-react";
import {
  ApiError,
  createEngineSource,
  evaluateEngineDsl,
  fetchEngineUniverses,
  type EngineDslEvaluateResponse,
  type EngineUniverseGroup,
} from "@/lib/api";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import { InfoTip, useToast } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtNumber,
} from "@/components/ui";
import { useViewer } from "@/lib/viewer";

export type DslRuleSeed = {
  nameZh?: string;
  universe?: string;
  filter?: string;
  orderBy?: string;
  topN?: number;
  weightScheme?: "equal" | "inverse_vol" | "score_weighted";
};

const FILTER_CHIPS = [
  { label: "站稳 50 日均线", expr: "close > sma_50" },
  { label: "RSI 未过热", expr: "rsi_14 < 72" },
  { label: "量比活跃", expr: "volume_ratio_5_20 >= 0.75" },
  { label: "趋势强度 ADX", expr: "adx_14 >= 18" },
  { label: "资金净流入", expr: "cmf_20 > 0" },
  { label: "距高点回撤可控", expr: "drawdown_60d > -0.22" },
];

const RANK_PRESETS = [
  {
    label: "动量 + 资金流 + 低波",
    expr: "0.55 * rank(ret_20d) + 0.25 * rank(cmf_20) - 0.20 * rank(volatility_20d)",
  },
  {
    label: "中期趋势质量均衡",
    expr: "0.45 * rank(ret_60d) + 0.30 * rank(adx_14) - 0.25 * rank(volatility_20d)",
  },
  {
    label: "低波动稳健防守",
    expr: "0.50 * rank(cmf_20) - 0.50 * rank(volatility_20d)",
  },
];

const DSL_HELP_TEXT =
  "采用安全语法解析（非 eval）。支持 rank(x)、zscore(x)、quantile(x, n) 与量价/财务字段：close、sma_20/50/200、ret_5d/20d/60d、volatility_20d、rsi_14、adx_14、cmf_20、volume_ratio_5_20、drawdown_60d、pe_ratio、roe_ttm。缺失字段的标的自动剔除。";

export function DslRuleBuilderPanel({
  initialSeed,
  onSendToPortfolio,
  onSaved,
}: {
  initialSeed?: DslRuleSeed | null;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
  onSaved?: () => void;
}) {
  const { toast } = useToast();
  const { canMutate } = useViewer();

  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);
  const [ruleName, setRuleName] = useState(initialSeed?.nameZh || "多因子截面轮动规则");
  const [dslUniverse, setDslUniverse] = useState(initialSeed?.universe || "pool:US");
  const [dslFilter, setDslFilter] = useState(
    initialSeed?.filter || "close > sma_50 and rsi_14 < 72 and volume_ratio_5_20 >= 0.75",
  );
  const [dslOrderBy, setDslOrderBy] = useState(
    initialSeed?.orderBy || "0.55 * rank(ret_20d) + 0.25 * rank(cmf_20) - 0.20 * rank(volatility_20d)",
  );
  const [dslTopN, setDslTopN] = useState(initialSeed?.topN ?? 6);
  const [dslRebalance, setDslRebalance] = useState<"weekly" | "monthly" | "daily">("weekly");
  const [dslWeight, setDslWeight] = useState<"equal" | "inverse_vol" | "score_weighted">(
    initialSeed?.weightScheme || "inverse_vol",
  );
  const [dslLoading, setDslLoading] = useState(false);
  const [savingSource, setSavingSource] = useState(false);
  const [dslResult, setDslResult] = useState<EngineDslEvaluateResponse | null>(null);
  const [dslError, setDslError] = useState<string | null>(null);

  useEffect(() => {
    fetchEngineUniverses()
      .then((u) => {
        const list = u.watchlist_groups || [];
        setGroups(list);
        if (!initialSeed?.universe && list.length > 0) {
          const semi = list.find((g) => g.label_zh.includes("半导体")) || list[0];
          setDslUniverse(semi.id);
        }
      })
      .catch(() => {});
  }, [initialSeed?.universe]);

  useEffect(() => {
    if (!initialSeed) return;
    if (initialSeed.nameZh) setRuleName(initialSeed.nameZh);
    if (initialSeed.universe) setDslUniverse(initialSeed.universe);
    if (initialSeed.filter !== undefined) setDslFilter(initialSeed.filter);
    if (initialSeed.orderBy !== undefined) setDslOrderBy(initialSeed.orderBy);
    if (initialSeed.topN !== undefined) setDslTopN(initialSeed.topN);
    if (initialSeed.weightScheme) setDslWeight(initialSeed.weightScheme);
    setDslResult(null);
    setDslError(null);
  }, [initialSeed]);

  const appendFilterClause = (clause: string) => {
    setDslFilter((prev) => {
      const trimmed = prev.trim();
      if (!trimmed) return clause;
      if (trimmed.includes(clause)) return trimmed;
      return `${trimmed} and ${clause}`;
    });
  };

  const handleRunDsl = async () => {
    setDslLoading(true);
    setDslError(null);
    try {
      const res = await evaluateEngineDsl({
        name_zh: ruleName.trim() || "截面条件规则",
        universe: dslUniverse,
        filter: dslFilter,
        order_by: dslOrderBy,
        top_n: dslTopN,
        rebalance: dslRebalance,
        weight_scheme: dslWeight,
        max_symbols: 40,
      });
      setDslResult(res);
    } catch (e) {
      setDslError((e as ApiError).message || "条件规则试算失败，请检查表达式语法或标的池");
    } finally {
      setDslLoading(false);
    }
  };

  const handleSaveRule = async () => {
    if (!canMutate) {
      toast({ tone: "info", title: "保存自定义策略需管理员登录或使用本地研究模式" });
      return;
    }
    setSavingSource(true);
    try {
      const label = ruleName.trim() || `条件规则 · ${dslUniverse}`;
      await createEngineSource({
        kind: "dsl_cross_section",
        name_zh: label,
        dsl_spec: {
          name_zh: label,
          universe: dslUniverse,
          filter: dslFilter,
          order_by: dslOrderBy,
          top_n: dslTopN,
          rebalance: dslRebalance,
          weight_scheme: dslWeight,
        },
      });
      toast({ tone: "success", title: "已保存至「我的策略」规则库" });
      onSaved?.();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "保存规则失败" });
    } finally {
      setSavingSource(false);
    }
  };

  const handleSendToBacktest = () => {
    if (!onSendToPortfolio) return;
    const label = ruleName.trim() || `条件规则 · ${dslUniverse}`;
    onSendToPortfolio({
      sourceMode: "inline",
      kind: "dsl_cross_section",
      nameZh: label,
      universeRef: dslUniverse,
      sourceCode: JSON.stringify(
        {
          name_zh: label,
          universe: dslUniverse,
          filter: dslFilter,
          order_by: dslOrderBy,
          top_n: dslTopN,
          rebalance: dslRebalance,
          weight_scheme: dslWeight,
        },
        null,
        2,
      ),
      params: { top_n: dslTopN, rebalance: dslRebalance, weight_scheme: dslWeight },
      autoAction: "backtest",
    });
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5">
            <Layers className="h-4 w-4 text-accent" aria-hidden />
            <span>可视化条件规则 (DSL)</span>
            <InfoTip text={DSL_HELP_TEXT} />
          </span>
        }
        description="通过结构化过滤条件与综合打分公式构建截面选股与轮动规则，可直接试算最新入选组合或带入回测验证。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              loading={dslLoading}
              onClick={() => void handleRunDsl()}
              icon={<Play className="h-3.5 w-3.5" aria-hidden />}
            >
              试算最新截面选股
            </Button>
            <Button
              size="sm"
              variant="secondary"
              loading={savingSource}
              onClick={() => void handleSaveRule()}
              icon={<CopyPlus className="h-3.5 w-3.5" aria-hidden />}
            >
              保存至我的策略
            </Button>
            {onSendToPortfolio ? (
              <Button
                size="sm"
                variant="primary"
                onClick={handleSendToBacktest}
                icon={<Layers className="h-3.5 w-3.5" aria-hidden />}
              >
                带入回测验证
              </Button>
            ) : null}
          </div>
        }
      />

      <div className="space-y-3.5 border-t border-line px-4 py-3.5 text-micro">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="block min-w-0 lg:col-span-2">
            <span className="mb-1 block font-medium text-muted">规则名称</span>
            <input
              value={ruleName}
              onChange={(e) => setRuleName(e.target.value)}
              placeholder="输入规则名称"
              className="w-full min-w-[140px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            />
          </label>

          <label className="block min-w-0 lg:col-span-2">
            <span className="mb-1 block font-medium text-muted">目标股票池 / 主题分组</span>
            <select
              value={dslUniverse}
              onChange={(e) => setDslUniverse(e.target.value)}
              className="w-full min-w-[160px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            >
              {groups.length > 0 ? (
                <optgroup label={`主题分组（${groups.length} 组）`}>
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.label_zh} ({g.count} 只)
                    </option>
                  ))}
                </optgroup>
              ) : null}
              <optgroup label="公共核心池">
                <option value="pool:US">美股核心池</option>
                <option value="pool:US_BROAD">美股跨行业均衡池</option>
                <option value="pool:CN">A 股核心池</option>
                <option value="pool:HK">港股核心池</option>
                <option value="pool:CRYPTO">加密现货池</option>
                <option value="watchlist:all">全部自选池（前 40 只）</option>
              </optgroup>
            </select>
          </label>

          <label className="block min-w-0">
            <span className="mb-1 block font-medium text-muted">入选家数 (Top N)</span>
            <input
              type="number"
              min={1}
              max={30}
              value={dslTopN}
              onChange={(e) => setDslTopN(Math.max(1, Math.min(30, parseInt(e.target.value || "6", 10))))}
              className="num w-full min-w-[90px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            />
          </label>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="block min-w-0">
            <span className="mb-1 block font-medium text-muted">调仓周期</span>
            <select
              value={dslRebalance}
              onChange={(e) => setDslRebalance(e.target.value as "weekly" | "monthly" | "daily")}
              className="w-full min-w-[140px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            >
              <option value="weekly">每周调仓</option>
              <option value="monthly">每月调仓</option>
              <option value="daily">每日调仓</option>
            </select>
          </label>

          <label className="block min-w-0">
            <span className="mb-1 block font-medium text-muted">仓位权重方案</span>
            <select
              value={dslWeight}
              onChange={(e) => setDslWeight(e.target.value as "equal" | "inverse_vol" | "score_weighted")}
              className="w-full min-w-[160px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none focus:border-accent"
            >
              <option value="inverse_vol">低波动加权（波动越小权重越高）</option>
              <option value="equal">等权分配</option>
              <option value="score_weighted">按综合得分加权</option>
            </select>
          </label>
        </div>

        {/* Visual Condition Chips */}
        <div className="space-y-2.5">
          <div>
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-muted">入池硬门槛（filter，点击快捷条件可追加）</span>
              <div className="flex flex-wrap gap-1">
                {FILTER_CHIPS.map((chip) => (
                  <button
                    key={chip.expr}
                    type="button"
                    onClick={() => appendFilterClause(chip.expr)}
                    className="pressable inline-flex items-center gap-0.5 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano text-inkSoft hover:border-accent/45 hover:text-accentStrong"
                  >
                    <Plus className="h-2.5 w-2.5 text-accent" aria-hidden />
                    {chip.label}
                  </button>
                ))}
              </div>
            </div>
            <input
              aria-label="入池硬门槛条件表达式"
              value={dslFilter}
              onChange={(e) => setDslFilter(e.target.value)}
              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
            />
          </div>

          <div>
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-muted">综合排序打分公式（order_by，分值越高排名越前）</span>
              <div className="flex flex-wrap gap-1">
                {RANK_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => setDslOrderBy(preset.expr)}
                    className="pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano text-inkSoft hover:border-accent/45 hover:text-accentStrong"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>
            <input
              aria-label="综合排序打分公式"
              value={dslOrderBy}
              onChange={(e) => setDslOrderBy(e.target.value)}
              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-2 font-mono text-xs text-ink outline-none focus:border-accent"
            />
          </div>
        </div>

        {dslError ? <ErrorBlock title="规则校验或试算失败" message={dslError} /> : null}

        {dslResult ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-micro text-muted">
              <span>
                评估 <strong className="num text-ink">{dslResult.total_evaluated}</strong> 只 · 通过门槛{" "}
                <strong className="num text-ink">{dslResult.passed_filter_count}</strong> 只 · 入选前{" "}
                <strong className="num text-accentStrong">{dslResult.selected_count}</strong> 只
              </span>
            </div>
            {dslResult.selected.length === 0 ? (
              <EmptyBlock title="当前条件下无标的通过过滤门槛" description="可适当放宽入池条件后重新试算。" />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>排名</Th>
                    <Th>标的</Th>
                    <Th align="right">最新收盘</Th>
                    <Th align="right">综合得分</Th>
                    <Th align="right">目标权重</Th>
                    <Th>引用特征快照</Th>
                  </tr>
                </thead>
                <tbody>
                  {dslResult.selected.map((row) => (
                    <tr key={row.symbol} className="border-t border-line/70">
                      <Td className="num font-semibold">#{row.rank}</Td>
                      <Td>
                        <Link
                          href={`/stock/${encodeURIComponent(row.symbol)}`}
                          className="font-semibold text-accent hover:underline"
                        >
                          {row.symbol}
                        </Link>
                        <div className="text-nano text-muted">{row.name}</div>
                      </Td>
                      <Td align="right" className="num">
                        {row.close !== null ? fmtNumber(row.close, 2) : "—"}
                      </Td>
                      <Td align="right" className="num font-semibold text-accentStrong">
                        {row.score !== null ? fmtNumber(row.score, 4) : "—"}
                      </Td>
                      <Td align="right" className="num">
                        <Pill tone="positive">{row.target_weight_pct}%</Pill>
                      </Td>
                      <Td className="text-nano text-muted">
                        {Object.entries(row.features)
                          .slice(0, 4)
                          .map(([k, v]) => `${k}=${v ?? "—"}`)
                          .join(" · ")}
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
