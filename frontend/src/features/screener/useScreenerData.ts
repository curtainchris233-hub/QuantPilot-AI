"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  addWatchlistItem,
  fetchScreener,
  fetchScreenerUniverse,
  fetchWatchlist,
  removeWatchlistItem,
  type MarketCapabilityRow,
  type ScreenerAnalysisCoverage,
  type ScreenerItem,
  type ScreenerPoolSpec,
  type ScreenerUniverseResponse,
} from "@/lib/api";
import { useResource } from "@/hooks/useResource";
import { useMarketTab } from "@/lib/marketPulse";
import { useViewer } from "@/lib/viewer";
import {
  VISITOR_WATCHLIST_UPDATED_EVENT,
  readVisitorWatchlist,
  toggleVisitorWatchlistSymbol,
} from "@/lib/byokVault";
import { useToast } from "@/components/motion";
import {
  DEFAULT_FORM,
  DEFAULT_THRESHOLDS,
  EXCLUDED_LABEL,
  FALLBACK_MARKETS,
  FALLBACK_THEMES,
  MARKET_GROUPS,
  SAVED_PRESETS_KEY,
  averageOf,
  buildFilters,
  evaluateClientFilters,
  isWatchlistPool,
  normalizeThresholds,
  poolKind,
  poolsOfGroup,
  sortItems,
  type FormState,
  type LoadState,
  type MarketGroupId,
  type SavedPreset,
  type ThresholdState,
} from "./screenerHelpers";

export type ScreenerTab = "filtered" | "watch";

const EMPTY_POOLS: ScreenerPoolSpec[] = [];
const EMPTY_CAPS: MarketCapabilityRow[] = [];

export const PAGE_SIZES = [10, 20, 50] as const;

const MARKET_TAB_TO_POOL: Record<string, string> = {
  us: "US",
  hk: "HK",
  cn: "CN",
  crypto: "CRYPTO",
};

/**
 * 选股雷达数据与交互状态（真实接口：/api/screener/universe、/api/screener/scan、自选接口）。
 * 门槛与排序在 `all_items` 上本地即时重算，只有切换股票池/主题/自选分组才真正重扫。
 */
