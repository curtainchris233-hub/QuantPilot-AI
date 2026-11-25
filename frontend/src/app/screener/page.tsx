"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import Link from "next/link";
import clsx from "clsx";
import { AlertTriangle, ArrowDown, ArrowUp, Filter, RefreshCw, Star } from "lucide-react";
import {
  ApiError,
  addWatchlistItem,
  fetchScreener,
  fetchScreenerUniverse,
  fetchWatchlist,
  removeWatchlistItem,
  type ScreenerFilters,
  type ScreenerItem,
  type ScreenerResult,
} from "@/lib/api";
import {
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

const DENSE_TABLE = "[&_th]:py-1.5";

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
  { value: "market_cap", label: "市值" },
];

const EXCLUDED_LABEL: Record<string, string> = {
  investment: "投资评分未达标",
  timing: "时机评分未达标",
  risk: "风险评分过高",
  composite: "综合评分未达标",
  pe: "估值（PE）超出上限",
  no_price: "缺少价格数据",
};

type FormState = {
  min_investment_score: string;
  min_timing_score: string;
  max_risk_score: string;
  min_composite_score: string;
  max_pe: string;
  sort_by: string;
  sort_desc: boolean;
};

const DEFAULT_FORM: FormState = {
  min_investment_score: "60",
  min_timing_score: "50",
  max_risk_score: "65",
  min_composite_score: "60",
  max_pe: "",
  sort_by: "composite_score",
  sort_desc: true,
};

const PRESETS: { id: string; label: string; desc: string; form: FormState }[] = [
  {
    id: "all",
    label: "查看全部",
    desc: "不设门槛，浏览完整横截面评分榜",
    form: {
      min_investment_score: "",
      min_timing_score: "",
      max_risk_score: "",
      min_composite_score: "",
      max_pe: "",
      sort_by: "composite_score",
      sort_desc: true,
    },
  },
  {
    id: "value",
    label: "稳健价值",
    desc: "投资价值 ≥ 70 · 风险 ≤ 60 · PE ≤ 35",
    form: {
      min_investment_score: "70",
      min_timing_score: "",
      max_risk_score: "60",
      min_composite_score: "55",
      max_pe: "35",
      sort_by: "investment_score",
      sort_desc: true,
    },
  },
  {
    id: "momentum",
    label: "趋势强势",
    desc: "交易时机 ≥ 60 · 综合 ≥ 55",
    form: {
      min_investment_score: "",
      min_timing_score: "60",
      max_risk_score: "75",
      min_composite_score: "55",
      max_pe: "",
      sort_by: "timing_score",
      sort_desc: true,
    },
  },
  {
    id: "defensive",
    label: "低风险防守",
    desc: "风险 ≤ 50，按风险从低到高排序",
    form: {
      min_investment_score: "50",
      min_timing_score: "",
      max_risk_score: "50",
      min_composite_score: "",
      max_pe: "",
      sort_by: "risk_score",
      sort_desc: false,
    },
  },
];

const INPUT =
  "num w-full rounded-control border border-lineStrong bg-white px-2.5 py-1.5 text-label text-ink outline-none focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

function sortKeyValue(item: ScreenerItem, key: string): number | null {
  if (item.score_status === "UNAVAILABLE" && key !== "market_cap") return null;
  switch (key) {
    case "investment_score":
      return item.investment_score ?? null;
    case "timing_score":
      return item.timing_score ?? null;
    case "risk_score":
      return item.risk_score ?? null;
    case "market_cap":
      return item.market_cap ?? null;
    default:
      return item.composite_score ?? null;
  }
}

