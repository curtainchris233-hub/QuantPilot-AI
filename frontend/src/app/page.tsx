"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { AlertCircle, ArrowRight, RefreshCw, ShieldAlert } from "lucide-react";
import { Collapsible } from "@/components/motion";
import { OnboardingGuide } from "@/components/OnboardingGuide";
import { Button, Card, CardHeader, EmptyBlock, LoadingBlock, Pill, Sparkline, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";
import { fetchBars, fetchDailyReportHistory, fetchEngineFormalSignals, type Bar, type WatchlistQuote } from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useMarketTab, useMarketIndexQuotes } from "@/lib/marketPulse";
import { marketLabel, type MarketTab } from "@/lib/markets";
import { useWorkbenchState } from "@/features/workbench/useWorkbenchState";
import { resolvePaperSummary, type PaperSummaryLedger } from "@/features/workbench/paperSummaryHelper";
import { buildAlertRows } from "@/features/home/NewsAlertsCard";
import {
  useHomeAlerts,
  useHomeAutopilot,
  useHomeNews,
  useHomeSectors,
} from "@/features/home/useHomeData";

const MARKET_ORDER: MarketTab[] = ["us", "hk", "cn", "crypto"];

const HOME_BENCHMARKS: {
  market: MarketTab;
  symbol: string;
  title: string;
  currency: string;
}[] = [
  { market: "us", symbol: "^GSPC", title: "美股 标普500", currency: "USD" },
  { market: "hk", symbol: "^HSI", title: "港股 恒生指数", currency: "HKD" },
  { market: "cn", symbol: "000300.SH", title: "A股 沪深300", currency: "CNY" },
  { market: "crypto", symbol: "BTC-USDT", title: "加密 BTC", currency: "USD" },
];

function useMiniBars(symbols: string[]) {
  const key = symbols.join(",");
  const res = useResource<Record<string, number[]>>({
    queryKey: ["home", "mini-bars", key],
    queryFn: async ({ signal }) => {
      const entries = await Promise.all(
        symbols.map(async (sym) => {
          try {
            const bars: Bar[] = await fetchBars(sym, "1mo", "1d", { signal });
            const closes = (Array.isArray(bars) ? bars : [])
              .map((b) => (typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null))
              .filter((v): v is number => v !== null);
            return [sym, closes] as const;
          } catch {
            return [sym, [] as number[]] as const;
          }
        }),
      );
      return Object.fromEntries(entries) as Record<string, number[]>;
    },
    freshness: "slow",
    enabled: symbols.length > 0,
  });
  return res.data || {};
}

