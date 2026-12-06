"use client";

import Link from "next/link";
import clsx from "clsx";
import { Bell } from "lucide-react";
import type { EarningsRadarItem, MarketNewsResponse, MoverItem, TrendAlertItem } from "@/lib/api";
import type { InsightRow } from "./useHomeData";

export type NewsTabId = "news" | "read" | "ai";

const TABS: { id: NewsTabId; label: string }[] = [
  { id: "news", label: "今日要闻" },
  { id: "read", label: "市场解读" },
  { id: "ai", label: "AI 观点" },
];

export interface AlertRow {
  key: string;
  tag: "信号" | "异动" | "事件";
  tagClass: string;
  symbol: string | null;
  text: string;
  time: string | null;
  href: string;
}

export interface InsightTabState {
  loading: boolean;
  error: string | null;
  empty: string;
}

/** Maps real alert types to the three design categories — no invented alerts. */
export function buildAlertRows(
  alerts: TrendAlertItem[] | undefined,
  movers: MoverItem[] | undefined,
  earnings: EarningsRadarItem[] | undefined,
  fallbackTime: string | null,
): AlertRow[] {
  const rows: AlertRow[] = [];
  for (const a of (alerts || []).slice(0, 2)) {
    rows.push({
      key: `alert-${a.id}`,
      tag: "信号",
      tagClass: "bg-negativeSoft text-negative",
      symbol: a.symbol,
      text: a.title,
      time: a.created_at ? hhmm(a.created_at) : fallbackTime,
      href: `/signals?tab=alerts&symbol=${encodeURIComponent(a.symbol)}`,
    });
  }
  for (const m of (movers || []).slice(0, 1)) {
    rows.push({
      key: `mover-${m.symbol}`,
      tag: "异动",
      tagClass: "bg-accentSoft text-accentStrong",
      symbol: m.symbol,
      text: `${m.reason}（${m.change_percent > 0 ? "+" : ""}${m.change_percent.toFixed(2)}%）`,
      time: fallbackTime,
      href: `/stock/${encodeURIComponent(m.symbol)}`,
    });
  }
  for (const e of (earnings || []).slice(0, 1)) {
    rows.push({
      key: `earn-${e.symbol}`,
      tag: "事件",
      tagClass: "bg-cautionSoft text-caution",
      symbol: e.symbol,
      text:
        e.next_earnings_days === 0
          ? `今日发布财报，关注盘前盘后波动`
          : `${e.next_earnings_days} 天后发布财报（${e.urgency === "HIGH" ? "临近" : "关注"}）`,
      time: fallbackTime,
      href: `/predictions?view=report&symbol=${encodeURIComponent(e.symbol)}`,
    });
  }
  return rows;
}

