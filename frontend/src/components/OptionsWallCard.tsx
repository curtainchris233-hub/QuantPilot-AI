"use client";

import clsx from "clsx";
import { ShieldAlert, TrendingDown, TrendingUp } from "lucide-react";
import { InfoTip } from "@/components/motion";
import { Card, CardHeader, Pill } from "@/components/ui";
import type { OptionsWallResponse } from "@/lib/api";

function fmtPremium(val: number): string {
  if (val >= 1_000_000) return `$${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 1_000) return `$${(val / 1_000).toFixed(0)}k`;
  return `$${val.toFixed(0)}`;
}

export function OptionsWallCard({ data }: { data: OptionsWallResponse }) {
  if (!data.supported || !data.available) return null;

  const spot = data.spot_price;
  const expLow = data.expected_low;
  const expHigh = data.expected_high;
  const hasRange =
    typeof spot === "number" &&
    typeof expLow === "number" &&
    typeof expHigh === "number" &&
    expHigh > expLow;

  const spotPct = hasRange
    ? Math.max(8, Math.min(92, ((spot - expLow) / (expHigh - expLow)) * 100))
    : 50;

  const tone: "positive" | "negative" | "caution" | "neutral" =
    data.sentiment_tone === "positive"
      ? "positive"
      : data.sentiment_tone === "negative"
        ? "negative"
        : data.sentiment_tone === "caution"
          ? "caution"
          : "neutral";

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex items-center gap-1.5">
            <span>美股期权主力墙与本周预期波动带</span>
            <InfoTip text="自动优选 2~11 天周五主周期，过滤 $0.05 以下废约与深度实值换仓单；综合 PCR 按 0.45 成交量 + 0.55 方向性权利金加权，Expected Move 按平值跨式 × 0.85 测算。" />
          </span>
        }
        description={
          data.expiration
            ? `主力到期日 ${data.expiration}${data.days_to_expiry ? `（约 ${data.days_to_expiry} 天）` : ""}${data.is_inverse_etf ? " · 反向 ETF 语义已自动校准" : ""}`
            : undefined
        }
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={tone}>{data.sentiment_zh || "期权均衡"}</Pill>
            {data.atm_iv_pct != null ? (
              <Pill tone="neutral">IV {data.atm_iv_pct.toFixed(1)}%</Pill>
            ) : null}
          </div>
        }
      />

      <div className="space-y-3 px-4 pb-4">
        {/* Call Wall / Put Wall / Directional PCR summary row */}
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <div className="rounded-subcard border border-line/70 bg-panelSolid px-3 py-2.5">
            <div className="flex items-center justify-between text-micro text-muted">
              <span className="inline-flex items-center gap-1 font-medium text-positive">
                <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                Call 主力墙（上方阻力）
              </span>
              {data.call_wall?.unusual_opening ? (
                <Pill tone="accent">新开异动</Pill>
              ) : null}
            </div>
            {data.call_wall ? (
              <>
                <div className="num mt-1 text-base font-semibold text-ink">
                  ${data.call_wall.strike.toFixed(2)}
                </div>
                <div className="num mt-0.5 text-nano text-muted">
                  {data.call_wall.volume.toLocaleString("en-US")} 张 ·{" "}
                  {fmtPremium(data.call_wall.dollar_premium)}
                </div>
              </>
            ) : (
              <div className="mt-1 text-micro text-muted">暂无显著异动</div>
            )}
          </div>

          <div className="rounded-subcard border border-line/70 bg-panelSolid px-3 py-2.5">
            <div className="flex items-center justify-between text-micro text-muted">
              <span className="inline-flex items-center gap-1 font-medium text-negative">
                <TrendingDown className="h-3.5 w-3.5" aria-hidden />
                Put 主力墙（下方支撑）
              </span>
              {data.put_wall?.unusual_opening ? (
                <Pill tone="caution">新开异动</Pill>
              ) : null}
            </div>
            {data.put_wall ? (
              <>
                <div className="num mt-1 text-base font-semibold text-ink">
                  ${data.put_wall.strike.toFixed(2)}
                </div>
                <div className="num mt-0.5 text-nano text-muted">
                  {data.put_wall.volume.toLocaleString("en-US")} 张 ·{" "}
                  {fmtPremium(data.put_wall.dollar_premium)}
                </div>
              </>
            ) : (
              <div className="mt-1 text-micro text-muted">暂无显著异动</div>
            )}
          </div>

          <div className="rounded-subcard border border-line/70 bg-panelSolid px-3 py-2.5">
            <div className="flex items-center justify-between text-micro text-muted">
              <span className="inline-flex items-center gap-1 font-medium text-ink">
                <ShieldAlert className="h-3.5 w-3.5 text-accent" aria-hidden />
                方向性综合 PCR
              </span>
              <span className="num text-nano text-muted">
                量 {data.volume_pcr?.toFixed(2) ?? "—"} / 额 {data.dollar_pcr?.toFixed(2) ?? "—"}
              </span>
            </div>
            <div className="num mt-1 text-base font-semibold text-ink">
              {data.effective_pcr != null ? data.effective_pcr.toFixed(2) : "—"}
            </div>
            <div className="num mt-0.5 text-nano text-muted">
              Call {fmtPremium(data.call_dollar_premium ?? 0)} · Put{" "}
              {fmtPremium(data.put_dollar_premium ?? 0)}
            </div>
          </div>
        </div>

        {/* Weekly Expected Move Band Visualizer */}
        {hasRange && data.expected_move_pct != null ? (
          <div className="rounded-subcard border border-accent/20 bg-accentSoft/25 px-3.5 py-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
              <span className="font-medium text-ink">
                本周预期波动区间
                <InfoTip text="由平值期权组合隐含波动估算（Expected Move），代表市场对本周涨跌幅度的共识区间。" />
              </span>
              <span className="num font-semibold text-accentStrong">
                ±{data.expected_move_pct.toFixed(1)}%（${expLow.toFixed(2)} ~ ${expHigh.toFixed(2)}）
              </span>
            </div>
            <div className="relative mt-2.5 h-2 rounded-full bg-gradient-to-r from-negative/25 via-accent/25 to-positive/25">
              <div
                className={clsx(
                  "absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-accent shadow-sm",
                )}
                style={{ left: `${spotPct}%` }}
                title={`当前参考价 $${spot.toFixed(2)}`}
              />
            </div>
            <div className="num mt-1.5 flex items-center justify-between text-nano text-muted">
              <span>下轨 ${expLow.toFixed(2)}</span>
              <span className="font-semibold text-ink">现价 ${spot.toFixed(2)}</span>
              <span>上轨 ${expHigh.toFixed(2)}</span>
            </div>
          </div>
        ) : null}
      </div>
    </Card>
  );
}
