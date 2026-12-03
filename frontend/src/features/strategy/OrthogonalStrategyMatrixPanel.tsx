"use client";

import { memo, useMemo, useState } from "react";
import clsx from "clsx";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  Grid3X3,
  Layers,
  Play,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  fetchOrthogonalStrategyTemplates,
  type EngineOrthogonalTemplatesResponse,
  type OrthogonalStrategyTemplateItem,
} from "@/lib/api";
import { labelUniversePoolZh } from "@/lib/copy";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useResource } from "@/hooks/useResource";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
} from "@/components/ui";
import { Collapsible } from "@/components/motion";
import {
  buildOverlayPills,
  corrCellClass,
  honestVerdictPill,
} from "@/features/strategy/orthogonalHelpers";

const ORTHOGONAL_TEMPLATES_QUERY_KEY = buildCompositeQueryKey({
  domain: "engine.orthogonalTemplates",
});

type MarketFilter = "ALL" | "US" | "CRYPTO" | "HK_CN";

const FIVE_PILLAR_META: {
  key: keyof NonNullable<OrthogonalStrategyTemplateItem["five_pillars"]>;
  labelZh: string;
}[] = [
  { key: "price_formation_zh", labelZh: "价格形成机制" },
  { key: "liquidity_change_zh", labelZh: "流动性变化" },
  { key: "market_regime_zh", labelZh: "市场状态" },
  { key: "opportunity_quality_zh", labelZh: "交易机会质量" },
  { key: "payoff_asymmetry_zh", labelZh: "风险收益不对称性" },
];

function marketLabelZh(mg: string): string {
  switch ((mg || "").toUpperCase()) {
    case "US":
      return "美股";
    case "CRYPTO":
      return "加密现货";
    case "HK":
      return "港股";
    case "CN":
      return "A 股";
    default:
      return "跨市场";
  }
}

function fmtSignedPct(v: unknown): string {
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
}

