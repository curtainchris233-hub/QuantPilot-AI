"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle, Compass, Flame, RefreshCw, TrendingUp } from "lucide-react";
import {
  ApiError,
  fetchThemeRotation,
  type ThemeRotationResponse,
  type ThemeRotationRow,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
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

function ThemeRotationCardImpl({ compact = false }: { compact?: boolean }) {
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
        if (prev && data.themes.some((t) => t.theme_id === prev)) return prev;
        return data.themes[0]?.theme_id || null;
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

  const activeTheme: ThemeRotationRow | null =
    state.status === "ready"
      ? state.data.themes.find((t) => t.theme_id === selectedId) || state.data.themes[0] || null
      : null;

  return (
    <Card className="min-w-0 overflow-hidden">
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <Flame className="h-4 w-4 text-accent" aria-hidden />
            <span>热门主线强弱与涨跌家数</span>
            <Pill tone="neutral">看清是普涨还是少数龙头在拉</Pill>
          </span>
        }
        description="按时间窗口对比 AI 算力、存储芯片、光通信、液冷、电力核能等核心主线相对大盘的表现，点一下就能看到里面的领涨股票。"
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <SegmentedTabs
              value={horizon}
              onChange={(v) => setHorizon(v as HorizonKey)}
              items={HORIZON_OPTIONS}
              ariaLabel="主线强弱统计周期"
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
      ) : (
        <div className="space-y-3 border-t border-line p-4 text-micro">
          {/* One-line plain-Chinese conclusion */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-accent/25 bg-accentSoft/35 px-3 py-2">
            <div className="flex items-start gap-2 text-ink">
              <TrendingUp className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden />
              <span>{state.data.plain_takeaway_zh}</span>
            </div>
            {state.data.benchmark_return_pct !== null ? (
              <Badge tone="neutral">
                同期大盘（SPY）{fmtPct(state.data.benchmark_return_pct)}
              </Badge>
            ) : null}
          </div>

          {/* Watchlist duplicate exposure warning if detected */}
          {state.data.overlap_warnings && state.data.overlap_warnings.length > 0 ? (
            <Notice tone="warn" title="自选股行业集中度提醒">
              <ul className="space-y-1">
                {state.data.overlap_warnings.slice(0, 2).map((w) => (
                  <li key={w.theme_id} className="flex items-start gap-1.5">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                    <span>{w.plain_warning_zh}</span>
                  </li>
                ))}
              </ul>
            </Notice>
          ) : null}

          {/* Theme cards grid */}
          <div className={clsx("grid gap-2.5", compact ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3")}>
            {state.data.themes.map((t) => {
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
              return (
                <button
                  key={t.theme_id}
                  type="button"
                  onClick={() => setSelectedId(t.theme_id)}
                  className={clsx(
                    "pressable flex flex-col gap-1.5 rounded-subcard border p-3 text-left transition-colors",
                    selected
                      ? "border-accent bg-accentSoft/30 shadow-sm"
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

                  <div className="flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                    <span>
                      {t.breadth.advancing} 涨 · {t.breadth.declining} 跌
                      {t.breadth.missing > 0 ? ` · ${t.breadth.missing} 暂缺` : ""}
                    </span>
                    {t.eligible_for_ranking && rs !== null ? (
                      <span className={clsx("num font-medium", rs >= 0 ? "text-positive" : "text-negative")}>
                        {rs >= 0 ? `跑赢大盘 +${rs.toFixed(2)}%` : `跑输大盘 ${rs.toFixed(2)}%`}
                      </span>
                    ) : null}
                  </div>

                  <div className="text-nano text-inkSoft">{t.breadth_pattern_zh}</div>
                </button>
              );
            })}
          </div>

          {/* Expanded constituent drilldown for selected theme */}
          {activeTheme ? (
            <div className="rounded-subcard border border-line bg-panelAlt/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Compass className="h-3.5 w-3.5 text-accent" aria-hidden />
                  <span className="font-semibold text-ink">{activeTheme.name_zh} · 成分股表现</span>
                </div>
                <span className="text-nano text-muted">{activeTheme.plain_desc_zh}</span>
              </div>
              <p className="mt-1 text-nano text-inkSoft">{activeTheme.plain_summary_zh}</p>
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {activeTheme.constituents.map((c) => {
                  const ret = c.return_pct;
                  return (
                    <Link
                      key={c.symbol}
                      href={`/stock/${encodeURIComponent(c.symbol)}`}
                      className="pressable inline-flex items-center gap-1.5 rounded-pill border border-line bg-panelSolid px-2.5 py-1 text-nano hover:border-accent"
                    >
                      <span className="num font-semibold text-ink">{c.symbol}</span>
                      <span className="text-muted">{c.name_zh}</span>
                      <span
                        className={clsx(
                          "num font-semibold",
                          ret === null
                            ? "text-mutedSoft"
                            : ret > 0
                              ? "text-positive"
                              : ret < 0
                                ? "text-negative"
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
          ) : null}

          <div className="text-nano text-muted">{state.data.honesty_note_zh}</div>
        </div>
      )}
    </Card>
  );
}

export const ThemeRotationCard = memo(ThemeRotationCardImpl);
