"use client";

/**
 * 07 个股详情 · 顶部「标的行情」
 *
 * 结构对齐 approved/reference/07-stock-detail.png：标的代码 + 名称 + 交易所 + 真实交易状态，
 * 右侧最新价 / 涨跌额 / 涨跌幅 / 行情时间 / 数据质量，再右侧「加入自选 / K线趋势 / AI研报」三个真实入口，
 * 下沿是五个页签（概览 / 财务数据 / 技术分析 / 研报与资讯 / 策略记录）。
 *
 * 只用 `data-design-region="标的行情"` 一处标记；页签用共享 `SegmentedTabs` 的 underline 变体。
 */

import Link from "next/link";
import clsx from "clsx";
import {
  ArrowLeft,
  BellPlus,
  BookOpenText,
  Lock,
  RefreshCw,
  Star,
  TrendingUp,
} from "lucide-react";
import { AnimatedNumber, IconSwap, PriceFlash } from "@/components/motion";
import { Button, Pill, SegmentedTabs, fmtMoney, fmtPct } from "@/components/ui";
import { SymbolTabStrip } from "@/components/SymbolTabStrip";
import type { MarketSessionClock } from "@/lib/marketSession";
import type { StockDetail } from "./useStockDetail";
import {
  MARKET_NAME_ZH,
  formatInExchangeTzCompact,
  formatInExchangeTzWithLabel,
  qualityLabel,
  qualityTone,
  sessionStatus,
  type StockMarketCode,
} from "./stockHelpers";

export type StockTab = "chart" | "quant" | "finance" | "research" | "signals";

export const STOCK_TABS: { id: StockTab; label: string }[] = [
  { id: "chart", label: "走势" },
  { id: "quant", label: "量化分析" },
  { id: "finance", label: "财务" },
  { id: "research", label: "研报" },
  { id: "signals", label: "历史信号" },
];

const US_EXCHANGE_LABEL: Record<string, string> = {
  NMS: "NASDAQ",
  NGM: "NASDAQ",
  NCM: "NASDAQ",
  NYQ: "NYSE",
  NYS: "NYSE",
  PCX: "NYSE Arca",
  ASE: "AMEX",
  PNK: "OTC",
};

function exchangeLabelFor(quote: { exchange?: string | null } | null, code: StockMarketCode): string {
  if (quote?.exchange && US_EXCHANGE_LABEL[quote.exchange.toUpperCase()]) {
    return US_EXCHANGE_LABEL[quote.exchange.toUpperCase()];
  }
  if (quote?.exchange && code !== "US" && code !== "CRYPTO") return quote.exchange.toUpperCase();
  return MARKET_NAME_ZH[code];
}