function hhmm(iso: string): string | null {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function rowTone(tone: InsightRow["tone"]): string {
  return tone === "negative"
    ? "text-negative"
    : tone === "positive"
      ? "text-positive"
      : tone === "caution"
        ? "text-caution"
        : "text-ink";
}

export function NewsAlertsCard({
  tab,
  onTabChange,
  news,
  newsLoading,
  newsError,
  marketLabel,
  marketRows,
  aiRows,
  marketReadState,
  aiViewState,
  alerts,
  alertsLoading,
  alertRows,
  alertsHref = "/signals?tab=alerts",
}: {
  tab: NewsTabId;
  onTabChange: (next: NewsTabId) => void;
  news: MarketNewsResponse | undefined;
  newsLoading: boolean;
  newsError: string | null;
  marketLabel: string;
  marketRows: InsightRow[];
  aiRows: InsightRow[];
  marketReadState: InsightTabState;
  aiViewState: InsightTabState;
  alerts: TrendAlertItem[] | undefined;
  alertsLoading: boolean;
  alertRows: AlertRow[];
  alertsHref?: string;
}) {
  const list = tab === "news" ? news?.items?.slice(0, 3) || [] : tab === "read" ? marketRows.slice(0, 3) : aiRows.slice(0, 3);
  const insightState = tab === "read" ? marketReadState : aiViewState;
  const insightLabel = tab === "read" ? "市场解读" : "AI 观点";
  const panelId = "home-news-insight-panel";

  return (
    <section
      data-design-region="今日要闻与智能预警"
      aria-label="今日要闻与智能预警"
      className="glass-card flex h-full min-w-0 flex-col p-4"
    >
      <div
        role="tablist"
        aria-label="要闻分类"
        className="flex items-center gap-5 border-b border-line pb-2"
      >
        {TABS.map((t) => {
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              id={`home-news-tab-${t.id}`}
              aria-controls={panelId}
              aria-selected={active}
              tabIndex={active ? 0 : -1}
              onClick={() => onTabChange(t.id)}
              onKeyDown={(event) => {
                const index = TABS.findIndex((item) => item.id === t.id);
                let nextIndex = index;
                if (event.key === "ArrowRight" || event.key === "ArrowDown") {
                  nextIndex = (index + 1) % TABS.length;
                } else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
                  nextIndex = (index - 1 + TABS.length) % TABS.length;
                } else if (event.key === "Home") {
                  nextIndex = 0;
                } else if (event.key === "End") {
                  nextIndex = TABS.length - 1;
                } else {
                  return;
                }
                event.preventDefault();
                const nextTab = TABS[nextIndex];
                onTabChange(nextTab.id);
                requestAnimationFrame(() =>
                  document.getElementById(`home-news-tab-${nextTab.id}`)?.focus(),
                );
              }}
              className={clsx(
                "pressable -mb-[9px] border-b-2 pb-2 text-label font-semibold transition-colors",
                active
                  ? "border-accent text-accentStrong"
                  : "border-transparent text-inkSoft hover:text-ink",
              )}
            >
              {t.label}
            </button>
          );
        })}
      </div>

      <div
        id={panelId}
        role="tabpanel"
        aria-labelledby={`home-news-tab-${tab}`}
      >
        <ul className="mt-3 space-y-3.5">
          {tab === "news" ? (
            newsLoading ? (
              <li className="space-y-2">
                {[0, 1, 2].map((i) => (
                  <div key={i} className="glacier-skeleton h-[38px] w-full rounded-subcard" />
                ))}
              </li>
            ) : newsError ? (
              <li className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
                要闻暂不可用：{newsError}
              </li>
            ) : list.length === 0 ? (
              <li className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
                当前{marketLabel}市场暂无可展示且可追溯来源的要闻。
              </li>
            ) : (
              (list as MarketNewsResponse["items"]).map((item) => (
                <li key={item.news_id} className="flex items-start gap-2">
                  <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-mutedSoft" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline gap-2">
                      <span className="num shrink-0 text-nano text-muted">
                        {item.published_at ? hhmm(item.published_at) : "--:--"}
                      </span>
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer noopener"
                          title={`${item.source} · ${item.category}`}
                          className="line-clamp-1 text-micro font-semibold text-ink hover:text-accentStrong"
                        >
                          {item.title}
                        </a>
                      ) : (
                        <span className="line-clamp-1 text-micro font-semibold text-ink">{item.title}</span>
                      )}
                    </div>
                    {item.summary ? (
                      <p className="mt-0.5 line-clamp-1 text-nano text-muted">{item.summary}</p>
                    ) : null}
                  </div>
                </li>
              ))
            )
          ) : insightState.loading ? (
            <li className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="glacier-skeleton h-[38px] w-full rounded-subcard" />
              ))}
            </li>
          ) : insightState.error && list.length === 0 ? (
            <li className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
              {marketLabel}{insightLabel}暂不可用：{insightState.error}
            </li>
          ) : list.length === 0 ? (
            <li className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
              {insightState.empty}
            </li>
          ) : (
            (list as InsightRow[]).map((row) => (
              <li key={row.key} className="flex items-start gap-2">
                <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-mutedSoft" aria-hidden />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline gap-2">
                    <span className="num shrink-0 text-nano text-muted">{row.time || "--:--"}</span>
                    <span className={clsx("line-clamp-1 text-micro font-semibold", rowTone(row.tone))}>
                      {row.title}
                    </span>
                  </div>
                  <p className="mt-0.5 line-clamp-1 text-nano text-muted">{row.desc}</p>
                </div>
              </li>
            ))
          )}
        </ul>
      </div>

      <div className="mt-4 border-t border-line pt-3">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Bell className="h-3.5 w-3.5 text-accent" aria-hidden />
            <h3 className="text-label font-semibold text-ink">智能预警</h3>
          </div>
          <Link href={alertsHref} className="text-nano font-semibold text-accentStrong hover:underline">
            全部预警 ›
          </Link>
        </div>
        <ul className="space-y-2.5">
          {alertsLoading && alertRows.length === 0 ? (
            <li className="glacier-skeleton h-[30px] w-full rounded-subcard" />
          ) : alertRows.length === 0 ? (
            <li className="rounded-subcard border border-line bg-panelAlt px-3 py-2 text-nano text-muted">
              当前没有新的结构信号、显著异动或财报事件。
            </li>
          ) : (
            alertRows.map((row) => (
              <li key={row.key} className="flex items-center gap-2">
                <span
                  className={clsx(
                    "shrink-0 rounded-[6px] px-1.5 py-0.5 text-nano font-semibold",
                    row.tagClass,
                  )}
                >
                  {row.tag}
                </span>
                <Link
                  href={row.href}
                  className="min-w-0 flex-1 truncate text-micro font-medium text-ink hover:text-accentStrong"
                  title={row.text}
                >
                  {row.symbol ? <span className="num mr-1 font-semibold">{row.symbol}</span> : null}
                  {row.text}
                </Link>
                <span className="num shrink-0 text-nano text-muted">{row.time || "--:--"}</span>
              </li>
            ))
          )}
        </ul>
        {alerts && alerts.length > 2 ? (
          <p className="mt-1.5 text-nano text-muted">另有 {alerts.length - 2} 条未读结构信号待查看。</p>
        ) : null}
      </div>
    </section>
  );
}
