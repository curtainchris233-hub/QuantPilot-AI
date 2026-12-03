"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { Globe2, RefreshCw } from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchScreener,
  fetchScreenerUniverse,
  fetchWatchlist,
  removeWatchlistItem,
  type MarketCapabilityRow,
  type ScreenerFilters,
  type ScreenerItem,
  type ScreenerNearMissItem,
  type ScreenerUniverseResponse,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import { Button, Card, CardHeader, PageHead, TableWrap, Td, Th } from "@/components/ui";
import { Collapsible, useToast } from "@/components/motion";
import { CapBadge } from "@/features/screener/ScreenerComponents";
import { ScreenerFilterCard } from "@/features/screener/ScreenerFilterCard";
import { ScreenerResultsCard } from "@/features/screener/ScreenerResultsCard";
import {
  DEFAULT_FORM,
  DENSE_TABLE,
  EXCLUDED_LABEL,
  FALLBACK_MARKETS,
  FALLBACK_THEMES,
  MARKET_POOL_IDS,
  SAVED_PRESETS_KEY,
  compact,
  evaluateClientFilters,
  num,
  sortKeyValue,
  type FormState,
  type LoadState,
  type SavedPreset,
  type ThresholdState,
} from "@/features/screener/screenerHelpers";

const PatternRadarPanel = dynamic(
  () => import("@/components/PatternRadarPanel").then((m) => m.PatternRadarPanel),
  { loading: () => <div className="glass-card min-h-[200px] p-4" /> },
);
const ThemeRotationCard = dynamic(
  () => import("@/components/ThemeRotationCard").then((m) => m.ThemeRotationCard),
  { loading: () => <div className="glass-card min-h-[240px] p-4" /> },
);
const AnomalyRadarCard = dynamic(
  () => import("@/components/AnomalyRadarCard").then((m) => m.AnomalyRadarCard),
  { loading: () => <div className="glass-card min-h-[200px] p-4" /> },
);

