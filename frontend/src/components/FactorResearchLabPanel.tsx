"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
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
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
} from "@/components/ui";
import { useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import {
  factorAvailabilityLabel,
  factorAvailabilityTone,
  factorAvailabilityWindow,
} from "@/features/strategy/factorAvailability";

type SubView = "lab" | "trials";

const BUCKET_COLORS = ["#64748B", "#0EA5E9", "#8B5CF6", "#F59E0B", "#10B981"];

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
  const [catalogStatus, setCatalogStatus] = useState<"loading" | "ready" | "error">("loading");
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [pledgeZh, setPledgeZh] = useState<string>("");
  const [groups, setGroups] = useState<EngineUniverseGroup[]>([]);

  // Form Controls
  const [selectedFactors, setSelectedFactors] = useState<string[]>([
    "ret_20d",
    "volatility_20d",
    "cmf_20",
  ]);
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
  const [archiveError, setArchiveError] = useState<string | null>(null);

  const loadCatalog = useCallback(async () => {
    setCatalogStatus("loading");
    setCatalogError(null);
    setCatalog([]);
    setPledgeZh("");
    setGroups([]);
    setSelectedFactors([]);
    setUniverseRef("pool:US");
    const [catalogResult, universeResult] = await Promise.allSettled([
      fetchEngineFactorsCatalog(),
      fetchEngineUniverses(),
    ]);
    const errors: string[] = [];
    if (catalogResult.status === "fulfilled") {
      const nextCatalog = catalogResult.value.factors || [];
      setCatalog(nextCatalog);
      setPledgeZh(catalogResult.value.honesty_pledge_zh || "");
      const availableIds = new Set(nextCatalog.map((item) => item.factor_id));
      setSelectedFactors((prev) => {
        const retained = prev.filter((id) => availableIds.has(id));
        if (retained.length > 0) return retained.slice(0, 6);
        return nextCatalog.slice(0, Math.min(3, nextCatalog.length)).map((item) => item.factor_id);
      });
    } else {
      errors.push(
        catalogResult.reason instanceof ApiError
          ? `因子目录：${catalogResult.reason.message}`
          : "因子目录读取失败",
      );
    }
    if (universeResult.status === "fulfilled") {
      const nextGroups = universeResult.value.watchlist_groups || [];
      setGroups(nextGroups);
      if (nextGroups.length > 0) setUniverseRef(nextGroups[0].id);
    } else {
      errors.push(
        universeResult.reason instanceof ApiError
          ? `研究股票池：${universeResult.reason.message}`
          : "研究股票池读取失败",
      );
    }
    setCatalogStatus(errors.length === 0 ? "ready" : "error");
    setCatalogError(errors.length > 0 ? errors.join("；") : null);
  }, []);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  const refreshSavedAndTrials = useCallback(async () => {
    setLoadingTrials(true);
    setArchiveError(null);
    setSavedStudies([]);
    setTrialsRes(null);
    const [studiesResult, trialsResult] = await Promise.allSettled([
      fetchSavedEngineFactorStudies(25),
      fetchEngineResearchTrials({ limit: 60 }),
    ]);
    const errors: string[] = [];
    if (studiesResult.status === "fulfilled") {
      setSavedStudies(studiesResult.value.items || []);
    } else {
      errors.push("已保存研究档案读取失败");
    }
    if (trialsResult.status === "fulfilled") {
      setTrialsRes(trialsResult.value);
    } else {
      errors.push("试验审计流水读取失败");
    }
    setArchiveError(errors.length > 0 ? errors.join("；") : null);
    setLoadingTrials(false);
  }, []);

  useEffect(() => {
    void refreshSavedAndTrials();
  }, [refreshSavedAndTrials]);

  useEffect(() => {
    setEvalRes(null);
  }, [selectedFactors, universeRef, period, primaryHorizon, quantiles, rebalanceDays]);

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
        toast({ tone: "info", title: "单次最多同时对比 6 个因子，以保持相关性矩阵清晰可读" });
        return prev;
      }
      return [...prev, fid];
    });
  };

  const handleEvaluate = async () => {
    if (catalogStatus !== "ready" || catalog.length === 0 || groups.length === 0) {
      setEvalRes(null);
      setErrorMsg("因子目录或研究股票池尚未完整返回，不能运行因子检验。");
      return;
    }
    if (selectedFactors.length === 0) return;
    setRunning(true);
    setErrorMsg(null);
    setEvalRes(null);
    try {
      const res = await evaluateEngineFactors({
        factor_ids: selectedFactors,
        universe_ref: universeRef,
        period,
        primary_horizon: primaryHorizon,
        quantiles,
        rebalance_days: rebalanceDays,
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

  const tickColor = isDark ? "#92AECC" : "#445E7D";
  const gridColor = isDark ? "rgba(112,160,214,0.18)" : "rgba(98,132,169,0.18)";

  return (
    <div className="space-y-4">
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
              label:
                catalogStatus === "ready"
                  ? `透明跨市场因子实验室 (${catalog.length} 因子)`
                  : catalogStatus === "loading"
                    ? "透明跨市场因子实验室（数量加载中）"
                    : "透明跨市场因子实验室（数量未返回）",
              icon: <FlaskConical className="h-3.5 w-3.5" aria-hidden />,
            },
            {
              id: "trials",
              label: `全量试验台账 & 保留集防污染 (${
                trialsRes ? `${trialsRes.count}` : "数量未返回"
              })`,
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

      {catalogError ? (
        <Notice tone="warn" title="部分因子参考数据未返回">
          <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
            <span>{catalogError}。未返回的部分保持为空，不补静态数量或示例因子。</span>
            <Button size="sm" variant="secondary" onClick={() => void loadCatalog()}>
              重新读取
            </Button>
          </div>
        </Notice>
      ) : null}

      {archiveError ? (
        <Notice tone="warn" title="部分研究档案未返回">
          <div className="flex flex-wrap items-center justify-between gap-2 text-micro">
            <span>{archiveError}。旧台账已清空，避免把过期内容当作本次结果。</span>
            <Button size="sm" variant="secondary" onClick={() => void refreshSavedAndTrials()}>
              重新读取
            </Button>
          </div>
        </Notice>
      ) : null}

      {subView === "lab" ? (
        <>
          <Card>
            <CardHeader
              title={
                <span className="flex items-center gap-1.5 text-body">
                  <FlaskConical className="h-4 w-4 text-accent" aria-hidden />
                  透明截面因子实验室（IC / 衰减 / 五分位净值 / 2倍成本压力 / 冗余相关性）
                </span>
              }
              description={
                pledgeZh ||
                "不堆砌不可解释的黑箱公式；所有因子与统一策略引擎同源，前向收益严格从次日开盘价起算，缺失值如实留空。"
              }
            />

            {/* Controls Row */}
            <div className="grid grid-cols-1 gap-3 border-t border-line px-4 py-3 md:grid-cols-2 lg:grid-cols-5">
              <label className="block space-y-1 lg:col-span-2">
                <span className="text-micro font-medium text-muted">
                  研究股票池（{groups.length > 0 ? `${groups.length} 个主题分组 / ` : ""}市场池）
                </span>
                <select
                  value={universeRef}
                  onChange={(e) => setUniverseRef(e.target.value)}
                  className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
                >
                  {groups.length > 0 ? (
                    <optgroup label={`自选主题分组（当前 ${groups.length} 组）`}>
                      {groups.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.label_zh} ({g.count} 只)
                        </option>
                      ))}
                    </optgroup>
                  ) : null}
                  <optgroup label="跨市场公共核心池">
                    <option value="pool:US">美股核心池</option>
                    <option value="pool:CN">A 股核心池</option>
                    <option value="pool:HK">港股核心池</option>
                    <option value="pool:CRYPTO">加密现货核心池</option>
                  </optgroup>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="text-micro font-medium text-muted">检验区间</span>
                <select
                  value={period}
                  onChange={(e) => setPeriod(e.target.value)}
                  className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
                >
                  <option value="1y">近 1 年</option>
                  <option value="2y">近 2 年（推荐）</option>
                  <option value="3y">近 3 年</option>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="text-micro font-medium text-muted">主前向窗口（IC）</span>
                <select
                  value={primaryHorizon}
                  onChange={(e) => setPrimaryHorizon(Number(e.target.value))}
                  className="w-full rounded-lg border border-border bg-surface/80 px-2.5 py-2 text-body text-ink focus:border-accent focus:outline-none"
                >
                  <option value={1}>1 交易日</option>
                  <option value={5}>5 交易日（1周）</option>
                  <option value={10}>10 交易日（2周）</option>
                  <option value={20}>20 交易日（1月）</option>
                </select>
              </label>

              <label className="block space-y-1">
                <span className="text-micro font-medium text-muted">分位组数 & 调仓</span>
                <div className="grid grid-cols-2 gap-1.5">
                  <select
                    value={quantiles}
                    onChange={(e) => setQuantiles(Number(e.target.value))}
                    className="w-full rounded-lg border border-border bg-surface/80 px-2 py-2 text-body text-ink focus:border-accent focus:outline-none"
                  >
                    <option value={3}>3 分位</option>
                    <option value={5}>5 分位</option>
                  </select>
                  <select
                    value={rebalanceDays}
                    onChange={(e) => setRebalanceDays(Number(e.target.value))}
                    className="w-full rounded-lg border border-border bg-surface/80 px-2 py-2 text-body text-ink focus:border-accent focus:outline-none"
                  >
                    <option value={5}>5日调仓</option>
                    <option value={10}>10日调仓</option>
                    <option value={20}>20日调仓</option>
                  </select>
                </div>
              </label>
            </div>

            {/* Dynamically returned factor-family multi-selector */}
            <div className="space-y-3 border-t border-line px-4 py-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-micro font-medium text-inkSoft">
                  勾选待检验因子（已选 {selectedFactors.length} / 最多 6 个，点击即可切换）：
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="primary"
                    size="sm"
                    loading={running}
                    disabled={
                      catalogStatus !== "ready" ||
                      catalog.length === 0 ||
                      groups.length === 0
                    }
                    title={
                      catalogStatus === "ready" && catalog.length > 0 && groups.length > 0
                        ? "使用后端返回的真实因子目录运行"
                        : "因子目录或研究股票池尚未完整返回，不能运行"
                    }
                    icon={<Play className="h-3.5 w-3.5" aria-hidden />}
                    onClick={() => void handleEvaluate()}
                  >
                    运行截面因子检验
                  </Button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-3">
                {factorsByFamily.map(([famKey, famGroup]) => (
                  <div
                    key={famKey}
                    className="rounded-xl border border-border/70 bg-surface/50 p-2.5"
                  >
                    <div className="mb-1.5 flex items-center justify-between text-micro font-semibold text-ink">
                      <span>{famGroup.label}</span>
                      <span className="text-muted">{famGroup.items.length} 项</span>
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
                              "rounded-md border px-2 py-1 text-left text-nano transition-colors",
                              active
                                ? "border-accent bg-accent/15 font-medium text-accent"
                                : "border-border/70 bg-panel text-inkSoft hover:border-accent/40",
                            )}
                          >
                            <span>{f.name_zh}</span>
                            <span className="ml-1 font-mono text-nano opacity-75">
                              ({f.direction > 0 ? "+" : "-"})
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </Card>

          {errorMsg ? <ErrorBlock message={errorMsg} /> : null}

          {evalRes ? (
            <>
              {/* Summary & One-Click DSL Handoff Card */}
              <Card>
                <CardHeader
                  title={
                    <span className="flex items-center gap-2 text-body">
                      <Layers className="h-4 w-4 text-accent" aria-hidden />
                      {evalRes.universe_label_zh} · 因子检验报告（{evalRes.symbols_evaluated} 只有效标的 ·{" "}
                      {evalRes.start_date} ~ {evalRes.end_date}）
                    </span>
                  }
                  aside={
                    <Pill tone={lifecycleMeta(evalRes.lifecycle_state).tone}>
                      {lifecycleMeta(evalRes.lifecycle_state).label}
                    </Pill>
                  }
                />

                <div className="space-y-3 px-4 pb-4">
                  <Notice tone="info" title="截面因子综合诊断">
                    {evalRes.summary_plain_zh}
                  </Notice>

                  {evalRes.factor_availability?.some((item) => !item.available) ? (
                    <Notice tone="warn" title="不可用因子已如实标注，不计作成功">
                      <ul className="list-disc space-y-1 pl-4 text-micro">
                        {evalRes.factor_availability
                          .filter((item) => !item.available)
                          .map((item) => (
                            <li key={item.factor_id}>
                              <span className="font-medium">{item.name_zh}</span>：{item.reason_zh}
                            </li>
                          ))}
                      </ul>
                    </Notice>
                  ) : null}

                  {evalRes.redundant_pairs.length > 0 ? (
                    <Notice tone="warn" title="检测到高度同源冗余因子（避免重复加权）">
                      <ul className="list-disc space-y-1 pl-4 text-micro">
                        {evalRes.redundant_pairs.map((rp, idx) => (
                          <li key={idx}>{rp.warning_zh}</li>
                        ))}
                      </ul>
                    </Notice>
                  ) : null}

                  {/* Factor Comparison Summary Table */}
                  <TableWrap>
                    <thead>
                      <tr>
                        <Th>因子名称 / ID</Th>
                        <Th>方向与公式说明</Th>
                        <Th className="text-right">截面覆盖率</Th>
                        <Th>因子可得性</Th>
                        <Th className="text-right">{evalRes.primary_horizon}日均值 IC</Th>
                        <Th className="text-right">ICIR / t统计</Th>
                        <Th className="text-right">IC 胜率</Th>
                        <Th className="text-right">多空分位差 (1x)</Th>
                        <Th className="text-right">多头组 2x成本净值</Th>
                        <Th>生命周期结论</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {evalRes.factors.map((f) => {
                        const lm = lifecycleMeta(f.lifecycle_state);
                        const isFocused = focusedReport?.factor_id === f.factor_id;
                        const qbt = f.quantile_backtest;
                        const availability = evalRes.factor_availability?.find(
                          (item) => item.factor_id === f.factor_id,
                        );
                        return (
                          <tr
                            key={f.factor_id}
                            onClick={() => setFocusedFactorId(f.factor_id)}
                            className={clsx(
                              "cursor-pointer transition-colors hover:bg-surface/70",
                              isFocused ? "bg-accent/10" : undefined,
                            )}
                          >
                            <Td>
                              <div className="font-medium text-ink">{f.name_zh}</div>
                              <div className="font-mono text-nano text-muted">{f.factor_id}</div>
                            </Td>
                            <Td className="max-w-[240px] text-micro text-inkSoft">
                              <div>{f.direction_label_zh}</div>
                              <div className="truncate text-muted" title={f.formula_plain_zh}>
                                {f.formula_plain_zh}
                              </div>
                            </Td>
                            <Td className="num text-right">
                              {availability && !availability.available ? "—" : `${f.coverage_pct}%`}
                            </Td>
                            <Td className="max-w-[220px] text-micro">
                              {availability ? (
                                <div className="space-y-1" title={availability.reason_zh}>
                                  <Pill tone={factorAvailabilityTone(availability)}>
                                    {factorAvailabilityLabel(availability)}
                                  </Pill>
                                  <div className="text-nano text-muted">
                                    {factorAvailabilityWindow(availability)}
                                  </div>
                                </div>
                              ) : (
                                <span className="text-caution" title="后端未返回该因子的可得性，不能视为可用">
                                  未返回
                                </span>
                              )}
                            </Td>
                            <Td
                              className={clsx(
                                "num text-right font-semibold",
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
                            <Td className="num text-right">
                              {f.ic_ir != null
                                ? `${f.ic_ir.toFixed(2)} / ${(f.t_stat ?? 0).toFixed(2)}`
                                : "—"}
                            </Td>
                            <Td className="num text-right">
                              {f.ic_positive_rate_pct != null ? `${f.ic_positive_rate_pct}%` : "—"}
                            </Td>
                            <Td
                              className={clsx(
                                "num text-right font-medium",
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
                              className={clsx(
                                "num text-right",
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
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent/30 bg-accent/5 p-3">
                    <div className="space-y-0.5 text-micro">
                      <div className="font-medium text-ink">
                        自动去冗余合成选股公式：
                        <code className="ml-1.5 rounded bg-panel px-1.5 py-0.5 font-mono text-nano text-accent">
                          {evalRes.suggested_dsl_draft?.order_by || "—"}
                        </code>
                      </div>
                      <div className="text-muted">
                        点击表格任意行可切换下方分位净值曲线与 IC 衰减图；也可直接把去冗余后的因子合成为声明式组合策略送入三段式盲测。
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
                            className="w-36 rounded-lg border border-border bg-panel px-2 py-1 text-micro text-ink focus:border-accent focus:outline-none"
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
                          一键送入组合回测 & 盲测进化
                        </Button>
                      ) : null}
                    </div>
                  </div>
                </div>
              </Card>

              {/* Focused Single-Factor Deep Dive: Quantile Curves + IC Decay + Correlation Matrix */}
              {focusedReport ? (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  {/* Left: Quantile Bucket Curves & Bucket Table */}
                  <Card>
                    <CardHeader
                      title={`「${focusedReport.name_zh}」分位组合净值曲线（次日开盘成交 · 含双倍成本虚线）`}
                      description={focusedReport.plain_verdict_zh}
                    />
                    <div className="space-y-3 px-4 pb-4">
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
                                  name="最高分位 (2倍成本压力)"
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
                                <Th className="text-right">扣费净收益</Th>
                                <Th className="text-right">毛收益 / 成本拖累</Th>
                                <Th className="text-right">夏普</Th>
                                <Th className="text-right">最大回撤</Th>
                              </tr>
                            </thead>
                            <tbody>
                              {focusedReport.quantile_backtest.buckets.map((b) => (
                                <tr key={b.bucket}>
                                  <Td className="font-medium">{b.label_zh}</Td>
                                  <Td
                                    className={clsx(
                                      "num text-right font-semibold",
                                      b.net_return_pct >= 0 ? "text-positive" : "text-negative",
                                    )}
                                  >
                                    {b.net_return_pct >= 0 ? "+" : ""}
                                    {b.net_return_pct}%
                                  </Td>
                                  <Td className="num text-right text-micro text-muted">
                                    {b.gross_return_pct >= 0 ? "+" : ""}
                                    {b.gross_return_pct}% / -{b.cost_drag_pct}%
                                  </Td>
                                  <Td className="num text-right">
                                    {b.sharpe_ratio != null ? b.sharpe_ratio.toFixed(2) : "—"}
                                  </Td>
                                  <Td className="num text-right text-negative">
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

                  {/* Right: Multi-Horizon IC Decay + Cumulative IC + Cross-Factor Correlation */}
                  <Card>
                    <CardHeader
                      title={`「${focusedReport.name_zh}」多持有期 IC 衰减 & 因子间秩相关矩阵`}
                      description="观察因子预测能力在 1 / 5 / 10 / 20 个交易日上的衰减速度，以及与其他因子的相关性。"
                    />
                    <div className="space-y-3 px-4 pb-4">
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

                      {/* Cross-Factor Spearman Correlation Matrix */}
                      {evalRes.correlation_matrix.length > 1 ? (
                        <div className="space-y-1.5">
                          <div className="flex items-center gap-1.5 text-micro font-medium text-ink">
                            <GitCompareArrows className="h-3.5 w-3.5 text-accent" aria-hidden />
                            多因子截面秩相关矩阵（|r| ≥ 0.70 高亮提示同源冗余）
                          </div>
                          <TableWrap>
                            <thead>
                              <tr>
                                <Th>因子</Th>
                                {evalRes.correlation_matrix.map((col) => (
                                  <Th key={col.factor_id} className="text-right font-mono text-nano">
                                    {col.factor_id}
                                  </Th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {evalRes.correlation_matrix.map((row) => (
                                <tr key={row.factor_id}>
                                  <Td className="text-micro font-medium">{row.name_zh}</Td>
                                  {evalRes.correlation_matrix.map((col) => {
                                    const val = row.correlations[col.factor_id];
                                    const isDiag = row.factor_id === col.factor_id;
                                    const highCorr = !isDiag && val != null && Math.abs(val) >= 0.7;
                                    return (
                                      <Td
                                        key={col.factor_id}
                                        className={clsx(
                                          "num text-right text-micro",
                                          isDiag
                                            ? "text-muted"
                                            : highCorr
                                              ? "font-semibold text-caution"
                                              : "text-inkSoft",
                                        )}
                                      >
                                        {val != null ? val.toFixed(2) : "—"}
                                      </Td>
                                    );
                                  })}
                                </tr>
                              ))}
                            </tbody>
                          </TableWrap>
                        </div>
                      ) : null}

                      {/* Disclosures */}
                      <div className="rounded-lg border border-border/60 bg-surface/50 p-2.5 text-nano text-muted">
                        {evalRes.disclosures_zh.map((d, idx) => (
                          <div key={idx}>• {d}</div>
                        ))}
                      </div>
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
                title={`已保存的截面因子研究档案 (${savedStudies.length})`}
                description="随时回看历史因子检验结论，或一键将合成策略草案带入组合回测。"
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
                全量研究与寻优试验台账（防挑樱桃偏差 & 盲测保留区重复解封监控）
              </span>
            }
            description="严格按规范只追加不篡改：无论成功、取消、失败还是重复解封保留集，全部真实入账，防止只挑好看结果展示。"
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
                description="运行截面因子检验、多标组合回测或三段式参数进化后，系统会自动在此追加不可篡改的试验审计流水。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>实验编号 / 时间</Th>
                    <Th>类型</Th>
                    <Th>名称与股票池</Th>
                    <Th className="text-right">评估组数</Th>
                    <Th>盲测解封 / 污染检查</Th>
                    <Th>执行状态 / 结论</Th>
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
                      <Td className="num text-right font-medium">{tr.trials_count}</Td>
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