export function useScreenerData() {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, accessTier, ready: viewerReady } = useViewer();
  const { marketTab } = useMarketTab();
  const prevTopbarMarketRef = useRef<string>(marketTab);

  const initialPool = MARKET_TAB_TO_POOL[marketTab] || DEFAULT_FORM.pool;
  const [form, setForm] = useState<FormState>(() => ({ ...DEFAULT_FORM, pool: initialPool }));
  const [applied, setApplied] = useState<FormState>(() => ({ ...DEFAULT_FORM, pool: initialPool }));
  const [result, setResult] = useState<LoadState>({ state: "idle" });
  const [busy, setBusy] = useState(false);
  const [watchSet, setWatchSet] = useState<Set<string>>(new Set());
  const [watchlistError, setWatchlistError] = useState<string | null>(null);
  const [watchBusySym, setWatchBusySym] = useState<string | null>(null);
  const [savedPresets, setSavedPresets] = useState<SavedPreset[]>([]);
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState<ScreenerTab>("filtered");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(PAGE_SIZES[0]);
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const formRef = useRef(form);
  formRef.current = form;
  const resultRef = useRef(result);
  resultRef.current = result;
  const abortRef = useRef<AbortController | null>(null);
  const lastMarketPoolRef = useRef<string>(DEFAULT_FORM.pool);

  /* ------------------------------------------------------------ universe */

  const universeRes = useResource<ScreenerUniverseResponse>({
    queryKey: ["screener", "universe"],
    queryFn: () => fetchScreenerUniverse(),
    freshness: "slow",
  });
  const universe = universeRes.data ?? null;
  const markets: ScreenerPoolSpec[] = useMemo(
    () => (universe?.markets?.length ? universe.markets : FALLBACK_MARKETS),
    [universe],
  );
  const themes: ScreenerPoolSpec[] = useMemo(
    () => (universe?.themes?.length ? universe.themes : FALLBACK_THEMES),
    [universe],
  );
  const watchlistGroups: ScreenerPoolSpec[] = useMemo(
    () => universe?.watchlist_groups || EMPTY_POOLS,
    [universe],
  );
  const capabilities: MarketCapabilityRow[] = useMemo(
    () => universe?.capabilities || EMPTY_CAPS,
    [universe],
  );

  /* ---------------------------------------------------------------- scan */

  const scan = useCallback(async (next: FormState, force = false) => {
    const current = resultRef.current;
    const loadedPool = current.state === "ready" ? current.data.pool?.id || "" : "";
    const hasAll = current.state === "ready" && Array.isArray(current.data.all_items) && current.data.all_items.length > 0;
    if (!force && current.state === "ready" && loadedPool.toLowerCase() === next.pool.toLowerCase() && hasAll) {
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setResult((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      const filtersPayload =
        !canAccessPrivate && next.pool === "watchlist:all"
          ? ({ ...buildFilters(next), symbols: readVisitorWatchlist() } as Parameters<typeof fetchScreener>[0])
          : buildFilters(next);
      const data = await fetchScreener(filtersPayload, { signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!data || typeof data !== "object") {
        setResult({
          state: "error",
          error: "股票池扫描返回空响应，无法确认筛选结果。",
          code: "EMPTY_RESPONSE",
        });
        return;
      }
      setResult({ state: "ready", data });
    } catch (e) {
      if (controller.signal.aborted) return;
      const err = e as ApiError;
      setResult({ state: "error", error: err?.message || "股票池扫描失败", code: err?.code });
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    void scan(formRef.current, true);
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Sync top-bar 4-market selector (us/hk/cn/crypto) into Screener active pool (QP-051)
  useEffect(() => {
    if (prevTopbarMarketRef.current === marketTab) return;
    prevTopbarMarketRef.current = marketTab;
    const poolMap: Record<string, string> = {
      us: "US",
      hk: "HK",
      cn: "CN",
      crypto: "CRYPTO",
    };
    const nextPool = poolMap[marketTab];
    if (!nextPool) return;
    lastMarketPoolRef.current = nextPool;
    const nextForm: FormState = { ...formRef.current, pool: nextPool };
    setForm(nextForm);
    setApplied(nextForm);
    setPage(1);
    setTab("filtered");
    void scan(nextForm, true);
  }, [marketTab, scan]);

  // 1024px 及以下允许收纳筛选区：默认收起，只显示当前门槛摘要。
  useEffect(() => {
    try {
      if (window.innerWidth < 1280) setPanelOpen(false);
    } catch {
      /* 忽略取不到视口的环境 */
    }
  }, []);

  /* ----------------------------------------------------------- watchlist */

  useEffect(() => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      if (accessTier === "PUBLIC_READ_ONLY") {
        const syncLocal = () => setWatchSet(new Set(readVisitorWatchlist().map((s) => s.toUpperCase())));
        syncLocal();
        setWatchlistError(null);
        window.addEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
        return () => window.removeEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
      }
      setWatchSet(new Set());
      setWatchlistError(null);
      return;
    }
    let alive = true;
    fetchWatchlist()
      .then((res) => {
        if (!alive) return;
        setWatchSet(new Set((res.items || []).map((i) => i.canonical_symbol.toUpperCase())));
        setWatchlistError(null);
      })
      .catch((error) => {
        if (!alive) return;
        setWatchSet(new Set());
        setWatchlistError(
          (error as ApiError)?.message || "个人自选读取失败；自选观察状态未知，不能视为空池。",
        );
      });
    return () => {
      alive = false;
    };
  }, [viewerReady, canAccessPrivate, accessTier]);

  const toggleWatch = useCallback(
    async (symbol: string) => {
      if (!canAccessPrivate) {
        if (accessTier === "PUBLIC_READ_ONLY") {
          const res = toggleVisitorWatchlistSymbol(symbol);
          setWatchSet(new Set(res.symbols.map((s) => s.toUpperCase())));
          if (formRef.current.pool === "watchlist:all") {
            void scan(formRef.current, true);
          }
          toast({
            tone: res.added ? "success" : "info",
            title: res.added ? `已加入本机浏览器自选：${symbol.toUpperCase()}` : `已从本机自选移除 ${symbol.toUpperCase()}`,
            description: "公开体验版自选保存在当前浏览器本地，无需登录。",
            durationMs: 2200,
          });
          return;
        }
        router.push(`/login?next=${encodeURIComponent("/screener")}`);
        return;
      }
      const key = symbol.toUpperCase();
      const exists = watchSet.has(key);
      setWatchBusySym(key);
      try {
        if (exists) {
          await removeWatchlistItem(key);
          setWatchSet((prev) => {
            const next = new Set(prev);
            next.delete(key);
            return next;
          });
          toast({
            tone: "info",
            title: `已从自选移除 ${key}`,
            action: {
              label: "撤销",
              onClick: async () => {
                try {
                  await addWatchlistItem({ symbol: key });
                  setWatchSet((prev) => new Set(prev).add(key));
                  toast({ tone: "success", title: `已恢复自选：${key}`, durationMs: 2200 });
                } catch (err) {
                  toast({
                    tone: "danger",
                    title: "恢复自选失败",
                    description: (err as ApiError)?.message || "请稍后重试。",
                  });
                }
              },
            },
          });
        } else {
          await addWatchlistItem({ symbol: key });
          setWatchSet((prev) => new Set(prev).add(key));
          toast({ tone: "success", title: `已加入自选：${key}`, durationMs: 2400 });
        }
      } catch (e) {
        toast({ tone: "danger", title: "更新自选失败", description: (e as ApiError)?.message });
      } finally {
        setWatchBusySym(null);
      }
    },
    [canAccessPrivate, accessTier, router, scan, toast, watchSet],
  );

  /* ------------------------------------------------------------- presets */

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(SAVED_PRESETS_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        setSavedPresets(
          parsed.slice(0, 8).map((entry: Partial<SavedPreset>) => ({
            id: String(entry.id || `p_${Math.random().toString(36).slice(2)}`),
            name: String(entry.name || "未命名筛选"),
            thresholds: normalizeThresholds(entry.thresholds),
          })),
        );
      }
    } catch {
      /* ignore */
    }
  }, []);

  const persistPresets = useCallback((next: SavedPreset[]) => {
    setSavedPresets(next);
    try {
      window.localStorage.setItem(SAVED_PRESETS_KEY, JSON.stringify(next));
    } catch {
      /* ignore */
    }
  }, []);

  const savePreset = useCallback(
    (name: string) => {
      const trimmed = name.trim() || `自定义筛选 ${savedPresets.length + 1}`;
      const entry: SavedPreset = {
        id: `p_${Date.now()}`,
        name: trimmed.slice(0, 16),
        thresholds: {
          min_investment_score: formRef.current.min_investment_score,
          min_timing_score: formRef.current.min_timing_score,
          max_risk_score: formRef.current.max_risk_score,
          min_composite_score: formRef.current.min_composite_score,
          max_pe: formRef.current.max_pe,
          max_pb: formRef.current.max_pb,
          complete_analysis_only: formRef.current.complete_analysis_only,
          sort_by: formRef.current.sort_by,
          sort_desc: formRef.current.sort_desc,
        },
      };
      persistPresets([entry, ...savedPresets].slice(0, 8));
      toast({ tone: "success", title: `已保存筛选预设「${entry.name}」`, durationMs: 2200 });
    },
    [persistPresets, savedPresets, toast],
  );

  const deletePreset = useCallback(
    (id: string) => persistPresets(savedPresets.filter((p) => p.id !== id)),
    [persistPresets, savedPresets],
  );

  /* ------------------------------------------------------ filter actions */

  const patchThresholds = useCallback((patch: Partial<ThresholdState>) => {
    setForm((prev) => ({ ...prev, ...patch }));
    setApplied((prev) => ({ ...prev, ...patch }));
  }, []);

  const applyPreset = useCallback(
    (thresholds: ThresholdState) => {
      const normalized = normalizeThresholds(thresholds);
      setForm((prev) => ({ ...prev, ...normalized }));
      setApplied((prev) => ({ ...prev, ...normalized }));
    },
    [],
  );

  const toggleColumnSort = useCallback((col: string) => {
    setForm((prev) => {
      const sortDesc =
        prev.sort_by === col
          ? !prev.sort_desc
          : col === "risk_score" || col === "pe_ratio" || col === "pb_ratio"
            ? false
            : true;
      setApplied((ap) => ({ ...ap, sort_by: col, sort_desc: sortDesc }));
      return { ...prev, sort_by: col, sort_desc: sortDesc };
    });
  }, []);

  const handleSortFieldChange = useCallback(
    (nextField: string) => {
      const sortDesc =
        nextField === "risk_score" || nextField === "pe_ratio" || nextField === "pb_ratio" ? false : true;
      patchThresholds({ sort_by: nextField, sort_desc: sortDesc });
    },
    [patchThresholds],
  );

  const selectPool = useCallback(
    (poolId: string) => {
      if (poolKind(poolId) === "market") lastMarketPoolRef.current = poolId;
      const next: FormState = { ...formRef.current, pool: poolId };
      setForm(next);
      setApplied((prev) => ({ ...prev, pool: poolId }));
      void scan(next, true);
    },
    [scan],
  );

  const selectMarket = useCallback(
    (groupId: MarketGroupId) => {
      const pools = poolsOfGroup(markets, groupId);
      const group = MARKET_GROUPS.find((g) => g.id === groupId);
      const target =
        pools.find((p) => p.id.toUpperCase() === (group?.defaultPool || "").toUpperCase()) || pools[0];
      selectPool(target?.id || group?.defaultPool || "US");
    },
    [markets, selectPool],
  );

  const selectTheme = useCallback(
    (themeId: string) => {
      if (!themeId) {
        selectPool(lastMarketPoolRef.current || DEFAULT_FORM.pool);
        return;
      }
      selectPool(themeId);
    },
    [selectPool],
  );

  const resetFilters = useCallback(() => {
    setForm((prev) => ({ ...prev, ...DEFAULT_THRESHOLDS }));
    setApplied((prev) => ({ ...prev, ...DEFAULT_THRESHOLDS }));
    setSearch("");
    setTab("filtered");
  }, []);

  const refresh = useCallback(() => {
    void scan(formRef.current, true);
  }, [scan]);

  /* ------------------------------------------------------- client filter */

  const clientEval = useMemo(() => {
    if (result.state !== "ready") {
      return { matched: [] as ScreenerItem[], excluded: {} as Record<string, number>, nearMisses: [] };
    }
    const all = result.data.all_items;
    if (Array.isArray(all) && all.length > 0) {
      return evaluateClientFilters(all, applied);
    }
    return {
      matched: result.data.items || [],
      excluded: result.data.excluded || {},
      nearMisses: result.data.near_misses || [],
    };
  }, [result, applied]);

  const orderedItems = useMemo(
    () => sortItems(clientEval.matched, applied.sort_by, applied.sort_desc),
    [clientEval.matched, applied.sort_by, applied.sort_desc],
  );

  const watchCount = useMemo(
    () => orderedItems.filter((item) => watchSet.has(item.symbol.toUpperCase())).length,
    [orderedItems, watchSet],
  );

  const tabItems = useMemo(() => {
    let items = orderedItems;
    if (tab === "watch") items = items.filter((item) => watchSet.has(item.symbol.toUpperCase()));
    const q = search.trim().toLowerCase();
    if (q) {
      items = items.filter(
        (item) =>
          item.symbol.toLowerCase().includes(q) || (item.name || "").toLowerCase().includes(q),
      );
    }
    return items;
  }, [orderedItems, tab, watchSet, search]);

  const totalPages = Math.max(1, Math.ceil(tabItems.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedItems = useMemo(
    () => tabItems.slice((safePage - 1) * pageSize, safePage * pageSize),
    [tabItems, safePage, pageSize],
  );

  useEffect(() => {
    setPage(1);
  }, [
    tab,
    search,
    applied.sort_by,
    applied.sort_desc,
    applied.pool,
    applied.complete_analysis_only,
  ]);

  /* ----------------------------------------------------------- selection */

  const allItems = useMemo(() => {
    if (result.state !== "ready") return [] as ScreenerItem[];
    const all = result.data.all_items;
    return Array.isArray(all) && all.length > 0 ? all : result.data.items || [];
  }, [result]);

  const selectedItem = useMemo(() => {
    if (!selectedSymbol) return null;
    const target = selectedSymbol.toUpperCase();
    return allItems.find((item) => item.symbol.toUpperCase() === target) || null;
  }, [allItems, selectedSymbol]);

  useEffect(() => {
    if (tabItems.length === 0) return;
    const has =
      selectedSymbol !== null &&
      tabItems.some((item) => item.symbol.toUpperCase() === selectedSymbol.toUpperCase());
    if (!has) setSelectedSymbol(tabItems[0].symbol);
  }, [tabItems, selectedSymbol]);

  /* --------------------------------------------------------------- stats */

  const isWatchPool = isWatchlistPool(form.pool);

  const analysisCoverage = useMemo<ScreenerAnalysisCoverage | null>(() => {
    if (result.state !== "ready") return null;
    const raw = result.data.analysis_coverage ?? null;
    // 若当前是自选池或后端返回的总数与实际条目数不一致（例如公开边缘快照沿用了 US 21 只池的元数据），
    // 按当前实际标的列表实时重算完整度，绝不用全市场股池数字冒充自选统计。
    const mismatched =
      isWatchPool ||
      (raw !== null &&
        typeof raw.total_evaluated === "number" &&
        raw.total_evaluated !== allItems.length);
    if (!mismatched) return raw;
    if (allItems.length === 0) {
      return {
        total_evaluated: 0,
        complete_count: 0,
        partial_count: 0,
        financial_complete_count: 0,
        financial_partial_count: 0,
        financial_na_count: 0,
        gap_counts: {},
        gap_labels_zh: raw?.gap_labels_zh || {},
        definition_zh: raw?.definition_zh || "按当前自选池实际标的统计分析完整度。",
      };
    }

    let completeCount = 0;
    let partialCount = 0;
    let finComplete = 0;
    let finPartial = 0;
    let finNa = 0;
    const gapCounts: Record<string, number> = {};

    for (const item of allItems) {
      const finStatus = String(item.financial_coverage_status || "").toUpperCase();
      if (item.valuation_applicable === false || finStatus === "NOT_APPLICABLE") {
        finNa += 1;
      } else if (finStatus === "COMPLETE") {
        finComplete += 1;
      } else if (finStatus === "PARTIAL") {
        finPartial += 1;
      }
      const status = String(item.analysis_status || "").toUpperCase();
      const hasRiskGaps = Array.isArray(item.risk_unavailable_inputs) && item.risk_unavailable_inputs.length > 0;
      const isComplete = status === "COMPLETE" || (status === "" && !hasRiskGaps && finStatus !== "PARTIAL");
      if (isComplete) {
        completeCount += 1;
      } else {
        partialCount += 1;
      }
      if (Array.isArray(item.risk_unavailable_inputs)) {
        for (const k of item.risk_unavailable_inputs) {
          gapCounts[k] = (gapCounts[k] || 0) + 1;
        }
      }
      if (Array.isArray(item.investment_unavailable_inputs)) {
        for (const k of item.investment_unavailable_inputs) {
          gapCounts[k] = (gapCounts[k] || 0) + 1;
        }
      }
    }

    return {
      total_evaluated: allItems.length,
      complete_count: completeCount,
      partial_count: partialCount,
      financial_complete_count: finComplete,
      financial_partial_count: finPartial,
      financial_na_count: finNa,
      gap_counts: gapCounts,
      gap_labels_zh: raw?.gap_labels_zh || {},
      definition_zh: raw?.definition_zh || "按当前自选池实际标的统计分析完整度。",
    };
  }, [result, isWatchPool, allItems]);

  const stats = useMemo(() => {
    const usable = tabItems.filter((item) => item.score_status !== "UNAVAILABLE");
    const ready = result.state === "ready" ? result.data : null;
    const trueWatchTotal =
      form.pool === "watchlist:all"
        ? canAccessPrivate
          ? (universe?.watchlist_total ?? Math.max(watchSet.size, allItems.length))
          : watchSet.size
        : null;
    const totalScanned = isWatchPool
      ? (trueWatchTotal ?? allItems.length)
      : (ready?.total_scanned ?? null);
    const evaluated = isWatchPool ? allItems.length : (ready?.evaluated_count ?? null);
    const failed = isWatchPool
      ? (!canAccessPrivate ? 0 : (ready?.failed_count ?? 0))
      : (ready?.failed_count ?? null);
    return {
      matched: clientEval.matched.length,
      shown: tabItems.length,
      totalScanned,
      evaluated,
      failed,
      avgChange: averageOf(
        tabItems.map((item) => (item.price && item.price > 0 ? item.change_percent : null)),
      ),
      avgComposite: averageOf(usable.map((item) => item.composite_score)),
      quality: Array.from(
        new Set(tabItems.map((item) => item.price_quality).filter((q): q is string => Boolean(q))),
      ),
    };
  }, [
    tabItems,
    clientEval.matched.length,
    result,
    isWatchPool,
    form.pool,
    canAccessPrivate,
    universe?.watchlist_total,
    watchSet.size,
    allItems.length,
  ]);

  const excludedRows = useMemo(
    () =>
      Object.entries(clientEval.excluded)
        .filter(([, v]) => v > 0)
        .map(([key, count]) => ({ key, label: EXCLUDED_LABEL[key] || key, count })),
    [clientEval.excluded],
  );

  const activeFilterSummary = useMemo(() => {
    const parts: string[] = [];
    if (applied.min_composite_score) parts.push(`综合 ≥ ${applied.min_composite_score}`);
    if (applied.min_investment_score) parts.push(`价值 ≥ ${applied.min_investment_score}`);
    if (applied.min_timing_score) parts.push(`时机 ≥ ${applied.min_timing_score}`);
    if (applied.max_risk_score) parts.push(`风险 ≤ ${applied.max_risk_score}`);
    if (applied.max_pe) parts.push(`PE ≤ ${applied.max_pe}`);
    if (applied.max_pb) parts.push(`PB ≤ ${applied.max_pb}`);
    if (applied.complete_analysis_only) parts.push("仅完整分析");
    return parts.length ? parts.join(" · ") : "无门槛（全量横截面）";
  }, [applied]);

  const activePoolLabel = useMemo(() => {
    const pool = form.pool;
    const key = pool.toLowerCase();
    const spec = [...markets, ...themes, ...watchlistGroups].find((p) => p.id.toLowerCase() === key);
    if (spec?.label_zh) return spec.label_zh;
    if (pool === "watchlist:all") {
      if (!canAccessPrivate) return `本地自选池（${watchSet.size} 只）`;
      return `全部自选池（${universe?.watchlist_total ?? watchSet.size} 只）`;
    }
    if (result.state === "ready" && result.data.pool?.label_zh) return result.data.pool.label_zh;
    return pool;
  }, [form.pool, markets, themes, watchlistGroups, canAccessPrivate, watchSet.size, universe?.watchlist_total, result]);

  const formulaText =
    (result.state === "ready" && result.data.score_formula?.description_zh) ||
    "综合分 = (投资价值 × 权重 + 交易时机 × 权重) × 风险折算系数；扫描完成后显示当次精确口径。";

  return {
    // data
    universe,
    universeLoading: universeRes.loading,
    universeError: universeRes.errorMessage,
    reloadUniverse: universeRes.refetch,
    markets,
    themes,
    watchlistGroups,
    capabilities,
    result,
    busy,
    stats,
    analysisCoverage,
    excludedRows,
    nearMisses: clientEval.nearMisses,
    activeFilterSummary,
    formulaText,
    activePoolLabel,
    // filters
    form,
    applied,
    patchThresholds,
    applyPreset,
    resetFilters,
    handleSortFieldChange,
    toggleColumnSort,
    selectPool,
    selectMarket,
    selectTheme,
    // results
    orderedItems,
    tabItems,
    pagedItems,
    watchCount,
    totalPages,
    page: safePage,
    setPage,
    pageSize,
    setPageSize,
    tab,
    setTab,
    search,
    setSearch,
    // selection
    selectedSymbol,
    setSelectedSymbol,
    selectedItem,
    // watchlist
    watchSet,
    watchlistError,
    watchBusySym,
    toggleWatch,
    canAccessPrivate,
    // presets
    savedPresets,
    savePreset,
    deletePreset,
    // layout
    panelOpen,
    setPanelOpen,
    advancedOpen,
    setAdvancedOpen,
    refresh,
  };
}

export type ScreenerData = ReturnType<typeof useScreenerData>;
