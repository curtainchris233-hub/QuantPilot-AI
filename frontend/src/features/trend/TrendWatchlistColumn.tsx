"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { BellRing, Lock, Plus, Search, X } from "lucide-react";
import { isValidNavigableSymbol } from "@/lib/format";
import { Pill, Sparkline } from "@/components/ui";
import type { TrendWorkbenchState, WatchRow } from "./useTrendWorkbenchState";
import { fmtSigned } from "./trendHelpers";

/** 自选股（设计稿左栏）：代码/名称 · 走势 · 最新价 · 涨跌幅，点击即切换标的。 */
export function TrendWatchlistColumn({ tw }: { tw: TrendWorkbenchState }) {
  const {
    canAccessPrivate,
    symbol,
    matchedAnalysis,
    watchRows,
    radar,
    radarLoading,
    unreadCount,
    watchPending,
    nextLoginUrl,
    selectSymbol,
    handleToggleWatch,
    setAlertsDrawerOpen,
  } = tw;

  const activeSymbol = (matchedAnalysis?.canonical_symbol || symbol).toUpperCase();
  const [filter, setFilter] = useState("");
  const [filterErr, setFilterErr] = useState<string | null>(null);

  const query = filter.trim().toUpperCase();
  const filteredRows = useMemo(
    () =>
      query
        ? watchRows.filter(
            (row) =>
              row.symbol.toUpperCase().includes(query) ||
              (row.name || "").toUpperCase().includes(query),
          )
        : watchRows,
    [query, watchRows],
  );
  const exactMatch = filteredRows.some((row) => row.symbol.toUpperCase() === query);
  const showJumpRow = Boolean(query) && !exactMatch && isValidNavigableSymbol(filter.trim()).valid;

  return (
    <aside
      data-design-region="自选股"
      className="order-2 flex min-h-0 min-w-0 flex-col md:order-none"
    >
      <section className="glass-card flex min-h-0 flex-1 flex-col">
        <div className="flex shrink-0 items-center justify-between gap-1 px-2.5 pb-1.5 pt-2.5">
          <div className="flex min-w-0 items-center gap-1.5">
            <h2 className="shrink-0 text-lead font-semibold tracking-tight text-ink">自选股</h2>
            <span className="num shrink-0 text-label text-muted">({watchRows.length})</span>
            <Pill tone={quoteQualityTone(watchRows[0]?.qualityStatus)} className="shrink-0">
              {canAccessPrivate ? quoteQualityLabel(watchRows[0]?.qualityStatus) : "访客"}
            </Pill>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            <button
              type="button"
              onClick={() => setAlertsDrawerOpen(true)}
              title={canAccessPrivate ? "查看结构新变化时间线" : "登录后可接收结构变化提醒"}
              aria-label={unreadCount > 0 ? `结构新变化，${unreadCount} 条未读` : "结构新变化"}
              className="pressable relative rounded-control p-1 text-muted hover:bg-panelAlt hover:text-ink"
            >
              <BellRing className="h-4 w-4" aria-hidden />
              {unreadCount > 0 ? (
                <span className="num absolute -right-0.5 -top-0.5 min-w-[14px] rounded-full bg-negative px-1 text-[10px] font-semibold leading-[14px] text-onSolid">
                  {unreadCount > 99 ? "99+" : unreadCount}
                </span>
              ) : null}
            </button>
            <button
              type="button"
              onClick={handleToggleWatch}
              title={
                !canAccessPrivate
                  ? "管理员登录后可保存个人自选"
                  : `${activeSymbol} 加入 / 移出自选监测`
              }
              aria-label="加入或移出自选监测"
              className="pressable rounded-control p-1 text-muted hover:bg-panelAlt hover:text-ink"
            >
              {canAccessPrivate ? (
                <Plus className="h-4 w-4" aria-hidden />
              ) : (
                <Lock className="h-3.5 w-3.5" aria-hidden />
              )}
            </button>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            const check = isValidNavigableSymbol(filter.trim());
            if (!check.valid) {
              setFilterErr(
                check.reason || "请输入有效的股票或加密资产代码（如 NVDA / 0700.HK / 600519.SH）",
              );
              return;
            }
            setFilterErr(null);
            selectSymbol(check.normalized);
          }}
          className="shrink-0 px-2.5 pb-2"
          role="search"
        >
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
              aria-hidden
            />
            <input
              id="trend-symbol-filter"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                if (filterErr) setFilterErr(null);
              }}
              placeholder="搜索自选股（代码/名称）"
              autoComplete="off"
              spellCheck={false}
              aria-label="搜索自选股（代码/名称）"
              className="h-8 w-full rounded-control border border-lineStrong bg-panelSolid pl-7 pr-7 text-label text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
            />
            {filter ? (
              <button
                type="button"
                onClick={() => {
                  setFilter("");
                  setFilterErr(null);
                }}
                aria-label="清空输入"
                className="pressable absolute right-1.5 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:text-ink"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            ) : null}
          </div>
          {filterErr ? (
            <p className="mt-1 animate-qp-shake text-nano text-negative" role="alert">
              {filterErr}
            </p>
          ) : null}
        </form>

        <div className="grid shrink-0 grid-cols-[minmax(0,1fr)_40px_auto_auto] items-center gap-x-1 border-y border-line/70 bg-panelAlt/50 px-2.5 py-1 text-nano text-muted">
          <span>代码/名称</span>
          <span aria-hidden />
          <span className="text-right">最新价</span>
          <span className="min-w-[46px] text-right">涨跌幅</span>
        </div>

        <div className="max-h-[524px] min-h-0 flex-1 overflow-y-auto">
          {radarLoading && watchRows.length === 0 ? (
            <div className="space-y-2 p-3">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <div key={i} className="glacier-skeleton h-8 w-full rounded-control" />
              ))}
            </div>
          ) : filteredRows.length === 0 ? (
            <div className="px-3 py-6 text-center text-micro text-muted">
              {query ? `没有匹配「${filter.trim()}」的自选标的` : "自选池为空"}
            </div>
          ) : (
            <ul className="divide-y divide-line/70">
              {filteredRows.map((row) => (
                <WatchRowItem
                  key={row.symbol}
                  row={row}
                  active={row.symbol.toUpperCase() === activeSymbol}
                  verdict={
                    canAccessPrivate
                      ? radar?.items.find((i) => i.symbol === row.symbol)?.verdict_label
                      : undefined
                  }
                  levelsSummary={
                    canAccessPrivate
                      ? radar?.items.find((i) => i.symbol === row.symbol)?.levels_summary
                      : undefined
                  }
                  onSelect={selectSymbol}
                />
              ))}
            </ul>
          )}
          {showJumpRow ? (
            <button
              type="button"
              onClick={() => selectSymbol(filter.trim())}
              className="pressable flex w-full items-center justify-between gap-2 border-t border-line bg-accentSoft/30 px-3 py-2 text-left"
            >
              <span className="text-label text-ink">切换到「{filter.trim()}」</span>
              <span className="text-nano text-accentStrong">加载 K 线走势 →</span>
            </button>
          ) : null}
        </div>

        {canAccessPrivate ? (
          <div className="mt-auto flex shrink-0 items-center justify-between gap-1 border-t border-line bg-panelAlt/40 px-2.5 py-1.5 text-nano text-muted">
            <span className="min-w-0 truncate" title={radar?.scanned_at ? `扫描于 ${radar.scanned_at}` : undefined}>
              {radar ? `自选雷达 ${radar.count} 只` : "自选雷达"}
            </span>
            <button
              type="button"
              onClick={() => setAlertsDrawerOpen(true)}
              className="pressable shrink-0 font-medium text-accent hover:underline"
            >
              结构提醒 →
            </button>
          </div>
        ) : null}

        {!canAccessPrivate ? (
          <div className="shrink-0 border-t border-line bg-panelAlt/60 px-2.5 py-2">
            <Link
              href={nextLoginUrl}
              className="pressable flex items-center justify-center gap-1 rounded-control border border-lineStrong bg-panelSolid px-2 py-1.5 text-nano font-medium text-inkSoft hover:text-ink"
            >
              <Lock className="h-3 w-3" aria-hidden />
              登录保存个人自选（当前展示代表标的）
            </Link>
          </div>
        ) : null}

        {watchPending ? (
          <span className="sr-only" role="status">
            正在更新自选监测
          </span>
        ) : null}
      </section>
    </aside>
  );
}

