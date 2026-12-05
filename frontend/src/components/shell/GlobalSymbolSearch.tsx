"use client";

import { useEffect, useState } from "react";
import type { FormEvent, RefObject } from "react";
import clsx from "clsx";
import {
  BookOpenText,
  ChevronRight,
  KeyRound,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  Star,
  TrendingUp,
  X,
} from "lucide-react";
import { POPULAR_SYMBOLS } from "@/lib/format";
import type { GlobalSearchResult } from "@/lib/globalSearch";

export type SymbolSearchMatch = GlobalSearchResult;
export type SymbolSearchTarget = "contextual" | "stock" | "trend" | "predictions" | "research";

const ADMIN_LOGIN_KEYWORDS = ["登录", "管理员", "admin", "login", "signin", "sign in"];

function matchesAdminLoginKeyword(raw: string): boolean {
  const q = raw.trim().toLowerCase();
  if (!q) return false;
  return ADMIN_LOGIN_KEYWORDS.some((kw) => kw.includes(q) || q.includes(kw));
}

function supportClass(selectable: boolean): string {
  return selectable
    ? "border-positive/25 bg-positiveSoft text-positive"
    : "border-caution/30 bg-cautionSoft text-caution";
}

export function GlobalSymbolSearch({
  topSearchRef,
  inputId = "glacier-global-search",
  listboxId = "glacier-global-search-listbox",
  compact = false,
  query,
  normalizedQuery,
  queryValid,
  searchFocused,
  searchError,
  remoteSearchError,
  searchLoading,
  searchDebouncing,
  searchPartial,
  searchTotal,
  searchWarnings,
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
  onActivateResult,
  onUnsupportedResult,
  onNavigateAdminLogin,
  onRetrySearch,
  onTogglePin,
}: {
  topSearchRef: RefObject<HTMLInputElement | null>;
  inputId?: string;
  listboxId?: string;
  compact?: boolean;
  query: string;
  normalizedQuery: string;
  queryValid: boolean;
  searchFocused: boolean;
  searchError: string | null;
  remoteSearchError: string | null;
  searchLoading: boolean;
  searchDebouncing: boolean;
  searchPartial: boolean;
  searchTotal: number | null;
  searchWarnings: readonly string[];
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
  onNavigate: (sym: string, target: SymbolSearchTarget) => void;
  onActivateResult: (match: SymbolSearchMatch) => void;
  onUnsupportedResult: (match: SymbolSearchMatch) => void;
  onNavigateAdminLogin?: () => void;
  onRetrySearch: () => void;
  onTogglePin: (sym: string) => void;
}) {
  const [hydrated, setHydrated] = useState(false);
  const trimmed = query.trim();
  const hasQuery = trimmed.length > 0;
  const showAdminShortcut = Boolean(onNavigateAdminLogin && matchesAdminLoginKeyword(query));
  const searching = searchLoading || searchDebouncing;
  const exactSupported = matchedSymbols.some(
    (item) =>
      item.selectable &&
      (item.symbol.toUpperCase() === normalizedQuery.toUpperCase() ||
        item.canonicalSymbol.toUpperCase() === normalizedQuery.toUpperCase()),
  );
  const exactMatches = matchedSymbols.filter(
    (item) =>
      item.symbol.toUpperCase() === normalizedQuery.toUpperCase() ||
      item.canonicalSymbol.toUpperCase() === normalizedQuery.toUpperCase(),
  );
  const exactUnsupported =
    exactMatches.length > 0 && !exactMatches.some((item) => item.selectable);
  const partialEmpty =
    !searching &&
    !remoteSearchError &&
    matchedSymbols.length === 0 &&
    searchPartial;
  const optionId = (idx: number) => `${listboxId}-option-${idx}`;
  const panelId = `${listboxId}-panel`;
  const listboxMounted = presenceMounted && hasQuery;
  const activeDescendant =
    listboxMounted && matchedSymbols.length > 0 && searchFocused && !searching
      ? optionId(activeSearchIdx)
      : undefined;
  const statusText = !hasQuery
    ? ""
    : searching
      ? "正在搜索后端标的目录"
      : remoteSearchError
        ? `搜索失败：${remoteSearchError}`
        : matchedSymbols.length === 0
          ? searchPartial
            ? "后端返回了部分结果，但本次没有可展示条目"
            : "后端没有返回匹配标的"
          : `找到 ${matchedSymbols.length} 条结果${searchPartial ? "，当前为部分结果" : ""}`;

  const activate = (match: SymbolSearchMatch) => {
    if (match.selectable) onActivateResult(match);
    else onUnsupportedResult(match);
  };

  useEffect(() => {
    setHydrated(true);
  }, []);

  return (
    <div
      className={clsx("relative min-w-0", compact ? "w-full" : undefined)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
          onFocusChange(false);
        }
      }}
    >
      <form role="search" onSubmit={onSubmit} className={compact ? "w-full" : undefined}>
        <label htmlFor={inputId} className="sr-only">
          搜索股票代码、名称、市场与管理命令
        </label>
        <div
          className={clsx(
            "flex h-9 items-center gap-2 rounded-pill border bg-panelSolid/95 px-3 shadow-[inset_0_1px_2px_rgba(50,96,150,0.06)] transition-[border-color,background-color] duration-fast ease-snappy",
            compact ? "w-full" : "w-[172px] lg:w-[296px]",
            searchError || remoteSearchError
              ? "border-negative/60 ring-2 ring-negative/20"
              : searchFocused
                ? "border-accent/55 bg-panelSolid ring-2 ring-accent/20"
                : "border-line hover:border-lineStrong",
          )}
        >
          <Search className="h-3.5 w-3.5 shrink-0 text-muted" aria-hidden />
          <input
            id={inputId}
            ref={topSearchRef}
            role="combobox"
            aria-expanded={searchFocused && presenceMounted}
            aria-controls={listboxMounted ? listboxId : panelId}
            aria-autocomplete="list"
            aria-busy={searching}
            aria-activedescendant={activeDescendant}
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
              } else if (
                e.key === "Enter" &&
                showAdminShortcut &&
                matchedSymbols.length === 0 &&
                !queryValid
              ) {
                e.preventDefault();
                onNavigateAdminLogin?.();
              }
            }}
            placeholder="搜代码、名称或输入「管理员登录」"
            autoComplete="off"
            spellCheck={false}
            data-search-hydrated={hydrated ? "true" : "false"}
            className="w-full min-w-0 bg-transparent text-label text-ink placeholder:text-mutedSoft focus:outline-none"
          />
          {query ? (
            <button
              type="button"
              aria-label="清空搜索"
              onClick={onClear}
              className="pressable shrink-0 rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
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

      <div className="sr-only" role="status" aria-live="polite">
        {statusText}
      </div>

      <div
        id={panelId}
        role="dialog"
        aria-label="全局搜索与快捷入口"
        aria-hidden={!presenceMounted}
        hidden={!presenceMounted}
        className={clsx(
          "absolute top-11 z-50 origin-top-right rounded-[16px] border border-lineStrong bg-panelSolid/95 p-2.5 shadow-raised backdrop-blur-md",
          compact
            ? "left-0 right-0 w-auto max-w-[calc(100vw-16px)]"
            : "right-0 w-[min(380px,calc(100vw-24px))]",
          "transition-[transform,opacity] duration-fast ease-out-expo",
          presenceState === "open"
            ? "translate-y-0 scale-100 opacity-100"
            : "-translate-y-1.5 scale-[0.96] opacity-0",
        )}
      >
        {presenceMounted ? (
          <>
          {searchError ? (
            <div
              role="alert"
              className="mb-2 rounded-control border border-negative/30 bg-negativeSoft/85 px-2.5 py-2 text-micro text-negative"
            >
              {searchError}
            </div>
          ) : null}

          {showAdminShortcut ? (
            <div className="pb-1">
              <div className="px-2 py-0.5 text-nano font-medium text-muted">快捷命令</div>
              <button
                type="button"
                data-testid="search-admin-login"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => onNavigateAdminLogin?.()}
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

          {hasQuery ? (
            <div className="space-y-1.5">
              {searching ? (
                <div
                  className="rounded-control border border-line bg-panelAlt/70 px-3 py-2.5 text-micro text-inkSoft"
                  role="status"
                  aria-live="polite"
                >
                  <div className="flex items-center gap-2 font-medium text-ink">
                    <Loader2 className="qp-spinner h-3.5 w-3.5 text-accent" aria-hidden />
                    {searchDebouncing ? "等待输入完成…" : "正在查询后端标的目录…"}
                  </div>
                  <p className="mt-1 text-muted">不会用内置的少量常用标的冒充搜索结果。</p>
                </div>
              ) : null}

              {!searching && remoteSearchError ? (
                <div
                  role="alert"
                  className="rounded-control border border-negative/30 bg-negativeSoft/85 px-3 py-2.5 text-micro text-ink"
                >
                  <div className="font-semibold text-negative">搜索服务不可用</div>
                  <p className="mt-1 break-words text-inkSoft">{remoteSearchError}</p>
                  <button
                    type="button"
                    onClick={onRetrySearch}
                    className="pressable mt-2 inline-flex min-h-9 items-center gap-1 rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-nano font-semibold text-ink hover:border-accent/50"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden />
                    重试搜索
                  </button>
                </div>
              ) : null}

              {!searching && !remoteSearchError && searchWarnings.length > 0 ? (
                <div className="rounded-control border border-caution/30 bg-cautionSoft/70 px-2.5 py-2 text-micro text-inkSoft">
                  <div className="font-semibold text-caution">部分结果提示</div>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">
                    {searchWarnings.slice(0, 3).map((warning) => (
                      <li key={warning}>{warning}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {!searching && !remoteSearchError && matchedSymbols.length > 0 ? (
                <div className="flex flex-wrap items-center justify-between gap-1 px-2 py-0.5 text-nano font-medium text-muted">
                    <span>
                      匹配标的（↑↓ 选择，Enter 直达{recentModuleLabel}）
                    </span>
                    <span className="num">
                      显示 {matchedSymbols.length} / 共 {searchTotal ?? "未知"}
                      {searchPartial ? " · 部分" : ""}
                    </span>
                </div>
              ) : null}
              <div
                id={listboxId}
                role="listbox"
                aria-label="后端匹配标的"
                aria-busy={searching}
                className={clsx(
                  "space-y-0.5",
                  !searching && !remoteSearchError && matchedSymbols.length > 0 ? "mt-1" : "sr-only",
                )}
              >
                {!searching && !remoteSearchError
                  ? matchedSymbols.map((match, idx) => (
                      <button
                        key={match.key}
                        id={optionId(idx)}
                        type="button"
                        role="option"
                        aria-selected={idx === activeSearchIdx}
                        aria-disabled={!match.selectable}
                        title={
                          match.reasonZh ||
                          (match.selectable
                            ? `${match.symbol} · ${match.name}`
                            : `${match.supportLabel}，暂不能直接打开`)
                        }
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => activate(match)}
                        onMouseEnter={() => onHoverIdx(idx)}
                        className={clsx(
                          "pressable flex w-full items-start justify-between gap-2 rounded-control px-2.5 py-2 text-left text-label",
                          idx === activeSearchIdx
                            ? match.selectable
                              ? "bg-accentSoft/85 text-ink"
                              : "bg-cautionSoft/85 text-ink"
                            : "text-inkSoft hover:bg-panelAlt",
                        )}
                      >
                        <span className="min-w-0 flex-1">
                          <span className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
                            <strong className="num shrink-0 font-semibold text-ink">
                              {match.symbol}
                            </strong>
                            <span className="min-w-0 truncate text-micro text-inkSoft">
                              {match.name}
                            </span>
                          </span>
                          <span className="mt-0.5 flex flex-wrap items-center gap-1 text-nano text-muted">
                            <span>{match.marketLabel}</span>
                            <span aria-hidden>·</span>
                            <span>{match.instrumentLabel}</span>
                            {match.currency ? (
                              <>
                                <span aria-hidden>·</span>
                                <span className="num">{match.currency}</span>
                              </>
                            ) : null}
                            {match.canonicalSymbol !== match.symbol ? (
                              <>
                                <span aria-hidden>·</span>
                                <span className="num">规范代码 {match.canonicalSymbol}</span>
                              </>
                            ) : null}
                          </span>
                          {!match.selectable ? (
                            <span className="mt-0.5 block text-nano text-caution">
                              {match.supportLabel}
                              {match.reasonZh ? `：${match.reasonZh}` : ""}
                            </span>
                          ) : null}
                        </span>
                        <span
                          className={clsx(
                            "mt-0.5 shrink-0 rounded-pill border px-1.5 py-0.5 text-nano font-medium",
                            supportClass(match.selectable),
                          )}
                        >
                          {match.supportLabel}
                        </span>
                      </button>
                    ))
                  : null}
              </div>

              {!searching && !remoteSearchError && partialEmpty ? (
                <div
                  role="status"
                  className="rounded-control border border-caution/35 bg-cautionSoft/70 px-3 py-2.5 text-micro text-inkSoft"
                >
                  <div className="font-semibold text-caution">本次只返回了部分搜索结果</div>
                  <p className="mt-1">
                    后端明确标记结果不完整，且没有返回可展示条目；这不是“没有匹配结果”的证明。
                  </p>
                </div>
              ) : null}

              {!searching &&
              !remoteSearchError &&
              !partialEmpty &&
              matchedSymbols.length === 0 ? (
                <div className="rounded-control border border-line bg-panelAlt/80 px-3 py-2.5 text-micro text-inkSoft">
                  <div className="font-semibold text-ink">后端未找到“{trimmed}”</div>
                  <p className="mt-1 text-muted">
                    {queryValid
                      ? "该代码格式可识别，但标的目录没有返回支持状态。可尝试按代码直达，但支持状态仍未核验。"
                      : "可输入公司名称，或美股、港股、A 股、加密代码后重试。"}
                  </p>
                </div>
              ) : null}

              {queryValid && !searching && !exactUnsupported ? (
                <div className="border-t border-line pt-1.5">
                  <div className="px-2 py-0.5 text-nano font-medium text-muted">
                    按代码直达 · <span className="num font-semibold text-ink">{normalizedQuery}</span>
                    {!exactSupported ? (
                      <span className="ml-1 text-caution">（支持状态未核验）</span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => onNavigate(normalizedQuery, "stock")}
                    className="pressable flex min-h-9 w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>个股详情与综合评分</span>
                    <ChevronRight className="h-3.5 w-3.5 text-muted" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => onNavigate(normalizedQuery, "trend")}
                    className="pressable flex min-h-9 w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>K 线趋势与历史复盘</span>
                    <TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => onNavigate(normalizedQuery, "predictions")}
                    className="pressable flex min-h-9 w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
                  >
                    <span>投研分析 · 量化体检与胜率</span>
                    <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
                  </button>
                  <button
                    type="button"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => onNavigate(normalizedQuery, "research")}
                    className="pressable flex min-h-9 w-full items-center justify-between rounded-control px-2.5 py-1.5 text-left text-label text-ink hover:bg-accentSoft/70"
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
                  <div className="flex items-center justify-between px-2 py-0.5 text-nano font-medium text-muted">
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
                        className="inline-flex items-center rounded-pill border border-accent/35 bg-accentSoft/45 py-0.5 pl-2.5 pr-1 text-micro font-medium text-ink"
                      >
                        <button
                          type="button"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => onNavigate(sym, "contextual")}
                          className="num hover:text-accentStrong"
                        >
                          {sym}
                        </button>
                        <button
                          type="button"
                          aria-label={`从我的常用移除 ${sym}`}
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => onTogglePin(sym)}
                          className="ml-1 rounded-full p-1 text-muted hover:text-ink"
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
                  <div className="flex items-center justify-between px-2 py-0.5 text-nano font-medium text-muted">
                    <span>最近查看</span>
                    <span>直达{recentModuleLabel}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                    {recent.map((sym) => (
                      <button
                        key={sym}
                        type="button"
                        onMouseDown={(e) => e.preventDefault()}
                        onClick={() => onNavigate(sym, "contextual")}
                        className="num pressable rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-micro font-medium text-ink hover:border-accent hover:text-accentStrong"
                      >
                        {sym}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
              <div>
                <div className="flex items-center justify-between px-2 py-0.5 text-nano font-medium text-muted">
                  <span>常用跨市场快捷项</span>
                  <span>不是后端搜索结果</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1.5 px-1">
                  {POPULAR_SYMBOLS.slice(0, 6).map((item) => {
                    const pinned = pinnedSymbols.includes(item.symbol);
                    return (
                      <span
                        key={item.symbol}
                        className="inline-flex items-center rounded-pill border border-line bg-panelAlt/85 py-0.5 pl-2.5 pr-1 text-micro text-inkSoft hover:border-accent hover:bg-panelSolid"
                      >
                        <button
                          type="button"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => onNavigate(item.symbol, "contextual")}
                          className="hover:text-accentStrong"
                        >
                          <span className="num font-semibold text-ink">{item.symbol}</span>{" "}
                          <span className="text-nano text-muted">{item.name.split(" ")[0]}</span>
                        </button>
                        <button
                          type="button"
                          aria-label={pinned ? `取消收藏 ${item.symbol}` : `加入我的常用 ${item.symbol}`}
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={() => onTogglePin(item.symbol)}
                          className="ml-1 rounded-full p-1 text-muted hover:text-caution"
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
          </>
        ) : null}
      </div>
    </div>
  );
}
