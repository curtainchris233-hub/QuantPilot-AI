"use client";

import { useEffect, useMemo } from "react";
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

function marketOfSymbol(item: WatchlistQuote): MarketTab {
  const m = (item.market || "").toLowerCase();
  if (m.startsWith("hk")) return "hk";
  if (m.startsWith("a_share") || m.startsWith("cn")) return "cn";
  if (m.startsWith("crypto")) return "crypto";
  return "us";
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

  // Opportunities table (4-5 items): formal signals first, fallback to active trend/market movers
  const opportunityRows = useMemo(() => {
    const formal = formalSignals.data?.items || [];
    if (formal.length > 0) {
      return formal.slice(0, 5).map((item) => {
        const isLong = item.action === "ENTRY" || item.action === "INCREASE";
        return {
          symbol: item.symbol,
          name: item.symbol_name || item.strategy_name_zh || item.symbol,
          interval: item.timeframe || "日线",
          reason: item.reason_zh || (isLong ? "趋势突破并满足策略规则" : "防守/减仓信号触发"),
          statusLabel: item.classification === "FORMAL" ? (isLong ? "买入信号" : "风险信号") : "关注",
          statusTone: (item.classification === "FORMAL"
            ? isLong
              ? "positive"
              : "negative"
            : "accent") as "positive" | "negative" | "accent" | "neutral",
        };
      });
    }
    const alerts = trendAlerts.data?.items || [];
    if (alerts.length > 0) {
      return alerts.slice(0, 5).map((a) => ({
        symbol: a.symbol,
        name: a.symbol,
        interval: "日线",
        reason: a.summary || a.title || "走势结构变化",
        statusLabel: a.severity === "HIGH" ? "风险提醒" : "关注",
        statusTone: (a.severity === "HIGH" ? "negative" : "accent") as "positive" | "negative" | "accent" | "neutral",
      }));
    }
    if (pulse.state === "ready" && (pulse.data.movers || []).length > 0) {
      return (pulse.data.movers || []).slice(0, 4).map((m) => ({
        symbol: m.symbol,
        name: m.name || m.symbol,
        interval: "日线",
        reason: m.reason || `当日涨跌 ${typeof m.change_percent === "number" ? fmtPct(m.change_percent) : "—"}，量价异动`,
        statusLabel: "观察",
        statusTone: "neutral" as const,
      }));
    }
    return [];
  }, [formalSignals.data, trendAlerts.data, pulse]);

  const alertRows = useMemo(
    () =>
      buildAlertRows(
        trendAlerts.data?.items,
        pulse.state === "ready" ? pulse.data.movers || [] : undefined,
        pulse.state === "ready" ? pulse.data.earnings_radar?.upcoming || [] : undefined,
        pulse.state === "ready" ? hhmm(pulse.data.as_of) : null,
      ).slice(0, 4),
    [trendAlerts.data, pulse],
  );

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

  // Paper portfolio summary (real portfolio/autopilot figures; never fabricated)
  const paperSummary = useMemo(() => {
    const nav = wb.portfolio.state === "ready" ? wb.portfolio.data.total_nav : null;
    const dayPnl = wb.portfolio.state === "ready" ? wb.portfolio.data.total_unrealized_pnl : null;
    const totalRet =
      autopilot.data?.total_return_pct ??
      (wb.portfolio.state === "ready" ? wb.portfolio.data.realized_return_pct ?? null : null);
    const ccy = "USD";
    const curve: number[] = [];
    return { nav, dayPnl, totalRet, ccy, curve };
  }, [wb.portfolio, autopilot.data]);

  const dataStatus = useMemo(() => {
    if (pulse.state === "loading") return { label: "数据加载中", tone: "neutral" as const };
    if (pulse.state === "error") return { label: "离线快照", tone: "caution" as const };
    const cards = [
      ...(pulse.data.markets?.us || []),
      ...(pulse.data.markets?.hk || []),
      ...(pulse.data.markets?.cn || []),
      ...(pulse.data.crypto_pulse || []),
    ];
    const quality = new Set(cards.map((c) => c.quality_status).filter(Boolean));
    if (quality.has("REALTIME")) return { label: "实时/准实时", tone: "positive" as const };
    if (quality.has("DELAYED")) return { label: "延迟行情", tone: "caution" as const };
    if (quality.has("EOD")) return { label: "收盘快照 · 非实时行情", tone: "neutral" as const };
    if (quality.has("STALE")) return { label: "过期缓存 · 非实时行情", tone: "caution" as const };
    if (quality.has("UNAVAILABLE")) return { label: "行情暂不可用", tone: "negative" as const };
    return { label: "收盘快照 · 非实时行情", tone: "neutral" as const };
  }, [pulse]);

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
            <span>{formatDateZh()} · 市场概览</span>
            <Pill tone={dataStatus.tone}>{dataStatus.label}</Pill>
            {updatedAt ? <span className="num">更新 {updatedAt}</span> : null}
          </div>
        </div>
        <button
          type="button"
          onClick={() => void refreshAll()}
          disabled={refreshing}
          aria-label="刷新工作台数据"
          className="pressable inline-flex h-8 items-center gap-1.5 rounded-control border border-line bg-panelSolid px-2.5 text-micro font-medium text-inkSoft hover:border-accent/45 hover:text-accentStrong disabled:opacity-60"
        >
          <RefreshCw className={clsx("h-3.5 w-3.5", refreshing && "qp-spinner")} aria-hidden />
          <span>刷新</span>
        </button>
      </div>

      {/* Row 1: 4-Market Benchmark KPI Strip (1:1:1:1) */}
      <section
        data-design-region="市场概览"
        className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4"
      >
        {benchmarkCards.map((item) => {
          const active = item.market === market;
          const pct = item.quote?.changePct ?? null;
          const chg = item.quote?.change ?? null;
          const isUp = pct !== null ? pct >= 0 : true;
          return (
            <button
              key={item.symbol}
              type="button"
              onClick={() => setMarketTab(item.market)}
              className={clsx(
                "glass-card pressable flex min-w-0 items-center justify-between gap-2 p-4 text-left transition-colors",
                active && "ring-1 ring-accent/40",
              )}
            >
              <div className="min-w-0">
                <div className="text-micro font-medium text-muted">{item.title}</div>
                <div className="num mt-1 truncate text-[22px] font-bold leading-7 tracking-tight text-ink">
                  {item.quote?.price != null ? fmtNumber(item.quote.price, 2) : "—"}
                </div>
                <div className={clsx("num mt-1 text-micro font-semibold", pct == null ? "text-muted" : isUp ? "text-up" : "text-down")}>
                  {chg != null ? `${chg >= 0 ? "+" : ""}${fmtNumber(chg, 2)}` : "—"}{" "}
                  {pct != null ? fmtPct(pct) : ""}
                </div>
              </div>
              <div className="w-[84px] shrink-0">
                {item.series.length >= 2 ? (
                  <Sparkline data={item.series} tone={isUp ? "positive" : "negative"} height={42} />
                ) : (
                  <div className="h-[42px] rounded bg-panelAlt/60" />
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
          <div className="min-w-0 flex-1 overflow-x-auto px-4 pb-3">
            {formalSignals.loading && opportunityRows.length === 0 ? (
              <LoadingBlock label="加载今日机会…" rows={4} />
            ) : opportunityRows.length === 0 ? (
              <EmptyBlock title="暂无新的交易机会" description="可在「行情与选股」或「信号与提醒」查看全市场信号。" />
            ) : (
              <table className="w-full min-w-[460px] text-left text-label">
                <thead>
                  <tr className="border-b border-line text-nano text-muted">
                    <th className="py-2 font-medium">标的</th>
                    <th className="py-2 font-medium">周期</th>
                    <th className="py-2 font-medium">机会理由</th>
                    <th className="py-2 text-right font-medium">信号状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {opportunityRows.map((row, idx) => (
                    <tr key={`${row.symbol}-${idx}`} className="transition-colors hover:bg-panelAlt/50">
                      <td className="py-2.5 pr-2">
                        <Link href={`/stock/${encodeURIComponent(row.symbol)}`} className="font-semibold text-ink hover:text-accent">
                          <span className="num">{row.symbol}</span>
                          {row.name && row.name !== row.symbol ? (
                            <span className="ml-1.5 text-micro font-normal text-muted">{row.name}</span>
                          ) : null}
                        </Link>
                      </td>
                      <td className="py-2.5 pr-2 text-micro text-muted">{row.interval}</td>
                      <td className="max-w-[260px] truncate py-2.5 pr-2 text-micro text-inkSoft" title={row.reason}>
                        {row.reason}
                      </td>
                      <td className="py-2.5 text-right">
                        <Pill tone={row.statusTone}>{row.statusLabel}</Pill>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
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
            title={`我的自选（${marketLabel(market)}）`}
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

        <Card data-design-region="模拟盘摘要" className="flex flex-col md:col-span-2 xl:col-span-4">
          <CardHeader
            title="模拟盘摘要"
            aside={
              <Link href="/trading" className="text-micro font-medium text-accent hover:underline">
                进入模拟交易
              </Link>
            }
          />
          <div className="flex flex-1 flex-col justify-between gap-3 px-4 pb-4">
            <div className="grid grid-cols-3 gap-2">
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">虚拟权益</div>
                <div className="num mt-0.5 truncate text-label font-bold text-ink">
                  {paperSummary.nav != null ? fmtMoney(paperSummary.nav, 0, paperSummary.ccy) : wb.isVisitor ? "公开只读" : "—"}
                </div>
              </div>
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">当日盈亏</div>
                <div className={clsx("num mt-0.5 truncate text-label font-bold", (paperSummary.dayPnl ?? 0) >= 0 ? "text-up" : "text-down")}>
                  {paperSummary.dayPnl != null ? fmtMoney(paperSummary.dayPnl, 0, paperSummary.ccy) : "—"}
                </div>
              </div>
              <div className="rounded-subcard border border-line/70 bg-panelSolid/70 p-2.5">
                <div className="text-nano text-muted">累计收益</div>
                <div className={clsx("num mt-0.5 truncate text-label font-bold", (paperSummary.totalRet ?? 0) >= 0 ? "text-up" : "text-down")}>
                  {paperSummary.totalRet != null ? fmtPct(paperSummary.totalRet) : "—"}
                </div>
              </div>
            </div>
            <div>
              {paperSummary.curve.length >= 2 ? (
                <Sparkline data={paperSummary.curve} tone={(paperSummary.totalRet ?? 0) >= 0 ? "positive" : "negative"} height={64} />
              ) : (
                <div className="flex h-[64px] items-center justify-center rounded-subcard border border-dashed border-line text-nano text-muted">
                  {wb.isVisitor ? "登录后查看私人虚拟资金曲线 · 实盘关闭" : "暂无模拟净值曲线 · 运行策略后自动记录"}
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
                  {latestBriefItem.date} 多市场投研行动早报（美/港/A/加密）
                </span>
              </div>
              <span className="num shrink-0 text-nano text-muted">
                {hhmm(latestBriefItem.generated_at) || "08:00"}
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