function formatDateZh(): string {
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "long",
      day: "numeric",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

function formatUpdateTime(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function hhmm(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function explicitMarketOfTicker(sym: string): MarketTab | null {
  const u = (sym || "").trim().toUpperCase();
  if (!u) return null;
  if (u.endsWith("-USDT") || u.endsWith("-USD") || u.endsWith("USDT")) return "crypto";
  if (u.endsWith(".HK") || u === "^HSI") return "hk";
  if (u.endsWith(".SH") || u.endsWith(".SZ") || u.endsWith(".SS") || u.endsWith(".BJ")) return "cn";
  return null;
}

function marketOfSymbol(item: WatchlistQuote): MarketTab {
  const explicit = explicitMarketOfTicker(item.canonical_symbol || item.symbol);
  if (explicit) return explicit;
  const m = (item.market || "").trim().toLowerCase();
  if (m.startsWith("hk")) return "hk";
  if (m.startsWith("a_share") || m.startsWith("cn")) return "cn";
  if (m.startsWith("crypto")) return "crypto";
  if (m.startsWith("us")) return "us";
  return marketOfTicker(item.canonical_symbol || item.symbol);
}

function marketOfTicker(sym: string): MarketTab {
  return explicitMarketOfTicker(sym) ?? "us";
}

export default function HomeWorkbenchPage() {
  const wb = useWorkbenchState();
  const { canAccessPrivate, policy, pulse, refreshing, refreshAll, allWatchItems } = wb;

  const { marketTab, setMarketTab, setSessions } = useMarketTab();
  const market: MarketTab = MARKET_ORDER.includes(marketTab as MarketTab) ? (marketTab as MarketTab) : "us";

  useEffect(() => {
    if (pulse.state === "ready") {
      const list = pulse.data.all_sessions?.length ? pulse.data.all_sessions : pulse.data.sessions;
      setSessions(Array.isArray(list) && list.length > 0 ? list : null);
    }
  }, [pulse, setSessions]);

  const { rows: usIndexRows } = useMarketIndexQuotes("us");
  const { rows: cnIndexRows } = useMarketIndexQuotes("cn");
  const news = useHomeNews(market);
  const trendAlerts = useHomeAlerts();
  const sectors = useHomeSectors(market);
  const autopilot = useHomeAutopilot();

  const formalSignals = useResource({
    queryKey: ["home", "formal-signals"],
    queryFn: () => fetchEngineFormalSignals({ limit: 8 }),
    freshness: "standard",
  });

  const latestBrief = useResource({
    queryKey: ["home", "daily-brief-latest"],
    queryFn: () => fetchDailyReportHistory(1, 0),
    freshness: "slow",
  });
  const latestBriefItem = latestBrief.data?.items?.[0] || null;

  const benchBars = useMiniBars(HOME_BENCHMARKS.map((b) => b.symbol));

  const benchmarkCards = useMemo(() => {
    const bySym = new Map<string, { price: number | null; change: number | null; changePct: number | null; updatedAt?: string | null }>();
    for (const r of [...usIndexRows, ...cnIndexRows]) {
      const q = r.quote;
      if (q && typeof q.price === "number" && Number.isFinite(q.price)) {
        bySym.set(r.spec.symbol.toUpperCase(), {
          price: q.price,
          change: typeof q.change === "number" ? q.change : null,
          changePct: typeof q.change_percent === "number" ? q.change_percent : null,
          updatedAt: q.updated_at,
        });
      }
    }
    if (pulse.state === "ready") {
      const allPulse = [
        ...(pulse.data.markets?.us || []),
        ...(pulse.data.markets?.hk || []),
        ...(pulse.data.markets?.cn || []),
        ...(pulse.data.crypto_pulse || []),
      ];
      for (const p of allPulse) {
        const key = String(p.symbol || "").toUpperCase();
        if (key && !bySym.has(key) && typeof p.price === "number") {
          bySym.set(key, {
            price: p.price,
            change: typeof p.change === "number" ? p.change : null,
            changePct: typeof p.change_percent === "number" ? p.change_percent : null,
            updatedAt: p.updated_at,
          });
        }
      }
    }
    return HOME_BENCHMARKS.map((b) => ({
      ...b,
      quote: bySym.get(b.symbol.toUpperCase()) || null,
      series: benchBars[b.symbol] || [],
    }));
  }, [usIndexRows, cnIndexRows, pulse, benchBars]);

  // Opportunities table (4-5 items): deduplicated, prioritizing active market & actionable entries/watch items
  const opportunityRows = useMemo(() => {
    const formal = formalSignals.data?.items || [];
    if (formal.length > 0) {
      const seen = new Set<string>();
      const positiveCandidates: {
        symbol: string;
        name: string;
        interval: string;
        reason: string;
        statusLabel: string;
        statusTone: "positive" | "negative" | "accent" | "neutral";
        inActiveMarket: boolean;
      }[] = [];
      for (const item of formal) {
        const symKey = (item.symbol || "").trim().toUpperCase();
        if (!symKey || seen.has(symKey)) continue;
        const isLong = item.action === "ENTRY" || item.action === "INCREASE" || item.action === "BUY";
        // Keep pure risk exits in 风险提醒 instead of crowding 今日机会
        if (!isLong && item.classification === "FORMAL") continue;
        seen.add(symKey);
        positiveCandidates.push({
          symbol: item.symbol,
          name: item.symbol_name || item.strategy_name_zh || item.symbol,
          interval: item.timeframe || "日线",
          // 后端没给理由就写「未提供理由」，不替它编一句"趋势突破"
          reason: item.reason_zh || "后端未提供理由",
          statusLabel: item.classification === "FORMAL" ? "买入信号" : "策略观察",
          statusTone: item.classification === "FORMAL" ? "positive" : "accent",
          inActiveMarket: marketOfTicker(symKey) === market,
        });
      }
      if (positiveCandidates.length > 0) {
        positiveCandidates.sort((a, b) => Number(b.inActiveMarket) - Number(a.inActiveMarket));
        return positiveCandidates.slice(0, 5);
      }
    }
    if (pulse.state === "ready" && (pulse.data.movers || []).length > 0) {
      const seen = new Set<string>();
      const moverRows = [];
      for (const m of pulse.data.movers || []) {
        const symKey = (m.symbol || "").trim().toUpperCase();
        if (!symKey || seen.has(symKey)) continue;
        seen.add(symKey);
        const pct = typeof m.change_percent === "number" ? m.change_percent : null;
        moverRows.push({
          symbol: m.symbol,
          name: m.name || m.symbol,
          interval: "日线",
          reason: m.reason || `最近收盘涨跌 ${pct !== null ? fmtPct(pct) : "—"}，量价异动`,
          statusLabel: pct !== null && pct >= 0 ? "动量观察" : "回撤关注",
          statusTone: (pct !== null && pct >= 0 ? "accent" : "neutral") as "positive" | "negative" | "accent" | "neutral",
          inActiveMarket: marketOfTicker(symKey) === market,
        });
      }
      moverRows.sort((a, b) => Number(b.inActiveMarket) - Number(a.inActiveMarket));
      return moverRows.slice(0, 5);
    }
    const alerts = trendAlerts.data?.items || [];
    if (alerts.length > 0) {
      const seen = new Set<string>();
      return alerts
        .filter((a) => {
          const k = (a.symbol || "").trim().toUpperCase();
          if (!k || seen.has(k)) return false;
          seen.add(k);
          return true;
        })
        .slice(0, 5)
        .map((a) => ({
          symbol: a.symbol,
          name: a.symbol,
          interval: "日线",
          reason: a.summary || a.title || "走势结构变化",
          statusLabel: "结构关注",
          statusTone: "accent" as const,
          inActiveMarket: marketOfTicker(a.symbol) === market,
        }));
    }
    return [];
  }, [formalSignals.data, trendAlerts.data, pulse, market]);

  // Route formal EXIT/RISK_STOP signals into 风险提醒 ahead of generic movers
  const alertRows = useMemo(() => {
    const riskSignals = (formalSignals.data?.items || [])
      .filter((item) => item.classification === "FORMAL" && item.action !== "ENTRY" && item.action !== "INCREASE" && item.action !== "BUY")
      .slice(0, 3)
      .map((item, idx) => ({
        key: `risk-sig-${item.symbol}-${idx}`,
        href: `/stock/${encodeURIComponent(item.symbol)}?tab=signals`,
        tag: "风控止损",
        tagClass: "bg-negativeSoft text-negative",
        symbol: item.symbol,
        time: hhmm(item.created_at || item.bar_date) || null,
        text: item.reason_zh || `${item.strategy_name_zh || "策略"}触发防守减仓/止损规则`,
      }));
    const base = buildAlertRows(
      trendAlerts.data?.items,
      pulse.state === "ready" ? pulse.data.movers || [] : undefined,
      pulse.state === "ready" ? pulse.data.earnings_radar?.upcoming || [] : undefined,
      pulse.state === "ready" ? hhmm(pulse.data.as_of) : null,
    );
    const seen = new Set(riskSignals.map((r) => r.symbol.toUpperCase()));
    const merged = [...riskSignals, ...base.filter((b) => !b.symbol || !seen.has(b.symbol.toUpperCase()))];
    return merged.slice(0, 4);
  }, [formalSignals.data, trendAlerts.data, pulse]);

  // Watchlist summary (5 rows for active market, fallback to top 5 overall)
  const watchRows = useMemo(() => {
    const usable = allWatchItems.filter((it) => it && it.canonical_symbol);
    const inMarket = usable.filter((it) => marketOfSymbol(it) === market);
    const source = inMarket.length > 0 ? inMarket : usable;
    const seen = new Set<string>();
    const out: WatchlistQuote[] = [];
    for (const it of source) {
      const k = it.canonical_symbol.toUpperCase();
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(it);
      if (out.length >= 5) break;
    }
    return out;
  }, [allWatchItems, market]);

  // Top 5 sectors for active market
  const sectorRows = useMemo(() => {
    const raw = (sectors.data?.items || [])
      .filter((s) => s.available && typeof s.change_percent === "number")
      .slice(0, 5);
    const maxAbs = Math.max(1, ...raw.map((s) => Math.abs(Number(s.change_percent ?? 0))));
    return raw.map((s) => ({
      name: s.name || s.symbol || "行业",
      pct: typeof s.change_percent === "number" ? s.change_percent : null,
      widthPct: Math.min(100, Math.max(12, Math.round((Math.abs(Number(s.change_percent ?? 0)) / maxAbs) * 100))),
    }));
  }, [sectors.data]);

  // Paper portfolio summary (strictly single-ledger: shadow fleet OR manual local_paper, never mixed)
  const [preferredPaperLedger, setPreferredPaperLedger] = useState<PaperSummaryLedger | null>(null);
  const paperSummary = useMemo(
    () =>
      resolvePaperSummary({
        preferredLedger: preferredPaperLedger,
        canAccessPrivate,
        baseCurrency: wb.baseCurrency,
        portfolioState: wb.portfolio,
        autopilotData: autopilot.data,
      }),
    [preferredPaperLedger, canAccessPrivate, wb.baseCurrency, wb.portfolio, autopilot.data],
  );

  const dataStatus = useMemo(() => {
    if (pulse.state === "loading") return { label: "数据加载中", tone: "neutral" as const };
    if (pulse.state === "error") return { label: "离线快照", tone: "caution" as const };
    const cards = [
      ...(pulse.data.markets?.us || []),
      ...(pulse.data.markets?.hk || []),
      ...(pulse.data.markets?.cn || []),
      ...(pulse.data.crypto_pulse || []),
    ];
    const asOfMs = pulse.data.as_of ? new Date(pulse.data.as_of).getTime() : NaN;
    const isStaleAge = Number.isFinite(asOfMs) && Date.now() - asOfMs > 15 * 60 * 1000;
    const quality = new Set(cards.map((c) => c.quality_status).filter(Boolean));
    if (quality.has("REALTIME") && !isStaleAge) return { label: "实时行情", tone: "positive" as const };
    if (quality.has("DELAYED") && !isStaleAge) return { label: "延迟行情", tone: "caution" as const };
    if (quality.has("EOD") || isStaleAge) return { label: "收盘快照", tone: "neutral" as const };
    if (quality.has("STALE")) return { label: "缓存快照", tone: "caution" as const };
    if (quality.has("UNAVAILABLE")) return { label: "行情暂不可用", tone: "negative" as const };
    return { label: "收盘快照", tone: "neutral" as const };
  }, [pulse]);

  const handleRefreshWorkspace = () => {
    void refreshAll();
    void formalSignals.refetch();
    void latestBrief.refetch();
    void news.refetch();
    void sectors.refetch();
    void autopilot.refetch();
  };

  const updatedAt = formatUpdateTime(pulse.state === "ready" ? pulse.data.as_of : null);

  return (
    <div className="min-w-0 space-y-4">
      {/* Kill-Switch banner when active */}
      <Collapsible open={Boolean(canAccessPrivate && policy?.kill_switch_active)}>
        {canAccessPrivate && policy?.kill_switch_active ? (
          <div
            role="alert"
            className="glass-card flex flex-wrap items-center justify-between gap-2 border-negative/40 bg-negativeSoft px-4 py-2.5"
          >
            <div className="flex items-center gap-2 text-body font-semibold text-negative">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
              <span>全局急停已激活：{policy.kill_switch_reason || "新开仓已锁定"}</span>
            </div>
            <Button size="sm" variant="danger" href="/trading?tab=risk">
              前往模拟风控排查
            </Button>
          </div>
        ) : null}
      </Collapsible>

      {/* Header row matching 01-首页.png */}
      <div className="flex flex-wrap items-end justify-between gap-2 px-0.5">
        <div>
          <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">投资工作台</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-micro text-muted">
            <span>{formatDateZh()}</span>
            <Pill tone={dataStatus.tone}>{dataStatus.label}</Pill>
            {updatedAt ? <span className="num">更新 {updatedAt}</span> : null}
          </div>
        </div>
        <button
          type="button"
          onClick={handleRefreshWorkspace}
          disabled={refreshing}
          aria-label="刷新工作台数据"
          className="pressable inline-flex h-8 items-center gap-1.5 rounded-control border border-line bg-panelSolid px-2.5 text-micro font-medium text-inkSoft hover:border-accent/45 hover:text-accentStrong disabled:opacity-60"
        >
          <RefreshCw className={clsx("h-3.5 w-3.5", refreshing && "qp-spinner")} aria-hidden />
          <span>刷新</span>
        </button>
      </div>

      {/* Row 1: 4-Market Benchmark KPI Strip (2x2 mobile, 4-col desktop) */}
      <section
        data-design-region="市场概览"
        className="grid grid-cols-2 gap-3 xl:grid-cols-4"
      >
        {benchmarkCards.map((item) => {
          const active = item.market === market;
          const pct = item.quote?.changePct ?? null;
          const chg = item.quote?.change ?? null;
          const isUp = pct !== null ? pct >= 0 : true;
          const curveUp =
            item.series.length >= 2
              ? item.series[item.series.length - 1] >= item.series[0]
              : isUp;
          return (
            <button
              key={item.symbol}
              type="button"
              onClick={() => setMarketTab(item.market)}
              className={clsx(
                "glass-card pressable flex min-w-0 items-center justify-between gap-2 p-3 sm:p-4 text-left transition-colors",
                active && "ring-1 ring-accent/40",
              )}
            >
              <div className="min-w-0">
                <div className="truncate text-micro font-medium text-muted">{item.title}</div>
                <div className="num mt-1 truncate text-[18px] sm:text-[22px] font-bold leading-6 sm:leading-7 tracking-tight text-ink">
                  {item.quote?.price != null ? fmtNumber(item.quote.price, 2) : "—"}
                </div>
                <div className={clsx("num mt-1 truncate text-nano sm:text-micro font-semibold", pct == null ? "text-muted" : isUp ? "text-up" : "text-down")}>
                  {chg != null ? `${chg >= 0 ? "+" : ""}${fmtNumber(chg, 2)}` : "—"}{" "}
                  {pct != null ? fmtPct(pct) : ""}
                </div>
              </div>
              <div className="hidden w-[84px] shrink-0 sm:block" title="近 30 日走势">
                {item.series.length >= 2 ? (
                  <Sparkline data={item.series} tone={curveUp ? "positive" : "negative"} height={40} />
                ) : (
                  <div className="h-[40px] rounded bg-panelAlt/60" />
                )}
              </div>
            </button>
          );
        })}
      </section>

      {/* Row 2: 今日机会 (65%) + 风险提醒 (35%) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-stretch">
        <Card data-design-region="今日机会" className="flex flex-col xl:col-span-8">
          <CardHeader
            title="今日机会"
            aside={
              <Link href="/signals?tab=opportunities" className="inline-flex items-center gap-0.5 text-micro font-medium text-accent hover:underline">
                查看全部 <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            }
          />
          <div className="min-w-0 flex-1 px-4 pb-3">
            {formalSignals.loading && opportunityRows.length === 0 ? (
              <LoadingBlock label="加载今日机会…" rows={4} />
            ) : opportunityRows.length === 0 ? (
              <EmptyBlock title="暂无新的交易机会" description="可在「行情与选股」或「信号与提醒」查看全市场信号。" />
            ) : (
              <>
                <div className="space-y-2 sm:hidden">
                  {opportunityRows.map((row, idx) => (
                    <Link
                      key={`mob-${row.symbol}-${idx}`}
                      href={`/stock/${encodeURIComponent(row.symbol)}`}
                      className="block rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5 transition-colors hover:border-accent/40"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0 truncate">
                          <span className="num font-semibold text-ink">{row.symbol}</span>
                          {row.name && row.name !== row.symbol ? (
                            <span className="ml-1.5 text-micro text-muted">{row.name}</span>
                          ) : null}
                        </div>
                        <Pill tone={row.statusTone}>{row.statusLabel}</Pill>
                      </div>
                      <p className="mt-1 line-clamp-2 text-micro text-inkSoft">{row.reason}</p>
                    </Link>
                  ))}
                </div>
                <div className="hidden overflow-x-auto sm:block">
                  <table className="w-full min-w-[460px] text-left text-label">
                    <thead>
                      <tr className="border-b border-line text-nano text-muted">
                        <th className="py-2 pr-2 whitespace-nowrap font-medium">标的</th>
                        <th className="py-2 pr-2 whitespace-nowrap font-medium">周期</th>
                        <th className="py-2 pr-2 font-medium">机会理由</th>
                        <th className="py-2 whitespace-nowrap text-right font-medium">信号状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line/60">
                      {opportunityRows.map((row, idx) => (
                        <tr key={`${row.symbol}-${idx}`} className="transition-colors hover:bg-panelAlt/50">
                          <td className="py-2.5 pr-2 whitespace-nowrap">
                            <Link href={`/stock/${encodeURIComponent(row.symbol)}`} className="font-semibold text-ink hover:text-accent">
                              <span className="num">{row.symbol}</span>
                              {row.name && row.name !== row.symbol ? (
                                <span className="ml-1.5 text-micro font-normal text-muted">{row.name}</span>
                              ) : null}
                            </Link>
                          </td>
                          <td className="py-2.5 pr-2 whitespace-nowrap text-micro text-muted">{row.interval}</td>
                          <td className="py-2.5 pr-2 text-micro text-inkSoft">
                            <span className="line-clamp-1" title={row.reason}>{row.reason}</span>
                          </td>
                          <td className="py-2.5 text-right whitespace-nowrap">
                            <Pill tone={row.statusTone}>{row.statusLabel}</Pill>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </Card>

        <Card data-design-region="风险提醒" className="flex flex-col xl:col-span-4">
          <CardHeader
            title="风险提醒"
            aside={
              <Link href="/signals?tab=risk" className="inline-flex items-center gap-0.5 text-micro font-medium text-accent hover:underline">
                全部预警 <ArrowRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            }
          />
          <div className="flex-1 space-y-2.5 px-4 pb-4">
            {alertRows.length === 0 ? (
              <EmptyBlock title="当前无高优先级风险提醒" description="市场波动、持仓止损与数据源异常将在此集中提示。" />
            ) : (
              alertRows.map((a) => (
                <Link
                  key={a.key}
                  href={a.href}
                  className="flex items-start gap-2.5 rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5 transition-colors hover:border-accent/40"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-negative" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-1.5 text-label font-semibold text-ink">
                        <span className={clsx("shrink-0 rounded px-1.5 py-0.5 text-nano font-medium", a.tagClass)}>
                          {a.tag}
                        </span>
                        <span className="truncate">{a.symbol || "全市场"}</span>
                      </span>
                      {a.time ? <span className="num shrink-0 text-nano text-muted">{a.time}</span> : null}
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-micro text-muted">{a.text}</p>
                  </div>
                </Link>
              ))
            )}
          </div>
        </Card>
      </div>

      {/* Row 3: 我的自选 + 热门行业 + 模拟盘摘要 */}
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-12 xl:items-stretch">
        <Card data-design-region="我的自选" className="flex flex-col xl:col-span-4">
          <CardHeader
            title={
              watchRows.length > 0 && watchRows.every((w) => marketOfSymbol(w) === market)
                ? `我的自选（${marketLabel(market)}）`
                : "我的自选"
            }
            aside={
              <Link href="/screener?tab=watchlist" className="text-micro font-medium text-accent hover:underline">
                管理自选
              </Link>
            }
          />
          <div className="flex-1 px-4 pb-3">
            {watchRows.length === 0 ? (
              <EmptyBlock
                title="暂无自选标的"
                description={wb.isVisitor ? "公开访客模式可在行情页浏览市场选股。" : "在「行情与选股」中将关注标的加入自选。"}
              />
            ) : (
              <table className="w-full text-left text-label">
                <thead>
                  <tr className="border-b border-line text-nano text-muted">
                    <th className="py-1.5 font-medium">代码</th>
                    <th className="py-1.5 font-medium">名称</th>
                    <th className="py-1.5 text-right font-medium">最新价</th>
                    <th className="py-1.5 text-right font-medium">涨跌幅</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/50">
                  {watchRows.map((w) => {
                    const pct = typeof w.change_percent === "number" ? w.change_percent : null;
                    return (
                      <tr key={w.canonical_symbol} className="hover:bg-panelAlt/40">
                        <td className="py-2 pr-1">
                          <Link href={`/stock/${encodeURIComponent(w.canonical_symbol)}`} className="num font-semibold text-ink hover:text-accent">
                            {w.canonical_symbol}
                          </Link>
                        </td>
                        <td className="max-w-[96px] truncate py-2 pr-1 text-micro text-muted">{w.name || "—"}</td>
                        <td className="num py-2 text-right text-micro font-medium text-ink">
                          {w.price != null ? fmtNumber(w.price, 2) : "—"}
                        </td>
                        <td className={clsx("num py-2 text-right text-micro font-semibold", pct == null ? "text-muted" : pct >= 0 ? "text-up" : "text-down")}>
                          {pct != null ? fmtPct(pct) : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </Card>

        <Card data-design-region="热门行业" className="flex flex-col xl:col-span-4">
          <CardHeader
            title={`热门行业（${marketLabel(market)}）`}
            aside={
              <Link href="/screener?tab=themes" className="text-micro font-medium text-accent hover:underline">
                行业主题
              </Link>
            }
          />
          <div className="flex-1 space-y-2.5 px-4 pb-4">
            {sectors.loading && sectorRows.length === 0 ? (
              <LoadingBlock label="加载行业强弱…" rows={4} />
            ) : sectorRows.length === 0 ? (
              <EmptyBlock title="暂无行业强弱数据" description="当前市场行业快照未就绪，稍后刷新。" />
            ) : (
              sectorRows.map((s) => {
                const up = (s.pct ?? 0) >= 0;
                return (
                  <div key={s.name} className="flex items-center gap-2.5 text-micro">
                    <span className="w-20 shrink-0 truncate font-medium text-inkSoft">{s.name}</span>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-panelAlt">
                      <div
                        className={clsx("h-full rounded-full", up ? "bg-up" : "bg-down")}
                        style={{ width: `${s.widthPct}%` }}
                      />
                    </div>
                    <span className={clsx("num w-14 shrink-0 text-right font-semibold", s.pct == null ? "text-muted" : up ? "text-up" : "text-down")}>
                      {s.pct != null ? fmtPct(s.pct) : "—"}
                    </span>
                  </div>
                );
              })
            )}
          </div>
        </Card>

        <Card
          data-design-region="模拟盘摘要"
          data-paper-ledger={paperSummary.ledger}
          className="flex flex-col md:col-span-2 xl:col-span-4"
        >
          <CardHeader
            title="模拟盘摘要"
            aside={
              <div className="flex items-center gap-2">
                {paperSummary.canToggleManual && paperSummary.canToggleShadow ? (
                  <div
                    role="tablist"
                    aria-label="模拟盘账本口径"
                    className="inline-flex items-center rounded-pill border border-line bg-panelSolid/80 p-0.5 text-[11px]"
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={paperSummary.ledger === "shadow"}
                      onClick={() => setPreferredPaperLedger("shadow")}
                      className={clsx(
                        "rounded-pill px-1.5 py-0.5 leading-none transition-colors",
                        paperSummary.ledger === "shadow"
                          ? "bg-accent/15 font-semibold text-accentStrong"
                          : "text-muted hover:text-ink",
                      )}
                    >
                      影子组合
                    </button>
                    <button
                      type="button"
                      role="tab"
                      aria-selected={paperSummary.ledger === "manual"}
                      onClick={() => setPreferredPaperLedger("manual")}
                      className={clsx(
                        "rounded-pill px-1.5 py-0.5 leading-none transition-colors",
                        paperSummary.ledger === "manual"
                          ? "bg-accent/15 font-semibold text-accentStrong"
                          : "text-muted hover:text-ink",
                      )}
                    >
                      手工模拟
                    </button>
                  </div>
                ) : null}
                <Link href={paperSummary.ctaHref} className="text-micro font-medium text-accent hover:underline">
                  进入模拟交易
                </Link>
              </div>
            }
          />
          <div className="flex flex-1 flex-col justify-between gap-3 px-4 pb-4">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">
                  {paperSummary.ledger === "manual" ? "账户权益" : "虚拟权益"}
                </div>
                <div className="num mt-0.5 truncate text-label font-bold text-ink">
                  {paperSummary.nav != null ? fmtMoney(paperSummary.nav, 0, paperSummary.ccy) : "暂无"}
                </div>
              </div>
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">{paperSummary.pnlLabel}</div>
                <div
                  className={clsx(
                    "num mt-0.5 truncate text-label font-bold",
                    paperSummary.ledger === "manual" || canAccessPrivate
                      ? paperSummary.pnl == null
                        ? "text-muted"
                        : paperSummary.pnl >= 0
                          ? "text-up"
                          : "text-down"
                      : "text-inkSoft",
                  )}
                >
                  {paperSummary.ledger === "manual" || canAccessPrivate
                    ? paperSummary.pnl != null
                      ? fmtMoney(paperSummary.pnl, 0, paperSummary.ccy)
                      : "暂无"
                    : `${paperSummary.fleetCount || 0} 组`}
                </div>
              </div>
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">累计收益</div>
                <div
                  className={clsx(
                    "num mt-0.5 truncate text-label font-bold",
                    paperSummary.totalRet == null
                      ? "text-muted"
                      : paperSummary.totalRet >= 0
                        ? "text-up"
                        : "text-down",
                  )}
                >
                  {paperSummary.totalRet != null ? fmtPct(paperSummary.totalRet) : "暂无"}
                </div>
              </div>
            </div>
            <div>
              {paperSummary.ledger === "manual" ? (
                <div className="space-y-1.5 rounded-subcard border border-line/70 bg-panelSolid/60 px-3 py-2 text-micro">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted">可用现金（{paperSummary.sourceLabel}）</span>
                    <span className="num font-semibold text-ink">
                      {paperSummary.cash != null ? fmtMoney(paperSummary.cash, 0, paperSummary.ccy) : "暂无"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted">持仓市值（{paperSummary.holdingsCount} 只）</span>
                    <span className="num font-semibold text-ink">
                      {paperSummary.holdingsValue != null
                        ? fmtMoney(paperSummary.holdingsValue, 0, paperSummary.ccy)
                        : "暂无"}
                    </span>
                  </div>
                </div>
              ) : paperSummary.fleets.length > 0 ? (
                <div className="space-y-1.5 rounded-subcard border border-line/70 bg-panelSolid/60 px-3 py-2">
                  {paperSummary.fleets.map((f, idx) => (
                    <div key={String(f.id || idx)} className="flex items-center justify-between gap-2 text-micro">
                      <span className="truncate text-inkSoft">{f.name_zh || `模拟策略 #${idx + 1}`}</span>
                      <span
                        className={clsx(
                          "num shrink-0 font-semibold",
                          (f.total_return_pct ?? 0) >= 0 ? "text-up" : "text-down",
                        )}
                      >
                        {typeof f.total_return_pct === "number" ? fmtPct(f.total_return_pct) : "跟踪中"}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex h-[56px] items-center justify-center rounded-subcard border border-dashed border-line text-nano text-muted">
                  {wb.isVisitor ? "实盘通道已关闭 · 前往模拟交易查看风控" : "暂无模拟策略 · 策略页部署后自动跟踪"}
                </div>
              )}
            </div>
          </div>
        </Card>
      </div>

      {/* Row 4: 市场要闻与今日早报 (100%) */}
      <Card data-design-region="市场要闻与今日早报">
        <CardHeader
          title="市场要闻与今日早报"
          aside={
            <Button size="sm" variant="secondary" href="/signals?tab=brief">
              查看报告 &gt;
            </Button>
          }
        />
        <div className="divide-y divide-line/60 px-4 pb-3">
          {latestBriefItem?.date ? (
            <Link
              href="/signals?tab=brief"
              className="flex items-center justify-between gap-3 py-2.5 text-label hover:text-accent"
            >
              <div className="flex min-w-0 items-center gap-2">
                <Pill tone="accent">早报</Pill>
                <span className="truncate font-medium text-ink">
                  {latestBriefItem.date} 多市场投研早报
                </span>
              </div>
              <span className="num shrink-0 text-nano text-muted">
                {hhmm(latestBriefItem.generated_at) || "时间未记录"}
              </span>
            </Link>
          ) : null}
          {(news.data?.items || []).slice(0, 3).map((item, idx) => (
            <div key={item.url || `${item.title}-${idx}`} className="flex items-center justify-between gap-3 py-2.5 text-label">
              <div className="flex min-w-0 items-center gap-2">
                <Pill tone="neutral">要闻</Pill>
                {item.url ? (
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="truncate text-inkSoft hover:text-accent"
                  >
                    {item.title}
                  </a>
                ) : (
                  <span className="truncate text-inkSoft">{item.title}</span>
                )}
              </div>
              <span className="num shrink-0 text-nano text-muted">
                {hhmm(item.published_at) || item.source || ""}
              </span>
            </div>
          ))}
          {news.error && (news.data?.items || []).length === 0 ? (
            <div className="py-4 text-center text-micro text-negative">
              要闻暂不可用（接口响应异常，稍后重试）
            </div>
          ) : !latestBriefItem?.date && (news.data?.items || []).length === 0 ? (
            <div className="py-4 text-center text-micro text-muted">暂无最新早报或市场要闻</div>
          ) : null}
        </div>
      </Card>

      <OnboardingGuide />
    </div>
  );
}
