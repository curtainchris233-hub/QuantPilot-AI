"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { BellPlus, FlaskConical, Lock, Search, Sparkles } from "lucide-react";
import {
  ApiError,
  backtestEngineSignal,
  createEngineSubscription,
  fetchEnginePatterns,
  scanEnginePatterns,
  type EnginePatternCatalogResponse,
  type EnginePatternScanResponse,
  type EngineSignalBacktestResponse,
  type ScreenerPoolSpec,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtNumber,
  LoadingBlock,
} from "@/components/ui";
import { InfoTip, useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import {
  VISITOR_WATCHLIST_UPDATED_EVENT,
  readVisitorWatchlist,
} from "@/lib/byokVault";
import {
  PATTERN_BACKTEST_MAX_SYMBOLS,
  PATTERN_SELECTION_LIMIT,
  PATTERN_SCAN_MAX_SYMBOLS,
  analyzePatternScanCoverage,
  patternSelectionSummary,
  resolvePatternUniverseScope,
  togglePatternSelection,
} from "@/features/screener/patternRadarHelpers";
import { MIN_WIN_RATE_SAMPLES, formatWinRateText } from "@/features/signals/signalTabs";

type Props = {
  watchlistGroups: ScreenerPoolSpec[];
  defaultUniverseRef?: string;
  watchlistTotal?: number | null;
};

type QuickCombo = {
  label: string;
  keys: string[];
  mode: "AND" | "OR";
  desc: string;
};

const FULL_QUICK_COMBOS: QuickCombo[] = [
  { label: "蓄势突破雷达", keys: ["vol_contraction_squeeze", "bollinger_squeeze_break", "vol_confirmed_breakout"], mode: "OR", desc: "缩量挤压蓄势 / 布林收口突破 / 放量创20日新高" },
  { label: "回踩均线低吸", keys: ["pullback_ma20_hold", "rsi_oversold_turn", "hammer_reversal"], mode: "OR", desc: "多头回踩20日线止跌 / 超卖拐头 / 低位锤头" },
  { label: "强势形态共振", keys: ["breakout_20d_high", "price_volume_resonance"], mode: "AND", desc: "同时满足突破20日前高且量价资金齐升" },
  { label: "高位风险预警", keys: ["high_vol_stalling", "shooting_star", "supertrend_flip_bear"], mode: "OR", desc: "高位放量滞涨 / 流星线 / 超级趋势翻空" },
];

const EDGE_QUICK_COMBOS: QuickCombo[] = [
  { label: "突破与多头趋势", keys: ["breakout_20d", "ma_bull_stack", "golden_cross"], mode: "OR", desc: "突破20日新高 / 均线多头排列 / 短中期金叉" },
  { label: "回调支撑低吸", keys: ["pullback_ma20", "rsi_oversold"], mode: "OR", desc: "回踩20日线支撑 / RSI 超卖观察" },
  { label: "突破多头共振", keys: ["breakout_20d", "ma_bull_stack"], mode: "AND", desc: "同时满足突破20日新高与均线多头排列" },
  { label: "生命线破位预警", keys: ["below_ma60_risk"], mode: "OR", desc: "跌破60日生命线风险观察" },
];

export function PatternRadarPanel({
  watchlistGroups,
  defaultUniverseRef,
  watchlistTotal = null,
}: Props) {
  const { toast } = useToast();
  const { canMutate, canAccessPrivate } = useViewer();
  const [visitorSymbols, setVisitorSymbols] = useState<string[]>([]);
  const [catalog, setCatalog] = useState<EnginePatternCatalogResponse | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [catalogReloadNonce, setCatalogReloadNonce] = useState(0);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([
    "vol_contraction_squeeze",
    "breakout_20d_high",
    "pullback_ma20_hold",
  ]);
  const [matchMode, setMatchMode] = useState<"OR" | "AND">("OR");
  const [universeRef, setUniverseRef] = useState<string>(
    defaultUniverseRef || (watchlistGroups[0]?.id ?? "pool:US"),
  );
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<EnginePatternScanResponse | null>(null);
  const [scanScopeTotal, setScanScopeTotal] = useState<number | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  const [btLoading, setBtLoading] = useState(false);
  const [btResult, setBtResult] = useState<EngineSignalBacktestResponse | null>(null);
  const [btError, setBtError] = useState<string | null>(null);
  const [subscribing, setSubscribing] = useState(false);
  const [subscribeGuideOpen, setSubscribeGuideOpen] = useState(false);

  const hasAutoScannedRef = useRef(false);

  // Sync visitor local watchlist from browser storage
  useEffect(() => {
    if (canAccessPrivate) {
      setVisitorSymbols([]);
      return;
    }
    const syncLocal = () => setVisitorSymbols(readVisitorWatchlist());
    syncLocal();
    window.addEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
    return () => window.removeEventListener(VISITOR_WATCHLIST_UPDATED_EVENT, syncLocal);
  }, [canAccessPrivate]);

  useEffect(() => {
    setCatalogLoading(true);
    setCatalogError(null);
    fetchEnginePatterns()
      .then((data) => {
        setCatalog(data);
        setCatalogError(null);
      })
      .catch((e) => {
        setCatalog(null);
        setCatalogError((e as ApiError)?.message || "形态目录读取失败");
      })
      .finally(() => setCatalogLoading(false));
  }, [catalogReloadNonce]);

  useEffect(() => {
    if (!universeRef && watchlistGroups.length > 0) {
      setUniverseRef(watchlistGroups[0].id);
    }
  }, [universeRef, watchlistGroups]);

  const catalogKeys = useMemo(() => {
    if (!catalog) return new Set<string>();
    return new Set(catalog.groups.flatMap((g) => g.patterns.map((p) => p.key)));
  }, [catalog]);

  // Reconcile default selectedKeys when catalog loads (handles both 36-pattern backend & 6-pattern edge catalog)
  const reconciledInitialKeys = useMemo(() => {
    if (!catalog || catalog.groups.length === 0) return null;
    const allPatterns = catalog.groups.flatMap((g) => g.patterns);
    const matching = selectedKeys.filter((k) => catalogKeys.has(k));
    if (matching.length > 0) return matching;
    const bull = allPatterns.filter((p) => p.bias !== "BEAR").slice(0, 3).map((p) => p.key);
    return bull.length > 0 ? bull : allPatterns.slice(0, 2).map((p) => p.key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalog, catalogKeys]);

  const quickCombos = useMemo(() => {
    if (!catalog || catalogKeys.size === 0) return FULL_QUICK_COMBOS;
    const fullMatched = FULL_QUICK_COMBOS.filter((c) => c.keys.some((k) => catalogKeys.has(k)));
    if (fullMatched.length > 0) {
      return fullMatched.map((c) => ({
        ...c,
        keys: c.keys.filter((k) => catalogKeys.has(k)),
      }));
    }
    return EDGE_QUICK_COMBOS.filter((c) => c.keys.every((k) => catalogKeys.has(k)));
  }, [catalog, catalogKeys]);

  const patternTotal = useMemo(() => {
    if (!catalog) return null;
    const counted = catalog.groups.reduce(
      (total, group) => total + group.patterns.length,
      0,
    );
    return Math.max(0, catalog.total_patterns || counted);
  }, [catalog]);

  const effectiveWatchlistTotal = canAccessPrivate
    ? watchlistTotal
    : visitorSymbols.length;

  const scope = useMemo(() => {
    const base = resolvePatternUniverseScope({
      universeRef,
      watchlistGroups,
      watchlistTotal: effectiveWatchlistTotal,
      scanLimit: PATTERN_SCAN_MAX_SYMBOLS,
    });
    if (!canAccessPrivate && universeRef === "watchlist:all") {
      return {
        ...base,
        labelZh: "本地自选池",
        knownTotal: visitorSymbols.length,
        rangeText: `本地自选池（共 ${visitorSymbols.length} 只，保存于当前浏览器）`,
      };
    }
    return base;
  }, [universeRef, watchlistGroups, effectiveWatchlistTotal, canAccessPrivate, visitorSymbols.length]);

  const toggleKey = (key: string) => {
    const next = togglePatternSelection(selectedKeys, key);
    if (next.limitReached) {
      toast({
        tone: "warn",
        title: `最多选择 ${PATTERN_SELECTION_LIMIT} 个形态`,
        description: `已选 ${selectedKeys.length} 个；请先取消一个已选形态。`,
      });
      return;
    }
    setSelectedKeys(next.keys);
  };

  const executeScan = useCallback(
    async (keysToUse: string[], refToUse: string, modeToUse: "OR" | "AND", scopeTotalToUse: number | null) => {
      if (keysToUse.length === 0) {
        toast({ tone: "danger", title: "请至少勾选 1 个 K 线或结构形态" });
        return;
      }
      const isVisitorWatch = !canAccessPrivate && refToUse === "watchlist:all";
      const localSyms = isVisitorWatch ? readVisitorWatchlist() : [];
      if (isVisitorWatch && localSyms.length === 0) {
        setScanError(null);
        setScanScopeTotal(0);
        setScanResult({
          universe_ref: "watchlist:all",
          universe_label_zh: "本地自选池",
          match_mode: modeToUse,
          pattern_keys: keysToUse,
          pattern_labels_zh: [],
          symbols_scanned: 0,
          matched_count: 0,
          items: [],
          as_of: new Date().toISOString(),
        });
        return;
      }

      setScanning(true);
      setScanError(null);
      setScanResult(null);
      setScanScopeTotal(isVisitorWatch ? localSyms.length : scopeTotalToUse);
      try {
        const basePayload = {
          universe_ref: refToUse,
          pattern_keys: keysToUse,
          match_mode: modeToUse,
          max_symbols: PATTERN_SCAN_MAX_SYMBOLS,
        };
        const payload = isVisitorWatch
          ? ({ ...basePayload, symbols: localSyms, custom_symbols: localSyms } as Parameters<
              typeof scanEnginePatterns
            >[0])
          : basePayload;
        const rawRes = await scanEnginePatterns(payload);
        if (isVisitorWatch) {
          const allowSet = new Set(localSyms.map((s) => s.toUpperCase()));
          const filteredItems = (rawRes.items || []).filter((item) =>
            allowSet.has(String(item.symbol || "").toUpperCase()),
          );
          setScanResult({
            ...rawRes,
            universe_label_zh: "本地自选池",
            symbols_scanned: Math.min(rawRes.symbols_scanned ?? localSyms.length, localSyms.length),
            matched_count: filteredItems.length,
            items: filteredItems,
          });
        } else {
          setScanResult(rawRes);
        }
      } catch (e) {
        setScanError((e as ApiError).message || "形态扫描失败");
      } finally {
        setScanning(false);
      }
    },
    [canAccessPrivate, toast],
  );

  const handleScan = useCallback(() => {
    void executeScan(selectedKeys, universeRef, matchMode, scope.knownTotal);
  }, [executeScan, selectedKeys, universeRef, matchMode, scope.knownTotal]);

  // Auto-reconcile keys & auto-trigger one default scan when catalog finishes loading
  useEffect(() => {
    if (!catalog || !reconciledInitialKeys || reconciledInitialKeys.length === 0) return;
    const keysChanged =
      reconciledInitialKeys.length !== selectedKeys.length ||
      reconciledInitialKeys.some((k, idx) => selectedKeys[idx] !== k);
    if (keysChanged) {
      setSelectedKeys(reconciledInitialKeys);
    }
    if (!hasAutoScannedRef.current) {
      hasAutoScannedRef.current = true;
      void executeScan(reconciledInitialKeys, universeRef, matchMode, scope.knownTotal);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalog, reconciledInitialKeys]);

  const handleBacktestCombo = async () => {
    if (selectedKeys.length === 0) {
      toast({ tone: "danger", title: "请至少勾选 1 个 K 线或结构形态" });
      return;
    }
    const isVisitorWatch = !canAccessPrivate && universeRef === "watchlist:all";
    const localSyms = isVisitorWatch ? readVisitorWatchlist() : [];
    if (isVisitorWatch && localSyms.length === 0) {
      toast({ tone: "warn", title: "本地自选池为空，请先在行情选股页点亮星标或切换市场池" });
      return;
    }

    setBtLoading(true);
    setBtError(null);
    setBtResult(null);
    try {
      const basePayload = {
        pattern_keys: selectedKeys,
        match_mode: matchMode,
        universe_ref: universeRef,
        primary_horizon: 10,
        period: "2y",
        max_symbols: PATTERN_BACKTEST_MAX_SYMBOLS,
      };
      const payload = isVisitorWatch
        ? ({ ...basePayload, symbols: localSyms, custom_symbols: localSyms } as Parameters<
            typeof backtestEngineSignal
          >[0])
        : basePayload;
      const res = await backtestEngineSignal(payload);
      setBtResult(res);
    } catch (e) {
      const message = (e as ApiError)?.message || "形态历史胜率检验失败";
      setBtError(message);
      toast({ tone: "danger", title: message });
    } finally {
      setBtLoading(false);
    }
  };

  const scanCoverage = useMemo(
    () => (scanResult ? analyzePatternScanCoverage(scanResult, scanScopeTotal) : null),
    [scanResult, scanScopeTotal],
  );

  const retryCatalog = useCallback(() => {
    setCatalogReloadNonce((value) => value + 1);
  }, []);

  const handleSubscribe = async () => {
    if (!canMutate) {
      setSubscribeGuideOpen(true);
      return;
    }
    if (selectedKeys.length === 0) return;
    setSubscribing(true);
    try {
      await createEngineSubscription({
        source_kind: "pattern_combo",
        source_ref: selectedKeys.join(","),
        universe_ref: universeRef,
        timeframe: "1d",
        params: { match_mode: matchMode },
      });
      toast({ tone: "success", title: "已加入每日信号订阅，可在「信号与提醒」随时管理" });
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "创建订阅失败" });
    } finally {
      setSubscribing(false);
    }
  };

  const btSampleInsufficient = btResult !== null && btResult.total_events < 10;

  return (
    <Card>
      <CardHeader
        title={
          <span className="inline-flex flex-wrap items-center gap-1.5 text-body">
            <Sparkles className="h-4 w-4 shrink-0 text-accent" aria-hidden />
            <span>
              K 线与量价形态雷达
              {!catalogLoading && patternTotal !== null ? `（${patternTotal} 项）` : ""}
            </span>
            <InfoTip
              text={`自由勾选单根 K 线、多根组合、趋势突破与量价形态。单次扫描上限 ${PATTERN_SCAN_MAX_SYMBOLS} 只，2 年前瞻胜率回测上限 ${PATTERN_BACKTEST_MAX_SYMBOLS} 只，超出范围不会冒充全量结论。`}
            />
          </span>
        }
        aside={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              loading={btLoading}
              onClick={handleBacktestCombo}
              icon={<FlaskConical className="h-3.5 w-3.5" aria-hidden />}
            >
              验近2年胜率
            </Button>
            <Button
              size="sm"
              variant="ghost"
              loading={subscribing}
              onClick={handleSubscribe}
              icon={
                canMutate ? (
                  <BellPlus className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
                )
              }
              title={canMutate ? "保存为每日收盘自动扫描提醒" : "公开访客模式需登录后开启云端推送"}
            >
              订阅收盘提醒
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={scanning}
              onClick={handleScan}
              icon={<Search className="h-3.5 w-3.5" aria-hidden />}
            >
              扫描今日命中
            </Button>
          </div>
        }
      />

      <div className="space-y-3 border-t border-line px-4 py-3">
        {subscribeGuideOpen && !canMutate ? (
          <Notice tone="info" title="云端定时订阅需管理员或本地研究模式">
            <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
              <span>
                公开体验模式可免费运行形态扫描与近 2 年前瞻胜率检验；如需保存每日收盘自动推送订阅，请先登录。
              </span>
              <div className="flex items-center gap-1.5">
                <Button size="sm" variant="primary" href="/login?next=%2Fscreener%3Ftab%3Dpatterns">
                  前往登录
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setSubscribeGuideOpen(false)}>
                  知道了
                </Button>
              </div>
            </div>
          </Notice>
        ) : null}

        {/* Target Universe & Match Mode */}
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-micro font-medium text-muted">扫描范围</label>
          <select
            aria-label="形态雷达扫描范围"
            value={universeRef}
            onChange={(e) => setUniverseRef(e.target.value)}
            className="h-8 rounded-control border border-lineStrong bg-panelSolid px-2.5 text-micro text-ink outline-none focus:border-accent"
          >
            <optgroup label={canAccessPrivate ? "我的自选分组" : "本地浏览器自选"}>
              {watchlistGroups.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.label_zh} ({g.count ?? g.symbols.length} 只)
                </option>
              ))}
              <option value="watchlist:all">
                {canAccessPrivate
                  ? `全部自选池（共 ${effectiveWatchlistTotal ?? "未返回"} 只；单次最多 ${PATTERN_SCAN_MAX_SYMBOLS} 只）`
                  : `本地自选池（共 ${visitorSymbols.length} 只）`}
              </option>
            </optgroup>
            <optgroup label="经典市场池">
              <option value="pool:US">美股核心池</option>
              <option value="pool:CN">A 股核心池</option>
              <option value="pool:HK">港股重点池</option>
              <option value="pool:CRYPTO">加密现货池</option>
            </optgroup>
          </select>

          <div className="flex items-center gap-1 rounded-pill border border-lineStrong bg-panelAlt p-0.5 text-micro">
            <button
              type="button"
              aria-pressed={matchMode === "OR"}
              onClick={() => setMatchMode("OR")}
              className={clsx(
                "rounded-pill px-2.5 py-0.5 font-medium transition-colors",
                matchMode === "OR" ? "bg-accent text-onAccent" : "text-muted hover:text-ink",
              )}
            >
              满足任一 (OR)
            </button>
            <button
              type="button"
              aria-pressed={matchMode === "AND"}
              onClick={() => setMatchMode("AND")}
              className={clsx(
                "rounded-pill px-2.5 py-0.5 font-medium transition-colors",
                matchMode === "AND" ? "bg-accent text-onAccent" : "text-muted hover:text-ink",
              )}
            >
              同时满足 (AND)
            </button>
          </div>

          <span className="text-micro text-muted" aria-live="polite">
            {patternSelectionSummary(selectedKeys.length, patternTotal)}
          </span>
          <span className="text-nano text-muted">
            · <strong className="font-medium text-inkSoft">{scope.rangeText}</strong>
          </span>
        </div>

        {/* Quick Preset Combos */}
        {quickCombos.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-micro font-medium text-muted">快捷组合</span>
            {quickCombos.map((combo) => {
              const active =
                matchMode === combo.mode &&
                selectedKeys.length === combo.keys.length &&
                combo.keys.every((key) => selectedKeys.includes(key));
              return (
                <button
                  key={combo.label}
                  type="button"
                  title={combo.desc}
                  aria-pressed={active}
                  onClick={() => {
                    setSelectedKeys(combo.keys);
                    setMatchMode(combo.mode);
                  }}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors",
                    active
                      ? "border-accent bg-accentSoft text-accentStrong"
                      : "border-lineStrong/80 bg-panelSolid text-inkSoft hover:border-accent/60 hover:text-accentStrong",
                  )}
                >
                  {combo.label}
                </button>
              );
            })}
          </div>
        ) : null}

        {/* Pattern Groups */}
        {catalogLoading ? (
          <LoadingBlock label="正在读取形态目录…" rows={3} />
        ) : catalogError ? (
          <ErrorBlock
            title="形态目录加载失败"
            message={`${catalogError}。此时不显示预置形态或默认正常状态。`}
            onRetry={retryCatalog}
          />
        ) : catalog && catalog.groups.length > 0 ? (
          <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
            {catalog.groups.map((grp) => (
              <div key={grp.id} className="rounded-control border border-line bg-panelAlt/45 p-2.5">
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="text-micro font-semibold text-ink">{grp.label_zh}</span>
                  <span className="num text-nano text-muted">{grp.patterns.length} 项</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {grp.patterns.map((p) => {
                    const active = selectedKeys.includes(p.key);
                    return (
                      <button
                        key={p.key}
                        type="button"
                        title={p.desc_zh}
                        onClick={() => toggleKey(p.key)}
                        aria-pressed={active}
                        className={clsx(
                          "pressable rounded-pill border px-2 py-0.5 text-nano font-medium transition-colors",
                          active
                            ? p.bias === "BEAR"
                              ? "border-negative bg-negative text-onSolid"
                              : "border-accent bg-accent text-onAccent"
                            : "border-line bg-panelSolid text-inkSoft hover:border-accent/50",
                        )}
                      >
                        {p.label_zh}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EmptyBlock
            title="形态目录为空"
            description="后端明确返回了空目录；当前没有可勾选形态。"
            action={
              <Button size="sm" variant="secondary" onClick={retryCatalog}>
                重新读取目录
              </Button>
            }
          />
        )}

        {/* Backtest Verdict Banner if run */}
        {btResult ? (
          <Notice
            tone={
              btSampleInsufficient
                ? "warn"
                : btResult.grade === "STRONG_EDGE"
                  ? "success"
                  : btResult.grade === "NO_EDGE"
                    ? "warn"
                    : "info"
            }
            title={`近 2 年前瞻胜率检验（${btResult.universe_label_zh} · 评估 ${btResult.symbols_evaluated}/${btResult.symbols_requested} 只 · 历史样本 ${btResult.total_events} 次）`}
          >
            <div className="space-y-2">
              {btSampleInsufficient ? (
                <div className="inline-flex items-center gap-1.5 rounded-pill border border-caution/40 bg-cautionSoft/60 px-2.5 py-0.5 text-nano font-medium text-caution">
                  样本不足（共 {btResult.total_events} 次触发，少于 10 次样本不具备统计显著性）
                </div>
              ) : null}
              <p className="text-micro">{btResult.verdict_plain_zh}</p>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                {(["5d", "10d", "20d"] as const).map((h) => {
                  const st = btResult.horizons[h];
                  if (!st) return null;
                  const lowSample = (st.sample_count ?? btResult.total_events) < 10;
                  return (
                    <div
                      key={h}
                      className="rounded-control border border-line/80 bg-panelSolid px-2.5 py-2 text-nano"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-ink">{st.horizon_days} 日前瞻</span>
                        <span className="num text-muted">
                          样本 {st.sample_count ?? btResult.total_events}
                          {lowSample ? "（不足）" : ""}
                        </span>
                      </div>
                      <div className="num mt-1 flex items-baseline justify-between gap-2 text-micro">
                        <span className="font-semibold text-ink">
                          胜率{" "}
                          {formatWinRateText(st.win_rate_pct, st.sample_count) ??
                            `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
                        </span>
                        <span
                          className={clsx(
                            "font-medium",
                            st.avg_return_pct === null
                              ? "text-muted"
                              : st.avg_return_pct >= 0
                                ? "text-up"
                                : "text-down",
                          )}
                        >
                          均值{" "}
                          {st.avg_return_pct !== null
                            ? `${st.avg_return_pct > 0 ? "+" : ""}${st.avg_return_pct}%`
                            : "—"}
                        </span>
                      </div>
                      <div className="num mt-0.5 text-muted">
                        盈亏比 {st.profit_factor ?? "—"}
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex flex-wrap gap-2 text-nano">
                {btResult.avg_mfe_10d_pct !== null ? (
                  <Badge tone="positive">10日平均最大浮盈 +{btResult.avg_mfe_10d_pct}%</Badge>
                ) : null}
                {btResult.avg_mae_10d_pct !== null ? (
                  <Badge tone="negative">10日平均最大回撤 {btResult.avg_mae_10d_pct}%</Badge>
                ) : null}
              </div>
            </div>
          </Notice>
        ) : null}

        {btError ? (
          <ErrorBlock
            title="形态历史胜率检验失败"
            message={`${btError}。旧结果已清空，不会用上一次回测冒充本次结果。`}
            onRetry={handleBacktestCombo}
          />
        ) : null}

        {scanError ? <ErrorBlock title="形态扫描失败" message={scanError} onRetry={handleScan} /> : null}

        {scanning && !scanResult ? (
          <LoadingBlock label={`正在扫描 ${scope.labelZh} 的最新 K 线形态…`} rows={4} />
        ) : null}

        {scanResult && scanCoverage ? (
          scanResult.items.length === 0 ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2 text-micro text-muted">
                <Badge tone={scanCoverage.tone}>{scanCoverage.labelZh}</Badge>
                <span>{scanCoverage.summaryText}</span>
              </div>
              <EmptyBlock
                title={`本次扫描 ${scanResult.universe_label_zh}（已读 ${scanCoverage.scannedCount} 只），最新收盘未命中`}
                description={
                  !canAccessPrivate && universeRef === "watchlist:all" && visitorSymbols.length === 0
                    ? "当前浏览器本地自选池为空，可在「市场选股」中点亮星标，或切换至美股/港股/A股核心池扫描。"
                    : scanCoverage.partial
                      ? "本次只覆盖部分范围，不能据此判断整个范围都没有命中。可改用 OR 模式或缩小范围。"
                      : "已返回范围内暂无标的命中当前组合，可切换「满足任一 (OR)」或调整勾选形态后再扫描。"
                }
              />
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-micro text-muted">
                <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
                  <Badge tone={scanCoverage.tone}>{scanCoverage.labelZh}</Badge>
                  <span className="break-words">
                    范围：<strong className="text-ink">{scanResult.universe_label_zh}</strong> ·{" "}
                    {scanCoverage.summaryText}
                  </span>
                </span>
                <span className="text-nano">按命中形态数与量比排序 · 仅作技术观察参考</span>
              </div>
              {scanCoverage.reasons.length > 0 ? (
                <div
                  className={clsx(
                    "rounded-control border px-2.5 py-1.5 text-nano",
                    scanCoverage.partial
                      ? "border-caution/35 bg-cautionSoft/65 text-caution"
                      : "border-line bg-panelAlt/60 text-muted",
                  )}
                >
                  {scanCoverage.reasons.map((reason) => (
                    <div key={reason}>{reason}</div>
                  ))}
                </div>
              ) : null}
              <TableWrap minWidth="min-w-[820px]">
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th>最新收盘</Th>
                    <Th>日涨跌</Th>
                    <Th>量比</Th>
                    <Th>命中的目标形态</Th>
                    <Th>当日其他活跃结构</Th>
                  </tr>
                </thead>
                <tbody>
                  {scanResult.items.map((item) => (
                    <tr key={item.symbol} className="border-t border-line/70 hover:bg-panelAlt/40">
                      <Td>
                        <Link
                          href={`/stock/${encodeURIComponent(item.symbol)}`}
                          className="font-semibold text-accent hover:underline"
                        >
                          {item.symbol}
                        </Link>
                        <div className="text-nano text-muted">{item.name}</div>
                      </Td>
                      <Td className="num font-medium">{fmtNumber(item.close, 2)}</Td>
                      <Td>
                        <DeltaText value={item.change_pct} />
                      </Td>
                      <Td className="num">{item.volume_ratio !== null ? `${item.volume_ratio}x` : "—"}</Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          {item.matched_labels_zh.map((lbl) => (
                            <Pill key={lbl} tone="accent">
                              {lbl}
                            </Pill>
                          ))}
                        </div>
                      </Td>
                      <Td>
                        <div className="flex flex-wrap gap-1">
                          {item.all_active_patterns.slice(0, 4).map((ap) => (
                            <Badge
                              key={ap.key}
                              tone={
                                ap.bias === "BEAR" ? "negative" : ap.bias === "BULL" ? "positive" : "neutral"
                              }
                            >
                              {ap.label_zh}
                            </Badge>
                          ))}
                        </div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            </div>
          )
        ) : null}
      </div>
    </Card>
  );
}
