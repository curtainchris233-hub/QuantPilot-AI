"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { Loader2 } from "lucide-react";
import {
  ApiError,
  fetchSectorHeatmap,
  type SectorHeatmapItem,
  type SectorHeatmapResponse,
} from "@/lib/api";
import { usePreferences } from "@/lib/preferences";
import {
  Card,
  CardHeader,
  ErrorBlock,
  LoadingBlock,
  QualityBadge,
  SegmentedTabs,
  fmtMoney,
  fmtPct,
  formatDateTime,
} from "@/components/ui";
import { AnimatedNumber } from "@/components/motion";

type SectorPeriod = "1d" | "5d" | "1m";

const PERIOD_LABEL_ZH: Record<SectorPeriod, string> = {
  "1d": "近 1 日",
  "5d": "近 5 交易日",
  "1m": "近 1 个月",
};

function tileStyle(
  item: SectorHeatmapItem,
  isDark: boolean,
): {
  background: string;
  borderColor: string;
  text: string;
  sub: string;
} {
  if (!item.available || item.change_percent === null) {
    return isDark
      ? {
          background: "rgba(22, 34, 52, 0.88)",
          borderColor: "rgba(148, 184, 224, 0.22)",
          text: "text-muted",
          sub: "text-mutedSoft",
        }
      : {
          background: "rgba(230, 239, 249, 0.88)",
          borderColor: "rgba(255, 255, 255, 0.85)",
          text: "text-muted",
          sub: "text-mutedSoft",
        };
  }
  const v = item.change_percent;
  if (v >= 1.2) {
    return {
      background: "linear-gradient(135deg, #17A06A 0%, #128457 100%)",
      borderColor: "rgba(255, 255, 255, 0.35)",
      text: "text-white",
      sub: "text-white/85",
    };
  }
  if (v > 0) {
    return isDark
      ? {
          background: "linear-gradient(135deg, rgba(16, 128, 86, 0.72) 0%, rgba(13, 98, 66, 0.78) 100%)",
          borderColor: "rgba(92, 224, 168, 0.32)",
          text: "text-[#E6FFF3]",
          sub: "text-[#B6F3D6]",
        }
      : {
          background: "linear-gradient(135deg, rgba(114, 215, 171, 0.85) 0%, rgba(84, 198, 151, 0.85) 100%)",
          borderColor: "rgba(255, 255, 255, 0.72)",
          text: "text-[#0B3B27]",
          sub: "text-[#0E4C32]",
        };
  }
  if (v <= -1.5) {
    return {
      background: "linear-gradient(135deg, #E25E73 0%, #C93E54 100%)",
      borderColor: "rgba(255, 255, 255, 0.35)",
      text: "text-white",
      sub: "text-white/85",
    };
  }
  if (v < 0) {
    return isDark
      ? {
          background: "linear-gradient(135deg, rgba(164, 48, 72, 0.72) 0%, rgba(128, 34, 54, 0.78) 100%)",
          borderColor: "rgba(248, 132, 154, 0.32)",
          text: "text-[#FFE8ED]",
          sub: "text-[#FCC2CE]",
        }
      : {
          background: "linear-gradient(135deg, rgba(247, 191, 200, 0.88) 0%, rgba(241, 169, 181, 0.88) 100%)",
          borderColor: "rgba(255, 255, 255, 0.75)",
          text: "text-[#6A1626]",
          sub: "text-[#7B1E30]",
        };
  }
  return isDark
    ? {
        background: "rgba(24, 38, 58, 0.90)",
        borderColor: "rgba(148, 184, 224, 0.24)",
        text: "text-ink",
        sub: "text-muted",
      }
    : {
        background: "rgba(230, 239, 249, 0.88)",
        borderColor: "rgba(255, 255, 255, 0.85)",
        text: "text-inkSoft",
        sub: "text-muted",
      };
}