export default function ScreenerPage() {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, ready: viewerReady } = useViewer();

  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [appliedForm, setAppliedForm] = useState<FormState>(DEFAULT_FORM);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [capabilitiesOpen, setCapabilitiesOpen] = useState(false);
  const [universe, setUniverse] = useState<ScreenerUniverseResponse | null>(null);
  const [universeFailed, setUniverseFailed] = useState(false);
  const [result, setResult] = useState<LoadState>({ state: "idle" });
  const [rescanning, setRescanning] = useState(false);
  const [watchSet, setWatchSet] = useState<Set<string>>(new Set());
  const [watchBusySym, setWatchBusySym] = useState<string | null>(null);

  const [savedPresets, setSavedPresets] = useState<SavedPreset[]>([]);
  const [presetDraftName, setPresetDraftName] = useState("");
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(SAVED_PRESETS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) setSavedPresets(parsed.slice(0, 8));
      }
    } catch {
      /* ignore */
    }
  }, []);

  const persistPresets = (next: SavedPreset[]) => {
    setSavedPresets(next);
    try {
      window.localStorage.setItem(SAVED_PRESETS_KEY, JSON.stringify(next));
    } catch {
      /* ignore */
    }
  };

  const loadUniverse = useCallback(async () => {
    try {
      setUniverse(await fetchScreenerUniverse());
      setUniverseFailed(false);
    } catch {
      setUniverse(null);
      setUniverseFailed(true);
    }
  }, []);

  const loadWatchlist = useCallback(async () => {
    if (!canAccessPrivate) {
      setWatchSet(new Set());
      return;
    }
    try {
      const res = await fetchWatchlist();
      setWatchSet(new Set((res.items || []).map((i) => i.canonical_symbol.toUpperCase())));
    } catch {
      /* optional */
    }
  }, [canAccessPrivate]);

  useEffect(() => {
    loadUniverse();
  }, [loadUniverse]);

  useEffect(() => {
    if (viewerReady) loadWatchlist();
  }, [viewerReady, loadWatchlist]);

  const scan = useCallback(
    async (f: FormState, forceNetwork = false) => {
      setAppliedForm(f);
      const loadedPoolId = result.state === "ready" ? result.data.pool?.id || "US" : "";
      if (
        !forceNetwork &&
        result.state === "ready" &&
        loadedPoolId.toLowerCase() === f.pool.toLowerCase() &&
        Array.isArray(result.data.all_items) &&
        result.data.all_items.length > 0
      ) {
        return;
      }

      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setRescanning(true);
      setResult((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
      const upperPool = f.pool.toUpperCase();
      const isMarketPool = MARKET_POOL_IDS.has(upperPool);
      const isWatchlistPool = f.pool.startsWith("group:") || f.pool === "watchlist:all";
      const filters: ScreenerFilters = {
        market: isMarketPool ? upperPool : undefined,
        theme: !isMarketPool && !isWatchlistPool ? f.pool : undefined,
        watchlist_group: isWatchlistPool ? f.pool : undefined,
        min_investment_score: num(f.min_investment_score),
        min_timing_score: num(f.min_timing_score),
        max_risk_score: num(f.max_risk_score),
        min_composite_score: num(f.min_composite_score),
        max_pe: num(f.max_pe),
        max_pb: num(f.max_pb),
        sort_by: f.sort_by,
        sort_desc: f.sort_desc,
      };
      try {
        const data = await fetchScreener(compact(filters), { signal: controller.signal });
        if (controller.signal.aborted) return;
        setResult({ state: "ready", data });
      } catch (e) {
        if (controller.signal.aborted) return;
        const err = e as ApiError;
        setResult({ state: "error", error: err.message, code: err.code });
      } finally {
        if (!controller.signal.aborted) {
          setRescanning(false);
        }
      }
    },
    [result],
  );

  useEffect(() => {
    scan(DEFAULT_FORM, true);
    return () => abortRef.current?.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const patch = (next: Partial<FormState>) => setForm((prev) => ({ ...prev, ...next }));

  const switchPool = (nextPool: string) => {
    const next = { ...form, pool: nextPool };
    setForm(next);
    scan(next, true);
  };

  const handleSortFieldChange = (nextField: string) => {
    const sortDesc =
      nextField === "risk_score" || nextField === "pe_ratio" || nextField === "pb_ratio" ? false : true;
    const next = { ...form, sort_by: nextField, sort_desc: sortDesc };
    setForm(next);
    setAppliedForm((prev) => ({ ...prev, sort_by: nextField, sort_desc: sortDesc }));
  };

  const toggleColumnSort = (col: string) => {
    setForm((prev) => {
      const sortDesc =
        prev.sort_by === col
          ? !prev.sort_desc
          : col === "risk_score" || col === "pe_ratio" || col === "pb_ratio"
            ? false
            : true;
      setAppliedForm((ap) => ({ ...ap, sort_by: col, sort_desc: sortDesc }));
      return { ...prev, sort_by: col, sort_desc: sortDesc };
    });
  };

  const applyPreset = (thresholds: ThresholdState) => {
    const next: FormState = { ...thresholds, pool: form.pool };
    setForm(next);
    scan(next, false);
  };

  const handleSavePreset = () => {
    const name = presetDraftName.trim() || `自定义筛选 ${savedPresets.length + 1}`;
    const entry: SavedPreset = {
      id: `p_${Date.now()}`,
      name: name.slice(0, 16),
      thresholds: {
        min_investment_score: form.min_investment_score,
        min_timing_score: form.min_timing_score,
        max_risk_score: form.max_risk_score,
        min_composite_score: form.min_composite_score,
        max_pe: form.max_pe,
        max_pb: form.max_pb,
        sort_by: form.sort_by,
        sort_desc: form.sort_desc,
      },
    };
    persistPresets([entry, ...savedPresets].slice(0, 8));
    setPresetDraftName("");
    toast({ tone: "success", title: `已保存筛选预设「${entry.name}」`, durationMs: 2200 });
  };

  const handleDeletePreset = (id: string) => {
    persistPresets(savedPresets.filter((p) => p.id !== id));
  };

  const toggleWatch = async (symbol: string) => {
    if (!canAccessPrivate) {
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
  };

  const clientEval = useMemo(() => {
    if (result.state !== "ready") {
      return {
        matched: [] as ScreenerItem[],
        excluded: {} as Record<string, number>,
        nearMisses: [] as ScreenerNearMissItem[],
      };
    }
    const allItems = result.data.all_items;
    if (Array.isArray(allItems) && allItems.length > 0) {
      return evaluateClientFilters(allItems, appliedForm);
    }
    return {
      matched: result.data.items || [],
      excluded: result.data.excluded || {},
      nearMisses: result.data.near_misses || [],
    };
  }, [result, appliedForm]);

  const sortedItems = useMemo(() => {
    const items = [...clientEval.matched];
    items.sort((a, b) => {
      const va = sortKeyValue(a, appliedForm.sort_by);
      const vb = sortKeyValue(b, appliedForm.sort_by);
      const aMissing = va === null || !Number.isFinite(va);
      const bMissing = vb === null || !Number.isFinite(vb);
      if (aMissing && bMissing) return a.symbol.localeCompare(b.symbol);
      if (aMissing) return 1;
      if (bMissing) return -1;
      if (va === vb) return a.symbol.localeCompare(b.symbol);
      return appliedForm.sort_desc ? vb - va : va - vb;
    });
    return items;
  }, [clientEval.matched, appliedForm.sort_by, appliedForm.sort_desc]);

  const excludedRows = useMemo(
    () =>
      Object.entries(clientEval.excluded)
        .filter(([, v]) => v > 0)
        .map(([k, v]) => ({ key: k, label: EXCLUDED_LABEL[k] || k, count: v })),
    [clientEval.excluded],
  );

  const activeFilterSummary = useMemo(() => {
    const parts: string[] = [];
    if (appliedForm.min_investment_score) parts.push(`价值 ≥ ${appliedForm.min_investment_score}`);
    if (appliedForm.min_timing_score) parts.push(`时机 ≥ ${appliedForm.min_timing_score}`);
    if (appliedForm.max_risk_score) parts.push(`风险 ≤ ${appliedForm.max_risk_score}`);
    if (appliedForm.min_composite_score) parts.push(`综合 ≥ ${appliedForm.min_composite_score}`);
    if (appliedForm.max_pe) parts.push(`PE ≤ ${appliedForm.max_pe}`);
    if (appliedForm.max_pb) parts.push(`PB ≤ ${appliedForm.max_pb}`);
    return parts.length ? parts.join(" · ") : "无门槛（全量横截面）";
  }, [appliedForm]);

  const marketPools = universe?.markets?.length ? universe.markets : FALLBACK_MARKETS;
  const themePools = universe?.themes?.length ? universe.themes : FALLBACK_THEMES;
  const watchlistGroups = universe?.watchlist_groups || [];
  const capabilities: MarketCapabilityRow[] = universe?.capabilities || [];
  const activePoolLabel =
    [...marketPools, ...themePools, ...watchlistGroups].find(
      (p) => p.id.toLowerCase() === form.pool.toLowerCase(),
    )?.label_zh ||
    (form.pool === "watchlist:all" ? `全部自选池（${universe?.watchlist_total ?? 708} 只）` : "") ||
    (result.state === "ready" ? result.data.pool?.label_zh : "") ||
    form.pool;

  const formulaText =
    (result.state === "ready" && result.data.score_formula?.description_zh) ||
    "综合评分按后端动态权重规则（投资价值 + 交易时机 − 风险扣减）实时计算，扫描完成后显示当次精确口径；缺失输入项按中性基准处理并显式标注。";

  const busy = result.state === "loading" || rescanning;

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        stage="看盘发现 · 筛选关注标的"
        title="选股雷达"
        subtitle="按市场、热门主线或 K 线形态快速筛选关注标的，直接对比基本面、时机与风险得分（仅研究参考，不构成买卖建议）。"
        meta={
          <span className="text-micro text-muted">
            当前股票池：<span className="font-semibold text-inkSoft">{activePoolLabel}</span>
            {result.state === "ready" ? (
              <>
                {" "}
                · 共 <span className="num text-inkSoft">{result.data.total_scanned}</span> 只标的
              </>
            ) : universeFailed ? (
              <button
                type="button"
                onClick={loadUniverse}
                className="ml-1.5 text-accent underline-offset-2 hover:underline"
              >
                重试加载元信息
              </button>
            ) : null}
          </span>
        }
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setCapabilitiesOpen((v) => !v)}
              icon={<Globe2 className="h-3.5 w-3.5 text-accent" />}
            >
              {capabilitiesOpen ? "收起市场说明" : "各市场数据覆盖"}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => scan(form, true)}
              loading={busy}
              icon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              刷新扫描
            </Button>
          </div>
        }
      />

      <Collapsible open={capabilitiesOpen}>
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <Globe2 className="h-4 w-4 text-accent" aria-hidden />
                各市场数据与功能覆盖说明
              </span>
            }
            description="明示美股、港股、A 股与加密现货当前已支持的数据范围与边界，不支持的指标一律留空，不作估算伪造。"
          />
          {capabilities.length === 0 ? (
            <div className="border-t border-line px-4 py-3 text-micro text-muted">正在加载跨市场能力覆盖清单…</div>
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>市场</Th>
                  <Th>行情 K 线</Th>
                  <Th>财务估值</Th>
                  <Th>深度研报</Th>
                  <Th>5Y 预测</Th>
                  <Th>真实成本回测</Th>
                  <Th>模拟与影子盘</Th>
                  <Th>边界说明</Th>
                </tr>
              </thead>
              <tbody>
                {capabilities.map((cap) => (
                  <tr key={cap.market} className="border-t border-line/70">
                    <Td className="font-semibold text-ink">{cap.label_zh}</Td>
                    <Td><CapBadge ok={cap.quote} /></Td>
                    <Td><CapBadge ok={cap.valuation_applicable} naLabel="不适用 (N/A)" /></Td>
                    <Td><CapBadge ok={cap.research} /></Td>
                    <Td><CapBadge ok={cap.prediction_5y} /></Td>
                    <Td><CapBadge ok={cap.backtest} /></Td>
                    <Td><CapBadge ok={cap.shadow_paper} /></Td>
                    <Td className="max-w-[20rem] text-micro text-muted">{cap.notes_zh}</Td>
                  </tr>
                ))}
              </tbody>
            </TableWrap>
          )}
        </Card>
      </Collapsible>

      <ScreenerFilterCard
        form={form}
        patch={patch}
        switchPool={switchPool}
        handleSortFieldChange={handleSortFieldChange}
        applyPreset={applyPreset}
        scan={scan}
        busy={busy}
        filtersOpen={filtersOpen}
        setFiltersOpen={setFiltersOpen}
        activeFilterSummary={activeFilterSummary}
        formulaText={formulaText}
        marketPools={marketPools}
        themePools={themePools}
        watchlistGroups={watchlistGroups}
        universe={universe}
        savedPresets={savedPresets}
        presetDraftName={presetDraftName}
        setPresetDraftName={setPresetDraftName}
        handleSavePreset={handleSavePreset}
        handleDeletePreset={handleDeletePreset}
      />

      <ScreenerResultsCard
        result={result}
        rescanning={rescanning}
        activePoolLabel={activePoolLabel}
        form={form}
        appliedForm={appliedForm}
        sortedItems={sortedItems}
        excludedRows={excludedRows}
        nearMisses={clientEval.nearMisses}
        watchSet={watchSet}
        watchBusySym={watchBusySym}
        canAccessPrivate={canAccessPrivate}
        scan={scan}
        applyPreset={applyPreset}
        toggleColumnSort={toggleColumnSort}
        toggleWatch={toggleWatch}
      />

      <PatternRadarPanel watchlistGroups={watchlistGroups} />
      <ThemeRotationCard />
      <AnomalyRadarCard limit={8} />
    </div>
  );
}
