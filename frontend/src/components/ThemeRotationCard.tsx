"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertTriangle,
  ArrowUpRight,
  Compass,
  Filter,
  Flame,
  Layers,
  RefreshCw,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  fetchThemeRotation,
  type ThemeRotationResponse,
  type ThemeRotationRow,
} from "@/lib/api";
import { InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtPct,
} from "@/components/ui";

type HorizonKey = "1d" | "5d" | "20d" | "60d";

const HORIZON_OPTIONS: { id: HorizonKey; label: string }[] = [
  { id: "1d", label: "近 1 天" },
  { id: "5d", label: "近 1 周" },
  { id: "20d", label: "近 1 月" },
  { id: "60d", label: "近 1 季" },
];

function BreadthBar({
  advancing,
  declining,
  flat,
  total,
}: {
  advancing: number;
  declining: number;
  flat: number;
  total: number;
}) {
  const denom = Math.max(1, advancing + declining + flat, total);
  const advPct = Math.round((advancing / denom) * 100);
  const decPct = Math.round((declining / denom) * 100);
  return (
    <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-panelAlt" aria-hidden>
      {advPct > 0 ? <div className="h-full bg-up" style={{ width: `${advPct}%` }} /> : null}
      {decPct > 0 ? <div className="h-full bg-down" style={{ width: `${decPct}%` }} /> : null}
    </div>
  );
}

