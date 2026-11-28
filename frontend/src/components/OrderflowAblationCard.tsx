"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { FlaskConical, Lock, RefreshCw, ShieldCheck } from "lucide-react";
import {
  ApiError,
  fetchOrderflowAblation,
  type OrderflowAblationResponse,
} from "@/lib/api";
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

export function OrderflowAblationCard() {
  const router = useRouter();
  const { canAccessPrivate } = useViewer();
  const [data, setData] = useState<OrderflowAblationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const load = useCallback(
    async (force = false) => {
      if (force && !canAccessPrivate) {
        router.push("/login?next=%2Fpredictions");
        return;
      }
      if (force) setRefreshing(true);
      else setLoading(true);
      setErr(null);
      try {
        const res = await fetchOrderflowAblation(force);
        setData(res);
      } catch (e) {
        setErr((e as ApiError)?.message || "读取订单流 ML 消融记分卡失败");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [canAccessPrivate, router],
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  const promoted = data?.decision === "PROMOTE_28F";

  return (
    <Card className="overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            <FlaskConical className="h-4 w-4 text-accent" aria-hidden />
            <span>订单流特征样本外消融实验（24F 基线 vs 28F 增强）</span>
            <InfoTip text="严格在同一组 Purged Embargo（11 交易日隔离带）样本外窗口对比 24 维技术/宏观基线与叠加 4 维因果订单流特征的 28 维模型；仅当 AUC 提升 ≥ +0.003 且 Brier 不劣化时才允许晋级。" />
            {data ? (
              <Pill tone={promoted ? "positive" : "neutral"}>
                {promoted ? "已达晋级门槛 (PROMOTE_28F)" : "诚实保留 24F 主模型"}
              </Pill>
            ) : null}
          </span>
        }
        description={
          data
            ? `口径披露：${data.delta_source_badge_zh || data.delta_source}（保真度 ${data.fidelity_pct_range}）· 隔离带 ${data.embargo_days} 日`
            : "对比订单流因子对 10 日突破概率预测的真实样本外边际增益。"
        }
        aside={
          <Button
            size="sm"
            variant="secondary"
            loading={refreshing}
            onClick={() => load(true)}
            title={!canAccessPrivate ? "管理员登录后可触发全量重算消融实验" : undefined}
            icon={
              !canAccessPrivate ? (
                <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              )
            }
          >
            {canAccessPrivate ? "重跑消融检验" : "登录重跑消融"}
          </Button>
        }
      />

      {loading ? (
        <LoadingBlock label="正在读取 24F vs 28F 隔离带样本外消融记分卡…" rows={4} />
      ) : err ? (
        <ErrorBlock title="消融记分卡加载失败" message={err} onRetry={() => load(false)} />
      ) : !data || !data.available || !data.baseline_24f || !data.augmented_28f || !data.deltas ? (
        <EmptyBlock
          title="消融实验样本准备中"
          description={data?.verdict_label_zh || "积累足够多标的历史面板后可生成 24F vs 28F 消融对比。"}
          action={
            <Button size="sm" variant="secondary" onClick={() => load(true)}>
              {canAccessPrivate ? "立即运算消融对比" : "管理员登录运算"}
            </Button>
          }
        />
      ) : (
        <div className="border-t border-line space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 bg-panelAlt/60 px-4 py-2 text-micro">
            <span className="inline-flex items-center gap-1.5 font-medium text-ink">
              <ShieldCheck className="h-3.5 w-3.5 text-accent shrink-0" aria-hidden />
              {data.verdict_label_zh}
            </span>
            <span className="num text-muted">
              训练 {data.train_rows} 行 · 样本外 {data.oos_rows} 行（{data.symbols_count} 只标的）
            </span>
          </div>

          <div className="grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
            <Metric
              label="样本外 ROC-AUC (24F → 28F)"
              value={`${data.baseline_24f.roc_auc?.toFixed(3) ?? "—"} → ${data.augmented_28f.roc_auc?.toFixed(3) ?? "—"}`}
              tone={data.deltas.roc_auc_delta > 0 ? "positive" : data.deltas.roc_auc_delta < 0 ? "negative" : "neutral"}
              sub={`边际变化 ${data.deltas.roc_auc_delta >= 0 ? "+" : ""}${data.deltas.roc_auc_delta.toFixed(4)}`}
            />
            <Metric
              label="样本外 Brier 误差 (越低越准)"
              value={`${data.baseline_24f.brier_score?.toFixed(3) ?? "—"} → ${data.augmented_28f.brier_score?.toFixed(3) ?? "—"}`}
              tone={data.deltas.brier_score_delta <= 0 ? "positive" : "negative"}
              sub={`误差变化 ${data.deltas.brier_score_delta >= 0 ? "+" : ""}${data.deltas.brier_score_delta.toFixed(4)}`}
            />
            <Metric
              label="Top 20% 分位命中率变化"
              value={`${data.deltas.top_quantile_hit_rate_delta >= 0 ? "+" : ""}${(data.deltas.top_quantile_hit_rate_delta * 100).toFixed(1)}%`}
              tone={data.deltas.top_quantile_hit_rate_delta >= 0 ? "positive" : "negative"}
              sub={`24F ${((data.baseline_24f.top_quantile_hit_rate ?? 0) * 100).toFixed(1)}% vs 28F ${((data.augmented_28f.top_quantile_hit_rate ?? 0) * 100).toFixed(1)}%`}
            />
            <Metric
              label="4 项订单流特征合计权重"
              value={`${data.deltas.orderflow_total_importance_pct.toFixed(1)}%`}
              sub="占 28 维 LightGBM 分裂增益"
            />
          </div>

          {data.orderflow_features && data.orderflow_features.length > 0 ? (
            <div className="px-4 pb-3.5">
              <div className="mb-2 text-micro font-semibold text-inkSoft">
                新增 4 维因果订单流因子重要性排名（共 28 维）
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                {data.orderflow_features.map((f) => (
                  <div
                    key={f.feature}
                    className="rounded-subcard border border-line bg-panelAlt/45 px-3 py-2"
                  >
                    <div className="flex items-center justify-between text-micro">
                      <span className="font-medium text-ink">
                        {f.label_zh}
                        <code className="ml-1.5 font-mono text-[10px] text-muted">{f.feature}</code>
                      </span>
                      <span
                        className={clsx(
                          "num font-semibold",
                          f.rank_of_28 <= 12 ? "text-positive" : "text-inkSoft",
                        )}
                      >
                        #{f.rank_of_28}/28 · {f.importance_share_pct.toFixed(1)}%
                      </span>
                    </div>
                    <MotionBar
                      percent={Math.min(100, Math.max(4, f.importance_share_pct * 5))}
                      trackClassName="mt-1.5 h-1.5 bg-line/70"
                      barClassName="bg-gradient-to-r from-[#26C9BF] to-[#2486EC]"
                    />
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </Card>
  );
}
