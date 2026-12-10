"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Compass,
  Flame,
  Radar,
  RefreshCw,
  Rocket,
  Search,
  ShieldAlert,
  Sparkles,
  Target,
  TrendingUp,
  Wand2,
} from "lucide-react";
import {
  ApiError,
  fetchQuantAnalysisRadar,
  fetchSymbolQuantAnalysis,
  launchQuantAnalysisToShadow,
  type EngineQuantAnalysisRadarResponse,
  type EngineQuantSymbolAnalysisResponse,
} from "@/lib/api";
import { inferCurrencyFromSymbol, isValidNavigableSymbol } from "@/lib/format";
import { scoreBandOf, type ScoreBand } from "@/lib/scoreBands";
import { useViewer } from "@/lib/viewer";
import { saveVisitorShadowStrategy } from "@/lib/visitorSandbox";
import { MIN_WIN_RATE_SAMPLES } from "@/features/signals/signalTabs";
import {
  formatQuantHorizonWinRate,
  quantHorizonSampleCount,
  type QuantAnalysisSignalWithHorizonSamples,
} from "@/features/workbench/quantAnalysisMetrics";
import { InfoTip, MotionBar, useToast } from "@/components/motion";
import {
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  type PillTone,
} from "@/components/ui";

const UNIVERSE_POOLS: Array<{ id: string; label: string }> = [
  { id: "pool:US", label: "美股核心" },
  { id: "pool:CN", label: "A股核心" },
  { id: "pool:HK", label: "港股重点" },
  { id: "pool:CRYPTO", label: "加密现货" },
  { id: "theme:semiconductor", label: "半导体" },
  { id: "theme:ai_infra", label: "AI 算力" },
];

const QUICK_SYMBOLS = ["NVDA", "AAPL", "MSFT", "TSLA", "0700.HK", "600519.SH", "BTC-USDT"];

function safeNum(val: unknown): number | null {
  if (typeof val !== "number" || !Number.isFinite(val)) return null;
  return val;
}

function safeFixed(val: unknown, digits = 1, fallback = "—"): string {
  const n = safeNum(val);
  return n === null ? fallback : n.toFixed(digits);
}