export function StockHeader({
  detail,
  tab,
  onTabChange,
  sessionClock,
  watchlist,
  onToggleWatch,
  onOpenAlert,
  onRefresh,
  onBack,
}: {
  detail: StockDetail;
  tab: StockTab;
  onTabChange: (next: StockTab) => void;
  sessionClock?: MarketSessionClock | null;
  watchlist: { canManage: boolean; inWatchlist: boolean; pending: boolean };
  onToggleWatch: () => void;
  onOpenAlert: () => void;
  onRefresh: () => void;
  onBack: () => void;
}) {
  const { symbol, marketCode, currency, quote } = detail;
  const q = quote.data;
  const priceAvailable = Boolean(q && typeof q.price === "number" && q.price > 0);
  const session = sessionStatus(sessionClock);
  const updatedAtLabel = formatInExchangeTzWithLabel(q?.updated_at, marketCode);
  const compactUpdatedAt = formatInExchangeTzCompact(q?.updated_at, marketCode);
  const exchangeLabel = exchangeLabelFor(q ? { exchange: q.exchange } : null, marketCode);
  const name = q?.name || detail.fundamentals.data?.name || null;

  const change = q?.change ?? null;
  const changePct = q?.change_percent ?? null;
  const tone = change === null || change === 0 ? "text-muted" : change > 0 ? "text-up" : "text-down";

  return (
    <div className="min-w-0 space-y-2">
      {/* 面包屑 + 多标的快速切换（能力保留，不新增行高：放在原图的面包屑行右侧） */}
      <div className="flex min-w-0 items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1 text-micro text-muted">
          <button
            type="button"
            onClick={onBack}
            className="pressable inline-flex items-center gap-1 rounded-control px-1 py-0.5 font-medium transition-colors duration-fast hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            aria-label="返回上一页"
          >
            <ArrowLeft className="qp-icon-nudge-l h-3.5 w-3.5" aria-hidden />
            <span className="hidden sm:inline">返回</span>
          </button>
          <span aria-hidden className="hidden sm:inline">
            /
          </span>
          <Link href="/screener" className="hidden truncate hover:text-ink sm:inline">
            行情与选股
          </Link>
          <span aria-hidden className="hidden sm:inline">
            /
          </span>
          <span className="truncate font-medium text-inkSoft">个股研究 {symbol}</span>
        </div>
        <SymbolTabStrip activeSymbol={symbol} mode="stock" className="hidden max-w-[52%] lg:flex" />
      </div>

      <section data-design-region="标的行情" className="glass-card min-w-0 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 pt-3">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2.5 gap-y-1">
            <h1 className="num text-[25px] font-bold leading-none tracking-tight text-ink">{symbol}</h1>
            {name ? (
              <span className="max-w-[132px] truncate text-lead font-medium text-inkSoft" title={name}>
                {name}
              </span>
            ) : (
              <span className="text-label text-muted">名称不可用</span>
            )}
            <Pill tone="neutral">{exchangeLabel}</Pill>
            <Pill tone={session.tone} title={session.detail}>
              <span
                className={clsx(
                  "h-1.5 w-1.5 rounded-full",
                  session.tone === "positive"
                    ? "bg-positive"
                    : session.tone === "accent"
                      ? "bg-accent"
                      : "bg-muted",
                )}
                aria-hidden
              />
              {session.label}
            </Pill>
            <span className="hidden h-5 w-px bg-line sm:inline" aria-hidden />
            {priceAvailable && q ? (
              <>
                <PriceFlash value={q.price}>
                  <span className="num text-[26px] font-bold leading-none tracking-tight text-ink">
                    <AnimatedNumber
                      value={q.price}
                      format={(value) => fmtMoney(value, 2, currency)}
                      duration={360}
                    />
                  </span>
                </PriceFlash>
                {change !== null ? (
                  <span className={clsx("num text-lead font-semibold", tone)}>
                    {change > 0 ? "+" : ""}
                    {fmtMoney(change, 2, currency)}
                  </span>
                ) : (
                  <span className="text-label text-muted">涨跌额不可用</span>
                )}
                {changePct !== null ? (
                  <span className={clsx("num text-lead font-semibold", tone)}>{fmtPct(changePct)}</span>
                ) : (
                  <span className="text-label text-muted">涨跌幅不可用</span>
                )}
              </>
            ) : quote.loading ? (
              <span className="text-label text-muted">正在获取行情…</span>
            ) : (
              <>
                <Pill tone="negative">行情不可用</Pill>
                <span className="text-label text-muted">行情时间不可用</span>
              </>
            )}
            {quote.loading && !priceAvailable ? null : (
              <span
                className="text-nano text-muted"
                title={updatedAtLabel ? `行情时间 ${updatedAtLabel}` : "后端未返回行情时间"}
              >
                {priceAvailable
                  ? updatedAtLabel
                    ? `更新 ${compactUpdatedAt}`
                    : "行情时间不可用"
                  : "未取到有效报价"}
              </span>
            )}
            {q?.quality_status ? (
              <Pill
                tone={qualityTone(q.quality_status)}
                title={`数据来源 ${q.source || "后端未标注"}；质量 ${q.quality_status}`}
              >
                {qualityLabel(q.quality_status)}
              </Pill>
            ) : null}
          </div>

          <div className="flex w-full flex-wrap items-center gap-1.5 sm:w-auto sm:shrink-0 sm:justify-end">
            <Button
              variant={watchlist.inWatchlist ? "primary" : "secondary"}
              size="sm"
              onClick={onToggleWatch}
              disabled={watchlist.pending}
              ariaLabel={watchlist.inWatchlist ? "移出自选" : "加入自选"}
              title={
                watchlist.inWatchlist
                  ? "已在自选（点击移出）"
                  : watchlist.canManage
                    ? "加入个人自选"
                    : "加入本地浏览器自选"
              }
              icon={
                <IconSwap
                  active={watchlist.inWatchlist}
                  className="h-3.5 w-3.5"
                  onIcon={<Star className="h-3.5 w-3.5 fill-current" />}
                  offIcon={<Star className="h-3.5 w-3.5" />}
                />
              }
            >
              <span>{watchlist.inWatchlist ? "已自选" : "自选"}</span>
            </Button>
            <Button
              variant="secondary"
              size="sm"
              href={`/strategy?symbol=${encodeURIComponent(symbol)}&tab=single`}
              title={`使用 ${symbol} 进入策略回测`}
              ariaLabel="策略回测"
              icon={<TrendingUp className="h-3.5 w-3.5 text-accent" aria-hidden />}
            >
              <span>回测</span>
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={onOpenAlert}
              title={!watchlist.canManage ? "管理员登录后可创建到价提醒" : "创建到价提醒"}
              ariaLabel="创建提醒"
              icon={
                !watchlist.canManage ? (
                  <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                ) : (
                  <BellPlus className="h-3.5 w-3.5 text-accent" aria-hidden />
                )
              }
            >
              <span>提醒</span>
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={onRefresh}
              loading={detail.anyRefreshing}
              title="刷新行情与评分"
              ariaLabel="刷新行情与评分"
              className="!px-2.5"
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              <span className="sr-only">刷新</span>
            </Button>
          </div>
        </div>

        <div className="mt-3 px-2">
          <SegmentedTabs
            ariaLabel="个股研究页签"
            size="md"
            variant="underline"
            value={tab}
            onChange={onTabChange}
            items={STOCK_TABS.map((item) => ({ id: item.id, label: item.label }))}
            panelIdPrefix="stock-tab"
          />
        </div>
      </section>
    </div>
  );
}
