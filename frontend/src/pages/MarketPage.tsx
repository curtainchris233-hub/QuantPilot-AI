import React, { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Search, X } from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import { Sparkline } from "@/components/Sparkline";
import { fetchMarketDiscovery, type V2DiscoveryInstrumentItem } from "@/lib/apiV2";
import { useRouter } from "@/lib/router";
import "./hero2.css";

export type MarketScope = "ALL" | "US" | "HK" | "CN" | "CRYPTO";
export type ScreenerSortKey = "change_pct" | "price" | "rsi14" | "volume_ratio" | "atr_pct" | "symbol";

export function classifyHeatTier(avgChangePct: number | null | undefined): string {
  if (typeof avgChangePct !== "number" || !Number.isFinite(avgChangePct)) {
    return "heat-tier-flat";
  }
  if (avgChangePct >= 1.5) return "heat-tier-up2";
  if (avgChangePct >= 0) return "heat-tier-up1";
  if (avgChangePct > -1.0) return "heat-tier-dn1";
  return "heat-tier-dn2";
}

export function formatInstrumentPrice(
  price: number | null | undefined,
  market: string,
  symbol: string,
): string {
  if (typeof price !== "number" || !Number.isFinite(price)) return "—";
  const m = String(market || "").toUpperCase();
  const s = String(symbol || "").toUpperCase();
  const prefix =
    m === "HK" || s.endsWith(".HK")
      ? "HK$"
      : m === "CN" || s.endsWith(".SH") || s.endsWith(".SZ")
        ? "¥"
        : "$";
  const formatted =
    Math.abs(price) >= 1000
      ? price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : price.toFixed(2);
  return `${prefix}${formatted}`;
}

export function sortDiscoveryInstruments(
  items: ReadonlyArray<V2DiscoveryInstrumentItem>,
  sortKey: ScreenerSortKey,
  sortDir: "asc" | "desc",
): V2DiscoveryInstrumentItem[] {
  const mult = sortDir === "asc" ? 1 : -1;
  return [...items].sort((a, b) => {
    if (sortKey === "symbol") {
      return a.symbol.localeCompare(b.symbol) * mult;
    }
    const av = a[sortKey];
    const bv = b[sortKey];
    const aValid = typeof av === "number" && Number.isFinite(av);
    const bValid = typeof bv === "number" && Number.isFinite(bv);
    // Always keep missing / warmup nulls at the bottom regardless of sort direction
    if (!aValid && !bValid) return a.symbol.localeCompare(b.symbol);
    if (!aValid) return 1;
    if (!bValid) return -1;
    if (av === bv) return a.symbol.localeCompare(b.symbol);
    return (av - bv) * mult;
  });
}

