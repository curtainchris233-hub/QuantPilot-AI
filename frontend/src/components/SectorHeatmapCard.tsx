"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { Loader2 } from "lucide-react";
import { fetchSectorHeatmap, type SectorHeatmapItem, type SectorHeatmapResponse } from "@/lib/api";
import { Card, CardHeader, ErrorBlock, LoadingBlock, SegmentedTabs, fmtPct } from "@/components/ui";
import { AnimatedNumber } from "@/components/motion";

type SectorPeriod = "1d" | "5d" | "1m";

function tileStyle(item: SectorHeatmapItem): {
  background: string;
  borderColor: string;
  text: string;
  sub: string;
} {
  if (!item.available || item.change_percent === null) {
    return {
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
    return {
      background: "linear-gradient(135deg, rgba(114, 215, 171, 0.82) 0%, rgba(84, 198, 151, 0.82) 100%)",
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
    return {
      background: "linear-gradient(135deg, rgba(247, 191, 200, 0.88) 0%, rgba(241, 169, 181, 0.88) 100%)",
      borderColor: "rgba(255, 255, 255, 0.75)",
      text: "text-[#6A1626]",
      sub: "text-[#7B1E30]",
    };
  }
  return {
    background: "rgba(230, 239, 249, 0.88)",
    borderColor: "rgba(255, 255, 255, 0.85)",
    text: "text-inkSoft",
    sub: "text-muted",
  };
}

export function SectorHeatmapCard({ refreshSignal = 0 }: { refreshSignal?: number }) {
  const [period, setPeriod] = useState<SectorPeriod>("1d");
  const [fetching, setFetching] = useState(false);
  const [state, setState] = useState<
    | { status: "loading" }
    | { status: "ready"; data: SectorHeatmapResponse }
    | { status: "error"; message: string }
  >({ status: "loading" });

  const load = useCallback(async (p: SectorPeriod, force = false) => {
    setFetching(true);
    setState((prev) => (prev.status === "ready" ? prev : { status: "loading" }));
    try {
      const data = await fetchSectorHeatmap(p, force);
      setState({ status: "ready", data });
    } catch (err) {
      setState((prev) =>
        prev.status === "ready" && !force
          ? prev
          : {
              status: "error",
              message: (err as { message?: string })?.message || "获取美股板块 ETF 失败",
            },
      );
    } finally {
      setFetching(false);
    }
  }, []);

  useEffect(() => {
    load(period, refreshSignal > 0);
  }, [period, refreshSignal, load]);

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
        <LoadingBlock label="正在读取美股行业 ETF…" rows={2} />
      ) : state.status === "error" ? (
        <ErrorBlock
          title="板块行情暂不可用"
          message={state.message}
          retrying={fetching}
          onRetry={() => load(period, true)}
        />
      ) : (
        <div
          className={clsx(
            "px-4 pb-3.5 transition-opacity duration-fast ease-snappy",
            fetching && "opacity-70",
          )}
        >
          {/* Equal-sized matrix (no fabricated market-cap area weights, zero duplicate labels) */}
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4 xl:grid-cols-2">
            {state.data.items.map((item) => {
              const st = tileStyle(item);
              return (
                <Link
                  key={item.symbol}
                  href={`/stock/${encodeURIComponent(item.symbol)}`}
                  title={`${item.name} (${item.symbol}) · ${item.available ? fmtPct(item.change_percent) : "暂不可用"}`}
                  style={{ background: st.background, borderColor: st.borderColor }}
                  className="pressable-tile group flex min-h-[58px] flex-col justify-between rounded-[11px] border px-2.5 py-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.28)]"
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className={clsx("truncate text-micro font-semibold leading-tight", st.text)}>
                      {item.name}
                    </span>
                    <span className={clsx("num shrink-0 text-[10px] font-medium", st.sub)}>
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
          <p className="mt-2 text-[10.5px] text-muted">
            美股 SPDR 行业 ETF 等权矩阵（{period.toUpperCase()}）· 点击任意板块直达 K 线与评分
          </p>
        </div>
      )}
    </Card>
  );
}
