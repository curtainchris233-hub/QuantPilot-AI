"use client";

/**
 * 07 个股详情 · 「财报与风险」
 *
 * 两张卡：下一次财报 + 相关风险提示。
 * - 财报日期只认后端 `next_earnings_days`（天数为准，日期由当前时间加上去算出并标注「预计」）；
 *   后端没给就写「不可用」，不编财报日历，也不从别的页面借一个日期。
 * - 风险条目全部由真实数字或真实风控状态生成（波动/估值/事件/风控熔断/数据缺口），不写人工观点。
 */

import clsx from "clsx";
import { CalendarClock, ShieldAlert } from "lucide-react";
import { Pill } from "@/components/ui";
import { classifyPe } from "@/lib/financialSemantics";
import type { ScoreResult, SymbolGuardsResponse } from "@/lib/api";
import type { StockFundamentals } from "./useStockDetail";

function earningsDateLabel(days: number | null | undefined): string {
  if (typeof days !== "number" || !Number.isFinite(days) || days < 0) return "不可用";
  const d = new Date();
  d.setDate(d.getDate() + Math.round(days));
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function StockEarningsCard({ fundamentals }: { fundamentals: StockFundamentals | null }) {
  const days = fundamentals?.next_earnings_days ?? null;
  const dateText = earningsDateLabel(days);
  const available = dateText !== "不可用";

  return (
    <section className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pt-3">
        <h2 className="text-lead font-semibold tracking-tight text-ink">下一次财报</h2>
        <Pill tone={available ? "accent" : "neutral"} title={available ? "后端给出的是距今天数，日期为推算值" : "后端未提供已核验的财报日历数据"}>
          {available ? "预计" : "日期不可用"}
        </Pill>
      </div>
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 px-3.5 pb-3">
        <div className="flex min-w-0 items-center gap-2">
          <CalendarClock
            className={clsx("h-4 w-4 shrink-0", available ? "text-accent" : "text-muted")}
            aria-hidden
          />
          <span
            className={clsx(
              "num text-lead font-semibold",
              available ? "text-ink" : "text-muted",
            )}
          >
            {available ? dateText : "不可用"}
          </span>
          {available ? (
            <span className="num text-micro text-muted">约 {Math.round(days as number)} 天后</span>
          ) : null}
        </div>
        <span className="text-nano text-muted">
          {available ? "财报窗口 · 事件风险按剩余天数计入评分" : "后端未返回下一财报日期"}
        </span>
      </div>
    </section>
  );
}

type RiskBullet = { text: string; tone: "caution" | "neutral"; source: string };

/** 用真实输入生成风险条目：每一条都必须能指回一个数字或一个后端状态。 */
export function buildRiskBullets({
  score,
  fundamentals,
  guards,
  currency,
}: {
  score: ScoreResult | null;
  fundamentals: StockFundamentals | null;
  guards: SymbolGuardsResponse | null;
  currency: string;
}): RiskBullet[] {
  const bullets: RiskBullet[] = [];
  const inv = (score?.provenance?.investment?.measured_inputs || {}) as Record<string, unknown>;
  const risk = (score?.provenance?.risk?.measured_inputs || {}) as Record<string, unknown>;
  const num = (obj: Record<string, unknown>, key: string): number | null => {
    const raw = obj[key];
    return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
  };

  const days = fundamentals?.next_earnings_days ?? null;
  if (typeof days === "number" && Number.isFinite(days)) {
    bullets.push({
      tone: "caution",
      text: `距下一次财报约 ${Math.round(days)} 天，财报前后波动通常放大，事件风险已计入风险评分。`,
      source: "后端 next_earnings_days",
    });
  } else {
    bullets.push({
      tone: "neutral",
      text: "未来财报日期缺失，事件风险按中性 50 分处理；重要决策请自行核对官方财报日程。",
      source: "后端评分口径 assumptions",
    });
  }

  const vix = num(risk, "vix");
  const beta = num(risk, "beta");
  if (vix !== null || beta !== null) {
    const parts: string[] = [];
    if (vix !== null) parts.push(`VIX ${vix.toFixed(1)}`);
    if (beta !== null) parts.push(`β ${beta.toFixed(2)}`);
    bullets.push({
      tone: beta !== null && beta >= 1.5 ? "caution" : "neutral",
      text: `波动风险：${parts.join("、")}（β>1 表示波动大于大盘）。`,
      source: "后端评分 risk 实测输入",
    });
  }

  const pe = num(inv, "pe_ttm");
  const peg = num(inv, "peg_ratio");
  const peSemantics = classifyPe(pe, fundamentals?.net_income, fundamentals?.asset_class);
  if (peSemantics.applicable && peSemantics.comparable !== null) {
    bullets.push({
      tone: peSemantics.comparable >= 40 ? "caution" : "neutral",
      text: `估值风险：市盈率(TTM) ${peSemantics.comparable.toFixed(1)} 倍${peg !== null ? `，PEG ${peg.toFixed(2)}` : ""}，估值回落会放大回撤。`,
      source: "后端评分 investment 实测输入",
    });
  } else if (
    peSemantics.status === "not_applicable_loss" ||
    peSemantics.status === "not_applicable_zero_profit"
  ) {
    bullets.push({
      tone: "caution",
      text: `${peSemantics.label}，市盈率不能用于估值高低比较；估值风险权重已按不适用处理。`,
      source: "后端评分 financial_semantics",
    });
  }

  if (guards?.crash_halt?.halt_active || guards?.crash_halt?.cooldown_active) {
    bullets.push({
      tone: "caution",
      text: guards.crash_halt.reason || "该标的处于暴跌熔断/冷却保护状态，禁止接飞刀加仓。",
      source: "后端 /api/market/guards",
    });
  }
  if (guards?.split_guard?.split_suspect_unhealed) {
    bullets.push({
      tone: "caution",
      text: guards.split_guard.warning_zh || "检测到疑似未除权拆合股跳变，价格序列需人工核对。",
      source: "后端 /api/market/guards",
    });
  }

  const unavailable = score?.provenance?.risk?.unavailable_inputs || [];
  if (unavailable.length > 0) {
    bullets.push({
      tone: "neutral",
      text: `风险评分缺少输入：${unavailable.join("、")}；缺项按中性分处理，结论强度下降。`,
      source: "后端评分口径 unavailable_inputs",
    });
  }

  if (bullets.length === 0) {
    bullets.push({
      tone: "neutral",
      text: `后端未返回可核对的风险项，本节不展示推测性风险描述（计价货币 ${currency}）。`,
      source: "无",
    });
  }
  return bullets.slice(0, 4);
}

export function StockRiskCard({
  score,
  fundamentals,
  guards,
  currency,
}: {
  score: ScoreResult | null;
  fundamentals: StockFundamentals | null;
  guards: SymbolGuardsResponse | null;
  currency: string;
}) {
  const bullets = buildRiskBullets({ score, fundamentals, guards, currency });
  return (
    <section className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pt-3">
        <div className="flex items-center gap-1.5">
          <ShieldAlert className="h-4 w-4 text-caution" aria-hidden />
          <h2 className="text-lead font-semibold tracking-tight text-ink">相关风险提示</h2>
        </div>
        <span className="text-nano text-muted">按真实波动/估值/事件/风控状态生成</span>
      </div>
      <ul className="mt-1.5 space-y-1 px-3.5 pb-3">
        {bullets.map((bullet, index) => (
          <li key={`${bullet.source}-${index}`} className="flex items-start gap-1.5 text-micro" title={bullet.source}>
            <span
              className={clsx(
                "mt-[6px] h-1.5 w-1.5 shrink-0 rounded-full",
                bullet.tone === "caution" ? "bg-caution" : "bg-muted/60",
              )}
              aria-hidden
            />
            <span className="min-w-0 text-muted">{bullet.text}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** 「财报与风险」区域容器：原图这两张卡在右栏上下排列。 */
export function StockEarningsRiskRegion({
  score,
  fundamentals,
  guards,
  currency,
}: {
  score: ScoreResult | null;
  fundamentals: StockFundamentals | null;
  guards: SymbolGuardsResponse | null;
  currency: string;
}) {
  return (
    <div data-design-region="财报与风险" className="min-w-0 space-y-3">
      <StockEarningsCard fundamentals={fundamentals} />
      <StockRiskCard score={score} fundamentals={fundamentals} guards={guards} currency={currency} />
    </div>
  );
}