function fmtNum(v: unknown, digits = 2, suffix = ""): string {
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${n.toFixed(digits)}${suffix}`;
}

function shortMatrixLabel(item: OrthogonalStrategyTemplateItem): string {
  const fam = (item.strategy_family_zh || item.name_zh || "").trim();
  return fam.length > 8 ? `${fam.slice(0, 8)}…` : fam;
}

function OrthogonalStrategyMatrixPanelImpl({
  onLoadTemplate,
}: {
  onLoadTemplate?: (item: OrthogonalStrategyTemplateItem) => void;
}) {
  const [marketFilter, setMarketFilter] = useState<MarketFilter>("ALL");
  const [expandedPillarId, setExpandedPillarId] = useState<string | null>(null);
  const [showHeatmap, setShowHeatmap] = useState(false);

  const {
    data,
    loading,
    errorMessage,
    refetch,
  } = useResource<EngineOrthogonalTemplatesResponse>({
    queryKey: ORTHOGONAL_TEMPLATES_QUERY_KEY,
    queryFn: () => fetchOrthogonalStrategyTemplates(),
    freshness: "standard",
    errorFallback: "暂未能加载五维正交策略矩阵",
  });

  const allItems = useMemo(() => data?.items ?? [], [data]);
  const filteredItems = useMemo(() => {
    if (marketFilter === "ALL") return allItems;
    if (marketFilter === "HK_CN") {
      return allItems.filter((it) => it.market_group === "HK" || it.market_group === "CN");
    }
    return allItems.filter((it) => it.market_group === marketFilter);
  }, [allItems, marketFilter]);

  const counts = useMemo(() => {
    const passCount = allItems.filter((it) => it.verdict === "PASS").length;
    const warnCount = allItems.filter((it) => it.verdict === "WARN").length;
    const usCount = allItems.filter((it) => it.market_group === "US").length;
    const cryptoCount = allItems.filter((it) => it.market_group === "CRYPTO").length;
    const hkCnCount = allItems.filter((it) => it.market_group === "HK" || it.market_group === "CN").length;
    return { passCount, warnCount, usCount, cryptoCount, hkCnCount };
  }, [allItems]);

  if (loading && !data) {
    return (
      <Card>
        <LoadingBlock label="正在加载五维正交策略模板与真实历史行情实证基准…" rows={3} />
      </Card>
    );
  }

  if (errorMessage && !data) {
    return (
      <Card>
        <ErrorBlock message={errorMessage} onRetry={() => void refetch()} />
      </Card>
    );
  }

  if (!data || allItems.length === 0) {
    return (
      <Card>
        <EmptyBlock
          title="暂无内置正交策略模板"
          description="请稍后刷新重试。"
        />
      </Card>
    );
  }

  const blend = data.combined_equal_weight_metrics;
  const highCorrPairs = data.high_correlation_pairs ?? [];
  const corrMatrix = data.correlation_matrix ?? {};

  return (
    <div data-testid="orthogonal-strategy-matrix-panel">
      <Card>
        <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <Layers className="h-4 w-4 text-accent" aria-hidden />
            <span>五维正交策略矩阵（回测与模拟盘同源）</span>
            <Pill tone="positive">实证通过 {counts.passCount} 支</Pill>
            {counts.warnCount > 0 ? <Pill tone="caution">谨慎观察 {counts.warnCount} 支</Pill> : null}
          </span>
        }
        description="围绕价格形成机制、流动性变化、市场状态、交易机会质量与风险收益不对称性设计；全部基于真实历史行情完成样本外、盲测区与双倍交易成本校验，不粉饰未达标策略。"
        aside={
          <Button
            variant={showHeatmap ? "primary" : "secondary"}
            size="sm"
            icon={<Grid3X3 className="h-3.5 w-3.5" aria-hidden />}
            onClick={() => setShowHeatmap((v) => !v)}
          >
            {showHeatmap ? "收起相关性热图" : "查看策略相关性热图"}
          </Button>
        }
      />

      <div className="space-y-4 border-t border-line p-4">
        {/* Matrix-level real-data orthogonality KPI strip */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-[12px] border border-line bg-surfaceMuted/50 px-3 py-2.5">
            <div className="text-nano text-muted">跨策略平均绝对相关性</div>
            <div className="mt-0.5 text-body font-semibold tabular-nums text-positive">
              {data.avg_abs_pairwise_corr != null ? data.avg_abs_pairwise_corr.toFixed(3) : "—"}
            </div>
            <div className="text-nano text-inkSoft">越低代表多策略越互补</div>
          </div>
          <div className="rounded-[12px] border border-line bg-surfaceMuted/50 px-3 py-2.5">
            <div className="text-nano text-muted">高相关拥挤预警（≥ 0.75）</div>
            <div
              className={clsx(
                "mt-0.5 text-body font-semibold tabular-nums",
                highCorrPairs.length === 0 ? "text-positive" : "text-caution",
              )}
            >
              {highCorrPairs.length} 对
            </div>
            <div className="text-nano text-inkSoft">
              {highCorrPairs.length === 0 ? "全矩阵低相关正交" : "建议避免同时满配"}
            </div>
          </div>
          <div className="rounded-[12px] border border-line bg-surfaceMuted/50 px-3 py-2.5">
            <div className="text-nano text-muted">等权组合夏普比率</div>
            <div className="mt-0.5 text-body font-semibold tabular-nums text-ink">
              {blend?.sharpe_ratio != null ? blend.sharpe_ratio.toFixed(2) : "—"}
            </div>
            <div className="text-nano text-inkSoft">
              等权总收益 {fmtSignedPct(blend?.total_return_pct)}
            </div>
          </div>
          <div className="rounded-[12px] border border-line bg-surfaceMuted/50 px-3 py-2.5">
            <div className="text-nano text-muted">等权组合最大回撤</div>
            <div className="mt-0.5 text-body font-semibold tabular-nums text-ink">
              {blend?.max_drawdown_pct != null ? `-${blend.max_drawdown_pct.toFixed(1)}%` : "—"}
            </div>
            <div className="text-nano text-inkSoft">跨市场分散显著平滑尾部波动</div>
          </div>
        </div>

        {/* Market Filter Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="按市场筛选正交策略">
            {(
              [
                { id: "ALL", label: `全部 (${allItems.length})` },
                { id: "US", label: `美股 (${counts.usCount})` },
                { id: "CRYPTO", label: `加密现货 (${counts.cryptoCount})` },
                { id: "HK_CN", label: `港股 / A 股 (${counts.hkCnCount})` },
              ] as { id: MarketFilter; label: string }[]
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setMarketFilter(opt.id)}
                className={clsx(
                  "min-h-[36px] rounded-[10px] border px-3 py-1.5 text-micro font-medium transition-colors",
                  marketFilter === opt.id
                    ? "border-accent bg-accentSoft text-accent"
                    : "border-line bg-surface text-inkSoft hover:border-lineStrong hover:text-ink",
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <span className="text-nano text-muted">
            点击任意策略「一键载入」即可带入同源风控配置发起组合回测
          </span>
        </div>

        {/* Correlation Matrix Heatmap Drawer */}
        <Collapsible open={showHeatmap}>
          <div className="rounded-[12px] border border-line bg-surfaceMuted/35 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-label font-semibold text-ink">
                <Activity className="h-4 w-4 text-accent" aria-hidden />
                <span>跨策略日收益相关性矩阵热图（真实历史行情对齐）</span>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-nano text-muted">
                <span className="rounded bg-positiveSoft/70 px-1.5 py-0.5 text-positive">≤ 0.20 高度互补</span>
                <span className="rounded bg-cautionSoft px-1.5 py-0.5 text-caution">0.45–0.74 中度相关</span>
                <span className="rounded bg-negativeSoft px-1.5 py-0.5 text-negative">≥ 0.75 同质预警</span>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-nano tabular-nums">
                <thead>
                  <tr>
                    <th className="border border-line bg-surface px-2 py-1.5 text-left font-medium text-muted">
                      策略家族
                    </th>
                    {filteredItems.map((col) => (
                      <th
                        key={col.template_id}
                        className="border border-line bg-surface px-2 py-1.5 text-center font-medium text-inkSoft"
                        title={col.name_zh}
                      >
                        {shortMatrixLabel(col)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.map((row) => (
                    <tr key={row.template_id}>
                      <td
                        className="whitespace-nowrap border border-line bg-surface px-2 py-1.5 font-medium text-ink"
                        title={row.name_zh}
                      >
                        {shortMatrixLabel(row)}
                      </td>
                      {filteredItems.map((col) => {
                        const isDiag = row.template_id === col.template_id;
                        const raw = corrMatrix[row.template_id]?.[col.template_id];
                        const val = typeof raw === "number" && Number.isFinite(raw) ? raw : isDiag ? 1.0 : null;
                        return (
                          <td
                            key={col.template_id}
                            className={clsx(
                              "border border-line px-2 py-1.5 text-center",
                              corrCellClass(val, isDiag),
                            )}
                            title={`${row.name_zh} ↔ ${col.name_zh}: ${val != null ? val.toFixed(3) : "样本不足"}`}
                          >
                            {val != null ? val.toFixed(2) : "—"}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </Collapsible>

        {/* Strategy Cards Grid */}
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {filteredItems.map((item) => {
            const vMeta = honestVerdictPill(item.verdict);
            const oos = item.metrics_oos || {};
            const full1x = item.metrics_full_1x || {};
            const c2x = item.cost_stress_2x;
            const plat = item.plateau;
            const overlayTags = buildOverlayPills(item.risk_overlay || {});
            const isExpanded = expandedPillarId === item.template_id;
            const pillars = item.five_pillars || {};

            return (
              <div
                key={item.template_id}
                data-testid={`orthogonal-template-${item.template_id}`}
                className="flex flex-col justify-between gap-3 rounded-[14px] border border-line bg-surface p-3.5 transition-colors hover:border-lineStrong"
              >
                <div className="space-y-2.5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge tone="neutral">{marketLabelZh(item.market_group)}</Badge>
                        <Badge tone="accent">{item.strategy_family_zh || "正交策略"}</Badge>
                        <Pill tone={vMeta.tone}>{vMeta.label}</Pill>
                      </div>
                      <h3 className="text-label font-semibold leading-snug text-ink">
                        {item.name_zh}
                      </h3>
                      <p className="text-micro leading-relaxed text-inkSoft">
                        {item.summary_plain_zh}
                      </p>
                    </div>
                  </div>

                  {/* Honest Real-Data Empirical Metrics */}
                  <div className="grid grid-cols-3 gap-1.5 rounded-[10px] border border-line/80 bg-surfaceMuted/45 p-2 text-nano tabular-nums sm:grid-cols-6">
                    <div>
                      <div className="text-muted">样本外收益</div>
                      <div
                        className={clsx(
                          "font-semibold",
                          Number(oos.total_return_pct) >= 0 ? "text-positive" : "text-negative",
                        )}
                      >
                        {fmtSignedPct(oos.total_return_pct)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">样本外夏普</div>
                      <div className="font-semibold text-ink">{fmtNum(oos.sharpe_ratio, 2)}</div>
                    </div>
                    <div>
                      <div className="text-muted">样本外回撤</div>
                      <div className="font-semibold text-ink">
                        {oos.max_drawdown_pct != null ? `-${Number(oos.max_drawdown_pct).toFixed(1)}%` : "—"}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">双倍成本</div>
                      <div
                        className={clsx(
                          "font-semibold",
                          c2x?.survives_2x_cost ? "text-positive" : "text-caution",
                        )}
                      >
                        {fmtSignedPct(c2x?.net_return_2x_pct)}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">参数高原</div>
                      <div className="font-semibold text-ink">
                        {plat?.plateau_ratio_pct != null ? `${Math.round(plat.plateau_ratio_pct)}%` : "—"}
                      </div>
                    </div>
                    <div>
                      <div className="text-muted">盈亏比/出击</div>
                      <div className="font-semibold text-ink">
                        {fmtNum(full1x.payoff_asymmetry_ratio, 1, "x")}
                        {full1x.active_exposure_pct != null
                          ? ` · ${Math.round(Number(full1x.active_exposure_pct))}%`
                          : ""}
                      </div>
                    </div>
                  </div>

                  {/* Shared Risk Overlay & Pool Pills */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex items-center gap-1 rounded-md border border-line bg-surfaceMuted/60 px-2 py-0.5 text-nano text-inkSoft">
                      <ShieldCheck className="h-3 w-3 text-accent" aria-hidden />
                      {labelUniversePoolZh(item.universe_ref)}
                    </span>
                    {overlayTags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded-md border border-line/80 bg-surfaceMuted/40 px-2 py-0.5 text-nano text-muted"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>

                  {/* Expandable 5-Pillar Mechanism Breakdown */}
                  <Collapsible open={isExpanded}>
                    <div className="space-y-1.5 rounded-[10px] border border-line bg-surfaceMuted/35 p-2.5 text-nano">
                      <div className="flex items-center gap-1 font-semibold text-ink">
                        <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>五维现代策略机理拆解</span>
                      </div>
                      {FIVE_PILLAR_META.map((p) => {
                        const text = pillars[p.key];
                        if (!text) return null;
                        return (
                          <div key={p.key} className="leading-relaxed text-inkSoft">
                            <span className="font-semibold text-ink">{p.labelZh}：</span>
                            {text}
                          </div>
                        );
                      })}
                    </div>
                  </Collapsible>
                </div>

                {/* Card Footer Actions */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2.5">
                  <button
                    type="button"
                    onClick={() => setExpandedPillarId(isExpanded ? null : item.template_id)}
                    className="inline-flex min-h-[36px] items-center gap-1 rounded-[8px] px-2 text-micro font-medium text-inkSoft transition-colors hover:bg-surfaceMuted hover:text-ink"
                  >
                    {isExpanded ? (
                      <>
                        <ChevronUp className="h-3.5 w-3.5" aria-hidden />
                        收起五维机理
                      </>
                    ) : (
                      <>
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden />
                        查看五维机理
                      </>
                    )}
                  </button>
                  {onLoadTemplate ? (
                    <Button
                      size="sm"
                      variant={item.verdict === "PASS" ? "primary" : "secondary"}
                      icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                      onClick={() => onLoadTemplate(item)}
                    >
                      一键载入组合回测
                    </Button>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>

        <Notice tone="info" title="数据诚实说明">
          <span className="text-micro">
            所有实证指标均按「收盘出信号、次日开盘成交」及真实佣金滑点计算；未通过全部样本外或双倍成本门槛的策略如实标注「谨慎观察」，仅用于模拟验证，绝不粉饰为通过。
          </span>
        </Notice>
      </div>
      </Card>
    </div>
  );
}

export const OrthogonalStrategyMatrixPanel = memo(OrthogonalStrategyMatrixPanelImpl);
