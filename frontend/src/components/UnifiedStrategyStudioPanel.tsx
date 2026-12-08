"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import { Code2, CopyPlus, Play, Search, SlidersHorizontal, Sparkles, Trash2 } from "lucide-react";
import {
  ApiError,
  createEngineSource,
  deleteEngineSource,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchStrategies,
  previewEngineIndicator,
  type EngineIndicatorPreviewResponse,
  type EngineLibraryItem,
  type EngineLibraryResponse,
  type EngineSourceItem,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtNumber,
} from "@/components/ui";
import { InfoTip, useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import { parseSavedDslRuleSeed, type DslRebalance, type DslWeightScheme } from "@/features/strategy/dslRuleSeed";

export type SingleBacktestPrefill = {
  symbol?: string;
  strategyId?: string;
  params?: Record<string, number | boolean | string>;
};

export type CreatorEditSeed =
  | {
      mode: "dsl";
      sourceId?: number;
      nameZh: string;
      universe?: string;
      filter?: string;
      orderBy?: string;
      topN?: number;
      rebalance?: DslRebalance;
      weightScheme?: DslWeightScheme;
      rawSourceCode?: string;
      parseWarnings?: string[];
    }
  | {
      mode: "sandbox";
      kind: "strategy_v2" | "indicator_v2";
      nameZh: string;
      sourceCode: string;
    };

type CategoryFilter = "all" | "strategies" | "indicators" | "saved";

function kindMeta(kind: string): { label: string; tone: "accent" | "neutral" | "positive" } {
  if (kind === "dsl_cross_section") return { label: "截面轮动规则", tone: "accent" };
  if (kind === "indicator_v2") return { label: "图表信号指标", tone: "positive" };
  return { label: "择时策略模板", tone: "neutral" };
}

/**
 * 只接受"后端确实注册过的策略 ID"，不再靠名字猜。
 *
 * 2026-12 审计修复：原来的 inferSingleStrategyId 会按 id 子串猜出
 * rsi_ema_scorecard / bollinger_mean_reversion（后端注册表里根本没有），
 * 猜不到就一律回落 ma_trend_cross —— 用户点的是 A 模板，跑的是 B 策略。
 * 现在只做**精确匹配**：模板 id / 保存源码的 template_id 必须等于
 * /api/backtest/strategies 返回的真实 id；匹配不上就明确提示并停止自动运行。
 */
function resolveRegisteredStrategyId(
  candidates: Array<string | number | null | undefined>,
  registeredIds: Set<string>,
): string | null {
  for (const candidate of candidates) {
    const id = String(candidate ?? "").trim();
    if (id && registeredIds.has(id)) return id;
  }
  return null;
}

export function UnifiedStrategyStudioPanel({
  defaultSymbol = "NVDA",
  onSendToPortfolio,
  onSendToSingleBacktest,
  onEditInCreator,
}: {
  defaultSymbol?: string;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
  onSendToSingleBacktest?: (prefill: SingleBacktestPrefill) => void;
  onEditInCreator?: (seed: CreatorEditSeed) => void;
}) {
  const { toast } = useToast();
  const { canMutate } = useViewer();

  const [library, setLibrary] = useState<EngineLibraryResponse | null>(null);
  const [loadingLibrary, setLoadingLibrary] = useState(true);
  const [sources, setSources] = useState<EngineSourceItem[]>([]);
  const [category, setCategory] = useState<CategoryFilter>("all");
  const [query, setQuery] = useState("");

  const [selectedItem, setSelectedItem] = useState<EngineLibraryItem | null>(null);
  const [selectedSource, setSelectedSource] = useState<EngineSourceItem | null>(null);
  const [paramValues, setParamValues] = useState<Record<string, number | boolean | string>>({});
  const [previewSymbol, setPreviewSymbol] = useState(defaultSymbol);
  const [indicatorPreview, setIndicatorPreview] = useState<EngineIndicatorPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [savingSource, setSavingSource] = useState(false);
  const registeredStrategyIdsRef = useRef<Set<string> | null>(null);

  /** 懒加载后端已注册策略 ID（失败时抛出，由调用方明确报错而不是瞎猜）。 */
  const loadRegisteredStrategyIds = useCallback(async (): Promise<Set<string>> => {
    if (registeredStrategyIdsRef.current) return registeredStrategyIdsRef.current;
    const list = await fetchStrategies();
    const ids = new Set(
      (Array.isArray(list) ? list : [])
        .map((item) => String(item?.id || "").trim())
        .filter((id) => id.length > 0),
    );
    registeredStrategyIdsRef.current = ids;
    return ids;
  }, []);

  const loadSources = () => {
    if (!canMutate) return;
    fetchEngineSources()
      .then((res) => setSources(res.items || []))
      .catch(() => {});
  };

  useEffect(() => {
    setLoadingLibrary(true);
    fetchEngineLibrary("all")
      .then((res) => {
        setLibrary(res);
        const first = res.strategies?.[0] || res.indicators?.[0] || null;
        if (first) {
          setSelectedItem(first);
          setSelectedSource(null);
          const initParams: Record<string, number | boolean | string> = {};
          first.params.forEach((p) => {
            initParams[p.name] = p.default;
          });
          setParamValues(initParams);
        }
      })
      .catch(() => {})
      .finally(() => setLoadingLibrary(false));
  }, []);

  useEffect(() => {
    loadSources();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canMutate]);

  const strategyTemplates = useMemo(() => library?.strategies || [], [library]);
  const indicatorTemplates = useMemo(() => library?.indicators || [], [library]);
  const totalBuiltIn = strategyTemplates.length + indicatorTemplates.length;

  const normalizedQuery = query.trim().toLowerCase();

  const filteredStrategies = useMemo(() => {
    if (category === "indicators" || category === "saved") return [];
    if (!normalizedQuery) return strategyTemplates;
    return strategyTemplates.filter(
      (item) =>
        item.name_zh.toLowerCase().includes(normalizedQuery) ||
        item.summary_plain_zh.toLowerCase().includes(normalizedQuery) ||
        item.id.toLowerCase().includes(normalizedQuery),
    );
  }, [category, normalizedQuery, strategyTemplates]);

  const filteredIndicators = useMemo(() => {
    if (category === "strategies" || category === "saved") return [];
    if (!normalizedQuery) return indicatorTemplates;
    return indicatorTemplates.filter(
      (item) =>
        item.name_zh.toLowerCase().includes(normalizedQuery) ||
        item.summary_plain_zh.toLowerCase().includes(normalizedQuery) ||
        item.id.toLowerCase().includes(normalizedQuery),
    );
  }, [category, normalizedQuery, indicatorTemplates]);

  const filteredSources = useMemo(() => {
    if (category === "strategies" || category === "indicators") return [];
    if (!normalizedQuery) return sources;
    return sources.filter(
      (src) =>
        src.name_zh.toLowerCase().includes(normalizedQuery) ||
        (src.summary_plain_zh || "").toLowerCase().includes(normalizedQuery),
    );
  }, [category, normalizedQuery, sources]);

  const selectTemplate = (item: EngineLibraryItem) => {
    setSelectedItem(item);
    setSelectedSource(null);
    setIndicatorPreview(null);
    const nextParams: Record<string, number | boolean | string> = {};
    item.params.forEach((p) => {
      nextParams[p.name] = p.default;
    });
    setParamValues(nextParams);
  };

  const selectSavedSource = (src: EngineSourceItem) => {
    setSelectedSource(src);
    setSelectedItem(null);
    setIndicatorPreview(null);
  };

  const handleBacktestTemplate = async (
    item: EngineLibraryItem,
    overrideParams?: Record<string, number | boolean | string>,
  ) => {
    const activeParams = overrideParams ?? paramValues;
    if (item.kind === "indicator_v2") {
      if (!onSendToSingleBacktest) return;
      const symbol = previewSymbol.trim().toUpperCase() || defaultSymbol;
      let registeredIds: Set<string>;
      try {
        registeredIds = await loadRegisteredStrategyIds();
      } catch (error) {
        toast({
          tone: "danger",
          title: "无法核验回测策略注册表",
          description:
            (error as ApiError)?.message ||
            "读取 /api/backtest/strategies 失败，已停止跳转，避免跑错策略。",
        });
        return;
      }
      const resolved = resolveRegisteredStrategyId([item.id], registeredIds);
      onSendToSingleBacktest({
        symbol,
        params: activeParams,
        ...(resolved ? { strategyId: resolved } : {}),
      });
      if (resolved) {
        toast({
          tone: "info",
          title: `已携带「${item.name_zh}」参数前往单股回测`,
          description: `使用已注册策略 ${resolved}。`,
        });
      } else {
        toast({
          tone: "warn",
          title: "该模板没有同名的已注册回测策略",
          description: `「${item.name_zh}」的模板 id 不在服务端策略注册表中，已带入标的与参数；请在「单股回测」手动选择策略后再运行（系统不会替你猜）。`,
        });
      }
      return;
    }
    if (onSendToPortfolio) {
      onSendToPortfolio({
        sourceMode: "template",
        templateId: item.id,
        kind: item.kind === "dsl_cross_section" ? "dsl_cross_section" : "strategy_v2",
        nameZh: item.name_zh,
        sourceCode: item.source_code,
        universeRef:
          item.default_universe ||
          (typeof item.dsl_spec?.universe === "string" ? item.dsl_spec.universe : undefined),
        benchmarkSymbol:
          item.benchmark_symbol ||
          (typeof item.dsl_spec?.benchmark_symbol === "string" ? item.dsl_spec.benchmark_symbol : undefined),
        params: activeParams,
        autoAction: "backtest",
      });
    }
  };

  const handleBacktestSavedSource = async (src: EngineSourceItem) => {
    if (src.kind === "indicator_v2") {
      if (!onSendToSingleBacktest) return;
      const symbol = previewSymbol.trim().toUpperCase() || defaultSymbol;
      let registeredIds: Set<string>;
      try {
        registeredIds = await loadRegisteredStrategyIds();
      } catch (error) {
        toast({
          tone: "danger",
          title: "无法核验回测策略注册表",
          description:
            (error as ApiError)?.message ||
            "读取 /api/backtest/strategies 失败，已停止跳转，避免跑错策略。",
        });
        return;
      }
      // 自定义指标源码不是策略：只有它显式声明了已注册的策略 ID 才允许带 ID 进回测。
      const resolved = resolveRegisteredStrategyId([src.template_id], registeredIds);
      const sourceParams: Record<string, string | number | boolean> = {};
      for (const [key, value] of Object.entries(src.params || {})) {
        if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
          sourceParams[key] = value;
        }
      }
      onSendToSingleBacktest({
        symbol,
        params: sourceParams,
        ...(resolved ? { strategyId: resolved } : {}),
      });
      if (resolved) {
        toast({
          tone: "info",
          title: `已携带「${src.name_zh}」前往单股回测`,
          description: `使用已注册策略 ${resolved}。`,
        });
      } else {
        toast({
          tone: "warn",
          title: "自定义指标源码不能直接在单股回测中运行",
          description:
            "回测只接受服务端已注册的策略 ID；已带入标的与参数，请在「单股回测」选择策略后再运行（不会用 MA 均线策略顶替）。",
        });
      }
      return;
    }
    if (onSendToPortfolio) {
      onSendToPortfolio({
        sourceMode: "user_source",
        sourceId: src.id,
        templateId: src.template_id || undefined,
        kind: src.kind === "dsl_cross_section" ? "dsl_cross_section" : "strategy_v2",
        nameZh: src.name_zh,
        sourceCode: src.source_code,
        universeRef: src.universe_ref || undefined,
        benchmarkSymbol: src.benchmark_symbol || undefined,
        params: src.params || {},
        autoAction: "backtest",
      });
    }
  };

  const handleOpenTemplateInCreator = (item: EngineLibraryItem) => {
    if (!onEditInCreator) return;
    if (item.kind === "dsl_cross_section" && item.dsl_spec) {
      onEditInCreator({
        mode: "dsl",
        nameZh: `${item.name_zh}（副本）`,
        universe: typeof item.dsl_spec.universe === "string" ? item.dsl_spec.universe : item.default_universe || undefined,
        filter: typeof item.dsl_spec.filter === "string" ? item.dsl_spec.filter : undefined,
        orderBy: typeof item.dsl_spec.order_by === "string" ? item.dsl_spec.order_by : undefined,
        topN: typeof item.dsl_spec.top_n === "number" ? item.dsl_spec.top_n : undefined,
        rebalance:
          item.dsl_spec.rebalance === "weekly" ||
          item.dsl_spec.rebalance === "monthly" ||
          item.dsl_spec.rebalance === "daily"
            ? item.dsl_spec.rebalance
            : undefined,
        weightScheme:
          item.dsl_spec.weight_scheme === "equal" ||
          item.dsl_spec.weight_scheme === "inverse_vol" ||
          item.dsl_spec.weight_scheme === "score_weighted"
            ? item.dsl_spec.weight_scheme
            : undefined,
      });
    } else {
      onEditInCreator({
        mode: "sandbox",
        kind: item.kind === "indicator_v2" ? "indicator_v2" : "strategy_v2",
        nameZh: `${item.name_zh}（副本）`,
        sourceCode: item.source_code,
      });
    }
  };

  const handlePreviewIndicator = async (item: EngineLibraryItem) => {
    setPreviewLoading(true);
    try {
      const res = await previewEngineIndicator({
        symbol: previewSymbol.trim().toUpperCase() || defaultSymbol,
        template_id: item.id,
        period: "1y",
        interval: "1d",
        params: paramValues,
      });
      setIndicatorPreview(res);
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "指标试跑失败" });
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleSaveSource = async (payload: Record<string, unknown>) => {
    if (!canMutate) {
      toast({ tone: "info", title: "保存个人策略需管理员登录或使用本地研究模式" });
      return;
    }
    setSavingSource(true);
    try {
      await createEngineSource(payload);
      toast({ tone: "success", title: "已保存到「我的已保存策略」" });
      loadSources();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "保存失败" });
    } finally {
      setSavingSource(false);
    }
  };

  const handleDeleteSource = async (id: number) => {
    try {
      await deleteEngineSource(id);
      toast({ tone: "success", title: "已移除该策略记录" });
      if (selectedSource?.id === id) setSelectedSource(null);
      loadSources();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "删除失败" });
    }
  };

  return (
    <div className="space-y-3">
      {/* Compact filter & search bar — zero nested tab mazes */}
      <div className="glass-card flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5 text-micro">
          <span className="inline-flex items-center gap-1 font-semibold text-ink">
            <Sparkles className="h-3.5 w-3.5 text-accent" aria-hidden />
            策略模板与规则库
            <InfoTip text="内置 20 套经核验的策略与图表信号模板，均支持中文规则解读、参数微调与一键带参数进入回测验证；如需编写自定义条件规则或 Python 脚本，可切换至「创建策略」。" />
          </span>
          <span className="mx-1 hidden h-3.5 w-px bg-line sm:inline-block" aria-hidden />
          {(
            [
              { id: "all", label: `全部 (${totalBuiltIn + sources.length})` },
              { id: "strategies", label: `策略模板 (${strategyTemplates.length || 12})` },
              { id: "indicators", label: `信号指标 (${indicatorTemplates.length || 8})` },
              { id: "saved", label: `已保存 (${sources.length})` },
            ] as { id: CategoryFilter; label: string }[]
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setCategory(item.id)}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 text-nano font-medium transition-colors duration-fast",
                category === item.id
                  ? "border-accent bg-accentSoft/70 text-accentStrong"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/40",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>

        <label className="relative flex w-full items-center sm:w-56">
          <Search className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-muted" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="筛选模板名称或规则关键词…"
            aria-label="筛选策略模板"
            className="w-full rounded-control border border-line bg-panelSolid py-1 pl-8 pr-2.5 text-micro text-ink outline-none focus:border-accent"
          />
        </label>
      </div>

      {loadingLibrary && totalBuiltIn === 0 ? (
        <Card>
          <LoadingBlock label="正在加载 20 套内置策略与信号模板…" rows={5} />
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
          {/* Left: Template & Saved Strategy Cards */}
          <div className="space-y-3 lg:col-span-5">
            {filteredStrategies.length > 0 ? (
              <Card>
                <CardHeader
                  title={`实战策略模板 (${filteredStrategies.length})`}
                  description="择时突破与多股截面轮动模板，选中可调参并一键回测"
                />
                <div className="max-h-[420px] divide-y divide-line overflow-y-auto">
                  {filteredStrategies.map((item) => {
                    const meta = kindMeta(item.kind);
                    const isSelected = selectedItem?.id === item.id;
                    return (
                      <div
                        key={item.id}
                        className={clsx(
                          "flex items-start justify-between gap-2 px-3.5 py-2.5 transition-colors",
                          isSelected ? "bg-accentSoft/55" : "hover:bg-panelAlt/60",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => selectTemplate(item)}
                          className="min-w-0 flex-1 text-left"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-label font-semibold text-ink">{item.name_zh}</span>
                            <Badge tone={meta.tone}>{meta.label}</Badge>
                          </div>
                          <p className="mt-1 line-clamp-2 text-micro text-muted">{item.summary_plain_zh}</p>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const initParams: Record<string, number | boolean | string> = {};
                            item.params.forEach((p) => {
                              initParams[p.name] = p.default;
                            });
                            void handleBacktestTemplate(item, isSelected ? paramValues : initParams);
                          }}
                          className="pressable mt-0.5 shrink-0 rounded-control border border-accent/35 bg-panelSolid px-2 py-1 text-nano font-medium text-accentStrong hover:bg-accent hover:text-onAccent"
                        >
                          去回测
                        </button>
                      </div>
                    );
                  })}
                </div>
              </Card>
            ) : null}

            {filteredIndicators.length > 0 ? (
              <Card>
                <CardHeader
                  title={`图表信号指标 (${filteredIndicators.length})`}
                  description="支持真实行情信号点位预览与带参数回测验证"
                />
                <div className="max-h-[340px] divide-y divide-line overflow-y-auto">
                  {filteredIndicators.map((item) => {
                    const isSelected = selectedItem?.id === item.id;
                    return (
                      <div
                        key={item.id}
                        className={clsx(
                          "flex items-start justify-between gap-2 px-3.5 py-2.5 transition-colors",
                          isSelected ? "bg-accentSoft/55" : "hover:bg-panelAlt/60",
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => selectTemplate(item)}
                          className="min-w-0 flex-1 text-left"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-label font-semibold text-ink">{item.name_zh}</span>
                            <Badge tone="positive">图表信号指标</Badge>
                          </div>
                          <p className="mt-1 line-clamp-2 text-micro text-muted">{item.summary_plain_zh}</p>
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const initParams: Record<string, number | boolean | string> = {};
                            item.params.forEach((p) => {
                              initParams[p.name] = p.default;
                            });
                            void handleBacktestTemplate(item, isSelected ? paramValues : initParams);
                          }}
                          className="pressable mt-0.5 shrink-0 rounded-control border border-accent/35 bg-panelSolid px-2 py-1 text-nano font-medium text-accentStrong hover:bg-accent hover:text-onAccent"
                        >
                          去回测
                        </button>
                      </div>
                    );
                  })}
                </div>
              </Card>
            ) : null}

            {category === "all" || category === "saved" ? (
              <Card>
                <CardHeader
                  title={`我的已保存策略 (${sources.length})`}
                  description="个人克隆或于「创建策略」中保存的规则副本"
                />
                {filteredSources.length === 0 ? (
                  <EmptyBlock
                    title={sources.length === 0 ? "暂无已保存的个人策略" : "未找到匹配的个人策略"}
                    description={
                      sources.length === 0
                        ? "可在右侧将任意模板克隆保存，或前往「创建策略」编写自定义规则。"
                        : "请尝试清空筛选关键词。"
                    }
                  />
                ) : (
                  <div className="divide-y divide-line">
                    {filteredSources.map((src) => {
                      const meta = kindMeta(src.kind);
                      return (
                        <div
                          key={src.id}
                          className={clsx(
                            "flex items-center justify-between gap-2 px-3.5 py-2.5 text-micro transition-colors",
                            selectedSource?.id === src.id ? "bg-accentSoft/55" : "hover:bg-panelAlt/60",
                          )}
                        >
                          <button
                            type="button"
                            onClick={() => selectSavedSource(src)}
                            className="min-w-0 flex-1 text-left"
                          >
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-ink">{src.name_zh}</span>
                              <Badge tone={meta.tone}>{meta.label}</Badge>
                              <span className="num text-nano text-muted">{src.code_hash.slice(0, 8)}</span>
                            </div>
                            {src.summary_plain_zh ? (
                              <p className="mt-0.5 line-clamp-1 text-muted">{src.summary_plain_zh}</p>
                            ) : null}
                          </button>
                          <div className="flex shrink-0 items-center gap-1">
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => void handleBacktestSavedSource(src)}
                              icon={<Play className="h-3 w-3" aria-hidden />}
                            >
                              带参数去回测
                            </Button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteSource(src.id)}
                              aria-label={`删除 ${src.name_zh}`}
                              className="rounded p-1.5 text-muted hover:text-negative"
                            >
                              <Trash2 className="h-3.5 w-3.5" aria-hidden />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </Card>
            ) : null}
          </div>

          {/* Right: Chinese Rule Interpretation + Parameter Sliders + One-Click Backtest */}
          <div className="space-y-3 lg:col-span-7">
            {selectedItem ? (
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span>{selectedItem.name_zh}</span>
                      <Badge tone={kindMeta(selectedItem.kind).tone}>
                        {kindMeta(selectedItem.kind).label}
                      </Badge>
                    </span>
                  }
                  description={selectedItem.suitable_market}
                  aside={
                    <div className="flex flex-wrap items-center gap-1.5">
                      {onEditInCreator ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => handleOpenTemplateInCreator(selectedItem)}
                          icon={<Code2 className="h-3.5 w-3.5" aria-hidden />}
                        >
                          在创建页编辑
                        </Button>
                      ) : null}
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={savingSource}
                        onClick={() =>
                          void handleSaveSource({
                            template_id: selectedItem.id,
                            kind: selectedItem.kind,
                            params: paramValues,
                          })
                        }
                        icon={<CopyPlus className="h-3.5 w-3.5" aria-hidden />}
                      >
                        克隆保存
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => void handleBacktestTemplate(selectedItem)}
                        icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                      >
                        带参数去回测
                      </Button>
                    </div>
                  }
                />

                <div className="space-y-3 border-t border-line px-4 py-3.5 text-micro">
                  {/* Chinese Rule Interpretation */}
                  <div className="space-y-1.5 rounded-subcard border border-line bg-panelAlt/55 p-3">
                    <div className="font-semibold text-ink">规则逻辑解读</div>
                    <p className="leading-relaxed text-inkSoft">{selectedItem.summary_plain_zh}</p>
                    {selectedItem.risk_note_zh ? (
                      <p className="text-caution">适用边界与风险：{selectedItem.risk_note_zh}</p>
                    ) : null}
                  </div>

                  {/* Parameter Sliders */}
                  {selectedItem.params.length > 0 ? (
                    <div className="space-y-2">
                      <div className="flex items-center gap-1.5 font-semibold text-ink">
                        <SlidersHorizontal className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>可调策略参数</span>
                        <InfoTip text="调整后的参数将直接随「带参数去回测」带入回测引擎，不会修改系统内置默认模板。" />
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {selectedItem.params.map((p) => (
                          <div key={p.name} className="rounded-control border border-line bg-panelSolid p-2.5">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-ink">{p.label_zh}</span>
                              <span className="num font-semibold text-accentStrong">
                                {String(paramValues[p.name] ?? p.default)}
                              </span>
                            </div>
                            {p.description_zh ? (
                              <div className="mt-0.5 text-nano text-muted">{p.description_zh}</div>
                            ) : null}
                            {p.param_type === "bool" ? (
                              <label className="mt-1.5 inline-flex items-center gap-1.5 text-nano text-inkSoft">
                                <input
                                  type="checkbox"
                                  checked={Boolean(paramValues[p.name] ?? p.default)}
                                  onChange={(e) =>
                                    setParamValues((prev) => ({ ...prev, [p.name]: e.target.checked }))
                                  }
                                />
                                启用该条件
                              </label>
                            ) : p.min_val !== null &&
                              p.min_val !== undefined &&
                              p.max_val !== null &&
                              p.max_val !== undefined ? (
                              <input
                                type="range"
                                className="mt-1.5 w-full accent-accent"
                                min={p.min_val}
                                max={p.max_val}
                                step={p.step || (p.param_type === "int" ? 1 : 0.1)}
                                value={Number(paramValues[p.name] ?? p.default)}
                                onChange={(e) =>
                                  setParamValues((prev) => ({
                                    ...prev,
                                    [p.name]:
                                      p.param_type === "int"
                                        ? parseInt(e.target.value, 10)
                                        : parseFloat(e.target.value),
                                  }))
                                }
                              />
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {/* Real-market preview for indicator templates */}
                  {selectedItem.kind === "indicator_v2" ? (
                    <div className="space-y-2 rounded-subcard border border-line p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-ink">历史行情信号试算：</span>
                        <input
                          value={previewSymbol}
                          onChange={(e) => setPreviewSymbol(e.target.value.toUpperCase())}
                          placeholder="如 NVDA / 0700.HK"
                          aria-label="指标试算标的"
                          className="num w-28 rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink"
                        />
                        <Button
                          size="sm"
                          variant="secondary"
                          loading={previewLoading}
                          onClick={() => void handlePreviewIndicator(selectedItem)}
                          icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                        >
                          运行信号预览
                        </Button>
                      </div>
                      {indicatorPreview ? (
                        <div className="space-y-2 pt-1">
                          <div className="flex flex-wrap gap-1.5">
                            <Pill tone="accent">
                              {indicatorPreview.symbol} · 扫描 {indicatorPreview.bar_count} 根日线
                            </Pill>
                            <Pill tone="neutral">累计触发 {indicatorPreview.signals.length} 次信号</Pill>
                            {Object.entries(indicatorPreview.summary || {})
                              .slice(0, 4)
                              .map(([k, v]) => (
                                <Badge key={k} tone="neutral">
                                  {k}: {String(v ?? "—")}
                                </Badge>
                              ))}
                          </div>
                          {indicatorPreview.signals.length > 0 ? (
                            <TableWrap>
                              <thead>
                                <tr>
                                  <Th>日期</Th>
                                  <Th>方向</Th>
                                  <Th align="right">价格</Th>
                                  <Th>信号名称与依据</Th>
                                </tr>
                              </thead>
                              <tbody>
                                {indicatorPreview.signals
                                  .slice(-8)
                                  .reverse()
                                  .map((s, idx) => (
                                    <tr key={`${s.bar_label}-${idx}`} className="border-t border-line/70">
                                      <Td className="num">{s.bar_label.slice(0, 10)}</Td>
                                      <Td>
                                        <Pill
                                          tone={
                                            s.signal_type === "BUY"
                                              ? "positive"
                                              : s.signal_type === "SELL" || s.signal_type === "EXIT_RISK"
                                                ? "negative"
                                                : "neutral"
                                          }
                                        >
                                          {s.signal_type}
                                        </Pill>
                                      </Td>
                                      <Td align="right" className="num">
                                        {fmtNumber(s.price, 2)}
                                      </Td>
                                      <Td>
                                        <span className="font-medium text-ink">{s.label_zh}</span>
                                        <span className="ml-1.5 text-muted">{s.reason_zh}</span>
                                      </Td>
                                    </tr>
                                  ))}
                              </tbody>
                            </TableWrap>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  <details className="rounded-control border border-line bg-panelAlt/30 p-2.5">
                    <summary className="cursor-pointer font-medium text-inkSoft">查看完整规则源码</summary>
                    <pre className="mt-2 max-h-64 overflow-auto rounded bg-panelSolid p-2.5 font-mono text-nano leading-relaxed text-inkSoft">
                      {selectedItem.source_code}
                    </pre>
                  </details>
                </div>
              </Card>
            ) : selectedSource ? (
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span>{selectedSource.name_zh}</span>
                      <Badge tone={kindMeta(selectedSource.kind).tone}>
                        {kindMeta(selectedSource.kind).label}
                      </Badge>
                    </span>
                  }
                  description={`源码指纹 ${selectedSource.code_hash.slice(0, 12)}`}
                  aside={
                    <div className="flex flex-wrap items-center gap-1.5">
                      {onEditInCreator ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            if (selectedSource.kind === "dsl_cross_section") {
                              const parsedSeed = parseSavedDslRuleSeed(selectedSource);
                              onEditInCreator({
                                mode: "dsl",
                                sourceId: parsedSeed.sourceId,
                                nameZh: parsedSeed.nameZh || selectedSource.name_zh,
                                universe: parsedSeed.universe,
                                filter: parsedSeed.filter,
                                orderBy: parsedSeed.orderBy,
                                topN: parsedSeed.topN,
                                rebalance: parsedSeed.rebalance,
                                weightScheme: parsedSeed.weightScheme,
                                rawSourceCode: parsedSeed.rawSourceCode,
                                parseWarnings: parsedSeed.parseWarnings,
                              });
                            } else {
                              onEditInCreator({
                                mode: "sandbox",
                                kind: selectedSource.kind === "indicator_v2" ? "indicator_v2" : "strategy_v2",
                                nameZh: selectedSource.name_zh,
                                sourceCode: selectedSource.source_code,
                              });
                            }
                          }}
                          icon={<Code2 className="h-3.5 w-3.5" aria-hidden />}
                        >
                          在创建页编辑
                        </Button>
                      ) : null}
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => void handleBacktestSavedSource(selectedSource)}
                        icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                      >
                        带参数去回测
                      </Button>
                    </div>
                  }
                />
                <div className="space-y-3 border-t border-line px-4 py-3.5 text-micro">
                  {selectedSource.summary_plain_zh ? (
                    <p className="rounded-subcard border border-line bg-panelAlt/55 p-3 leading-relaxed text-inkSoft">
                      {selectedSource.summary_plain_zh}
                    </p>
                  ) : null}
                  <pre className="max-h-72 overflow-auto rounded-control border border-line bg-panelSolid p-3 font-mono text-nano leading-relaxed text-inkSoft">
                    {selectedSource.source_code}
                  </pre>
                </div>
              </Card>
            ) : (
              <Card>
                <EmptyBlock
                  title="选择左侧任意策略或指标模板"
                  description="查看中文规则解读与可调参数，并支持一键带参数进入回测验证。"
                />
              </Card>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
