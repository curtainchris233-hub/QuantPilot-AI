"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ApiError,
  addWatchlistItem,
  cancelLocalJob,
  fetchLocalJob,
  fetchScreener,
  fetchScreenerUniverse,
  fetchWatchlist,
  removeWatchlistItem,
  submitLocalJob,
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
  ASYNC_SCAN_THRESHOLD,
  MARKET_GROUPS,
  SAVED_PRESETS_KEY,
  averageOf,
  buildEmptyWatchlistResult,
  buildFilters,
  estimateScreenerSymbolCount,
  evaluateClientFilters,
  isScreenerResult,
  isWatchlistPool,
  normalizeThresholds,
  poolKind,
  poolsOfGroup,
  scanStageLabel,
  sortItems,
  type FormState,
  type LoadState,
  type MarketGroupId,
  type SavedPreset,
  type ScreenerScanProgress,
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
  const identityScanKeyRef = useRef<string | null>(null);

  const initialPool = MARKET_TAB_TO_POOL[marketTab] || DEFAULT_FORM.pool;
  const [form, setForm] = useState<FormState>(() => ({ ...DEFAULT_FORM, pool: initialPool }));
  const [applied, setApplied] = useState<FormState>(() => ({ ...DEFAULT_FORM, pool: initialPool }));
  const [result, setResult] = useState<LoadState>({ state: "idle" });
  const [busy, setBusy] = useState(false);
  const [scanProgress, setScanProgress] = useState<ScreenerScanProgress | null>(null);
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
  const activeScanJobRef = useRef<string | null>(null);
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
    if (!viewerReady) return;
    if (canAccessPrivate && isWatchlistPool(next.pool) && universeRes.loading) {
      setResult((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
      return;
    }
    if (
      canAccessPrivate &&
      isWatchlistPool(next.pool) &&
      universeRes.errorMessage &&
      typeof universe?.watchlist_total !== "number"
    ) {
      setBusy(false);
      setResult({
        state: "error",
        error: "自选池目录暂不可用，无法确认全量扫描范围；系统不会退化为只扫描部分标的。",
        code: "WATCHLIST_CATALOG_UNAVAILABLE",
      });
      return;
    }
    const current = resultRef.current;
    const loadedPool = current.state === "ready" ? current.data.pool?.id || "" : "";
    const hasAll = current.state === "ready" && Array.isArray(current.data.all_items) && current.data.all_items.length > 0;
    if (!force && current.state === "ready" && loadedPool.toLowerCase() === next.pool.toLowerCase() && hasAll) {
      return;
    }

    const previousJobId = activeScanJobRef.current;
    if (previousJobId) {
      activeScanJobRef.current = null;
      setScanProgress(null);
      void cancelLocalJob(previousJobId).catch(() => {
        /* 旧任务可能刚好完成；切换当前请求无需把内部竞态暴露给用户。 */
      });
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setResult((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      const localWatchlistSymbols =
        !canAccessPrivate && next.pool === "watchlist:all" ? readVisitorWatchlist() : null;
      // 自选池为空：不发起扫描，也不让后端回退到系统目录或其他股票池。
      const watchlistEmpty =
        next.pool === "watchlist:all" &&
        (localWatchlistSymbols !== null
          ? localWatchlistSymbols.length === 0
          : (universe?.watchlist_total ?? watchSet.size) === 0);
      if (watchlistEmpty) {
        const emptyFilters = buildFilters(next);
        const emptyLabel =
          [...markets, ...themes, ...watchlistGroups].find(
            (p) => p.id.toLowerCase() === next.pool.toLowerCase(),
          )?.label_zh ||
          (next.pool === "watchlist:all" ? "我的自选" : "自选池");
        setResult({
          state: "ready",
          data: buildEmptyWatchlistResult({
            filters: emptyFilters,
            poolId: next.pool,
            labelZh: emptyLabel,
          }),
        });
        setBusy(false);
        setScanProgress(null);
        return;
      }
      const filtersPayload =
        localWatchlistSymbols !== null
          ? ({ ...buildFilters(next), symbols: localWatchlistSymbols } as Parameters<typeof fetchScreener>[0])
          : buildFilters(next);

      const estimatedSymbols = estimateScreenerSymbolCount({
        poolId: next.pool,
        localWatchlistSymbols,
        watchlistTotal:
          next.pool === "watchlist:all"
            ? (universe?.watchlist_total ?? watchSet.size)
            : null,
        pools: [...markets, ...themes, ...watchlistGroups],
      });
      const shouldUseAsync = estimatedSymbols > ASYNC_SCAN_THRESHOLD;

      if (shouldUseAsync) {
        const created = await submitLocalJob(
          {
            job_type: "screener_scan",
            payload: filtersPayload as unknown as Record<string, unknown>,
          },
          { signal: controller.signal },
        );
        if (controller.signal.aborted) return;
        activeScanJobRef.current = created.job_id;
        setScanProgress({
          jobId: created.job_id,
          status: created.status === "QUEUED" ? "QUEUED" : "RUNNING",
          stage: created.stage,
          done: created.progress_done,
          total: created.progress_total,
        });

        let job = created;
        while (job.status === "QUEUED" || job.status === "RUNNING") {
          await new Promise((resolve) => window.setTimeout(resolve, 700));
          if (controller.signal.aborted) return;
          job = await fetchLocalJob(job.job_id, { signal: controller.signal });
          setScanProgress({
            jobId: job.job_id,
            status: job.status === "QUEUED" ? "QUEUED" : "RUNNING",
            stage: job.stage,
            done: job.progress_done,
            total: job.progress_total,
          });
        }

        activeScanJobRef.current = null;
        setScanProgress(null);
        if (job.status !== "SUCCEEDED") {
          setResult({
            state: "error",
            error:
              job.status === "CANCELLED"
                ? "后台扫描已取消，未写入不完整结果。"
                : (job.error_message || "后台扫描失败，未写入不完整结果。"),
            code: job.error_code || `SCAN_${job.status}`,
          });
          return;
        }
        if (!isScreenerResult(job.result)) {
          setResult({
            state: "error",
            error: "后台任务已完成，但返回结果缺少完整评分数据。",
            code: "INVALID_SCREEN_RESULT",
          });
          return;
        }
        setResult({ state: "ready", data: job.result });
        toast({
          tone: "success",
          title: `股票池扫描完成：${job.result.evaluated_count} / ${job.result.total_scanned} 只`,
          durationMs: 2600,
        });
        return;
      }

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
      if (!controller.signal.aborted) {
        setScanProgress(null);
        setBusy(false);
      }
    }
  }, [
    canAccessPrivate,
    markets,
    themes,
    toast,
    universe?.watchlist_total,
    universeRes.errorMessage,
    universeRes.loading,
    viewerReady,
    watchSet.size,
    watchlistGroups,
  ]);

  const scanRef = useRef(scan);
  scanRef.current = scan;

  useEffect(() => {
    if (!viewerReady) return;
    const currentPool = form.pool;
    if (canAccessPrivate && isWatchlistPool(currentPool) && universeRes.loading) return;
    const catalogKey =
      canAccessPrivate && isWatchlistPool(currentPool)
        ? `${universe?.watchlist_total ?? "unavailable"}:${watchlistGroups.length}`
        : "not-required";
    const identityKey = `${accessTier}:${canAccessPrivate ? "private" : "public"}:${currentPool}:${catalogKey}`;
    if (identityScanKeyRef.current === identityKey) return;
    identityScanKeyRef.current = identityKey;
    abortRef.current?.abort();
    void scanRef.current(formRef.current, true);
    // 股票池目录加载完成会改动 universeRes.loading 等依赖。React strict mode
    // 也会对 effect 做一次“预演卸载”。这里若返回中断函数，会把尚未完成的
    // 首次扫描中止，而第二次 setup 又因 identityKey 未变直接跳过，页面将
    // 永久停在“正在扫描”。真正切换股票池时 scan() 会先中断旧请求并提交新
    // 扫描；因此这里的 effect 清理不再负责中断网络请求。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    viewerReady,
    accessTier,
    canAccessPrivate,
    form.pool,
    universeRes.loading,
    universe?.watchlist_total,
    watchlistGroups.length,
  ]);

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

  const cancelScan = useCallback(async () => {
    const jobId = activeScanJobRef.current;
    if (!jobId) return;
    try {
      await cancelLocalJob(jobId);
      activeScanJobRef.current = null;
      abortRef.current?.abort();
      setScanProgress(null);
      setBusy(false);
      setResult({
        state: "error",
        error: "股票池扫描已取消，旧股票池结果不会冒充本次扫描结果。",
        code: "SCAN_CANCELLED",
      });
      toast({
        tone: "info",
        title: "已取消股票池扫描",
        description: "后台任务已停止，未写入不完整结果。",
        durationMs: 2400,
      });
    } catch (error) {
      toast({
        tone: "danger",
        title: "取消请求未生效",
        description: (error as ApiError)?.message || "后台任务可能仍在运行，请稍后重试。",
      });
    }
  }, [toast]);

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
    scanProgress,
    cancelScan,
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
