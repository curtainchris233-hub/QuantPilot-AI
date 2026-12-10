"use client";

/**
 * 03 个股研究 · 历史信号与仓位测算页签
 *
 * 1. 正式策略信号账本（`/api/engine/formal-signals`，与「信号与提醒」同源）；
 * 2. 当前所选周期 K 线技术结构参考点（明确标示为技术观察参考，与正式策略信号严格区分）；
 * 3. 零登录可交互「ATR 仓位与止损测算器」（基于真实日线 ATR(14) 实时计算止损/风险回报比/建议股数/仓位占比）；
 * 4. 管理员/模拟账户净值「生成交易计划」（`/api/engine/trade-plan`）清晰并存。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import clsx from "clsx";
import { Calculator, Compass, Lock, ShieldCheck } from "lucide-react";
import { ApiError, generateTradePlan, type Bar, type TradePlan } from "@/lib/api";
import { InfoTip, useToast } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Notice,
  Pill,
  QualityBadge,
  SegmentedTabs,
  fmtMoney,
  fmtNumber,
  fmtPct,
} from "@/components/ui";
import { fmtRiskReward } from "@/lib/format";
import { atrSeries, rsiSeries } from "@/lib/indicators";
import TradePlanModal from "@/components/TradePlanModal";
import type { ChartTab } from "./StockChartCard";
import type { StockDetail } from "./useStockDetail";
import { useStockBars } from "./useStockDetail";
import { StockSignalsCard } from "./StockSignalsCard";

const PLAN_STATUS_LABEL: Record<string, string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

type StructureTimeframe = "day" | "week" | "4h" | "1h";

const STRUCTURE_TF_OPTIONS: {
  id: StructureTimeframe;
  label: string;
  period: string;
  interval: string;
}[] = [
  { id: "day", label: "日线", period: "6mo", interval: "1d" },
  { id: "week", label: "周线", period: "2y", interval: "1wk" },
  { id: "4h", label: "4小时", period: "3mo", interval: "4h" },
  { id: "1h", label: "1小时", period: "3mo", interval: "1h" },
];

type StructureRefPoint = {
  id: string;
  date: string;
  kind: "BULL" | "BEAR" | "NEUTRAL";
  label: string;
  detail: string;
  price: number;
};

function sanitizeBars(bars: Bar[]): Bar[] {
  const byDate = new Map<string, Bar>();
  for (const b of Array.isArray(bars) ? bars : []) {
    if (
      b &&
      typeof b.date === "string" &&
      Number.isFinite(b.open) &&
      Number.isFinite(b.high) &&
      Number.isFinite(b.low) &&
      Number.isFinite(b.close) &&
      b.close > 0
    ) {
      byDate.set(b.date, b);
    }
  }
  return Array.from(byDate.values()).sort((a, b) => a.date.localeCompare(b.date));
}

/**
 * ATR(14)：走 @/lib/indicators 的 Wilder 口径（与后端 quant_core 同一定义）。
 * 此前这里是「最近 14 根 TR 的算术平均」，属于另一种 ATR；同一只股票在
 * 仓位测算器与其它页面会得到不同的止损距离。
 */
function computeAtr14(bars: Bar[]): number | null {
  const series = atrSeries(bars, 14);
  const last = series.length > 0 ? series[series.length - 1] : null;
  return typeof last === "number" && Number.isFinite(last) && last > 0 ? last : null;
}

