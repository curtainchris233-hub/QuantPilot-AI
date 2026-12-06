"use client";

import Link from "next/link";
import { useMemo } from "react";
import clsx from "clsx";
import type { SectorHeatmapResponse, WatchlistQuote } from "@/lib/api";
import { fmtMoney, fmtNumber, fmtPct, Pill, Sparkline } from "@/components/ui";
import { usePreferences } from "@/lib/preferences";
import { withAlphaHex } from "@/lib/marketColors";
import type { StrategyRow } from "./useHomeData";

/** Trims corporate suffixes so real symbols keep a readable short name in a 4-column card. */
function shortName(name: string): string {
  return name
    .replace(/\b(Corporation|Corp\.?|Incorporated|Inc\.?|Company|Co\.?|Limited|Ltd\.?|PLC|plc|Holdings|Group)\b/gi, "")
    .replace(/\s{2,}/g, " ")
    .replace(/[\s.。,，]+$/g, "")
    .trim();
}

/* ------------------------------------------------------------------ 自选股 */

export function WatchlistMiniCard({
  items,
  barsBySymbol,
  loading,
  isVisitor,
  marketLabel,
  market = "us",
}: {
  items: WatchlistQuote[];
  barsBySymbol: Record<string, number[]>;
  loading: boolean;
  isVisitor: boolean;
  marketLabel: string;
  market?: "us" | "hk" | "cn" | "crypto";
}) {
  const marketCurrency =
    market === "hk" ? "HKD" : market === "cn" ? "CNY" : market === "crypto" ? "USDT" : "USD";
  return (
    <section data-design-region="自选股" aria-label="自选股" className="glass-card flex h-full min-w-0 flex-col p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-tight text-ink">
          自选股
          {market !== "us" ? (
            <span className="ml-1 text-nano font-normal text-muted">
              （{marketLabel} · {marketCurrency}）
            </span>
          ) : null}
        </h2>
        <Link href="/screener" className="text-nano font-semibold text-accentStrong hover:underline">
          全部自选 ›
        </Link>
      </div>

      {loading ? (
        <div className="space-y-2">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="glacier-skeleton h-[30px] w-full rounded-subcard" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-subcard border border-line bg-panelAlt px-3 py-6 text-center text-nano leading-relaxed text-muted">
          {marketLabel}自选暂无标的。
          <br />
          {isVisitor ? "访客可把标的加入本地自选，无需登录。" : "可在选股雷达中一键加入自选。"}
        </div>
      ) : (
        <div className="min-w-0">
          <div className="grid grid-cols-[58px_minmax(0,1fr)_56px_60px] items-center gap-1.5 border-b border-line pb-1.5 text-nano text-muted">
            <span>代码</span>
            <span>名称</span>
            <span className="text-right">最新价</span>
            <span className="text-right">涨跌幅</span>
          </div>
          <ul>
            {items.map((it) => {
              const price = typeof it.price === "number" && it.price > 0 ? it.price : null;
              const chg = typeof it.change_percent === "number" ? it.change_percent : null;
              const spark = barsBySymbol[it.canonical_symbol.toUpperCase()] || [];
              return (
                <li
                  key={it.canonical_symbol}
                  className="grid grid-cols-[58px_minmax(0,1fr)_56px_60px] items-center gap-1.5 py-[9px]"
                >
                  <Link
                    href={`/stock/${encodeURIComponent(it.canonical_symbol)}`}
                    className="num truncate text-micro font-semibold text-ink hover:text-accentStrong"
                    title={it.canonical_symbol}
                  >
                    {it.canonical_symbol}
                  </Link>
                  <div className="flex min-w-0 items-center gap-1">
                    <span className="truncate text-nano text-inkSoft" title={it.name}>
                      {shortName(it.name || it.canonical_symbol)}
                    </span>
                    {spark.length >= 2 ? (
                      <Sparkline
                        data={spark.slice(-20)}
                        width={34}
                        height={14}
                        tone={chg === null ? "accent" : chg > 0 ? "positive" : "negative"}
                        className="hidden h-3.5 w-[34px] shrink-0 2xl:block"
                      />
                    ) : null}
                  </div>
                  <span className="num truncate text-right text-micro font-semibold text-ink">
                    {price === null
                      ? "不可用"
                      : market === "us"
                        ? fmtNumber(price, 2)
                        : fmtMoney(price, 2, it.currency || marketCurrency)}
                  </span>
                  <span
                    className={clsx(
                      "num text-right text-micro font-semibold",
                      chg === null ? "text-muted" : chg > 0 ? "text-up" : chg < 0 ? "text-down" : "text-muted",
                    )}
                  >
                    {chg === null ? "—" : fmtPct(chg)}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- 行业表现 */

export function SectorPerformanceCard({
  sectors,
  loading,
  error,
  marketLabel = "美股",
}: {
  sectors: SectorHeatmapResponse | undefined;
  loading: boolean;
  error: string | null;
  marketLabel?: string;
}) {
  const { marketColors } = usePreferences();
  const ranked = useMemo(() => {
    const items = sectors?.items || [];
    const usable = items.filter((s) => s.available && typeof s.change_percent === "number");
    const sorted = [...usable].sort((a, b) => (b.change_percent ?? 0) - (a.change_percent ?? 0));
    const missing = items.filter((s) => !s.available || typeof s.change_percent !== "number");
    return [...sorted, ...missing];
  }, [sectors]);

  const maxAbs = Math.max(0.5, ...ranked.map((s) => Math.abs(s.change_percent ?? 0)));

  return (
    <section data-design-region="行业表现" aria-label="行业表现" className="glass-card flex h-full min-w-0 flex-col p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-tight text-ink">
          行业表现<span className="ml-1 text-nano font-normal text-muted">（{marketLabel}）</span>
        </h2>
        <Link href="/screener" className="text-nano font-semibold text-accentStrong hover:underline">
          更多 ›
        </Link>
      </div>

      {loading ? (
        <div className="grid grid-cols-3 gap-1.5">
          {Array.from({ length: 9 }).map((_, i) => (
            <div key={i} className="glacier-skeleton h-[46px] rounded-[6px]" />
          ))}
        </div>
      ) : ranked.length === 0 ? (
        <div className="rounded-subcard border border-line bg-panelAlt px-3 py-6 text-center text-nano leading-relaxed text-muted">
          {marketLabel}行业涨跌数据暂不可用：{error || "本次未取到有效的行业代表报价"}。
          <br />
          各市场仅使用本市场真实行业代表标的，绝不套用其他市场数据。
        </div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-1.5">
            {ranked.map((s) => {
              const pct = s.change_percent;
              if (pct === null || pct === undefined || !s.available) {
                return (
                  <div
                    key={s.symbol}
                    title={`${s.name}（${s.symbol}）本次报价不可用`}
                    className="flex min-h-[54px] flex-col items-center justify-center rounded-[6px] border border-line bg-panelAlt px-1 py-2 text-center"
                  >
                    <span className="truncate text-nano font-semibold leading-tight text-muted">{s.name}</span>
                    <span className="text-nano leading-tight text-muted">不可用</span>
                  </div>
                );
              }
              const strength = Math.min(1, Math.abs(pct) / maxAbs);
              const isUp = pct > 0;
              const solid = Math.abs(pct) / maxAbs >= 0.66;
              const base = isUp ? marketColors.up : marketColors.down;
              const soft = isUp ? marketColors.upSoft : marketColors.downSoft;
              // 强弱用「浅底色 + 透明度」表达，不再给整个方块加 opacity：
              // 父级 opacity 会同时淡化文字，导致浅底上的涨跌字达不到 4.5:1。
              const tint = 0.55 + strength * 0.45;
              return (
                <div
                  key={s.symbol}
                  title={`${s.name}（${s.symbol}）· ${s.quality_status}`}
                  className={clsx(
                    "flex min-h-[54px] flex-col items-center justify-center rounded-[6px] px-1 py-2 text-center",
                    solid ? "text-onSolid" : isUp ? "text-upInk" : "text-downInk",
                  )}
                  style={{
                    backgroundColor: solid ? base : withAlphaHex(soft, tint),
                  }}
                >
                  <span className="truncate text-nano font-semibold leading-tight">{s.name}</span>
                  <span className="num text-nano font-bold leading-tight">
                    {pct > 0 ? "+" : ""}
                    {pct.toFixed(2)}%
                  </span>
                </div>
              );
            })}
          </div>
          {sectors?.as_of ? (
            <p
              className="mt-2 truncate text-nano text-muted"
              title={`${sectors.basis} · 更新 ${new Date(sectors.as_of).toLocaleString("zh-CN", { hour12: false })}`}
            >
              {marketLabel === "美股" ? "美股 SPDR 行业 ETF 等权重" : `${marketLabel}行业代表等权重`} · 更新{" "}
              {new Date(sectors.as_of).toLocaleTimeString("zh-CN", { hour12: false })}
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- 策略表现 */

export function StrategyPerformanceCard({
  strategies,
  loading,
  error,
  fleetCount,
  totalReturnPct,
}: {
  strategies: StrategyRow[];
  loading: boolean;
  error: string | null;
  fleetCount: number | null;
  totalReturnPct: number | null;
}) {
  return (
    <section data-design-region="策略表现" aria-label="策略表现" className="glass-card flex h-full min-w-0 flex-col p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-tight text-ink">策略表现</h2>
        <Link href="/strategy" className="text-nano font-semibold text-accentStrong hover:underline">
          前往策略中心 ›
        </Link>
      </div>

      {loading ? (
        <div className="space-y-2.5">
          {[0, 1, 2].map((i) => (
            <div key={i} className="glacier-skeleton h-[52px] w-full rounded-subcard" />
          ))}
        </div>
      ) : error || strategies.length === 0 ? (
        <div className="rounded-subcard border border-line bg-panelAlt px-3 py-6 text-center text-nano leading-relaxed text-muted">
          {error ? `策略表现暂不可用：${error}` : "模拟策略舰队尚未产生可展示的净值记录。"}
          <br />
          模拟与实盘严格隔离，实盘通道默认锁定。
        </div>
      ) : (
        <ul className="space-y-2.5">
          {strategies.map((s) => (
            <li key={s.id} className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-micro font-semibold text-ink" title={s.name}>
                  {s.name}
                </div>
                <div className="mt-0.5 truncate text-nano text-muted">{s.subtitle}</div>
                <div className="mt-1.5 h-[3px] w-full overflow-hidden rounded-full bg-panelAlt">
                  <span
                    className={clsx(
                      "block h-full rounded-full",
                      (s.drawdownBudgetPct ?? 0) >= 60 ? "bg-negative" : (s.drawdownBudgetPct ?? 0) >= 30 ? "bg-caution" : "bg-positive",
                    )}
                    style={{ width: `${Math.max(2, s.drawdownBudgetPct ?? 0)}%` }}
                    title={`回撤预算占用 ${s.drawdownBudgetPct === null ? "—" : `${s.drawdownBudgetPct.toFixed(0)}%`}`}
                  />
                </div>
              </div>
              <div className="shrink-0 space-y-0.5 text-right">
                <div className="flex items-baseline justify-end gap-1.5">
                  <span className="text-nano text-muted">累计</span>
                  <span
                    className={clsx(
                      "num text-micro font-semibold",
                      s.returnPct === null ? "text-muted" : s.returnPct > 0 ? "text-up" : s.returnPct < 0 ? "text-down" : "text-muted",
                    )}
                  >
                    {s.returnPct === null ? "—" : `${s.returnPct > 0 ? "+" : ""}${s.returnPct.toFixed(2)}%`}
                  </span>
                </div>
                <div className="flex items-baseline justify-end gap-1.5">
                  <span className="text-nano text-muted">回撤</span>
                  <span className="num text-micro font-semibold text-inkSoft">
                    {s.drawdownPct === null ? "—" : `-${Math.abs(s.drawdownPct).toFixed(2)}%`}
                  </span>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      {!loading && !error && fleetCount !== null ? (
        <p className="mt-auto pt-2 text-nano text-muted">
          模拟策略 {fleetCount} 套在跑
          {totalReturnPct !== null ? (
            <>
              {" "}
              · 组合累计{" "}
              <span className={clsx("num font-semibold", totalReturnPct > 0 ? "text-up" : totalReturnPct < 0 ? "text-down" : "text-ink")}>
                {totalReturnPct > 0 ? "+" : ""}
                {totalReturnPct.toFixed(2)}%
              </span>
            </>
          ) : null}
        </p>
      ) : null}
    </section>
  );
}

/* ---------------------------------------------------------------- 风险概览 */

export function RiskOverviewCard({
  drawdownBudgetPct,
  portfolioMaxDrawdownPct,
  worstDrawdownPct,
  annualizedVolPct,
  cvar95Pct,
  loading,
  error,
  isVisitor,
  nav,
  displayCurrency,
}: {
  drawdownBudgetPct: number | null;
  portfolioMaxDrawdownPct: number | null;
  worstDrawdownPct: number | null;
  annualizedVolPct: number | null;
  cvar95Pct: number | null;
  loading: boolean;
  error: string | null;
  isVisitor: boolean;
  nav: number | null;
  displayCurrency: string;
}) {
  const score = drawdownBudgetPct === null ? null : Math.round(Math.min(100, Math.max(0, drawdownBudgetPct)));
  const level =
    score === null ? "—" : score >= 70 ? "高占用" : score >= 40 ? "中等占用" : "低占用";
  const levelTone = score === null ? "neutral" : score >= 70 ? "negative" : score >= 40 ? "caution" : "positive";
  const arc = 0.5; // semicircle gauge
  const radius = 46;
  const circumference = 2 * Math.PI * radius;
  const used = ((score ?? 0) / 100) * circumference * arc;

  const rows = [
    {
      label: "持仓诊断波动率",
      value: annualizedVolPct === null ? "历史不足" : `${annualizedVolPct.toFixed(1)}%`,
      title: "当前持仓/观察篮子的对齐收盘收益年化，252 个交易日；不是模拟账本净值口径",
    },
    {
      label: "组合最大回撤",
      value:
        portfolioMaxDrawdownPct === null
          ? "历史不足"
          : `-${Math.abs(portfolioMaxDrawdownPct).toFixed(2)}%`,
      title: "模拟账本合并净值，以各账本初始资金为峰；与模拟交易页同口径",
    },
    {
      label: "单策略最深回撤",
      value: worstDrawdownPct === null ? "历史不足" : `-${Math.abs(worstDrawdownPct).toFixed(2)}%`,
      title: "各模拟策略最大回撤字段的真实最大值，不是组合回撤",
    },
    {
      label: "持仓诊断 CVaR (95%)",
      value: cvar95Pct === null ? "历史不足" : `${cvar95Pct.toFixed(2)}%`,
      title: "当前持仓/观察篮子的单日历史尾部均值；至少 60 个收益样本才展示",
    },
  ];

  return (
    <section data-design-region="风险概览" aria-label="风险概览" className="glass-card flex h-full min-w-0 flex-col p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lead font-semibold tracking-tight text-ink">风险概览</h2>
        {isVisitor ? <Pill tone="neutral">访客只读</Pill> : null}
      </div>

      {loading ? (
        <div className="glacier-skeleton h-[140px] w-full rounded-subcard" />
      ) : error ? (
        <div className="rounded-subcard border border-line bg-panelAlt px-3 py-6 text-center text-nano leading-relaxed text-muted">
          风险数据暂不可用：{error}
          <br />
          私有风控指标需管理员授权后读取，未用占位数字代替。
        </div>
      ) : (
        <div className="flex min-w-0 items-center gap-3">
          <div className="relative shrink-0" aria-hidden>
            <svg width={116} height={86} viewBox="0 0 116 86">
              <circle
                cx={58}
                cy={56}
                r={radius}
                fill="none"
                stroke="rgb(var(--qp-line-rgb))"
                strokeWidth={10}
                strokeLinecap="round"
                strokeDasharray={`${circumference * arc} ${circumference}`}
                transform="rotate(180 58 56)"
              />
              <circle
                cx={58}
                cy={56}
                r={radius}
                fill="none"
                stroke={
                  score === null
                    ? "rgb(var(--qp-line-strong-rgb))"
                    : score >= 70
                      ? "rgb(var(--qp-negative-rgb))"
                      : score >= 40
                        ? "rgb(var(--qp-caution-rgb))"
                        : "rgb(var(--qp-positive-rgb))"
                }
                strokeWidth={10}
                strokeLinecap="round"
                strokeDasharray={`${used} ${circumference}`}
                transform="rotate(180 58 56)"
              />
            </svg>
            <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col items-center">
              <span className="text-nano text-muted">回撤预算</span>
              <span className="num text-[19px] font-bold leading-tight text-ink">
                {score === null ? "—" : score}
                <span className="text-nano font-medium text-muted"> / 100</span>
              </span>
            </div>
          </div>

          <div className="min-w-0 flex-1">
            <ul className="space-y-1.5">
              {rows.map((r) => (
                <li
                  key={r.label}
                  className="flex items-baseline justify-between gap-2 border-b border-line/60 pb-1 last:border-0"
                  title={r.title}
                >
                  <span className="truncate text-nano text-muted">{r.label}</span>
                  <span className="num shrink-0 text-micro font-semibold text-ink">{r.value}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {!loading && !error ? (
        <div className="mt-2 flex justify-center">
          <Pill tone={levelTone as "positive" | "caution" | "negative" | "neutral"}>{level}</Pill>
        </div>
      ) : null}

      {!loading && !error && nav !== null ? (
        <p className="mt-auto pt-2 text-nano text-muted">
          模拟账户净值 <span className="num font-semibold text-ink">{fmtMoney(nav, 0, displayCurrency)}</span>
        </p>
      ) : null}
    </section>
  );
}