function SectorHeatmapCardImpl({ refreshSignal = 0 }: { refreshSignal?: number }) {
  const { isDark } = usePreferences();
  const [period, setPeriod] = useState<SectorPeriod>("1d");
  const [fetching, setFetching] = useState(false);
  const [activeItem, setActiveItem] = useState<SectorHeatmapItem | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [state, setState] = useState<
    | { status: "loading" }
    | { status: "ready"; data: SectorHeatmapResponse }
    | { status: "error"; message: string }
  >({ status: "loading" });

  const load = useCallback(async (p: SectorPeriod, force = false) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setFetching(true);
    setState((prev) => (prev.status === "ready" ? prev : { status: "loading" }));
    try {
      const data = await fetchSectorHeatmap(p, force, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setState({ status: "ready", data });
      setActiveItem((prev) =>
        prev ? data.items.find((it) => it.symbol === prev.symbol) || null : null,
      );
    } catch (err) {
      if ((err as ApiError)?.code === "ABORTED" || controller.signal.aborted) return;
      setState((prev) =>
        prev.status === "ready" && !force
          ? prev
          : {
              status: "error",
              message: (err as { message?: string })?.message || "获取美股板块 ETF 失败",
            },
      );
    } finally {
      if (!controller.signal.aborted) {
        setFetching(false);
      }
    }
  }, []);

  useEffect(() => {
    void load(period, refreshSignal > 0);
    return () => {
      abortRef.current?.abort();
    };
  }, [period, refreshSignal, load]);

  const activePeriodLabel =
    PERIOD_LABEL_ZH[(state.status === "ready" ? (state.data.period as SectorPeriod) : period) || period] ||
    period.toUpperCase();

  return (
    <Card className="flex flex-col overflow-hidden">
      <CardHeader
        title={
          <span className="inline-flex items-center gap-1.5">
            <span>行业热力图</span>
            {fetching && state.status === "ready" ? (
              <Loader2 className="qp-spinner h-3.5 w-3.5 text-accent" aria-label="正在更新板块周期" />
            ) : null}
          </span>
        }
        aside={
          <SegmentedTabs
            ariaLabel="行业热力图周期"
            value={period}
            onChange={setPeriod}
            size="xs"
            items={[
              { id: "1d", label: "1D" },
              { id: "5d", label: "5D" },
              { id: "1m", label: "1M" },
            ]}
          />
        }
      />

      {state.status === "loading" ? (
        <div className="min-h-[210px]">
          <LoadingBlock label="正在读取美股行业 ETF…" rows={3} />
        </div>
      ) : state.status === "error" ? (
        <ErrorBlock
          title="板块行情暂不可用"
          message={state.message}
          retrying={fetching}
          onRetry={() => void load(period, true)}
        />
      ) : (
        <div
          className={clsx(
            "px-4 pb-3.5 transition-opacity duration-fast ease-snappy",
            fetching && "opacity-75",
          )}
        >
          {/* Equal-sized matrix (no fabricated market-cap area weights, zero duplicate labels) */}
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 xl:grid-cols-2">
            {state.data.items.map((item) => {
              const st = tileStyle(item, isDark);
              const isFocused = activeItem?.symbol === item.symbol;
              return (
                <Link
                  key={item.symbol}
                  href={`/stock/${encodeURIComponent(item.symbol)}`}
                  onMouseEnter={() => setActiveItem(item)}
                  onMouseLeave={() =>
                    setActiveItem((prev) => (prev?.symbol === item.symbol ? null : prev))
                  }
                  onFocus={() => setActiveItem(item)}
                  onBlur={() =>
                    setActiveItem((prev) => (prev?.symbol === item.symbol ? null : prev))
                  }
                  style={{ background: st.background, borderColor: st.borderColor }}
                  className={clsx(
                    "pressable-tile group flex min-h-[58px] flex-col justify-between rounded-[11px] border px-2.5 py-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.22)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus",
                    isFocused && "ring-2 ring-accent/60",
                  )}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className={clsx("truncate text-micro font-semibold leading-tight", st.text)}>
                      {item.name}
                    </span>
                    <span className={clsx("num shrink-0 text-nano font-medium", st.sub)}>
                      {item.symbol}
                    </span>
                  </div>
                  <div className={clsx("mt-1 text-body font-bold leading-none", st.text)}>
                    {item.available ? (
                      <AnimatedNumber
                        value={item.change_percent}
                        format={(n) => fmtPct(n)}
                        duration={360}
                      />
                    ) : (
                      <span className="num">—</span>
                    )}
                  </div>
                </Link>
              );
            })}
          </div>

          {/* Interactive hover/keyboard detail bar (P1-05) */}
          <div
            aria-live="polite"
            className="mt-2 rounded-control border border-line/80 bg-panelAlt/75 px-2.5 py-1.5 text-nano"
          >
            {activeItem ? (
              <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
                <div className="flex items-center gap-1.5 font-medium text-ink">
                  <span>{activeItem.name}</span>
                  <span className="num text-muted">({activeItem.symbol})</span>
                  <QualityBadge quality={activeItem.quality_status} asOf={activeItem.as_of} />
                </div>
                <div className="num flex items-center gap-2 text-inkSoft">
                  <span>现价 {fmtMoney(activeItem.price, 2, "USD")}</span>
                  <span>·</span>
                  <span
                    className={clsx(
                      "font-semibold",
                      (activeItem.change_percent ?? 0) > 0
                        ? "text-positive"
                        : (activeItem.change_percent ?? 0) < 0
                          ? "text-negative"
                          : "text-ink",
                    )}
                  >
                    {activePeriodLabel} {activeItem.available ? fmtPct(activeItem.change_percent) : "—"}
                  </span>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-1 text-muted">
                <span>
                  美股 SPDR 行业 ETF 等权矩阵（{activePeriodLabel}）· 悬停或点击查看板块现价与评分
                </span>
                {state.data.as_of ? (
                  <span className="num text-nano">更新 {formatDateTime(state.data.as_of)}</span>
                ) : null}
              </div>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}

export const SectorHeatmapCard = memo(SectorHeatmapCardImpl);