function extractTechnicalStructurePoints(bars: Bar[]): StructureRefPoint[] {
  if (bars.length < 25) return [];
  const closes = bars.map((b) => b.close);
  const vols = bars.map((b) => (Number.isFinite(b.volume) ? b.volume : 0));

  const sma = (idx: number, win: number): number | null => {
    if (idx < win - 1) return null;
    let s = 0;
    for (let j = idx - win + 1; j <= idx; j += 1) s += closes[j];
    return s / win;
  };

  // RSI(14)：与后端/其它页面同一份 Wilder 实现（此前是 14 根涨跌幅的简单平均）。
  const rsiSeries14 = rsiSeries(closes, 14);
  const rsi14At = (idx: number): number | null => {
    if (idx < 0) return null;
    const value = rsiSeries14[idx];
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  };

  const events: StructureRefPoint[] = [];
  const startIdx = Math.max(21, bars.length - 60);

  for (let i = startIdx; i < bars.length; i += 1) {
    const cur = bars[i];
    const prev = bars[i - 1];
    const dateLabel = cur.date.replace("T", " ").replace(/Z$/, "").slice(0, 16);

    const ma5 = sma(i, 5);
    const ma5Prev = sma(i - 1, 5);
    const ma20 = sma(i, 20);
    const ma20Prev = sma(i - 1, 20);
    const ma60 = sma(i, 60);
    const ma60Prev = sma(i - 1, 60);

    let hi20Prev = -Infinity;
    for (let j = i - 20; j < i; j += 1) {
      if (bars[j].high > hi20Prev) hi20Prev = bars[j].high;
    }
    let avgVol20 = 0;
    for (let j = i - 20; j < i; j += 1) avgVol20 += vols[j];
    avgVol20 /= 20;
    const volRatio = avgVol20 > 0 ? vols[i] / avgVol20 : null;

    // 1. 20-bar high breakout
    if (cur.close > hi20Prev && prev.close <= hi20Prev) {
      events.push({
        id: `brk-${cur.date}`,
        date: dateLabel,
        kind: "BULL",
        label: "突破20周期前高",
        detail:
          volRatio && volRatio >= 1.3
            ? `收盘站上20周期高点，量比 ${volRatio.toFixed(1)}x`
            : "收盘突破近20周期区间高点",
        price: cur.close,
      });
      continue;
    }

    // 2. MA5 / MA20 cross
    if (ma5 !== null && ma5Prev !== null && ma20 !== null && ma20Prev !== null) {
      if (ma5 > ma20 && ma5Prev <= ma20Prev) {
        events.push({
          id: `gc-${cur.date}`,
          date: dateLabel,
          kind: "BULL",
          label: "均线短期金叉",
          detail: "MA5 上穿 MA20，短线动量转强",
          price: cur.close,
        });
        continue;
      }
      if (ma5 < ma20 && ma5Prev >= ma20Prev) {
        events.push({
          id: `dc-${cur.date}`,
          date: dateLabel,
          kind: "BEAR",
          label: "均线短期死叉",
          detail: "MA5 下穿 MA20，短线结构走弱",
          price: cur.close,
        });
        continue;
      }
    }

    // 3. MA60 break
    if (ma60 !== null && ma60Prev !== null && cur.close < ma60 && prev.close >= ma60Prev) {
      events.push({
        id: `ma60-${cur.date}`,
        date: dateLabel,
        kind: "BEAR",
        label: "跌破60周期均线",
        detail: "收盘跌破中期生命线，关注防守位",
        price: cur.close,
      });
      continue;
    }

    // 4. Bullish pullback to MA20
    if (
      ma20 !== null &&
      ma60 !== null &&
      ma20 > ma60 &&
      cur.low <= ma20 * 1.012 &&
      cur.close > ma20 &&
      cur.close >= cur.open
    ) {
      events.push({
        id: `pb-${cur.date}`,
        date: dateLabel,
        kind: "BULL",
        label: "回踩20周期均线企稳",
        detail: "多头排列中下探 MA20 收阳企稳",
        price: cur.close,
      });
      continue;
    }

    // 5. RSI extreme turn
    const rsi = rsi14At(i);
    const rsiPrev = rsi14At(i - 1);
    if (rsi !== null && rsiPrev !== null) {
      if (rsiPrev <= 28 && rsi > rsiPrev + 2) {
        events.push({
          id: `rsi-os-${cur.date}`,
          date: dateLabel,
          kind: "NEUTRAL",
          label: "RSI 超卖拐头",
          detail: `RSI(14) 自 ${rsiPrev.toFixed(0)} 回升至 ${rsi.toFixed(0)}`,
          price: cur.close,
        });
      } else if (rsiPrev >= 75 && rsi < rsiPrev - 2) {
        events.push({
          id: `rsi-ob-${cur.date}`,
          date: dateLabel,
          kind: "BEAR",
          label: "RSI 高位回落",
          detail: `RSI(14) 自 ${rsiPrev.toFixed(0)} 回落至 ${rsi.toFixed(0)}`,
          price: cur.close,
        });
      }
    }
  }

  return events.reverse().slice(0, 6);
}

function PlanRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/60 py-0.5">
      <dt className="text-muted">{label}</dt>
      <dd className="num shrink-0 text-right font-medium text-ink">{value}</dd>
    </div>
  );
}

function mapChartTabToStructureTf(tab?: ChartTab): StructureTimeframe {
  if (tab === "1h" || tab === "4h" || tab === "week") return tab;
  return "day";
}

export function StockStrategyTab({
  detail,
  canAccessPrivate,
  viewerReady,
  initialChartTab,
}: {
  detail: StockDetail;
  canAccessPrivate: boolean;
  viewerReady: boolean;
  initialChartTab?: ChartTab;
}) {
  const router = useRouter();
  const { toast } = useToast();
  const { symbol, currency, quote } = detail;

  // Structure reference timeframe (defaults to chartTab from main view)
  const [structTf, setStructTf] = useState<StructureTimeframe>(() =>
    mapChartTabToStructureTf(initialChartTab),
  );
  useEffect(() => {
    if (initialChartTab) {
      setStructTf(mapChartTabToStructureTf(initialChartTab));
    }
  }, [initialChartTab]);

  const activeTfSpec =
    STRUCTURE_TF_OPTIONS.find((opt) => opt.id === structTf) || STRUCTURE_TF_OPTIONS[0];
  const structBarsRes = useStockBars(symbol, activeTfSpec.period, activeTfSpec.interval);
  const dailyBarsRes = useStockBars(symbol, "3mo", "1d", structTf !== "day");

  const cleanStructBars = useMemo(() => sanitizeBars(structBarsRes.bars), [structBarsRes.bars]);
  const cleanDailyBars = useMemo(
    () => (structTf === "day" ? cleanStructBars : sanitizeBars(dailyBarsRes.bars)),
    [structTf, cleanStructBars, dailyBarsRes.bars],
  );

  const structurePoints = useMemo(
    () => extractTechnicalStructurePoints(cleanStructBars),
    [cleanStructBars],
  );

  // Zero-login ATR Position & Stop-Loss Calculator state
  const [capitalInput, setCapitalInput] = useState<string>("100000");
  const [riskPctInput, setRiskPctInput] = useState<string>("1.5");
  const [atrMult, setAtrMult] = useState<number>(2.0);
  const [rrTarget, setRrTarget] = useState<number>(2.5);

  const priceAvailable = Boolean(
    quote.data && typeof quote.data.price === "number" && quote.data.price > 0,
  );
  const latestDailyClose =
    cleanDailyBars.length > 0 ? cleanDailyBars[cleanDailyBars.length - 1].close : null;
  const entryRefPrice = priceAvailable && quote.data?.price ? quote.data.price : latestDailyClose;
  const atr14 = useMemo(() => computeAtr14(cleanDailyBars), [cleanDailyBars]);

  const atrCalc = useMemo(() => {
    if (!entryRefPrice || entryRefPrice <= 0 || !atr14 || atr14 <= 0) return null;
    const capital = Number(capitalInput);
    const riskPct = Number(riskPctInput);
    if (!Number.isFinite(capital) || capital <= 0 || !Number.isFinite(riskPct) || riskPct <= 0) {
      return null;
    }
    const clampedRiskPct = Math.min(20, Math.max(0.1, riskPct));
    const stopDistance = atr14 * atrMult;
    const stopPrice = Math.max(0.01, entryRefPrice - stopDistance);
    const actualRiskPerShare = Math.max(0.01, entryRefPrice - stopPrice);
    const stopPct = (actualRiskPerShare / entryRefPrice) * 100;
    const targetPrice = entryRefPrice + actualRiskPerShare * rrTarget;
    const targetPct = ((targetPrice - entryRefPrice) / entryRefPrice) * 100;
    const riskBudget = capital * (clampedRiskPct / 100);
    const rawShares = Math.floor(riskBudget / actualRiskPerShare);
    const maxAffordableShares = Math.floor(capital / entryRefPrice);
    const suggestedShares = Math.max(0, Math.min(rawShares, maxAffordableShares));
    const capitalCapped = rawShares > maxAffordableShares && maxAffordableShares > 0;
    const allocation = suggestedShares * entryRefPrice;
    const positionPct = capital > 0 ? (allocation / capital) * 100 : 0;
    const actualMaxLoss = suggestedShares * actualRiskPerShare;
    return {
      entryRefPrice,
      atr14,
      atrPct: (atr14 / entryRefPrice) * 100,
      stopPrice,
      stopPct,
      targetPrice,
      targetPct,
      riskBudget,
      suggestedShares,
      allocation,
      positionPct,
      actualMaxLoss,
      capitalCapped,
    };
  }, [entryRefPrice, atr14, capitalInput, riskPctInput, atrMult, rrTarget]);

  // Admin account trade plan state
  const [plan, setPlan] = useState<TradePlan | null>(null);
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);
  const [planOpen, setPlanOpen] = useState(false);

  useEffect(() => {
    setPlan(null);
    setPlanError(null);
    setPlanOpen(false);
  }, [symbol]);

  const nextLoginUrl = `/login?next=${encodeURIComponent(`/stock/${encodeURIComponent(symbol)}?tab=signals`)}`;

  const makePlan = useCallback(async () => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      router.push(nextLoginUrl);
      return;
    }
    setPlanLoading(true);
    setPlanError(null);
    try {
      const result = await generateTradePlan(symbol);
      if ((result.symbol || "").toUpperCase() !== symbol) return;
      setPlan(result);
      if (result.status === "PENDING") {
        setPlanOpen(true);
      } else {
        toast({
          tone: "warn",
          title: "交易计划暂无法执行",
          description: result.reason || "下方已列出原因",
        });
      }
    } catch (error) {
      const err = error as ApiError;
      const message = `${err.message}${err.code ? `（${err.code}）` : ""}`;
      setPlanError(message);
      toast({ tone: "danger", title: "生成交易计划失败", description: message });
    } finally {
      setPlanLoading(false);
    }
  }, [canAccessPrivate, nextLoginUrl, router, symbol, toast, viewerReady]);

  const signals = detail.signals.data;
  const safePlan = priceAvailable ? plan : null;

  return (
    <div className="min-w-0 space-y-3.5">
      {/* 1. Formal strategy signal ledger */}
      <StockSignalsCard
        symbol={symbol}
        items={signals?.items ?? []}
        loading={detail.signals.loading}
        error={detail.signals.error}
        formalCount={signals?.formalCount ?? 0}
        researchCount={signals?.researchCount ?? 0}
        limit={12}
        footer="full"
      />

      {/* 2. Technical structure reference points (strictly separated from formal signals) */}
      <Card className="min-w-0">
        <CardHeader
          className="!px-3.5 !pb-2 !pt-3"
          title={
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <Compass className="h-4 w-4 text-accent" aria-hidden />
              <span>技术结构参考点（{activeTfSpec.label}）</span>
              <Pill tone="neutral">技术观察参考 · 非正式策略信号</Pill>
              <InfoTip text="基于当前所选周期的真实闭合 K 线实时识别突破、均线交叉、回踩与 RSI 极值拐点；仅作走势结构复盘参考，与上方正式策略信号账本严格隔离。" />
            </span>
          }
          aside={
            <SegmentedTabs
              ariaLabel="技术结构参考周期"
              size="xs"
              value={structTf}
              onChange={(v) => setStructTf(v as StructureTimeframe)}
              items={STRUCTURE_TF_OPTIONS.map((o) => ({ id: o.id, label: o.label }))}
            />
          }
        />

        <div className="border-t border-line px-3.5 py-3">
          {structBarsRes.loading && cleanStructBars.length === 0 ? (
            <LoadingBlock label={`正在读取 ${symbol} ${activeTfSpec.label} K 线结构…`} rows={3} />
          ) : structurePoints.length === 0 ? (
            <EmptyBlock
              title={`近期 ${activeTfSpec.label} 未出现显著结构拐点`}
              description="当前窗口内未触发突破、均线交叉或超买超卖拐点，可切换其他周期观察。"
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] text-left text-label">
                <thead>
                  <tr className="border-b border-line text-nano text-muted">
                    <th className="py-1.5 pr-2 font-medium">K 线时间</th>
                    <th className="py-1.5 pr-2 font-medium">结构形态</th>
                    <th className="py-1.5 pr-2 font-medium">技术特征说明</th>
                    <th className="py-1.5 text-right font-medium">参考收盘价</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {structurePoints.map((pt) => (
                    <tr key={pt.id} className="hover:bg-panelAlt/40">
                      <td className="num py-2 pr-2 whitespace-nowrap text-micro text-muted">{pt.date}</td>
                      <td className="py-2 pr-2 whitespace-nowrap">
                        <Badge
                          tone={
                            pt.kind === "BULL" ? "positive" : pt.kind === "BEAR" ? "negative" : "neutral"
                          }
                        >
                          {pt.label}
                        </Badge>
                      </td>
                      <td className="py-2 pr-2 text-micro text-inkSoft">{pt.detail}</td>
                      <td className="num py-2 text-right whitespace-nowrap text-micro font-semibold text-ink">
                        {fmtMoney(pt.price, 2, currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>

      {/* 3. Zero-login Interactive ATR Position & Stop-Loss Calculator */}
      <Card className="min-w-0">
        <CardHeader
          className="!px-3.5 !pb-2 !pt-3"
          title={
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <Calculator className="h-4 w-4 text-accent" aria-hidden />
              <span>ATR 仓位与止损测算器</span>
              <Pill tone="accent">免登录实时测算</Pill>
              <InfoTip text="按 14 日真实波幅（ATR14）测算波动止损距离与固定风险预算仓位：建议股数 = ⌊假设资金 × 单笔风险比例 ÷ (ATR × 倍数)⌋，并受总资金上限约束。仅作研究风控模拟，不执行下单。" />
            </span>
          }
          aside={
            atr14 !== null && entryRefPrice !== null ? (
              <span className="num text-nano text-muted">
                参考价 <strong className="text-ink">{fmtMoney(entryRefPrice, 2, currency)}</strong> · ATR(14){" "}
                <strong className="text-ink">{fmtMoney(atr14, 2, currency)}</strong> (
                {((atr14 / entryRefPrice) * 100).toFixed(2)}%)
              </span>
            ) : null
          }
        />

        <div className="space-y-3 border-t border-line px-3.5 py-3">
          {/* Interactive Controls */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1">
              <label htmlFor="atr-capital-input" className="block text-nano font-medium text-muted">
                假设资金（{currency}）
              </label>
              <input
                id="atr-capital-input"
                type="number"
                min={1000}
                step={1000}
                value={capitalInput}
                onChange={(e) => setCapitalInput(e.target.value)}
                className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro font-medium text-ink focus:border-accent focus:outline-none"
              />
              <div className="flex flex-wrap gap-1">
                {[50000, 100000, 500000].map((v) => (
                  <button
                    key={v}
                    type="button"
                    onClick={() => setCapitalInput(String(v))}
                    className={clsx(
                      "rounded-pill border px-2 py-0.5 text-[10px] font-medium transition-colors",
                      Number(capitalInput) === v
                        ? "border-accent bg-accentSoft text-accentStrong"
                        : "border-line bg-panelAlt/60 text-muted hover:text-ink",
                    )}
                  >
                    {v >= 10000 ? `${v / 10000}万` : v}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-1">
              <label htmlFor="atr-risk-pct-input" className="block text-nano font-medium text-muted">
                单笔风险比例（%）
              </label>
              <input
                id="atr-risk-pct-input"
                type="number"
                min={0.1}
                max={20}
                step={0.25}
                value={riskPctInput}
                onChange={(e) => setRiskPctInput(e.target.value)}
                className="num h-8 w-full rounded-control border border-line bg-panelSolid px-2.5 text-micro font-medium text-ink focus:border-accent focus:outline-none"
              />
              <div className="flex flex-wrap gap-1">
                {[0.5, 1, 1.5, 2].map((v) => (
                  <button
                    key={v}
                    type="button"
                    onClick={() => setRiskPctInput(String(v))}
                    className={clsx(
                      "num rounded-pill border px-2 py-0.5 text-[10px] font-medium transition-colors",
                      Number(riskPctInput) === v
                        ? "border-accent bg-accentSoft text-accentStrong"
                        : "border-line bg-panelAlt/60 text-muted hover:text-ink",
                    )}
                  >
                    {v}%
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-1">
              <span className="block text-nano font-medium text-muted">ATR 止损倍数</span>
              <div className="grid grid-cols-4 gap-1">
                {[1.5, 2.0, 2.5, 3.0].map((m) => (
                  <button
                    key={m}
                    type="button"
                    aria-pressed={atrMult === m}
                    onClick={() => setAtrMult(m)}
                    className={clsx(
                      "pressable num h-8 rounded-control border text-micro font-semibold transition-colors",
                      atrMult === m
                        ? "border-accent bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-inkSoft hover:border-accent/40",
                    )}
                  >
                    {m.toFixed(1)}x
                  </button>
                ))}
              </div>
              <div className="text-[10px] text-muted">倍数越大止损越宽，单次仓位越轻</div>
            </div>

            <div className="space-y-1">
              <span className="block text-nano font-medium text-muted">目标风险回报比</span>
              <div className="grid grid-cols-3 gap-1">
                {[2.0, 2.5, 3.0].map((r) => (
                  <button
                    key={r}
                    type="button"
                    aria-pressed={rrTarget === r}
                    onClick={() => setRrTarget(r)}
                    className={clsx(
                      "pressable num h-8 rounded-control border text-micro font-semibold transition-colors",
                      rrTarget === r
                        ? "border-accent bg-accentSoft text-accentStrong"
                        : "border-line bg-panelSolid text-inkSoft hover:border-accent/40",
                    )}
                  >
                    1:{r.toFixed(1)}
                  </button>
                ))}
              </div>
              <div className="text-[10px] text-muted">按止损距离等比测算目标价位</div>
            </div>
          </div>

          {/* Calculated Readout */}
          {atrCalc ? (
            <div className="space-y-2">
              <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
                <div className="rounded-subcard border border-line/80 bg-panelAlt/45 px-3 py-2">
                  <div className="text-nano text-muted">参考止损价（-{atrMult.toFixed(1)} ATR）</div>
                  <div className="num mt-0.5 text-lead font-bold text-down">
                    {fmtMoney(atrCalc.stopPrice, 2, currency)}
                  </div>
                  <div className="num text-nano text-muted">
                    距现价 -{atrCalc.stopPct.toFixed(2)}%
                  </div>
                </div>

                <div className="rounded-subcard border border-line/80 bg-panelAlt/45 px-3 py-2">
                  <div className="text-nano text-muted">参考目标价 · 风险回报比</div>
                  <div className="num mt-0.5 text-lead font-bold text-up">
                    {fmtMoney(atrCalc.targetPrice, 2, currency)}
                  </div>
                  <div className="num text-nano text-muted">
                    1 : {rrTarget.toFixed(1)}（{fmtPct(atrCalc.targetPct)}）
                  </div>
                </div>

                <div className="rounded-subcard border border-line/80 bg-panelAlt/45 px-3 py-2">
                  <div className="text-nano text-muted">建议参考股数</div>
                  <div className="num mt-0.5 text-lead font-bold text-ink">
                    {fmtNumber(atrCalc.suggestedShares, 0)} 股
                  </div>
                  <div className="num text-nano text-muted">
                    单笔风险预算 {fmtMoney(atrCalc.riskBudget, 0, currency)}
                  </div>
                </div>

                <div className="rounded-subcard border border-line/80 bg-panelAlt/45 px-3 py-2">
                  <div className="text-nano text-muted">预计占用资金与仓位占比</div>
                  <div className="num mt-0.5 text-lead font-bold text-ink">
                    {atrCalc.positionPct.toFixed(1)}%
                  </div>
                  <div className="num text-nano text-muted">
                    {fmtMoney(atrCalc.allocation, 0, currency)}
                    {atrCalc.capitalCapped ? " · 已触资金上限" : ""}
                  </div>
                </div>
              </div>
              <div className="text-nano text-muted">
                提示：测算结果基于最新收盘/参考价与近 14 日真实波幅（ATR14）动态推演，实际最大止损敞口约{" "}
                <span className="num font-medium text-inkSoft">
                  {fmtMoney(atrCalc.actualMaxLoss, 0, currency)}
                </span>
                ；仅作仓位风控参考，不构成买卖建议。
              </div>
            </div>
          ) : (
            <div className="rounded-subcard border border-dashed border-line px-3 py-3 text-center text-micro text-muted">
              {dailyBarsRes.loading || structBarsRes.loading
                ? `正在读取 ${symbol} 日线波幅（ATR14）…`
                : "需至少 15 根有效日线与大于 0 的假设资金/风险比例方可实时测算 ATR 止损仓位。"}
            </div>
          )}
        </div>
      </Card>

      {/* 4. Admin / Authenticated Account Trade Plan (coexists cleanly with ATR calculator) */}
      <Card className="min-w-0">
        <CardHeader
          className="!px-3.5 !pb-2 !pt-3"
          title={
            <span className="inline-flex flex-wrap items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              <span>账户交易计划（按模拟账户实际净值生成）</span>
              <InfoTip text="结合模拟账户当前净值、可用现金与组合风控规则生成可执行复核单；固定风控规则生成，不是 AI 研报结论。" />
            </span>
          }
          aside={
            <Button
              variant={canAccessPrivate ? "primary" : "secondary"}
              size="sm"
              onClick={makePlan}
              loading={planLoading}
              icon={!canAccessPrivate ? <Lock className="h-3.5 w-3.5" aria-hidden /> : undefined}
            >
              {plan ? "重新生成" : canAccessPrivate ? "生成交易计划" : "登录后按账户生成"}
            </Button>
          }
        />

        {planError ? (
          <div className="border-t border-line px-3.5 py-2.5">
            <Notice tone="warn" title="无法生成交易计划">
              {planError}
            </Notice>
          </div>
        ) : null}

        {!safePlan ? (
          <div className="border-t border-line px-3.5 py-3">
            {plan && !priceAvailable ? (
              <Notice tone="danger" title="行情不可用，不展示计划价位">
                当前报价不可用，页面不再显示入场价、止损价与股数。
              </Notice>
            ) : canAccessPrivate ? (
              <EmptyBlock
                title="尚未生成账户交易计划"
                description="点击右上「生成交易计划」，按当前模拟账户权益与风控预算生成可复核订单草案。"
                action={
                  <Button variant="secondary" size="sm" onClick={makePlan} loading={planLoading}>
                    立即生成
                  </Button>
                }
              />
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro text-muted">
                <span>
                  上方 ATR 仓位测算器已对所有访客开放；登录管理员或本地研究模式后，可联动模拟账户实际净值生成并复核风控交易计划。
                </span>
                <Button variant="secondary" size="sm" onClick={makePlan}>
                  登录解锁账户计划
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2 border-t border-line px-3.5 py-3">
            <div className="flex flex-wrap items-center gap-1.5 text-micro text-muted">
              <Pill tone={safePlan.status === "PENDING" ? "accent" : "negative"}>
                {PLAN_STATUS_LABEL[safePlan.status] || safePlan.status}
              </Pill>
              <Pill tone="neutral">{safePlan.horizon}</Pill>
              <Pill tone="neutral">固定风控规则</Pill>
              {safePlan.price_quality ? (
                <QualityBadge quality={safePlan.price_quality} asOf={safePlan.price_as_of} />
              ) : null}
            </div>
            {safePlan.reason ? <Notice tone="warn">{safePlan.reason}</Notice> : null}
            {safePlan.rule_disclosure_zh ? (
              <p className="text-nano leading-relaxed text-muted">{safePlan.rule_disclosure_zh}</p>
            ) : null}
            {safePlan.fallback_used?.length ? (
              <p className="text-nano leading-relaxed text-caution">
                本次使用兜底口径：
                {safePlan.fallback_used
                  .map((code) =>
                    code === "risk_floor_1pct"
                      ? "结构风险不足，按收盘价 1% 计最小风险距离"
                      : code === "target_close_plus_5pct"
                        ? "没有结构高点，按收盘价 +5% 作为最低参考"
                        : code,
                  )
                  .join("；")}
              </p>
            ) : null}
            {safePlan.status === "PENDING" ? (
              <>
                <dl className="grid gap-x-5 gap-y-1 text-label sm:grid-cols-2 xl:grid-cols-3">
                  <PlanRow label="入场参考价" value={fmtMoney(safePlan.entry_price, 2, currency)} />
                  <PlanRow label="止损价" value={fmtMoney(safePlan.stop_loss, 2, currency)} />
                  <PlanRow label="第一目标价" value={fmtMoney(safePlan.target_1, 2, currency)} />
                  <PlanRow label="第二目标价" value={fmtMoney(safePlan.target_2, 2, currency)} />
                  <PlanRow label="风险收益比" value={fmtRiskReward(safePlan.risk_reward_ratio)} />
                  <PlanRow
                    label="建议股数"
                    value={safePlan.suggested_shares == null ? "不可用" : `${safePlan.suggested_shares} 股`}
                  />
                  <PlanRow label="预计占用资金" value={fmtMoney(safePlan.estimated_allocation, 2, currency)} />
                  <PlanRow label="单笔风险预算" value={fmtMoney(safePlan.max_risk_dollars, 2, "USD")} />
                  <PlanRow label="账户权益" value={fmtMoney(safePlan.account_equity, 2, "USD")} />
                  <PlanRow label="可用现金" value={fmtMoney(safePlan.cash_available, 2, "USD")} />
                  <PlanRow label="计划有效期" value={safePlan.expiry_date || "不可用"} />
                </dl>
                {safePlan.thesis ? (
                  <Notice tone="info" title="计划说明（规则生成）">
                    {safePlan.thesis}
                  </Notice>
                ) : null}
                {safePlan.invalidation_condition ? (
                  <Notice tone="warn" title="失效条件">
                    {safePlan.invalidation_condition}
                  </Notice>
                ) : null}
                <div>
                  <Button variant="primary" size="sm" onClick={() => setPlanOpen(true)}>
                    复核并模拟下单
                  </Button>
                </div>
              </>
            ) : (
              <p className="text-micro text-muted">
                当前计划状态为「{PLAN_STATUS_LABEL[safePlan.status] || safePlan.status}」，没有可执行的股数与价位，
                因此不提供下单入口。
              </p>
            )}
          </div>
        )}
      </Card>

      <TradePlanModal
        plan={safePlan}
        open={Boolean(safePlan && planOpen)}
        onClose={() => setPlanOpen(false)}
        onExecuted={() => void detail.refreshAll()}
      />
    </div>
  );
}
