"use client";

import { useState } from "react";
import clsx from "clsx";
import { CheckCircle2, ChevronDown, ChevronUp, Crosshair, Flame, ShieldCheck, Sparkles } from "lucide-react";
import {
  type ChanlunDiagnostics,
  type ChanlunDivergence,
  type ChanlunPendingSignal,
} from "@/lib/api";
import { Collapsible, InfoTip } from "@/components/motion";
import { Badge, Card, CardHeader, Pill, type PillTone, fmtMoney } from "@/components/ui";

function pendingStatusTone(status: string, isNear: boolean): PillTone {
  if (status === "TRIGGERED") return "positive";
  if (isNear) return "caution";
  if (status === "FORMING" || status === "OBSERVING_DIVERGENCE") return "accent";
  return "neutral";
}

function presetLabelZh(preset?: string | null): string {
  if (preset === "strict") return "严格五K";
  if (preset === "loose") return "敏锐短线";
  return "实用新笔";
}

export function ChanlunPendingCard({
  pending,
  divergences,
  diagnostics,
  currency = "USD",
  onJumpBar,
  totalBars = 0,
}: {
  pending: ChanlunPendingSignal[];
  divergences: ChanlunDivergence[];
  diagnostics?: ChanlunDiagnostics;
  currency?: string | null;
  onJumpBar?: (barIdx: number) => void;
  totalBars?: number;
}) {
  const [diagOpen, setDiagOpen] = useState(false);

  const nearCount = pending.filter((p) => p.is_near).length;
  const recentDivs = divergences.slice(-4).reverse();

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-1.5 text-body">
            <Crosshair className="h-4 w-4 text-accent" aria-hidden />
            结构预判触发监控
            {nearCount > 0 ? (
              <Pill tone="caution">
                <Flame className="mr-0.5 inline h-3 w-3" aria-hidden />
                {nearCount} 项临近触发 (≤0.5%)
              </Pill>
            ) : null}
          </span>
        }
        description="基于最新因果中枢与笔结构测算潜在 1/2/3 类买卖点临界价；价格进入 0.5% 观察带时高亮预警。"
        aside={
          diagnostics ? (
            <button
              type="button"
              onClick={() => setDiagOpen((o) => !o)}
              aria-expanded={diagOpen}
              className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-white/85 px-2.5 py-1 text-nano font-medium text-inkSoft transition-colors duration-fast hover:border-accent/40 hover:text-accentStrong"
            >
              <ShieldCheck
                className={clsx(
                  "h-3.5 w-3.5",
                  diagnostics.invariants.all_passed ? "text-positive" : "text-caution",
                )}
                aria-hidden
              />
              <span>
                {presetLabelZh(diagnostics.preset)} · 诊断
                {diagnostics.invariants.all_passed ? " ✓" : " !"}
              </span>
              {diagOpen ? (
                <ChevronUp className="h-3 w-3 text-muted" aria-hidden />
              ) : (
                <ChevronDown className="h-3 w-3 text-muted" aria-hidden />
              )}
            </button>
          ) : null
        }
      />

      {/* Collapsible Pipeline Diagnostics & Mathematical Invariants Strip */}
      {diagnostics ? (
        <Collapsible open={diagOpen}>
          <div className="grid grid-cols-2 gap-2 border-t border-line bg-panelAlt/70 px-3 py-2.5 text-nano sm:grid-cols-4">
            <div className="rounded-control border border-line/70 bg-white/85 px-2.5 py-1.5">
              <div className="text-muted">包含合并压缩率</div>
              <div className="num mt-0.5 font-semibold text-ink">
                {diagnostics.containment_merge_ratio_pct.toFixed(1)}%
                <span className="ml-1 font-normal text-muted">
                  ({diagnostics.raw_bars_count}→{diagnostics.merged_bars_count})
                </span>
              </div>
            </div>
            <div className="rounded-control border border-line/70 bg-white/85 px-2.5 py-1.5">
              <div className="text-muted">最小成笔 / 分型</div>
              <div className="num mt-0.5 font-semibold text-ink">
                ≥{diagnostics.min_merged_bars} 合并K · {diagnostics.fractals_count} 分型
              </div>
            </div>
            <div className="rounded-control border border-line/70 bg-white/85 px-2.5 py-1.5">
              <div className="text-muted">趋势 / 盘整背驰</div>
              <div className="num mt-0.5 font-semibold text-ink">
                趋势 {diagnostics.trend_divergences_count} · 盘整{" "}
                {diagnostics.consolidation_divergences_count}
              </div>
            </div>
            <div className="rounded-control border border-line/70 bg-white/85 px-2.5 py-1.5">
              <div className="flex items-center gap-1 text-muted">
                <span>几何不变量自检</span>
                <InfoTip text="校验确认笔严格顶底交替、时间索引单调衔接、笔中枢满足 ZG > ZD 且 GG ≥ ZG ≥ ZD ≥ DD。" />
              </div>
              <div className="mt-0.5 flex items-center gap-1 font-semibold text-positive">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden />
                <span>
                  {diagnostics.invariants.all_passed ? "交替/单调/中枢 全通过" : "存在异常项"}
                </span>
              </div>
            </div>
          </div>
        </Collapsible>
      ) : null}

      {/* Pending Structural Trigger Watch Table */}
      {pending.length === 0 ? (
        <div className="border-t border-line px-3 py-4 text-center text-micro text-muted">
          当前窗口尚未形成有效笔中枢，待三笔重叠构筑中枢后将自动测算 1B / 2B / 3B / 1S / 3S 临界触发价。
        </div>
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="w-full min-w-[620px] border-collapse text-left text-micro">
            <thead>
              <tr className="border-b border-line bg-panelAlt/65 text-nano font-medium text-muted">
                <th className="px-3 py-2">预判信号</th>
                <th className="px-2.5 py-2 text-right">触发临界价</th>
                <th className="px-2.5 py-2 text-right">当前价</th>
                <th className="px-2.5 py-2 text-right">距触发</th>
                <th className="px-2.5 py-2 text-right">参考止损</th>
                <th className="px-3 py-2">状态与触发条件</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/80">
              {pending.map((item) => {
                const isBuy = item.side === "BUY";
                const distSign = item.distance_pct > 0 ? "+" : "";
                return (
                  <tr
                    key={`${item.code}-${item.trigger_price}`}
                    className={clsx(
                      "transition-colors duration-fast",
                      item.is_near
                        ? "bg-cautionSoft/45 hover:bg-cautionSoft/65"
                        : "hover:bg-panelAlt/50",
                    )}
                  >
                    <td className="whitespace-nowrap px-3 py-2">
                      <div className="flex items-center gap-1.5">
                        <Badge tone={isBuy ? "positive" : "negative"}>{item.code}</Badge>
                        <div className="min-w-0">
                          <div className="text-nano font-semibold text-ink">{item.name}</div>
                          {item.zhongshu_label ? (
                            <div className="text-[11px] text-muted">{item.zhongshu_label}</div>
                          ) : null}
                        </div>
                      </div>
                    </td>
                    <td className="num whitespace-nowrap px-2.5 py-2 text-right font-semibold text-ink">
                      {fmtMoney(item.trigger_price, 2, currency)}
                    </td>
                    <td className="num whitespace-nowrap px-2.5 py-2 text-right text-inkSoft">
                      {fmtMoney(item.current_price, 2, currency)}
                    </td>
                    <td className="num whitespace-nowrap px-2.5 py-2 text-right">
                      <span
                        className={clsx(
                          "inline-flex items-center gap-1 rounded-pill px-1.5 py-0.5 text-nano font-semibold",
                          item.is_near
                            ? "bg-caution/15 text-caution"
                            : Math.abs(item.distance_pct) <= 2.0
                              ? "bg-accentSoft text-accentStrong"
                              : "text-inkSoft",
                        )}
                      >
                        {distSign}
                        {item.distance_pct.toFixed(2)}%
                        {item.is_near ? <span className="text-[10px]">临近</span> : null}
                      </span>
                    </td>
                    <td className="num whitespace-nowrap px-2.5 py-2 text-right">
                      <div className="font-medium text-negative">
                        {fmtMoney(item.stop_ref, 2, currency)}
                      </div>
                      <div className="text-[11px] text-muted">
                        风险 {Math.abs(item.stop_distance_pct).toFixed(1)}%
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Pill tone={pendingStatusTone(item.status, item.is_near)}>
                          {item.status_label_zh}
                        </Pill>
                        <span className="text-nano leading-snug text-inkSoft">
                          {item.condition_zh}
                        </span>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {/* Trend vs Consolidation Divergence Chips (clickable for replay) */}
      {recentDivs.length > 0 ? (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line bg-panelAlt/40 px-3 py-2 text-nano">
          <span className="inline-flex items-center gap-1 font-medium text-muted">
            <Sparkles className="h-3 w-3 text-accent" aria-hidden />
            近期背驰识别：
          </span>
          {recentDivs.map((dv) => {
            const isTop = dv.side === "TOP";
            const isTrend = dv.kind === "TREND";
            const canJump = Boolean(onJumpBar && dv.bar_idx >= 10 && dv.bar_idx < totalBars - 1);
            return (
              <button
                key={`${dv.kind}-${dv.side}-${dv.bar_idx}`}
                type="button"
                disabled={!canJump}
                onClick={() => canJump && onJumpBar?.(dv.bar_idx)}
                title={
                  canJump
                    ? `点击回放至 ${dv.label} 检验「${dv.kind_label}」`
                    : `${dv.kind_label} · MACD 面积比 ${dv.area_ratio.toFixed(2)}`
                }
                className={clsx(
                  "num inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 font-medium transition-colors duration-fast",
                  canJump && "pressable cursor-pointer",
                  !canJump && "cursor-default",
                  isTop
                    ? isTrend
                      ? "border-negative/40 bg-negativeSoft text-negative"
                      : "border-negative/25 bg-white text-negative"
                    : isTrend
                      ? "border-positive/40 bg-positiveSoft text-positive"
                      : "border-positive/25 bg-white text-positive",
                )}
              >
                <span>{dv.kind_label}</span>
                <span className="opacity-75">
                  {dv.label} · 力度比 {dv.area_ratio.toFixed(2)}
                </span>
              </button>
            );
          })}
        </div>
      ) : null}
    </Card>
  );
}
