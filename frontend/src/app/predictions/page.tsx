"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  ArrowUpRight,
  BookOpenText,
  Cpu,
  Database,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  fetchPredictionsRadar,
  fetchSymbolPrediction,
  triggerPredictionsTraining,
  type PredictionRadarItem,
  type PredictionsRadarResponse,
  type SymbolPredictionResponse,
} from "@/lib/api";
import {
  POPULAR_SYMBOLS,
  getLastSymbol,
  inferCurrencyFromSymbol,
  normalizeSymbolInput,
  rememberSymbolGlobal,
} from "@/lib/format";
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

function directionTone(dir?: string): PillTone {
  if (dir === "BULLISH_SWING") return "positive";
  if (dir === "BEARISH_RISK") return "negative";
  if (dir === "CAUTIOUS_HOLD") return "caution";
  return "neutral";
}

function PredictionsWorkbenchInner() {
  const { toast } = useToast();
  const searchParams = useSearchParams();
  const querySym = searchParams.get("symbol")?.trim() || "";

  const [selectedSymbol, setSelectedSymbol] = useState<string>(() =>
    querySym ? normalizeSymbolInput(querySym) : getLastSymbol("NVDA"),
  );
  const [symbolInput, setSymbolInput] = useState<string>(selectedSymbol);
  const [dirFilter, setDirFilter] = useState<DirectionFilter>("all");

  const [radar, setRadar] = useState<PredictionsRadarResponse | null>(null);
  const [radarLoading, setRadarLoading] = useState(true);
  const [radarError, setRadarError] = useState<string | null>(null);

  const [detail, setDetail] = useState<SymbolPredictionResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(true);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [training, setTraining] = useState(false);
  const [reanchoring, setReanchoring] = useState(false);

  const loadRadar = useCallback(async (reanchor = true) => {
    setRadarError(null);
    try {
      const snap = await fetchPredictionsRadar(reanchor);
      setRadar(snap);
    } catch (e) {
      setRadarError((e as ApiError)?.message || "读取 5Y 预测雷达快照失败");
    } finally {
      setRadarLoading(false);
    }
  }, []);

  const loadSymbolDetail = useCallback(async (sym: string, reanchor = true) => {
    const clean = normalizeSymbolInput(sym);
    if (!clean) return;
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await fetchSymbolPrediction(clean, reanchor);
      setDetail(res);
      rememberSymbolGlobal(res.symbol || clean);
    } catch (e) {
      setDetailError((e as ApiError)?.message || `拉取 ${clean} 时空推演失败`);
    } finally {
      setDetailLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRadar(true);
  }, [loadRadar]);

  useEffect(() => {
    if (querySym) {
      const clean = normalizeSymbolInput(querySym);
      if (clean && clean !== selectedSymbol) {
        setSelectedSymbol(clean);
        setSymbolInput(clean);
      }
    }
  }, [querySym, selectedSymbol]);

  useEffect(() => {
    void loadSymbolDetail(selectedSymbol, true);
  }, [selectedSymbol, loadSymbolDetail]);

  const handleSelectSymbol = (sym: string) => {
    const clean = normalizeSymbolInput(sym);
    if (!clean) return;
    setSelectedSymbol(clean);
    setSymbolInput(clean);
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = normalizeSymbolInput(symbolInput);
    if (!clean) return;
    setSelectedSymbol(clean);
  };

  const handleRefreshReanchor = async () => {
    setReanchoring(true);
    await Promise.all([loadRadar(true), loadSymbolDetail(selectedSymbol, true)]);
    setReanchoring(false);
    toast({
      tone: "info",
      title: "已完成实时现价重锚定",
      description: `已将 ${selectedSymbol} 与观察榜推演走廊对齐至最新报价。`,
      durationMs: 2400,
    });
  };

  const handleTrainSnapshot = async () => {
    setTraining(true);
    try {
      const snap = await triggerPredictionsTraining({ period: "5y", horizon: 10 });
      setRadar(snap);
      await loadSymbolDetail(selectedSymbol, true);
      if (snap.available) {
        toast({
          tone: "success",
          title: `5Y 校准预测训练完成（共 ${snap.items.length} 只标的）`,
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
            ? "云端生产环境由 GitHub Actions 离线定时更新模型，公开访客可直接查询任意单标的推演。"
            : err.message,
      });
    } finally {
      setTraining(false);
    }
  };

  const filteredItems = useMemo(() => {
    const list = radar?.items || [];
    if (dirFilter === "bull") return list.filter((i) => i.direction === "BULLISH_SWING");
    if (dirFilter === "bear") return list.filter((i) => i.direction === "BEARISH_RISK");
    if (dirFilter === "neutral") {
      return list.filter((i) => i.direction !== "BULLISH_SWING" && i.direction !== "BEARISH_RISK");
    }
    return list;
  }, [radar, dirFilter]);

  const activeScorecard = radar?.oos_scorecard || detail?.oos_scorecard || null;
  const activeImportance =
    radar?.feature_importance && radar.feature_importance.length > 0
      ? radar.feature_importance
      : detail?.feature_importance || [];
  const activePred: PredictionRadarItem | null = detail?.prediction || null;
  const ccy = inferCurrencyFromSymbol(detail?.symbol || selectedSymbol);

  return (
    <div className="space-y-3.5">
      <PageHead
        title="AI 5Y 预测与时空周期雷达"
        subtitle="基于 5 年长面板 24 维因果特征、NEXT_OPEN 三重屏障标注与 Platt 概率校准 LightGBM，融合 KNN-5 历史相似形态与零漂移 FFT 15 日推演。"
        action={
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
              variant="primary"
              loading={training}
              onClick={handleTrainSnapshot}
              icon={<Cpu className="h-3.5 w-3.5" aria-hidden />}
            >
              生成/刷新 5Y 校准快照
            </Button>
          </div>
        }
      />

      {/* Mandatory Probabilistic Honesty Banner */}
      <Notice tone="info" title="概率校准推演声明（严格零未来函数）">
        <span className="text-micro">
          {radar?.disclaimer ||
            detail?.disclaimer ||
            "本页所有上涨/回撤概率均经时间序列隔离带（Purged Embargo = 11 交易日）与 Platt Sigmoid 校准评估，仅反映历史相似量价结构下的条件概率分布，绝不构成确定性涨跌承诺或自动下单指令。"}
        </span>
      </Notice>

      {/* Row 1: Out-of-Sample Purged Scorecard & Parquet Lake Telemetry */}
      <Card>
        <CardHeader
          className="!px-3.5 !pb-2 !pt-2.5"
          title={
            <span className="inline-flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              <span>样本外（OOS）真实校准记分卡 & 列式数据湖</span>
              <InfoTip text="训练集与样本外验证集之间强制留出 11 个交易日隔离带（Embargo），彻底杜绝 10 日三重屏障标签跨越边界泄漏；Brier 分数越低代表校准概率越诚实。" />
            </span>
          }
          aside={
            <div className="flex flex-wrap items-center gap-1.5 text-nano">
              <Pill tone="accent">{radar?.model_version || detail?.model_version || "lgbm_calibrated_5y_v3.5"}</Pill>
              {radar?.parquet_lake?.available ? (
                <span className="inline-flex items-center gap-1 rounded-pill border border-line bg-white/80 px-2 py-0.5 text-inkSoft">
                  <Database className="h-3 w-3 text-accent" aria-hidden />
                  Parquet {radar.parquet_lake.rows?.toLocaleString("en-US")} 行
                </span>
              ) : null}
            </div>
          }
        />
        <div className="grid grid-cols-2 gap-px border-t border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
          <Metric
            label="做多样本外 ROC-AUC"
            value={
              activeScorecard?.long_roc_auc != null
                ? fmtNumber(activeScorecard.long_roc_auc, 3)
                : "—"
            }
            sub={
              activeScorecard?.long_brier_score != null
                ? `Brier 校准误差 ${activeScorecard.long_brier_score.toFixed(4)}`
                : "待生成全池快照"
            }
            tone={
              activeScorecard?.long_roc_auc != null && activeScorecard.long_roc_auc >= 0.53
                ? "positive"
                : "neutral"
            }
          />
          <Metric
            label="回撤防守 ROC-AUC"
            value={
              activeScorecard?.short_roc_auc != null
                ? fmtNumber(activeScorecard.short_roc_auc, 3)
                : "—"
            }
            sub={
              activeScorecard?.short_brier_score != null
                ? `Brier 校准误差 ${activeScorecard.short_brier_score.toFixed(4)}`
                : "双向三重屏障独立建模"
            }
          />
          <Metric
            label="高确信样本外命中率"
            value={
              activeScorecard?.top_conviction_hit_rate_pct != null
                ? `${activeScorecard.top_conviction_hit_rate_pct.toFixed(1)}%`
                : "—"
            }
            sub={
              activeScorecard
                ? `基准自然胜率 ${activeScorecard.base_long_rate_pct.toFixed(1)}%（Top 样本 ${activeScorecard.top_conviction_count} 笔）`
                : "前 20% 高概率分位实测"
            }
            tone={
              activeScorecard?.top_conviction_hit_rate_pct != null &&
              activeScorecard.top_conviction_hit_rate_pct > activeScorecard.base_long_rate_pct
                ? "positive"
                : "neutral"
            }
          />
          <Metric
            label="样本规模 / 隔离带"
            value={
              activeScorecard
                ? `${activeScorecard.train_samples.toLocaleString("en-US")} / ${activeScorecard.oos_samples.toLocaleString("en-US")}`
                : "—"
            }
            sub={`训练 / OOS · 隔离带 ${activeScorecard?.embargo_days ?? 11} 日`}
          />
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
                    单标校准概率 & 15 日时空推演 · <span className="num font-bold">{selectedSymbol}</span>
                  </span>
                  {activePred ? (
                    <Pill tone={directionTone(activePred.direction)}>{activePred.direction_label_zh}</Pill>
                  ) : null}
                </div>
              }
              aside={
                <form onSubmit={handleSearchSubmit} className="flex items-center gap-1.5">
                  <div className="flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-white px-2.5">
                    <Search className="h-3.5 w-3.5 text-muted" aria-hidden />
                    <input
                      id="predictions-symbol-input"
                      value={symbolInput}
                      onChange={(e) => setSymbolInput(e.target.value)}
                      placeholder="NVDA / 0700.HK / BTC-USDT"
                      className="num w-36 bg-transparent text-micro text-ink placeholder:text-mutedSoft focus:outline-none"
                    />
                  </div>
                  <Button type="submit" size="sm" variant="secondary">
                    推演
                  </Button>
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
                      : "border-line bg-white/80 text-inkSoft hover:border-accent/40 hover:text-ink",
                  )}
                >
                  {sym}
                </button>
              ))}
            </div>

            {detailLoading ? (
              <LoadingBlock label={`正在计算 ${selectedSymbol} 的因果校准概率与 15 日时空走廊…`} rows={5} />
            ) : detailError ? (
              <ErrorBlock
                title={`${selectedSymbol} 预测加载失败`}
                message={detailError}
                onRetry={() => loadSymbolDetail(selectedSymbol, true)}
              />
            ) : detail ? (
              <div className="space-y-3 border-t border-line px-4 py-3.5">
                {/* Bidirectional Calibrated Probabilities */}
                {activePred ? (
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                    <div className="glass-subcard p-3">
                      <div className="flex items-center justify-between text-micro">
                        <span className="text-muted">10日突破上轨概率</span>
                        <strong className="num text-[16px] text-positive">
                          {(activePred.up_probability * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <MotionBar
                        percent={Math.round(activePred.up_probability * 100)}
                        trackClassName="mt-1.5 h-1.5 bg-line"
                        barClassName="bg-gradient-to-r from-[#26C9BF] to-[#13834F]"
                      />
                      <div className="mt-1 text-[10.5px] text-muted">
                        止盈屏障 +{(activePred.atr_pct_14 * 2).toFixed(1)}%（2.0×ATR）
                      </div>
                    </div>

                    <div className="glass-subcard p-3">
                      <div className="flex items-center justify-between text-micro">
                        <span className="text-muted">10日触及止损概率</span>
                        <strong className="num text-[16px] text-negative">
                          {(activePred.down_probability * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <MotionBar
                        percent={Math.round(activePred.down_probability * 100)}
                        trackClassName="mt-1.5 h-1.5 bg-line"
                        barClassName="bg-gradient-to-r from-[#F59E0B] to-[#C73249]"
                      />
                      <div className="mt-1 text-[10.5px] text-muted">
                        防守下轨 -{(activePred.atr_pct_14 * 1.5).toFixed(1)}%（双触止损优先）
                      </div>
                    </div>

                    <div className="glass-subcard flex flex-col justify-between p-3">
                      <div className="flex items-center justify-between text-micro">
                        <span className="text-muted">多空概率净优势</span>
                        <strong
                          className={clsx(
                            "num text-[16px]",
                            activePred.net_edge > 0.04
                              ? "text-positive"
                              : activePred.net_edge < -0.04
                                ? "text-negative"
                                : "text-ink",
                          )}
                        >
                          {activePred.net_edge >= 0 ? "+" : ""}
                          {(activePred.net_edge * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <div className="num text-micro font-medium text-inkSoft">
                        预期走廊：{activePred.expected_return_low_pct >= 0 ? "+" : ""}
                        {activePred.expected_return_low_pct}% ~{" "}
                        {activePred.expected_return_high_pct >= 0 ? "+" : ""}
                        {activePred.expected_return_high_pct}%
                      </div>
                      <div className="text-[10.5px] text-muted">
                        最新锚价 {fmtMoney(activePred.live_price ?? activePred.last_close, 2, ccy)}
                      </div>
                    </div>
                  </div>
                ) : null}

                {/* 15D Spacetime Cycle Projection Chart */}
                <SpacetimeProjectionChart
                  projection={detail.spacetime_15d}
                  symbol={detail.symbol}
                  height={305}
                />

                {/* Action Links to Cross-Verify with Deterministic Engines */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-2.5 text-micro">
                  <span className="text-nano text-muted">
                    数据截止 {detail.data_cutoff_date || "—"} · 来源{" "}
                    {detail.source === "PRECOMPUTED_SNAPSHOT" ? "R2/本地预计算快照 (<50ms)" : "单标的实时因果推演"}
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      href={`/stock/${encodeURIComponent(detail.symbol)}`}
                      className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                    >
                      个股详情 & S/R 锚点
                      <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                    </Link>
                    <Link
                      href={`/trend?symbol=${encodeURIComponent(detail.symbol)}`}
                      className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                    >
                      <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                      缠论结构核验
                    </Link>
                    <Link
                      href={`/research?symbol=${encodeURIComponent(detail.symbol)}`}
                      className="inline-flex items-center gap-1 font-medium text-accentStrong hover:underline"
                    >
                      <BookOpenText className="h-3.5 w-3.5" aria-hidden />
                      AI 证据链研报
                    </Link>
                  </div>
                </div>
              </div>
            ) : null}
          </Card>
        </div>

        {/* Right 5 Cols: Multi-Symbol Calibrated Leaderboard + Feature Importance */}
        <div className="space-y-3.5 xl:col-span-5">
          <Card>
            <CardHeader
              title="多标的 5Y 校准概率观察榜"
              description={
                radar?.generated_at
                  ? `快照更新于 ${formatDateTime(radar.generated_at)}`
                  : "按多空概率净优势（Net Edge）排序，点击任意行切换左侧 15D 走廊"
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
            ) : !radar?.available || radar.items.length === 0 ? (
              <EmptyBlock
                title="尚未生成全市场 5Y 预计算快照"
                description={
                  radar?.reason ||
                  "左侧已自动为您实时计算单标的推演；点击下方按钮或执行 worker.py --mode train-ml 即可一键生成多标的横截面快照。"
                }
                action={
                  <Button
                    size="sm"
                    variant="primary"
                    loading={training}
                    onClick={handleTrainSnapshot}
                    icon={<Cpu className="h-3.5 w-3.5" aria-hidden />}
                  >
                    立即生成 5Y 校准快照
                  </Button>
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
                        <Th align="right">净优势</Th>
                        <Th align="right">倾向</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredItems.map((item) => {
                        const active = item.symbol === selectedSymbol;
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
                                    item.sector}
                                </span>
                              </div>
                            </Td>
                            <Td align="right" className="num text-micro">
                              <span className="font-semibold text-positive">
                                {(item.up_probability * 100).toFixed(0)}%
                              </span>
                              {" / "}
                              <span className="text-negative">
                                {(item.down_probability * 100).toFixed(0)}%
                              </span>
                            </Td>
                            <Td
                              align="right"
                              className={clsx(
                                "num font-semibold",
                                item.net_edge > 0.04
                                  ? "text-positive"
                                  : item.net_edge < -0.04
                                    ? "text-negative"
                                    : "text-inkSoft",
                              )}
                            >
                              {item.net_edge >= 0 ? "+" : ""}
                              {(item.net_edge * 100).toFixed(1)}%
                            </Td>
                            <Td align="right">
                              <Pill tone={directionTone(item.direction)}>{item.direction_label_zh}</Pill>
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
                {activeImportance.slice(0, 10).map((f) => (
                  <div key={f.feature}>
                    <div className="flex items-center justify-between text-micro">
                      <span className="font-medium text-inkSoft">
                        {FEATURE_LABELS_ZH[f.feature] || f.feature}
                        <code className="ml-1.5 font-mono text-[10px] text-muted">{f.feature}</code>
                      </span>
                      <span className="num font-semibold text-ink">{f.importance_pct.toFixed(1)}%</span>
                    </div>
                    <MotionBar
                      percent={Math.min(100, Math.max(4, f.importance_pct * 3))}
                      trackClassName="mt-1 h-1.5 bg-line/75"
                      barClassName="bg-gradient-to-r from-[#45B9F5] to-[#2474E9]"
                    />
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* v3.7 Purged OOS Orderflow Feature Ablation Scorecard */}
      <OrderflowAblationCard />
    </div>
  );
}

export default function PredictionsPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化 AI 5Y 预测与时空推演工作台…" rows={5} />}>
      <PredictionsWorkbenchInner />
    </Suspense>
  );
}
