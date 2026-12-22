import { useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { extractBarAvailableAtUtc } from "@/components/QuantChartEngine";
import {
  fetchAiPrivacyStatus,
  fetchHypotheses,
  fetchMarketDiscovery,
  fetchSecurityResearch,
  type V2DiscoveryInstrumentItem,
  type V2SecurityResearchResponse,
} from "@/lib/apiV2";
import type { ResearchTimeframe, ReplayBarrierContextValue } from "@/lib/ReplayBarrierContext";
import { deriveHistoricalAnchors } from "./replay";
import {
  type InspectorTabId,
  currencySymbolFor,
  fmtPrice,
  fmtUtcShort,
  regimeTrendZh,
  regimeVolZh,
} from "./researchLabels";

export function useResearchData(
  symbol: string,
  primaryTf: ResearchTimeframe,
  replay: ReplayBarrierContextValue,
  inspectorTab: InspectorTabId,
  wlFilter: string,
) {
  // Real API 1: Un-sliced timeline for Replay scrubber bounds (never leaks to chart/inspector when replaying!)
  const timelineQuery = useQuery({
    queryKey: ["v2-research-timeline", symbol, primaryTf],
    queryFn: ({ signal }) =>
      fetchSecurityResearch(symbol, { tf: primaryTf, split: false, replay_cutoff_utc: null }, signal),
    staleTime: 60_000,
    retry: false,
  });

  const timelineBars = useMemo(
    () => timelineQuery.data?.data?.bars ?? [],
    [timelineQuery.data?.data?.bars],
  );

  const timelineTimestamps = useMemo(() => {
    const out: string[] = [];
    for (const bar of timelineBars) {
      const ts = extractBarAvailableAtUtc(bar);
      if (ts) out.push(ts);
    }
    return out;
  }, [timelineBars]);

  // If user enters Replay mode without an explicit cutoff, land ~16 bars before latest bar
  useEffect(() => {
    if (!replay.replayActive || replay.replayCutoffUtc || timelineTimestamps.length === 0) return;
    const minIdx = timelineTimestamps.length > 25 ? 20 : 0;
    const defaultIdx = Math.max(minIdx, timelineTimestamps.length - 16);
    const chosen = timelineTimestamps[defaultIdx] ?? timelineTimestamps[timelineTimestamps.length - 1];
    if (chosen) {
      replay.setReplayCutoffUtc(chosen, true);
    }
  }, [replay.replayActive, replay.replayCutoffUtc, timelineTimestamps, replay.setReplayCutoffUtc]);

  const activeReplayCutoff = replay.replayActive ? replay.replayCutoffUtc : null;

  // Real API 2: Active Security Research payload (causal replay barrier enforced server-side AND client-side!)
  const researchQuery = useQuery({
    queryKey: ["v2-research", symbol, primaryTf, replay.splitMode, activeReplayCutoff ?? "LIVE"],
    queryFn: ({ signal }) =>
      fetchSecurityResearch(
        symbol,
        {
          tf: primaryTf,
          split: replay.splitMode,
          replay_cutoff_utc: activeReplayCutoff,
        },
        signal,
      ),
    staleTime: 15_000,
    retry: false,
  });

  // Real API 3: Local Watchlist & Sector Peer Comps
  const discoveryQuery = useQuery({
    queryKey: ["v2-market-discovery-watchlist"],
    queryFn: ({ signal }) => fetchMarketDiscovery({ market: "ALL" }, signal),
    staleTime: 45_000,
    retry: false,
  });

  // Real API 4: Immutable Hypotheses for this symbol
  const hypothesesQuery = useQuery({
    queryKey: ["v2-hypotheses", symbol],
    queryFn: ({ signal }) => fetchHypotheses(symbol, signal),
    staleTime: 15_000,
    retry: false,
  });

  // Real API 5: Local AI Privacy Guard status (when viewing AI tab outside replay)
  const aiPrivacyQuery = useQuery({
    queryKey: ["v2-ai-privacy-status"],
    queryFn: ({ signal }) => fetchAiPrivacyStatus(signal),
    enabled: inspectorTab === "ai" && !replay.replayActive,
    staleTime: 60_000,
    retry: false,
  });

  const research: V2SecurityResearchResponse | undefined = researchQuery.data?.data;
  const currencySymbol = currencySymbolFor(research?.currency, symbol);

  // Sync keyboard `qp:replay-step` events from AppShell (ArrowLeft / ArrowRight)
  useEffect(() => {
    const onReplayStep = (evt: Event) => {
      const detail = (evt as CustomEvent<{ delta?: -1 | 1 }>).detail;
      if (!replay.replayActive || !timelineTimestamps.length) return;
      const delta: -1 | 1 = detail?.delta === -1 ? -1 : 1;
      replay.stepReplay(delta, timelineTimestamps);
    };
    window.addEventListener("qp:replay-step", onReplayStep);
    return () => window.removeEventListener("qp:replay-step", onReplayStep);
  }, [replay, timelineTimestamps]);

  // Derived Watchlist & Peer Comps from real `fetchMarketDiscovery`
  const allInstruments = useMemo(
    () => discoveryQuery.data?.data?.instruments ?? [],
    [discoveryQuery.data?.data?.instruments],
  );

  const sortedWatchlist = useMemo(() => {
    const q = wlFilter.trim().toLowerCase();
    const list = allInstruments.filter((item) => {
      if (!q) return true;
      return (
        item.symbol.toLowerCase().includes(q) ||
        item.name_zh.toLowerCase().includes(q) ||
        item.name.toLowerCase().includes(q)
      );
    });
    return list.slice().sort((a, b) => {
      if (a.symbol === symbol) return -1;
      if (b.symbol === symbol) return 1;
      const aHas = a.bars_count > 0 ? 1 : 0;
      const bHas = b.bars_count > 0 ? 1 : 0;
      if (aHas !== bHas) return bHas - aHas;
      return b.bars_count - a.bars_count;
    });
  }, [allInstruments, wlFilter, symbol]);

  const currentInstrumentMeta = useMemo(
    () => allInstruments.find((it) => it.symbol === symbol) ?? null,
    [allInstruments, symbol],
  );

  const peerComps = useMemo(() => {
    if (!allInstruments.length) return [] as V2DiscoveryInstrumentItem[];
    const targetSector =
      (research?.sec_fundamentals?.metrics?.sector as string | undefined) ||
      currentInstrumentMeta?.sector ||
      "";
    const sameSector = targetSector
      ? allInstruments.filter((it) => it.sector === targetSector && it.price !== null)
      : [];
    const pool = sameSector.length >= 2 ? sameSector : allInstruments.filter((it) => it.price !== null);
    return pool.slice(0, 6);
  }, [allInstruments, currentInstrumentMeta?.sector, research?.sec_fundamentals?.metrics?.sector]);

  // Latest causal price & delta from active (replay-sliced) bars
  const activeBars = research?.bars ?? [];
  const latestBar = activeBars.length > 0 ? activeBars[activeBars.length - 1] : null;
  const prevBar = activeBars.length > 1 ? activeBars[activeBars.length - 2] : null;
  const displayPrice = latestBar ? latestBar.close : (currentInstrumentMeta?.price ?? null);
  const displayChgPct =
    latestBar && prevBar && prevBar.close > 0
      ? ((latestBar.close - prevBar.close) / prevBar.close) * 100
      : replay.replayActive
        ? null
        : (currentInstrumentMeta?.change_pct ?? null);

  // Historical causal anchors from real bars (visible up to cutoff in Replay Mode)
  const historicalAnchors = useMemo(
    () => deriveHistoricalAnchors(activeBars, research?.indicators?.series?.rsi14, 5),
    [activeBars, research?.indicators?.series?.rsi14],
  );

  const resonanceOrder = ["1d", "4h", "1h", "15m"] as const;
  const evidenceRefs = research?.evidence_refs ?? [];
  const hypotheses = hypothesesQuery.data?.data?.items ?? [];

  // Build deterministic AI evidence Q&A presets strictly from real API data
  const deterministicQa = useMemo(() => {
    const ind = research?.indicators?.latest;
    const reg = research?.regime;
    const dq = research?.data_quality;
    const sec = research?.sec_fundamentals;
    return [
      {
        q: "当前客观市场体制与波动分位的依据是什么？",
        a: reg
          ? `截至 ${fmtUtcShort(reg.as_of_utc)}，基于 ${reg.bar_count} 根已收盘 ${primaryTf} K 线：趋势为「${regimeTrendZh(reg.trend)}」，波动率为「${regimeVolZh(reg.volatility)}」（ATR% = ${
              typeof reg.atr_pct === "number" ? `${(reg.atr_pct * 100).toFixed(2)}%` : "预热期空值"
            }，历史分位 ${typeof reg.atr_pct_percentile === "number" ? `${reg.atr_pct_percentile.toFixed(1)}%` : "—"}）。`
          : "本地尚无足够已收盘 K 线以确认市场体制。",
        refIdx: 0,
      },
      {
        q: "Wilder 技术指标是否存在预热期空值？",
        a: ind
          ? `EMA20 = ${fmtPrice(ind.ema20, currencySymbol)}，SMA60 = ${fmtPrice(ind.sma60, currencySymbol)}，Wilder RSI(14) = ${
              typeof ind.rsi14 === "number" ? ind.rsi14.toFixed(1) : "预热期空值"
            }，Wilder ATR(14) = ${fmtPrice(ind.atr14, currencySymbol)}。预热不足均诚实返回空值，绝不填充中性常量。`
          : "等待本地收盘数据加载。",
        refIdx: 1,
      },
      {
        q: "当前数据通道精度与 SEC PIT 边界如何？",
        a: dq
          ? `当前行情为 ${dq.active_tier_label}（${dq.source_id} · ${dq.volume_profile_disclosure}）；SEC 财报状态为 ${
              sec?.available ? `${sec.pit_status} (${sec.source_id || "SEC"})` : "本地未缓存或非美股法定财报"
            }。`
          : "数据源元数据加载中。",
        refIdx: 2,
      },
    ];
  }, [research, primaryTf, currencySymbol]);

  return {
    timelineTimestamps,
    activeReplayCutoff,
    researchQuery,
    discoveryQuery,
    hypothesesQuery,
    aiPrivacyQuery,
    research,
    currencySymbol,
    sortedWatchlist,
    currentInstrumentMeta,
    peerComps,
    activeBars,
    latestBar,
    displayPrice,
    displayChgPct,
    historicalAnchors,
    resonanceOrder,
    evidenceRefs,
    hypotheses,
    deterministicQa,
  };
}
