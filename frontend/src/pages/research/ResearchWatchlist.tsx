import { ChevronLeft } from "lucide-react";
import { formatModShortcut } from "@/lib/keyboardRegistry";
import { Sparkline } from "@/components/Sparkline";
import { currencySymbolFor, fmtPrice, fmtPct } from "./researchLabels";
import type { ResearchWorkspace } from "./useResearchWorkspace";

export function ResearchWatchlist({
  openSymbol,
  replay,
  watchlistCollapsed,
  toggleWatchlist,
  symbol,
  watchlistElRef,
  watchlistW,
  wlFilter,
  setWlFilter,
  discoveryQuery,
  sortedWatchlist,
}: ResearchWorkspace["watchlist"]) {
  return (
    <>
      {/* Mobile Horizontal Symbol Strip (visible <= 900px) */}
      <div className="mobile-symbol-strip" aria-label="快速切换标的">
        {sortedWatchlist.slice(0, 14).map((item) => (
          <button
            key={item.symbol}
            type="button"
            className={`chip ${item.symbol === symbol ? "active" : ""}`}
            onClick={() => openSymbol(item.symbol)}
          >
            <span>{item.symbol}</span>
            {typeof item.change_pct === "number" ? (
              <span className="tabular">{fmtPct(item.change_pct)}</span>
            ) : null}
          </button>
        ))}
      </div>

      {/* Left Collapsible Apple Stocks Watchlist (228px, zero ticker truncation) */}
      <aside
        ref={watchlistElRef}
        id="researchWatchlist"
        className={`research-watchlist ${watchlistCollapsed ? "is-collapsed" : ""}`}
        style={{ width: `${watchlistW}px`, flexBasis: `${watchlistW}px` }}
        aria-label="自选标的"
      >
        <div className="pane-head">
          <div className="pane-head-title">
            <span className="pane-kicker">自选标的</span>
            {replay.replayActive ? (
              <span
                className="wl-live-badge"
                title="主图处于防前视历史回放，左侧自选列表显示当前最新已收盘快照"
              >
                实时快照
              </span>
            ) : null}
          </div>
          <button
            type="button"
            className="icon-btn"
            title={`收起自选栏 (${formatModShortcut("[")})`}
            aria-label="收起自选栏"
            onClick={toggleWatchlist}
          >
            <ChevronLeft size={14} strokeWidth={1.6} />
          </button>
        </div>
        <div className="wl-search-wrap">
          <input
            type="search"
            className="wl-search-input"
            placeholder="筛选代码或中文名…"
            aria-label="筛选自选标的"
            value={wlFilter}
            onChange={(e) => setWlFilter(e.target.value)}
          />
        </div>
        <div className="wl-list">
          {discoveryQuery.isLoading && sortedWatchlist.length === 0 ? (
            Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} style={{ padding: "8px 7px" }} aria-hidden="true">
                <div className="hero-skeleton" style={{ width: "86%", height: 24 }} />
              </div>
            ))
          ) : sortedWatchlist.length > 0 ? (
            sortedWatchlist.slice(0, 48).map((item) => {
              const isActive = item.symbol === symbol;
              const itemCur = currencySymbolFor(
                item.market === "CN" ? "CNY" : item.market === "HK" ? "HKD" : "USD",
                item.symbol,
              );
              const chg = item.change_pct;
              const pillCls =
                typeof chg !== "number"
                  ? "delta-neutral"
                  : chg > 0
                    ? "delta-up"
                    : chg < 0
                      ? "delta-down"
                      : "delta-neutral";

              return (
                <button
                  key={item.symbol}
                  type="button"
                  className={`wl-row wl-row-hero ${isActive ? "active" : ""}`}
                  onClick={() => openSymbol(item.symbol)}
                >
                  <div style={{ minWidth: 0 }}>
                    <span className="wl-sym">{item.symbol}</span>
                    <span className="wl-cn">{item.name_zh || item.name}</span>
                  </div>
                  <Sparkline
                    values={item.sparkline}
                    positive={(chg ?? 0) >= 0}
                    tone={item.price === null ? "muted" : undefined}
                    width={30}
                    height={16}
                    className="wl-spark"
                  />
                  <div className="wl-right">
                    <span className="wl-price">{fmtPrice(item.price, itemCur)}</span>
                    <span className={`wl-chg ${pillCls}`}>
                      {typeof chg === "number" ? fmtPct(chg) : "未缓存"}
                    </span>
                  </div>
                </button>
              );
            })
          ) : (
            <div className="txt-muted" style={{ padding: "14px 8px", fontSize: 12 }}>
              未找到匹配标的，可使用 {formatModShortcut("K")} 搜索全市场。
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
