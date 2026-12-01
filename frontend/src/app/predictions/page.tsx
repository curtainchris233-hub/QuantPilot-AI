"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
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
  Rocket,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  fetchPredictionsRadar,
  fetchSymbolPrediction,
  triggerPredictionsTraining,
  type ModelCardData,
  type ModelCardWindowObj,
  type PredictionRadarItem,
  type PredictionsRadarResponse,
  type SymbolPredictionResponse,
} from "@/lib/api";
import { guardSymbolIdentity } from "@/lib/queryClient";
import {
  POPULAR_SYMBOLS,
  getLastSymbol,
  inferCurrencyFromSymbol,
  isValidNavigableSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
import { useViewer } from "@/lib/viewer";
import { QuantAnalysisWorkbenchPanel } from "@/components/QuantAnalysisWorkbenchPanel";
import { SpacetimeProjectionChart } from "@/components/SpacetimeProjectionChart";
import { OrderflowAblationCard } from "@/components/OrderflowAblationCard";
import { InfoTip, MotionBar, MotionPanel, useToast } from "@/components/motion";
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
  type PillTone,
} from "@/components/ui";

type WorkbenchTab = "quant" | "ml_5y";
type DirectionFilter = "all" | "bull" | "bear" | "neutral";

const FEATURE_LABELS_ZH: Record<string, string> = {
  ret_1d: "1日动量收益",
  ret_3d: "3日短线动量",
  ret_5d: "5日波段动量",
  ret_10d: "10日趋势动量",
  ret_20d: "20日中期动量",
  ret_60d: "60日季度动量",
  dist_ma20_pct: "偏离 MA20 百分比",
  dist_ma60_pct: "偏离 MA60 百分比",
  rsi_14_norm: "RSI-14 强弱分位",
  macd_hist_pct: "价格归一 MACD 柱%",
  bb_width_pct: "布林带开口宽度%",
  bb_pos: "布林带通道位置",
  adx_14_norm: "ADX-14 趋势强度",
  stoch_k_norm: "Stoch-K 随机摆动",
  atr_pct_14: "14日归一化 ATR%",
  vol_ratio_5_20: "5/20日量能比",
  obv_slope_20d: "20日 OBV 能量潮斜率",
  range_pos_60d: "60日区间分位",
  rel_alpha_5d: "5日相对基准超额",
  rel_alpha_20d: "20日相对基准超额",
  macro_bench_ret_20d: "大盘基准 20日趋势",
  macro_bench_above_ma50: "大盘站上 MA50 状态",
  macro_vix_level_norm: "VIX 恐慌水位偏离",
  macro_vix_term_ratio: "VIX / VIX3M 期限比",
  of_clv_delta_z_20d: "20日单根净 Delta Z",
  of_cvd_drift_z_5d: "5日累计 CVD 漂移 Z",
  of_absorption_10d: "10日价量背离吸收度",
  of_vol_imbalance_5d: "5日主动买卖失衡度",
};

function finiteNum(val: unknown): number | null {
  return typeof val === "number" && Number.isFinite(val) ? val : null;
}

function safeFixed(val: unknown, digits = 2, fallback = "—"): string {
  const n = finiteNum(val);
  return n === null ? fallback : n.toFixed(digits);
}

function safeLocale(val: unknown, fallback = "—"): string {
  const n = finiteNum(val);
  return n === null ? fallback : n.toLocaleString("en-US");
}

/**
 * Safely render backend ModelCard train_window / oos_window which may be either a plain string
 * or a structured ModelCardWindow object ({ start_date, end_date, sample_count, embargo_days }).
 * Prevents Minified React Error #31 ("Objects are not valid as a React child").
 */
