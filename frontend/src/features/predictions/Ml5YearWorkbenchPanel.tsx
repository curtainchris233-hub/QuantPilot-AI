"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import {
  ArrowUpRight,
  BookOpenText,
  Compass,
  Cpu,
  Database,
  FileCheck2,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import { ApiError } from "@/lib/api/core";
import {
  fetchPredictionsRadar,
  fetchSymbolPrediction,
  triggerPredictionsTraining,
  type ModelCardData,
  type PredictionRadarItem,
  type PredictionsRadarResponse,
  type SymbolPredictionResponse,
} from "@/lib/api/analytics";
import { guardSymbolIdentity } from "@/lib/queryClient";
import { DynamicSpacetimeProjectionChart as SpacetimeProjectionChart } from "@/components/charts/dynamicCharts";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  PageHead,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";
import { Collapsible, InfoTip, MotionBar, MotionPanel, useToast } from "@/components/motion";
import {
  POPULAR_SYMBOLS,
  inferCurrencyFromSymbol,
  isValidNavigableSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
import { labelModelGateZh } from "@/lib/copy";
import { useViewer } from "@/lib/viewer";
import { ResearchPageHeader } from "@/features/predictions/ResearchPageHeader";
import { ResearchSymbolBar } from "@/features/predictions/ResearchSymbolBar";
import {
  FEATURE_LABELS_ZH,
  directionTone,
  finiteNum,
  formatModelCardWindow,
  qualityGateTone,
  safeFixed,
  safeLocale,
  type ResearchHubTab,
} from "./predictionHelpers";

const OrderflowAblationCard = dynamic(
  () => import("@/components/OrderflowAblationCard").then((m) => m.OrderflowAblationCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载资金流因子增益对比…" rows={3} /> },
);

type DirectionFilter = "all" | "bull" | "bear" | "neutral";

export function Ml5YearWorkbenchPanel({
  selectedSymbol,
  onSelectSymbol,
  onSelectHubTab,
}: {
  selectedSymbol: string;
  onSelectSymbol: (sym: string) => void;
  onSelectHubTab: (tab: ResearchHubTab) => void;
}) {
  const { toast } = useToast();
  const router = useRouter();
  const { canAccessPrivate } = useViewer();
  const [symbolInput, setSymbolInput] = useState<string>(selectedSymbol);
  const [inputError, setInputError] = useState<string | null>(null);
  const [dirFilter, setDirFilter] = useState<DirectionFilter>("all");

  const [radar, setRadar] = useState<PredictionsRadarResponse | null>(null);
  const [radarLoading, setRadarLoading] = useState(false);
  const [radarError, setRadarError] = useState<string | null>(null);
  const radarFetchedRef = useRef(false);

  const [detail, setDetail] = useState<SymbolPredictionResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const detailAbortRef = useRef<AbortController | null>(null);

  const [training, setTraining] = useState(false);
  const [reanchoring, setReanchoring] = useState(false);

  useEffect(() => {
    setSymbolInput(selectedSymbol);
  }, [selectedSymbol]);

  const loadRadar = useCallback(async (reanchor = true) => {
    setRadarLoading(true);
    setRadarError(null);
    try {
      const snap = await fetchPredictionsRadar(reanchor);
      setRadar(snap);
      radarFetchedRef.current = true;
    } catch (e) {
      const err = e as ApiError;
      if (err?.code === "ABORTED") return;
      setRadarError(err?.message || "读取 5Y 预测雷达快照失败");
    } finally {
      setRadarLoading(false);
    }
  }, []);

  const loadSymbolDetail = useCallback(async (sym: string, reanchor = true) => {
    const check = isValidNavigableSymbol(sym);
    if (!check.valid) {
      setDetailError(check.reason || `未识别标的代码「${sym}」`);
      setDetailLoading(false);
      return;
    }
    const clean = check.normalized;
    detailAbortRef.current?.abort();
    const controller = new AbortController();
    detailAbortRef.current = controller;

    setDetailLoading(true);
    setDetailError(null);
    setDetail((prev) =>
      prev && typeof prev.symbol === "string" && prev.symbol.toUpperCase() === clean.toUpperCase()
        ? prev
        : null,
    );

    try {
      const res = await fetchSymbolPrediction(clean, reanchor, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setDetail(res);
      rememberSymbolGlobal(res.symbol || clean);
    } catch (e) {
      const err = e as ApiError;
      if (err?.code === "ABORTED" || controller.signal.aborted) return;
      setDetailError(err?.message || `拉取 ${clean} 时空推演失败`);
    } finally {
      if (!controller.signal.aborted) {
        setDetailLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!radarFetchedRef.current) {
      void loadRadar(true);
    }
    return () => {
      detailAbortRef.current?.abort();
    };
  }, [loadRadar]);

  useEffect(() => {
    void loadSymbolDetail(selectedSymbol, true);
  }, [selectedSymbol, loadSymbolDetail]);

  const handleSelectSymbol = (sym: string) => {
    const check = isValidNavigableSymbol(sym);
    if (!check.valid) {
      setInputError(check.reason || null);
      return;
    }
    setInputError(null);
    setSymbolInput(check.normalized);
    onSelectSymbol(check.normalized);
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const check = isValidNavigableSymbol(symbolInput);
    if (!check.valid) {
      setInputError(check.reason || "请输入有效股票或加密资产代码");
      return;
    }
    setInputError(null);
    setSymbolInput(check.normalized);
    onSelectSymbol(check.normalized);
  };

  const handleRefreshReanchor = async () => {
    setReanchoring(true);
    await Promise.all([loadRadar(true), loadSymbolDetail(selectedSymbol, true)]);
    setReanchoring(false);
    toast({
      tone: "info",
      title: "已完成实时现价重锚定",
      description: `已将 ${selectedSymbol} 与观察榜推演走廊对齐至最新已收盘/实时参考价。`,
      durationMs: 2400,
    });
  };

  const handleTrainSnapshot = async () => {
    if (!canAccessPrivate) {
      router.push(
        `/login?next=${encodeURIComponent(`/predictions?tab=ml_5y&symbol=${selectedSymbol}`)}`,
      );
      return;
    }
    setTraining(true);
    try {
      const snap = await triggerPredictionsTraining({ period: "5y", horizon: 10 });
      setRadar(snap);
      await loadSymbolDetail(selectedSymbol, true);
      if (snap.available) {
        const count = Array.isArray(snap.items) ? snap.items.length : 0;
        toast({
          tone: "success",
          title: `5Y 校准预测训练完成（共 ${count} 只标的）`,
          description: `Parquet 特征湖已归档，样本外隔离带 ${snap.oos_scorecard?.embargo_days ?? 11} 日。`,
        });
      } else {
        toast({
          tone: "danger",
          title: "训练未生成有效快照",
          description: snap.reason || "外部历史数据源暂不可达，请稍后重试。",
        });
      }
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: err.status === 401 || err.status === 403 ? "仅限管理员或本地模式触发重算" : "触发训练失败",
        description:
          err.status === 401 || err.status === 403
            ? "公开访客可直接查询任意单标的推演或使用左侧实战量化分析；刷新全市场 ML 快照请先登录管理员会话。"
            : err.message,
      });
    } finally {
      setTraining(false);
    }
  };

  const handleTabChange = (nextTab: ResearchHubTab) => onSelectHubTab(nextTab);

  const radarItems = useMemo(() => (Array.isArray(radar?.items) ? radar.items : []), [radar]);

  const filteredItems = useMemo(() => {
    if (dirFilter === "bull") return radarItems.filter((i) => i.direction === "BULLISH_SWING");
    if (dirFilter === "bear") return radarItems.filter((i) => i.direction === "BEARISH_RISK");
    if (dirFilter === "neutral") {
      return radarItems.filter((i) => i.direction !== "BULLISH_SWING" && i.direction !== "BEARISH_RISK");
    }
    return radarItems;
  }, [radarItems, dirFilter]);

  const matchedDetail = useMemo(() => {
    const guarded = guardSymbolIdentity(selectedSymbol, detail);
    if (!guarded) return null;
    const normDetail = normalizeSymbolInput(guarded.symbol || "");
    const normSelected = normalizeSymbolInput(selectedSymbol);
    return normDetail === normSelected ? guarded : null;
  }, [detail, selectedSymbol]);

  const activeScorecard = matchedDetail?.oos_scorecard || radar?.oos_scorecard || null;
  const activeQualityGate = matchedDetail?.quality_gate || radar?.quality_gate || null;
  const activeModelCard: ModelCardData | null = matchedDetail?.model_card || radar?.model_card || null;
  const activeBarrierSpec = matchedDetail?.triple_barrier_spec || radar?.triple_barrier_spec || null;
  const activeSnapshotMeta = radar?.snapshot_meta || matchedDetail?.snapshot_meta || null;
  const activeImportance =
    Array.isArray(radar?.feature_importance) && radar.feature_importance.length > 0
      ? radar.feature_importance
      : Array.isArray(matchedDetail?.feature_importance)
        ? matchedDetail.feature_importance
        : [];
  const activePred: PredictionRadarItem | null = matchedDetail?.prediction || null;
  const ccy = inferCurrencyFromSymbol(matchedDetail?.symbol || selectedSymbol);

  const gateStatus = String(activeModelCard?.quality_gate_status || activeQualityGate?.status || "").toUpperCase();
  const formalSignalEligible =
    matchedDetail?.formal_signal_eligible ??
    radar?.formal_signal_eligible ??
    activeModelCard?.formal_signal_eligible ??
    (activeQualityGate ? activeQualityGate.passed && gateStatus !== "WEAK_EDGE" && gateStatus !== "FAILED_VALIDATION" : undefined);
  const formalSignalBlocked =
    formalSignalEligible === false ||
    gateStatus === "WEAK_EDGE" ||
    gateStatus === "FAILED_VALIDATION" ||
    activeQualityGate?.passed === false;

  // Safely read both nested v1.1 ModelCard schema and legacy flat fields
  const trainWindowText = formatModelCardWindow(activeModelCard?.train_window, "5Y Rolling");
  const oosWindowText = formatModelCardWindow(activeModelCard?.oos_window, "Purged OOS");
  const missingnessRate =
    finiteNum(activeModelCard?.missingness?.feature_missing_rate) ??
    finiteNum(activeModelCard?.missingness_rate);
  const calibrationEce =
    finiteNum(activeModelCard?.calibration?.long_ece) ??
    finiteNum(activeModelCard?.calibration_ece);
  const calibrationBrier =
    finiteNum(activeModelCard?.calibration?.long_brier_score) ??
    finiteNum(activeModelCard?.calibration_brier) ??
    finiteNum(activeScorecard?.long_brier_score);
  const nullBaselineAuc =
    finiteNum(activeModelCard?.null_baseline?.null_roc_auc) ??
    finiteNum(activeModelCard?.null_baseline_auc);
  const bootstrapCiText = (() => {
    const nestedCi = activeModelCard?.confidence_interval_95?.long_roc_auc_ci_95;
    if (Array.isArray(nestedCi) && nestedCi.length >= 2) {
      const lo = finiteNum(nestedCi[0]);
      const hi = finiteNum(nestedCi[1]);
      if (lo !== null && hi !== null) return `[${lo.toFixed(3)}, ${hi.toFixed(3)}]`;
    }
    const ci = activeModelCard?.bootstrap_ci_95;
    if (!ci) return "—";
    if (Array.isArray(ci) && ci.length >= 2) {
      const lo = finiteNum(ci[0]);
      const hi = finiteNum(ci[1]);
      if (lo !== null && hi !== null) return `[${lo.toFixed(3)}, ${hi.toFixed(3)}]`;
    }
    if (!Array.isArray(ci) && typeof ci === "object" && "low" in ci && "high" in ci) {
      const lo = finiteNum(ci.low);
      const hi = finiteNum(ci.high);
      if (lo !== null && hi !== null) return `[${lo.toFixed(3)}, ${hi.toFixed(3)}]`;
    }
    return "—";
  })();

  const modelCardNotes = (() => {
    const out: string[] = [];
    if (Array.isArray(activeModelCard?.limitations)) {
      for (const item of activeModelCard.limitations) {
        if (typeof item === "string" && item.trim()) out.push(item.trim());
      }
    }
    if (typeof activeModelCard?.roc_auc_disclaimer === "string" && activeModelCard.roc_auc_disclaimer.trim()) {
      out.push(activeModelCard.roc_auc_disclaimer.trim());
    }
    return out;
  })();

  const upAtrMult = finiteNum(activeBarrierSpec?.up_atr_mult ?? activePred?.up_atr_mult) ?? 1.8;
  const downAtrMult = finiteNum(activeBarrierSpec?.down_atr_mult ?? activePred?.down_atr_mult) ?? 1.3;
  const horizonDays = finiteNum(activeBarrierSpec?.horizon_days ?? activePred?.horizon_days) ?? 10;
  const activeUpProb = finiteNum(activePred?.up_probability);
  const activeDownProb = finiteNum(activePred?.down_probability);
  const activeAtrPct = finiteNum(activePred?.atr_pct_14);
  const activeNetEdgePp =
    activePred != null
      ? finiteNum(activePred.net_edge_pp) ??
        (finiteNum(activePred.net_edge) !== null ? (activePred.net_edge as number) * 100 : null)
      : null;
  const activeRetLow = finiteNum(activePred?.expected_return_low_pct);
  const activeRetHigh = finiteNum(activePred?.expected_return_high_pct);

  const [ablationOpen, setAblationOpen] = useState(false);
  const gateMeta = labelModelGateZh(gateStatus);


  return (
    <div className="space-y-3.5">
      <ResearchPageHeader
        activeTab="ml_5y"
        symbol={selectedSymbol}
        title="5 年历史概率与情景"
        subtitle={`基于 5 年已收盘历史走势校准上涨与回撤概率（目标 +${upAtrMult.toFixed(1)}×波动 / 止损 -${downAtrMult.toFixed(1)}×波动），结合历史相似形态给出未来 15 日情景参考。`}
        onSelectTab={onSelectHubTab}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="secondary"
              loading={reanchoring}
              onClick={handleRefreshReanchor}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              按最新价重算
            </Button>
            <Button
              size="sm"
              variant={canAccessPrivate ? "primary" : "secondary"}
              loading={training}
              onClick={handleTrainSnapshot}
              icon={
                canAccessPrivate ? (
                  <Cpu className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <Lock className="h-3.5 w-3.5" aria-hidden />
                )
              }
            >
              {canAccessPrivate ? "更新模型快照" : "登录更新快照"}
            </Button>
          </div>
        }
      />

      <ResearchSymbolBar symbol={selectedSymbol} onSelectSymbol={onSelectSymbol} variant="ml_5y" />

        <div className="space-y-3.5" data-testid="ml-5y-workbench">
          {/* Mandatory Probabilistic Honesty Banner */}
          <Notice tone="info" title="概率模型参考声明（仅基于已收盘历史数据）">
            <span className="text-micro">
              {radar?.disclaimer ||
                matchedDetail?.disclaimer ||
                "本页上涨与回撤概率均在严格隔离历史验证区间下测算并做过校准，仅反映历史相似走势下的统计分布，绝不构成确定性涨跌承诺或自动下单指令。"}
            </span>
          </Notice>

          {/* Quality Gate & Formal-Signal Block Warning Banner */}
          {formalSignalBlocked ? (
            <Notice
              tone={gateStatus === "FAILED_VALIDATION" ? "danger" : "warn"}
              title={`历史验证未达标（${gateMeta.label}）· 已禁止生成正式买卖计划`}
            >
              <div className="flex flex-wrap items-center gap-2 text-micro">
                <ShieldAlert className="h-4 w-4 shrink-0 text-caution" aria-hidden />
                <Pill tone={gateMeta.tone}>{gateMeta.label}</Pill>
                <span>
                  {activeQualityGate?.reason_zh || gateMeta.desc}
                </span>
              </div>
            </Notice>
          ) : null}

          {/* Row 1: Out-of-Sample Purged Scorecard & Transparency Card */}
          <Card>
            <CardHeader
              className="!px-3.5 !pb-2 !pt-2.5"
              title={
                <span className="inline-flex flex-wrap items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                  <span>历史模拟验证成绩单与透明度披露</span>
                  <InfoTip text="训练集与历史考核集之间强制留出 11 个交易日缓冲隔离带，防止未来信息泄漏；仅当样本外区分度 ROC-AUC ≥ 0.55、95%置信下界 > 0.50 且概率校准技能分 BSS > 0 时，才会展示方向概率。" />
                  {activeQualityGate ? (
                    <Pill tone={qualityGateTone(activeQualityGate.status, activeQualityGate.passed)}>
                      {activeQualityGate.label_zh || gateMeta.label}
                    </Pill>
                  ) : null}
                  {formalSignalBlocked ? (
                    <Pill tone="negative">仅作研究参考 · 不触发正式交易</Pill>
                  ) : formalSignalEligible === true ? (
                    <Pill tone="positive">通过历史校验 · 可辅助参考</Pill>
                  ) : null}
                </span>
              }
              aside={
                <div className="flex flex-wrap items-center gap-1.5 text-nano">
                  <Pill tone="accent">5 年校准概率模型</Pill>
                  {radar?.parquet_lake?.available ? (
                    <span className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-inkSoft">
                      <Database className="h-3 w-3 text-accent" aria-hidden />
                      历史样本 {safeLocale(radar.parquet_lake.rows, "0")} 条
                    </span>
                  ) : null}
                </div>
              }
            />
            <div className="grid grid-cols-2 gap-px border-t border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
              <Metric
                label="上涨预测区分度"
                value={
                  finiteNum(activeScorecard?.long_roc_auc) !== null
                    ? fmtNumber(activeScorecard?.long_roc_auc as number, 3)
                    : "—"
                }
                sub={
                  finiteNum(activeScorecard?.long_brier_score) !== null
                    ? `Brier 校准误差 ${safeFixed(activeScorecard?.long_brier_score, 4)}（区分度需 ≥0.550）`
                    : "待生成全池快照"
                }
                tone={
                  finiteNum(activeScorecard?.long_roc_auc) !== null
                    ? (activeScorecard?.long_roc_auc as number) >= 0.55
                      ? "positive"
                      : "negative"
                    : "neutral"
                }
              />
              <Metric
                label="回撤防守区分度"
                value={
                  finiteNum(activeScorecard?.short_roc_auc) !== null
                    ? fmtNumber(activeScorecard?.short_roc_auc as number, 3)
                    : "—"
                }
                sub={
                  finiteNum(activeScorecard?.short_brier_score) !== null
                    ? `校准误差 ${safeFixed(activeScorecard?.short_brier_score, 4)}`
                    : "上涨与回撤风险分别独立检验"
                }
              />
              <Metric
                label="高把握机会命中率"
                value={
                  finiteNum(activeScorecard?.top_conviction_hit_rate_pct) !== null
                    ? `${safeFixed(activeScorecard?.top_conviction_hit_rate_pct, 1)}%`
                    : "—"
                }
                sub={
                  activeScorecard
                    ? `市场自然胜率 ${safeFixed(activeScorecard.base_long_rate_pct, 1)}%（前 20% 样本 ${activeScorecard.top_conviction_count ?? 0} 笔）`
                    : "前 20% 高把握区间历史实测"
                }
                tone={
                  finiteNum(activeScorecard?.top_conviction_hit_rate_pct) !== null &&
                  finiteNum(activeScorecard?.base_long_rate_pct) !== null &&
                  (activeScorecard?.top_conviction_hit_rate_pct as number) >
                    (activeScorecard?.base_long_rate_pct as number)
                    ? "positive"
                    : "neutral"
                }
              />
              <Metric
                label="训练 / 独立考核样本"
                value={
                  activeScorecard
                    ? `${safeLocale(activeScorecard.train_samples, "0")} / ${safeLocale(activeScorecard.oos_samples, "0")}`
                    : "—"
                }
                sub={`中间隔离缓冲 ${activeScorecard?.embargo_days ?? 11} 个交易日`}
              />
            </div>

            {/* Standardized Model Transparency Strip */}
            <div className="border-t border-line bg-panelAlt/40 px-4 py-3" data-testid="ml-model-card-strip">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <FileCheck2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                  模型数据范围与检验透明度
                </span>
                <div className="flex flex-wrap items-center gap-1.5 text-nano">
                  <Pill tone={formalSignalBlocked ? "negative" : "positive"}>
                    {formalSignalBlocked ? "正式买卖提醒：已拦截" : "正式买卖提醒：可参考"}
                  </Pill>
                  <span className="num text-muted">
                    考察周期：
                    {typeof activeModelCard?.target_definition === "string" && activeModelCard.target_definition
                      ? activeModelCard.target_definition
                      : activeModelCard?.target_horizon || `未来 ${horizonDays} 个交易日`}
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-nano sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">训练 / 考核时间段</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {trainWindowText} / {oosWindowText}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">原始数据缺失率</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {missingnessRate !== null ? `${(missingnessRate * 100).toFixed(2)}%` : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">概率偏差（越低越准）</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {calibrationEce !== null ? calibrationEce.toFixed(4) : "—"} /{" "}
                    {calibrationBrier !== null ? calibrationBrier.toFixed(4) : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">随机猜测基准</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {nullBaselineAuc !== null ? nullBaselineAuc.toFixed(3) : "0.500"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">95% 置信区间</div>
                  <div className="num mt-0.5 font-medium text-ink">{bootstrapCiText}</div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">校验结论</div>
                  <div className="num mt-0.5 font-semibold text-ink">
                    {activeQualityGate?.label_zh || gateMeta.label}
                  </div>
                </div>
              </div>
              {modelCardNotes.length > 0 ? (
                <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-nano text-muted">
                  <span className="font-medium text-inkSoft">使用边界说明：</span>
                  {modelCardNotes.map((lim, idx) => (
                    <span key={idx}>• {lim}</span>
                  ))}
                </div>
              ) : null}
            </div>
          </Card>

          {/* Row 2: Selected Symbol 15D Spacetime Workbench (7 cols) + Leaderboard & Feature Importance (5 cols) */}
          <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
            {/* Left 7 Cols: Interactive Single-Symbol Prediction & 15D Spacetime Projection */}
            <div className="space-y-3.5 xl:col-span-7">
              <Card>
                <CardHeader
                  title={
                    <div className="flex flex-wrap items-center gap-2">
                      <Sparkles className="h-4 w-4 text-accent" aria-hidden />
                      <span>
                        单标的校准概率与 15 日情景带 ·{" "}
                        <span className="num font-bold">{selectedSymbol}</span>
                      </span>
                      {activePred ? (
                        <Pill
                          tone={
                            activeQualityGate && !activeQualityGate.passed
                              ? "neutral"
                              : directionTone(activePred.direction)
                          }
                        >
                          {activeQualityGate && !activeQualityGate.passed
                            ? `${activePred.direction_label_zh || "研究参考"}（研究参考）`
                            : activePred.direction_label_zh || activePred.direction}
                        </Pill>
                      ) : null}
                    </div>
                  }
                  aside={
                    <form onSubmit={handleSearchSubmit} className="flex flex-col items-end gap-1">
                      <div className="flex items-center gap-1.5">
                        <div className="flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-panelSolid px-2.5">
                          <Search className="h-3.5 w-3.5 text-muted" aria-hidden />
                          <input
                            id="predictions-symbol-input"
                            value={symbolInput}
                            onChange={(e) => {
                              setSymbolInput(e.target.value);
                              if (inputError) setInputError(null);
                            }}
                            placeholder="NVDA / 0700.HK / BTC-USDT"
                            aria-label="输入预测标的代码"
                            className="num w-36 bg-transparent text-micro text-ink placeholder:text-mutedSoft focus:outline-none"
                          />
                        </div>
                        <Button type="submit" size="sm" variant="secondary">
                          推演
                        </Button>
                      </div>
                      {inputError ? (
                        <span className="text-nano text-negative">{inputError}</span>
                      ) : null}
                    </form>
                  }
                />

                {/* Quick Cross-Market Preset Chips */}
                <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 px-4 py-2 text-nano">
                  <span className="text-muted">跨市场快切：</span>
                  {["NVDA", "AAPL", "MSFT", "TSLA", "SPY", "0700.HK", "600519.SH", "BTC-USDT"].map((sym) => (
                    <button
                      key={sym}
                      type="button"
                      onClick={() => handleSelectSymbol(sym)}
                      className={clsx(
                        "num pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                        selectedSymbol === sym
                          ? "border-accent bg-accentSoft text-accentStrong"
                          : "border-line bg-panelSolid text-inkSoft hover:border-accent/40 hover:text-ink",
                      )}
                    >
                      {sym}
                    </button>
                  ))}
                </div>

                {detailLoading || !matchedDetail ? (
                  detailError ? (
                    <ErrorBlock
                      title={`${selectedSymbol} 概率推演加载失败`}
                      message={detailError}
                      onRetry={() => loadSymbolDetail(selectedSymbol, true)}
                    />
                  ) : (
                    <LoadingBlock label={`正在测算 ${selectedSymbol} 的历史校准概率与 15 日情景走廊…`} rows={5} />
                  )
                ) : (
                  <div className="space-y-3 border-t border-line px-4 py-3.5">
                    {/* Bidirectional Calibrated Probabilities — strictly gated by quality_gate (QPR-012) */}
                    {activePred && activeQualityGate?.passed === false ? (
                      <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3.5 py-3 text-micro text-inkSoft">
                        <div className="font-semibold text-ink">
                          样本外校准质量未达标，已隐藏方向概率结论
                        </div>
                        <p className="mt-1 text-nano text-muted">
                          {activeQualityGate.reason_zh ||
                            "当前标的或模型未通过 ROC-AUC ≥ 0.55 / BSS > 0 / 样本量门槛校验，避免以低区分度模型误导方向判断。"}
                        </p>
                      </div>
                    ) : activePred ? (
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                        <div className="glass-subcard p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="text-muted">{horizonDays}日先触目标概率</span>
                            <strong className="num text-[16px] text-up">
                              {activeUpProb !== null ? `${(activeUpProb * 100).toFixed(1)}%` : "—"}
                            </strong>
                          </div>
                          <MotionBar
                            percent={Math.round((activeUpProb ?? 0) * 100)}
                            trackClassName="mt-1.5 h-1.5 bg-line"
                            barClassName="bg-gradient-to-r from-[#26C9BF] to-[#2486EC]"
                          />
                          <div className="mt-1 text-nano text-muted">
                            目标涨幅 +
                            {activeAtrPct !== null ? (activeAtrPct * upAtrMult).toFixed(1) : "—"}%（
                            {upAtrMult.toFixed(1)}×近期波动）
                          </div>
                        </div>

                        <div className="glass-subcard p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="text-muted">{horizonDays}日先触止损概率</span>
                            <strong className="num text-[16px] text-down">
                              {activeDownProb !== null ? `${(activeDownProb * 100).toFixed(1)}%` : "—"}
                            </strong>
                          </div>
                          <MotionBar
                            percent={Math.round((activeDownProb ?? 0) * 100)}
                            trackClassName="mt-1.5 h-1.5 bg-line"
                            barClassName="bg-gradient-to-r from-[#F59E0B] to-[#C73249]"
                          />
                          <div className="mt-1 text-nano text-muted">
                            防守止损 -
                            {activeAtrPct !== null ? (activeAtrPct * downAtrMult).toFixed(1) : "—"}%（
                            {downAtrMult.toFixed(1)}×近期波动）
                          </div>
                        </div>

                        <div className="glass-subcard flex flex-col justify-between p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="inline-flex items-center gap-1 text-muted">
                              <span>多空概率净差</span>
                              <InfoTip text="净差 = 未来 10 日先触目标概率 − 先触止损概率，单位为百分点（pp），反映偏多还是偏防守倾向。" />
                            </span>
                            <strong
                              className={clsx(
                                "num text-[16px]",
                                (activeNetEdgePp ?? 0) > 4
                                  ? "text-up"
                                  : (activeNetEdgePp ?? 0) < -4
                                    ? "text-down"
                                    : "text-ink",
                              )}
                            >
                              {activeNetEdgePp !== null
                                ? `${activeNetEdgePp >= 0 ? "+" : ""}${activeNetEdgePp.toFixed(1)} pp`
                                : "—"}
                            </strong>
                          </div>
                          <div className="num text-micro font-medium text-inkSoft">
                            15 日历史相似情景区间：
                            {activeRetLow !== null && activeRetHigh !== null
                              ? `${activeRetLow >= 0 ? "+" : ""}${activeRetLow}% ~ ${activeRetHigh >= 0 ? "+" : ""}${activeRetHigh}%`
                              : "—"}
                          </div>
                          <div className="text-nano text-muted">
                            最新参考价 {fmtMoney(activePred.live_price ?? activePred.last_close, 2, ccy)}
                          </div>
                        </div>
                      </div>
                    ) : null}

                    {/* 15D Spacetime Cycle Projection Chart */}
                    <SpacetimeProjectionChart
                      projection={matchedDetail.spacetime_15d}
                      symbol={matchedDetail.symbol}
                      height={305}
                      qualityPassed={activeQualityGate?.passed !== false}
                    />

                    {/* Action Links to Cross-Verify with Deterministic Engines */}
                    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2.5 text-micro">
                      <span className="text-nano text-muted">
                        已收盘日线截止 {matchedDetail.data_cutoff_date || "—"} · 来源{" "}
                        {matchedDetail.source === "PRECOMPUTED_SNAPSHOT"
                          ? "预计算校准快照"
                          : "单标的收盘实时测算"}
                      </span>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={`/stock/${encodeURIComponent(matchedDetail.symbol)}`}
                          className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                        >
                          个股详情与支撑压力位
                          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                        </Link>
                        <Link
                          href={`/trend?symbol=${encodeURIComponent(matchedDetail.symbol)}`}
                          className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                        >
                          <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                          K 线走势结构核验
                        </Link>
                        <Link
                          href={`/predictions?view=report&symbol=${encodeURIComponent(matchedDetail.symbol)}`}
                          className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                        >
                          <BookOpenText className="h-3.5 w-3.5" aria-hidden />
                          AI 证据链研报
                        </Link>
                      </div>
                    </div>
                  </div>
                )}
              </Card>
            </div>

            {/* Right 5 Cols: Multi-Symbol Calibrated Leaderboard + Feature Importance */}
            <div className="space-y-3.5 xl:col-span-5">
              <Card>
                <CardHeader
                  title={
                    <span className="inline-flex flex-wrap items-center gap-1.5">
                      <span>多标的 5 年概率观察榜</span>
                      {activeSnapshotMeta ? (
                        <Pill tone={activeSnapshotMeta.is_stale ? "caution" : "neutral"}>
                          {activeSnapshotMeta.status_label_zh || "快照状态"}
                        </Pill>
                      ) : null}
                    </span>
                  }
                  description={
                    radar?.generated_at
                      ? `快照生成于 ${formatDateTime(radar.generated_at)}${
                          radar.data_cutoff_date ? ` · 日线截止 ${radar.data_cutoff_date}` : ""
                        }${
                          finiteNum(activeSnapshotMeta?.age_hours) !== null
                            ? ` · 距今 ${safeFixed(activeSnapshotMeta?.age_hours, 1)}h`
                            : ""
                        }`
                      : "按多空概率净差排序，点击任意标的同步查看左侧 15 日情景带"
                  }
                  aside={
                    <SegmentedTabs
                      ariaLabel="筛选预测方向"
                      size="xs"
                      value={dirFilter}
                      onChange={setDirFilter}
                      items={[
                        { id: "all", label: "全部" },
                        { id: "bull", label: "偏多" },
                        { id: "bear", label: "防守" },
                        { id: "neutral", label: "震荡" },
                      ]}
                    />
                  }
                />

                {radarLoading ? (
                  <LoadingBlock label="正在读取多标的 5 年概率观察榜…" rows={4} />
                ) : radarError ? (
                  <ErrorBlock title="观察榜读取失败" message={radarError} onRetry={() => loadRadar(true)} />
                ) : !radar?.available || radarItems.length === 0 ? (
                  <EmptyBlock
                    title="尚未生成全市场 5 年预计算快照"
                    description={
                      radar?.reason ||
                      (canAccessPrivate
                        ? "左侧已自动为您实时计算单标的推演；点击下方按钮或切回「五维量化体检」直接扫描全市场。"
                        : "当前实例尚未缓存多标的历史快照，您可直接切换到「五维量化体检」免登录扫描全市场，或在左侧输入任意代码实时推演。")
                    }
                    action={
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => handleTabChange("quant")}
                          icon={<Compass className="h-3.5 w-3.5" aria-hidden />}
                        >
                          切回五维量化体检
                        </Button>
                        {canAccessPrivate ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            loading={training}
                            onClick={handleTrainSnapshot}
                            icon={<Cpu className="h-3.5 w-3.5" aria-hidden />}
                          >
                            立即生成 5 年快照
                          </Button>
                        ) : null}
                      </div>
                    }
                  />
                ) : (
                  <MotionPanel panelKey={dirFilter}>
                    {filteredItems.length === 0 ? (
                      <EmptyBlock
                        title="当前筛选下无匹配标的"
                        description="可切回「全部」查看完整观察列表。"
                      />
                    ) : (
                      <TableWrap>
                        <thead>
                          <tr>
                            <Th>标的</Th>
                            <Th align="right">上涨 / 回撤</Th>
                            <Th align="right">概率净差</Th>
                            <Th align="right">倾向</Th>
                          </tr>
                        </thead>
                        <tbody>
                          {filteredItems.map((item) => {
                            const active = item.symbol === selectedSymbol;
                            const upP = finiteNum(item.up_probability);
                            const dnP = finiteNum(item.down_probability);
                            const edgePp =
                              finiteNum(item.net_edge_pp) ??
                              (finiteNum(item.net_edge) !== null ? (item.net_edge as number) * 100 : null);
                            return (
                              <tr
                                key={item.symbol}
                                onClick={() => handleSelectSymbol(item.symbol)}
                                className={clsx(
                                  "cursor-pointer transition-colors duration-fast",
                                  active ? "bg-accentSoft/60" : "hover:bg-panelAlt",
                                )}
                              >
                                <Td>
                                  <div className="flex items-center gap-1.5">
                                    <span className="num font-bold text-ink">{item.symbol}</span>
                                    <span className="text-nano text-muted">
                                      {POPULAR_SYMBOLS.find((p) => p.symbol === item.symbol)?.name.split(" ")[0] ||
                                        item.sector ||
                                        ""}
                                    </span>
                                  </div>
                                </Td>
                                <Td align="right" className="num text-micro">
                                  <span className="font-semibold text-up">
                                    {upP !== null ? `${(upP * 100).toFixed(0)}%` : "—"}
                                  </span>
                                  {" / "}
                                  <span className="text-down">
                                    {dnP !== null ? `${(dnP * 100).toFixed(0)}%` : "—"}
                                  </span>
                                </Td>
                                <Td
                                  align="right"
                                  className={clsx(
                                    "num font-semibold",
                                    (edgePp ?? 0) > 4
                                      ? "text-up"
                                      : (edgePp ?? 0) < -4
                                        ? "text-down"
                                        : "text-inkSoft",
                                  )}
                                >
                                  {edgePp !== null ? `${edgePp >= 0 ? "+" : ""}${edgePp.toFixed(1)} pp` : "—"}
                                </Td>
                                <Td align="right">
                                  <Pill
                                    tone={
                                      radar?.quality_gate && !radar.quality_gate.passed
                                        ? "neutral"
                                        : directionTone(item.direction)
                                    }
                                  >
                                    {item.direction_label_zh || item.direction}
                                  </Pill>
                                </Td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </TableWrap>
                    )}
                  </MotionPanel>
                )}
              </Card>

              {/* Top-10 Core Signal Factor Contributions */}
              <Card>
                <CardHeader
                  title="核心判断因子贡献榜（前 10 项）"
                  description="展示本次历史概率测算中权重最高的量价、趋势与大盘宏观因子。"
                />
                {activeImportance.length === 0 ? (
                  <EmptyBlock
                    title="暂无因子权重拆解"
                    description="生成 5 年概率快照后将展示前 10 项核心驱动因子。"
                  />
                ) : (
                  <div className="space-y-2 border-t border-line px-4 py-3">
                    {activeImportance.slice(0, 10).map((f) => {
                      const imp = finiteNum(f.importance_pct) ?? 0;
                      return (
                        <div key={f.feature}>
                          <div className="flex items-center justify-between text-micro">
                            <span className="font-medium text-inkSoft">
                              {FEATURE_LABELS_ZH[f.feature] || f.feature}
                            </span>
                            <span className="num font-semibold text-ink">{imp.toFixed(1)}%</span>
                          </div>
                          <MotionBar
                            percent={Math.min(100, Math.max(4, imp * 3))}
                            trackClassName="mt-1 h-1.5 bg-line/75"
                            barClassName="bg-gradient-to-r from-[#45B9F5] to-[#2474E9]"
                          />
                        </div>
                      );
                    })}
                  </div>
                )}
              </Card>
            </div>
          </div>

          {/* Progressive Disclosure: Advanced Orderflow Factor Gain Verification */}
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
              <div>
                <div className="text-body font-semibold text-ink">
                  进阶模型诊断：资金流因子增益对比
                </div>
                <div className="text-micro text-muted">
                  对比纯量价基础版与叠加资金流增强版在历史独立考核窗口上的真实胜率差异（默认折叠以保持界面清爽）。
                </div>
              </div>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setAblationOpen((v) => !v)}
                aria-expanded={ablationOpen}
              >
                {ablationOpen ? "收起进阶诊断" : "展开进阶诊断"}
              </Button>
            </div>
            <Collapsible open={ablationOpen}>
              <div className="border-t border-line p-3">
                <OrderflowAblationCard />
              </div>
            </Collapsible>
          </Card>
        </div>
    </div>
  );
}
