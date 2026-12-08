"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  addSymbolToWatchlistGroup,
  addWatchlistItem,
  createWatchlistGroup,
  deleteWatchlistGroup,
  fetchActiveSignals,
  fetchBars,
  fetchBatchQuotes,
  fetchDailyBrief,
  fetchMacroRates,
  fetchMarketRegime,
  fetchPortfolio,
  fetchRiskPolicy,
  fetchTradeJournal,
  fetchWatchlist,
  fetchWatchlistGroups,
  fetchWorkbenchPulse,
  importWatchlistCatalog,
  removeSymbolFromWatchlistGroup,
  removeWatchlistItem,
  type ActiveSignals,
  type Bar,
  type DailyBrief,
  type MacroRatesResponse,
  type MarketRegimeResponse,
  type MarketSession,
  type Portfolio,
  type Quote,
  type RiskPolicyData,
  type SignalItem,
  type TradeJournalResponse,
  type WatchlistGroup,
  type WatchlistQuote,
  type WorkbenchPulse,
} from "@/lib/api";
import { useToast } from "@/components/motion";
import {
  VISITOR_WATCHLIST_UPDATED_EVENT,
  readVisitorWatchlist,
  writeVisitorWatchlist,
} from "@/lib/byokVault";
import {
  inferCurrencyFromSymbol,
  normalizeSymbolInput,
  readSavedBaseCurrency,
  saveBaseCurrency,
  type DisplayCurrency,
} from "@/lib/format";
import {
  mergeBackendAndClientSessionClocks,
  type MarketSessionClock,
} from "@/lib/marketSession";
import { useMarketTab } from "@/lib/marketPulse";
import { usePreferences } from "@/lib/preferences";
import { useQuoteStream } from "@/lib/useQuoteStream";
import { useViewer } from "@/lib/viewer";
import { fmtNumber, fmtPct, fmtPrivateMoney, type PillTone } from "@/components/ui";
import {
  normSymbol,
  type LoadState,
  type OppFilterTab,
  type OverviewMarketTab,
  type RefreshRhythm,
} from "./workbenchHelpers";

/**
 * Normalises a pulse payload so a partial/degraded response can never crash the
 * workbench. Missing sections stay empty and every panel renders its own
 * "unavailable" state instead of inventing numbers.
 */
function normalizePulse(raw: WorkbenchPulse | null | undefined): WorkbenchPulse {
  const safe = (raw || {}) as Partial<WorkbenchPulse>;
  const markets = (safe.markets || {}) as Partial<WorkbenchPulse["markets"]>;
  const watchlist = (safe.watchlist || {}) as Partial<WorkbenchPulse["watchlist"]>;
  const earnings = (safe.earnings_radar || {}) as Partial<WorkbenchPulse["earnings_radar"]>;
  return {
    as_of: safe.as_of || "",
    cache_hit: Boolean(safe.cache_hit),
    sessions: Array.isArray(safe.sessions) ? safe.sessions : [],
    all_sessions: Array.isArray(safe.all_sessions) ? safe.all_sessions : undefined,
    vix_available: Boolean(safe.vix_available),
    vix_level: typeof safe.vix_level === "number" ? safe.vix_level : null,
    market_regime: safe.market_regime ?? null,
    markets: {
      us: Array.isArray(markets.us) ? markets.us : [],
      hk: Array.isArray(markets.hk) ? markets.hk : [],
      cn: Array.isArray(markets.cn) ? markets.cn : [],
      macro: Array.isArray(markets.macro) ? markets.macro : [],
    },
    crypto_pulse: Array.isArray(safe.crypto_pulse) ? safe.crypto_pulse : [],
    watchlist: {
      items: Array.isArray(watchlist.items) ? watchlist.items : [],
      count: typeof watchlist.count === "number" ? watchlist.count : 0,
      total_count:
        typeof watchlist.total_count === "number"
          ? watchlist.total_count
          : typeof watchlist.count === "number"
            ? watchlist.count
            : 0,
      loaded_count:
        typeof watchlist.loaded_count === "number"
          ? watchlist.loaded_count
          : Array.isArray(watchlist.items)
            ? watchlist.items.length
            : 0,
      next_offset:
        typeof watchlist.next_offset === "number"
          ? watchlist.next_offset
          : Array.isArray(watchlist.items)
            ? watchlist.items.length
            : 0,
      has_more: Boolean(watchlist.has_more),
      pending_count: typeof watchlist.pending_count === "number" ? watchlist.pending_count : undefined,
      persisted: Boolean(watchlist.persisted),
      updated_at: watchlist.updated_at ?? null,
    },
    movers: Array.isArray(safe.movers) ? safe.movers : [],
    earnings_radar: {
      upcoming: Array.isArray(earnings.upcoming) ? earnings.upcoming : [],
      undisclosed_symbols: Array.isArray(earnings.undisclosed_symbols) ? earnings.undisclosed_symbols : [],
      undisclosed_count: typeof earnings.undisclosed_count === "number" ? earnings.undisclosed_count : 0,
    },
  };
}