function formatModelCardWindow(
  win: string | ModelCardWindowObj | null | undefined,
  fallback: string,
): string {
  if (!win) return fallback;
  if (typeof win === "string") return win.trim() || fallback;
  if (typeof win === "object") {
    const start = typeof win.start_date === "string" && win.start_date.trim() ? win.start_date.trim() : null;
    const end = typeof win.end_date === "string" && win.end_date.trim() ? win.end_date.trim() : null;
    const sampleCount = finiteNum(win.sample_count);
    const embargoDays = finiteNum(win.embargo_days);
    if (start && end) {
      return sampleCount && sampleCount > 0
        ? `${start} ~ ${end} (${sampleCount.toLocaleString("en-US")})`
        : `${start} ~ ${end}`;
    }
    if (sampleCount && sampleCount > 0) {
      return embargoDays != null
        ? `${sampleCount.toLocaleString("en-US")} 样本 · ${embargoDays}日隔离`
        : `${sampleCount.toLocaleString("en-US")} 样本`;
    }
    if (embargoDays != null) {
      return `${fallback} (${embargoDays}日隔离)`;
    }
  }
  return fallback;
}

function directionTone(dir?: string): PillTone {
  if (dir === "BULLISH_SWING") return "positive";
  if (dir === "BEARISH_RISK") return "negative";
  if (dir === "CAUTIOUS_HOLD") return "caution";
  return "neutral";
}

function qualityGateTone(status?: string, passed?: boolean): PillTone {
  if (passed) return "positive";
  if (status === "WEAK_EDGE") return "caution";
  if (status === "FAILED_VALIDATION") return "negative";
  return "neutral";
}

