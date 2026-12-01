"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useVirtualizer } from "@tanstack/react-virtual";
import clsx from "clsx";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  BookmarkPlus,
  Filter,
  Globe2,
  Layers,
  Lock,
  RefreshCw,
  Star,
  Trash2,
} from "lucide-react";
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
  type ScreenerPoolSpec,
  type ScreenerResult,
  type ScreenerUniverseResponse,
} from "@/lib/api";
import { useViewer } from "@/lib/viewer";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  QualityBadge,
  TableWrap,
  Td,
  Th,
  fmtCompact,
  fmtMoney,
  fmtNumber,
  formatDateTime,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { ChevronToggle, Collapsible, useToast } from "@/components/motion";
import { AnomalyRadarCard } from "@/components/AnomalyRadarCard";
import { PatternRadarPanel } from "@/components/PatternRadarPanel";
import { ThemeRotationCard } from "@/components/ThemeRotationCard";

const DENSE_TABLE = "[&_th]:py-1.5";
const SAVED_PRESETS_KEY = "qp.screener.savedPresets.v1";

type LoadState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: ScreenerResult }
  | { state: "error"; error: string; code?: string };

const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "composite_score", label: "综合评分" },
  { value: "investment_score", label: "投资价值评分" },
  { value: "timing_score", label: "交易时机评分" },
  { value: "risk_score", label: "风险评分（越低越安全）" },
  { value: "market_cap", label: "总市值" },
  { value: "pe_ratio", label: "市盈率 PE" },
  { value: "pb_ratio", label: "市净率 PB" },
];

const EXCLUDED_LABEL: Record<string, string> = {
  investment: "投资评分未达标",
  timing: "时机评分未达标",
  risk: "风险评分过高",
  composite: "综合评分未达标",
  pe: "市盈率（PE）超出上限或缺失",
  pb: "市净率（PB）超出上限或缺失",
  no_price: "缺少有效价格数据",
};

const MARKET_POOL_IDS = new Set(["US", "CN", "HK", "CRYPTO", "ALL"]);

const FALLBACK_MARKETS: ScreenerPoolSpec[] = [
  { id: "US", label_zh: "美股核心池", market: "US", symbols: [], description_zh: "美股高流动性核心资产" },
  { id: "CN", label_zh: "A 股核心池", market: "CN", symbols: [], description_zh: "沪深龙头代表资产" },
  { id: "HK", label_zh: "港股重点池", market: "HK", symbols: [], description_zh: "港股科技与高股息核心标的" },
  { id: "CRYPTO", label_zh: "加密现货池", market: "CRYPTO", symbols: [], description_zh: "主流加密现货资产" },
  { id: "ALL", label_zh: "跨市场综合池", market: "ALL", symbols: [], description_zh: "美/A/港/加密综合横截面" },
];

const FALLBACK_THEMES: ScreenerPoolSpec[] = [
  { id: "semiconductor", label_zh: "半导体与算力芯片", symbols: [], description_zh: "GPU / 先进制程 / EDA" },
  { id: "ai_infra", label_zh: "AI 基础设施", symbols: [], description_zh: "云基础设施与大模型算力底座" },
  { id: "optical", label_zh: "光通信与高速互联", symbols: [], description_zh: "800G/1.6T 光模块与交换芯片" },
  { id: "liquid_cooling", label_zh: "液冷与温控基建", symbols: [], description_zh: "数据中心热管理与配电设备" },
  { id: "power", label_zh: "电力与核能基建", symbols: [], description_zh: "AI 数据中心电力与清洁基荷能源" },
  { id: "storage", label_zh: "高带宽存储与闪存", symbols: [], description_zh: "HBM / DRAM / 企业级存储" },
];

type ThresholdState = {
  min_investment_score: string;
  min_timing_score: string;
  max_risk_score: string;
  min_composite_score: string;
  max_pe: string;
  max_pb: string;
  sort_by: string;
  sort_desc: boolean;
};

type FormState = ThresholdState & {
  pool: string;
};

type SavedPreset = {
  id: string;
  name: string;
  thresholds: ThresholdState;
};

const DEFAULT_THRESHOLDS: ThresholdState = {
  min_investment_score: "55",
  min_timing_score: "45",
  max_risk_score: "70",
  min_composite_score: "55",
  max_pe: "",
  max_pb: "",
  sort_by: "composite_score",
  sort_desc: true,
};

const DEFAULT_FORM: FormState = {
  pool: "US",
  ...DEFAULT_THRESHOLDS,
};

