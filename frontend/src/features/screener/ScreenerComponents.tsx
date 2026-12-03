"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle, ArrowDown, ArrowUp, Lock, Star } from "lucide-react";
import type { ScreenerItem } from "@/lib/api";
import {
  Badge,
  DeltaText,
  Pill,
  QualityBadge,
  Td,
  Th,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  inferCurrencyFromSymbol,
} from "@/components/ui";

export function CapBadge({ ok, naLabel = "规划/降级" }: { ok: boolean; naLabel?: string }) {
  if (ok) return <Badge tone="positive">已支持</Badge>;
  return <Badge tone="neutral">{naLabel}</Badge>;
}

export function SortableTh({
  label,
  col,
  activeCol,
  desc,
  onToggle,
}: {
  label: string;
  col: string;
  activeCol: string;
  desc: boolean;
  onToggle: (c: string) => void;
}) {
  const active = activeCol === col;
  return (
    <Th align="right">
      <button
        type="button"
        onClick={() => onToggle(col)}
        className={clsx(
          "pressable inline-flex items-center justify-end gap-0.5 font-semibold hover:text-accentStrong",
          active ? "text-accentStrong" : "text-muted",
        )}
      >
        <span>{label}</span>
        {active ? (
          desc ? (
            <ArrowDown className="h-3 w-3" aria-hidden />
          ) : (
            <ArrowUp className="h-3 w-3" aria-hidden />
          )
        ) : null}
      </button>
    </Th>
  );
}

export function ScreenerRow({
  item,
  inWatch,
  watchBusy,
  canAccessPrivate,
  onToggleWatch,
}: {
  item: ScreenerItem;
  inWatch: boolean;
  watchBusy: boolean;
  canAccessPrivate: boolean;
  onToggleWatch: () => void;
}) {
  const unavailable = item.score_status === "UNAVAILABLE";
  const scoreTitle = unavailable ? "数据源未返回足够输入，该标的没有可用评分" : undefined;
  const ccy = item.currency || inferCurrencyFromSymbol(item.symbol);
  const valApplicable = item.valuation_applicable !== false;
  const incompleteTitle =
    item.inputs_complete === false
      ? `部分输入暂缺（${[item.fundamentals_status, item.risk_inputs_status].filter(Boolean).join(" / ") || "财务或波动率项"}），已按 50 分中性先验处理`
      : undefined;

  return (
    <tr className="group transition-colors duration-fast hover:bg-accent/[0.04]">
      <Td className="sticky left-0 z-10 bg-panelSolid/95 backdrop-blur-sm">
        <Link href={`/stock/${encodeURIComponent(item.symbol)}`} className="block">
          <div className="flex flex-wrap items-baseline gap-1.5">
            <span className="num text-label font-semibold text-ink group-hover:text-accentStrong">
              {item.symbol}
            </span>
            <span className="max-w-[11rem] truncate text-micro text-muted">{item.name}</span>
            {unavailable ? (
              <Pill tone="negative" title={scoreTitle}>
                <AlertTriangle className="h-2.5 w-2.5" aria-hidden />
                无评分
              </Pill>
            ) : item.inputs_complete === false ? (
              <Pill tone="caution" title={incompleteTitle}>
                含缺省中性项
              </Pill>
            ) : null}
          </div>
          {item.primary_driver_zh ? (
            <div className="mt-0.5 max-w-[16rem] truncate text-nano text-muted">
              {item.primary_driver_zh}
            </div>
          ) : null}
        </Link>
      </Td>
      <Td align="right" className="num text-ink">
        {item.price && item.price > 0 ? fmtMoney(item.price, 2, ccy) : "—"}
      </Td>
      <Td align="right">
        <DeltaText value={item.price && item.price > 0 ? item.change_percent : null} />
      </Td>
      <Td align="right" className="num text-muted">
        {item.market_cap && item.market_cap > 0 ? fmtCompact(item.market_cap, ccy) : "—"}
      </Td>
      <Td align="right" className="num text-muted">
        {!valApplicable ? (
          <span className="text-mutedSoft" title="加密现货资产无公司财报市盈率">
            N/A
          </span>
        ) : item.pe_ratio != null && item.pe_ratio > 0 ? (
          fmtNumber(item.pe_ratio, 1)
        ) : item.pe_ratio != null && item.pe_ratio < 0 ? (
          <span className="text-caution" title={`TTM 市盈率为负（${item.pe_ratio.toFixed(1)}）`}>
            亏损
          </span>
        ) : (
          "—"
        )}
      </Td>
      <Td align="right" className="num text-muted">
        {!valApplicable ? (
          <span className="text-mutedSoft" title="加密现货资产无公司财报市净率">
            N/A
          </span>
        ) : item.pb_ratio != null && item.pb_ratio > 0 ? (
          fmtNumber(item.pb_ratio, 2)
        ) : (
          "—"
        )}
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.investment_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.timing_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.risk_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num font-semibold text-ink">
        <Score value={item.composite_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right">
        <QualityBadge quality={item.price_quality} asOf={item.price_as_of} />
      </Td>
      <Td align="right">
        <button
          type="button"
          disabled={watchBusy}
          onClick={onToggleWatch}
          aria-pressed={canAccessPrivate ? inWatch : undefined}
          aria-label={
            !canAccessPrivate
              ? `登录后可将 ${item.symbol} 加入个人自选`
              : inWatch
                ? `从自选移除 ${item.symbol}`
                : `将 ${item.symbol} 加入自选`
          }
          title={
            !canAccessPrivate
              ? "登录后可保存到个人自选池"
              : inWatch
                ? "已在自选（点击移除）"
                : "一键加入自选"
          }
          className={clsx(
            "pressable inline-flex h-7 w-7 items-center justify-center rounded-full disabled:opacity-45",
            !canAccessPrivate
              ? "text-mutedSoft hover:bg-panelAlt hover:text-accent"
              : inWatch
                ? "bg-cautionSoft/90 text-caution"
                : "text-mutedSoft hover:bg-panelAlt hover:text-caution",
          )}
        >
          {!canAccessPrivate ? (
            <Lock className="h-3 w-3" aria-hidden />
          ) : (
            <Star className={clsx("h-3.5 w-3.5", inWatch && "fill-current")} aria-hidden />
          )}
        </button>
      </Td>
    </tr>
  );
}

export function Score({
  value,
  unavailable,
  title,
}: {
  value: number;
  unavailable: boolean;
  title?: string;
}) {
  if (unavailable) {
    return (
      <span className="text-muted" title={title}>
        —
      </span>
    );
  }
  return <>{fmtNumber(value, 0)}</>;
}

export function Stat({ label, value }: { label: string; value: number }) {
  return (
    <span>
      {label} <span className="num text-label font-semibold text-ink">{value}</span>
    </span>
  );
}

export function GroupLabel({ children }: { children: ReactNode }) {
  return (
    <div className="col-span-full pt-0.5 text-nano font-semibold uppercase tracking-wide text-muted">
      {children}
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block min-w-0 space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-micro font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-nano text-muted">{hint}</span> : null}
      </div>
      {children}
    </label>
  );
}
