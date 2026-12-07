"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import {
  ArrowRight,
  BookmarkPlus,
  FlaskConical,
  GitCompareArrows,
  History,
  Layers,
  Play,
  RefreshCw,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  ApiError,
  deleteEngineFactorStudy,
  evaluateEngineFactors,
  fetchEngineFactorsCatalog,
  fetchEngineResearchTrials,
  fetchEngineUniverses,
  fetchSavedEngineFactorStudies,
  saveEngineFactorStudy,
  type EngineFactorCatalogItem,
  type EngineFactorEvaluateResponse,
  type EngineFactorReportItem,
  type EngineResearchTrialsListResponse,
  type EngineSavedFactorStudyItem,
  type EngineUniverseGroup,
} from "@/lib/api";
import type { PortfolioDraftPrefill } from "@/components/PortfolioBacktestEvolutionPanel";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Metric,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
} from "@/components/ui";
import { InfoTip, useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";

type SubView = "lab" | "trials";

const DEFAULT_CORE_FACTORS = ["ret_20d", "volatility_20d", "cmf_20"] as const;
const BUCKET_COLORS = ["#64748B", "#0EA5E9", "#8B5CF6", "#F59E0B", "#10B981"];

const DEFAULT_METHODOLOGY_TIP =
  "所有 20 个因子均与策略回测引擎同源，前向收益严格按次日开盘价起算并扣除真实交易成本，缺失值如实留空。同时输出方向对齐 Rank-IC、IC-IR、5 分位净值曲线、2 倍成本压力存活检验与因子间秩相关性热力图。";

const SELECT_CLS =
  "w-full min-w-[120px] rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink outline-none transition-colors focus:border-accent";

function lifecycleMeta(state: string): { label: string; tone: PillTone } {
  switch ((state || "").toUpperCase()) {
    case "RESEARCH_SUPPORTED":
      return { label: "研究支持 (可入候选)", tone: "positive" };
    case "WATCH":
      return { label: "弱信号待观察", tone: "caution" };
    case "WEAK_OR_NOISY":
      return { label: "区分度不足", tone: "negative" };
    case "PIT_DATA_REQUIRED":
      return { label: "需披露时点数据", tone: "neutral" };
    case "EVIDENCE_INSUFFICIENT":
      return { label: "样本不足", tone: "neutral" };
    default:
      return { label: state, tone: "neutral" };
  }
}

function trialKindLabel(kind: string): string {
  switch ((kind || "").toUpperCase()) {
    case "EVOLUTION_SEARCH":
      return "三段盲测进化";
    case "PORTFOLIO_BACKTEST":
      return "多标组合回测";
    case "FACTOR_STUDY":
      return "截面因子检验";
    default:
      return kind;
  }
}

function corrHeatStyle(val: number | null | undefined, isDiag: boolean): string {
  if (isDiag) return "bg-panelAlt/70 text-muted";
  if (val == null || !Number.isFinite(val)) return "text-muted";
  const abs = Math.abs(val);
  if (abs >= 0.7) {
    return "bg-cautionSoft/90 font-semibold text-caution ring-1 ring-inset ring-caution/40";
  }
  if (val >= 0.4) return "bg-accent/20 text-accentStrong font-medium";
  if (val >= 0.15) return "bg-accent/10 text-inkSoft";
  if (val <= -0.4) return "bg-negativeSoft/70 text-negative font-medium";
  if (val <= -0.15) return "bg-negativeSoft/35 text-inkSoft";
  return "bg-panelSolid text-inkSoft";
}

export function FactorResearchLabPanel({
  onSendToPortfolio,
}: {
  onSendToPortfolio?: (draft: PortfolioDraftPrefill) => void;
}) {
  const { toast } = useToast();
  const { isDark } = usePreferences();
  const { canMutate } = useViewer();

  const [subView, setSubView] = useState<SubView>("lab");

  // Catalog & Universe
  const [catalog, setCatalog] = useState<EngineFactorCatalogItem[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [pledgeZh, setPledgeZh] = useState<string>("");
  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);

  // Form Controls
  const [selectedFactors, setSelectedFactors] = useState<string[]>([...DEFAULT_CORE_FACTORS]);
  const [universeRef, setUniverseRef] = useState<string>("pool:US");
  const [period, setPeriod] = useState<string>("2y");
  const [primaryHorizon, setPrimaryHorizon] = useState<number>(5);
  const [quantiles, setQuantiles] = useState<number>(5);
  const [rebalanceDays, setRebalanceDays] = useState<number>(5);
  const [studyNameInput, setStudyNameInput] = useState<string>("");

  // Results & Saved state
  const [running, setRunning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [evalRes, setEvalRes] = useState<EngineFactorEvaluateResponse | null>(null);
  const [focusedFactorId, setFocusedFactorId] = useState<string>("ret_20d");

  const [savedStudies, setSavedStudies] = useState<EngineSavedFactorStudyItem[]>([]);
  const [trialsRes, setTrialsRes] = useState<EngineResearchTrialsListResponse | null>(null);
  const [loadingTrials, setLoadingTrials] = useState(false);

  const autoEvaluatedRef = useRef(false);

  const refreshSavedAndTrials = useCallback(async () => {
    setLoadingTrials(true);
    try {
      const [stRes, trRes] = await Promise.all([
        fetchSavedEngineFactorStudies(25),
        fetchEngineResearchTrials({ limit: 60 }),
      ]);
      setSavedStudies(stRes.items || []);
      setTrialsRes(trRes);
    } catch {
      /* graceful fallback when backend unreachable */
    } finally {
      setLoadingTrials(false);
    }
  }, []);

  const runEvaluation = useCallback(
    async (opts?: {
      factorIds?: string[];
      universe?: string;
      periodVal?: string;
      horizonVal?: number;
      quantilesVal?: number;
      rebalanceVal?: number;
    }) => {
      const fids = opts?.factorIds ?? selectedFactors;
      if (fids.length === 0) return;
      setRunning(true);
      setErrorMsg(null);
      try {
        const res = await evaluateEngineFactors({
          factor_ids: fids,
          universe_ref: opts?.universe ?? universeRef,
          period: opts?.periodVal ?? period,
          primary_horizon: opts?.horizonVal ?? primaryHorizon,
          quantiles: opts?.quantilesVal ?? quantiles,
          rebalance_days: opts?.rebalanceVal ?? rebalanceDays,
          max_symbols: 35,
        });
        setEvalRes(res);
        if (res.factors.length > 0) {
          setFocusedFactorId(res.factors[0].factor_id);
        }
        void refreshSavedAndTrials();
      } catch (err) {
        setErrorMsg(err instanceof ApiError ? err.message : "截面因子检验运行失败");
      } finally {
        setRunning(false);
      }
    },
    [selectedFactors, universeRef, period, primaryHorizon, quantiles, rebalanceDays, refreshSavedAndTrials],
  );

  useEffect(() => {
    let active = true;
    setCatalogLoading(true);
    Promise.all([
      fetchEngineFactorsCatalog(),
      fetchEngineUniverses().catch(() => ({ watchlist_total: 0, watchlist_groups: [] as EngineUniverseGroup[] })),
    ])
      .then(([catRes, uniRes]) => {
        if (!active) return;
        const factors = catRes.factors || [];
        setCatalog(factors);
        setPledgeZh(catRes.honesty_pledge_zh || "");
        const gs = uniRes.watchlist_groups || [];
        setGroups(gs);
        const resolvedUniverse = gs.length > 0 ? gs[0].id : "pool:US";
        setUniverseRef(resolvedUniverse);

        const availableIds = new Set(factors.map((f) => f.factor_id));
        const coreMatched = DEFAULT_CORE_FACTORS.filter((id) => availableIds.has(id));
        const initialFactors =
          coreMatched.length > 0
            ? coreMatched
            : factors.length > 0
              ? factors.slice(0, 3).map((f) => f.factor_id)
              : [...DEFAULT_CORE_FACTORS];
        setSelectedFactors(initialFactors);

        if (!autoEvaluatedRef.current) {
          autoEvaluatedRef.current = true;
          void runEvaluation({
            factorIds: initialFactors,
            universe: resolvedUniverse,
            periodVal: "2y",
            horizonVal: 5,
            quantilesVal: 5,
            rebalanceVal: 5,
          });
        }
      })
      .catch((err) => {
        if (!active) return;
        setErrorMsg(err instanceof ApiError ? err.message : "加载因子目录失败，请稍后重试");
      })
      .finally(() => {
        if (active) setCatalogLoading(false);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void refreshSavedAndTrials();
  }, [refreshSavedAndTrials]);

  const factorsByFamily = useMemo(() => {
    const map = new Map<string, { label: string; items: EngineFactorCatalogItem[] }>();
    for (const item of catalog) {
      const entry = map.get(item.family) || { label: item.family_label_zh, items: [] };
      entry.items.push(item);
      map.set(item.family, entry);
    }
    return Array.from(map.entries());
  }, [catalog]);

  const toggleFactor = (fid: string) => {
    setSelectedFactors((prev) => {
      if (prev.includes(fid)) {
        if (prev.length <= 1) return prev;
        return prev.filter((x) => x !== fid);
      }
      if (prev.length >= 6) {
        toast({ tone: "info", title: "单次最多同时对比 6 个因子，以保持相关性热力图清晰可读" });
        return prev;
      }
      return [...prev, fid];
    });
  };

  const handleSaveStudy = async () => {
    if (!canMutate) {
      toast({ tone: "info", title: "保存研究档案需管理员登录或使用本地研究模式" });
      return;
    }
    setSaving(true);
    try {
      const res = await saveEngineFactorStudy({
        name_zh: studyNameInput.trim() || undefined,
        factor_ids: selectedFactors,
        universe_ref: universeRef,
        period,
        primary_horizon: primaryHorizon,
        quantiles,
        rebalance_days: rebalanceDays,
      });
      setEvalRes(res);
      setStudyNameInput("");
      toast({ tone: "success", title: "已保存截面因子研究记录与合成策略草案" });
      await refreshSavedAndTrials();
    } catch (err) {
      toast({
        tone: "danger",
        title: "保存失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteStudy = async (id: number) => {
    try {
      await deleteEngineFactorStudy(id);
      toast({ tone: "info", title: "已归档该因子研究记录" });
      await refreshSavedAndTrials();
    } catch (err) {
      toast({
        tone: "danger",
        title: "删除失败",
        description: err instanceof ApiError ? err.message : "请稍后重试",
      });
    }
  };

  const focusedReport: EngineFactorReportItem | null = useMemo(() => {
    if (!evalRes || !evalRes.factors.length) return null;
    return evalRes.factors.find((f) => f.factor_id === focusedFactorId) || evalRes.factors[0];
  }, [evalRes, focusedFactorId]);

  const kpiSummary = useMemo(() => {
    if (!evalRes || evalRes.factors.length === 0) return null;
    const validIc = evalRes.factors.filter((f) => f.mean_ic_aligned != null);
    const bestIc = validIc.reduce<EngineFactorReportItem | null>(
      (best, cur) =>
        !best || (cur.mean_ic_aligned ?? -Infinity) > (best.mean_ic_aligned ?? -Infinity) ? cur : best,
      null,
    );
    const validIr = evalRes.factors.filter((f) => f.ic_ir != null);
    const bestIr = validIr.reduce<EngineFactorReportItem | null>(
      (best, cur) => (!best || (cur.ic_ir ?? -Infinity) > (best.ic_ir ?? -Infinity) ? cur : best),
      null,
    );
    const survived2x = evalRes.factors.filter((f) => f.quantile_backtest?.survives_2x_cost).length;
    return { bestIc, bestIr, survived2x, total: evalRes.factors.length };
  }, [evalRes]);

  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";
  const methodologyTip = pledgeZh || DEFAULT_METHODOLOGY_TIP;

  return (
    <div className="space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <SegmentedTabs
          ariaLabel="因子研究与试验台账切换"
          size="sm"
          variant="frosted"
          value={subView}
          onChange={setSubView}
          items={[
            {
              id: "lab",
              label: `因子实验室 (${catalog.length || 20} 因子)`,
              icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "trials",
              label: `研究试验台账 (${trialsRes?.count ?? 0})`,
              icon: <History className="h-3.5 w-3.5" aria-hidden />,
            },
          ]}
        />

        {subView === "trials" ? (
          <Button
            variant="ghost"
            size="sm"
            loading={loadingTrials}
            icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            onClick={() => void refreshSavedAndTrials()}
          >
            刷新台账
          </Button>
        ) : null}
      </div>

      {subView === "lab" ? (
        <>
          <Card>
            <CardHeader
              title={
                <span className="flex flex-wrap items-center gap-1.5 text-body">
                  <FlaskConical className="h-4 w-4 text-accent" aria-hidden />
                  <span>截面因子评估实验室</span>
                  <InfoTip text={methodologyTip} />
                </span>
              }
              description="检验 Rank-IC、IC-IR、五分位净值曲线、2 倍成本存活及因子相关性热力图。"
              aside={
                <Button
                  variant="primary"
                  size="sm"
                  loading={running}
                  icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                  onClick={() => void runEvaluation()}
                >
                  运行截面评估
                </Button>
              }
            />

            {/* Controls Row: generous select widths so options never clip */}
            <div className="grid grid-cols-1 gap-3 border-t border-line px-4 py-3 sm:grid-cols-2 lg:grid-cols-6">
              <label className="block min-w-0 space-y-1 sm:col-span-2">
                <span className="text-micro font-medium text-muted">
                  研究股票池{groups.length > 0 ? `（${groups.length} 组）` : ""}
                </span>
                <select
                  value={universeRef}
                  onChange={(e) => setUniverseRef(e.target.value)}
                  className={SELECT_CLS}
                >
                  {groups.length > 0 ? (
                    <optgroup label={`主题分组（${groups.length} 组）`}>
                      {groups.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.label_zh} ({g.count} 只)
                        </option>
                      ))}
                    </optgroup>
                  ) : null}
                  <optgroup label="公共核心池">
                    <option value="pool:US">美股核心池</option>
                    <option value="pool:CN">A 股核心池</option>
                    <option value="pool:HK">港股核心池</option>
                    <option value="pool:CRYPTO">加密现货核心池</option>
                  </optgroup>
                </select>
              </label>

              <label className="block min-w-0 space-y-1">
                <span className="text-micro font-medium text-muted">检验区间</span>
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className={SELECT_CLS}
                >
                  <option value="1y">近 1 年</option>
                  <option value="2y">近 2 年（推荐）</option>
                  <option value="3y">近 3 年</option>
                  <option value="5y">近 5 年</option>
                  <option value="10y">近 10 年</option>
                </select>
              </label>

              <label className="block min-w-0 space-y-1">
                <span className="text-micro font-medium text-muted">前向窗口</span>
                <select
                  value={primaryHorizon}
                  onChange={(e) => setPrimaryHorizon(Number(e.target.value))}
                  className={SELECT_CLS}
                >
                  <option value={1}>1 交易日</option>
                  <option value={5}>5 交易日（1 周）</option>
                  <option value={10}>10 交易日（2 周）</option>
                  <option value={20}>20 交易日（1 月）</option>
                </select>
              </label>

              <label className="block min-w-0 space-y-1">
                <span className="text-micro font-medium text-muted">分位组数</span>
                <select
                  value={quantiles}
                  onChange={(e) => setQuantiles(Number(e.target.value))}
                  className={SELECT_CLS}
                >
                  <option value={3}>3 分位</option>
                  <option value={5}>5 分位</option>
                </select>
              </label>

              <label className="block min-w-0 space-y-1">
                <span className="text-micro font-medium text-muted">调仓周期</span>
                <select
                  value={rebalanceDays}
                  onChange={(e) => setRebalanceDays(Number(e.target.value))}
                  className={SELECT_CLS}
                >
                  <option value={5}>5 日调仓</option>
                  <option value={10}>10 日调仓</option>
                  <option value={20}>20 日调仓</option>
                </select>
              </label>
            </div>

            {/* 20-Factor Family Multi-Selector */}
            <div className="space-y-2.5 border-t border-line px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-micro font-medium text-inkSoft">
                  待检验因子（已选 <span className="num text-ink">{selectedFactors.length}</span> / 最多 6 个）：
                </span>
                <span className="text-nano text-muted">悬停因子芯片可查看具体定义与预期方向</span>
              </div>

              {catalogLoading && factorsByFamily.length === 0 ? (
                <LoadingBlock label="正在加载 20 个跨市场因子目录…" rows={2} />
              ) : (
                <div className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-3">
                  {factorsByFamily.map(([famKey, famGroup]) => (
                    <div
                      key={famKey}
                      className="rounded-subcard border border-line bg-panelAlt/35 p-2.5"
                    >
                      <div className="mb-1.5 flex items-center justify-between text-micro font-semibold text-ink">
                        <span>{famGroup.label}</span>
                        <span className="num text-nano font-normal text-muted">{famGroup.items.length} 项</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {famGroup.items.map((f) => {
                          const active = selectedFactors.includes(f.factor_id);
                          return (
                            <button
                              key={f.factor_id}
                              type="button"
                              title={`${f.formula_plain_zh}\n${f.direction_label_zh}`}
                              onClick={() => toggleFactor(f.factor_id)}
                              className={clsx(
                                "pressable rounded-control border px-2 py-0.5 text-left text-nano transition-colors",
                                active
                                  ? "border-accent bg-accentSoft/70 font-semibold text-accentStrong"
                                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                              )}
                            >
                              <span>{f.name_zh}</span>
                              <span className="ml-1 font-mono opacity-75">
                                ({f.direction > 0 ? "+" : "-"})
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>

          {errorMsg ? (
            <ErrorBlock
              title="截面因子检验未完成"
              message={errorMsg}
              onRetry={() => void runEvaluation()}
            />
          ) : null}

          {running && !evalRes ? (
            <Card>
              <LoadingBlock
                label={`正在对 ${selectedFactors.join("、")} 执行截面 Rank-IC、5 分位净值与 2 倍成本存活检验…`}
                rows={5}
              />
            </Card>
          ) : null}

          {evalRes ? (
            <>
              {/* Summary & Factor Comparison Table */}
              <Card>
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-2 text-body">
                      <Layers className="h-4 w-4 text-accent" aria-hidden />
                      <span>
                        {evalRes.universe_label_zh} · 截面评估报告（{evalRes.symbols_evaluated} 只有效标的 ·{" "}
                        <span className="num">
                          {evalRes.start_date} ~ {evalRes.end_date}
                        </span>
                        ）
                      </span>
                      {evalRes.disclosures_zh.length > 0 ? (
                        <InfoTip text={evalRes.disclosures_zh.join("；")} />
                      ) : null}
                    </span>
                  }
                  description={evalRes.summary_plain_zh}
                  aside={
                    <Pill tone={lifecycleMeta(evalRes.lifecycle_state).tone}>
                      {lifecycleMeta(evalRes.lifecycle_state).label}
                    </Pill>
                  }
                />

                {kpiSummary ? (
                  <div className="grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel">
                    <Metric
                      label="有效标的 / 交易日"
                      value={`${evalRes.symbols_evaluated} 只`}
                      sub={`${evalRes.trading_days} 个交易日 · ${evalRes.primary_horizon} 日前向`}
                    />
                    <Metric
                      label="领先因子均值 Rank-IC"
                      value={
                        kpiSummary.bestIc?.mean_ic_aligned != null
                          ? `${kpiSummary.bestIc.mean_ic_aligned >= 0 ? "+" : ""}${kpiSummary.bestIc.mean_ic_aligned.toFixed(4)}`
                          : "—"
                      }
                      tone={
                        (kpiSummary.bestIc?.mean_ic_aligned ?? 0) >= 0.02
                          ? "positive"
                          : (kpiSummary.bestIc?.mean_ic_aligned ?? 0) < 0
                            ? "negative"
                            : "neutral"
                      }
                      sub={kpiSummary.bestIc ? kpiSummary.bestIc.name_zh : "暂无有效 IC"}
                    />
                    <Metric
                      label="领先因子 IC-IR"
                      value={
                        kpiSummary.bestIr?.ic_ir != null
                          ? kpiSummary.bestIr.ic_ir.toFixed(2)
                          : "—"
                      }
                      sub={kpiSummary.bestIr ? kpiSummary.bestIr.name_zh : "暂无有效 IC-IR"}
                    />
                    <Metric
                      label="2 倍成本存活检验"
                      value={`${kpiSummary.survived2x} / ${kpiSummary.total}`}
                      tone={kpiSummary.survived2x > 0 ? "positive" : "neutral"}
                      sub="多头分位扣除 2x 交易成本仍为正收益"
                    />
                  </div>
                ) : null}

                <div className="space-y-3 p-4">
                  {evalRes.redundant_pairs.length > 0 ? (
                    <Notice tone="warn" title="检测到高度同源冗余因子（|r| ≥ 0.70）">
                      <ul className="list-disc space-y-1 pl-4 text-micro">
                        {evalRes.redundant_pairs.map((rp, idx) => (
                          <li key={idx}>{rp.warning_zh}</li>
                        ))}
                      </ul>
                    </Notice>
                  ) : null}

                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>因子名称</Th>
                        <Th>预期方向与公式</Th>
                        <Th align="right">覆盖率</Th>
                        <Th align="right">{evalRes.primary_horizon} 日 Rank-IC</Th>
                        <Th align="right">IC-IR / t 统计</Th>
                        <Th align="right">IC 胜率</Th>
                        <Th align="right">多空分位差</Th>
                        <Th align="right">2x 成本净收益</Th>
                        <Th>评估结论</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {evalRes.factors.map((f) => {
                        const lm = lifecycleMeta(f.lifecycle_state);
                        const isFocused = focusedReport?.factor_id === f.factor_id;
                        const qbt = f.quantile_backtest;
                        return (
                          <tr
                            key={f.factor_id}
                            onClick={() => setFocusedFactorId(f.factor_id)}
                            className={clsx(
                              "cursor-pointer transition-colors hover:bg-panelAlt/70",
                              isFocused ? "bg-accentSoft/45" : undefined,
                            )}
                          >
                            <Td>
                              <div className="font-medium text-ink">{f.name_zh}</div>
                              <div className="font-mono text-nano text-muted">{f.factor_id}</div>
                            </Td>
                            <Td className="max-w-[230px] text-micro text-inkSoft">
                              <div>{f.direction_label_zh}</div>
                              <div className="truncate text-muted" title={f.formula_plain_zh}>
                                {f.formula_plain_zh}
                              </div>
                            </Td>
                            <Td align="right" className="num">
                              {f.coverage_pct}%
                            </Td>
                            <Td
                              align="right"
                              className={clsx(
                                "num font-semibold",
                                f.mean_ic_aligned == null
                                  ? "text-muted"
                                  : f.mean_ic_aligned >= 0.02
                                    ? "text-positive"
                                    : f.mean_ic_aligned < 0
                                      ? "text-negative"
                                      : "text-ink",
                              )}
                            >
                              {f.mean_ic_aligned != null
                                ? `${f.mean_ic_aligned >= 0 ? "+" : ""}${f.mean_ic_aligned.toFixed(4)}`
                                : "—"}
                            </Td>
                            <Td align="right" className="num">
                              {f.ic_ir != null
                                ? `${f.ic_ir.toFixed(2)} / ${(f.t_stat ?? 0).toFixed(2)}`
                                : "—"}
                            </Td>
                            <Td align="right" className="num">
                              {f.ic_positive_rate_pct != null ? `${f.ic_positive_rate_pct}%` : "—"}
                            </Td>
                            <Td
                              align="right"
                              className={clsx(
                                "num font-medium",
                                (qbt?.top_minus_bottom_net_pct ?? 0) > 0
                                  ? "text-positive"
                                  : "text-negative",
                              )}
                            >
                              {qbt?.top_minus_bottom_net_pct != null
                                ? `${qbt.top_minus_bottom_net_pct >= 0 ? "+" : ""}${qbt.top_minus_bottom_net_pct}%`
                                : "—"}
                            </Td>
                            <Td
                              align="right"
                              className={clsx(
                                "num",
                                qbt?.survives_2x_cost ? "text-positive" : "text-caution",
                              )}
                            >
                              {qbt?.top_bucket_2x_cost_net_pct != null
                                ? `${qbt.top_bucket_2x_cost_net_pct >= 0 ? "+" : ""}${qbt.top_bucket_2x_cost_net_pct}%`
                                : "—"}
                            </Td>
                            <Td>
                              <Pill tone={lm.tone}>{f.verdict_label_zh}</Pill>
                            </Td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </TableWrap>

                  {/* Save & One-Click Portfolio Strategy Draft Bar */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-accent/25 bg-accentSoft/25 p-3">
                    <div className="space-y-0.5 text-micro">
                      <div className="font-medium text-ink">
                        去冗余合成打分公式：
                        <code className="ml-1.5 rounded bg-panelSolid px-1.5 py-0.5 font-mono text-nano text-accentStrong">
                          {evalRes.suggested_dsl_draft?.order_by || "—"}
                        </code>
                      </div>
                      <div className="text-nano text-muted">
                        点击表格任意因子行可切换下方分位曲线与衰减图，或直接合成策略带入回测验证。
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {canMutate ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            type="text"
                            value={studyNameInput}
                            onChange={(e) => setStudyNameInput(e.target.value)}
                            placeholder="可选：研究档案名称"
                            className="w-36 rounded-control border border-line bg-panelSolid px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                          />
                          <Button
                            variant="secondary"
                            size="sm"
                            loading={saving}
                            icon={<BookmarkPlus className="h-3.5 w-3.5" aria-hidden />}
                            onClick={() => void handleSaveStudy()}
                          >
                            保存研究记录
                          </Button>
                        </div>
                      ) : null}

                      {evalRes.suggested_dsl_draft && onSendToPortfolio ? (
                        <Button
                          variant="primary"
                          size="sm"
                          icon={<ArrowRight className="h-3.5 w-3.5" aria-hidden />}
                          onClick={() => {
                            const draft = evalRes.suggested_dsl_draft!;
                            onSendToPortfolio({
                              sourceMode: "inline",
                              kind: "dsl_cross_section",
                              nameZh: draft.name_zh,
                              sourceCode: JSON.stringify(draft, null, 2),
                              universeRef: draft.universe,
                              params: {
                                top_n: draft.top_n,
                                rebalance: draft.rebalance,
                                weight_scheme: draft.weight_scheme,
                              },
                              autoAction: "backtest",
                            });
                          }}
                        >
                          带入组合回测验证
                        </Button>
                      ) : null}
                    </div>
                  </div>
                </div>
              </Card>

              {/* Focused Single-Factor Deep Dive: Quantile Curves + IC Decay + Correlation Heatmap */}
              {focusedReport ? (
                <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
                  {/* Left: Quantile Bucket Curves & Bucket Table */}
                  <Card>
                    <CardHeader
                      title={
                        <span className="flex items-center gap-1.5">
                          <span>「{focusedReport.name_zh}」分位组合净值曲线</span>
                          <InfoTip text="按因子截面排序等分为多组，次日开盘价成交；红色虚线为最高分位在 2 倍交易成本压力下的净值表现。" />
                        </span>
                      }
                      description={focusedReport.plain_verdict_zh}
                    />
                    <div className="space-y-3 border-t border-line p-4">
                      {focusedReport.quantile_backtest &&
                      focusedReport.quantile_backtest.equity_curves.length > 1 ? (
                        <>
                          <div className="h-56 w-full">
                            <ResponsiveContainer width="100%" height="100%">
                              <LineChart data={focusedReport.quantile_backtest.equity_curves}>
                                <CartesianGrid stroke={gridColor} strokeDasharray="3 3" />
                                <XAxis
                                  dataKey="date"
                                  tick={{ fill: tickColor, fontSize: 10 }}
                                  minTickGap={28}
                                />
                                <YAxis
                                  domain={["auto", "auto"]}
                                  tick={{ fill: tickColor, fontSize: 10 }}
                                  width={46}
                                />
                                <Tooltip />
                                {focusedReport.quantile_backtest.buckets.map((b, idx) => (
                                  <Line
                                    key={b.bucket}
                                    type="monotone"
                                    dataKey={b.bucket}
                                    name={b.label_zh}
                                    stroke={BUCKET_COLORS[idx % BUCKET_COLORS.length]}
                                    strokeWidth={
                                      idx === focusedReport.quantile_backtest!.buckets.length - 1
                                        ? 2.4
                                        : 1.3
                                    }
                                    dot={false}
                                  />
                                ))}
                                <Line
                                  type="monotone"
                                  dataKey="top_2x_cost"
                                  name="最高分位 (2 倍成本)"
                                  stroke="#EF4444"
                                  strokeDasharray="4 4"
                                  strokeWidth={1.5}
                                  dot={false}
                                />
                              </LineChart>
                            </ResponsiveContainer>
                          </div>

                          <TableWrap>
                            <thead>
                              <tr>
                                <Th>分位组</Th>
                                <Th align="right">扣费净收益</Th>
                                <Th align="right">毛收益 / 成本拖累</Th>
                                <Th align="right">夏普</Th>
                                <Th align="right">最大回撤</Th>
                              </tr>
                            </thead>
                            <tbody>
                              {focusedReport.quantile_backtest.buckets.map((b) => (
                                <tr key={b.bucket}>
                                  <Td className="font-medium">{b.label_zh}</Td>
                                  <Td
                                    align="right"
                                    className={clsx(
                                      "num font-semibold",
                                      b.net_return_pct >= 0 ? "text-positive" : "text-negative",
                                    )}
                                  >
                                    {b.net_return_pct >= 0 ? "+" : ""}
                                    {b.net_return_pct}%
                                  </Td>
                                  <Td align="right" className="num text-micro text-muted">
                                    {b.gross_return_pct >= 0 ? "+" : ""}
                                    {b.gross_return_pct}% / -{b.cost_drag_pct}%
                                  </Td>
                                  <Td align="right" className="num">
                                    {b.sharpe_ratio != null ? b.sharpe_ratio.toFixed(2) : "—"}
                                  </Td>
                                  <Td align="right" className="num text-negative">
                                    -{b.max_drawdown_pct}%
                                  </Td>
                                </tr>
                              ))}
                            </tbody>
                          </TableWrap>
                        </>
                      ) : (
                        <EmptyBlock
                          title="当前因子暂无可绘制的分位净值曲线"
                          description={focusedReport.plain_verdict_zh}
                        />
                      )}
                    </div>
                  </Card>

                  {/* Right: Multi-Horizon IC Decay + Color-Coded Factor Correlation Heatmap */}
                  <Card>
                    <CardHeader
                      title={
                        <span className="flex items-center gap-1.5">
                          <span>「{focusedReport.name_zh}」IC 衰减 & 相关性热力图</span>
                          <InfoTip text="柱状图展示因子在 1 / 5 / 10 / 20 个交易日前向窗口的均值 Rank-IC 衰减特征；热力图展示因子两两截面 Spearman 秩相关系数，|r| ≥ 0.70 标记为同源冗余。" />
                        </span>
                      }
                      description="衡量因子预测半衰期与多因子组合的分散度。"
                    />
                    <div className="space-y-3.5 border-t border-line p-4">
                      {focusedReport.ic_decay.length > 0 ? (
                        <div className="h-44 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <BarChart
                              data={focusedReport.ic_decay.map((d) => ({
                                horizon: `${d.horizon_days}日`,
                                mean_ic: d.mean_ic_aligned ?? 0,
                                ic_ir: d.ic_ir ?? 0,
                              }))}
                            >
                              <CartesianGrid stroke={gridColor} strokeDasharray="3 3" />
                              <XAxis dataKey="horizon" tick={{ fill: tickColor, fontSize: 11 }} />
                              <YAxis tick={{ fill: tickColor, fontSize: 10 }} width={46} />
                              <Tooltip />
                              <Bar
                                dataKey="mean_ic"
                                name="方向对齐均值 IC"
                                fill="#0EA5E9"
                                radius={[4, 4, 0, 0]}
                              />
                            </BarChart>
                          </ResponsiveContainer>
                        </div>
                      ) : null}

                      {/* Cross-Factor Spearman Correlation Heatmap */}
                      {evalRes.correlation_matrix.length > 1 ? (
                        <div className="space-y-1.5">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-micro font-medium text-ink">
                            <span className="inline-flex items-center gap-1.5">
                              <GitCompareArrows className="h-3.5 w-3.5 text-accent" aria-hidden />
                              因子截面秩相关性热力图
                            </span>
                            <span className="text-nano font-normal text-muted">
                              浅蓝正相关 · 淡红负相关 · 琥珀高亮 |r| ≥ 0.70
                            </span>
                          </div>
                          <div className="overflow-x-auto">
                            <table className="w-full border-separate border-spacing-1 text-center">
                              <thead>
                                <tr>
                                  <th className="px-2 py-1 text-left text-nano font-medium text-muted">因子</th>
                                  {evalRes.correlation_matrix.map((col) => (
                                    <th
                                      key={col.factor_id}
                                      className="px-2 py-1 font-mono text-nano font-medium text-muted"
                                    >
                                      {col.factor_id}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {evalRes.correlation_matrix.map((row) => (
                                  <tr key={row.factor_id}>
                                    <td className="whitespace-nowrap px-2 py-1.5 text-left text-micro font-medium text-ink">
                                      {row.name_zh}
                                    </td>
                                    {evalRes.correlation_matrix.map((col) => {
                                      const val = row.correlations[col.factor_id];
                                      const isDiag = row.factor_id === col.factor_id;
                                      return (
                                        <td
                                          key={col.factor_id}
                                          title={`${row.name_zh} vs ${col.name_zh}: ${val != null ? val.toFixed(3) : "—"}`}
                                          className={clsx(
                                            "num rounded-control px-2 py-1.5 text-micro",
                                            corrHeatStyle(val, isDiag),
                                          )}
                                        >
                                          {val != null ? val.toFixed(2) : "—"}
                                        </td>
                                      );
                                    })}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  </Card>
                </div>
              ) : null}
            </>
          ) : null}

          {/* Saved Factor Studies */}
          {savedStudies.length > 0 ? (
            <Card>
              <CardHeader
                title={`已保存的因子研究档案 (${savedStudies.length})`}
                description="随时回看历史因子评估结论或带入组合回测。"
              />
              <div className="px-4 pb-4">
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>研究名称</Th>
                      <Th>股票池</Th>
                      <Th>检验因子</Th>
                      <Th>结论</Th>
                      <Th>操作</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {savedStudies.map((st) => (
                      <tr key={st.id}>
                        <Td className="font-medium text-ink">{st.name_zh}</Td>
                        <Td className="text-micro">{st.universe_label_zh || st.universe_ref}</Td>
                        <Td className="font-mono text-nano text-muted">
                          {st.factor_ids.join(", ")}
                        </Td>
                        <Td>
                          <Pill tone={lifecycleMeta(st.lifecycle_state).tone}>
                            {lifecycleMeta(st.lifecycle_state).label}
                          </Pill>
                        </Td>
                        <Td>
                          <div className="flex items-center gap-1.5">
                            {st.suggested_dsl_draft && onSendToPortfolio ? (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() =>
                                  onSendToPortfolio({
                                    sourceMode: "inline",
                                    kind: "dsl_cross_section",
                                    nameZh: String(st.suggested_dsl_draft?.name_zh || st.name_zh),
                                    sourceCode: JSON.stringify(st.suggested_dsl_draft, null, 2),
                                    universeRef: st.universe_ref,
                                    autoAction: "backtest",
                                  })
                                }
                              >
                                送入组合回测
                              </Button>
                            ) : null}
                            {canMutate ? (
                              <button
                                type="button"
                                onClick={() => void handleDeleteStudy(st.id)}
                                className="rounded p-1 text-muted hover:text-negative"
                                aria-label="删除因子研究记录"
                              >
                                <Trash2 className="h-3.5 w-3.5" aria-hidden />
                              </button>
                            ) : null}
                          </div>
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </TableWrap>
              </div>
            </Card>
          ) : null}
        </>
      ) : (
        /* SubView === "trials": Full Append-Only Research Trial Ledger & Holdout Pollution Guard */
        <Card>
          <CardHeader
            title={
              <span className="flex items-center gap-2 text-body">
                <ShieldAlert className="h-4 w-4 text-accent" aria-hidden />
                <span>研究与寻优试验台账</span>
                <InfoTip text="按只追加不篡改规范记录每一次因子检验、组合回测与参数进化尝试，监控盲测保留集是否被重复解封，防止挑樱桃偏差。" />
              </span>
            }
            description="完整记录所有成功、失败与取消的研究尝试，保障统计验真独立性。"
            aside={
              trialsRes ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="neutral">累计参数评估 {trialsRes.total_parameter_trials} 次</Badge>
                  <Badge tone={trialsRes.polluted_count > 0 ? "caution" : "positive"}>
                    保留集污染预警 {trialsRes.polluted_count} 次
                  </Badge>
                </div>
              ) : null
            }
          />
          <div className="px-4 pb-4">
            {!trialsRes || trialsRes.items.length === 0 ? (
              <EmptyBlock
                title="当前暂无研究试验记录"
                description="运行截面因子评估、多股组合回测或三段式参数进化后，系统会自动记录不可篡改的试验流水。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>实验编号 / 时间</Th>
                    <Th>类型</Th>
                    <Th>名称与股票池</Th>
                    <Th align="right">评估组数</Th>
                    <Th>盲测解封检查</Th>
                    <Th>状态 / 结论</Th>
                  </tr>
                </thead>
                <tbody>
                  {trialsRes.items.map((tr) => (
                    <tr key={tr.id}>
                      <Td>
                        <div className="font-mono text-nano text-ink">{tr.experiment_uid}</div>
                        <div className="num text-nano text-muted">
                          {tr.created_at ? tr.created_at.slice(0, 19).replace("T", " ") : "—"}
                        </div>
                      </Td>
                      <Td>
                        <Badge tone="neutral">{trialKindLabel(tr.run_kind)}</Badge>
                      </Td>
                      <Td>
                        <div className="font-medium text-ink">{tr.name_zh}</div>
                        <div className="text-micro text-muted">{tr.universe_ref}</div>
                      </Td>
                      <Td align="right" className="num font-medium">
                        {tr.trials_count}
                      </Td>
                      <Td>
                        {tr.holdout_polluted ? (
                          <Pill tone="caution">已触发重复解封降级</Pill>
                        ) : tr.holdout_unsealed ? (
                          <Pill tone="accent">已解封盲测 1 次</Pill>
                        ) : (
                          <span className="text-micro text-muted">未触碰盲测区</span>
                        )}
                      </Td>
                      <Td>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Pill
                            tone={
                              tr.status === "SUCCEEDED"
                                ? "positive"
                                : tr.status === "CANCELLED"
                                  ? "caution"
                                  : "negative"
                            }
                          >
                            {tr.status}
                          </Pill>
                          {tr.verdict ? <Badge tone="neutral">{tr.verdict}</Badge> : null}
                        </div>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </TableWrap>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