function safeSignedPct(val: unknown, digits = 1, fallback = "—"): string {
  const n = safeNum(val);
  if (n === null) return fallback;
  return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

function horizonWinRateFallback(samples: number): string {
  return samples < MIN_WIN_RATE_SAMPLES
    ? `样本不足（n=${samples}/≥${MIN_WIN_RATE_SAMPLES}）`
    : "胜率不可用";
}

function verdictTone(verdict?: string | null): PillTone {
  if (verdict === "STRONG_FOCUS") return "positive";
  if (verdict === "PULLBACK_WATCH") return "accent";
  if (verdict === "RISK_DEFENSE") return "negative";
  return "neutral";
}

function scoreToneClass(score: number | null): string {
  const band: ScoreBand | null = scoreBandOf(score);
  if (band === "strong") return "text-positive";
  if (band === "healthy") return "text-accentStrong";
  if (band === "weak") return "text-negative";
  return "text-ink";
}

function scoreBarClass(score: number | null): string {
  const band: ScoreBand | null = scoreBandOf(score);
  if (band === "strong") return "bg-gradient-to-r from-[#26C9BF] to-[#13834F]";
  if (band === "healthy") return "bg-gradient-to-r from-[#45B9F5] to-[#2474E9]";
  if (band === "weak") return "bg-gradient-to-r from-[#F59E0B] to-[#C73249]";
  if (band === "neutral") return "bg-gradient-to-r from-[#7B9BBF] to-[#4F7299]";
  return "bg-line";
}

export function QuantAnalysisWorkbenchPanel({
  selectedSymbol,
  onSelectSymbol,
}: {
  selectedSymbol: string;
  onSelectSymbol: (symbol: string) => void;
}) {
  const { toast } = useToast();

  const [symbolInput, setSymbolInput] = useState(selectedSymbol);
  const [inputError, setInputError] = useState<string | null>(null);
  const [universeRef, setUniverseRef] = useState<string>("pool:US");
  const [period, setPeriod] = useState<"1y" | "2y">("2y");

  const [analysis, setAnalysis] = useState<EngineQuantSymbolAnalysisResponse | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(true);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const analysisAbortRef = useRef<AbortController | null>(null);

  const [radar, setRadar] = useState<EngineQuantAnalysisRadarResponse | null>(null);
  const [radarLoading, setRadarLoading] = useState(true);
  const [radarError, setRadarError] = useState<string | null>(null);
  const radarAbortRef = useRef<AbortController | null>(null);

  const [launching, setLaunching] = useState(false);
  const [launchResult, setLaunchResult] = useState<{
    name_zh: string;
    version_tag: string;
    summary_plain_zh: string;
    is_local_sandbox?: boolean;
  } | null>(null);

  useEffect(() => {
    setSymbolInput(selectedSymbol);
  }, [selectedSymbol]);

  const loadAnalysis = useCallback(async (sym: string, p: "1y" | "2y") => {
    const check = isValidNavigableSymbol(sym);
    if (!check.valid) {
      setAnalysisError(check.reason || `未识别标的代码「${sym}」`);
      setAnalysisLoading(false);
      return;
    }
    const clean = check.normalized;
    analysisAbortRef.current?.abort();
    const controller = new AbortController();
    analysisAbortRef.current = controller;

    setAnalysisLoading(true);
    setAnalysisError(null);
    setLaunchResult(null);

    try {
      const res = await fetchSymbolQuantAnalysis(clean, p, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setAnalysis(res);
    } catch (e) {
      const err = e as ApiError;
      if (err?.code === "ABORTED" || controller.signal.aborted) return;
      setAnalysisError(err?.message || `加载 ${clean} 六维量化分析失败`);
    } finally {
      if (!controller.signal.aborted) {
        setAnalysisLoading(false);
      }
    }
  }, []);

  const loadRadar = useCallback(async (poolRef: string) => {
    radarAbortRef.current?.abort();
    const controller = new AbortController();
    radarAbortRef.current = controller;

    setRadarLoading(true);
    setRadarError(null);
    try {
      const res = await fetchQuantAnalysisRadar({
        universe_ref: poolRef,
        max_symbols: 10,
        period: "1y",
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setRadar(res);
    } catch (e) {
      const err = e as ApiError;
      if (err?.code === "ABORTED" || controller.signal.aborted) return;
      setRadarError(err?.message || "读取全市场量化体检榜单失败");
    } finally {
      if (!controller.signal.aborted) {
        setRadarLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadAnalysis(selectedSymbol, period);
    return () => {
      analysisAbortRef.current?.abort();
    };
  }, [selectedSymbol, period, loadAnalysis]);

  useEffect(() => {
    void loadRadar(universeRef);
    return () => {
      radarAbortRef.current?.abort();
    };
  }, [universeRef, loadRadar]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const check = isValidNavigableSymbol(symbolInput);
    if (!check.valid) {
      setInputError(check.reason || "请输入有效的美股 / A股 / 港股 / 加密代码");
      return;
    }
    setInputError(null);
    onSelectSymbol(check.normalized);
  };

  const { ready: viewerReady, canMutate: viewerCanMutate } = useViewer();
  const canMutate = viewerReady && viewerCanMutate;

  const handleLaunchShadow = async () => {
    const sym = analysis?.symbol || selectedSymbol;
    const bp = analysis?.strategy_blueprint;
    if (!canMutate) {
      const saved = saveVisitorShadowStrategy({
        name_zh: bp?.name_zh || `${sym} 量化分析观察策略`,
        symbol: sym,
        universe_ref: bp?.universe_ref || "pool:US",
        prompt: bp?.copilot_prompt_zh,
        max_allowed_dd_pct: bp?.max_allowed_dd_pct ?? 15,
      });
      const summary = `已将「${saved.name_zh}」保存至当前浏览器本地模拟沙箱（不会修改共享云端模拟盘）。如需写入云端自动跟踪，请登录管理员账号。`;
      setLaunchResult({
        name_zh: saved.name_zh,
        version_tag: saved.id,
        summary_plain_zh: summary,
        is_local_sandbox: true,
      });
      toast({
        tone: "success",
        title: `已保存至本地模拟沙箱（${saved.id}）`,
        description: summary,
        durationMs: 4200,
      });
      return;
    }
    setLaunching(true);
    try {
      const res = await launchQuantAnalysisToShadow(sym, {
        prompt: bp?.copilot_prompt_zh,
        universe_ref: bp?.universe_ref,
        name_zh: bp?.name_zh,
        max_allowed_dd_pct: bp?.max_allowed_dd_pct ?? 15,
        verify_now: true,
        run_initial_step: true,
        period: "1y",
      });
      setLaunchResult({
        name_zh: res.deployment?.name_zh || bp?.name_zh || `${sym} 模拟策略`,
        version_tag: res.version_tag,
        summary_plain_zh: res.summary_plain_zh,
        is_local_sandbox: false,
      });
      toast({
        tone: "success",
        title: `已投入自动模拟盘（${res.version_tag}）`,
        description: res.summary_plain_zh,
        durationMs: 4200,
      });
    } catch (e) {
      const err = e as ApiError;
      toast({
        tone: "danger",
        title: "生成并投入模拟盘失败",
        description: err?.message || "请稍后重试，或点击「去 AI 写策略精调」手动生成。",
      });
    } finally {
      setLaunching(false);
    }
  };

  const ccy = inferCurrencyFromSymbol(analysis?.symbol || selectedSymbol);
  const compScore = safeNum(analysis?.composite_score);
  const indicators = analysis?.indicators || {};
  const plan = analysis?.observation_plan || null;
  const blueprint = analysis?.strategy_blueprint || null;
  const dimensions = Array.isArray(analysis?.dimensions) ? analysis.dimensions : [];
  const bullishPoints = Array.isArray(analysis?.bullish_points_zh) ? analysis.bullish_points_zh : [];
  const cautionPoints = Array.isArray(analysis?.caution_points_zh) ? analysis.caution_points_zh : [];
  const activePatterns = Array.isArray(analysis?.active_patterns) ? analysis.active_patterns : [];
  const signalsBacktest: QuantAnalysisSignalWithHorizonSamples[] = Array.isArray(
    analysis?.signals_backtest,
  )
    ? analysis.signals_backtest
    : [];
  const radarItems = Array.isArray(radar?.items) ? radar.items : [];

  const copilotDeepLink = blueprint?.copilot_prompt_zh
    ? `/strategy?tab=copilot&prompt=${encodeURIComponent(blueprint.copilot_prompt_zh)}`
    : "/strategy?tab=copilot";

  return (
    <div className="space-y-3.5" data-testid="quant-analysis-workbench">
      {/* Plain-Chinese Value Proposition Strip */}
      <Notice
        tone="info"
        title="五维实战量化体检 & 直接落地模拟盘（免登录 · 即开即用 · 严格防未来函数）"
      >
        <span className="text-micro">
          融合五维量化体检（趋势结构 / 动量过热 / 量价资金 / 波动回撤 / 36 种 K 线形态）与 2 年真实次日开盘价扣费信号回测；看完体检结论，可一键生成策略并在本地沙箱试用，或由管理员投入共享模拟盘跟踪。
        </span>
      </Notice>

      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        {/* Left 7 Cols: Single-Symbol 5-Dimension Quantitative Scorecard + Empirical Signal Backtest + Shadow Launch Bridge */}
        <div className="min-w-0 space-y-3.5 xl:col-span-7">
          <Card>
            <CardHeader
              title={
                <div className="flex flex-wrap items-center gap-2">
                  <Compass className="h-4 w-4 text-accent" aria-hidden />
                  <span>
                    五维实战量化体检 · <span className="num font-bold">{selectedSymbol}</span>
                  </span>
                  {analysis?.available && analysis.action_verdict_label_zh ? (
                    <Pill tone={verdictTone(analysis.action_verdict)}>
                      {analysis.action_verdict_label_zh}
                    </Pill>
                  ) : null}
                </div>
              }
              aside={
                <form onSubmit={handleSubmit} className="flex flex-col items-end gap-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <div className="flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-panelSolid px-2.5">
                      <Search className="h-3.5 w-3.5 text-muted" aria-hidden />
                      <input
                        value={symbolInput}
                        onChange={(e) => {
                          setSymbolInput(e.target.value);
                          if (inputError) setInputError(null);
                        }}
                        placeholder="NVDA / 600519.SH / BTC-USDT"
                        aria-label="输入量化体检标的代码"
                        className="num w-36 bg-transparent text-micro text-ink placeholder:text-mutedSoft focus:outline-none"
                      />
                    </div>
                    <Button type="submit" size="sm" variant="secondary">
                      体检
                    </Button>
                    <button
                      type="button"
                      onClick={() => setPeriod((prev) => (prev === "2y" ? "1y" : "2y"))}
                      className="num rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-nano font-medium text-inkSoft hover:border-accent/40 hover:text-ink"
                      title="切换历史回测窗口（2年 / 1年）"
                    >
                      回测 {period === "2y" ? "2年" : "1年"}
                    </button>
                  </div>
                  {inputError ? (
                    <span className="text-nano text-negative">{inputError}</span>
                  ) : null}
                </form>
              }
            />

            {/* Quick Cross-Market Symbol Bar */}
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 px-4 py-2 text-nano">
              <span className="text-muted">跨市场快检：</span>
              {QUICK_SYMBOLS.map((sym) => (
                <button
                  key={sym}
                  type="button"
                  onClick={() => onSelectSymbol(sym)}
                  className={clsx(
                    "num pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                    selectedSymbol.toUpperCase() === sym.toUpperCase()
                      ? "border-accent bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-inkSoft hover:border-accent/40 hover:text-ink",
                  )}
                >
                  {sym}
                </button>
              ))}
            </div>

            {analysisLoading ? (
              <LoadingBlock
                label={`正在运行 ${selectedSymbol} 六维量化评分、36 种 K 线形态与近 2 年次日开盘价信号胜率验证…`}
                rows={5}
              />
            ) : analysisError ? (
              <ErrorBlock
                title={`${selectedSymbol} 量化分析失败`}
                message={analysisError}
                onRetry={() => loadAnalysis(selectedSymbol, period)}
              />
            ) : !analysis || !analysis.available ? (
              <EmptyBlock
                title={`${selectedSymbol} 暂无法生成量化报告`}
                description={
                  analysis?.reason_zh || "该标的已闭合历史日线不足，请换一只流动性更好的标的。"
                }
              />
            ) : (
              <div className="space-y-4 border-t border-line px-4 py-3.5">
                {/* 1. Composite Score & Core Quantitative Gauges */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
                  <div
                    className="glass-subcard flex flex-col justify-between p-3.5 sm:col-span-4"
                    data-testid="quant-composite-score-card"
                  >
                    <div className="flex items-center justify-between text-micro text-muted">
                      <span>综合量化得分</span>
                      <span className="num text-nano">{analysis.as_of_date || "最新日线"}</span>
                    </div>
                    <div className="my-2 flex items-baseline gap-1.5">
                      <span className={clsx("num text-[34px] font-bold leading-none", scoreToneClass(compScore))}>
                        {safeFixed(compScore, 1)}
                      </span>
                      <span className="text-micro text-muted">/ 100</span>
                    </div>
                    <div className="space-y-1">
                      <div className="text-micro font-semibold text-ink">
                        {analysis.regime_label_zh || "多空结构评估"}
                      </div>
                      <div className="num text-nano text-muted">
                        现价 {fmtMoney(safeNum(analysis.last_close), 2, ccy)} · 20日{" "}
                        <span
                          className={clsx(
                            (safeNum(indicators.ret_20d_pct) ?? 0) >= 0
                              ? "text-positive"
                              : "text-negative",
                          )}
                        >
                          {safeSignedPct(indicators.ret_20d_pct)}
                        </span>{" "}
                        · RSI {safeFixed(indicators.rsi_14, 1)}
                      </div>
                    </div>
                  </div>

                  {/* 5 Dimension Bars */}
                  <div className="space-y-2 sm:col-span-8">
                    {dimensions.map((dim) => {
                      const dScore = safeNum(dim.score);
                      return (
                        <div key={dim.key} className="rounded-control border border-line/80 bg-panelAlt/40 px-3 py-2">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
                            <span className="font-semibold text-ink">{dim.label_zh}</span>
                            <span className="flex items-center gap-2">
                              <span className="text-nano text-muted">{dim.summary_zh}</span>
                              <strong className={clsx("num font-bold", scoreToneClass(dScore))}>
                                {safeFixed(dScore, 1)}
                              </strong>
                            </span>
                          </div>
                          <MotionBar
                            percent={Math.round(Math.max(4, Math.min(100, dScore ?? 0)))}
                            trackClassName="mt-1.5 h-1.5 bg-line/75"
                            barClassName={scoreBarClass(dScore)}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* 2. ATR-Calibrated Observation Plan */}
                {plan ? (
                  <div className="rounded-subcard border border-line bg-panelAlt/50 p-3.5">
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <Target className="h-3.5 w-3.5 text-accent" aria-hidden />
                        ATR 自适应价位观察计划（仅供参考 · 绝不承诺收益）
                      </span>
                      <Pill tone={(safeNum(plan.risk_reward_ratio) ?? 0) >= 1.2 ? "positive" : "neutral"}>
                        参考盈亏比 {safeFixed(plan.risk_reward_ratio, 2)} : 1
                      </Pill>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-nano sm:grid-cols-4">
                      <div className="rounded-control border border-line bg-panelSolid px-2.5 py-2">
                        <div className="text-muted">回踩观察带</div>
                        <div className="num mt-0.5 font-semibold text-ink">
                          {fmtMoney(plan.entry_low, 2, ccy)} – {fmtMoney(plan.entry_high, 2, ccy)}
                        </div>
                      </div>
                      <div className="rounded-control border border-line bg-panelSolid px-2.5 py-2">
                        <div className="text-muted">止损失效参考</div>
                        <div className="num mt-0.5 font-semibold text-negative">
                          {fmtMoney(plan.stop_loss_price, 2, ccy)}
                        </div>
                      </div>
                      <div className="rounded-control border border-line bg-panelSolid px-2.5 py-2">
                        <div className="text-muted">第一目标 T1</div>
                        <div className="num mt-0.5 font-semibold text-positive">
                          {fmtMoney(plan.target_1_price, 2, ccy)}
                        </div>
                      </div>
                      <div className="rounded-control border border-line bg-panelSolid px-2.5 py-2">
                        <div className="text-muted">扩展目标 T2</div>
                        <div className="num mt-0.5 font-semibold text-positive">
                          {fmtMoney(plan.target_2_price, 2, ccy)}
                        </div>
                      </div>
                    </div>
                    <p className="mt-2 text-nano text-muted">{plan.plan_note_zh}</p>
                  </div>
                ) : null}

                {/* 3. Plain-Chinese Bullish Evidence vs Risk Warnings */}
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <div className="rounded-subcard border border-positive/25 bg-positive/5 p-3">
                    <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-positive">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />
                      积极信号与优势证据
                    </div>
                    <ul className="space-y-1 text-nano text-inkSoft">
                      {bullishPoints.map((pt, i) => (
                        <li key={i}>• {pt}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="rounded-subcard border border-caution/30 bg-caution/5 p-3">
                    <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-caution">
                      <ShieldAlert className="h-3.5 w-3.5" aria-hidden />
                      风险提醒与失效红线
                    </div>
                    <ul className="space-y-1 text-nano text-inkSoft">
                      {cautionPoints.map((pt, i) => (
                        <li key={i}>• {pt}</li>
                      ))}
                    </ul>
                  </div>
                </div>

                {/* 4. Active 36-Pattern K-Line Badges */}
                {activePatterns.length > 0 ? (
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                      <Flame className="h-3.5 w-3.5 text-accent" aria-hidden />
                      近 5 日 K 线结构与量价形态（36 形态引擎实时扫描）
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {activePatterns.slice(0, 8).map((pat) => (
                        <Pill
                          key={pat.key}
                          tone={
                            pat.bias === "BULL"
                              ? "positive"
                              : pat.bias === "BEAR"
                                ? "negative"
                                : "neutral"
                          }
                          title={pat.desc_zh}
                        >
                          {pat.hit_today ? "今日·" : "近5日·"}
                          {pat.label_zh}
                        </Pill>
                      ))}
                    </div>
                  </div>
                ) : null}

                {/* 5. 2-Year Real Next-Open Signal Backtest Verification Table */}
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-micro font-semibold text-ink">
                      <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
                      6 大实战信号 · 近 {period === "2y" ? "2 年" : "1 年"} 次日开盘价真实胜率
                      <InfoTip text="所有买/卖信号均按触发日收盘确认、次日开盘价进场并扣除双边手续费和滑点测算，杜绝未来函数。" />
                    </span>
                    <span className="num text-nano text-muted">
                      有效日线 {analysis.bars_count} 根
                    </span>
                  </div>

                  {signalsBacktest.length === 0 ? (
                    <EmptyBlock title="暂无信号回测明细" description="请刷新重试。" />
                  ) : (
                    <TableWrap>
                      <thead>
                        <tr>
                          <Th>实战信号</Th>
                          <Th align="center">近期触发</Th>
                          <Th align="right">历史事件</Th>
                          <Th align="right">5日胜率</Th>
                          <Th align="right">10日胜率</Th>
                          <Th align="right">10日均收益</Th>
                          <Th align="right">20日胜率</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {signalsBacktest.map((sig) => {
                          const samples5d = quantHorizonSampleCount(sig, 5);
                          const samples10d = quantHorizonSampleCount(sig, 10);
                          const samples20d = quantHorizonSampleCount(sig, 20);
                          const winRate5d = formatQuantHorizonWinRate(sig, 5);
                          const winRate10d = formatQuantHorizonWinRate(sig, 10);
                          const winRate20d = formatQuantHorizonWinRate(sig, 20);
                          return (
                            <tr key={sig.signal_id} className="hover:bg-panelAlt/60">
                              <Td>
                                <div className="font-medium text-ink">{sig.name_zh}</div>
                                <div className="text-nano text-muted">{sig.historical_verdict_zh}</div>
                              </Td>
                              <Td align="center">
                                {sig.hit_today ? (
                                  <Pill tone={sig.direction === "BUY" ? "positive" : "negative"}>
                                    今日命中
                                  </Pill>
                                ) : sig.hit_last_5d ? (
                                  <Pill tone={sig.direction === "BUY" ? "accent" : "caution"}>
                                    近5日命中
                                  </Pill>
                                ) : (
                                  <span className="text-nano text-muted">未触发</span>
                                )}
                              </Td>
                              <Td align="right" className="num text-micro">
                                {sig.historical_samples ?? 0} 次
                              </Td>
                              <Td align="right" className="num text-micro text-inkSoft">
                                <div>{winRate5d ?? horizonWinRateFallback(samples5d)}</div>
                                <div className="text-nano text-muted">可用样本 {samples5d}</div>
                              </Td>
                              <Td
                                align="right"
                                className={clsx(
                                  "num font-semibold",
                                  winRate10d != null && (safeNum(sig.win_rate_10d_pct) ?? 0) >= 55
                                    ? "text-positive"
                                    : "text-inkSoft",
                                )}
                              >
                                <div>{winRate10d ?? horizonWinRateFallback(samples10d)}</div>
                                <div className="text-nano text-muted">可用样本 {samples10d}</div>
                              </Td>
                              <Td
                                align="right"
                                className={clsx(
                                  "num font-semibold",
                                  (safeNum(sig.avg_ret_10d_pct) ?? 0) > 0
                                    ? "text-up"
                                    : (safeNum(sig.avg_ret_10d_pct) ?? 0) < 0
                                      ? "text-down"
                                      : "text-muted",
                                )}
                              >
                                {safeSignedPct(sig.avg_ret_10d_pct, 2)}
                              </Td>
                              <Td align="right" className="num text-micro text-inkSoft">
                                <div>{winRate20d ?? horizonWinRateFallback(samples20d)}</div>
                                <div className="text-nano text-muted">可用样本 {samples20d}</div>
                              </Td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </TableWrap>
                  )}
                </div>

                {/* 6. Flagship Direct Production Generation Bridge */}
                {blueprint ? (
                  <div
                    className="rounded-card border border-accent/35 bg-gradient-to-br from-accentSoft/45 via-panelSolid to-panelAlt/70 p-4"
                    data-testid="quant-production-bridge"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Rocket className="h-4 w-4 text-accentStrong" aria-hidden />
                        <span className="text-sm font-bold text-ink">
                          一键转为自动影子盘策略（持续跟踪验证）
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 text-nano">
                        <Pill tone="accent">{blueprint.universe_label_zh}</Pill>
                        <Pill tone="neutral">回撤保护 {blueprint.max_allowed_dd_pct}%</Pill>
                        <Pill tone="positive">零真金 · 邮件提醒</Pill>
                      </div>
                    </div>

                    <p className="mt-2 rounded-control border border-line/80 bg-panelSolid/80 px-3 py-2 text-micro text-inkSoft">
                      <span className="font-semibold text-ink">自动提炼策略蓝图：</span>
                      {blueprint.copilot_prompt_zh}
                    </p>

                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        loading={launching}
                        onClick={handleLaunchShadow}
                        icon={<Sparkles className="h-3.5 w-3.5" aria-hidden />}
                        data-testid="quant-launch-shadow-btn"
                      >
                        一键据此生成策略并投入自动影子盘
                      </Button>
                      <Link
                        href={copilotDeepLink}
                        className="inline-flex h-8 items-center gap-1.5 rounded-pill border border-lineStrong bg-panelSolid px-3 text-micro font-medium text-inkSoft transition-colors hover:border-accent/50 hover:text-ink"
                      >
                        <Wand2 className="h-3.5 w-3.5 text-accent" aria-hidden />
                        去 AI 写策略微调参数
                      </Link>
                      <Link
                        href={`/stock/${encodeURIComponent(analysis.symbol)}`}
                        className="inline-flex h-8 items-center gap-1 px-2 text-micro font-medium text-accentStrong hover:underline"
                      >
                        个股 K 线与 S/R 锚点
                        <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
                      </Link>
                    </div>

                    {launchResult ? (
                      <div
                        className="mt-3 rounded-control border border-positive/35 bg-positive/10 p-3 text-micro"
                        data-testid="quant-launch-success"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-positive">
                          <span className="inline-flex items-center gap-1.5">
                            <CheckCircle2 className="h-4 w-4" aria-hidden />
                            {launchResult.is_local_sandbox
                              ? `已保存至本地模拟沙箱：${launchResult.name_zh}（${launchResult.version_tag}）`
                              : `已成功落地为自动模拟盘策略：${launchResult.name_zh}（${launchResult.version_tag}）`}
                          </span>
                          <Pill tone="positive">
                            {launchResult.is_local_sandbox ? "本地沙箱 · 已保存" : "自动模拟盘 · 运行中"}
                          </Pill>
                        </div>
                        <p className="mt-1 text-nano text-inkSoft">{launchResult.summary_plain_zh}</p>
                        <div className="mt-2 flex flex-wrap items-center gap-3 text-nano font-medium">
                          <Link
                            href="/trading"
                            className="inline-flex items-center gap-1 text-accentStrong hover:underline"
                          >
                            前往模拟与实盘看持仓与收益排行
                            <ArrowUpRight className="h-3 w-3" aria-hidden />
                          </Link>
                          <Link
                            href="/signals"
                            className="inline-flex items-center gap-1 text-accentStrong hover:underline"
                          >
                            前往信号中心看多策略共识精选
                            <ArrowUpRight className="h-3 w-3" aria-hidden />
                          </Link>
                        </div>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {analysis.honesty_note_zh ? (
                  <p className="text-nano text-muted">{analysis.honesty_note_zh}</p>
                ) : null}
              </div>
            )}
          </Card>
        </div>

        {/* Right 5 Cols: Multi-Market Live Quant Analysis Radar Leaderboard */}
        <div className="min-w-0 space-y-3.5 xl:col-span-5" data-testid="quant-radar-leaderboard">
          <Card className="overflow-hidden">
            <CardHeader
              title={
                <span className="inline-flex flex-wrap items-center gap-1.5">
                  <Radar className="h-4 w-4 text-accent" aria-hidden />
                  <span>跨市场实战量化雷达榜</span>
                  {radar?.available ? (
                    <Pill tone="positive">{radar.strong_focus_count} 只偏强</Pill>
                  ) : null}
                </span>
              }
              description={
                radar?.headline_plain_zh ||
                "实时扫描跨市场核心池的五维量化得分，点击任意行立即查看 2 年信号实证并试用模拟策略。"
              }
              aside={
                <Button
                  size="sm"
                  variant="secondary"
                  loading={radarLoading}
                  onClick={() => loadRadar(universeRef)}
                  icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
                >
                  重扫
                </Button>
              }
            />

            {/* Universe Pool Selector Pills */}
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 px-4 py-2 text-nano">
              {UNIVERSE_POOLS.map((pool) => (
                <button
                  key={pool.id}
                  type="button"
                  onClick={() => setUniverseRef(pool.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                    universeRef === pool.id
                      ? "border-accent bg-accentSoft text-accentStrong"
                      : "border-line bg-panelSolid text-inkSoft hover:border-accent/40 hover:text-ink",
                  )}
                >
                  {pool.label}
                </button>
              ))}
            </div>

            {radarLoading ? (
              <LoadingBlock label={`正在并发扫描「${UNIVERSE_POOLS.find((p) => p.id === universeRef)?.label || universeRef}」量化结构…`} rows={5} />
            ) : radarError ? (
              <ErrorBlock
                title="量化雷达扫描失败"
                message={radarError}
                onRetry={() => loadRadar(universeRef)}
              />
            ) : radarItems.length === 0 ? (
              <EmptyBlock
                title="当前池暂未返回有效行情"
                description="请切换上方市场池或稍后重试，左侧仍支持直接输入任意标的代码体检。"
              />
            ) : (
              <div className="overflow-x-auto">
                <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th align="right">量化分</Th>
                    <Th align="right">20日 / RSI</Th>
                    <Th align="right">近期信号</Th>
                  </tr>
                </thead>
                <tbody>
                  {radarItems.map((item) => {
                    const active = item.symbol.toUpperCase() === selectedSymbol.toUpperCase();
                    const scoreVal = safeNum(item.composite_score);
                    const sigList = Array.isArray(item.active_signals_zh) ? item.active_signals_zh : [];
                    return (
                      <tr
                        key={item.symbol}
                        onClick={() => onSelectSymbol(item.symbol)}
                        className={clsx(
                          "cursor-pointer transition-colors duration-fast",
                          active ? "bg-accentSoft/60" : "hover:bg-panelAlt",
                        )}
                      >
                        <Td>
                          <div className="flex items-center gap-1.5">
                            <span className="num font-bold text-ink">{item.symbol}</span>
                            <span className="rounded bg-panelAlt px-1 py-0.5 text-nano text-muted">
                              {item.market}
                            </span>
                          </div>
                          <div className="text-nano text-muted">{item.regime_label_zh}</div>
                        </Td>
                        <Td align="right">
                          <span className={clsx("num text-sm font-bold", scoreToneClass(scoreVal))}>
                            {safeFixed(scoreVal, 1)}
                          </span>
                          <div className="num text-nano text-muted">
                            RR {safeFixed(item.risk_reward_ratio, 1)}:1
                          </div>
                        </Td>
                        <Td align="right" className="num text-micro">
                          <div
                            className={clsx(
                              "font-semibold",
                              (safeNum(item.ret_20d_pct) ?? 0) >= 0 ? "text-positive" : "text-negative",
                            )}
                          >
                            {safeSignedPct(item.ret_20d_pct)}
                          </div>
                          <div className="text-nano text-muted">
                            RSI {safeFixed(item.rsi_14, 0)}
                          </div>
                        </Td>
                        <Td align="right">
                          {sigList.length > 0 ? (
                            <Pill tone="positive">{sigList[0]}</Pill>
                          ) : (
                            <Pill tone={verdictTone(item.action_verdict)}>
                              {item.action_verdict === "STRONG_FOCUS"
                                ? "多维偏强"
                                : item.action_verdict === "PULLBACK_WATCH"
                                  ? "回踩观察"
                                  : item.action_verdict === "RISK_DEFENSE"
                                    ? "防守预警"
                                    : "中性震荡"}
                            </Pill>
                          )}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
                </TableWrap>
              </div>
            )}
          </Card>

          {/* Practical Workflow Guide Card */}
          <Card>
            <CardHeader
              title={
                <span className="inline-flex items-center gap-1.5">
                  <TrendingUp className="h-4 w-4 text-accent" aria-hidden />
                  <span>从「看懂」到「模拟盘验证」三步闭环</span>
                </span>
              }
            />
            <div className="space-y-2 border-t border-line px-4 py-3 text-micro text-inkSoft">
              <div className="flex items-start gap-2">
                <span className="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accentSoft text-nano font-bold text-accentStrong">
                  1
                </span>
                <div>
                  <strong className="text-ink">先挑高分标的：</strong>
                  在上方跨市场雷达按五维得分筛选（优先选趋势强、量价共振且未过热的标的）。
                </div>
              </div>
              <div className="flex items-start gap-2">
                <span className="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accentSoft text-nano font-bold text-accentStrong">
                  2
                </span>
                <div>
                  <strong className="text-ink">再看 2 年实证胜率：</strong>
                  核对左侧 6 大实战信号在过去 2 年次日开盘价成交下的真实胜率与盈亏比，拒绝拍脑袋追高。
                </div>
              </div>
              <div className="flex items-start gap-2">
                <span className="num mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accentSoft text-nano font-bold text-accentStrong">
                  3
                </span>
                <div>
                  <strong className="text-ink">保存沙箱或投入模拟盘：</strong>
                  访客可一键保存至本地模拟沙箱试跑；管理员可投入共享模拟盘自动跟踪与淘汰择优。
                </div>
              </div>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