export function useWorkbenchState() {
  const { ready: viewerReady, canAccessPrivate, isVisitor } = useViewer();
  const [pulse, setPulse] = useState<LoadState<WorkbenchPulse>>({ state: "loading" });
  const [signals, setSignals] = useState<LoadState<ActiveSignals>>({ state: "loading" });
  const [brief, setBrief] = useState<LoadState<DailyBrief>>({ state: "loading" });
  const [portfolio, setPortfolio] = useState<LoadState<Portfolio>>({ state: "loading" });
  const [journal, setJournal] = useState<TradeJournalResponse | null>(null);
  const [policy, setPolicy] = useState<RiskPolicyData | null>(null);
  const [bars, setBars] = useState<Record<string, LoadState<Bar[]>>>({});

  // Market selection is shared with the global top bar (single source of truth).
  const { marketTab, setMarketTab } = useMarketTab();
  const [oppTab, setOppTab] = useState<OppFilterTab>("all");
  const [baseCurrency, setBaseCurrency] = useState<DisplayCurrency>("CNY");
  const baseCurrencyRef = useRef<DisplayCurrency>("CNY");
  const [rhythm, setRhythm] = useState<RefreshRhythm>(60);
  const [countdownResetNonce, setCountdownResetNonce] = useState<number>(0);
  const [refreshTick, setRefreshTick] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [generatingBrief, setGeneratingBrief] = useState(false);

  const [newWatchSym, setNewWatchSym] = useState("");
  const [watchBusy, setWatchBusy] = useState(false);
  const [watchErr, setWatchErr] = useState<string | null>(null);
  const [activePlan, setActivePlan] = useState<SignalItem | null>(null);

  const [macroRates, setMacroRates] = useState<MacroRatesResponse | null>(null);
  const [marketRegime, setMarketRegime] = useState<MarketRegimeResponse | null>(null);

  const [watchGroups, setWatchGroups] = useState<WatchlistGroup[]>([]);
  const [activeGroupId, setActiveGroupId] = useState<string>("all");
  const [showAllGroups, setShowAllGroups] = useState(false);
  const [watchSearch, setWatchSearch] = useState("");
  const [watchVisibleCount, setWatchVisibleCount] = useState(40);
  const [hydratedWatchItems, setHydratedWatchItems] = useState<WatchlistQuote[]>([]);
  const [watchlistHydrating, setWatchlistHydrating] = useState(false);
  const [watchlistHydrateError, setWatchlistHydrateError] = useState<string | null>(null);
  const [watchlistHydrateNonce, setWatchlistHydrateNonce] = useState(0);
  const [deferredQuotes, setDeferredQuotes] = useState<Record<string, Quote>>({});
  const [loadingGroupQuotes, setLoadingGroupQuotes] = useState(false);
  const [importingCatalog, setImportingCatalog] = useState(false);
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [groupToDelete, setGroupToDelete] = useState<WatchlistGroup | null>(null);
  const [deletingGroupBusy, setDeletingGroupBusy] = useState(false);
  const [localWatchSymbols, setLocalWatchSymbols] = useState<string[]>([]);
  const [visitorWatchTab, setVisitorWatchTab] = useState<"core" | "local">("core");

  const [clockTick, setClockTick] = useState(0);

  const { toast } = useToast();
  const barsLoadedRef = useRef<Set<string>>(new Set());
  const deferredAttemptedRef = useRef<Set<string>>(new Set());
  const watchInputRef = useRef<HTMLInputElement | null>(null);

  const loadPulse = useCallback(async (force = false) => {
    setPulse((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      setPulse({ state: "ready", data: normalizePulse(await fetchWorkbenchPulse(force)) });
    } catch (e) {
      const err = e as ApiError;
      setPulse((prev) =>
        prev.state === "ready"
          ? prev
          : { state: "error", error: err?.message || "获取跨市场脉搏失败", code: err?.code },
      );
    }
  }, []);

  const loadPublicMacroAndRegime = useCallback(() => {
    fetchMacroRates(false)
      .then((res) => setMacroRates(res))
      .catch(() => {});
    fetchMarketRegime(false)
      .then((res) => setMarketRegime(res))
      .catch(() => {});
  }, []);

  const signalWarmupRetryRef = useRef(0);
  const loadSignals = useCallback(async (nonblocking = true) => {
    setSignals((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      const data = await fetchActiveSignals(nonblocking);
      setSignals({ state: "ready", data });
      // 预热进行中：先展示已就绪的标的，几秒后自动补齐；最多重试 6 次。
      const pending = data.cache?.pending_count ?? 0;
      if (pending > 0 && signalWarmupRetryRef.current < 6) {
        signalWarmupRetryRef.current += 1;
        window.setTimeout(() => {
          void loadSignals(true);
        }, 4_000);
      } else if (pending === 0) {
        signalWarmupRetryRef.current = 0;
      }
    } catch (e) {
      const err = e as ApiError;
      setSignals((prev) =>
        prev.state === "ready"
          ? prev
          : { state: "error", error: err?.message || "获取量化信号失败", code: err?.code },
      );
    }
  }, []);

  const loadBrief = useCallback(
    async (force = false) => {
      if (force) setGeneratingBrief(true);
      else setBrief((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
      try {
        const data = await fetchDailyBrief(force);
        setBrief({ state: "ready", data });
        if (force) {
          toast({
            tone: "success",
            title: "站内投研晨报已更新",
            description: data.date
              ? `基线日期 ${data.date}（仅站内生成更新，未触发外部邮件投递）。`
              : "已按最新行情在站内重新生成。",
            action: { label: "查看完整晨报 →", href: "/signals?tab=brief" },
          });
        }
      } catch (e) {
        const err = e as ApiError;
        if (force) {
          toast({
            tone: "danger",
            title: "生成站内晨报失败",
            description: err?.message || "请稍后重试。",
          });
        } else {
          setBrief({ state: "error", error: err?.message || "获取投研晨报失败", code: err?.code });
        }
      } finally {
        setGeneratingBrief(false);
      }
    },
    [toast],
  );

  const loadPortfolio = useCallback(async (ccyOverride?: DisplayCurrency) => {
    const targetCcy = ccyOverride ?? baseCurrencyRef.current;
    setPortfolio((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    try {
      setPortfolio({ state: "ready", data: await fetchPortfolio(targetCcy) });
    } catch (e) {
      const err = e as ApiError;
      setPortfolio((prev) =>
        prev.state === "ready"
          ? prev
          : { state: "error", error: err?.message || "读取模拟账户失败", code: err?.code },
      );
    }
  }, []);

  const loadPrivateTradingMeta = useCallback(async (ccyOverride?: DisplayCurrency) => {
    const targetCcy = ccyOverride ?? baseCurrencyRef.current;
    fetchTradeJournal({ limit: 80, base_currency: targetCcy })
      .then((res) => setJournal(res))
      .catch(() => {});
    fetchRiskPolicy()
      .then((res) => setPolicy(res))
      .catch(() => {});
    fetchWatchlistGroups()
      .then((res) => setWatchGroups(res.groups || []))
      .catch(() => {});
  }, []);

  const handleBaseCurrencyChange = useCallback(
    (next: DisplayCurrency) => {
      baseCurrencyRef.current = next;
      saveBaseCurrency(next);
      setBaseCurrency(next);
      if (canAccessPrivate) {
        void loadPortfolio(next);
        fetchTradeJournal({ limit: 80, base_currency: next })
          .then((res) => setJournal(res))
          .catch(() => {});
      }
    },
    [canAccessPrivate, loadPortfolio],
  );

  const loadBarsFor = useCallback(async (symbols: string[]) => {
    const targets = Array.from(new Set(symbols.map(normSymbol).filter((s) => s && !s.startsWith("^"))));
    if (!targets.length) return;
    await Promise.all(
      targets.map(async (symbol) => {
        try {
          const data = await fetchBars(symbol, "3mo");
          setBars((prev) => ({
            ...prev,
            [symbol]: { state: "ready", data: Array.isArray(data) ? data : [] },
          }));
        } catch {
          setBars((prev) => ({
            ...prev,
            [symbol]: { state: "error", error: "走势暂不可用" },
          }));
        }
      }),
    );
  }, []);

  useEffect(() => {
    const saved = readSavedBaseCurrency("CNY");
    baseCurrencyRef.current = saved;
    if (saved !== "CNY") setBaseCurrency(saved);
    setLocalWatchSymbols(readVisitorWatchlist());
    const syncVisitorWatchlist = () => setLocalWatchSymbols(readVisitorWatchlist());
    window.addEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncVisitorWatchlist);
    void loadPulse(false);
    loadPublicMacroAndRegime();
    return () => {
      window.removeEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncVisitorWatchlist);
    };
  }, [loadPulse, loadPublicMacroAndRegime]);

  useEffect(() => {
    if (!viewerReady) return;
    if (!canAccessPrivate) {
      setOppTab("watch");
      return;
    }
    const saved = baseCurrencyRef.current;
    void loadSignals();
    void loadBrief(false);
    void loadPortfolio(saved);
    void loadPrivateTradingMeta(saved);
  }, [viewerReady, canAccessPrivate, loadSignals, loadBrief, loadPortfolio, loadPrivateTradingMeta]);

  useEffect(() => {
    setClockTick(1);
    const id = window.setInterval(() => {
      setClockTick((t) => t + 1);
    }, 30_000);
    return () => window.clearInterval(id);
  }, []);

  const handleAutoPulseTick = useCallback(() => {
    // Non-blocking background refresh: reuse backend quote cache (refresh=false)
    // so the 60s rhythm never forces cache bypass or triggers full-page reload states.
    void loadPulse(false);
  }, [loadPulse]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    barsLoadedRef.current.clear();
    deferredAttemptedRef.current.clear();
    setRefreshTick((t) => t + 1);
    loadPublicMacroAndRegime();
    if (canAccessPrivate) {
      await Promise.all([
        loadPulse(true),
        loadSignals(),
        loadBrief(false),
        loadPortfolio(),
        loadPrivateTradingMeta(),
      ]);
    } else {
      await loadPulse(true);
    }
    setCountdownResetNonce((n) => n + 1);
    setRefreshing(false);
  }, [
    canAccessPrivate,
    loadPublicMacroAndRegime,
    loadPulse,
    loadSignals,
    loadBrief,
    loadPortfolio,
    loadPrivateTradingMeta,
  ]);

  const loadDeferredQuotes = useCallback(async (symbols: string[], force = false) => {
    const clean = Array.from(
      new Set(
        symbols
          .map((s) => s.trim().toUpperCase())
          .filter((s) => s && (force || !deferredAttemptedRef.current.has(s))),
      ),
    ).slice(0, 30);
    if (!clean.length) return;
    clean.forEach((s) => deferredAttemptedRef.current.add(s));
    setLoadingGroupQuotes(true);
    try {
      const res = await fetchBatchQuotes(clean);
      if (Array.isArray(res) && res.length > 0) {
        setDeferredQuotes((prev) => {
          const next = { ...prev };
          for (const q of res) {
            const key = (q?.symbol || "").trim().toUpperCase();
            if (key) next[key] = q;
          }
          return next;
        });
      }
    } catch {
      // Keep UI calm; user can manually click 刷新本组行情 to retry
    } finally {
      setLoadingGroupQuotes(false);
    }
  }, []);

  useEffect(() => {
    if (!canAccessPrivate && localWatchSymbols.length > 0) {
      void loadDeferredQuotes(localWatchSymbols.slice(0, 20), false);
    }
  }, [canAccessPrivate, localWatchSymbols, loadDeferredQuotes]);

  const handleImportCatalog = useCallback(async () => {
    if (!canAccessPrivate || importingCatalog) return;
    setImportingCatalog(true);
    setWatchErr(null);
    try {
      const res = await importWatchlistCatalog();
      deferredAttemptedRef.current.clear();
      if (res.groups?.groups) {
        setWatchGroups(res.groups.groups);
      } else {
        fetchWatchlistGroups()
          .then((g) => setWatchGroups(g.groups || []))
          .catch(() => {});
      }
      await loadPulse(true);
      // 真实计数才写进提示：接口没返回总数时不编一个 708/19，只说本次新增多少。
      const totalItems = res.watchlist?.count ?? res.watchlist?.items?.length ?? null;
      const totalGroups = res.groups?.groups?.length ?? null;
      const scopeText =
        totalItems !== null && totalGroups !== null
          ? `，当前共 ${totalItems} 只标的 · ${totalGroups} 个分组`
          : "";
      toast({
        tone: "success",
        title: `已补齐长桥自选清单${scopeText}`,
        description: `本次新增 ${res.added_symbols} 只股票与 ${res.added_groups} 个分组，原有个人自选已保留。`,
        durationMs: 4200,
      });
    } catch (err) {
      const msg = (err as ApiError)?.message || "导入长桥自选清单失败";
      setWatchErr(msg);
      toast({ tone: "danger", title: "导入清单失败", description: msg });
    } finally {
      setImportingCatalog(false);
    }
  }, [canAccessPrivate, importingCatalog, loadPulse, toast]);

  const handleAddWatch = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = normalizeSymbolInput(newWatchSym);
    if (!sym) return;

    if (!canAccessPrivate) {
      const upper = sym.toUpperCase();
      setLocalWatchSymbols((prev) => writeVisitorWatchlist([upper, ...prev.filter((s) => s !== upper)]));
      setVisitorWatchTab("local");
      setNewWatchSym("");
      void loadDeferredQuotes([upper], true);
      toast({
        tone: "success",
        title: `已加入本地自选：${upper}`,
        description: "已保存在当前浏览器，随时可在「核心观察池 / 本地自选」间切换。",
        durationMs: 2600,
      });
      watchInputRef.current?.focus();
      return;
    }

    setWatchBusy(true);
    setWatchErr(null);
    try {
      if (activeGroupId !== "all") {
        const res = await addSymbolToWatchlistGroup(activeGroupId, sym);
        setWatchGroups(res.groups || []);
        toast({
          tone: "success",
          title: `已归档 ${sym} 至「${res.group.name}」`,
          durationMs: 2400,
        });
      } else {
        await addWatchlistItem({ symbol: sym });
        toast({ tone: "success", title: `已加入自选：${sym}`, durationMs: 2400 });
      }
      setNewWatchSym("");
      await loadPulse(true);
      watchInputRef.current?.focus();
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "添加自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const handleRemoveWatch = async (symbol: string) => {
    if (!canAccessPrivate) {
      const upper = symbol.trim().toUpperCase();
      setLocalWatchSymbols((prev) => writeVisitorWatchlist(prev.filter((s) => s !== upper)));
      toast({ tone: "info", title: `已从本地关注移除 ${upper}`, durationMs: 2400 });
      return;
    }

    setWatchBusy(true);
    setWatchErr(null);
    try {
      if (activeGroupId !== "all") {
        const res = await removeSymbolFromWatchlistGroup(activeGroupId, symbol);
        setWatchGroups(res.groups || []);
        toast({
          tone: "info",
          title: `已从「${res.group.name}」移出 ${symbol}`,
          durationMs: 4200,
          action: {
            label: "撤销",
            onClick: async () => {
              try {
                const back = await addSymbolToWatchlistGroup(activeGroupId, symbol);
                setWatchGroups(back.groups || []);
              } catch {
                /* ignore */
              }
            },
          },
        });
      } else {
        await removeWatchlistItem(symbol);
        await loadPulse(true);
        toast({
          tone: "info",
          title: `已从自选移除 ${symbol}`,
          description: "如需恢复可点击右侧撤销。",
          durationMs: 5500,
          action: {
            label: "撤销移除",
            onClick: async () => {
              try {
                await addWatchlistItem({ symbol });
                await loadPulse(true);
                toast({ tone: "success", title: `已恢复自选：${symbol}`, durationMs: 2200 });
              } catch {
                toast({ tone: "danger", title: `恢复 ${symbol} 失败` });
              }
            },
          },
        });
      }
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "移除自选失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canAccessPrivate) return;
    const name = newGroupName.trim();
    if (!name) return;
    setWatchBusy(true);
    setWatchErr(null);
    try {
      const res = await createWatchlistGroup({ name });
      setWatchGroups(res.groups || []);
      setActiveGroupId(res.group.id);
      setNewGroupName("");
      setCreatingGroup(false);
      toast({ tone: "success", title: `已创建分组「${res.group.name}」` });
    } catch (err) {
      setWatchErr((err as ApiError)?.message || "创建分组失败");
    } finally {
      setWatchBusy(false);
    }
  };

  const confirmDeleteGroup = async () => {
    if (!groupToDelete) return;
    setDeletingGroupBusy(true);
    try {
      const res = await deleteWatchlistGroup(groupToDelete.id);
      setWatchGroups(res.groups || []);
      if (activeGroupId === groupToDelete.id) setActiveGroupId("all");
      toast({ tone: "info", title: `已删除自选分组「${groupToDelete.name}」` });
      setGroupToDelete(null);
    } catch (err) {
      toast({ tone: "danger", title: "删除分组失败", description: (err as ApiError)?.message });
    } finally {
      setDeletingGroupBusy(false);
    }
  };

  const { privacyMasked } = usePreferences();
  const sessions: MarketSession[] = useMemo(
    () => (pulse.state === "ready" ? pulse.data.all_sessions || pulse.data.sessions : []),
    [pulse],
  );
  const liveClocks: MarketSessionClock[] = useMemo(() => {
    if (clockTick === 0) return [];
    return mergeBackendAndClientSessionClocks(sessions, new Date());
  }, [sessions, clockTick]);

  const rawWatchItems: WatchlistQuote[] = useMemo(() => {
    const pulseItems = pulse.state === "ready" ? pulse.data.watchlist.items : [];
    if (!hydratedWatchItems.length) return pulseItems;
    const bySym = new Map(pulseItems.map((it) => [it.canonical_symbol.toUpperCase(), it]));
    const merged: WatchlistQuote[] = [];
    const seen = new Set<string>();
    for (const item of pulseItems) {
      const k = item.canonical_symbol.toUpperCase();
      if (!seen.has(k)) {
        seen.add(k);
        merged.push(item);
      }
    }
    for (const extra of hydratedWatchItems) {
      const k = extra.canonical_symbol.toUpperCase();
      if (!seen.has(k)) {
        seen.add(k);
        merged.push(bySym.get(k) || extra);
      }
    }
    return merged;
  }, [pulse, hydratedWatchItems]);

  const pulseHasMoreWatchlist = pulse.state === "ready" && Boolean(pulse.data.watchlist.has_more);
  const pulseTotalWatchCount =
    pulse.state === "ready"
      ? Math.max(pulse.data.watchlist.total_count ?? pulse.data.watchlist.count ?? 0, rawWatchItems.length)
      : rawWatchItems.length;
  const pulseWatchUpdatedAt = pulse.state === "ready" ? pulse.data.watchlist.updated_at : null;
  const pulseWatchNextOffset =
    pulse.state === "ready"
      ? (pulse.data.watchlist.next_offset ?? pulse.data.watchlist.items.length)
      : 0;

  useEffect(() => {
    if (!canAccessPrivate || !pulseHasMoreWatchlist) {
      setHydratedWatchItems([]);
      setWatchlistHydrating(false);
      setWatchlistHydrateError(null);
      return;
    }
    let cancelled = false;
    setWatchlistHydrating(true);
    setWatchlistHydrateError(null);
    const pageSize = 160;
    const run = async () => {
      let offset = pulseWatchNextOffset;
      const accumulated: WatchlistQuote[] = [];
      try {
        while (!cancelled && offset < pulseTotalWatchCount) {
          const page = await fetchWatchlist({ offset, limit: pageSize });
          if (cancelled) return;
          const batch = Array.isArray(page.items) ? page.items : [];
          if (!batch.length) break;
          for (const it of batch) {
            accumulated.push({
              ...it,
              name: it.name || it.canonical_symbol,
              price: null,
              change: null,
              change_percent: null,
              volume: null,
              pe_ratio: null,
              market_cap: null,
              quality_status: "DEFERRED",
              quote_deferred: true,
              source: "watchlist_catalog",
              updated_at: null,
              in_portfolio: false,
              holding_quantity: 0,
            });
          }
          setHydratedWatchItems([...accumulated]);
          offset += batch.length;
          if (!page.has_more) break;
        }
      } catch (err) {
        if (!cancelled) {
          setWatchlistHydrateError((err as ApiError)?.message || "其余自选后台加载中断，点击重试即可续传");
        }
      } finally {
        if (!cancelled) setWatchlistHydrating(false);
      }
    };
    void run();
    return () => {
      cancelled = true;
    };
  }, [
    canAccessPrivate,
    pulseHasMoreWatchlist,
    pulseTotalWatchCount,
    pulseWatchNextOffset,
    pulseWatchUpdatedAt,
    watchlistHydrateNonce,
  ]);

  const retryWatchlistHydration = useCallback(() => {
    setWatchlistHydrateNonce((n) => n + 1);
  }, []);
  const localWatchSet = useMemo(() => new Set(localWatchSymbols), [localWatchSymbols]);

  const sseTargetSymbols = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    const marketList =
      marketTab === "us"
        ? m.us.filter((c) => c.symbol !== "^VIX").slice(0, 3)
        : marketTab === "hk"
          ? m.hk.slice(0, 3)
          : marketTab === "cn"
            ? m.cn.slice(0, 3)
            : marketTab === "crypto"
              ? (pulse.data.crypto_pulse || []).slice(0, 3)
              : [];
    const candidates = [
      ...marketList.filter((c) => c.unit !== "YIELD").map((c) => c.symbol),
      ...localWatchSymbols.slice(0, 4),
      ...rawWatchItems.slice(0, 6).map((w) => w.canonical_symbol),
    ];
    return Array.from(
      new Set(candidates.map((s) => s.trim().toUpperCase()).filter((s) => s && !s.startsWith("^"))),
    ).slice(0, 9);
  }, [pulse, marketTab, localWatchSymbols, rawWatchItems]);

  const { quotes: sseQuotes, connected: sseConnected } = useQuoteStream(sseTargetSymbols, {
    enabled: rhythm > 0,
    intervalSeconds: 5,
    maxEvents: 6,
  });

  const allWatchItems: WatchlistQuote[] = useMemo(() => {
    const existingKeys = new Set(rawWatchItems.map((it) => it.canonical_symbol.toUpperCase()));
    const localExtraItems: WatchlistQuote[] = !canAccessPrivate
      ? localWatchSymbols
          .filter((sym) => !existingKeys.has(sym))
          .map((sym) => {
            const upper = sym.toUpperCase();
            const inferredMarket =
              upper.endsWith("-USDT") || upper.endsWith("-USD") || upper.endsWith("USDT")
                ? "crypto"
                : upper.endsWith(".HK") || upper === "^HSI"
                  ? "hk_equity"
                  : upper.endsWith(".SH") || upper.endsWith(".SZ") || upper.endsWith(".SS") || upper.endsWith(".BJ")
                    ? "a_share"
                    : "us_equity";
            const inferredTz =
              inferredMarket === "crypto"
                ? "UTC"
                : inferredMarket === "hk_equity"
                  ? "Asia/Hong_Kong"
                  : inferredMarket === "a_share"
                    ? "Asia/Shanghai"
                    : "America/New_York";
            return {
              symbol: sym,
              canonical_symbol: sym,
              name: sym,
              market: inferredMarket,
              market_timezone: inferredTz,
              currency: inferCurrencyFromSymbol(sym),
              group: "我的关注",
              note: "",
              added_at: "",
              price: null,
              change: null,
              change_percent: null,
              volume: null,
              pe_ratio: null,
              market_cap: null,
              quality_status: "DEFERRED",
              quote_deferred: true,
              source: "local_browser",
              updated_at: null,
              in_portfolio: false,
              holding_quantity: 0,
            };
          })
      : [];

    return [...localExtraItems, ...rawWatchItems].map((it) => {
      const symKey = it.canonical_symbol.toUpperCase();
      const fetched = deferredQuotes[symKey];
      const live = sseQuotes[symKey];
      let merged = it;
      if (fetched && typeof fetched.price === "number" && fetched.price > 0) {
        merged = {
          ...merged,
          name:
            merged.name && merged.name !== merged.canonical_symbol
              ? merged.name
              : fetched.name || merged.canonical_symbol,
          price: fetched.price,
          change: fetched.change ?? merged.change,
          change_percent: fetched.change_percent ?? merged.change_percent,
          quality_status: fetched.quality_status || "DELAYED",
          quote_deferred: false,
          source: fetched.source || merged.source,
          updated_at: fetched.updated_at || merged.updated_at,
        };
      }
      if (live && typeof live.price === "number" && live.price > 0) {
        merged = {
          ...merged,
          price: live.price,
          change: live.change ?? merged.change,
          change_percent: live.change_percent ?? merged.change_percent,
          quality_status: live.quality_status || merged.quality_status,
          quote_deferred: false,
          updated_at: live.updated_at || merged.updated_at,
        };
      }
      return merged;
    });
  }, [canAccessPrivate, localWatchSymbols, rawWatchItems, deferredQuotes, sseQuotes]);

  const activeCustomGroup = useMemo(
    () => watchGroups.find((g) => g.id === activeGroupId) || null,
    [watchGroups, activeGroupId],
  );

  const watchItems: WatchlistQuote[] = useMemo(() => {
    if (isVisitor) {
      if (visitorWatchTab === "local") {
        const bySym = new Map(allWatchItems.map((it) => [it.canonical_symbol.toUpperCase(), it]));
        return localWatchSymbols
          .map((sym) => bySym.get(sym.toUpperCase()))
          .filter((it): it is WatchlistQuote => Boolean(it));
      }
      const coreSet = new Set(rawWatchItems.map((it) => it.canonical_symbol.toUpperCase()));
      return allWatchItems.filter((it) => coreSet.has(it.canonical_symbol.toUpperCase()));
    }
    if (!activeCustomGroup) return allWatchItems;
    const bySym = new Map(allWatchItems.map((it) => [it.canonical_symbol.toUpperCase(), it]));
    return activeCustomGroup.symbols.map(
      (sym) =>
        bySym.get(sym.toUpperCase()) || {
          symbol: sym,
          canonical_symbol: sym,
          name: sym,
          market: "us_equity",
          market_timezone: "America/New_York",
          currency: inferCurrencyFromSymbol(sym),
          group: activeCustomGroup.name,
          note: "",
          added_at: "",
          price: null,
          change: null,
          change_percent: null,
          volume: null,
          pe_ratio: null,
          market_cap: null,
          quality_status: "DEFERRED",
          quote_deferred: true,
          source: "deferred",
          updated_at: null,
          in_portfolio: false,
          holding_quantity: 0,
        },
    );
  }, [isVisitor, visitorWatchTab, localWatchSymbols, rawWatchItems, activeCustomGroup, allWatchItems]);

  const filteredWatchItems: WatchlistQuote[] = useMemo(() => {
    const q = watchSearch.trim().toLowerCase();
    if (!q) return watchItems;
    return watchItems.filter((it) => {
      return (
        it.canonical_symbol.toLowerCase().includes(q) ||
        (it.symbol || "").toLowerCase().includes(q) ||
        (it.name || "").toLowerCase().includes(q) ||
        (it.group || "").toLowerCase().includes(q)
      );
    });
  }, [watchItems, watchSearch]);

  const visibleWatchItems: WatchlistQuote[] = useMemo(
    () => filteredWatchItems.slice(0, watchVisibleCount),
    [filteredWatchItems, watchVisibleCount],
  );

  const displayedWatchGroups: WatchlistGroup[] = useMemo(() => {
    if (showAllGroups || watchGroups.length <= 5) return watchGroups;
    const top = watchGroups.slice(0, 5);
    if (activeCustomGroup && !top.some((g) => g.id === activeCustomGroup.id)) {
      return [...top, activeCustomGroup];
    }
    return top;
  }, [watchGroups, showAllGroups, activeCustomGroup]);

  useEffect(() => {
    setWatchVisibleCount(40);
  }, [activeGroupId, watchSearch]);

  useEffect(() => {
    if (!(oppTab === "watch" || isVisitor)) return;
    if (activeGroupId === "all" && !watchSearch.trim() && watchVisibleCount <= 40) return;
    const missing = visibleWatchItems
      .filter((it) => it.price === null && it.quote_deferred)
      .map((it) => it.canonical_symbol)
      .filter((sym) => !deferredAttemptedRef.current.has(sym.toUpperCase()));
    if (!missing.length) return;
    const timer = window.setTimeout(() => {
      void loadDeferredQuotes(missing.slice(0, 24), false);
    }, 220);
    return () => window.clearTimeout(timer);
  }, [oppTab, isVisitor, activeGroupId, watchSearch, watchVisibleCount, visibleWatchItems, loadDeferredQuotes]);

  const vixLevel = pulse.state === "ready" && pulse.data.vix_available ? pulse.data.vix_level : null;

  const overviewCards = useMemo(() => {
    if (pulse.state !== "ready") return [];
    const m = pulse.data.markets;
    const usList = Array.isArray(m?.us) ? m.us : [];
    const hkList = Array.isArray(m?.hk) ? m.hk : [];
    const cnList = Array.isArray(m?.cn) ? m.cn : [];
    const macroList = Array.isArray(m?.macro) ? m.macro : [];
    const raw =
      marketTab === "us"
        ? usList.filter((c) => c.symbol !== "^VIX").slice(0, 3)
        : marketTab === "hk"
          ? hkList.slice(0, 3)
          : marketTab === "cn"
            ? cnList.slice(0, 3)
            : marketTab === "crypto"
              ? (pulse.data.crypto_pulse || []).slice(0, 3)
              : [...macroList, ...usList.filter((c) => c.symbol === "^VIX")].slice(0, 3);
    return raw.map((c) => {
      if (c.unit === "YIELD" || c.unit === "INDEX") return c;
      const live = sseQuotes[c.symbol.toUpperCase()];
      if (!live || typeof live.price !== "number" || live.price <= 0) return c;
      return {
        ...c,
        price: live.price,
        change: live.change ?? c.change,
        change_percent: live.change_percent ?? c.change_percent,
        quality_status: live.quality_status || c.quality_status,
      };
    });
  }, [pulse, marketTab, sseQuotes]);

  useEffect(() => {
    if (pulse.state !== "ready" || overviewCards.length === 0) return;
    const activeSyms = overviewCards
      .map((c) => normSymbol(c.symbol))
      .filter((s) => s && !s.startsWith("^") && !barsLoadedRef.current.has(s));
    if (!activeSyms.length) return;
    activeSyms.forEach((s) => barsLoadedRef.current.add(s));
    void loadBarsFor(activeSyms);
  }, [pulse.state, overviewCards, loadBarsFor]);

  const l1Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l1_risk_exits || [] : []),
    [canAccessPrivate, signals],
  );
  const l2Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l2_trade_opportunities || [] : []),
    [canAccessPrivate, signals],
  );
  const l3Items = useMemo(
    () => (canAccessPrivate && signals.state === "ready" ? signals.data.l3_watchlist || [] : []),
    [canAccessPrivate, signals],
  );

  const allEvaluatedSignals = useMemo(() => {
    return [...l2Items, ...l3Items, ...l1Items].sort(
      (a, b) => (b.scores?.composite ?? -1) - (a.scores?.composite ?? -1),
    );
  }, [l1Items, l2Items, l3Items]);

  const aggregateScores = useMemo(() => {
    if (allEvaluatedSignals.length === 0) return null;
    const avg = (vals: number[]) =>
      vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : null;
    const inv = allEvaluatedSignals
      .map((s) => s.scores?.investment)
      .filter((v): v is number => typeof v === "number");
    const tim = allEvaluatedSignals
      .map((s) => s.scores?.timing)
      .filter((v): v is number => typeof v === "number");
    const risk = allEvaluatedSignals
      .map((s) => s.scores?.risk)
      .filter((v): v is number => typeof v === "number");
    const comp = allEvaluatedSignals
      .map((s) => s.scores?.composite)
      .filter((v): v is number => typeof v === "number");
    const avgRisk = avg(risk);
    return {
      composite: avg(comp),
      investment: avg(inv),
      timing: avg(tim),
      risk: avgRisk,
      riskControl: avgRisk !== null ? Math.round((100 - avgRisk) * 10) / 10 : null,
      count: allEvaluatedSignals.length,
    };
  }, [allEvaluatedSignals]);

  const top3ConcentrationPct = useMemo(() => {
    if (!canAccessPrivate || portfolio.state !== "ready" || !portfolio.data.account_available) return null;
    const nav = portfolio.data.total_nav || 0;
    if (nav <= 0) return null;
    const top3 = [...(portfolio.data.holdings || [])]
      .sort((a, b) => b.market_value - a.market_value)
      .slice(0, 3)
      .reduce((sum, h) => sum + h.market_value, 0);
    return Math.round((top3 / nav) * 1000) / 10;
  }, [canAccessPrivate, portfolio]);

  const filteredOpps = useMemo(() => {
    if (oppTab === "l2") return l2Items;
    if (oppTab === "l3") return l3Items;
    return allEvaluatedSignals.slice(0, 6);
  }, [oppTab, l2Items, l3Items, allEvaluatedSignals]);

  const oppCountSuffix = useMemo(() => {
    if (!viewerReady) return "检测中";
    if (!canAccessPrivate) return "需授权";
    if (signals.state === "loading") return "加载中";
    if (signals.state === "error") return "暂不可确认";
    return String(l2Items.length + l3Items.length);
  }, [viewerReady, canAccessPrivate, signals.state, l2Items.length, l3Items.length]);

  const riskCountSuffix = useMemo(() => {
    if (!viewerReady) return "检测中";
    if (!canAccessPrivate) return "需授权";
    if (signals.state === "loading") return "加载中";
    if (signals.state === "error") return "暂不可确认";
    return String(l1Items.length);
  }, [viewerReady, canAccessPrivate, signals.state, l1Items.length]);

  const dailyTakeaways = useMemo(() => {
    const spy = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "SPY") : null;
    const qqq = pulse.state === "ready" ? pulse.data.markets.us.find((c) => c.symbol === "QQQ") : null;
    const btc =
      pulse.state === "ready"
        ? (pulse.data.crypto_pulse || []).find((c) => c.symbol === "BTC-USDT")
        : null;
    const marketLine =
      spy && spy.price !== null
        ? `美股风向标 SPY ${fmtPct(spy.change_percent)}、QQQ ${
            qqq && qqq.price !== null ? fmtPct(qqq.change_percent) : "—"
          }${vixLevel !== null ? `，VIX ${fmtNumber(vixLevel, 2)}` : ""}${
            btc && btc.price !== null ? `；BTC 7×24h ${fmtPct(btc.change_percent)}` : ""
          }。`
        : "正在同步美股、港股、A 股与加密现货核心风向标快照。";

    const oppLine = !canAccessPrivate
      ? "公开只读模式开放跨市场「选股雷达」与「三分钟结论研报」，可一键筛选美/港/A/加密现货及 6 大产业主题池。"
      : signals.state !== "ready"
        ? "正在扫描个人观察池 L1/L2/L3 量化信号状态，未加载完成前绝不默认显示 0。"
        : l2Items.length > 0
          ? `当前命中 ${l2Items.length} 个 L2 待人工复核候选（如 ${l2Items
              .slice(0, 2)
              .map((x) => x.symbol)
              .join(" / ")}），需人工复核图表与止损后决策。`
          : `当前观察池共追踪 ${l3Items.length} 个 L3 标的，尚无满足严苛 L2 阈值的开仓候选，保持耐心等待结构共振。`;

    const riskLine = !canAccessPrivate
      ? `跨市场波动率状态：${marketRegime?.vix_regime?.badge_zh || "实时监测中"}；私有持仓 L1 止损与急停风控需管理员登录后查看。`
      : l1Items.length > 0
        ? `触发 ${l1Items.length} 项 L1 高风险预警（${l1Items
            .map((x) => x.symbol)
            .slice(0, 3)
            .join("、")}），优先核查防守止损位。`
        : policy?.kill_switch_active
          ? "全局 Kill-Switch 急停处于激活状态，新开仓已全面锁定。"
          : `硬风控在线守护（单笔上限 ${policy?.max_risk_per_trade_pct ?? 1.5}% · -${
              policy?.halve_drawdown_pct ?? 5
            }% 半仓 / -${policy?.max_total_drawdown_pct ?? 10}% 熔断）。`;

    const stratLine =
      canAccessPrivate && journal?.by_strategy && journal.by_strategy.length > 0
        ? `实盘/模拟记分卡追踪 ${journal.by_strategy.length} 套策略，累计已实现 ${fmtPrivateMoney(
            journal.summary.total_realized_pnl,
            2,
            journal.display_currency || baseCurrency,
            privacyMasked,
            true,
          )}，平均滑点 ${
            journal.summary.avg_slippage_bps !== null
              ? `${journal.summary.avg_slippage_bps >= 0 ? "+" : ""}${journal.summary.avg_slippage_bps.toFixed(1)} bps`
              : "—"
          }。`
        : "所有候选策略均须先在「策略中心」完成扣费样本外验证与 12 阶防过拟合核验，严禁未经验证直接进入实盘。";

    return [
      { key: "市场", text: marketLine },
      { key: "机会", text: oppLine },
      { key: "风险", text: riskLine },
      { key: "策略", text: stratLine },
    ];
  }, [
    pulse,
    vixLevel,
    canAccessPrivate,
    signals.state,
    l1Items,
    l2Items,
    l3Items,
    marketRegime,
    policy,
    journal,
    baseCurrency,
    privacyMasked,
  ]);

  const riskBadge = useMemo(() => {
    if (policy?.kill_switch_active || l1Items.length > 0) {
      return { text: "高风险警戒", tone: "negative" as PillTone };
    }
    if (marketRegime?.vix_regime?.hard_brake) {
      return { text: "VIX 倒挂刹车", tone: "negative" as PillTone };
    }
    const r = aggregateScores?.risk;
    if (r === null || r === undefined) {
      if (vixLevel !== null) {
        if (vixLevel >= 25) return { text: "高波动警戒", tone: "negative" as PillTone };
        if (vixLevel >= 18) return { text: "温和波动", tone: "caution" as PillTone };
        return { text: "平稳低波", tone: "positive" as PillTone };
      }
      return { text: "监测中", tone: "neutral" as PillTone };
    }
    if (r >= 68) return { text: "偏高风险", tone: "negative" as PillTone };
    if (r >= 45) return { text: "中等风险", tone: "caution" as PillTone };
    return { text: "低风险", tone: "positive" as PillTone };
  }, [policy, l1Items, marketRegime, aggregateScores, vixLevel]);

  return {
    viewerReady,
    canAccessPrivate,
    isVisitor,
    pulse,
    signals,
    brief,
    portfolio,
    journal,
    policy,
    bars,
    marketTab,
    setMarketTab,
    oppTab,
    setOppTab,
    baseCurrency,
    handleBaseCurrencyChange,
    rhythm,
    setRhythm,
    countdownResetNonce,
    refreshTick,
    refreshing,
    generatingBrief,
    newWatchSym,
    setNewWatchSym,
    watchBusy,
    watchErr,
    setWatchErr,
    activePlan,
    setActivePlan,
    macroRates,
    marketRegime,
    watchGroups,
    activeGroupId,
    setActiveGroupId,
    showAllGroups,
    setShowAllGroups,
    watchSearch,
    setWatchSearch,
    watchVisibleCount,
    setWatchVisibleCount,
    loadingGroupQuotes,
    importingCatalog,
    creatingGroup,
    setCreatingGroup,
    newGroupName,
    setNewGroupName,
    groupToDelete,
    setGroupToDelete,
    deletingGroupBusy,
    localWatchSymbols,
    visitorWatchTab,
    setVisitorWatchTab,
    watchInputRef,
    liveClocks,
    rawWatchItems,
    totalWatchCount: pulseTotalWatchCount,
    watchlistHydrating,
    watchlistHydrateError,
    retryWatchlistHydration,
    localWatchSet,
    sseConnected,
    allWatchItems,
    activeCustomGroup,
    watchItems,
    filteredWatchItems,
    visibleWatchItems,
    displayedWatchGroups,
    vixLevel,
    overviewCards,
    l1Items,
    l2Items,
    l3Items,
    allEvaluatedSignals,
    aggregateScores,
    top3ConcentrationPct,
    filteredOpps,
    oppCountSuffix,
    riskCountSuffix,
    dailyTakeaways,
    riskBadge,
    loadPulse,
    loadSignals,
    loadBrief,
    loadPortfolio,
    loadPrivateTradingMeta,
    handleAutoPulseTick,
    refreshAll,
    loadDeferredQuotes,
    handleImportCatalog,
    handleAddWatch,
    handleRemoveWatch,
    handleCreateGroup,
    confirmDeleteGroup,
  };
}

export type WorkbenchState = ReturnType<typeof useWorkbenchState>;