function ThemeRotationCardImpl({
  compact = false,
  onSelectTheme,
}: {
  compact?: boolean;
  onSelectTheme?: (themeId: string) => void;
}) {
  const [horizon, setHorizon] = useState<HorizonKey>("5d");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [fetching, setFetching] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const [state, setState] = useState<
    | { status: "loading" }
    | { status: "ready"; data: ThemeRotationResponse }
    | { status: "error"; message: string }
  >({ status: "loading" });

  const load = useCallback(async (h: HorizonKey, refresh = false) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setFetching(true);
    setState((prev) => (prev.status === "ready" ? prev : { status: "loading" }));
    try {
      const data = await fetchThemeRotation(
        { horizon: h, include_sectors: true, refresh },
        { signal: ctrl.signal },
      );
      if (ctrl.signal.aborted) return;
      setState({ status: "ready", data });
      setSelectedId((prev) => {
        if (prev && (data.themes || []).some((t) => t.theme_id === prev)) return prev;
        return data.themes?.[0]?.theme_id || null;
      });
    } catch (err) {
      if ((err as ApiError)?.code === "ABORTED" || ctrl.signal.aborted) return;
      setState({
        status: "error",
        message: (err as { message?: string })?.message || "暂时没拉到主线强弱数据，请稍后重试。",
      });
    } finally {
      if (!ctrl.signal.aborted) setFetching(false);
    }
  }, []);

  useEffect(() => {
    void load(horizon, false);
    return () => abortRef.current?.abort();
  }, [horizon, load]);

  const themes = state.status === "ready" ? state.data.themes || [] : [];
  const sectors = state.status === "ready" ? state.data.sectors || [] : [];
  const overlapWarnings = state.status === "ready" ? state.data.overlap_warnings || [] : [];
  const activeTheme: ThemeRotationRow | null =
    state.status === "ready"
      ? themes.find((t) => t.theme_id === selectedId) || themes[0] || null
      : null;

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="inline-flex items-center gap-1.5 text-body">
            <Flame className="h-4 w-4 text-accent" aria-hidden />
            <span>热门主线强弱与广度轮动</span>
            <InfoTip text="按时间窗口对比 AI 算力、存储芯片、光通信、液冷、电力核能等核心主线相对大盘的等权表现与涨跌家数（广度），区分全面普涨与少数龙头拉动。" />
          </span>
        }
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedTabs
              value={horizon}
              onChange={(v) => setHorizon(v as HorizonKey)}
              items={HORIZON_OPTIONS}
              ariaLabel="主线强弱统计周期"
              size="xs"
            />
            <Button
              size="sm"
              variant="secondary"
              loading={fetching}
              onClick={() => void load(horizon, true)}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新
            </Button>
          </div>
        }
      />

      {state.status === "loading" ? (
        <div className="min-h-[250px] border-t border-line p-4">
          <LoadingBlock label="正在汇总各主线涨跌与领涨龙头…" rows={4} />
        </div>
      ) : state.status === "error" ? (
        <div className="border-t border-line p-4">
          <ErrorBlock
            title="主线强弱暂时无法读取"
            message={state.message}
            retrying={fetching}
            onRetry={() => void load(horizon, true)}
          />
        </div>
      ) : themes.length === 0 && sectors.length === 0 ? (
        <div className="border-t border-line p-4">
          <EmptyBlock
            title="暂无主线轮动数据"
            description="当前窗口未返回可用的行业主题快照，请稍后刷新。"
            action={
              <Button size="sm" variant="secondary" onClick={() => void load(horizon, true)}>
                重新拉取
              </Button>
            }
          />
        </div>
      ) : (
        <div className="space-y-3.5 border-t border-line p-4 text-micro">
          {/* One-line conclusion + benchmark */}
          {state.data.plain_takeaway_zh || state.data.benchmark_return_pct !== null ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-accent/25 bg-accentSoft/30 px-3 py-2">
              <div className="flex items-start gap-2 text-ink">
                <TrendingUp className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
                <span>{state.data.plain_takeaway_zh || "按所选周期对比核心产业主线相对大盘的轮动强弱。"}</span>
              </div>
              {state.data.benchmark_return_pct !== null ? (
                <Badge tone="neutral">
                  基准 {state.data.benchmark_symbol || "SPY"} {fmtPct(state.data.benchmark_return_pct)}
                </Badge>
              ) : null}
            </div>
          ) : null}

          {/* Watchlist overlap / concentration warnings */}
          {overlapWarnings.length > 0 ? (
            <Notice tone="warn" title="自选股主线重叠预警">
              <ul className="space-y-1.5">
                {overlapWarnings.slice(0, 3).map((w) => (
                  <li key={w.theme_id} className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-start gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                      <span>
                        <strong className="text-ink">{w.theme_name_zh}</strong>：{w.plain_warning_zh}
                      </span>
                    </span>
                    {w.matched_symbols?.length ? (
                      <span className="flex flex-wrap items-center gap-1">
                        {w.matched_symbols.slice(0, 5).map((sym) => (
                          <Link
                            key={sym}
                            href={`/stock/${encodeURIComponent(sym)}`}
                            className="num rounded bg-panelSolid px-1.5 py-0.5 text-nano font-medium text-accentStrong hover:underline"
                          >
                            {sym}
                          </Link>
                        ))}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </Notice>
          ) : null}

          {/* Theme cards grid */}
          {themes.length > 0 ? (
            <div
              className={clsx(
                "grid gap-2.5",
                compact ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3",
              )}
            >
              {themes.map((t) => {
                const selected = activeTheme?.theme_id === t.theme_id;
                const rs = t.relative_strength_pct;
                const eq = t.equal_weight_return_pct;
                const tone = !t.eligible_for_ranking
                  ? "neutral"
                  : (rs ?? eq ?? 0) > 0.3
                    ? "positive"
                    : (rs ?? eq ?? 0) < -0.3
                      ? "negative"
                      : "neutral";
                const advRatio =
                  t.breadth.advancing_ratio_pct != null
                    ? `${Math.round(t.breadth.advancing_ratio_pct)}%`
                    : t.breadth.valid > 0
                      ? `${Math.round((t.breadth.advancing / t.breadth.valid) * 100)}%`
                      : null;

                return (
                  <button
                    key={t.theme_id}
                    type="button"
                    onClick={() => setSelectedId(t.theme_id)}
                    className={clsx(
                      "pressable flex flex-col gap-1.5 rounded-subcard border p-3 text-left transition-colors",
                      selected
                        ? "border-accent bg-accentSoft/25 shadow-sm"
                        : "border-line bg-panelSolid hover:border-lineStrong",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        {t.rank ? (
                          <span className="num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-panelAlt text-nano font-bold text-ink">
                            {t.rank}
                          </span>
                        ) : null}
                        <span className="truncate font-semibold text-ink">{t.name_zh}</span>
                      </div>
                      <Pill tone={tone}>
                        {!t.eligible_for_ranking
                          ? "样本不足"
                          : eq !== null
                            ? `${eq >= 0 ? "+" : ""}${eq.toFixed(2)}%`
                            : "暂缺"}
                      </Pill>
                    </div>

                    <BreadthBar
                      advancing={t.breadth.advancing}
                      declining={t.breadth.declining}
                      flat={t.breadth.flat}
                      total={t.breadth.total}
                    />

                    <div className="flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                      <span>
                        广度 {t.breadth.advancing}涨/{t.breadth.declining}跌
                        {advRatio ? ` (${advRatio})` : ""}
                        {t.breadth.missing > 0 ? ` · ${t.breadth.missing}缺` : ""}
                      </span>
                      {t.eligible_for_ranking && rs !== null ? (
                        <span className={clsx("num font-medium", rs >= 0 ? "text-up" : "text-down")}>
                          {rs >= 0 ? `超额 +${rs.toFixed(2)}%` : `超额 ${rs.toFixed(2)}%`}
                        </span>
                      ) : null}
                    </div>

                    <div className="flex items-center justify-between gap-2 text-nano">
                      <span className="truncate text-inkSoft">{t.breadth_pattern_zh}</span>
                      {t.leaders?.length > 0 ? (
                        <span className="num shrink-0 text-muted">
                          领涨 {t.leaders[0].symbol}
                        </span>
                      ) : null}
                    </div>
                  </button>
                );
              })}
            </div>
          ) : null}

          {/* Expanded drilldown for selected theme: leaders, laggards, constituents, screener jump */}
          {activeTheme ? (
            <div className="space-y-3 rounded-subcard border border-line bg-panelAlt/45 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <Compass className="h-4 w-4 shrink-0 text-accent" aria-hidden />
                  <span className="text-label font-semibold text-ink">{activeTheme.name_zh}</span>
                  <span className="text-nano text-muted">{activeTheme.plain_desc_zh}</span>
                </div>
                {onSelectTheme ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => onSelectTheme(activeTheme.theme_id)}
                    icon={<Filter className="h-3.5 w-3.5" aria-hidden />}
                  >
                    在市场选股中筛选该主题
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant="secondary"
                    href={`/screener?tab=market&theme=${encodeURIComponent(activeTheme.theme_id.replace(/^theme:/i, ""))}`}
                    icon={<Filter className="h-3.5 w-3.5" aria-hidden />}
                  >
                    在市场选股中筛选该主题
                  </Button>
                )}
              </div>

              {activeTheme.plain_summary_zh ? (
                <p className="text-nano text-inkSoft">{activeTheme.plain_summary_zh}</p>
              ) : null}

              {/* Leaders & Laggards */}
              {(activeTheme.leaders?.length > 0 || activeTheme.laggards?.length > 0) ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {activeTheme.leaders?.length > 0 ? (
                    <div className="rounded-control border border-line/80 bg-panelSolid p-2.5">
                      <div className="mb-1.5 flex items-center gap-1 text-nano font-semibold text-up">
                        <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                        领涨龙头
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeTheme.leaders.map((l) => (
                          <Link
                            key={l.symbol}
                            href={`/stock/${encodeURIComponent(l.symbol)}`}
                            className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelAlt/60 px-2 py-0.5 text-nano hover:border-accent"
                          >
                            <span className="num font-semibold text-ink">{l.symbol}</span>
                            <span className="text-muted">{l.name_zh}</span>
                            <span className="num font-semibold text-up">
                              {l.return_pct !== null ? `${l.return_pct >= 0 ? "+" : ""}${l.return_pct.toFixed(1)}%` : "—"}
                            </span>
                          </Link>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {activeTheme.laggards?.length > 0 ? (
                    <div className="rounded-control border border-line/80 bg-panelSolid p-2.5">
                      <div className="mb-1.5 flex items-center gap-1 text-nano font-semibold text-down">
                        <TrendingDown className="h-3.5 w-3.5" aria-hidden />
                        滞涨观察
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeTheme.laggards.map((l) => (
                          <Link
                            key={l.symbol}
                            href={`/stock/${encodeURIComponent(l.symbol)}`}
                            className="pressable inline-flex items-center gap-1 rounded-pill border border-line bg-panelAlt/60 px-2 py-0.5 text-nano hover:border-accent"
                          >
                            <span className="num font-semibold text-ink">{l.symbol}</span>
                            <span className="text-muted">{l.name_zh}</span>
                            <span
                              className={clsx(
                                "num font-semibold",
                                l.return_pct === null
                                  ? "text-muted"
                                  : l.return_pct >= 0
                                    ? "text-up"
                                    : "text-down",
                              )}
                            >
                              {l.return_pct !== null ? `${l.return_pct >= 0 ? "+" : ""}${l.return_pct.toFixed(1)}%` : "—"}
                            </span>
                          </Link>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {/* All Constituents */}
              <div>
                <div className="mb-1.5 text-nano font-medium text-muted">
                  全部成分股（{activeTheme.constituents.length} 只，点击进入个股研究）
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {activeTheme.constituents.map((c) => {
                    const ret = c.return_pct;
                    return (
                      <Link
                        key={c.symbol}
                        href={`/stock/${encodeURIComponent(c.symbol)}`}
                        title={c.role_zh || c.name_zh}
                        className="pressable inline-flex items-center gap-1.5 rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-nano hover:border-accent"
                      >
                        <span className="num font-semibold text-ink">{c.symbol}</span>
                        <span className="text-muted">{c.name_zh}</span>
                        {c.role_zh ? (
                          <span className="hidden rounded bg-panelAlt px-1 text-[10px] text-mutedSoft sm:inline">
                            {c.role_zh}
                          </span>
                        ) : null}
                        <span
                          className={clsx(
                            "num font-semibold",
                            ret === null
                              ? "text-mutedSoft"
                              : ret > 0
                                ? "text-up"
                                : ret < 0
                                  ? "text-down"
                                  : "text-muted",
                          )}
                        >
                          {ret === null ? "暂缺" : `${ret >= 0 ? "+" : ""}${ret.toFixed(1)}%`}
                        </span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : null}

          {/* Broad Sectors Comparison */}
          {sectors.length > 0 ? (
            <div className="space-y-2 border-t border-line/70 pt-3">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-label font-semibold text-ink">
                  <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
                  行业板块强弱横截面
                </span>
                <span className="text-nano text-muted">点击板块 ETF 进入个股研究</span>
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
                {sectors.map((sec) => {
                  const ret = sec.return_pct;
                  const rs = sec.relative_strength_pct;
                  return (
                    <Link
                      key={sec.symbol}
                      href={`/stock/${encodeURIComponent(sec.symbol)}`}
                      className="pressable flex flex-col justify-between gap-1 rounded-subcard border border-line/80 bg-panelSolid px-2.5 py-2 transition-colors hover:border-accent/50"
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className="truncate text-micro font-medium text-ink">
                          {sec.short_name_zh || sec.name_zh}
                        </span>
                        <ArrowUpRight className="h-3 w-3 shrink-0 text-mutedSoft" aria-hidden />
                      </div>
                      <div className="flex items-baseline justify-between gap-1">
                        <span className="num text-nano text-muted">{sec.symbol}</span>
                        <span
                          className={clsx(
                            "num text-micro font-semibold",
                            ret === null
                              ? "text-mutedSoft"
                              : ret >= 0
                                ? "text-up"
                                : "text-down",
                          )}
                        >
                          {ret === null ? "—" : `${ret >= 0 ? "+" : ""}${ret.toFixed(2)}%`}
                        </span>
                      </div>
                      {rs !== null ? (
                        <div className="num text-right text-[10px] text-muted">
                          相对大盘 {rs >= 0 ? `+${rs.toFixed(2)}%` : `${rs.toFixed(2)}%`}
                        </div>
                      ) : null}
                    </Link>
                  );
                })}
              </div>
            </div>
          ) : null}

          {state.data.honesty_note_zh ? (
            <div className="text-nano text-muted">{state.data.honesty_note_zh}</div>
          ) : null}
        </div>
      )}
    </Card>
  );
}

export const ThemeRotationCard = memo(ThemeRotationCardImpl);