export default function ScreenerPage() {
  const { toast } = useToast();
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [universe, setUniverse] = useState<{ symbols: string[]; count: number } | null>(null);
  const [universeFailed, setUniverseFailed] = useState(false);
  const [result, setResult] = useState<LoadState>({ state: "idle" });
  const [rescanning, setRescanning] = useState(false);
  const [watchSet, setWatchSet] = useState<Set<string>>(new Set());
  const [watchBusySym, setWatchBusySym] = useState<string | null>(null);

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
    try {
      const res = await fetchWatchlist();
      setWatchSet(new Set((res.items || []).map((i) => i.canonical_symbol.toUpperCase())));
    } catch {
      /* optional */
    }
  }, []);

  useEffect(() => {
    loadUniverse();
    loadWatchlist();
  }, [loadUniverse, loadWatchlist]);

  const scan = useCallback(async (f: FormState) => {
    setRescanning(true);
    setResult((prev) => (prev.state === "ready" ? prev : { state: "loading" }));
    const filters: ScreenerFilters = {
      min_investment_score: num(f.min_investment_score),
      min_timing_score: num(f.min_timing_score),
      max_risk_score: num(f.max_risk_score),
      min_composite_score: num(f.min_composite_score),
      max_pe: num(f.max_pe),
      sort_by: f.sort_by,
      sort_desc: f.sort_desc,
    };
    try {
      const data = await fetchScreener(compact(filters));
      setResult({ state: "ready", data });
    } catch (e) {
      const err = e as ApiError;
      setResult({ state: "error", error: err.message, code: err.code });
    } finally {
      setRescanning(false);
    }
  }, []);

  useEffect(() => {
    scan(DEFAULT_FORM);
  }, [scan]);

  const patch = (next: Partial<FormState>) => setForm((prev) => ({ ...prev, ...next }));

  // Auto-select ascending when sorting by risk_score (lower risk = safer first!)
  const handleSortFieldChange = (nextField: string) => {
    patch({
      sort_by: nextField,
      sort_desc: nextField === "risk_score" ? false : true,
    });
  };

  // Clickable table column header for instant zero-wait client-side re-sorting
  const toggleColumnSort = (col: string) => {
    setForm((prev) =>
      prev.sort_by === col
        ? { ...prev, sort_desc: !prev.sort_desc }
        : { ...prev, sort_by: col, sort_desc: col === "risk_score" ? false : true },
    );
  };

  const applyPreset = (preset: (typeof PRESETS)[number]) => {
    setForm(preset.form);
    scan(preset.form);
  };

  const toggleWatch = async (symbol: string) => {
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

  // Instant client-side re-sorting whenever sort_by / sort_desc changes (missing/UNAVAILABLE always sink to bottom)
  const sortedItems = useMemo(() => {
    if (result.state !== "ready") return [];
    const items = [...result.data.items];
    items.sort((a, b) => {
      const va = sortKeyValue(a, form.sort_by);
      const vb = sortKeyValue(b, form.sort_by);
      const aMissing = va === null || !Number.isFinite(va);
      const bMissing = vb === null || !Number.isFinite(vb);
      if (aMissing && bMissing) return a.symbol.localeCompare(b.symbol);
      if (aMissing) return 1;
      if (bMissing) return -1;
      if (va === vb) return a.symbol.localeCompare(b.symbol);
      return form.sort_desc ? vb - va : va - vb;
    });
    return items;
  }, [result, form.sort_by, form.sort_desc]);

  const excludedRows = useMemo(() => {
    if (result.state !== "ready") return [];
    const ex = result.data.excluded || {};
    return Object.entries(ex)
      .filter(([, v]) => v > 0)
      .map(([k, v]) => ({ key: k, label: EXCLUDED_LABEL[k] || k, count: v }));
  }, [result]);

  const activeFilterSummary = useMemo(() => {
    const parts: string[] = [];
    if (form.min_investment_score) parts.push(`价值 ≥ ${form.min_investment_score}`);
    if (form.min_timing_score) parts.push(`时机 ≥ ${form.min_timing_score}`);
    if (form.max_risk_score) parts.push(`风险 ≤ ${form.max_risk_score}`);
    if (form.min_composite_score) parts.push(`综合 ≥ ${form.min_composite_score}`);
    if (form.max_pe) parts.push(`PE ≤ ${form.max_pe}`);
    return parts.length ? parts.join(" · ") : "无门槛（全量横截面）";
  }, [form]);

  const busy = result.state === "loading" || rescanning;

  return (
    <div className={`space-y-3 ${DENSE_TABLE}`}>
      <PageHead
        title="选股雷达"
        subtitle="按投资价值、交易时机与风险三个独立维度扫描排序，点击列头可瞬时重排，不构成买入建议。"
        meta={
          universe ? (
            <span className="text-micro text-muted">
              股票池 <span className="num text-inkSoft">{universe.count}</span> 只 ·{" "}
              {universe.symbols.slice(0, 8).join("、")}
              {universe.count > 8 ? " 等" : ""}
            </span>
          ) : universeFailed ? (
            <span className="text-micro text-muted">
              股票池元信息不可用
              <button
                type="button"
                onClick={loadUniverse}
                className="ml-1.5 text-accent underline-offset-2 hover:underline"
              >
                重试
              </button>
            </span>
          ) : null
        }
        action={
          <Button
            variant="secondary"
            size="sm"
            onClick={() => scan(form)}
            loading={busy}
            icon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            刷新扫描
          </Button>
        }
      />

      <Card>
        <CardHeader
          title={
            <span className="flex flex-wrap items-center gap-2 text-body">
              <Filter className="h-3.5 w-3.5 text-accent" aria-hidden />
              <span>筛选条件</span>
              {!filtersOpen ? (
                <span className="text-micro font-normal text-muted">· {activeFilterSummary}</span>
              ) : null}
            </span>
          }
          description={
            filtersOpen ? (
              <span className="text-micro text-muted">
                先选一键预设或按需调整门槛；切换排序字段与方向立即生效，无需重复等待后端扫描。
              </span>
            ) : undefined
          }
          aside={
            <Button size="sm" variant="ghost" onClick={() => setFiltersOpen((v) => !v)}>
              <ChevronToggle open={filtersOpen} />
              {filtersOpen ? "收起条件" : "展开调整"}
            </Button>
          }
        />

        <Collapsible open={filtersOpen}>
          <div className="border-t border-line px-4 pt-3">
            {/* One-Click Presets */}
            <div className="flex flex-wrap items-center gap-1.5 pb-2.5">
              <span className="text-micro font-medium text-muted">快捷策略预设：</span>
              {PRESETS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  title={p.desc}
                  onClick={() => applyPreset(p)}
                  className="pressable rounded-pill border border-lineStrong/80 bg-white/85 px-2.5 py-1 text-micro font-medium text-inkSoft hover:border-accent/50 hover:bg-accentSoft/60 hover:text-accentStrong"
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          <form
            className="grid gap-2.5 border-t border-line/70 px-4 py-3 sm:grid-cols-2 lg:grid-cols-4"
            onSubmit={(e) => {
              e.preventDefault();
              scan(form);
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

            <GroupLabel>估值与瞬时排序</GroupLabel>
            <Field label="最高市盈率 PE" hint="留空不限制">
              <input
                className={INPUT}
                inputMode="decimal"
                placeholder="不限"
                value={form.max_pe}
                onChange={(e) => patch({ max_pe: e.target.value })}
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
            <Field label="排序方向">
              <select
                className={INPUT}
                value={form.sort_desc ? "desc" : "asc"}
                onChange={(e) => patch({ sort_desc: e.target.value === "desc" })}
              >
                <option value="desc">从高到低</option>
                <option value="asc">从低到高</option>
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
                  setForm(DEFAULT_FORM);
                  scan(DEFAULT_FORM);
                }}
                title="恢复默认筛选条件"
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
              列表仅代表符合条件，请点入个股核对证据链；点击任意带箭头的表头可瞬时切换排序。
            </span>
          }
          aside={
            result.state === "ready" ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill
                  tone={result.data.status === "OK" ? "positive" : "caution"}
                  title={
                    result.data.status === "OK"
                      ? "股票池内全部标的都完成了评估"
                      : "部分标的评分失败，结论不覆盖它们"
                  }
                >
                  {result.data.status === "OK" ? "评估完整" : "评估不完整"}
                </Pill>
                <span className="text-micro text-muted">
                  命中 <span className="num font-semibold text-ink">{result.data.matches_count}</span>
                </span>
              </div>
            ) : null
          }
        />

        {result.state === "idle" || result.state === "loading" ? (
          <LoadingBlock label="正在拉取行情并按规则评分，首次执行可能需要十余秒…" rows={5} />
        ) : null}

        {result.state === "error" ? (
          <ErrorBlock
            title="筛选失败"
            message={`${result.error}${result.code ? `（${result.code}）` : ""}。此时「0 个结果」不代表没有符合条件的股票。`}
            retrying={rescanning}
            onRetry={() => scan(form)}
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
              <Stat label="命中" value={result.data.matches_count} />
              <span className="num ml-auto">更新于 {formatDateTime(result.data.as_of) || "—"}</span>
            </div>

            {excludedRows.length > 0 ? (
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-line px-4 py-1.5 text-micro text-muted">
                <span className="text-inkSoft">被排除</span>
                {excludedRows.map((r) => (
                  <span key={r.key}>
                    {r.label} <span className="num text-inkSoft">{r.count}</span>
                  </span>
                ))}
              </div>
            ) : null}

            {sortedItems.length === 0 ? (
              <EmptyBlock
                title="没有标的满足当前条件"
                description={
                  result.data.failed_count > 0
                    ? `另有 ${result.data.failed_count} 只标的数据缺失未参与筛选，可一键查看全量榜单或放宽门槛。`
                    : "当前门槛较严格，可点击「查看全部标的」浏览完整评分排序。"
                }
                action={
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="primary" onClick={() => applyPreset(PRESETS[0])}>
                      查看全部标的
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setForm(DEFAULT_FORM);
                        scan(DEFAULT_FORM);
                      }}
                    >
                      恢复默认条件
                    </Button>
                  </div>
                }
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th align="right">价格</Th>
                    <Th align="right">涨跌</Th>
                    <SortableTh
                      label="市值"
                      col="market_cap"
                      activeCol={form.sort_by}
                      desc={form.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <Th align="right">PE</Th>
                    <SortableTh
                      label="投资"
                      col="investment_score"
                      activeCol={form.sort_by}
                      desc={form.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="时机"
                      col="timing_score"
                      activeCol={form.sort_by}
                      desc={form.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="风险"
                      col="risk_score"
                      activeCol={form.sort_by}
                      desc={form.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <SortableTh
                      label="综合"
                      col="composite_score"
                      activeCol={form.sort_by}
                      desc={form.sort_desc}
                      onToggle={toggleColumnSort}
                    />
                    <Th align="right">数据</Th>
                    <Th align="right">自选</Th>
                  </tr>
                </thead>
                <tbody>
                  {sortedItems.map((item) => {
                    const key = item.symbol.toUpperCase();
                    return (
                      <ScreenerRow
                        key={item.symbol}
                        item={item}
                        inWatch={watchSet.has(key)}
                        watchBusy={watchBusySym === key}
                        onToggleWatch={() => toggleWatch(item.symbol)}
                      />
                    );
                  })}
                </tbody>
              </TableWrap>
            )}

            {result.data.score_note ? (
              <div className="border-t border-line px-4 py-2.5">
                <Notice tone="info" title="评分口径说明">
                  <span className="text-micro">{result.data.score_note}</span>
                </Notice>
              </div>
            ) : null}
          </div>
        ) : null}
      </Card>
    </div>
  );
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
  onToggleWatch,
}: {
  item: ScreenerItem;
  inWatch: boolean;
  watchBusy: boolean;
  onToggleWatch: () => void;
}) {
  const unavailable = item.score_status === "UNAVAILABLE";
  const scoreTitle = unavailable ? "数据源未返回足够输入，该标的没有可用评分" : undefined;
  const ccy = inferCurrencyFromSymbol(item.symbol);

  return (
    <tr className="group transition-colors duration-fast hover:bg-accent/[0.04]">
      <Td>
        <Link href={`/stock/${encodeURIComponent(item.symbol)}`} className="inline-flex items-baseline gap-1.5">
          <span className="num text-label font-semibold text-ink group-hover:text-accentStrong">
            {item.symbol}
          </span>
          <span className="max-w-[14rem] truncate text-micro text-muted">{item.name}</span>
          {unavailable ? (
            <Pill tone="negative" title={scoreTitle}>
              <AlertTriangle className="h-2.5 w-2.5" aria-hidden />
              无评分
            </Pill>
          ) : null}
        </Link>
      </Td>
      <Td align="right" className="num text-ink">
        {item.price ? fmtMoney(item.price, 2, ccy) : "—"}
      </Td>
      <Td align="right">
        <DeltaText value={item.price ? item.change_percent : null} />
      </Td>
      <Td align="right" className="num text-muted">
        {fmtCompact(item.market_cap, ccy)}
      </Td>
      <Td align="right" className="num text-muted">
        {item.pe_ratio ? fmtNumber(item.pe_ratio, 1) : "—"}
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
          aria-pressed={inWatch}
          aria-label={inWatch ? `从自选移除 ${item.symbol}` : `将 ${item.symbol} 加入自选`}
          title={inWatch ? "已在自选（点击移除）" : "一键加入自选"}
          className={clsx(
            "pressable inline-flex h-7 w-7 items-center justify-center rounded-full disabled:opacity-45",
            inWatch
              ? "bg-cautionSoft/90 text-caution"
              : "text-mutedSoft hover:bg-panelAlt hover:text-caution",
          )}
        >
          <Star className={clsx("h-3.5 w-3.5", inWatch && "fill-current")} aria-hidden />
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
    <label className="block space-y-1">
      <div className="flex items-baseline justify-between gap-2">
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
