"use client";

import type { FormEvent, RefObject } from "react";
import clsx from "clsx";
import {
  BookOpenText,
  ChevronRight,
  KeyRound,
  Search,
  Sparkles,
  Star,
  TrendingUp,
  X,
} from "lucide-react";
import { POPULAR_SYMBOLS } from "@/lib/format";

export interface SymbolSearchMatch {
  symbol: string;
  name: string;
  market: string;
}

const ADMIN_LOGIN_KEYWORDS = ["登录", "管理员", "admin", "login", "signin", "sign in"];

function matchesAdminLoginKeyword(raw: string): boolean {
  const q = raw.trim().toLowerCase();
  if (!q) return false;
  return ADMIN_LOGIN_KEYWORDS.some((kw) => kw.includes(q) || q.includes(kw));
}

export function GlobalSymbolSearch({
  topSearchRef,
  query,
  normalizedQuery,
  queryValid,
  searchFocused,
  searchError,
  presenceMounted,
  presenceState,
  matchedSymbols,
  activeSearchIdx,
  pinnedSymbols,
  recent,
  recentModuleLabel,
  onFocusChange,
  onQueryChange,
  onClear,
  onSubmit,
  onArrowMove,
  onEscape,
  onHoverIdx,
  onNavigate,
  onNavigateAdminLogin,
  onTogglePin,
}: {
  topSearchRef: RefObject<HTMLInputElement | null>;
  query: string;
  normalizedQuery: string;
  queryValid: boolean;
  searchFocused: boolean;
  searchError: string | null;
  presenceMounted: boolean;
  presenceState: "open" | "entering" | "exiting" | "closed";
  matchedSymbols: readonly SymbolSearchMatch[];
  activeSearchIdx: number;
  pinnedSymbols: string[];
  recent: string[];
  recentModuleLabel: string;
  onFocusChange: (focused: boolean) => void;
  onQueryChange: (next: string) => void;
  onClear: () => void;
  onSubmit: (e: FormEvent) => void;
  onArrowMove: (delta: 1 | -1) => void;
  onEscape: () => void;
  onHoverIdx: (idx: number) => void;
  onNavigate: (sym: string, target: "contextual" | "stock" | "trend" | "predictions" | "research") => void;
  onNavigateAdminLogin?: () => void;
  onTogglePin: (sym: string) => void;
}) {
  const showAdminShortcut = Boolean(onNavigateAdminLogin && matchesAdminLoginKeyword(query));

  return (
    <div
      className="relative"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
          onFocusChange(false);
        }
      }}
    >
      <form role="search" onSubmit={onSubmit}>
        <label htmlFor="glacier-global-search" className="sr-only">
          搜索股票代码、名称或管理命令
        </label>
        <div
          className={clsx(
            "flex h-9 w-[172px] items-center gap-2 rounded-pill border bg-panelSolid/95 px-3 shadow-[inset_0_1px_2px_rgba(50,96,150,0.06)] transition-[border-color,background-color] duration-fast ease-snappy lg:w-[296px]",
            searchError
              ? "border-negative/60 ring-2 ring-negative/20"
              : searchFocused
                ? "border-accent/55 bg-panelSolid ring-2 ring-accent/20"
                : "border-line hover:border-lineStrong",
          )}
        >
          <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
          <input
            id="glacier-global-search"
            ref={topSearchRef}
            role="combobox"
            aria-expanded={searchFocused && presenceMounted}
            aria-controls="glacier-global-search-listbox"
            aria-autocomplete="list"
            value={query}
            onFocus={() => onFocusChange(true)}
            onChange={(e) => onQueryChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                onEscape();
                e.currentTarget.blur();
              } else if (e.key === "ArrowDown" && matchedSymbols.length > 0) {
                e.preventDefault();
                onArrowMove(1);
              } else if (e.key === "ArrowUp" && matchedSymbols.length > 0) {
                e.preventDefault();
                onArrowMove(-1);
              } else if (e.key === "Enter" && showAdminShortcut && matchedSymbols.length === 0 && !queryValid) {
                e.preventDefault();
                onNavigateAdminLogin?.();
              }
            }}
            placeholder="搜代码、名称或输入「管理员登录」"
            autoComplete="off"
            spellCheck={false}
            className="w-full min-w-0 bg-transparent text-label text-ink placeholder:text-mutedSoft focus:outline-none"
          />
          {query ? (
            <button
              type="button"
              aria-label="清空搜索"
              onClick={onClear}
              className="pressable rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <X className="h-3 w-3" aria-hidden />
            </button>
          ) : (
            <kbd className="hidden shrink-0 rounded-md border border-line bg-panelAlt px-1.5 py-0.5 font-sans text-nano font-medium text-muted sm:inline-block">
              ⌘K
            </kbd>
          )}
        </div>
      </form>

      {presenceMounted ? (
        <div
          id="glacier-global-search-listbox"
          role="listbox"
          aria-label="全局搜索与快捷入口"
          className={clsx(
            "absolute right-0 top-11 z-50 w-[340px] origin-top-right rounded-[16px] border border-lineStrong bg-panelSolid/95 p-2.5 shadow-raised backdrop-blur-md",
            "transition-[transform,opacity] duration-fast ease-out-expo",
            presenceState === "open"
              ? "translate-y-0 scale-100 opacity-100"
              : "-translate-y-1.5 scale-[0.96] opacity-0",
          )}
        >
          {searchError ? (
            <div
              role="alert"
              className="mb-2 rounded-control border border-negative/30 bg-negativeSoft/85 px-2.5 py-2 text-micro text-negative"
            >
              {searchError}
            </div>
          ) : null}

          {query.trim() ? (
            <div className="space-y-1.5">
              {showAdminShortcut ? (
                <div className="pb-1">
                  <div className="px-2 py-0.5 text-nano font-medium text-muted">快捷命令</div>
                  <button
                    type="button"
                    role="option"
                    aria-selected={matchedSymbols.length === 0}
                    data-testid="search-admin-login"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onNavigateAdminLogin?.();
                    }}
                    className="pressable mt-1 flex w-full items-center justify-between rounded-control border border-accent/35 bg-accentSoft/70 px-2.5 py-2 text-left text-label font-semibold text-accentStrong hover:bg-accentSoft"
                  >
                    <span className="inline-flex items-center gap-2">
                      <KeyRound className="h-4 w-4 shrink-0" aria-hidden />
                      <span>前往管理员登录</span>
                    </span>
                    <ChevronRight className="h-4 w-4 shrink-0" aria-hidden />
                  </button>
                </div>
              ) : null}

              {matchedSymbols.length > 0 ? (
                <div>
                  <div className="px-2 py-0.5 text-nano font-medium text-muted">
                    匹配标的（↑↓ 选择，Enter 直达{recentModuleLabel}）
                  </div>
                  <div className="mt-1 space-y-0.5">
                    {matchedSymbols.map((m, idx) => (
                      <button
                        key={m.symbol}
                        type="button"
                        role="option"
                        aria-selected={idx === activeSearchIdx}
                        onMouseDown={(e) => {
                          e.preventDefault();
                          onNavigate(m.symbol, "contextual");
                        }}
                        onMouseEnter={() => onHoverIdx(idx)}
                        className={clsx(
                          "pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label",
                          idx === activeSearchIdx
                            ? "bg-accentSoft/85 text-ink"
                            : "text-inkSoft hover:bg-panelAlt",
                        )}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <strong className="num font-semibold text-ink">{m.symbol}</strong>
                          <span className="truncate text-micro text-muted">{m.name}</span>
                        </span>
                        <span className="rounded-pill border border-line bg-panelSolid px-1.5 py-0.5 text-nano text-muted">
                          {m.market}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : !queryValid && !showAdminShortcut ? (
                <div className="rounded-control border border-line bg-panelAlt/80 px-3 py-2.5 text-micro text-inkSoft">
                  <div className="font-semibold text-ink">未找到匹配标的「{query.trim()}」</div>
                  <p className="mt-1 text-muted">
                    请输入有效美股（AAPL/NVDA）、港股（0700.HK）、A股（600519.SH）或加密代码（BTC-USDT），或点击下方常用标的：
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {["NVDA", "AAPL", "0700.HK", "600519.SH", "BTC-USDT"].map((sym) => (
                      <button
                        key={sym}
                        type="button"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          onNavigate(sym, "contextual");
                        }}
                        className="num pressable rounded-pill border border-line bg-panelSolid px-2 py-0.5 text-nano font-medium text-ink hover:border-accent hover:text-accentStrong"
                      >
                        {sym}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}

              {queryValid ? (
                <div className="border-t border-line pt-1.5">
                  <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">
                    快速直达 · <span className="num font-semibold text-ink">{normalizedQuery}</span>
                  </div>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onNavigate(normalizedQuery, "stock");
                    }}
                    className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>个股详情与综合评分</span>
                    <ChevronRight className="h-3.5 w-3.5 text-muted" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onNavigate(normalizedQuery, "trend");
                    }}
                    className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>K 线趋势与历史复盘</span>
                    <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onNavigate(normalizedQuery, "predictions");
                    }}
                    className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>投研分析 · 量化体检与胜率</span>
                    <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onNavigate(normalizedQuery, "research");
                    }}
                    className="pressable flex w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>投研分析 · AI 证据链研报</span>
                    <BookOpenText className="h-3.5 w-3.5 text-accent" aria-hidden />
                  </button>
                </div>
              ) : null}
            </div>
          ) : (
            <div className="space-y-2.5">
              {pinnedSymbols.length > 0 ? (
                <div>
                  <div className="flex items-center justify-between px-2 py-0.5 text-[10.5px] font-medium text-muted">
                    <span className="inline-flex items-center gap-1">
                      <Star className="h-3 w-3 fill-caution text-caution" aria-hidden />
                      我的常用
                    </span>
                    <span>点击星标可增删</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                    {pinnedSymbols.map((sym) => (
                      <span
                        key={sym}
                        className="inline-flex items-center rounded-pill border border-accent/35 bg-accentSoft/45 pl-2.5 pr-1 py-0.5 text-micro font-medium text-ink"
                      >
                        <button
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            onNavigate(sym, "contextual");
                          }}
                          className="num hover:text-accentStrong"
                        >
                          {sym}
                        </button>
                        <button
                          type="button"
                          aria-label={`从我的常用移除 ${sym}`}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            onTogglePin(sym);
                          }}
                          className="ml-1 rounded-full p-0.5 text-muted hover:text-ink"
                        >
                          <X className="h-2.5 w-2.5" aria-hidden />
                        </button>
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}
              {recent.length > 0 ? (
                <div>
                  <div className="flex items-center justify-between px-2 py-0.5 text-[10.5px] font-medium text-muted">
                    <span>最近查看</span>
                    <span>直达{recentModuleLabel}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                    {recent.map((sym) => (
                      <button
                        key={sym}
                        type="button"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          onNavigate(sym, "contextual");
                        }}
                        className="num pressable rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-micro font-medium text-ink hover:border-accent hover:text-accentStrong"
                      >
                        {sym}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
              <div>
                <div className="px-2 py-0.5 text-[10.5px] font-medium text-muted">常用跨市场标的</div>
                <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                  {POPULAR_SYMBOLS.slice(0, 6).map((p) => {
                    const pinned = pinnedSymbols.includes(p.symbol);
                    return (
                      <span
                        key={p.symbol}
                        className="inline-flex items-center rounded-pill border border-line bg-panelAlt/85 pl-2.5 pr-1 py-0.5 text-micro text-inkSoft hover:border-accent hover:bg-panelSolid"
                      >
                        <button
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            onNavigate(p.symbol, "contextual");
                          }}
                          className="hover:text-accentStrong"
                        >
                          <span className="num font-semibold text-ink">{p.symbol}</span>{" "}
                          <span className="text-nano text-muted">{p.name.split(" ")[0]}</span>
                        </button>
                        <button
                          type="button"
                          aria-label={pinned ? `取消收藏 ${p.symbol}` : `加入我的常用 ${p.symbol}`}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            onTogglePin(p.symbol);
                          }}
                          className="ml-1 rounded-full p-0.5 text-muted hover:text-caution"
                        >
                          <Star
                            className={clsx("h-3 w-3", pinned && "fill-caution text-caution")}
                            aria-hidden
                          />
                        </button>
                      </span>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