const PRESETS: { id: string; label: string; desc: string; thresholds: ThresholdState }[] = [
  {
    id: "all",
    label: "查看全部",
    desc: "不设门槛，瞬时展开当前股票池全量横截面评分榜",
    thresholds: {
      min_investment_score: "",
      min_timing_score: "",
      max_risk_score: "",
      min_composite_score: "",
      max_pe: "",
      max_pb: "",
      sort_by: "composite_score",
      sort_desc: true,
    },
  },
  {
    id: "value",
    label: "稳健价值",
    desc: "投资价值 ≥ 68 · 风险 ≤ 60 · PE ≤ 35",
    thresholds: {
      min_investment_score: "68",
      min_timing_score: "",
      max_risk_score: "60",
      min_composite_score: "55",
      max_pe: "35",
      max_pb: "",
      sort_by: "investment_score",
      sort_desc: true,
    },
  },
  {
    id: "momentum",
    label: "趋势强势",
    desc: "交易时机 ≥ 60 · 综合 ≥ 55",
    thresholds: {
      min_investment_score: "",
      min_timing_score: "60",
      max_risk_score: "75",
      min_composite_score: "55",
      max_pe: "",
      max_pb: "",
      sort_by: "timing_score",
      sort_desc: true,
    },
  },
  {
    id: "defensive",
    label: "低风险防守",
    desc: "风险 ≤ 50，按风险从低到高排序",
    thresholds: {
      min_investment_score: "50",
      min_timing_score: "",
      max_risk_score: "50",
      min_composite_score: "",
      max_pe: "",
      max_pb: "",
      sort_by: "risk_score",
      sort_desc: false,
    },
  },
];

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function sortKeyValue(item: ScreenerItem, key: string): number | null {
  if (item.score_status === "UNAVAILABLE" && key !== "market_cap" && key !== "pe_ratio" && key !== "pb_ratio") {
    return null;
  }
  switch (key) {
    case "investment_score":
      return item.investment_score ?? null;
    case "timing_score":
      return item.timing_score ?? null;
    case "risk_score":
      return item.risk_score ?? null;
    case "market_cap":
      return item.market_cap && item.market_cap > 0 ? item.market_cap : null;
    case "pe_ratio":
      return item.valuation_applicable !== false && item.pe_ratio && item.pe_ratio > 0 ? item.pe_ratio : null;
    case "pb_ratio":
      return item.valuation_applicable !== false && item.pb_ratio && item.pb_ratio > 0 ? item.pb_ratio : null;
    default:
      return item.composite_score ?? null;
  }
}

