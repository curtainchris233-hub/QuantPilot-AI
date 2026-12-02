"use client";

import { useCallback, useState } from "react";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { useQueryClient } from "@tanstack/react-query";
import { FlaskConical, Lock, RefreshCw, ShieldCheck } from "lucide-react";
import {
  ApiError,
  fetchOrderflowAblation,
  type OrderflowAblationResponse,
} from "@/lib/api";
import { labelAblationDecisionZh } from "@/lib/copy";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useResource } from "@/hooks/useResource";
import { useViewer } from "@/lib/viewer";
import { InfoTip, MotionBar } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Pill,
} from "@/components/ui";

const ABLATION_QUERY_KEY = buildCompositeQueryKey({ domain: "predictions.ablation" });

export function OrderflowAblationCard() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { canAccessPrivate } = useViewer();
  const [forceRunning, setForceRunning] = useState(false);
  const [forceErr, setForceErr] = useState<string | null>(null);

  const { data, loading, errorMessage, refetch } = useResource<OrderflowAblationResponse>({
    queryKey: ABLATION_QUERY_KEY,
    queryFn: () => fetchOrderflowAblation(false),
    freshness: "slow",
    errorFallback: "暂时无法读取资金流因子增益检验结果",
  });

  const load = useCallback(
    async (force = false) => {
      if (!force) {
        setForceErr(null);
        await refetch();
        return;
      }
      if (!canAccessPrivate) {
        router.push("/login?next=%2Fpredictions");
        return;
      }
      setForceRunning(true);
      setForceErr(null);
      try {
        const res = await fetchOrderflowAblation(true);
        queryClient.setQueryData(ABLATION_QUERY_KEY, res);
      } catch (e) {
        setForceErr((e as ApiError)?.message || "重新运行资金流因子增益检验失败");
      } finally {
        setForceRunning(false);
      }
    },
    [canAccessPrivate, queryClient, refetch, router],
  );

  const refreshing = forceRunning;
  const err = forceErr ?? errorMessage;
  const decisionMeta = labelAblationDecisionZh(data?.decision);

  return (
    <Card className="overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <FlaskConical className="h-4 w-4 text-accent" aria-hidden />
            <span>资金流因子增益检验（基础版 vs 加入资金流版）</span>
            <InfoTip text="在完全隔离的历史验证窗口（预留 11 个交易日缓冲期）内，对比只用量价宏观指标的基础模型与叠加资金流指标的增强模型；只有区分度明确提升且概率偏差不放大时，才会采纳增强版。" />
            {data ? <Pill tone={decisionMeta.tone}>{decisionMeta.label}</Pill> : null}
          </span>
        }
        description={
          data
            ? `资金流口径：${data.delta_source_badge_zh || data.delta_source}（估计准确度 ${data.fidelity_pct_range}）· 隔离缓冲 ${data.embargo_days} 日`
            : "检验叠加资金流指标后，对未来 10 日突破概率判断是否带来真实提升。"
        }
        aside={
          <Button
            size="sm"
            variant="secondary"
            loading={refreshing}
            onClick={() => load(true)}
            title={!canAccessPrivate ? "管理员登录后可重新运行全量对比验证" : undefined}
            icon={
              !canAccessPrivate ? (
                <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              )
            }
          >
            {canAccessPrivate ? "重新对比验证" : "登录重跑验证"}
          </Button>
        }
      />

      {loading ? (
        <LoadingBlock label="正在读取资金流因子增益对比结果…" rows={4} />
      ) : err ? (
        <ErrorBlock title="因子对比读取失败" message={err} onRetry={() => load(false)} />
      ) : !data || !data.available || !data.baseline_24f || !data.augmented_28f || !data.deltas ? (
        <EmptyBlock
          title="对比实验样本准备中"
          description={data?.verdict_label_zh || "积累足够多标的历史走势数据后，将自动展示基础版与资金流增强版的对比结论。"}
          action={
            <Button size="sm" variant="secondary" onClick={() => load(true)}>
              {canAccessPrivate ? "立即运行对比检验" : "管理员登录运行"}
            </Button>
          }
        />
      ) : (
        (() => {
          const finite = (v: unknown): number | null =>
            typeof v === "number" && Number.isFinite(v) ? v : null;
          const aucDelta = finite(data.deltas?.roc_auc_delta);
          const brierDelta = finite(data.deltas?.brier_score_delta);
          const topHitDelta = finite(data.deltas?.top_quantile_hit_rate_delta);
          const ofTotalPct = finite(data.deltas?.orderflow_total_importance_pct);
          const baseAuc = finite(data.baseline_24f?.roc_auc);
          const augAuc = finite(data.augmented_28f?.roc_auc);
          const baseBrier = finite(data.baseline_24f?.brier_score);
          const augBrier = finite(data.augmented_28f?.brier_score);
          const baseTopHit = finite(data.baseline_24f?.top_quantile_hit_rate);
          const augTopHit = finite(data.augmented_28f?.top_quantile_hit_rate);
          const ofFeatures = Array.isArray(data.orderflow_features) ? data.orderflow_features : [];

          return (
            <div className="border-t border-line space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 bg-panelAlt/60 px-4 py-2 text-micro">
                <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                  <ShieldCheck className="h-3.5 w-3.5 text-accent shrink-0" aria-hidden />
                  {data.verdict_label_zh || "对比检验已完成"}
                </span>
                <span className="num text-muted">
                  训练 {data.train_rows ?? "—"} 条 · 独立验证 {data.oos_rows ?? "—"} 条（覆盖 {data.symbols_count ?? "—"} 只标的）
                </span>
              </div>

              <div className="grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
                <Metric
                  label="历史区分度（基础 → 增强）"
                  value={`${baseAuc !== null ? baseAuc.toFixed(3) : "—"} → ${augAuc !== null ? augAuc.toFixed(3) : "—"}`}
                  tone={aucDelta !== null && aucDelta > 0 ? "positive" : aucDelta !== null && aucDelta < 0 ? "negative" : "neutral"}
                  sub={`净变化 ${aucDelta !== null ? `${aucDelta >= 0 ? "+" : ""}${aucDelta.toFixed(4)}` : "—"}`}
                />
                <Metric
                  label="概率校准误差（越低越准）"
                  value={`${baseBrier !== null ? baseBrier.toFixed(3) : "—"} → ${augBrier !== null ? augBrier.toFixed(3) : "—"}`}
                  tone={brierDelta !== null && brierDelta <= 0 ? "positive" : "negative"}
                  sub={`误差变化 ${brierDelta !== null ? `${brierDelta >= 0 ? "+" : ""}${brierDelta.toFixed(4)}` : "—"}`}
                />
                <Metric
                  label="高把握前 20% 胜率变化"
                  value={topHitDelta !== null ? `${topHitDelta >= 0 ? "+" : ""}${(topHitDelta * 100).toFixed(1)}%` : "—"}
                  tone={topHitDelta !== null && topHitDelta >= 0 ? "positive" : "negative"}
                  sub={`基础版 ${baseTopHit !== null ? (baseTopHit * 100).toFixed(1) : "—"}% vs 增强版 ${augTopHit !== null ? (augTopHit * 100).toFixed(1) : "—"}%`}
                />
                <Metric
                  label="4 项资金流指标合计占比"
                  value={ofTotalPct !== null ? `${ofTotalPct.toFixed(1)}%` : "—"}
                  sub="在全部 28 项判断因子中的权重"
                />
              </div>

              {ofFeatures.length > 0 ? (
                <div className="px-4 pb-3.5">
                  <div className="mb-2 text-micro font-semibold text-inkSoft">
                    4 项资金流指标贡献排名（共 28 项判断因子）
                  </div>
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    {ofFeatures.map((f) => {
                      const share = finite(f.importance_share_pct) ?? 0;
                      const rank = finite(f.rank_of_28) ?? 28;
                      return (
                        <div
                          key={f.feature}
                          className="rounded-subcard border border-line bg-panelAlt/45 px-3 py-2"
                        >
                          <div className="flex items-center justify-between text-micro">
                            <span className="font-medium text-ink">
                              {f.label_zh || f.feature}
                            </span>
                            <span
                              className={clsx(
                                "num font-semibold",
                                rank <= 12 ? "text-positive" : "text-inkSoft",
                              )}
                            >
                              第 {rank} 位 / 28 · {share.toFixed(1)}%
                            </span>
                          </div>
                          <MotionBar
                            percent={Math.min(100, Math.max(4, share * 5))}
                            trackClassName="mt-1.5 h-1.5 bg-line/70"
                            barClassName="bg-gradient-to-r from-[#26C9BF] to-[#2486EC]"
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </div>
          );
        })()
      )}
    </Card>
  );
}
