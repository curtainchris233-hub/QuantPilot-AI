"use client";

/**
 * 07 个股详情 · 「公司最新动态」（概览右下角不占位，放在左栏底部，与原图一致）
 *
 * 数据来自 `/api/intelligence/news?symbol=`（与「研报与资讯」页签、05 信号中心的新闻同一接口）。
 * 概览只展示最新 3 条；「更多资讯」切到本页「研报与资讯」页签，而不是跳到别的站点。
 */

import { ArrowUpRight, Newspaper } from "lucide-react";
import type { MarketNewsResponse } from "@/lib/api";
import { Pill } from "@/components/ui";
import { shortDateTime } from "./stockHelpers";

export function StockNewsCard({
  symbol,
  news,
  loading,
  error,
  onMore,
}: {
  symbol: string;
  news: MarketNewsResponse | null;
  loading: boolean;
  error: string | null;
  onMore: () => void;
}) {
  const items = (news?.items || []).slice(0, 3);
  const newsQuality: string | null = news?.quality_status ? String(news.quality_status) : null;
  return (
    <section className="glass-card min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 pt-3">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <h2 className="text-lead font-semibold tracking-tight text-ink">公司最新动态</h2>
          {newsQuality ? (
            <Pill tone="neutral" title={`新闻数据质量 ${newsQuality}`}>
              {newsQuality === "OK"
                ? "数据完整"
                : newsQuality === "DEGRADED"
                  ? "部分来源缺失"
                  : newsQuality === "DELAYED"
                    ? "延迟"
                    : "质量未标注"}
            </Pill>
          ) : null}
          {news?.sentiment_summary?.alignment_label_zh ? (
            <Pill tone="neutral" title="按新闻情绪规则汇总，不是人工观点">
              情绪 {news.sentiment_summary.alignment_label_zh}
            </Pill>
          ) : null}
        </div>
        <button
          type="button"
          onClick={onMore}
          className="pressable inline-flex items-center gap-0.5 rounded-control px-1 py-0.5 text-micro font-medium text-accentStrong hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          更多资讯
          <ArrowUpRight className="h-3 w-3" aria-hidden />
        </button>
      </div>

      {loading ? (
        <p className="px-3.5 py-4 text-center text-micro text-muted">正在读取与 {symbol} 相关的资讯…</p>
      ) : error ? (
        <p className="px-3.5 py-4 text-center text-micro text-muted">资讯不可用：{error}</p>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center gap-1 px-3.5 py-4 text-center">
          <Newspaper className="h-4 w-4 text-muted" aria-hidden />
          <p className="text-micro text-muted">暂未取到与 {symbol} 直接相关的公开资讯</p>
          <p className="text-nano text-muted">不是「没有新闻」，而是当前已接入且获准展示的来源没有匹配到该标的。</p>
        </div>
      ) : (
        <ul className="mt-1.5 space-y-1 px-3.5 pb-3">
          {items.map((item) => (
            <li key={item.news_id} className="flex min-w-0 items-baseline gap-2 text-micro">
              <span className="num w-[74px] shrink-0 text-nano text-muted">{shortDateTime(item.published_at)}</span>
              <span className="mt-[-2px] h-1.5 w-1.5 shrink-0 rounded-full bg-muted/40" aria-hidden />
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="min-w-0 flex-1 truncate py-[3px] text-inkSoft underline-offset-2 hover:text-accentStrong hover:underline"
                  title={`${item.title}${item.source ? ` · ${item.source}` : ""}`}
                >
                  {item.title}
                </a>
              ) : (
                <span className="min-w-0 flex-1 truncate text-inkSoft" title={item.title}>
                  {item.title}
                </span>
              )}
              {item.relation_label_zh ? (
                <span className="shrink-0 text-nano text-muted">{item.relation_label_zh}</span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
