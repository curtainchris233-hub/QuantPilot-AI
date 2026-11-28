"use client";

import clsx from "clsx";
import { Lock, ShieldAlert } from "lucide-react";
import { type SrAnchorLevel, type SrAnchorResponse } from "@/lib/api";
import { inferCurrencyFromSymbol } from "@/lib/format";
import { InfoTip } from "@/components/motion";
import { Card, CardHeader, Pill, fmtMoney, fmtPct, type PillTone } from "@/components/ui";

function sourceTone(source: string): PillTone {
  if (source === "REAL_CHIPS") return "accent";
  if (source === "GAP_PULLBACK") return "neutral";
  return "caution";
}

function flipTone(tone?: string): PillTone {
  if (tone === "positive") return "positive";
  if (tone === "negative") return "negative";
  if (tone === "caution") return "caution";
  return "neutral";
}

export function SrAnchorLadderCard({ data }: { data: SrAnchorResponse | null }) {
  if (!data || !data.available || !data.levels) return null;

  const ccy = inferCurrencyFromSymbol(data.symbol);
  const spot = data.spot_price ?? data.reference_close ?? 0;
  const orderedCodes = ["R2", "R1", "S1", "S2"] as const;
  const levelsList: SrAnchorLevel[] = orderedCodes
    .map((code) => data.levels?.[code])
    .filter((x): x is SrAnchorLevel => Boolean(x));

  return (
    <Card>
      <CardHeader
        className="!px-3 !pb-2 !pt-2.5"
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <Lock className="h-3.5 w-3.5 text-accent" aria-hidden />
            <span>当日静态 S/R 筹码锚点与顶底互换</span>
            <InfoTip text="每日首次基于 < 当日交易日的近 60 日已收盘筹码分布（VP-POC）与缺口结构计算并锁定 S1/S2/R1/R2，盘中绝不随实时价漂移；破位后自动触发支撑转反压（顶底互换）。" />
          </span>
        }
        description={`锚定交易日 ${data.trading_date}（结算基准 ${data.settled_as_of_date || "—"} 收盘 ${fmtMoney(data.reference_close ?? null, 2, ccy)} · 14D ATR ${data.atr_pct_14 ?? "—"}%）`}
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={flipTone(data.tone)}>{data.state_label_zh || data.flip_state}</Pill>
            {data.support_rebound_watch ? (
              <Pill tone="positive">接近支撑观察区</Pill>
            ) : null}
          </div>
        }
      />

      <div className="space-y-2.5 border-t border-line px-3 py-3">
        {/* Hard Macro / Crash Suppression Banner */}
        {data.bottom_signal_suppressed && data.suppression_reason_zh ? (
          <div className="flex items-center gap-2 rounded-subcard border border-caution/30 bg-cautionSoft/85 px-3 py-2 text-micro font-medium text-caution">
            <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
            <span>{data.suppression_reason_zh}</span>
          </div>
        ) : null}

        {/* Ladder Rows: R2 -> R1 -> Live Spot -> S1 -> S2 */}
        <div className="grid grid-cols-1 gap-1.5 md:grid-cols-5">
          {levelsList.slice(0, 2).map((lvl) => (
            <AnchorTile key={lvl.level} lvl={lvl} ccy={ccy} isResistance />
          ))}

          {/* Center Live Spot Reference Tile */}
          <div className="flex flex-col justify-between rounded-subcard border border-accent/35 bg-accentSoft/45 px-3 py-2">
            <div className="flex items-center justify-between gap-1 text-nano">
              <span className="font-bold text-accentStrong">实时现价锚比</span>
              <span className="rounded-pill bg-panelSolid px-1.5 py-0.5 text-[10px] font-semibold text-inkSoft">
                盘中零漂移
              </span>
            </div>
            <div className="num mt-1 text-[17px] font-bold tracking-tight text-ink">
              {fmtMoney(spot, 2, ccy)}
            </div>
            <div className="mt-0.5 text-[10.5px] text-muted">
              {data.flipped_resistance
                ? `上方互换反压 ${fmtMoney(data.flipped_resistance, 2, ccy)}`
                : data.flipped_support
                  ? `下方互换支撑 ${fmtMoney(data.flipped_support, 2, ccy)}`
                  : "处于 [S1, R1] 核心箱体"}
            </div>
          </div>

          {levelsList.slice(2, 4).map((lvl) => (
            <AnchorTile key={lvl.level} lvl={lvl} ccy={ccy} isResistance={false} />
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-micro text-inkSoft">
          <div className="flex flex-wrap items-center gap-1.5">
            <span>{data.action_hint_zh}</span>
            {data.delta_confirmation ? (
              <Pill
                tone={
                  data.delta_confirmation.status === "CONFIRMED"
                    ? "positive"
                    : data.delta_confirmation.status === "DIVERGENT"
                      ? "caution"
                      : "neutral"
                }
                title={`订单流口径：${data.delta_confirmation.delta_source_badge_zh}`}
              >
                {data.delta_confirmation.label_zh}
              </Pill>
            ) : null}
          </div>
          <span className="text-nano text-muted">
            来源优先级：筹码峰 POC &gt; 缺口/前高低结构 &gt; ATR 波动兜底
          </span>
        </div>
      </div>
    </Card>
  );
}

function AnchorTile({
  lvl,
  ccy,
  isResistance,
}: {
  lvl: SrAnchorLevel;
  ccy: string;
  isResistance: boolean;
}) {
  const dist = lvl.distance_from_spot_pct ?? lvl.distance_from_ref_pct;
  const flipped = (lvl.dynamic_role_zh || "").includes("顶底互换") || (lvl.dynamic_role_zh || "").includes("已");

  return (
    <div
      className={clsx(
        "glass-subcard flex flex-col justify-between px-3 py-2",
        flipped && "border-caution/40 bg-cautionSoft/35",
      )}
    >
      <div className="flex items-center justify-between gap-1">
        <span
          className={clsx(
            "num text-micro font-bold",
            isResistance ? "text-negative" : "text-positive",
          )}
        >
          {lvl.level}
        </span>
        <Pill tone={sourceTone(lvl.source)}>{lvl.source_label_zh}</Pill>
      </div>
      <div className="mt-1 flex items-baseline justify-between gap-1">
        <span className="num text-[15px] font-bold text-ink">{fmtMoney(lvl.price, 2, ccy)}</span>
        <span
          className={clsx(
            "num text-[11px] font-semibold",
            dist >= 0 ? "text-positive" : "text-negative",
          )}
        >
          {fmtPct(dist)}
        </span>
      </div>
      <div className="mt-0.5 truncate text-[10.5px] text-muted" title={lvl.dynamic_role_zh || lvl.role_zh}>
        {lvl.dynamic_role_zh || lvl.role_zh}
      </div>
    </div>
  );
}
