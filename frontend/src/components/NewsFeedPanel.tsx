"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import clsx from "clsx";
import {
  BookOpenText,
  ExternalLink,
  Lock,
  Newspaper,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  analyzeMarketEvent,
  fetchMarketNews,
  type MarketNewsResponse,
  type NewsItem,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import {
  EventAnalysisDrawer,
  type EventAnalysisState,
} from "@/components/EventAnalysisDrawer";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Pill,
  QualityBadge,
  SegmentedTabs,
  formatDateTime,
} from "@/components/ui";
import { MotionPanel, useToast } from "@/components/motion";

type ScopeKey = "all" | "watchlist" | "us" | "hk" | "cn" | "macro";

const SCOPES: { id: ScopeKey; label: string }[] = [
  { id: "all", label: "全部动态" },
  { id: "watchlist", label: "与我相关" },
  { id: "us", label: "美股" },
  { id: "hk", label: "港股" },
  { id: "cn", label: "A 股" },
  { id: "macro", label: "宏观" },
];

const MARKET_LABEL: Record<string, string> = {
  us_equity: "美股",
  hk_equity: "港股",
  a_share: "A 股",
  macro: "宏观",
};

function relativeTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diffMin = Math.floor((Date.now() - d.getTime()) / 60000);
  if (diffMin < 1) return "刚刚";
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr} 小时前`;
  return formatDateTime(iso);
}

export function NewsFeedPanel({
  symbol,
  title = "实时动态与研报快讯",
  limit = 20,
  refreshSignal = 0,
  compact = false,
}: {
  symbol?: string;
  title?: string;
  limit?: number;
  refreshSignal?: number;
  compact?: boolean;
}) {
  const { canAccessPrivate, isVisitor } = useViewer();
  const { toast } = useToast();
  const router = useRouter();
  const pathname = usePathname();
  const [scope, setScope] = useState<ScopeKey>("all");
  const [filterText, setFilterText] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);
  const [feed, setFeed] = useState<MarketNewsResponse | null>(null);
  const [analysis, setAnalysis] = useState<EventAnalysisState>({ state: "idle" });
  const abortRef = useRef<AbortController | null>(null);

  const loadNews = useCallback(
    async (force = false) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      if (force) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await fetchMarketNews({
          scope: symbol ? "all" : scope,
          symbol,
          limit,
          refresh: force,
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setFeed(res);
      } catch (e) {
        const err = e as ApiError;
        if (err?.code === "ABORTED" || controller.signal.aborted) return;
        setError({ message: err.message || "加载市场动态失败", code: err.code });
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [scope, symbol, limit],
  );

  useEffect(() => {
    void loadNews(false);
    return () => {
      abortRef.current?.abort();
    };
  }, [loadNews]);

  useEffect(() => {
    if (refreshSignal > 0) {
      void loadNews(true);
    }
  }, [refreshSignal, loadNews]);

  const promptVisitorLogin = useCallback(() => {
    const nextUrl = `/login?next=${encodeURIComponent(pathname || "/")}`;
    toast({
      tone: "info",
      title: "影响分析需管理员登录",
      description: "事件敞口与 AI 研判涉及私有自选/持仓与模型额度，请登录后使用。",
      durationMs: 2800,
    });
    router.push(nextUrl);
  }, [pathname, router, toast]);

  const runAnalyze = useCallback(
    async (item: NewsItem, force = false) => {
      if (!canAccessPrivate) {
        promptVisitorLogin();
        return;
      }
      setAnalysis({ state: "loading", item });
      try {
        const data = await analyzeMarketEvent({
          news_id: item.news_id,
          title: item.title,
          summary: item.summary,
          source: item.source,
          url: item.url,
          published_at: item.published_at,
          market: item.market,
          category: item.category,
          symbols: item.affected_symbols,
          refresh: force,
        });
        setAnalysis({ state: "ready", item, data });
      } catch (e) {
        const err = e as ApiError;
        setAnalysis({
          state: "error",
          item,
          error: err.message || "影响分析生成失败",
          code: err.code,
        });
      }
    },
    [canAccessPrivate, promptVisitorLogin],
  );

  const visibleItems = useMemo(() => {
    const items = feed?.items || [];
    const q = filterText.trim().toLowerCase();
    const filtered = !q
      ? items
      : items.filter(
          (it) =>
            it.title.toLowerCase().includes(q) ||
            it.summary.toLowerCase().includes(q) ||
            it.source.toLowerCase().includes(q) ||
            it.category.toLowerCase().includes(q) ||
            it.affected_symbols.some((s) => s.toLowerCase().includes(q)),
        );
    return compact ? filtered.slice(0, 5) : filtered;
  }, [feed, filterText, compact]);

  const scopeOptions = useMemo(() => {
    const base = compact
      ? [
          { id: "all" as ScopeKey, label: "全部" },
          { id: "watchlist" as ScopeKey, label: isVisitor ? "核心池" : "相关" },
          { id: "us" as ScopeKey, label: "美股" },
          { id: "hk" as ScopeKey, label: "港股" },
          { id: "cn" as ScopeKey, label: "A股" },
        ]
      : SCOPES.map((s) =>
          s.id === "watchlist" && isVisitor ? { ...s, label: "核心池相关" } : s,
        );
    return base;
  }, [compact, isVisitor]);

  return (
    <>
      <Card className={clsx(compact && "flex flex-col overflow-hidden")}>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2">
              {!compact ? <Newspaper className="h-4 w-4 text-accent" aria-hidden /> : null}
              <span>{title}</span>
              {!compact && feed ? (
                <QualityBadge quality={feed.quality_status} asOf={feed.as_of} />
              ) : null}
              {feed?.sentiment_summary && feed.items.length > 0 ? (
                <Pill
                  tone={
                    feed.sentiment_summary.alignment === "BULLISH"
                      ? "positive"
                      : feed.sentiment_summary.alignment === "BEARISH"
                        ? "negative"
                        : "neutral"
                  }
                >
                  {feed.sentiment_summary.alignment_label_zh}
                  {!compact
                    ? ` · 多${feed.sentiment_summary.bullish_count}/空${feed.sentiment_summary.bearish_count}`
                    : ""}
                </Pill>
              ) : null}
            </span>
          }
          description={
            compact
              ? undefined
              : "聚合跨市场财经快讯与实体级关联识别，区分「直接关联」与「行业/产业链关联」，杜绝同名缩写误判。"
          }
          aside={
            compact && !symbol ? (
              <SegmentedTabs
                ariaLabel="资讯分类"
                size="xs"
                value={scope}
                onChange={setScope}
                items={scopeOptions.map((t) => ({ id: t.id, label: t.label }))}
              />
            ) : (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void loadNews(true)}
                loading={refreshing}
                icon={<RefreshCw className="h-3.5 w-3.5" />}
              >
                拉取最新
              </Button>
            )
          }
        />

        {/* Scope tabs + keyword filter (full mode only) */}
        {!compact ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-y border-line bg-panelAlt/80 px-4 py-2">
            {!symbol ? (
              <SegmentedTabs
                ariaLabel="资讯分类"
                size="sm"
                value={scope}
                onChange={setScope}
                items={scopeOptions.map((t) => ({ id: t.id, label: t.label }))}
              />
            ) : (
              <span className="text-micro text-muted">
                已按标的 <strong className="num text-ink">{symbol}</strong> 实体过滤相关快讯
              </span>
            )}

            <div className="relative w-full sm:w-52">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="筛选关键词 / 代码…"
                className="w-full rounded-pill border border-lineStrong bg-panelSolid py-1 pl-8 pr-7 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
              />
              {filterText ? (
                <button
                  type="button"
                  aria-label="清空筛选关键词"
                  onClick={() => setFilterText("")}
                  className="pressable absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:bg-panelAlt hover:text-ink"
                >
                  <X className="h-3 w-3" aria-hidden />
                </button>
              ) : null}
            </div>
          </div>
        ) : null}

        {/* Feed body */}
        {loading && !feed ? (
          <LoadingBlock label="正在聚合美/港/A 股与关联动态…" rows={compact ? 3 : 4} />
        ) : error && !feed ? (
          <ErrorBlock
            title="市场动态暂不可用"
            message={`${error.message}${error.code ? `（${error.code}）` : ""}`}
            retrying={refreshing}
            onRetry={() => void loadNews(true)}
          />
        ) : visibleItems.length === 0 ? (
          <EmptyBlock
            title={
              feed?.quality_status === "UNAVAILABLE"
                ? "当前上游资讯源暂不可达"
                : filterText.trim()
                  ? `未找到包含「${filterText.trim()}」的快讯`
                  : symbol
                    ? `近期暂无与 ${symbol} 直接或产业链高相关的快讯`
                    : "当前分类下暂无动态"
            }
            description={
              feed?.source_errors?.length
                ? `未伪造占位快讯。上游状态：${feed.source_errors.slice(0, 2).join("；")}`
                : filterText.trim()
                  ? "可以清空筛选关键词或切换「全部」查看最新快讯。"
                  : symbol
                    ? "系统已过滤低相关噪音与跨实体缩写碰撞，绝不凑数展示无关资讯。"
                    : "可以切换「全部」或点击重试。"
            }
            action={
              filterText.trim() ? (
                <Button size="sm" variant="secondary" onClick={() => setFilterText("")}>
                  清空筛选关键词
                </Button>
              ) : (
                <Button size="sm" variant="secondary" onClick={() => void loadNews(true)} loading={refreshing}>
                  重试拉取
                </Button>
              )
            }
          />
        ) : compact ? (
          <MotionPanel panelKey={scope} className="flex flex-1 flex-col">
            <ul className="flex-1 divide-y divide-line/70 px-4">
              {visibleItems.map((item) => (
                <li
                  key={item.news_id}
                  className="group flex items-start justify-between gap-2.5 py-2.5 transition-colors duration-fast"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-start gap-2">
                      <BookOpenText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" aria-hidden />
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="line-clamp-1 text-label font-medium text-ink hover:text-accentStrong"
                          title={item.title}
                        >
                          {item.title}
                        </a>
                      ) : (
                        <span className="line-clamp-1 text-label font-medium text-ink" title={item.title}>
                          {item.title}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 pl-5 text-[10.5px] text-muted">
                      <span>{MARKET_LABEL[item.market] || item.market}</span>
                      <span>·</span>
                      <span className="truncate">{item.source}</span>
                      {item.sentiment && item.sentiment !== "NEUTRAL" ? (
                        <Pill tone={item.sentiment === "BULLISH" ? "positive" : "negative"}>
                          {item.sentiment_label_zh || (item.sentiment === "BULLISH" ? "偏多" : "偏空")}
                        </Pill>
                      ) : null}
                      {item.relation_label_zh ? (
                        <span
                          className={clsx(
                            "rounded-pill px-1.5 py-0.5 text-[10px] font-medium",
                            item.relation_type === "DIRECT"
                              ? "bg-accentSoft/80 text-accentStrong"
                              : "bg-panelAlt text-inkSoft",
                          )}
                          title={item.match_reason_zh || item.relation_label_zh}
                        >
                          {item.relation_label_zh}
                        </span>
                      ) : typeof item.relevance_score === "number" && item.relevance_score >= 7 ? (
                        <span className="num rounded-pill bg-accentSoft/70 px-1.5 py-0.5 text-[10px] font-semibold text-accentStrong">
                          相关 {item.relevance_score}/10
                        </span>
                      ) : null}
                      {item.in_portfolio ? <Pill tone="accent">持仓</Pill> : null}
                      {item.affected_symbols.slice(0, 2).map((sym) => (
                        <Link
                          key={sym}
                          href={`/research?symbol=${encodeURIComponent(sym)}`}
                          className="num font-semibold text-accentStrong hover:underline"
                        >
                          {sym}
                        </Link>
                      ))}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <span className="num text-[10.5px] text-muted" title={formatDateTime(item.published_at)}>
                      {relativeTime(item.published_at)}
                    </span>
                    <button
                      type="button"
                      onClick={() => void runAnalyze(item, false)}
                      title={
                        canAccessPrivate
                          ? "基于实时行情与持仓敞口生成事件影响分析"
                          : "影响分析需管理员登录后使用"
                      }
                      className={clsx(
                        "pressable inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-[10.5px] font-medium",
                        canAccessPrivate
                          ? "bg-accentSoft/80 text-accentStrong hover:bg-accent hover:text-white"
                          : "border border-line bg-panelAlt text-muted hover:border-accent/40 hover:text-ink",
                      )}
                    >
                      {canAccessPrivate ? (
                        <Sparkles className="h-2.5 w-2.5" aria-hidden />
                      ) : (
                        <Lock className="h-2.5 w-2.5" aria-hidden />
                      )}
                      {canAccessPrivate ? "分析" : "登录分析"}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </MotionPanel>
        ) : (
          <MotionPanel panelKey={scope}>
            <ul className="divide-y divide-line">
              {visibleItems.map((item) => (
                <li
                  key={item.news_id}
                  className="group px-4 py-3 transition-colors duration-fast hover:bg-accent/[0.04]"
                >
                  <div className="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
                        <Badge tone={item.category === "风险监管" ? "negative" : item.category === "财报业绩" ? "accent" : "neutral"}>
                          {item.category}
                        </Badge>
                        {item.sentiment ? (
                          <Pill
                            tone={
                              item.sentiment === "BULLISH"
                                ? "positive"
                                : item.sentiment === "BEARISH"
                                  ? "negative"
                                  : "neutral"
                            }
                          >
                            {item.sentiment_label_zh || item.sentiment}
                          </Pill>
                        ) : null}
                        {item.relation_label_zh ? (
                          <span
                            className={clsx(
                              "rounded-pill px-1.5 py-0.5 text-[10px] font-semibold",
                              item.relation_type === "DIRECT"
                                ? "bg-accentSoft text-accentStrong"
                                : "bg-panelAlt text-inkSoft",
                            )}
                            title={item.match_reason_zh || undefined}
                          >
                            {item.relation_label_zh}
                            {typeof item.relevance_score === "number" ? ` · ${item.relevance_score}/10` : ""}
                          </span>
                        ) : typeof item.relevance_score === "number" ? (
                          <span
                            className={clsx(
                              "num rounded-pill px-1.5 py-0.5 text-[10px] font-semibold",
                              item.relevance_score >= 8
                                ? "bg-accentSoft text-accentStrong"
                                : "bg-panelAlt text-inkSoft",
                            )}
                          >
                            相关度 {item.relevance_score}/10
                          </span>
                        ) : null}
                        <span>{MARKET_LABEL[item.market] || item.market}</span>
                        <span>·</span>
                        <span className="truncate font-medium text-inkSoft">{item.source}</span>
                        <span>·</span>
                        <span className="num" title={formatDateTime(item.published_at)}>
                          {relativeTime(item.published_at)}
                        </span>
                        {item.in_portfolio ? <Pill tone="accent">持仓相关</Pill> : null}
                        {!item.in_portfolio && item.in_watchlist ? (
                          <Pill tone="positive">自选相关</Pill>
                        ) : null}
                      </div>

                      <div className="mt-1">
                        {item.url ? (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-baseline gap-1 text-body font-medium leading-snug text-ink hover:text-accent"
                          >
                            <span>{item.title}</span>
                            <ExternalLink
                              className="h-3 w-3 shrink-0 translate-y-[1px] text-mutedSoft group-hover:text-accent"
                              aria-hidden
                            />
                          </a>
                        ) : (
                          <span className="text-body font-medium leading-snug text-ink">
                            {item.title}
                          </span>
                        )}
                      </div>

                      {item.summary ? (
                        <p className="mt-0.5 line-clamp-2 text-micro text-muted">{item.summary}</p>
                      ) : null}

                      {item.affected_symbols.length > 0 ? (
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          {item.affected_symbols.slice(0, 5).map((sym) => (
                            <span
                              key={sym}
                              className="inline-flex items-center overflow-hidden rounded-pill border border-line bg-panelSolid text-nano"
                            >
                              <Link
                                href={`/stock/${encodeURIComponent(sym)}`}
                                className="num px-2 py-0.5 font-semibold text-inkSoft hover:bg-accentSoft hover:text-accent"
                                title={`查看 ${sym} K 线与评分`}
                              >
                                {sym}
                              </Link>
                              <Link
                                href={`/research?symbol=${encodeURIComponent(sym)}`}
                                className="border-l border-line px-1.5 py-0.5 text-muted hover:bg-accentSoft hover:text-accent"
                                title={`查看 ${sym} AI 研报`}
                              >
                                <BookOpenText className="h-2.5 w-2.5" aria-hidden />
                              </Link>
                            </span>
                          ))}
                        </div>
                      ) : null}
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5 pt-1 sm:pt-0">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => void runAnalyze(item, false)}
                        className={clsx(
                          "whitespace-nowrap",
                          canAccessPrivate
                            ? "border-accent/35 text-accent hover:bg-accentSoft/60"
                            : "border-line text-muted hover:text-ink",
                        )}
                      >
                        {canAccessPrivate ? (
                          <Sparkles className="h-3.5 w-3.5" aria-hidden />
                        ) : (
                          <Lock className="h-3.5 w-3.5" aria-hidden />
                        )}
                        {canAccessPrivate ? "影响分析" : "登录后分析"}
                      </Button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </MotionPanel>
        )}

        {/* Footer provenance bar */}
        {feed ? (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-1.5 text-nano text-muted">
            <span>
              已接入源：{feed.sources_used.length ? feed.sources_used.join(" · ") : "无可用源"}
              {feed.source_errors.length > 0
                ? ` · 部分上游异常（${feed.source_errors.length} 项）`
                : ""}
            </span>
            <span className="num">展示 {visibleItems.length} 条 · 实体关联去噪</span>
          </div>
        ) : null}
      </Card>

      <EventAnalysisDrawer
        analysis={analysis}
        onClose={() => setAnalysis({ state: "idle" })}
        onRefresh={(it, force) => void runAnalyze(it, force)}
      />
    </>
  );
}

