"use client";

import { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import { Flame } from "lucide-react";
import { fetchMarketTemperature, type MarketTemperatureResponse } from "@/lib/api";
import { InfoTip, MotionBar } from "@/components/motion";
import { Card, CardHeader, DeltaText, Pill, fmtNumber, type PillTone } from "@/components/ui";

function leadTone(state?: string): PillTone {
  if (state === "RISK_ON_LEAD") return "positive";
  if (state === "RISK_OFF_LEAD") return "negative";
  return "neutral";
}

function barColorClass(key: string, score: number, capped: boolean): string {
  if (capped) return "bg-gradient-to-r from-[#D98A2B] to-[#C73249]";
  if (key.includes("bubble")) {
    if (score >= 70) return "bg-gradient-to-r from-[#F59E0B] to-[#C73249]";
    if (score >= 52) return "bg-gradient-to-r from-[#45B9F5] to-[#F59E0B]";
    return "bg-gradient-to-r from-[#26C9BF] to-[#2486EC]";
  }
  if (score >= 68) return "bg-gradient-to-r from-[#26C9BF] to-[#13834F]";
  return "bg-gradient-to-r from-[#8AA3BE] to-[#2486EC]";
}

export function MarketThermometerCard({ refreshSignal = 0 }: { refreshSignal?: number }) {
  const [data, setData] = useState<MarketTemperatureResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async (force = false) => {
    try {
      const res = await fetchMarketTemperature(force);
      setData(res);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(refreshSignal > 0);
  }, [load, refreshSignal]);

  const sentinel = data?.futures_sentinel;

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex items-center gap-1.5">
            <Flame className="h-3.5 w-3.5 text-accent" aria-hidden />
            <span>期货先导哨 & 四维温度计</span>
            <InfoTip text="顶部追踪 NQ=F / ES=F 24H 夜盘先导（不混入可交易股票池）；下方四维温度计严格采用纯美股口径，已剔除加密、黄金、美债及反向/波动率 ETF（零跨资产污染），VIX 倒挂期抄底温度硬封顶 ≤50。" />
          </span>
        }
        aside={
          sentinel ? (
            <Pill tone={leadTone(sentinel.lead_state)}>{sentinel.lead_badge_zh}</Pill>
          ) : (
            <Pill tone="neutral">{loading ? "测温中…" : "暂缺"}</Pill>
          )
        }
      />

      <div className="min-h-[245px] space-y-2.5 px-4 pb-3.5">
        {loading && !data ? (
          <div
            className="space-y-2.5 pt-1"
            role="status"
            aria-busy="true"
            aria-label="正在加载期货先导哨与四维温度计"
          >
            <div className="grid grid-cols-2 gap-2">
              <div className="glacier-skeleton h-14 rounded-subcard" />
              <div className="glacier-skeleton h-14 rounded-subcard" />
            </div>
            <div className="glacier-skeleton h-8 rounded-control" />
            <div className="glacier-skeleton h-8 rounded-control" />
            <div className="glacier-skeleton h-8 rounded-control" />
            <div className="glacier-skeleton h-8 rounded-control" />
          </div>
        ) : null}

        {/* 24H Index Futures Lead Sentinel (NQ=F / ES=F) */}
        {sentinel?.contracts?.length ? (
          <div className="grid grid-cols-2 gap-2">
            {sentinel.contracts.map((c) => (
              <div
                key={c.symbol}
                className="glass-subcard flex flex-col justify-between px-2.5 py-2 text-micro"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-medium text-inkSoft">{c.name_zh}</span>
                  <span className="num text-nano text-muted">{c.symbol}</span>
                </div>
                <div className="mt-1 flex items-baseline justify-between gap-1">
                  <span className="num text-[14px] font-bold text-ink">
                    {c.available && c.spot !== null ? fmtNumber(c.spot, 1) : "—"}
                  </span>
                  {c.available && c.change_1d_pct !== null ? (
                    <DeltaText value={c.change_1d_pct} />
                  ) : (
                    <span className="text-nano text-muted">不可用</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {/* 4D Pure-Equity Bubble / Bottom Scores */}
        {data?.available && data.dimensions?.length ? (
          <div className="space-y-2 pt-0.5">
            {data.dimensions.map((dim) => (
              <div key={dim.key} className="space-y-1">
                <div className="flex items-center justify-between gap-1.5 text-micro">
                  <span className="flex items-center gap-1 font-medium text-inkSoft">
                    <span>{dim.title_zh}</span>
                    {dim.capped ? (
                      <span className="rounded-pill bg-cautionSoft px-1.5 py-0.2 text-nano font-semibold text-caution">
                        ≤50 封顶
                      </span>
                    ) : null}
                  </span>
                  <span
                    className={clsx(
                      "num font-bold",
                      dim.capped ? "text-caution" : "text-ink",
                    )}
                  >
                    {dim.score.toFixed(1)}
                  </span>
                </div>
                <MotionBar
                  percent={Math.max(3, dim.score)}
                  trackClassName="h-1.5 bg-line/75"
                  barClassName={barColorClass(dim.key, dim.score, dim.capped)}
                />
                <div className="flex items-center justify-between text-nano text-muted">
                  <span className="truncate">{dim.status_zh}</span>
                </div>
              </div>
            ))}
            <div className="flex items-center justify-between border-t border-line/60 pt-1.5 text-nano text-muted">
              <span>纯美股样本 {data.pure_equity_count} 只 · 零跨资产污染</span>
              {data.breadth_snapshot ? (
                <span className="num">上涨广度 {data.breadth_snapshot.up_breadth_pct}%</span>
              ) : null}
            </div>
          </div>
        ) : !loading ? (
          <div className="rounded-subcard border border-line bg-panelSolid px-3 py-2 text-micro text-muted">
            {data?.reason || "纯美股基准序列暂不可用，已静默降级不伪造市场温度。"}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
