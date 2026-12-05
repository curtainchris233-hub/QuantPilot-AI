"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  ChartCandlestick,
  Check,
  ChevronDown,
  Radar,
  Search,
} from "lucide-react";
import { fetchQuote, fetchWatchlist, type Quote, type WatchlistItem } from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useViewer } from "@/lib/viewer";
import {
  POPULAR_SYMBOLS,
  inferMarketLabel,
  isValidNavigableSymbol,
  normalizeSymbolInput,
} from "@/lib/format";
import { fmtPct } from "@/components/ui";

const MARKET_TZ_LABEL: Record<string, string> = {
  "America/New_York": "美东",
  "Asia/Hong_Kong": "香港",
  "Asia/Shanghai": "上海",
  UTC: "UTC",
};

/** 后端行情接口不返回市场时区，按标的所属交易所以本地规则推断（用于「更新」时间的时区标注）。 */
function inferMarketTimezone(symbol?: string | null): string {
  const s = (symbol || "").trim().toUpperCase();
  if (s.endsWith(".HK")) return "Asia/Hong_Kong";
  if (/\.(SH|SS|SZ|BJ)$/.test(s) || /^\d{6}$/.test(s)) return "Asia/Shanghai";
  if (s.endsWith("-USDT") || s.endsWith("-USD") || s.endsWith("-USDC")) return "UTC";
  return "America/New_York";
}

const FALLBACK_CANDIDATES = ["NVDA", "MSFT", "AAPL", "SPY", "0700.HK", "600519.SH", "BTC-USDT"];

/** 标的展示名：优先用项目内已有的中文名表，其次用后端返回的公司名，最后退回代码。 */
function displayCompanyName(symbol: string, fallback?: string | null): string | null {
  const upper = symbol.toUpperCase();
  const popular = POPULAR_SYMBOLS.find((item) => item.symbol.toUpperCase() === upper);
  if (popular) {
    const cjk = popular.name.split(/\s+/).find((part) => /[\u4e00-\u9fa5]/.test(part));
    return cjk || popular.name;
  }
  const clean = (fallback || "").trim();
  return clean || null;
}

/** 交易时区本地时间（含时区说明），用于「更新」时间，避免把 UTC 当成北京时间。 */
function formatMarketTime(iso: string | null | undefined, timeZone?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const tz = timeZone || "UTC";
  try {
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: tz,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).formatToParts(d);
    const pick = (type: string) => parts.find((p) => p.type === type)?.value || "";
    const stamp = `${pick("year")}-${pick("month")}-${pick("day")} ${pick("hour")}:${pick("minute")}:${pick("second")}`;
    const label = MARKET_TZ_LABEL[tz] || tz;
    return `${stamp}（${label}）`;
  } catch {
    return null;
  }
}

const QUALITY_ZH: Record<string, { text: string; tone: "positive" | "caution" | "neutral" | "negative" }> = {
  REALTIME: { text: "实时行情", tone: "positive" },
  DELAYED: { text: "延迟行情", tone: "caution" },
  EOD: { text: "收盘快照", tone: "neutral" },
  STALE: { text: "缓存行情", tone: "caution" },
  UNAVAILABLE: { text: "行情不可用", tone: "negative" },
};

/**
 * 投研分析统一标的栏（03 参考图第二行）：
 * 左侧标的选择器（真实切换 + 自选/热门候选 + 代码检索），中间该标的真实最新价与涨跌，
 * 右侧数据时间与质量状态，以及真实可用的「K线趋势」「选股雷达」入口。
 */