function evaluateClientFilters(
  allItems: ScreenerItem[],
  f: FormState,
): {
  matched: ScreenerItem[];
  excluded: Record<string, number>;
  nearMisses: ScreenerNearMissItem[];
} {
  const minInv = num(f.min_investment_score);
  const minTim = num(f.min_timing_score);
  const maxRisk = num(f.max_risk_score);
  const minComp = num(f.min_composite_score);
  const maxPe = num(f.max_pe);
  const maxPb = num(f.max_pb);

  const matched: ScreenerItem[] = [];
  const excluded: Record<string, number> = {};
  const candidates: ScreenerNearMissItem[] = [];

  for (const item of allItems) {
    if (!item.price || item.price <= 0 || item.score_status === "UNAVAILABLE") {
      excluded.no_price = (excluded.no_price || 0) + 1;
      continue;
    }
    const reasons: string[] = [];
    let gap = 0;

    if (minInv !== undefined && item.investment_score < minInv) {
      const diff = minInv - item.investment_score;
      gap += diff;
      reasons.push(`投资评分差 ${diff.toFixed(1)} 分`);
      excluded.investment = (excluded.investment || 0) + 1;
    }
    if (minTim !== undefined && item.timing_score < minTim) {
      const diff = minTim - item.timing_score;
      gap += diff;
      reasons.push(`时机评分差 ${diff.toFixed(1)} 分`);
      excluded.timing = (excluded.timing || 0) + 1;
    }
    if (maxRisk !== undefined && item.risk_score > maxRisk) {
      const diff = item.risk_score - maxRisk;
      gap += diff;
      reasons.push(`风险评分超 ${diff.toFixed(1)} 分`);
      excluded.risk = (excluded.risk || 0) + 1;
    }
    if (minComp !== undefined && item.composite_score < minComp) {
      const diff = minComp - item.composite_score;
      gap += diff;
      reasons.push(`综合评分差 ${diff.toFixed(1)} 分`);
      excluded.composite = (excluded.composite || 0) + 1;
    }
    if (maxPe !== undefined) {
      if (item.valuation_applicable === false) {
        gap += 20;
        reasons.push("加密资产不适用 PE 门槛");
        excluded.pe = (excluded.pe || 0) + 1;
      } else if (item.pe_ratio == null || item.pe_ratio <= 0 || item.pe_ratio > maxPe) {
        const diff = item.pe_ratio && item.pe_ratio > maxPe ? item.pe_ratio - maxPe : 15;
        gap += diff;
        reasons.push(item.pe_ratio && item.pe_ratio > maxPe ? `PE 超上限 ${diff.toFixed(1)}` : "缺少正数 PE");
        excluded.pe = (excluded.pe || 0) + 1;
      }
    }
    if (maxPb !== undefined) {
      if (item.valuation_applicable === false) {
        gap += 20;
        reasons.push("加密资产不适用 PB 门槛");
        excluded.pb = (excluded.pb || 0) + 1;
      } else if (item.pb_ratio == null || item.pb_ratio <= 0 || item.pb_ratio > maxPb) {
        const diff = item.pb_ratio && item.pb_ratio > maxPb ? item.pb_ratio - maxPb : 8;
        gap += diff;
        reasons.push(item.pb_ratio && item.pb_ratio > maxPb ? `PB 超上限 ${diff.toFixed(1)}` : "缺少正数 PB");
        excluded.pb = (excluded.pb || 0) + 1;
      }
    }

    if (reasons.length === 0) {
      matched.push(item);
    } else {
      candidates.push({
        ...item,
        gap_score: Number(gap.toFixed(2)),
        miss_reasons: reasons,
      });
    }
  }

  candidates.sort((a, b) => a.gap_score - b.gap_score || b.composite_score - a.composite_score);
  return { matched, excluded, nearMisses: candidates.slice(0, 5) };
}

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

  const scan = useCallback(async (f: FormState, forceNetwork = false) => {
    setAppliedForm(f);
    const loadedPoolId =
      result.state === "ready" ? (result.data.pool?.id || "US") : "";
    // P1-08: Reuse already-fetched full cross-section (`all_items`) when pool matches and not forcing network refresh!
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
  }, [result]);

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
    const sortDesc = nextField === "risk_score" || nextField === "pe_ratio" || nextField === "pb_ratio" ? false : true;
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
    const next = [entry, ...savedPresets].slice(0, 8);
    persistPresets(next);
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
      return { matched: [] as ScreenerItem[], excluded: {} as Record<string, number>, nearMisses: [] as ScreenerNearMissItem[] };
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

  const screenerScrollRef = useRef<HTMLDivElement | null>(null);
  const rowVirtualizer = useVirtualizer({
    count: sortedItems.length,
    getScrollElement: () => screenerScrollRef.current,
    estimateSize: () => 56,
    overscan: 8,
  });
  const virtualRows = rowVirtualizer.getVirtualItems();
  const virtualPaddingTop = virtualRows.length > 0 ? virtualRows[0].start : 0;
  const virtualPaddingBottom =
    virtualRows.length > 0
      ? Math.max(0, rowVirtualizer.getTotalSize() - virtualRows[virtualRows.length - 1].end)
      : 0;

  const excludedRows = useMemo(() => {
    return Object.entries(clientEval.excluded)
      .filter(([, v]) => v > 0)
      .map(([k, v]) => ({ key: k, label: EXCLUDED_LABEL[k] || k, count: v }));
  }, [clientEval.excluded]);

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
    [...marketPools, ...themePools, ...watchlistGroups].find((p) => p.id.toLowerCase() === form.pool.toLowerCase())?.label_zh ||
    (form.pool === "watchlist:all" ? `全部自选池（${universe?.watchlist_total ?? 708} 只）` : "") ||
    (result.state === "ready" ? result.data.pool?.label_zh : "") ||
    form.pool;

  const formulaText =
    (result.state === "ready" && result.data.score_formula?.description_zh) ||
    "综合评分 = 0.45 × 投资价值评分 + 0.35 × 交易时机评分 + 0.20 × (100 − 风险评分)；缺失输入项按 50 分中性先验处理并显式标注。";

  const busy = result.state === "loading" || rescanning;

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="选股雷达"
        subtitle="跨市场（美股 / A 股 / 港股 / 加密现货）、19 个长桥主题自选分组多因子扫描与 36 种 K 线形态雷达；同池切换预设与排序 0ms 瞬时生效，不构成买入建议。"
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
              {capabilitiesOpen ? "收起跨市场能力" : "跨市场能力矩阵"}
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

      {/* P3-01 / T23: Cross-Market Capability Disclosure Matrix */}
      <Collapsible open={capabilitiesOpen}>
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-1.5 text-body">
                <Globe2 className="h-4 w-4 text-accent" aria-hidden />
                跨市场能力覆盖矩阵（行情 / 财报 / 研报 / 5Y 预测 / 回测 / 模拟与链上风控）
              </span>
            }
            description="明确披露各市场当前已验证能力、降级回退边界与适用性说明，绝不将不支持的估值或交易链路伪装为可用。"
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

      {/* Market & Theme Pool Selector + Filter Card */}
      <Card>
        <div className="space-y-2 border-b border-line px-4 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
              <Globe2 className="h-3.5 w-3.5 text-accent" aria-hidden />
              市场股票池：
            </span>
            {marketPools.map((mp) => {
              const active = form.pool.toUpperCase() === mp.id.toUpperCase();
              return (
                <button
                  key={mp.id}
                  type="button"
                  title={mp.description_zh}
                  onClick={() => switchPool(mp.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-1 text-micro font-semibold transition-colors duration-fast",
                    active
                      ? "border-accent bg-accent text-white shadow-sm"
                      : "border-lineStrong/80 bg-panelSolid text-inkSoft hover:border-accent/50 hover:bg-accentSoft/60 hover:text-accentStrong",
                  )}
                >
                  {mp.label_zh}
                  {mp.symbols?.length ? <span className="num ml-1 opacity-80">({mp.symbols.length})</span> : null}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
              <Layers className="h-3.5 w-3.5 text-accent" aria-hidden />
              产业主题池：
            </span>
            {themePools.map((tp) => {
              const active = form.pool.toLowerCase() === tp.id.toLowerCase();
              return (
                <button
                  key={tp.id}
                  type="button"
                  title={tp.description_zh}
                  onClick={() => switchPool(tp.id)}
                  className={clsx(
                    "pressable rounded-pill border px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast",
                    active
                      ? "border-accent bg-accent text-white shadow-sm"
                      : "border-line bg-panelAlt/80 text-inkSoft hover:border-accent/50 hover:text-accentStrong",
                  )}
                >
                  {tp.label_zh}
                </button>
              );
            })}
          </div>

          {watchlistGroups.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="inline-flex items-center gap-1 text-micro font-medium text-muted">
                <Star className="h-3.5 w-3.5 text-accent" aria-hidden />
                我的自选分组（{universe?.watchlist_total ?? 708} 只）：
              </span>
              <select
                aria-label="选择长桥主题自选分组扫描"
                value={form.pool.startsWith("group:") || form.pool === "watchlist:all" ? form.pool : ""}
                onChange={(e) => {
                  if (e.target.value) switchPool(e.target.value);
                }}
                className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1 text-micro text-ink outline-none focus:border-accent"
              >
                <option value="">切换至任意长桥主题分组进行三维扫描…</option>
                {watchlistGroups.map((wg) => (
                  <option key={wg.id} value={wg.id}>
                    {wg.label_zh}（{wg.count ?? wg.symbols.length} 只）
                  </option>
                ))}
                <option value="watchlist:all">全部自选池（取前 40 只）</option>
              </select>
            </div>
          ) : null}
        </div>

        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2 text-body">
              <Filter className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span>筛选条件与多因子公式</span>
              {!filtersOpen ? (
                <span className="text-micro font-normal text-muted">· {activeFilterSummary}</span>
              ) : null}
            </span>
          }
          description={<span className="text-micro text-muted">{formulaText}</span>}
          aside={
            <Button size="sm" variant="ghost" onClick={() => setFiltersOpen((v) => !v)}>
              <ChevronToggle open={filtersOpen} />
              {filtersOpen ? "收起条件" : "展开调整"}
            </Button>
          }
        />

        <Collapsible open={filtersOpen}>
          <div className="space-y-2 border-t border-line px-4 pt-3 pb-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-micro font-medium text-muted">快捷策略预设：</span>
              {PRESETS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  title={p.desc}
                  onClick={() => applyPreset(p.thresholds)}
                  className="pressable rounded-pill border border-lineStrong/80 bg-panelSolid px-2.5 py-1 text-micro font-medium text-inkSoft hover:border-accent/50 hover:bg-accentSoft/60 hover:text-accentStrong"
                >
                  {p.label}
                </button>
              ))}
              {savedPresets.map((sp) => (
                <span
                  key={sp.id}
                  className="inline-flex items-center rounded-pill border border-accent/40 bg-accentSoft/40 pl-2.5 pr-1 py-0.5 text-micro font-medium text-accentStrong"
                >
                  <button
                    type="button"
                    onClick={() => applyPreset(sp.thresholds)}
                    className="pressable hover:underline"
                  >
                    {sp.name}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeletePreset(sp.id)}
                    aria-label={`删除预设 ${sp.name}`}
                    className="ml-1 rounded-full p-0.5 text-muted hover:text-negative"
                  >
                    <Trash2 className="h-3 w-3" aria-hidden />
                  </button>
                </span>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <input
                value={presetDraftName}
                onChange={(e) => setPresetDraftName(e.target.value)}
                placeholder="保存当前门槛为常用预设（如：港股低估值）"
                className="h-7 w-60 rounded-control border border-line bg-panelSolid px-2 text-micro text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none"
              />
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={handleSavePreset}
                icon={<BookmarkPlus className="h-3.5 w-3.5 text-accent" />}
              >
                保存预设
              </Button>
            </div>
          </div>

          <form
            className="grid gap-2.5 border-t border-line/70 px-4 py-3 sm:grid-cols-2 lg:grid-cols-4"
            onSubmit={(e) => {
              e.preventDefault();
              scan(form, false);
            }}
          >
            <GroupLabel>评分门槛</GroupLabel>
            <Field label="最低投资价值评分" hint="0–100">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.min_investment_score}
                onChange={(e) => patch({ min_investment_score: e.target.value })}
              />
            </Field>
            <Field label="最低交易时机评分" hint="0–100">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.min_timing_score}
                onChange={(e) => patch({ min_timing_score: e.target.value })}
              />
            </Field>
            <Field label="最高风险评分" hint="越低越安全">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.max_risk_score}
                onChange={(e) => patch({ max_risk_score: e.target.value })}
              />
            </Field>
            <Field label="最低综合评分" hint="0–100">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.min_composite_score}
                onChange={(e) => patch({ min_composite_score: e.target.value })}
              />
            </Field>

            <GroupLabel>估值上限与瞬时排序</GroupLabel>
            <Field label="最高市盈率 PE" hint="加密资产不适用">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.max_pe}
                onChange={(e) => patch({ max_pe: e.target.value })}
              />
            </Field>
            <Field label="最高市净率 PB" hint="加密资产不适用">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.max_pb}
                onChange={(e) => patch({ max_pb: e.target.value })}
              />
            </Field>
            <Field label="排序字段">
              <select
                className={INPUT}
                value={form.sort_by}
                onChange={(e) => handleSortFieldChange(e.target.value)}
              >
                {SORT_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </Field>
            <div className="flex items-end gap-1.5">
              <Button type="submit" variant="primary" loading={busy} className="flex-1">
                应用筛选
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  const resetState: FormState = { ...DEFAULT_THRESHOLDS, pool: form.pool };
                  setForm(resetState);
                  scan(resetState, false);
                }}
                title="恢复当前股票池默认门槛"
              >
                重置
              </Button>
            </div>
          </form>
        </Collapsible>
      </Card>

      <Card variant="dense">
        <CardHeader
          title="筛选结果"
          description={
            <span className="text-micro text-muted">
              列表仅代表符合当前定量条件，点击标的核对完整证据链；带箭头的列头支持瞬时切换升降序。
            </span>
          }
          aside={
            result.state === "ready" ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill
                  tone={result.data.status === "OK" ? "positive" : "caution"}
                  title={
                    result.data.status === "OK"
                      ? "股票池内全部标的均已完成评估"
                      : "部分标的评分失败，结论不覆盖它们"
                  }
                >
                  {result.data.status === "OK" ? "评估完整" : "部分覆盖"}
                </Pill>
                <span className="text-micro text-muted">
                  命中 <span className="num font-semibold text-ink">{sortedItems.length}</span> /{" "}
                  <span className="num">{result.data.evaluated_count}</span>
                </span>
              </div>
            ) : null
          }
        />

        {result.state === "idle" || result.state === "loading" ? (
          <LoadingBlock label={`正在扫描 ${activePoolLabel} 行情、财务估值与三维护航评分…`} rows={5} />
        ) : null}

        {result.state === "error" ? (
          <ErrorBlock
            title="筛选失败"
            message={`${result.error}${result.code ? `（${result.code}）` : ""}。此时「0 个结果」不代表没有符合条件的标的。`}
            retrying={rescanning}
            onRetry={() => scan(form, true)}
          />
        ) : null}

        {result.state === "ready" ? (
          <div className={clsx("transition-opacity duration-fast", rescanning && "opacity-60")}>
            {result.data.status === "PARTIAL" ? (
              <div className="px-4 pb-2">
                <Notice
                  tone="warn"
                  title={`${result.data.failed_count} 只标的评分失败，未纳入本次筛选`}
                >
                  <div className="text-micro">
                    <span className="num text-inkSoft">
                      {(result.data.errors || []).slice(0, 8).map((e) => e.symbol).join("、")}
                    </span>
                    {(result.data.errors?.length ?? 0) > 8
                      ? ` 等共 ${result.data.errors?.length ?? 0} 只`
                      : ""}
                    ：{(result.data.errors || [])[0]?.message || "数据源未返回有效行情"}
                  </div>
                </Notice>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-micro text-muted">
              <Stat label="股票池" value={result.data.total_scanned} />
              <Stat label="已评估" value={result.data.evaluated_count} />
              <Stat label="失败" value={result.data.failed_count} />
              <Stat label="命中" value={sortedItems.length} />
              <span className="num ml-auto">更新于 {formatDateTime(result.data.as_of) || "—"}</span>
            </div>

            {excludedRows.length > 0 ? (
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line px-4 py-1.5 text-micro text-muted">
                <span className="text-inkSoft">未命中原因分布：</span>
                {excludedRows.map((r) => (
                  <span key={r.key}>
                    {r.label} <span className="num text-inkSoft">{r.count}</span>
                  </span>
                ))}
              </div>
            ) : null}

            {sortedItems.length === 0 ? (
              <div className="space-y-3 pb-3">
                <EmptyBlock
                  title="没有标的满足当前筛选门槛"
                  description={
                    result.data.failed_count > 0
                      ? `另有 ${result.data.failed_count} 只标的数据缺失未参与筛选；点击「查看全部标的」无需重新扫描即可瞬时展开全池排序。`
                      : "当前门槛较严格，可点击「查看全部标的」瞬时展开完整评分榜，或参考下方最接近门槛的观察候选。"
                  }
                  action={
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => applyPreset(PRESETS[0].thresholds)}
                      >
                        查看全部标的（瞬时展开）
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => applyPreset(DEFAULT_THRESHOLDS)}
                      >
                        恢复默认门槛
                      </Button>
                    </div>
                  }
                />
              </div>
            ) : (
              <div
                ref={screenerScrollRef}
                className="max-h-[680px] w-full max-w-full overflow-auto"
                data-virtualized-rows={sortedItems.length}
              >
                <table className="w-full min-w-[640px] border-collapse text-body">
                  <thead className="sticky top-0 z-20">
                    <tr>
                      <Th className="sticky left-0 z-30 bg-panelSolid/95 backdrop-blur-sm">标的与核心驱动</Th>
                      <Th align="right">现价</Th>
                      <Th align="right">涨跌</Th>
                      <SortableTh
                        label="市值"
                        col="market_cap"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="PE"
                        col="pe_ratio"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="PB"
                        col="pb_ratio"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="投资"
                        col="investment_score"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="时机"
                        col="timing_score"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="风险"
                        col="risk_score"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <SortableTh
                        label="综合"
                        col="composite_score"
                        activeCol={appliedForm.sort_by}
                        desc={appliedForm.sort_desc}
                        onToggle={toggleColumnSort}
                      />
                      <Th align="right">数据质量</Th>
                      <Th align="right">自选</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {virtualRows.length > 0 ? (
                      <>
                        {virtualPaddingTop > 0 ? (
                          <tr aria-hidden>
                            <td colSpan={12} style={{ height: `${virtualPaddingTop}px`, padding: 0, border: 0 }} />
                          </tr>
                        ) : null}
                        {virtualRows.map((vRow) => {
                          const item = sortedItems[vRow.index];
                          if (!item) return null;
                          const key = item.symbol.toUpperCase();
                          return (
                            <ScreenerRow
                              key={item.symbol}
                              item={item}
                              inWatch={watchSet.has(key)}
                              watchBusy={watchBusySym === key}
                              canAccessPrivate={canAccessPrivate}
                              onToggleWatch={() => toggleWatch(item.symbol)}
                            />
                          );
                        })}
                        {virtualPaddingBottom > 0 ? (
                          <tr aria-hidden>
                            <td colSpan={12} style={{ height: `${virtualPaddingBottom}px`, padding: 0, border: 0 }} />
                          </tr>
                        ) : null}
                      </>
                    ) : (
                      sortedItems.slice(0, 40).map((item) => {
                        const key = item.symbol.toUpperCase();
                        return (
                          <ScreenerRow
                            key={item.symbol}
                            item={item}
                            inWatch={watchSet.has(key)}
                            watchBusy={watchBusySym === key}
                            canAccessPrivate={canAccessPrivate}
                            onToggleWatch={() => toggleWatch(item.symbol)}
                          />
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {/* P1-03 / T12: Near-Miss Candidates when strict filters leave 0 or <= 2 matches */}
            {sortedItems.length <= 2 && clientEval.nearMisses.length > 0 ? (
              <div className="border-t border-line px-4 py-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="text-label font-semibold text-ink">
                      最接近当前门槛的观察候选（差距最小 Top {clientEval.nearMisses.length}）
                    </span>
                    <span className="ml-2 text-micro text-muted">
                      仅用于辅助判断门槛是否过严，不自动视作命中
                    </span>
                  </div>
                  <Badge tone="caution">门槛边界参考</Badge>
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {clientEval.nearMisses.map((nm) => (
                    <Link
                      key={nm.symbol}
                      href={`/stock/${encodeURIComponent(nm.symbol)}`}
                      className="rounded-control border border-line bg-panelAlt/60 p-2.5 transition-colors duration-fast hover:border-accent/50"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="num text-label font-semibold text-ink">
                          {nm.symbol}{" "}
                          <span className="font-normal text-micro text-muted">{nm.name}</span>
                        </span>
                        <span className="num text-micro font-semibold text-accentStrong">
                          综合 {fmtNumber(nm.composite_score, 0)}
                        </span>
                      </div>
                      <div className="mt-1 flex flex-wrap gap-1 text-nano text-caution">
                        {(nm.miss_reasons || []).map((r: string, idx: number) => (
                          <span key={idx} className="rounded bg-cautionSoft/60 px-1.5 py-0.5">
                            {r}
                          </span>
                        ))}
                      </div>
                    </Link>
                  ))}
                </div>
              </div>
            ) : null}

            {result.data.score_note ? (
              <div className="border-t border-line px-4 py-2.5">
                <Notice tone="info" title="评分口径与数据完整性说明">
                  <span className="text-micro">{result.data.score_note}</span>
                </Notice>
              </div>
            ) : null}
          </div>
        ) : null}
      </Card>

      {/* v4.6 Multi-Horizon Theme Rotation & Volume/Price Anomaly Observation Radar */}
      <PatternRadarPanel watchlistGroups={watchlistGroups} />
      <ThemeRotationCard />
      <AnomalyRadarCard limit={8} />
    </div>
  );
}

function CapBadge({ ok, naLabel = "规划/降级" }: { ok: boolean; naLabel?: string }) {
  if (ok) return <Badge tone="positive">已支持</Badge>;
  return <Badge tone="neutral">{naLabel}</Badge>;
}

function SortableTh({
  label,
  col,
  activeCol,
  desc,
  onToggle,
}: {
  label: string;
  col: string;
  activeCol: string;
  desc: boolean;
  onToggle: (c: string) => void;
}) {
  const active = activeCol === col;
  return (
    <Th align="right">
      <button
        type="button"
        onClick={() => onToggle(col)}
        className={clsx(
          "pressable inline-flex items-center justify-end gap-0.5 font-semibold hover:text-accentStrong",
          active ? "text-accentStrong" : "text-muted",
        )}
      >
        <span>{label}</span>
        {active ? (
          desc ? (
            <ArrowDown className="h-3 w-3" aria-hidden />
          ) : (
            <ArrowUp className="h-3 w-3" aria-hidden />
          )
        ) : null}
      </button>
    </Th>
  );
}

function ScreenerRow({
  item,
  inWatch,
  watchBusy,
  canAccessPrivate,
  onToggleWatch,
}: {
  item: ScreenerItem;
  inWatch: boolean;
  watchBusy: boolean;
  canAccessPrivate: boolean;
  onToggleWatch: () => void;
}) {
  const unavailable = item.score_status === "UNAVAILABLE";
  const scoreTitle = unavailable ? "数据源未返回足够输入，该标的没有可用评分" : undefined;
  const ccy = item.currency || inferCurrencyFromSymbol(item.symbol);
  const valApplicable = item.valuation_applicable !== false;
  const incompleteTitle =
    item.inputs_complete === false
      ? `部分输入暂缺（${[item.fundamentals_status, item.risk_inputs_status].filter(Boolean).join(" / ") || "财务或波动率项"}），已按 50 分中性先验处理`
      : undefined;

  return (
    <tr className="group transition-colors duration-fast hover:bg-accent/[0.04]">
      <Td className="sticky left-0 z-10 bg-panelSolid/95 backdrop-blur-sm">
        <Link href={`/stock/${encodeURIComponent(item.symbol)}`} className="block">
          <div className="flex flex-wrap items-baseline gap-1.5">
            <span className="num text-label font-semibold text-ink group-hover:text-accentStrong">
              {item.symbol}
            </span>
            <span className="max-w-[11rem] truncate text-micro text-muted">{item.name}</span>
            {unavailable ? (
              <Pill tone="negative" title={scoreTitle}>
                <AlertTriangle className="h-2.5 w-2.5" aria-hidden />
                无评分
              </Pill>
            ) : item.inputs_complete === false ? (
              <Pill tone="caution" title={incompleteTitle}>
                含缺省中性项
              </Pill>
            ) : null}
          </div>
          {item.primary_driver_zh ? (
            <div className="mt-0.5 max-w-[16rem] truncate text-nano text-muted">
              {item.primary_driver_zh}
            </div>
          ) : null}
        </Link>
      </Td>
      <Td align="right" className="num text-ink">
        {item.price && item.price > 0 ? fmtMoney(item.price, 2, ccy) : "—"}
      </Td>
      <Td align="right">
        <DeltaText value={item.price && item.price > 0 ? item.change_percent : null} />
      </Td>
      <Td align="right" className="num text-muted">
        {item.market_cap && item.market_cap > 0 ? fmtCompact(item.market_cap, ccy) : "—"}
      </Td>
      <Td align="right" className="num text-muted">
        {!valApplicable ? (
          <span className="text-mutedSoft" title="加密现货资产无公司财报市盈率">
            N/A
          </span>
        ) : item.pe_ratio != null && item.pe_ratio > 0 ? (
          fmtNumber(item.pe_ratio, 1)
        ) : item.pe_ratio != null && item.pe_ratio < 0 ? (
          <span className="text-caution" title={`TTM 市盈率为负（${item.pe_ratio.toFixed(1)}）`}>
            亏损
          </span>
        ) : (
          "—"
        )}
      </Td>
      <Td align="right" className="num text-muted">
        {!valApplicable ? (
          <span className="text-mutedSoft" title="加密现货资产无公司财报市净率">
            N/A
          </span>
        ) : item.pb_ratio != null && item.pb_ratio > 0 ? (
          fmtNumber(item.pb_ratio, 2)
        ) : (
          "—"
        )}
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.investment_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.timing_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num text-inkSoft">
        <Score value={item.risk_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right" className="num font-semibold text-ink">
        <Score value={item.composite_score} unavailable={unavailable} title={scoreTitle} />
      </Td>
      <Td align="right">
        <QualityBadge quality={item.price_quality} asOf={item.price_as_of} />
      </Td>
      <Td align="right">
        <button
          type="button"
          disabled={watchBusy}
          onClick={onToggleWatch}
          aria-pressed={canAccessPrivate ? inWatch : undefined}
          aria-label={
            !canAccessPrivate
              ? `登录后可将 ${item.symbol} 加入个人自选`
              : inWatch
                ? `从自选移除 ${item.symbol}`
                : `将 ${item.symbol} 加入自选`
          }
          title={
            !canAccessPrivate
              ? "登录后可保存到个人自选池"
              : inWatch
                ? "已在自选（点击移除）"
                : "一键加入自选"
          }
          className={clsx(
            "pressable inline-flex h-7 w-7 items-center justify-center rounded-full disabled:opacity-45",
            !canAccessPrivate
              ? "text-mutedSoft hover:bg-panelAlt hover:text-accent"
              : inWatch
                ? "bg-cautionSoft/90 text-caution"
                : "text-mutedSoft hover:bg-panelAlt hover:text-caution",
          )}
        >
          {!canAccessPrivate ? (
            <Lock className="h-3 w-3" aria-hidden />
          ) : (
            <Star className={clsx("h-3.5 w-3.5", inWatch && "fill-current")} aria-hidden />
          )}
        </button>
      </Td>
    </tr>
  );
}

function Score({
  value,
  unavailable,
  title,
}: {
  value: number;
  unavailable: boolean;
  title?: string;
}) {
  if (unavailable) {
    return (
      <span className="text-muted" title={title}>
        —
      </span>
    );
  }
  return <>{fmtNumber(value, 0)}</>;
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <span>
      {label} <span className="num text-label font-semibold text-ink">{value}</span>
    </span>
  );
}

function GroupLabel({ children }: { children: ReactNode }) {
  return (
    <div className="col-span-full pt-0.5 text-nano font-semibold uppercase tracking-wide text-muted">
      {children}
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block min-w-0 space-y-1">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-micro font-medium text-inkSoft">{label}</span>
        {hint ? <span className="text-nano text-muted">{hint}</span> : null}
      </div>
      {children}
    </label>
  );
}

function num(raw: string): number | undefined {
  const trimmed = raw.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

function compact(filters: ScreenerFilters): ScreenerFilters {
  const out: ScreenerFilters = {};
  (Object.keys(filters) as (keyof ScreenerFilters)[]).forEach((k) => {
    const v = filters[k];
    if (v !== undefined) {
      // @ts-expect-error narrow assignment
      out[k] = v;
    }
  });
  return out;
}