function PredictionsWorkbenchInner() {
  const { toast } = useToast();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { canAccessPrivate } = useViewer();
  const querySym = searchParams.get("symbol")?.trim() || "";
  const queryTab = searchParams.get("tab")?.trim() || "";

  const [activeTab, setActiveTab] = useState<WorkbenchTab>(() =>
    queryTab === "ml_5y" ? "ml_5y" : "quant",
  );

  const [selectedSymbol, setSelectedSymbol] = useState<string>(() => {
    if (querySym) {
      const check = isValidNavigableSymbol(querySym);
      if (check.valid) return check.normalized;
    }
    return getLastSymbol("NVDA");
  });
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

  const syncUrlParams = useCallback(
    (next: { symbol?: string; tab?: WorkbenchTab }) => {
      const params = new URLSearchParams(searchParams.toString());
      let changed = false;
      if (next.symbol) {
        const curSym = params.get("symbol")?.trim().toUpperCase() || "";
        if (curSym !== next.symbol.toUpperCase()) {
          params.set("symbol", next.symbol);
          changed = true;
        }
      }
      if (next.tab) {
        const curTab = params.get("tab")?.trim() || "";
        if (curTab !== next.tab) {
          params.set("tab", next.tab);
          changed = true;
        }
      }
      if (!changed) return;
      router.replace(`/predictions?${params.toString()}`, { scroll: false });
    },
    [router, searchParams],
  );

  const handleTabChange = (nextTab: WorkbenchTab) => {
    setActiveTab(nextTab);
    syncUrlParams({ tab: nextTab });
  };

  useEffect(() => {
    if (queryTab === "ml_5y" && activeTab !== "ml_5y") {
      setActiveTab("ml_5y");
    } else if (queryTab === "quant" && activeTab !== "quant") {
      setActiveTab("quant");
    }
  }, [queryTab, activeTab]);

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
    if (activeTab !== "ml_5y") return;
    if (!radarFetchedRef.current) {
      void loadRadar(true);
    }
    return () => {
      detailAbortRef.current?.abort();
    };
  }, [activeTab, loadRadar]);

  useEffect(() => {
    if (!querySym) return;
    const check = isValidNavigableSymbol(querySym);
    if (!check.valid) {
      setInputError(check.reason || null);
      return;
    }
    setInputError(null);
    if (check.normalized !== selectedSymbol) {
      setSelectedSymbol(check.normalized);
      setSymbolInput(check.normalized);
    }
  }, [querySym, selectedSymbol]);

  useEffect(() => {
    if (activeTab !== "ml_5y") return;
    void loadSymbolDetail(selectedSymbol, true);
  }, [activeTab, selectedSymbol, loadSymbolDetail]);

  const handleSelectSymbol = (sym: string) => {
    const check = isValidNavigableSymbol(sym);
    if (!check.valid) {
      setInputError(check.reason || null);
      return;
    }
    setInputError(null);
    setSelectedSymbol(check.normalized);
    setSymbolInput(check.normalized);
    rememberSymbolGlobal(check.normalized);
    syncUrlParams({ symbol: check.normalized });
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const check = isValidNavigableSymbol(symbolInput);
    if (!check.valid) {
      setInputError(check.reason || "请输入有效股票或加密资产代码");
      return;
    }
    setInputError(null);
    setSelectedSymbol(check.normalized);
    setSymbolInput(check.normalized);
    rememberSymbolGlobal(check.normalized);
    syncUrlParams({ symbol: check.normalized });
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

  return (
    <div className="space-y-3.5">
      <PageHead
        title="量化分析与 AI 推演中心"
        subtitle={
          activeTab === "quant"
            ? "融合跨市场六维量化体检、36 种 K 线形态、2 年 NEXT_OPEN 信号实证胜率，一键将量化结论冻结为策略投入自动影子虚拟盘。"
            : `基于 5 年长面板因果特征、已收盘日线 NEXT_OPEN 三重屏障标注（+${upAtrMult.toFixed(1)}×ATR / -${downAtrMult.toFixed(1)}×ATR）与 Platt 校准 LightGBM，融合非重叠 KNN-5 历史相似形态与 15 日情景区间。`
        }
        action={
          activeTab === "quant" ? (
            <div className="flex flex-wrap items-center gap-2">
              <Link
                href="/trading"
                className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-panelSolid px-3 text-micro font-medium text-inkSoft transition-colors hover:border-accent/50 hover:text-ink"
              >
                <Rocket className="h-3.5 w-3.5 text-accent" aria-hidden />
                查看自动影子盘
              </Link>
              <Link
                href="/strategy?tab=copilot"
                className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-accent/40 bg-accentSoft px-3 text-micro font-semibold text-accentStrong transition-colors hover:bg-accentSoft/80"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden />
                AI 写策略
              </Link>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                loading={reanchoring}
                onClick={handleRefreshReanchor}
                icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              >
                现价毫秒重锚定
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
                {canAccessPrivate ? "生成/刷新 5Y 校准快照" : "登录刷新 5Y 快照"}
              </Button>
            </div>
          )
        }
      />

      {/* Primary Mode Switcher: Production Quant Analysis (Default) vs 5Y Calibrated ML */}
      <div className="flex flex-wrap items-center justify-between gap-2" data-testid="predictions-mode-tabs">
        <SegmentedTabs
          ariaLabel="切换量化分析与 AI 推演模式"
          value={activeTab}
          onChange={handleTabChange}
          items={[
            {
              id: "quant",
              label: "实战量化分析 & 一键落地影子盘",
              icon: <Compass className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "ml_5y",
              label: "5Y 校准 ML 概率 & 15 日时空情景带",
              icon: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
            },
          ]}
        />
        <span className="text-nano text-muted">
          当前跟踪标的：<strong className="num text-ink">{selectedSymbol}</strong>（双视角自动同步）
        </span>
      </div>

      {activeTab === "quant" ? (
        <QuantAnalysisWorkbenchPanel
          selectedSymbol={selectedSymbol}
          onSelectSymbol={handleSelectSymbol}
        />
      ) : (
        <div className="space-y-3.5" data-testid="ml-5y-workbench">
          {/* Mandatory Probabilistic Honesty Banner */}
          <Notice tone="info" title="概率校准推演声明（严格零未来函数 · 仅基于已闭合日线）">
            <span className="text-micro">
              {radar?.disclaimer ||
                matchedDetail?.disclaimer ||
                "本页所有上涨/回撤概率均在已收盘日线与时间序列隔离带（Purged Embargo = 11 交易日）下经 Platt Sigmoid 校准评估，仅反映历史相似量价结构下的条件概率分布，绝不构成确定性涨跌承诺或自动下单指令。"}
            </span>
          </Notice>

          {/* OOS Quality Gate & Formal-Signal Block Warning Banner (WEAK_EDGE / FAILED_VALIDATION) */}
          {formalSignalBlocked ? (
            <Notice
              tone={gateStatus === "FAILED_VALIDATION" ? "danger" : "warn"}
              title={`模型质量闸门拦截（${gateStatus || activeQualityGate?.label_zh || "WEAK_EDGE"}）· 已禁止进入正式 L1/L2 信号与实盘链路`}
            >
              <div className="flex flex-wrap items-center gap-2 text-micro">
                <ShieldAlert className="h-4 w-4 shrink-0 text-caution" aria-hidden />
                <Pill tone={gateStatus === "FAILED_VALIDATION" ? "negative" : "caution"}>
                  {gateStatus || "WEAK_EDGE"} · formal_signal_eligible = false
                </Pill>
                <span>
                  {activeQualityGate?.reason_zh ||
                    "当前样本外区分度（ROC-AUC ≤ 0.52）或概率校准误差（ECE / Brier）未达正式信号准入阈值，模型输出强制降级为纯研究参考，严禁生成正式交易信号。"}
                </span>
              </div>
            </Notice>
          ) : null}

          {/* Row 1: Out-of-Sample Purged Scorecard & Standardized ModelCard */}
          <Card>
            <CardHeader
              className="!px-3.5 !pb-2 !pt-2.5"
              title={
                <span className="inline-flex flex-wrap items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                  <span>样本外（OOS）真实校准记分卡 & 列式数据湖</span>
                  <InfoTip text="训练集与样本外验证集之间强制留出 11 个交易日隔离带（Embargo），彻底杜绝 10 日三重屏障标签跨越边界泄漏；仅当 OOS ROC-AUC > 0.52 且 Brier < 0.25 时标记通过质量闸门。" />
                  {activeQualityGate ? (
                    <Pill tone={qualityGateTone(activeQualityGate.status, activeQualityGate.passed)}>
                      {activeQualityGate.label_zh || activeQualityGate.status || "质量评估"}
                    </Pill>
                  ) : null}
                  {formalSignalBlocked ? (
                    <Pill tone="negative">禁止正式信号 (WEAK_EDGE / FAILED_VALIDATION)</Pill>
                  ) : formalSignalEligible === true ? (
                    <Pill tone="positive">通过质量闸门 · 允许信号融合</Pill>
                  ) : null}
                </span>
              }
              aside={
                <div className="flex flex-wrap items-center gap-1.5 text-nano">
                  <Pill tone="accent">
                    {radar?.model_version || matchedDetail?.model_version || "lgbm_calibrated_5y_v4.5"}
                  </Pill>
                  {radar?.parquet_lake?.available ? (
                    <span className="inline-flex items-center gap-1 rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-inkSoft">
                      <Database className="h-3 w-3 text-accent" aria-hidden />
                      Parquet {safeLocale(radar.parquet_lake.rows, "0")} 行
                    </span>
                  ) : null}
                </div>
              }
            />
            <div className="grid grid-cols-2 gap-px border-t border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
              <Metric
                label="做多样本外 ROC-AUC"
                value={
                  finiteNum(activeScorecard?.long_roc_auc) !== null
                    ? fmtNumber(activeScorecard?.long_roc_auc as number, 3)
                    : "—"
                }
                sub={
                  finiteNum(activeScorecard?.long_brier_score) !== null
                    ? `Brier 校准误差 ${safeFixed(activeScorecard?.long_brier_score, 4)}（阈值 >0.520）`
                    : "待生成全池快照"
                }
                tone={
                  finiteNum(activeScorecard?.long_roc_auc) !== null
                    ? (activeScorecard?.long_roc_auc as number) > 0.52
                      ? "positive"
                      : "negative"
                    : "neutral"
                }
              />
              <Metric
                label="回撤防守 ROC-AUC"
                value={
                  finiteNum(activeScorecard?.short_roc_auc) !== null
                    ? fmtNumber(activeScorecard?.short_roc_auc as number, 3)
                    : "—"
                }
                sub={
                  finiteNum(activeScorecard?.short_brier_score) !== null
                    ? `Brier 校准误差 ${safeFixed(activeScorecard?.short_brier_score, 4)}`
                    : "双向三重屏障独立建模"
                }
              />
              <Metric
                label="高确信样本外命中率"
                value={
                  finiteNum(activeScorecard?.top_conviction_hit_rate_pct) !== null
                    ? `${safeFixed(activeScorecard?.top_conviction_hit_rate_pct, 1)}%`
                    : "—"
                }
                sub={
                  activeScorecard
                    ? `基准自然胜率 ${safeFixed(activeScorecard.base_long_rate_pct, 1)}%（Top 样本 ${activeScorecard.top_conviction_count ?? 0} 笔）`
                    : "前 20% 高概率分位实测"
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
                label="样本规模 / 隔离带"
                value={
                  activeScorecard
                    ? `${safeLocale(activeScorecard.train_samples, "0")} / ${safeLocale(activeScorecard.oos_samples, "0")}`
                    : "—"
                }
                sub={`训练 / OOS · 隔离带 ${activeScorecard?.embargo_days ?? 11} 日`}
              />
            </div>

            {/* Standardized ModelCard Disclosure Strip (100% React Error #31 Safe!) */}
            <div className="border-t border-line bg-panelAlt/40 px-4 py-3" data-testid="ml-model-card-strip">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-ink">
                  <FileCheck2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                  标准化模型透明度卡片（ModelCard）
                </span>
                <div className="flex flex-wrap items-center gap-1.5 text-nano">
                  <Pill tone={formalSignalBlocked ? "negative" : "positive"}>
                    {formalSignalBlocked ? "正式信号状态：已拦截" : "正式信号状态：可融合"}
                  </Pill>
                  <span className="num text-muted">
                    目标窗口：
                    {typeof activeModelCard?.target_definition === "string" && activeModelCard.target_definition
                      ? activeModelCard.target_definition
                      : activeModelCard?.target_horizon || `${horizonDays}D Triple-Barrier`}
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-nano sm:grid-cols-3 lg:grid-cols-6">
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">训练 / OOS 区间</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {trainWindowText} / {oosWindowText}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">缺失率 (Missingness)</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {missingnessRate !== null ? `${(missingnessRate * 100).toFixed(2)}%` : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">校准 ECE / Brier</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {calibrationEce !== null ? calibrationEce.toFixed(4) : "—"} /{" "}
                    {calibrationBrier !== null ? calibrationBrier.toFixed(4) : "—"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">零假设基准 AUC</div>
                  <div className="num mt-0.5 font-medium text-ink">
                    {nullBaselineAuc !== null ? nullBaselineAuc.toFixed(3) : "0.500"}
                  </div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">Bootstrap 95% CI</div>
                  <div className="num mt-0.5 font-medium text-ink">{bootstrapCiText}</div>
                </div>
                <div className="rounded-control border border-line bg-panelSolid px-2.5 py-1.5">
                  <div className="text-muted">闸门裁决</div>
                  <div className="num mt-0.5 font-semibold text-ink">
                    {gateStatus || activeQualityGate?.label_zh || "PENDING"}
                  </div>
                </div>
              </div>
              {modelCardNotes.length > 0 ? (
                <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-nano text-muted">
                  <span className="font-medium text-inkSoft">已知局限性与口径：</span>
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
                        单标校准概率 & 15 日历史相似情景带 ·{" "}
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
                        <span className="text-[11px] text-negative">{inputError}</span>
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
                      title={`${selectedSymbol} 预测加载失败`}
                      message={detailError}
                      onRetry={() => loadSymbolDetail(selectedSymbol, true)}
                    />
                  ) : (
                    <LoadingBlock label={`正在计算 ${selectedSymbol} 的因果校准概率与 15 日情景走廊…`} rows={5} />
                  )
                ) : (
                  <div className="space-y-3 border-t border-line px-4 py-3.5">
                    {/* Bidirectional Calibrated Probabilities */}
                    {activePred ? (
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                        <div className="glass-subcard p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="text-muted">{horizonDays}日先触上轨概率</span>
                            <strong className="num text-[16px] text-positive">
                              {activeUpProb !== null ? `${(activeUpProb * 100).toFixed(1)}%` : "—"}
                            </strong>
                          </div>
                          <MotionBar
                            percent={Math.round((activeUpProb ?? 0) * 100)}
                            trackClassName="mt-1.5 h-1.5 bg-line"
                            barClassName="bg-gradient-to-r from-[#26C9BF] to-[#13834F]"
                          />
                          <div className="mt-1 text-[10.5px] text-muted">
                            止盈屏障 +
                            {activeAtrPct !== null ? (activeAtrPct * upAtrMult).toFixed(1) : "—"}%（
                            {upAtrMult.toFixed(1)}×ATR）
                          </div>
                        </div>

                        <div className="glass-subcard p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="text-muted">{horizonDays}日先触止损概率</span>
                            <strong className="num text-[16px] text-negative">
                              {activeDownProb !== null ? `${(activeDownProb * 100).toFixed(1)}%` : "—"}
                            </strong>
                          </div>
                          <MotionBar
                            percent={Math.round((activeDownProb ?? 0) * 100)}
                            trackClassName="mt-1.5 h-1.5 bg-line"
                            barClassName="bg-gradient-to-r from-[#F59E0B] to-[#C73249]"
                          />
                          <div className="mt-1 text-[10.5px] text-muted">
                            防守下轨 -
                            {activeAtrPct !== null ? (activeAtrPct * downAtrMult).toFixed(1) : "—"}%（
                            {downAtrMult.toFixed(1)}×ATR · 双触止损优先）
                          </div>
                        </div>

                        <div className="glass-subcard flex flex-col justify-between p-3">
                          <div className="flex items-center justify-between text-micro">
                            <span className="inline-flex items-center gap-1 text-muted">
                              <span>多空概率净差</span>
                              <InfoTip text="净差 = 10日先触上轨概率 − 10日先触止损概率，单位为百分点（pp），衡量概率差而非预期涨跌幅。" />
                            </span>
                            <strong
                              className={clsx(
                                "num text-[16px]",
                                (activeNetEdgePp ?? 0) > 4
                                  ? "text-positive"
                                  : (activeNetEdgePp ?? 0) < -4
                                    ? "text-negative"
                                    : "text-ink",
                              )}
                            >
                              {activeNetEdgePp !== null
                                ? `${activeNetEdgePp >= 0 ? "+" : ""}${activeNetEdgePp.toFixed(1)} pp`
                                : "—"}
                            </strong>
                          </div>
                          <div className="num text-micro font-medium text-inkSoft">
                            15日历史相似情景区间（非{horizonDays}日期望收益）：
                            {activeRetLow !== null && activeRetHigh !== null
                              ? `${activeRetLow >= 0 ? "+" : ""}${activeRetLow}% ~ ${activeRetHigh >= 0 ? "+" : ""}${activeRetHigh}%`
                              : "—"}
                          </div>
                          <div className="text-[10.5px] text-muted">
                            最新锚价 {fmtMoney(activePred.live_price ?? activePred.last_close, 2, ccy)}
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
                        已闭合日线截止 {matchedDetail.data_cutoff_date || "—"} · 来源{" "}
                        {matchedDetail.source === "PRECOMPUTED_SNAPSHOT"
                          ? "预计算校准快照 (<50ms)"
                          : "单标的已收盘因果推演"}
                      </span>
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={`/stock/${encodeURIComponent(matchedDetail.symbol)}`}
                          className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                        >
                          个股详情 & S/R 锚点
                          <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                        </Link>
                        <Link
                          href={`/trend?symbol=${encodeURIComponent(matchedDetail.symbol)}`}
                          className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                        >
                          <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                          缠论结构核验
                        </Link>
                        <Link
                          href={`/research?symbol=${encodeURIComponent(matchedDetail.symbol)}`}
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
                      <span>多标的 5Y 校准概率观察榜</span>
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
                      : "按多空概率净差（百分点 pp）排序，点击任意行切换左侧 15 日情景带"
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
                  <LoadingBlock label="正在读取预计算 5Y 校准雷达…" rows={4} />
                ) : radarError ? (
                  <ErrorBlock title="雷达读取失败" message={radarError} onRetry={() => loadRadar(true)} />
                ) : !radar?.available || radarItems.length === 0 ? (
                  <EmptyBlock
                    title="尚未生成全市场 5Y 预计算快照"
                    description={
                      radar?.reason ||
                      (canAccessPrivate
                        ? "左侧已自动为您实时计算单标的推演；点击下方按钮或切回「实战量化分析」直接开展跨市场扫描。"
                        : "当前云端实例尚未缓存多标的 ML 快照，您可直接使用「实战量化分析」页签免登录扫全市场，或在左侧输入任意代码实时推演。")
                    }
                    action={
                      <div className="flex flex-wrap items-center justify-center gap-2">
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => handleTabChange("quant")}
                          icon={<Compass className="h-3.5 w-3.5" aria-hidden />}
                        >
                          切回实战量化雷达
                        </Button>
                        {canAccessPrivate ? (
                          <Button
                            size="sm"
                            variant="secondary"
                            loading={training}
                            onClick={handleTrainSnapshot}
                            icon={<Cpu className="h-3.5 w-3.5" aria-hidden />}
                          >
                            立即生成 5Y 快照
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
                        description="可切回「全部」查看完整横截面校准分布。"
                      />
                    ) : (
                      <TableWrap>
                        <thead>
                          <tr>
                            <Th>标的</Th>
                            <Th align="right">上行 / 回撤</Th>
                            <Th align="right">净差 (pp)</Th>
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
                                    <span className="text-[10px] text-muted">
                                      {POPULAR_SYMBOLS.find((p) => p.symbol === item.symbol)?.name.split(" ")[0] ||
                                        item.sector ||
                                        ""}
                                    </span>
                                  </div>
                                </Td>
                                <Td align="right" className="num text-micro">
                                  <span className="font-semibold text-positive">
                                    {upP !== null ? `${(upP * 100).toFixed(0)}%` : "—"}
                                  </span>
                                  {" / "}
                                  <span className="text-negative">
                                    {dnP !== null ? `${(dnP * 100).toFixed(0)}%` : "—"}
                                  </span>
                                </Td>
                                <Td
                                  align="right"
                                  className={clsx(
                                    "num font-semibold",
                                    (edgePp ?? 0) > 4
                                      ? "text-positive"
                                      : (edgePp ?? 0) < -4
                                        ? "text-negative"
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

              {/* Top-10 Causal Feature Importance */}
              <Card>
                <CardHeader
                  title="LightGBM 核心因果特征贡献度 (Top 10)"
                  description="综合双向模型的分裂增益占比，透明披露驱动概率排序的主导量价与宏观因子。"
                />
                {activeImportance.length === 0 ? (
                  <EmptyBlock
                    title="暂无特征贡献拆解"
                    description="完成模型训练后将展示 Top 10 因子权重。"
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
                              <code className="ml-1.5 font-mono text-[10px] text-muted">{f.feature}</code>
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

          {/* v3.7 Purged OOS Orderflow Feature Ablation Scorecard */}
          <OrderflowAblationCard />
        </div>
      )}
    </div>
  );
}

export default function PredictionsPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化量化分析与 AI 推演工作台…" rows={5} />}>
      <PredictionsWorkbenchInner />
    </Suspense>
  );
}