function fmtPct(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}%`;
}

export const MarketPage: React.FC = () => {
  const { route, navigate, openSymbol } = useRouter();

  const initialMarket = (route.query.market?.toUpperCase() as MarketScope) || "ALL";
  const [market, setMarket] = useState<MarketScope>(
    ["ALL", "US", "HK", "CN", "CRYPTO"].includes(initialMarket) ? initialMarket : "ALL",
  );
  const [activeTheme, setActiveTheme] = useState<string | null>(route.query.theme || null);
  const [activeSector, setActiveSector] = useState<string | null>(null);
  const [searchText, setSearchText] = useState<string>(route.query.q || "");
  const [sortKey, setSortKey] = useState<ScreenerSortKey>("change_pct");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [selectedIdx, setSelectedIdx] = useState<number>(0);

  // Sync URL query params if navigated from Spotlight / Today Brief
  useEffect(() => {
    if (route.query.theme !== undefined && route.query.theme !== (activeTheme || "")) {
      setActiveTheme(route.query.theme || null);
    }
    const qMarket = route.query.market?.toUpperCase() as MarketScope | undefined;
    if (qMarket && ["ALL", "US", "HK", "CN", "CRYPTO"].includes(qMarket) && qMarket !== market) {
      setMarket(qMarket);
    }
  }, [route.query.theme, route.query.market]);

  const discoveryQuery = useQuery({
    queryKey: ["v2-market-discovery", market, activeTheme, searchText.trim()],
    queryFn: ({ signal }) =>
      fetchMarketDiscovery(
        {
          market: market === "ALL" ? undefined : market,
          theme: activeTheme,
          q: searchText.trim() || undefined,
        },
        signal,
      ),
    staleTime: 25_000,
    retry: false,
  });

  const discovery = discoveryQuery.data?.data;
  const sectors = discovery?.sectors ?? [];
  const themes = discovery?.frontier_themes ?? [];

  const filteredAndSorted = useMemo(() => {
    const base = discovery?.instruments ?? [];
    const bySector = activeSector ? base.filter((inst) => inst.sector === activeSector) : base;
    return sortDiscoveryInstruments(bySector, sortKey, sortDir);
  }, [discovery?.instruments, activeSector, sortKey, sortDir]);

  useEffect(() => {
    setSelectedIdx((prev) =>
      filteredAndSorted.length === 0 ? 0 : Math.max(0, Math.min(filteredAndSorted.length - 1, prev)),
    );
  }, [filteredAndSorted.length]);

  // J / K / Enter serene keyboard navigation across objective screener
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;
      if (e.metaKey || e.ctrlKey || e.altKey || filteredAndSorted.length === 0) return;

      if (e.key === "j" || e.key === "J") {
        e.preventDefault();
        setSelectedIdx((i) => Math.min(filteredAndSorted.length - 1, i + 1));
      } else if (e.key === "k" || e.key === "K") {
        e.preventDefault();
        setSelectedIdx((i) => Math.max(0, i - 1));
      } else if (e.key === "Enter") {
        const picked = filteredAndSorted[selectedIdx];
        if (picked) {
          e.preventDefault();
          openSymbol(picked.symbol);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [filteredAndSorted, selectedIdx, openSymbol]);

  const handleSort = (key: ScreenerSortKey) => {
    if (sortKey === key) {
      setSortDir((prev) => (prev === "desc" ? "asc" : "desc"));
    } else {
      setSortKey(key);
      setSortDir(key === "symbol" ? "asc" : "desc");
    }
  };

  const handleSelectTheme = (slug: string | null) => {
    setActiveTheme(slug);
    setActiveSector(null);
    const params = new URLSearchParams();
    if (market !== "ALL") params.set("market", market);
    if (slug) params.set("theme", slug);
    const qs = params.toString();
    navigate(qs ? `/market?${qs}` : "/market", { replace: true });
  };

  const hasFilters = Boolean(activeSector || activeTheme || searchText.trim() || market !== "ALL");

  const renderSortHeader = (label: string, key: ScreenerSortKey) => {
    const active = sortKey === key;
    return (
      <button
        type="button"
        className={`market-sort-btn ${active ? "is-sorted" : ""}`}
        onClick={() => handleSort(key)}
      >
        <span>{label}</span>
        {active ? (
          sortDir === "desc" ? (
            <ArrowDown size={11} strokeWidth={1.9} />
          ) : (
            <ArrowUp size={11} strokeWidth={1.9} />
          )
        ) : null}
      </button>
    );
  };

  return (
    <section className="ws-view-active" aria-label="市场发现">
      <div className="editorial-wrap-wide">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">市场发现</h1>
            <p className="masthead-sub">
              <span>跨市场客观体制横截面 · 无主观拼盘总分 · 支持 J / K 与 Enter 快速切入研究</span>
              {discoveryQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>

          <div className="hero2-toolbar-group">
            <SegmentedControl<MarketScope>
              ariaLabel="市场范围筛选"
              value={market}
              onChange={(next) => {
                setMarket(next);
                setActiveSector(null);
              }}
              options={[
                { value: "ALL", label: "全部" },
                { value: "US", label: "美股" },
                { value: "HK", label: "港股" },
                { value: "CN", label: "A股" },
                { value: "CRYPTO", label: "加密" },
              ]}
            />
            <div className="search-inline">
              <span className="search-inline-icon" aria-hidden="true">
                <Search size={13} strokeWidth={1.8} />
              </span>
              <input
                type="search"
                className="search-inline-input"
                placeholder="筛选代码 / 名称 / 行业…"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                aria-label="筛选标的"
              />
            </div>
            {hasFilters ? (
              <button
                type="button"
                className="ghost-btn"
                onClick={() => {
                  setMarket("ALL");
                  setActiveSector(null);
                  setSearchText("");
                  handleSelectTheme(null);
                }}
              >
                <X size={13} strokeWidth={1.8} />
                清除筛选
              </button>
            ) : null}
          </div>
        </div>

        {/* 4-tier magnitude-graduated Sector Heatmap */}
        <section aria-label="行业板块热力图">
          <div className="section-head">
            <h2 className="section-title">行业板块热力</h2>
            <span className="section-meta tabular">
              {sectors.length} 个板块 · 点击块面按行业筛选
            </span>
          </div>
          {sectors.length > 0 ? (
            <div className="heatmap-grid">
              {sectors.slice(0, 8).map((sec) => {
                const tierClass = classifyHeatTier(sec.avg_change_pct);
                const isActive = activeSector === sec.sector;
                const pct = sec.avg_change_pct;
                const leaderSym = sec.leaders[0]?.symbol;
                return (
                  <button
                    key={sec.sector}
                    type="button"
                    className={`heat-tile ${tierClass} ${isActive ? "active" : ""}`}
                    onClick={() =>
                      setActiveSector((prev) => (prev === sec.sector ? null : sec.sector))
                    }
                  >
                    <div className="heat-top">
                      <span className="heat-name">{sec.sector_zh || sec.sector}</span>
                      <span
                        className={`heat-pct ${
                          typeof pct === "number"
                            ? pct > 0
                              ? "txt-up"
                              : pct < 0
                                ? "txt-down"
                                : "txt-muted"
                            : "txt-muted"
                        }`}
                      >
                        {fmtPct(pct)}
                      </span>
                    </div>
                    <div className="heat-meta tabular">
                      {sec.instrument_count} 标的 · 涨 {sec.advancers} / 跌 {sec.decliners}
                      {leaderSym ? ` · 领涨 ${leaderSym}` : ""}
                    </div>
                  </button>
                );
              })}
            </div>
          ) : !discoveryQuery.isLoading ? (
            <div className="txt-muted" style={{ marginBottom: 18, fontSize: 12.5 }}>
              当前筛选下暂无板块热力数据。
            </div>
          ) : null}
        </section>

        {/* Wrapped 9 Frontier Industry Theme Chips (All 9 visible, zero clipping) */}
        <section aria-label="9 大前沿产业主题">
          <div className="theme-banner-row">
            <span className="section-title" style={{ fontSize: 13 }}>
              9 大前沿产业主题
            </span>
            <span className="section-meta">仅发现入口 · 不作策略强制过滤</span>
          </div>
          <div className="theme-row theme-row-wrap">
            <button
              type="button"
              className={`chip ${activeTheme === null ? "active" : ""}`}
              onClick={() => handleSelectTheme(null)}
            >
              全部主题
            </button>
            {themes.map((th) => (
              <button
                key={th.slug}
                type="button"
                className={`chip ${activeTheme === th.slug ? "active" : ""}`}
                title={`${th.description_zh}（${th.discovery_only_notice_zh}）`}
                onClick={() => handleSelectTheme(activeTheme === th.slug ? null : th.slug)}
              >
                <span>{th.name_zh}</span>
                <span className="theme-chip-meta tabular">
                  {typeof th.avg_change_pct === "number" && Number.isFinite(th.avg_change_pct)
                    ? `${th.symbol_count} 标的 · ${fmtPct(th.avg_change_pct)}`
                    : `${th.symbol_count} 标的`}
                </span>
              </button>
            ))}
          </div>
        </section>

        {/* Minimal Sortable Objective-Regime Screener */}
        <section className="surface-card" style={{ padding: "14px 18px" }} aria-label="客观体制筛选列表">
          <div className="section-head" style={{ padding: "4px 4px 10px" }}>
            <h2 className="section-title">
              客观体制横截面
              <span className="section-meta tabular">· {filteredAndSorted.length} 个标的</span>
            </h2>
            <span className="section-meta">
              指标统一源自单一 Wilder 计算引擎（预热期保留空值 —）
            </span>
          </div>

          <div className="clean-table-wrap">
            <table className="clean-table">
              <thead>
                <tr>
                  <th>{renderSortHeader("标的", "symbol")}</th>
                  <th>市场</th>
                  <th>近期走势</th>
                  <th className="num">{renderSortHeader("最新收盘", "price")}</th>
                  <th className="num">{renderSortHeader("涨跌幅", "change_pct")}</th>
                  <th>客观体制</th>
                  <th className="num">{renderSortHeader("Wilder RSI14", "rsi14")}</th>
                  <th className="num">{renderSortHeader("量比", "volume_ratio")}</th>
                  <th>规则策略观察</th>
                </tr>
              </thead>
              <tbody>
                {discoveryQuery.isLoading ? (
                  <tr>
                    <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                      正在读取本地 Parquet 横截面快照…
                    </td>
                  </tr>
                ) : filteredAndSorted.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="txt-muted" style={{ textAlign: "center", padding: 26 }}>
                      当前筛选条件下无匹配标的。
                    </td>
                  </tr>
                ) : (
                  filteredAndSorted.map((inst, idx) => {
                    const chg = inst.change_pct;
                    const primarySig = inst.strategy_signals[0];
                    return (
                      <tr
                        key={inst.symbol}
                        className={`is-clickable ${idx === selectedIdx ? "is-selected" : ""}`}
                        onMouseEnter={() => setSelectedIdx(idx)}
                        onClick={() => openSymbol(inst.symbol)}
                      >
                        <td>
                          <div style={{ fontWeight: 600 }}>{inst.symbol}</div>
                          <div className="txt-muted" style={{ fontSize: 11.5 }}>
                            {inst.name_zh || inst.name}
                          </div>
                        </td>
                        <td className="txt-muted">{inst.market}</td>
                        <td>
                          <Sparkline
                            values={inst.sparkline}
                            positive={typeof chg === "number" ? chg >= 0 : undefined}
                            width={64}
                            height={22}
                          />
                        </td>
                        <td
                          className={`num ${typeof inst.price === "number" && Number.isFinite(inst.price) ? "" : "txt-muted"}`}
                          style={{ fontWeight: typeof inst.price === "number" ? 560 : 400 }}
                        >
                          {formatInstrumentPrice(inst.price, inst.market, inst.symbol)}
                        </td>
                        <td className="num">
                          {typeof chg === "number" && Number.isFinite(chg) ? (
                            <span
                              className={`delta-pill ${
                                chg > 0 ? "delta-up" : chg < 0 ? "delta-down" : "delta-neutral"
                              }`}
                            >
                              {fmtPct(chg)}
                            </span>
                          ) : (
                            <span className="txt-muted">—</span>
                          )}
                        </td>
                        <td>
                          {inst.regime?.label_zh ? (
                            <span style={{ fontSize: 12.5 }}>{inst.regime.label_zh}</span>
                          ) : (
                            <span className="txt-muted">—</span>
                          )}
                        </td>
                        <td className={`num ${typeof inst.rsi14 === "number" ? "" : "txt-muted"}`}>
                          {typeof inst.rsi14 === "number" ? inst.rsi14.toFixed(1) : "—"}
                        </td>
                        <td className={`num ${typeof inst.volume_ratio === "number" ? "" : "txt-muted"}`}>
                          {typeof inst.volume_ratio === "number"
                            ? `${inst.volume_ratio.toFixed(2)}×`
                            : "—"}
                        </td>
                        <td className="txt-secondary" style={{ fontSize: 12 }}>
                          {primarySig ? (
                            <span title={primarySig.rule_summary}>
                              {primarySig.family_name_zh} · {primarySig.direction}
                            </span>
                          ) : (
                            <span className="txt-muted">无触发</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </section>
  );
};

export default MarketPage;
