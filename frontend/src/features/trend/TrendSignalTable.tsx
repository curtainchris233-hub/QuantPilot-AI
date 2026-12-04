"use client";

import clsx from "clsx";
import { Crosshair } from "lucide-react";
import { Pill, fmtMoney } from "@/components/ui";
import type { PillTone } from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { UNAVAILABLE, fmtSigned } from "./trendHelpers";

function strengthMeta(
  tier?: string | null,
  score?: number,
): { label: string; tone: PillTone } {
  if (tier === "HIGH") return { label: "强", tone: "positive" };
  if (tier === "MEDIUM") return { label: "中", tone: "caution" };
  if (tier === "LOW") return { label: "弱", tone: "neutral" };
  if (typeof score === "number" && Number.isFinite(score)) {
    if (score >= 75) return { label: "强", tone: "positive" };
    if (score >= 50) return { label: "中", tone: "caution" };
    return { label: "弱", tone: "neutral" };
  }
  return { label: UNAVAILABLE, tone: "neutral" };
}

/** 「交易信号」页签：缠论买卖点清单，点击任一行可回放至当刻验证。 */
export function TrendSignalTable({ tw }: { tw: TrendWorkbenchState }) {
  const { matchedAnalysis, signalRows, ccy, enterReplay, isReplayActive } = tw;
  const pending = matchedAnalysis?.chanlun.pending || [];
  const nearCount = pending.filter((p) => p.is_near).length;

  if (!matchedAnalysis) {
    return <div className="px-3 py-4 text-micro text-muted">正在同步买卖点清单…</div>;
  }

  if (signalRows.length === 0) {
    return (
      <div className="px-3 py-4 text-micro text-muted">
        当前窗口未出现标准 1/2/3 类买卖点，不强行编造信号；可切换周期或口径后重试。
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-col">
      <div
        tabIndex={0}
        role="region"
        aria-label="买卖点信号表（可横向滚动查看全部列）"
        className="min-h-0 overflow-x-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
      >
        <table className="w-full min-w-[620px] border-collapse text-nano">
          <thead>
            <tr className="text-left text-muted">
              <th scope="col" className="whitespace-nowrap px-2 py-1 font-medium">
                时间
              </th>
              <th scope="col" className="whitespace-nowrap px-2 py-1 font-medium">
                信号类型
              </th>
              <th scope="col" className="whitespace-nowrap px-2 py-1 font-medium">
                方向
              </th>
              <th scope="col" className="min-w-[180px] px-2 py-1 font-medium">
                触发条件
              </th>
              <th scope="col" className="whitespace-nowrap px-2 py-1 text-right font-medium">
                价格
              </th>
              <th scope="col" className="whitespace-nowrap px-2 py-1 text-right font-medium">
                后续表现
              </th>
              <th scope="col" className="whitespace-nowrap px-2 py-1 text-right font-medium">
                信号强度
              </th>
            </tr>
          </thead>
          <tbody>
            {signalRows.map(({ signal, forward }) => {
              const isBuy = signal.side === "BUY";
              const strength = strengthMeta(signal.quality_tier, signal.quality_score);
              const canReplay =
                signal.bar_idx >= 10 &&
                signal.bar_idx < matchedAnalysis.replay.total_bars - 1;
              const forwardTone =
                forward.pct === null ? "text-muted" : forward.pct >= 0 ? "text-up" : "text-down";
              return (
                <tr
                  key={`${signal.code}-${signal.bar_idx}`}
                  onClick={() => {
                    if (canReplay) enterReplay(signal.bar_idx);
                  }}
                  title={
                    canReplay
                      ? `${signal.label} ${signal.code} · 点击回放至当刻验证`
                      : `${signal.label} ${signal.code}`
                  }
                  className={clsx(
                    "border-t border-line/60 transition-colors duration-fast",
                    canReplay ? "cursor-pointer hover:bg-panelAlt/70" : "",
                  )}
                >
                  <td className="num whitespace-nowrap px-2 py-1.5 text-inkSoft">{signal.label}</td>
                  <td className="max-w-[200px] px-2 py-1.5">
                    <span className="flex items-center gap-1">
                      <span
                        className={clsx(
                          "num shrink-0 rounded px-1 text-[11px] font-semibold",
                          isBuy ? "bg-positiveSoft text-positive" : "bg-negativeSoft text-negative",
                        )}
                      >
                        {signal.code}
                      </span>
                      <span className="truncate text-ink" title={signal.name}>
                        {signal.name}
                      </span>
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-2 py-1.5">
                    <Pill tone={isBuy ? "positive" : "negative"}>{isBuy ? "买" : "卖"}</Pill>
                  </td>
                  <td className="px-2 py-1.5">
                    <span className="line-clamp-1 text-muted" title={signal.reason}>
                      {signal.reason}
                    </span>
                  </td>
                  <td className="num whitespace-nowrap px-2 py-1.5 text-right font-medium text-ink">
                    {fmtMoney(signal.price, 2, ccy)}
                  </td>
                  <td className={clsx("num whitespace-nowrap px-2 py-1.5 text-right", forwardTone)}>
                    {forward.pct === null ? (
                      <span className="text-muted">未满 {forward.bars} 根</span>
                    ) : (
                      <>
                        <span className="font-semibold">{fmtSigned(forward.pct)}%</span>
                        <span className="ml-1 text-muted">（{forward.label}）</span>
                      </>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-2 py-1.5 text-right">
                    <Pill tone={strength.tone}>{strength.label}</Pill>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-1 border-t border-line/60 px-2 py-1 text-nano text-muted">
        <span>
          后续表现＝信号出现价之后第 10 根 K 线收盘涨跌（真实回算，未满 10 根显示「未满」）·
          {isReplayActive ? "回放视角下只统计截点之前" : "点击任一行可回放至当刻"}
        </span>
        {pending.length > 0 ? (
          <span className="inline-flex items-center gap-1">
            <Crosshair className="h-3 w-3" aria-hidden />
            预判监控 {pending.length} 项
          </span>
        ) : null}
      </div>
      {pending.length > 0 ? (
        <ul
          tabIndex={0}
          aria-label={`预判监控清单（可上下滚动，共 ${pending.length} 项）`}
          className="max-h-[64px] divide-y divide-line/50 overflow-y-auto border-t border-line/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
        >
          {pending.slice(0, 4).map((p) => (
            <li
              key={`${p.code}-${p.trigger_price}`}
              className="flex items-center justify-between gap-2 px-2 py-1 text-nano"
            >
              <span className="flex min-w-0 items-center gap-1.5">
                <Pill tone={p.side === "BUY" ? "positive" : "negative"}>{p.code}</Pill>
                <span className="truncate text-ink" title={p.condition_zh}>
                  {p.name} · {p.status_label_zh}
                </span>
                {p.is_near ? <span className="shrink-0 text-caution">临近</span> : null}
              </span>
              <span className="num shrink-0 text-inkSoft">
                临界 {fmtMoney(p.trigger_price, 2, ccy)} · 距现价 {fmtSigned(p.distance_pct)}%
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