function quoteQualityLabel(status?: string | null): string {
  if (status === "REALTIME") return "实时";
  if (status === "DELAYED") return "延迟";
  if (status === "STALE") return "缓存";
  if (status === "UNAVAILABLE") return "不可用";
  if (status === "EOD") return "收盘";
  return "行情";
}

function quoteQualityTone(status?: string | null): "positive" | "caution" | "neutral" | "negative" {
  if (status === "REALTIME") return "positive";
  if (status === "DELAYED" || status === "STALE") return "caution";
  if (status === "UNAVAILABLE") return "negative";
  return "neutral";
}

function WatchRowItem({
  row,
  active,
  verdict,
  levelsSummary,
  onSelect,
}: {
  row: WatchRow;
  active: boolean;
  verdict?: string;
  levelsSummary?: string;
  onSelect: (symbol: string) => void;
}) {
  const priceText =
    typeof row.price === "number" && Number.isFinite(row.price)
      ? row.price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : "不可用";
  const chg = row.changePct;
  const chgText =
    typeof chg === "number" && Number.isFinite(chg) ? `${fmtSigned(chg)}%` : "不可用";
  const tooltip = [verdict, levelsSummary].filter(Boolean).join(" · ") || undefined;

  return (
    <li>
      <button
        type="button"
        onClick={() => onSelect(row.symbol)}
        aria-current={active ? "true" : undefined}
        title={tooltip}
        className={clsx(
          "pressable grid w-full grid-cols-[minmax(0,1fr)_40px_auto_auto] items-center gap-x-1 border-l-2 px-2.5 py-1.5 text-left transition-colors duration-fast",
          active
            ? "border-l-accent bg-accentSoft/45"
            : "border-l-transparent hover:bg-panelAlt/70",
        )}
      >
        <span className="min-w-0">
          <span className="num block truncate text-label font-semibold text-ink">{row.symbol}</span>
          <span className="block truncate text-nano text-muted">{row.name}</span>
        </span>
        <Sparkline
          data={row.spark.length >= 2 ? row.spark : []}
          width={40}
          height={20}
          showArea={false}
          label={`${row.symbol} 近 1 个月走势`}
          className="opacity-95"
        />
        <span className="num text-right text-nano font-semibold text-ink">{priceText}</span>
        <span
          className={clsx(
            "num min-w-[44px] text-right text-nano font-semibold",
            typeof chg !== "number" || !Number.isFinite(chg)
              ? "text-muted"
              : chg > 0
                ? "text-up"
                : chg < 0
                  ? "text-down"
                  : "text-inkSoft",
          )}
        >
          {chgText}
        </span>
      </button>
    </li>
  );
}
