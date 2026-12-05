"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import { CheckCircle2, Code2, CopyPlus, Layers, Play, Sparkles, Trash2 } from "lucide-react";
import {
  ApiError,
  compileEngineSource,
  createEngineSource,
  deleteEngineSource,
  evaluateEngineDsl,
  fetchEngineLibrary,
  fetchEngineSources,
  fetchEngineUniverses,
  previewEngineIndicator,
  type EngineCompileResponse,
  type EngineDslEvaluateResponse,
  type EngineIndicatorPreviewResponse,
  type EngineLibraryItem,
  type EngineLibraryResponse,
  type EngineSourceItem,
  type EngineUniverseGroup,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  fmtNumber,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { useViewer } from "@/lib/viewer";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";

type StudioMode = "library" | "dsl" | "sandbox";

export function UnifiedStrategyStudioPanel({
  defaultSymbol = "NVDA",
  onSendToPortfolio,
}: {
  defaultSymbol?: string;
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
}) {
  const { toast } = useToast();
  const { canMutate } = useViewer();
  const [mode, setMode] = useState<StudioMode>("library");

  // Library & My Sources
  const [library, setLibrary] = useState<EngineLibraryResponse | null>(null);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [sources, setSources] = useState<EngineSourceItem[]>([]);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);
  const [groupsError, setGroupsError] = useState<string | null>(null);
  const [selectedItem, setSelectedItem] = useState<EngineLibraryItem | null>(null);
  const [paramValues, setParamValues] = useState<Record<string, number | boolean | string>>({});
  const [previewSymbol, setPreviewSymbol] = useState(defaultSymbol);
  const [indicatorPreview, setIndicatorPreview] = useState<EngineIndicatorPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  // DSL Lab state
  const [dslUniverse, setDslUniverse] = useState("watchlist:all");
  const [dslFilter, setDslFilter] = useState("close > sma_50 and rsi_14 < 72 and volume_ratio_5_20 >= 0.75");
  const [dslOrderBy, setDslOrderBy] = useState("0.55 * rank(ret_20d) + 0.25 * rank(cmf_20) - 0.20 * rank(volatility_20d)");
  const [dslTopN, setDslTopN] = useState(8);
  const [dslWeight, setDslWeight] = useState<"equal" | "inverse_vol" | "score_weighted">("inverse_vol");
  const [dslLoading, setDslLoading] = useState(false);
  const [dslResult, setDslResult] = useState<EngineDslEvaluateResponse | null>(null);
  const [dslError, setDslError] = useState<string | null>(null);

  // Python V2 Sandbox Editor state
  const [editorKind, setEditorKind] = useState<"strategy_v2" | "indicator_v2">("strategy_v2");
  const [editorName, setEditorName] = useState("我的布林挤压突破策略");
  const [editorCode, setEditorCode] = useState("");
  const [compiling, setCompiling] = useState(false);
  const [compileRes, setCompileRes] = useState<EngineCompileResponse | null>(null);
  const [compileErr, setCompileErr] = useState<string | null>(null);
  const [savingSource, setSavingSource] = useState(false);

  const loadSources = useCallback(() => {
    if (!canMutate) {
      setSources([]);
      setSourcesError(null);
      return;
    }
    setSources([]);
    setSourcesError(null);
    fetchEngineSources()
      .then((res) => setSources(res.items || []))
      .catch((error) => {
        setSources([]);
        setSourcesError(
          error instanceof ApiError ? error.message : "个人策略源码读取失败",
        );
      });
  }, [canMutate]);

  const loadLibrary = useCallback(() => {
    setLibraryLoading(true);
    setLibraryError(null);
    setLibrary(null);
    setSelectedItem(null);
    setParamValues({});
    setEditorCode("");
    fetchEngineLibrary("all")
      .then((res) => {
        setLibrary(res);
        if (res.strategies.length > 0) {
          const first = res.strategies[0];
          setSelectedItem(first);
          setEditorCode(first.source_code);
          const initParams: Record<string, number | boolean | string> = {};
          first.params.forEach((p) => {
            initParams[p.name] = p.default;
          });
          setParamValues(initParams);
        }
      })
      .catch((error) => {
        setLibrary(null);
        setSelectedItem(null);
        setLibraryError(
          error instanceof ApiError ? error.message : "策略与指标模板读取失败",
        );
      })
      .finally(() => setLibraryLoading(false));
  }, []);

  const loadUniverses = useCallback(() => {
    setGroups([]);
    setGroupsError(null);
    setDslUniverse("");
    fetchEngineUniverses()
      .then((u) => {
        setGroups(u.watchlist_groups || []);
        if (u.watchlist_groups && u.watchlist_groups.length > 0) {
          const semi = u.watchlist_groups.find((g) => g.label_zh.includes("半导体")) || u.watchlist_groups[0];
          setDslUniverse(semi.id);
        }
      })
      .catch((error) => {
        setGroups([]);
        setGroupsError(
          error instanceof ApiError ? error.message : "选股股票池读取失败",
        );
      });
  }, []);

  useEffect(() => {
    loadLibrary();
    loadUniverses();
  }, [loadLibrary, loadUniverses]);

  useEffect(() => {
    loadSources();
  }, [loadSources]);

  useEffect(() => {
    setIndicatorPreview(null);
  }, [selectedItem, previewSymbol, paramValues]);

  useEffect(() => {
    setDslResult(null);
  }, [dslUniverse, dslFilter, dslOrderBy, dslTopN, dslWeight]);

  useEffect(() => {
    setCompileRes(null);
  }, [editorKind, editorCode]);

  const selectTemplate = (item: EngineLibraryItem) => {
    setSelectedItem(item);
    setIndicatorPreview(null);
    const nextParams: Record<string, number | boolean | string> = {};
    item.params.forEach((p) => {
      nextParams[p.name] = p.default;
    });
    setParamValues(nextParams);
  };

  const handleLoadIntoWorkspace = (item: EngineLibraryItem) => {
    if (item.kind === "dsl_cross_section" && item.dsl_spec) {
      setDslFilter(String(item.dsl_spec.filter || ""));
      setDslOrderBy(String(item.dsl_spec.order_by || ""));
      setDslTopN(Number(item.dsl_spec.top_n || 8));
      setDslUniverse(String(item.dsl_spec.universe || dslUniverse));
      setMode("dsl");
      toast({ tone: "success", title: `已载入 DSL 模板「${item.name_zh}」` });
    } else {
      setEditorKind(item.kind === "indicator_v2" ? "indicator_v2" : "strategy_v2");
      setEditorName(`${item.name_zh}（副本）`);
      setEditorCode(item.source_code);
      setCompileRes(null);
      setCompileErr(null);
      setMode("sandbox");
      toast({ tone: "success", title: `已载入代码模板「${item.name_zh}」至安全沙箱` });
    }
  };

  const handlePreviewIndicator = async (item: EngineLibraryItem) => {
    setPreviewLoading(true);
    setIndicatorPreview(null);
    try {
      const res = await previewEngineIndicator({
        symbol: previewSymbol.trim().toUpperCase() || "NVDA",
        template_id: item.id,
        period: "1y",
        interval: "1d",
        params: paramValues,
      });
      setIndicatorPreview(res);
    } catch (e) {
      setIndicatorPreview(null);
      toast({ tone: "danger", title: (e as ApiError).message || "指标试跑失败" });
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleRunDsl = async () => {
    if (!dslUniverse || groups.length === 0) {
      setDslResult(null);
      setDslError("后端尚未返回可用的真实股票池，不能运行 DSL 选股。");
      return;
    }
    setDslLoading(true);
    setDslError(null);
    setDslResult(null);
    try {
      const res = await evaluateEngineDsl({
        name_zh: "自选分组 DSL 选股轮动",
        universe: dslUniverse,
        filter: dslFilter,
        order_by: dslOrderBy,
        top_n: dslTopN,
        rebalance: "weekly",
        weight_scheme: dslWeight,
        max_symbols: 40,
      });
      setDslResult(res);
    } catch (e) {
      setDslResult(null);
      setDslError((e as ApiError).message || "DSL 试跑失败");
    } finally {
      setDslLoading(false);
    }
  };

  const handleCompileSandbox = async () => {
    setCompiling(true);
    setCompileErr(null);
    setCompileRes(null);
    try {
      const res = await compileEngineSource({
        kind: editorKind,
        source_code: editorCode,
      });
      setCompileRes(res);
      toast({ tone: "success", title: res.message_zh });
    } catch (e) {
      setCompileRes(null);
      setCompileErr((e as ApiError).message || "安全编译校验未通过");
    } finally {
      setCompiling(false);
    }
  };

  const handleSaveSource = async (payload: Record<string, unknown>) => {
    if (!canMutate) {
      toast({ tone: "danger", title: "请先登录管理员或本地研究模式后再保存策略" });
      return;
    }
    setSavingSource(true);
    try {
      await createEngineSource(payload);
      toast({ tone: "success", title: "已保存到「我的策略与指标库」" });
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
      toast({ tone: "success", title: "已移除该策略源码" });
      loadSources();
    } catch (e) {
      toast({ tone: "danger", title: (e as ApiError).message || "删除失败" });
    }
  };

  const strategyCount = library ? library.strategies.length : null;
  const indicatorCount = library ? library.indicators.length : null;
  const totalTemplateCount =
    strategyCount == null || indicatorCount == null ? null : strategyCount + indicatorCount;
  const pythonStrategyCount =
    library?.strategies.filter((item) => item.kind !== "dsl_cross_section").length ?? null;
  const dslStrategyCount =
    library?.strategies.filter((item) => item.kind === "dsl_cross_section").length ?? null;

  return (
    <div className="space-y-3">
      <Notice tone="info" title="策略模板与自定义规则工坊">
        支持<strong>可视化滑块模板</strong>、<strong>无代码分组选股规则</strong>与<strong>高级 Python 策略与指标脚本（隔离沙箱运行，不接触账户凭据）</strong>。
        同一套规则可直接用于全市场扫描、历史胜率验证与 K 线指标叠加。
      </Notice>

      <SegmentedTabs<StudioMode>
        ariaLabel="策略模板与规则模式"
        value={mode}
        onChange={setMode}
        variant="underline"
        items={[
          {
            id: "library",
            label:
              totalTemplateCount == null
                ? `内置策略与指标模板（${libraryLoading ? "数量加载中" : "数量未返回"}）`
                : `内置策略与指标模板 (${totalTemplateCount})`,
            icon: <Sparkles className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "dsl",
            label: "无代码选股轮动规则",
            icon: <Layers className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "sandbox",
            label: "Python 代码沙箱（高级）",
            icon: <Code2 className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      {libraryError ? (
        <Notice tone="warn" title="策略模板未返回">
          <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
            <span>{libraryError}。页面不补静态模板数量或示例策略。</span>
            <Button size="sm" variant="secondary" onClick={loadLibrary}>
              重新读取
            </Button>
          </div>
        </Notice>
      ) : null}
      {groupsError ? (
        <Notice tone="warn" title="选股股票池未返回">
          <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
            <span>{groupsError}。DSL 试跑已保持锁定，不能假定默认股票池可用。</span>
            <Button size="sm" variant="secondary" onClick={loadUniverses}>
              重新读取
            </Button>
          </div>
        </Notice>
      ) : null}
      {sourcesError ? (
        <Notice tone="warn" title="个人策略源码未返回">
          {sourcesError}。旧列表已清空，避免继续显示过期源码状态。
        </Notice>
      ) : null}

      {mode === "library" ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
          {/* Left: Curated Cards */}
          <div className="space-y-3 lg:col-span-5">
            <Card>
              <CardHeader
                title={
                  strategyCount == null
                    ? "实战策略模板（数量未返回）"
                    : `实战策略模板（${strategyCount} 套）`
                }
                description={
                  pythonStrategyCount == null || dslStrategyCount == null
                    ? "数量来自后端真实模板库；未返回时不补静态预设"
                    : `${pythonStrategyCount} 套 Python 策略 + ${dslStrategyCount} 套分组 DSL 轮动组合`
                }
              />
              <div className="divide-y divide-line max-h-[380px] overflow-y-auto">
                {library && library.strategies.length === 0 ? (
                  <EmptyBlock
                    title="后端未返回策略模板"
                    description="页面不会用静态数量或示例模板补齐。请检查统一策略库接口后重试。"
                  />
                ) : null}
                {(library?.strategies || []).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => selectTemplate(item)}
                    className={clsx(
                      "w-full px-4 py-2.5 text-left transition-colors",
                      selectedItem?.id === item.id ? "bg-accentSoft/60" : "hover:bg-panelAlt/60",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-label font-semibold text-ink">{item.name_zh}</span>
                      <Badge tone={item.kind === "dsl_cross_section" ? "accent" : "neutral"}>
                        {item.kind === "dsl_cross_section" ? "DSL 组合" : "Strategy V2"}
                      </Badge>
                    </div>
                    <p className="mt-1 line-clamp-2 text-micro text-muted">{item.summary_plain_zh}</p>
                  </button>
                ))}
              </div>
            </Card>

            <Card>
              <CardHeader
                title={
                  indicatorCount == null
                    ? "图表信号指标库（数量未返回）"
                    : `图表信号指标库（${indicatorCount} 套）`
                }
                description="支持实时试跑信号点位与独立订阅提醒；数量来自后端真实指标目录"
              />
              <div className="divide-y divide-line max-h-[320px] overflow-y-auto">
                {library && library.indicators.length === 0 ? (
                  <EmptyBlock
                    title="后端未返回指标模板"
                    description="页面不会用静态数量或示例指标补齐。请检查统一指标库接口后重试。"
                  />
                ) : null}
                {(library?.indicators || []).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => selectTemplate(item)}
                    className={clsx(
                      "w-full px-4 py-2.5 text-left transition-colors",
                      selectedItem?.id === item.id ? "bg-accentSoft/60" : "hover:bg-panelAlt/60",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-label font-semibold text-ink">{item.name_zh}</span>
                      <Badge tone="positive">Indicator V2</Badge>
                    </div>
                    <p className="mt-1 line-clamp-2 text-micro text-muted">{item.summary_plain_zh}</p>
                  </button>
                ))}
              </div>
            </Card>
          </div>

          {/* Right: Plain-Language Spec + Dynamic # @param Sliders */}
          <div className="space-y-3 lg:col-span-7">
            {selectedItem ? (
              <Card>
                <CardHeader
                  title={selectedItem.name_zh}
                  description={selectedItem.suitable_market}
                  aside={
                    <div className="flex flex-wrap gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => handleLoadIntoWorkspace(selectedItem)}
                        icon={<Code2 className="h-3.5 w-3.5" />}
                      >
                        载入编辑/试跑
                      </Button>
                      {onSendToPortfolio && selectedItem.kind !== "indicator_v2" ? (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            onSendToPortfolio({
                              sourceMode: "template",
                              templateId: selectedItem.id,
                              kind:
                                selectedItem.kind === "dsl_cross_section"
                                  ? "dsl_cross_section"
                                  : "strategy_v2",
                              nameZh: selectedItem.name_zh,
                              sourceCode: selectedItem.source_code,
                              universeRef:
                                selectedItem.default_universe ||
                                (typeof selectedItem.dsl_spec?.universe === "string"
                                  ? selectedItem.dsl_spec.universe
                                  : undefined),
                              benchmarkSymbol:
                                selectedItem.benchmark_symbol ||
                                (typeof selectedItem.dsl_spec?.benchmark_symbol === "string"
                                  ? selectedItem.dsl_spec.benchmark_symbol
                                  : undefined),
                              params: paramValues,
                            })
                          }
                          icon={<Layers className="h-3.5 w-3.5" />}
                        >
                          发往组合回测
                        </Button>
                      ) : null}
                      <Button
                        size="sm"
                        variant="primary"
                        loading={savingSource}
                        onClick={() =>
                          handleSaveSource({
                            template_id: selectedItem.id,
                            kind: selectedItem.kind,
                            params: paramValues,
                          })
                        }
                        icon={<CopyPlus className="h-3.5 w-3.5" />}
                      >
                        克隆到我的库
                      </Button>
                    </div>
                  }
                />
                <div className="space-y-3 border-t border-line px-4 py-3 text-micro">
                  <div className="rounded-control bg-panelAlt/70 p-3 space-y-1.5">
                    <div className="font-semibold text-ink">一句话策略逻辑：</div>
                    <p className="text-inkSoft leading-relaxed">{selectedItem.summary_plain_zh}</p>
                    {selectedItem.risk_note_zh ? (
                      <p className="text-caution">风险提示：{selectedItem.risk_note_zh}</p>
                    ) : null}
                  </div>

                  {selectedItem.params.length > 0 ? (
                    <div className="space-y-2">
                      <div className="font-semibold text-ink">可调参数（自动解析自 `# @param` 声明头）：</div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {selectedItem.params.map((p) => (
                          <div key={p.name} className="rounded-control border border-line bg-panelSolid p-2.5">
                            <div className="flex items-center justify-between">
                              <span className="font-medium text-ink">{p.label_zh}</span>
                              <span className="num text-accentStrong font-semibold">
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
                                  onChange={(e) => setParamValues((prev) => ({ ...prev, [p.name]: e.target.checked }))}
                                />
                                开启该过滤条件
                              </label>
                            ) : p.min_val !== null && p.min_val !== undefined && p.max_val !== null && p.max_val !== undefined ? (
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
                                    [p.name]: p.param_type === "int" ? parseInt(e.target.value, 10) : parseFloat(e.target.value),
                                  }))
                                }
                              />
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {selectedItem.kind === "indicator_v2" ? (
                    <div className="space-y-2 rounded-control border border-line p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-ink">在真实行情上试跑此指标：</span>
                        <input
                          value={previewSymbol}
                          onChange={(e) => setPreviewSymbol(e.target.value.toUpperCase())}
                          placeholder="如 NVDA / 0700.HK"
                          className="num w-28 rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink"
                        />
                        <Button
                          size="sm"
                          variant="primary"
                          loading={previewLoading}
                          onClick={() => handlePreviewIndicator(selectedItem)}
                          icon={<Play className="h-3.5 w-3.5" />}
                        >
                          运行指标预览
                        </Button>
                      </div>
                      {indicatorPreview ? (
                        <div className="space-y-2 pt-1">
                          <div className="flex flex-wrap gap-1.5">
                            <Pill tone="accent">
                              {indicatorPreview.symbol} · 扫描 {indicatorPreview.bar_count} 根日线
                            </Pill>
                            <Pill tone="neutral">累计触发 {indicatorPreview.signals.length} 次信号</Pill>
                            {Object.entries(indicatorPreview.summary || {}).slice(0, 4).map(([k, v]) => (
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
                                  <Th>价格</Th>
                                  <Th>信号名称与原因</Th>
                                </tr>
                              </thead>
                              <tbody>
                                {indicatorPreview.signals.slice(-8).reverse().map((s, idx) => (
                                  <tr key={`${s.bar_label}-${idx}`} className="border-t border-line/70">
                                    <Td className="num">{s.bar_label.slice(0, 10)}</Td>
                                    <Td>
                                      <Pill tone={s.signal_type === "BUY" ? "positive" : s.signal_type === "SELL" || s.signal_type === "EXIT_RISK" ? "negative" : "neutral"}>
                                        {s.signal_type}
                                      </Pill>
                                    </Td>
                                    <Td className="num">{fmtNumber(s.price, 2)}</Td>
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
                    <summary className="cursor-pointer font-medium text-inkSoft">查看完整模板源码</summary>
                    <pre className="mt-2 max-h-64 overflow-auto rounded bg-panelSolid p-2.5 text-nano leading-relaxed text-inkSoft">
                      {selectedItem.source_code}
                    </pre>
                  </details>
                </div>
              </Card>
            ) : null}

            {/* Saved User Sources */}
            <Card>
              <CardHeader title={`我的策略与指标库 (${sources.length})`} description="支持随时保存自定义 DSL、Strategy V2 与指标副本" />
              {sources.length === 0 ? (
                <EmptyBlock title="还没有保存个人策略" description="从左侧精选库点击「克隆到我的库」，或在 DSL / 沙箱编辑器中编写保存。" />
              ) : (
                <div className="divide-y divide-line">
                  {sources.map((src) => (
                    <div key={src.id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-micro">
                      <div>
                        <div className="flex items-center gap-1.5">
                          <span className="font-semibold text-ink">{src.name_zh}</span>
                          <Badge tone="accent">{src.kind}</Badge>
                          <span className="text-nano text-muted">Hash: {src.code_hash.slice(0, 8)}</span>
                        </div>
                        {src.summary_plain_zh ? <p className="mt-0.5 text-muted">{src.summary_plain_zh}</p> : null}
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => handleDeleteSource(src.id)} icon={<Trash2 className="h-3.5 w-3.5" />}>
                        删除
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        </div>
      ) : null}

      {mode === "dsl" ? (
        <Card>
          <CardHeader
            title="声明式截面选股与轮动 DSL 试跑台（零 eval 安全编译）"
            description="支持 rank(x) 百分位、zscore(x)、quantile(x, n) 与量价/财务字段，直接对自选池或分组排出今日 Top-N 组合与目标权重。"
            aside={
              <div className="flex flex-wrap gap-1.5">
                {onSendToPortfolio ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      onSendToPortfolio({
                        sourceMode: "inline",
                        kind: "dsl_cross_section",
                        nameZh: `DSL 轮动 · ${dslUniverse}`,
                        universeRef: dslUniverse,
                        sourceCode: JSON.stringify(
                          {
                            name_zh: `DSL 轮动 · ${dslUniverse}`,
                            universe: dslUniverse,
                            filter: dslFilter,
                            order_by: dslOrderBy,
                            top_n: dslTopN,
                            rebalance: "weekly",
                            weight_scheme: dslWeight,
                          },
                          null,
                          2,
                        ),
                        params: { top_n: dslTopN, rebalance: "weekly", weight_scheme: dslWeight },
                      })
                    }
                    icon={<Layers className="h-3.5 w-3.5" />}
                  >
                    组合回测 / 进化
                  </Button>
                ) : null}
                <Button
                  size="sm"
                  variant="secondary"
                  loading={savingSource}
                  onClick={() =>
                    handleSaveSource({
                      kind: "dsl_cross_section",
                      name_zh: `DSL 轮动 · ${dslUniverse}`,
                      dsl_spec: {
                        name_zh: `DSL 轮动 · ${dslUniverse}`,
                        universe: dslUniverse,
                        filter: dslFilter,
                        order_by: dslOrderBy,
                        top_n: dslTopN,
                        rebalance: "weekly",
                        weight_scheme: dslWeight,
                      },
                    })
                  }
                  icon={<CopyPlus className="h-3.5 w-3.5" />}
                >
                  保存为我的策略
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  loading={dslLoading}
                  onClick={handleRunDsl}
                  disabled={!dslUniverse || groups.length === 0}
                  title={
                    dslUniverse && groups.length > 0
                      ? "使用后端返回的真实股票池运行"
                      : "真实股票池尚未返回，不能运行"
                  }
                  icon={<Play className="h-3.5 w-3.5" />}
                >
                  立即按最新收盘选股
                </Button>
              </div>
            }
          />
          <div className="space-y-3 border-t border-line px-4 py-3 text-micro">
            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
              <div>
                <label className="mb-1 block font-medium text-muted">目标股票池 / 长桥分组</label>
                <select
                  value={dslUniverse}
                  onChange={(e) => setDslUniverse(e.target.value)}
                  className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
                >
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.label_zh} ({g.count} 只)
                    </option>
                  ))}
                  <option value="watchlist:all">全部自选池（取前 40 只）</option>
                  <option value="pool:US">美股核心池</option>
                  <option value="pool:CN">A 股核心池</option>
                  <option value="pool:HK">港股重点池</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted">入选家数 (Top N)</label>
                <input
                  type="number"
                  min={1}
                  max={30}
                  value={dslTopN}
                  onChange={(e) => setDslTopN(Math.max(1, Math.min(30, parseInt(e.target.value || "8", 10))))}
                  className="num w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted">仓位权重方案</label>
                <select
                  value={dslWeight}
                  onChange={(e) => setDslWeight(e.target.value as "equal" | "inverse_vol" | "score_weighted")}
                  className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
                >
                  <option value="inverse_vol">低波动加权（波动越小仓位越高）</option>
                  <option value="equal">等权平均分配</option>
                  <option value="score_weighted">按综合得分加权</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-muted">入池硬门槛（filter，缺失数据的股票自动剔除）</label>
                <input
                  value={dslFilter}
                  onChange={(e) => setDslFilter(e.target.value)}
                  className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 font-mono text-xs text-ink"
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-muted">综合打分排序公式（order_by，越高排名越前）</label>
                <input
                  value={dslOrderBy}
                  onChange={(e) => setDslOrderBy(e.target.value)}
                  className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 font-mono text-xs text-ink"
                />
              </div>
            </div>

            <div className="text-nano text-muted">
              常用字段：<code>close</code>, <code>sma_20</code>, <code>sma_50</code>, <code>sma_200</code>, <code>ret_5d</code>,{" "}
              <code>ret_20d</code>, <code>ret_60d</code>, <code>volatility_20d</code>, <code>rsi_14</code>, <code>adx_14</code>,{" "}
              <code>cmf_20</code>, <code>volume_ratio_5_20</code>, <code>drawdown_60d</code>, <code>pe_ratio</code>, <code>roe_ttm</code>
            </div>

            {dslError ? <ErrorBlock title="DSL 校验或试跑失败" message={dslError} /> : null}

            {dslResult ? (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2 text-micro text-muted">
                  <span>
                    评估 <strong className="num text-ink">{dslResult.total_evaluated}</strong> 只 · 通过门槛{" "}
                    <strong className="num text-ink">{dslResult.passed_filter_count}</strong> 只 · 入选前{" "}
                    <strong className="num text-accentStrong">{dslResult.selected_count}</strong> 只
                  </span>
                </div>
                {dslResult.selected.length === 0 ? (
                  <EmptyBlock title="当前条件下无标的通过 filter 门槛" description="可适当放宽筛选条件后再试跑。" />
                ) : (
                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>排名</Th>
                        <Th>标的</Th>
                        <Th>最新收盘</Th>
                        <Th>综合得分</Th>
                        <Th>建议目标仓位</Th>
                        <Th>引用特征快照</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {dslResult.selected.map((row) => (
                        <tr key={row.symbol} className="border-t border-line/70">
                          <Td className="num font-semibold">#{row.rank}</Td>
                          <Td>
                            <Link href={`/stock/${encodeURIComponent(row.symbol)}`} className="font-semibold text-accent hover:underline">
                              {row.symbol}
                            </Link>
                            <div className="text-nano text-muted">{row.name}</div>
                          </Td>
                          <Td className="num">{row.close !== null ? fmtNumber(row.close, 2) : "—"}</Td>
                          <Td className="num font-semibold text-accentStrong">{row.score !== null ? fmtNumber(row.score, 4) : "—"}</Td>
                          <Td className="num">
                            <Pill tone="positive">{row.target_weight_pct}%</Pill>
                          </Td>
                          <Td className="text-nano text-muted">
                            {Object.entries(row.features)
                              .slice(0, 4)
                              .map(([k, v]) => `${k}=${v ?? "—"}`)
                              .join(" · ")}
                          </Td>
                        </tr>
                      ))}
                    </tbody>
                  </TableWrap>
                )}
              </div>
            ) : null}
          </div>
        </Card>
      ) : null}

      {mode === "sandbox" ? (
        <Card>
          <CardHeader
            title="Python Strategy / Indicator API V2 隔离沙箱编辑器"
            description="在无凭证、无网络、无文件写入权限的独立 Python 子进程内编译校验；禁止 os/sys/eval/双下划线逃逸。"
            aside={
              <div className="flex gap-1.5">
                <Button size="sm" variant="secondary" loading={compiling} onClick={handleCompileSandbox} icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
                  沙箱安全检查与编译
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  loading={savingSource}
                  onClick={() =>
                    handleSaveSource({
                      kind: editorKind,
                      name_zh: editorName,
                      source_code: editorCode,
                    })
                  }
                  icon={<CopyPlus className="h-3.5 w-3.5" />}
                >
                  保存策略源码
                </Button>
              </div>
            }
          />
          <div className="space-y-3 border-t border-line px-4 py-3 text-micro">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <select
                value={editorKind}
                onChange={(e) => setEditorKind(e.target.value as "strategy_v2" | "indicator_v2")}
                className="rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
              >
                <option value="strategy_v2">Strategy API V2（交易策略脚本）</option>
                <option value="indicator_v2">Indicator API V2（图表与信号指标）</option>
              </select>
              <input
                value={editorName}
                onChange={(e) => setEditorName(e.target.value)}
                placeholder="给策略起一个好懂的中文名"
                className="sm:col-span-2 rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
              />
            </div>

            <textarea
              value={editorCode}
              onChange={(e) => setEditorCode(e.target.value)}
              rows={14}
              spellCheck={false}
              className="w-full rounded-control border border-lineStrong bg-panelSolid p-3 font-mono text-xs leading-relaxed text-ink outline-none focus:border-accent"
            />

            {compileErr ? <ErrorBlock title="沙箱校验未通过" message={compileErr} /> : null}
            {compileRes ? (
              <Notice tone="success" title={compileRes.message_zh}>
                <div className="flex flex-wrap gap-1.5">
                  <Badge tone="neutral">Code Hash: {compileRes.code_hash?.slice(0, 12)}</Badge>
                  {compileRes.params.map((p) => (
                    <Badge key={p.name} tone="accent">
                      {p.label_zh}: {String(p.default)}
                    </Badge>
                  ))}
                </div>
              </Notice>
            ) : null}
          </div>
        </Card>
      ) : null}
    </div>
  );
}
