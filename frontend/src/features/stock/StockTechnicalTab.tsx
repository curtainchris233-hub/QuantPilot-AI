"use client";

/**
 * 07 个股详情 · 技术分析页签
 *
 * 原版个股页的技术能力全部保留在这里：大图 K 线、评分分项（时机/风险）、
 * 支撑压力阶梯、订单流透镜、期权异动墙、15 日历史相似情景带。
 * 这些接口与 02 K线趋势 / 03 投研分析 调的是同一批地址，口径一致。
 */

import Link from "next/link";
import { Info, Sparkles } from "lucide-react";
import {
  fetchOptionsWall,
  fetchSrAnchors,
  fetchSymbolPrediction,
  type OptionsWallResponse,
  type SrAnchorResponse,
  type SymbolPredictionResponse,
} from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { InfoTip } from "@/components/motion";
import { Card, CardHeader, Pill } from "@/components/ui";
import {
  DynamicOrderflowLensCard as OrderflowLensCard,
  DynamicScoreBreakdownChart as ScoreBreakdownChart,
  DynamicSpacetimeProjectionChart as SpacetimeProjectionChart,
} from "@/components/charts/dynamicCharts";
import { OptionsWallCard } from "@/components/OptionsWallCard";
import { SrAnchorLadderCard } from "@/components/SrAnchorLadderCard";
import { MARKET_NAME_ZH } from "./stockHelpers";
import type { StockDetail } from "./useStockDetail";
import { StockChartCard } from "./StockChartCard";
import { StockReplayScorecardPanel } from "./StockReplayScorecardPanel";
import { StockScoreBreakdownCard } from "./StockScoreDetail";

export function StockTechnicalTab({
  detail,
  showChart = true,
}: {
  detail: StockDetail;
  showChart?: boolean;
}) {
  const { symbol, currency, quote } = detail;
  const priceAvailable = Boolean(quote.data && typeof quote.data.price === "number" && quote.data.price > 0);

  const srRes = useResource<SrAnchorResponse>({
    queryKey: ["stock", "sr-anchors", symbol],
    queryFn: () => fetchSrAnchors(symbol, false),
    freshness: "slow",
    enabled: Boolean(symbol) && priceAvailable,
  });
  const optionsRes = useResource<OptionsWallResponse>({
    queryKey: ["stock", "options-wall", symbol],
    queryFn: () => fetchOptionsWall(symbol, false),
    freshness: "slow",
    enabled: Boolean(symbol) && priceAvailable,
  });
  const predictionRes = useResource<SymbolPredictionResponse>({
    queryKey: ["stock", "prediction", symbol],
    queryFn: ({ signal }) => fetchSymbolPrediction(symbol, true, { signal }),
    freshness: "slow",
    enabled: Boolean(symbol) && priceAvailable,
  });

  const score = detail.score.data;
  const prediction = predictionRes.data;

  return (
    <div className="min-w-0 space-y-3">
      {showChart ? <StockChartCard detail={detail} height={330} showRanges /> : null}

      <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-2 xl:items-start">
        {score && !detail.score.unavailable ? (
          <Card className="min-w-0">
            <CardHeader
              className="!px-3.5 !pb-2 !pt-3"
              title={
                <span className="inline-flex items-center gap-1.5">
                  <span>三维因子拆解</span>
                  <InfoTip text="基于真实财报质量、技术结构与波动回撤因子的子项分布。" />
                </span>
              }
            />
            <div className="border-t border-line px-3 py-3">
              <ScoreBreakdownChart score={score} />
            </div>
          </Card>
        ) : (
          <Card className="min-w-0">
            <CardHeader className="!px-3.5 !pb-2 !pt-3" title="三维因子拆解" />
            <p className="border-t border-line px-3.5 py-3 text-micro text-muted">
              当前标的评分暂不可用，待行情与因子输入补全后展示拆解图。
            </p>
          </Card>
        )}
        <StockScoreBreakdownCard
          score={score}
          dimensions={["timing", "risk"]}
          title="交易时机与风险分项"
          description="基于日线量价动量与波动回撤因子"
        />
      </div>

      {priceAvailable && srRes.data?.available ? <SrAnchorLadderCard data={srRes.data} /> : null}

      {priceAvailable ? <OrderflowLensCard symbol={symbol} currency={currency} /> : null}

      {optionsRes.data?.supported && optionsRes.data?.available ? (
        <OptionsWallCard data={optionsRes.data} />
      ) : priceAvailable && !optionsRes.loading ? (
        <Card className="min-w-0">
          <CardHeader
            className="!px-3.5 !pb-2 !pt-3"
            title={
              <span className="inline-flex items-center gap-1.5">
                <span>期权主力墙与预期波动带</span>
                <InfoTip text="仅适用于具备活跃美股期权链的标的，用于观察主力 Call/Put 压力支撑与平值跨式隐含波动区间。" />
              </span>
            }
            aside={
              <Pill tone="neutral">
                {detail.marketCode === "US" ? "期权链暂未覆盖" : "不适用该市场"}
              </Pill>
            }
          />
          <div className="flex items-start gap-2 border-t border-line px-3.5 py-3 text-micro text-muted">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-mutedSoft" aria-hidden />
            <span>
              {detail.marketCode !== "US"
                ? `${symbol} 属于${MARKET_NAME_ZH[detail.marketCode]}，美股期权主力墙不适用；可结合上方支撑阻力阶梯与量价筹码结构评估波动边界。`
                : optionsRes.data?.reason ||
                  "当前快照通道暂未提供该标的的实时期权链数据，可结合上方支撑阻力阶梯与量价筹码分析评估关键价位。"}
            </span>
          </div>
        </Card>
      ) : null}

      {priceAvailable && prediction?.available && prediction.spacetime_15d?.available ? (
        <Card className="min-w-0">
          <CardHeader
            className="!px-3.5 !pb-2 !pt-3"
            title={
              <span className="inline-flex flex-wrap items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                <span>15 日历史相似情景带</span>
              </span>
            }
            aside={
              <Link
                href={`/stock/${encodeURIComponent(symbol)}?tab=research`}
                className="text-micro font-medium text-accentStrong hover:underline"
              >
                查看 AI 深度研报 →
              </Link>
            }
          />
          <div className="border-t border-line px-3 py-3">
            <div className="mb-2 flex flex-wrap items-center gap-1.5">
              {prediction.prediction ? (
                <Pill
                  tone={
                    prediction.quality_gate && !prediction.quality_gate.passed
                      ? "caution"
                      : prediction.prediction.direction === "BULLISH_SWING"
                        ? "positive"
                        : prediction.prediction.direction === "BEARISH_RISK"
                          ? "negative"
                          : "neutral"
                  }
                >
                  {prediction.quality_gate && !prediction.quality_gate.passed
                    ? `${prediction.quality_gate.label_zh} · 仅作研究参考`
                    : `${prediction.prediction.direction_label_zh} · 上行 ${(prediction.prediction.up_probability * 100).toFixed(0)}% / 回撤 ${(prediction.prediction.down_probability * 100).toFixed(0)}%`}
                </Pill>
              ) : null}
            </div>
            <SpacetimeProjectionChart
              projection={prediction.spacetime_15d}
              symbol={symbol}
              height={240}
            />
          </div>
        </Card>
      ) : null}
      {priceAvailable ? <StockReplayScorecardPanel symbol={symbol} /> : null}
    </div>
  );
}