export function ResearchSymbolBar({
  symbol,
  onSelectSymbol,
  variant = "report",
}: {
  symbol: string;
  onSelectSymbol: (symbol: string) => void;
  /** report 视图展示复制/导出等动作时留出的语义位；其他视图不区分。 */
  variant?: "report" | "quant" | "ml_5y";
}) {
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  const quoteRes = useResource<Quote>({
    queryKey: ["predictions", "symbol-quote", symbol.toUpperCase()],
    queryFn: ({ signal }) => fetchQuote(symbol, false, { signal }),
    freshness: "realtime",
    enabled: Boolean(symbol),
  });

  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setWatchlist([]);
      return;
    }
    let alive = true;
    fetchWatchlist()
      .then((res) => {
        if (alive) setWatchlist(res.items || []);
      })
      .catch(() => {
        /* 访客或无自选：保持空列表，不虚构候选 */
      });
    return () => {
      alive = false;
    };
  }, [viewerReady, canAccessPrivate]);

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const candidates = useMemo(() => {
    const fromWatchlist = watchlist.map((item) => ({
      symbol: item.canonical_symbol,
      label: item.name || displayCompanyName(item.canonical_symbol) || item.canonical_symbol,
    }));
    const pool = fromWatchlist.length > 0
      ? fromWatchlist
      : FALLBACK_CANDIDATES.map((sym) => ({
          symbol: sym,
          label: displayCompanyName(sym) || sym,
        }));
    const keyword = query.trim().toLowerCase();
    const merged = [...pool];
    if (!merged.some((item) => item.symbol.toUpperCase() === symbol.toUpperCase())) {
      merged.unshift({ symbol: symbol.toUpperCase(), label: displayCompanyName(symbol, quoteRes.data?.name) || symbol });
    }
    if (!keyword) return merged.slice(0, 10);
    return merged
      .filter((item) => `${item.symbol} ${item.label}`.toLowerCase().includes(keyword))
      .slice(0, 10);
  }, [watchlist, query, symbol, quoteRes.data?.name]);

  const applySymbol = (raw: string) => {
    const normalized = normalizeSymbolInput(raw);
    const check = isValidNavigableSymbol(normalized);
    if (!check.valid) {
      setInputError(check.reason || "请输入有效的代码，例如 NVDA / 0700.HK / 600519.SH / BTC-USDT");
      return;
    }
    setInputError(null);
    setQuery("");
    setOpen(false);
    onSelectSymbol(check.normalized);
  };

  const quote = quoteRes.data;
  const price = typeof quote?.price === "number" && Number.isFinite(quote.price) ? quote.price : null;
  const changePct =
    typeof quote?.change_percent === "number" && Number.isFinite(quote.change_percent)
      ? quote.change_percent
      : null;
  const change = typeof quote?.change === "number" && Number.isFinite(quote.change) ? quote.change : null;
  const movingTone = changePct === null ? "text-muted" : changePct > 0 ? "text-up" : changePct < 0 ? "text-down" : "text-muted";
  const quality = QUALITY_ZH[quote?.quality_status || ""] || null;
  const updatedLabel = formatMarketTime(quote?.updated_at, inferMarketTimezone(symbol));
  const marketLabel = inferMarketLabel(symbol);
  const name = displayCompanyName(symbol, quote?.name);
  // 按钮可见文本 = 代码 + 「公司名（市场）」；aria-label 必须把可见文本一并包含，
  // 否则屏幕阅读器听到的名字与眼睛看到的对不上（label-content-name-mismatch）。
  const visibleCompany = name ? `${name}（${marketLabel}）` : `（${marketLabel}）`;

  return (
    <div
      className={clsx(
        "glass-card relative flex flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2",
        open ? "z-30" : "z-10",
      )}
      data-testid="research-symbol-bar"
      data-variant={variant}
    >
      {/* 标的选择器 */}
      <div ref={wrapRef} className="relative min-w-0">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-haspopup="listbox"
          aria-label={`当前标的 ${symbol} ${visibleCompany}，点击切换`}
          className="pressable flex h-9 min-w-[188px] items-center gap-2 rounded-control border border-line bg-panelSolid px-2.5 text-left text-label text-ink hover:border-accent/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/40"
        >
          <span className="num text-lead font-bold tracking-tight">{symbol}</span>
          <span className="min-w-0 flex-1 truncate text-micro text-inkSoft">{visibleCompany}</span>
          <ChevronDown
            className={clsx("h-4 w-4 shrink-0 text-muted transition-transform duration-fast", open && "rotate-180")}
            aria-hidden
          />
        </button>

        {open ? (
          <div
            role="dialog"
            aria-label="切换标的"
            className="absolute left-0 top-[calc(100%+6px)] z-40 w-[320px] max-w-[calc(100vw-32px)] rounded-card border border-line bg-panelSolid p-2 shadow-raised"
          >
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (query.trim()) applySymbol(query);
              }}
              className="flex items-center gap-1.5"
            >
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" aria-hidden />
                <input
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value);
                    if (inputError) setInputError(null);
                  }}
                  autoFocus
                  spellCheck={false}
                  autoComplete="off"
                  aria-label="输入代码或名称"
                  placeholder="代码或名称，如 NVDA / 腾讯 / 600519"
                  className="h-8 w-full rounded-control border border-line bg-panelAlt pl-7 pr-2 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
                />
              </div>
              <button
                type="submit"
                className="pressable h-8 shrink-0 rounded-control bg-accent px-2.5 text-micro font-semibold text-onAccent hover:bg-accentStrong"
              >
                切换
              </button>
            </form>
            {inputError ? (
              <p role="alert" className="mt-1.5 rounded-control bg-negativeSoft px-2 py-1 text-nano text-negative">
                {inputError}
              </p>
            ) : null}
            <ul role="listbox" aria-label="可选标的" className="mt-1.5 max-h-[248px] overflow-y-auto">
              {candidates.length === 0 ? (
                <li className="px-2 py-2 text-nano text-muted">没有匹配的标的，请直接输入代码后切换</li>
              ) : (
                candidates.map((item) => {
                  const isCurrent = item.symbol.toUpperCase() === symbol.toUpperCase();
                  return (
                    <li key={item.symbol}>
                      <button
                        type="button"
                        role="option"
                        aria-selected={isCurrent}
                        onClick={() => applySymbol(item.symbol)}
                        className={clsx(
                          "pressable flex w-full items-center justify-between gap-2 rounded-control px-2 py-1.5 text-left text-micro transition-colors duration-fast",
                          isCurrent ? "bg-accentSoft text-accentStrong" : "text-inkSoft hover:bg-panelAlt hover:text-ink",
                        )}
                      >
                        <span className="num font-semibold">{item.symbol}</span>
                        <span className="min-w-0 flex-1 truncate text-nano text-muted">{item.label}</span>
                        {isCurrent ? <Check className="h-3.5 w-3.5 shrink-0 text-accent" aria-hidden /> : null}
                      </button>
                    </li>
                  );
                })
              )}
            </ul>
            <p className="mt-1.5 border-t border-line px-1 pt-1.5 text-nano text-muted">
              {watchlist.length > 0 ? "候选来自你的自选股；也可直接输入任意可研究代码。" : "未登录时展示常用标的；也可直接输入任意可研究代码。"}
            </p>
          </div>
        ) : null}
      </div>

      <span className="hidden h-6 w-px bg-line md:block" aria-hidden />

      {/* 最新价与涨跌 */}
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <span className="num text-[21px] font-bold leading-7 tracking-tight text-ink">
          {quoteRes.loading && price === null ? "—" : price !== null ? price.toLocaleString("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 4,
          }) : "不可用"}
        </span>
        {change !== null ? (
          <span className={clsx("num text-label font-semibold", movingTone)}>
            {change > 0 ? "+" : ""}
            {change.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </span>
        ) : null}
        {changePct !== null ? (
          <span className={clsx("num text-label font-semibold", movingTone)}>{fmtPct(changePct)}</span>
        ) : null}
        {quoteRes.error ? (
          <span className="text-nano text-caution">行情暂不可用：{quoteRes.errorMessage || "接口未返回"}</span>
        ) : null}
      </div>

      <div className="ml-auto flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="flex items-center gap-1.5 text-nano text-muted">
          <span className={clsx("inline-block h-1.5 w-1.5 rounded-full", quality ? "bg-accent" : "bg-mutedSoft")} aria-hidden />
          {updatedLabel ? <span className="num">更新：{updatedLabel}</span> : <span>数据时间未返回</span>}
          {quality ? (
            <span className={clsx(
              "rounded-pill px-1.5 py-0.5",
              quality.tone === "positive" && "bg-positiveSoft text-positive",
              quality.tone === "caution" && "bg-cautionSoft text-caution",
              quality.tone === "negative" && "bg-negativeSoft text-negative",
              quality.tone === "neutral" && "bg-panelAlt text-inkSoft",
            )}>
              {quality.text}
            </span>
          ) : null}
        </span>
        <div className="flex items-center gap-1.5">
          <Link
            href={`/trend?symbol=${encodeURIComponent(symbol)}`}
            className="pressable inline-flex h-8 items-center gap-1.5 rounded-control border border-accent/45 bg-panelSolid px-2.5 text-micro font-medium text-accentStrong hover:bg-accentSoft"
          >
            <ChartCandlestick className="h-3.5 w-3.5" aria-hidden />
            K线趋势
          </Link>
          <Link
            href="/screener"
            className="pressable inline-flex h-8 items-center gap-1.5 rounded-control bg-accent px-2.5 text-micro font-semibold text-onAccent shadow-cta hover:bg-accentStrong"
          >
            <Radar className="h-3.5 w-3.5" aria-hidden />
            选股雷达
          </Link>
        </div>
      </div>
    </div>
  );
}
