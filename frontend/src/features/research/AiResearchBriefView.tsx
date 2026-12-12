"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  AlertTriangle,
  BookOpenText,
  ChartCandlestick,
  ClipboardCopy,
  Download,
  FileSpreadsheet,
  Lock,
  Printer,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  fetchBars,
  fetchFundamentals,
  fetchResearch,
  fetchScore,
  fetchSrAnchors,
  fetchSymbolPrediction,
  runResearchStressTest,
  type Bar,
  type FundamentalSnapshot,
  type ResearchBrief,
  type ResearchDimension,
  type ResearchStressTestResponse,
  type ScoreResult,
  type SrAnchorResponse,
  type SymbolPredictionResponse,
} from "@/lib/api";
import {
  getLastSymbol,
  inferMarketLabel,
  isValidNavigableSymbol,
  labelMetricKey,
  normalizeSymbolInput,
} from "@/lib/format";
import { formatPe } from "@/lib/financialSemantics";
import { guardSymbolIdentity, queryKeys } from "@/lib/queryClient";
import { useViewer } from "@/lib/viewer";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { useResource } from "@/hooks/useResource";
import { ResearchPageHeader } from "@/features/predictions/ResearchPageHeader";
import { ResearchSymbolBar } from "@/features/predictions/ResearchSymbolBar";
import { ResearchCoreConclusion } from "@/features/research/ResearchCoreConclusion";
import { ResearchArgumentChain } from "@/features/research/ResearchArgumentChain";
import { ResearchFiveDimensionCard } from "@/features/research/ResearchFiveDimensionCard";
import { ResearchEvidenceSources } from "@/features/research/ResearchEvidenceSources";
import { ResearchScenarioCard } from "@/features/research/ResearchScenarioCard";
import { deriveArgumentGroups } from "@/features/research/researchDerive";
import { CompanyIntelligencePanel } from "@/components/CompanyIntelligencePanel";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import {
  ChevronToggle,
  Collapsible,
  MotionPanel,
  useToast,
} from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtCompact,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type DimFilter = "all" | "fact" | "inference" | "falsification";
type EmbeddedResearchTab = "arguments" | "intel" | "events";

const EMBEDDED_RESEARCH_TABS: { id: EmbeddedResearchTab; label: string }[] = [
  { id: "arguments", label: "核心论据与反方质询" },
  { id: "intel", label: "公告与行业景气" },
  { id: "events", label: "近期动态与事件" },
];

const DIM_TYPE_META: Record<
  string,
  { label: string; tone: "neutral" | "accent" | "caution" }
> = {
  fact: { label: "实盘事实", tone: "neutral" },
  inference: { label: "量化推断", tone: "accent" },
  falsification: { label: "证伪条件", tone: "caution" },
};

function fmtPctRatio(v: number | null | undefined, signed = false): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "数据暂缺";
  const pct = v * 100;
  return `${signed && pct > 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

function fmtOptNum(v: number | null | undefined, digits = 2, suffix = ""): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "数据暂缺";
  return `${fmtNumber(v, digits)}${suffix}`;
}

function buildResearchMarkdown(brief: ResearchBrief, fundamentals: FundamentalSnapshot | null): string {
  const lines: string[] = [];
  lines.push(`# ${brief.canonical_symbol}（${brief.name}）证据链深度研报`);
  lines.push("");
  lines.push(`- **生成时间**：${brief.generated_at}`);
  lines.push(`- **生成平台**：QuantPilot AI 投研工作台`);
  lines.push(
    `- **市场与币种**：${inferMarketLabel(brief.market || brief.canonical_symbol)} · 交易币种 ${brief.currency}${
      brief.financial_currency && brief.financial_currency !== brief.currency
        ? `（财报披露币种 ${brief.financial_currency}）`
        : ""
    }`,
  );
  lines.push(
    `- **生成模式**：${
      brief.generation_mode === "llm_synthesized"
        ? `AI 证据解读（${brief.llm_provider}/${brief.llm_model}）`
        : "确定性证据简报（本地规则合成）"
    }`,
  );
  lines.push("");

  if (brief.executive_summary) {
    const es = brief.executive_summary;
    lines.push("## 一、核心研究结论");
    lines.push("");
    lines.push(`- **一句话结论**：${es.one_line_conclusion}`);
    lines.push(`- **跟踪建议**：${es.worth_continuing_label_zh} — ${es.worth_continuing_reason_zh}`);
    lines.push(`- **估值与同业位置**：${es.peer_valuation_context}`);
    lines.push(`- **下一步观察事件**：${es.next_watch_event}`);
    lines.push(`- **核心证伪红线**：${es.falsification_summary.join("；")}`);
    if (es.opportunity_drivers.length > 0) {
      lines.push("- **潜在机会依据**：");
      es.opportunity_drivers.forEach((item) => lines.push(`  - ${item}`));
    } else {
      lines.push("- **潜在机会依据**：当前可核验多头证据不足，暂不强行罗列机会点。");
    }
    if (es.key_risks.length > 0) {
      lines.push("- **核心风险提示**：");
      es.key_risks.forEach((item) => lines.push(`  - ${item}`));
    }
    lines.push("");
  }

  lines.push("## 二、分维度结构化分析");
  lines.push("");
  brief.ten_dimensions.forEach((d) => {
    const meta = DIM_TYPE_META[d.type]?.label || d.type;
    const refs = d.evidence_refs.length ? ` [${d.evidence_refs.join(", ")}]` : "";
    lines.push(`### ${d.index}. ${d.title}（${meta}）${refs}`);
    lines.push(d.content);
    lines.push("");
  });

  if (brief.falsification_conditions.length > 0) {
    lines.push("## 三、证伪条件（何时推翻以上判断）");
    lines.push("");
    brief.falsification_conditions.forEach((c) => lines.push(`- ${c}`));
    lines.push("");
  }

  lines.push("## 四、可核验证据链");
  lines.push("");
  brief.evidences.forEach((ev) => {
    lines.push(`- **[${ev.id}] ${ev.category}**（来源：${ev.source} · 时间：${ev.as_of}）：${ev.fact}`);
  });
  lines.push("");

  if (brief.unavailable_metrics.length > 0) {
    lines.push("## 五、数据缺口披露");
    lines.push("");
    lines.push(`本次拉取缺失字段：${brief.unavailable_metrics.map(labelMetricKey).join("、")}。`);
    lines.push("");
  } else if (fundamentals?.fundamentals_applicable === false) {
    lines.push("## 五、财务估值适用性说明");
    lines.push("");
    lines.push(fundamentals.reason_zh || "该资产不适用公司财报估值指标。");
    lines.push("");
  }

  lines.push("---");
  lines.push("*免责声明：本报告由 QuantPilot AI 基于公开市场与财报数据自动汇总生成，仅供量化研究与复盘参考，不构成任何投资或买卖建议。*");
  return lines.join("\n");
}

export interface AiResearchBriefViewProps {
  onSelectHubTab?: (id: "quant" | "research" | "ml_5y") => void;
  /** 受控标的：由 /predictions 或 /stock/[symbol] 统一持有。 */
  symbol?: string;
  /** 切换标的回调；缺省时组件自行维护并同步到 URL。 */
  onSymbolChange?: (symbol: string) => void;
  /** 嵌入个股详情「研报」页签时隐藏重复的顶栏与标的选择条。 */
  embedded?: boolean;
}

function ResearchWorkbenchInner({
  onSelectHubTab,
  symbol,
  onSymbolChange,
  embedded = false,
}: AiResearchBriefViewProps = {}) {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate } = useViewer();
  const searchParams = useSearchParams();
  const rawQuerySym = searchParams.get("symbol")?.trim() || "";

  const isCloudStatic = process.env.NEXT_PUBLIC_RUNTIME_MODE === "cloud";
  const controlled = Boolean(symbol && symbol.trim());
  const [innerSymbol, setInnerSymbol] = useState<string>(() =>
    isCloudStatic ? "NVDA" : rawQuerySym ? normalizeSymbolInput(rawQuerySym) : getLastSymbol("NVDA"),
  );
  const activeSym = controlled ? normalizeSymbolInput(symbol as string) : innerSymbol;

  const [brief, setBrief] = useState<ResearchBrief | null>(null);
  const [fundamentals, setFundamentals] = useState<FundamentalSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);

  const [dimFilter, setDimFilter] = useState<DimFilter>("all");
  const [embeddedTab, setEmbeddedTab] = useState<EmbeddedResearchTab>("arguments");
  const [dimensionsExpanded, setDimensionsExpanded] = useState(!embedded);
  const [fundamentalsOpen, setFundamentalsOpen] = useState(true);
  const [activeEvidence, setActiveEvidence] = useState<string | null>(null);
  const [stressTest, setStressTest] = useState<ResearchStressTestResponse | null>(null);
  const [stressOpen, setStressOpen] = useState(false);
  const [stressLoading, setStressLoading] = useState(false);
  const [stressError, setStressError] = useState<string | null>(null);
  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // 独立路由（/research）或未受控时：URL / 最近标的兜底
  useEffect(() => {
    if (controlled) return;
    if (rawQuerySym) {
      const check = isValidNavigableSymbol(rawQuerySym);
      const resolved = check.normalized || normalizeSymbolInput(rawQuerySym);
      setInnerSymbol(resolved);
      if (check.valid && resolved) rememberSymbol(resolved);
    } else if (!innerSymbol) {
      setInnerSymbol(getLastSymbol("NVDA"));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rawQuerySym, controlled]);

  const loadAll = useCallback(
    async (sym: string, force = false) => {
      if (!sym) return;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const reqId = ++reqSeqRef.current;
      // 切标的时立即清空旧标的的简报与财务，避免旧请求覆盖新数据
      if (!force) {
        setBrief((prev) => (prev?.canonical_symbol === sym ? prev : null));
        setFundamentals((prev) => (prev?.canonical_symbol === sym ? prev : null));
        setLoading(true);
      } else {
        setRefreshing(true);
      }
      setError(null);
      setActiveEvidence(null);
      setStressTest(null);
      setStressOpen(false);
      setStressError(null);
      try {
        const [resBrief, resFund] = await Promise.all([
          fetchResearch(sym, force, { signal: controller.signal }),
          fetchFundamentals(sym, force, { signal: controller.signal }).catch(() => null),
        ]);
        if (controller.signal.aborted || reqId !== reqSeqRef.current) return;
        const guardedBrief = guardSymbolIdentity(sym, resBrief);
        const guardedFund = guardSymbolIdentity(sym, resFund);
        if (!guardedBrief) return;
        setBrief(guardedBrief);
        setFundamentals(guardedFund);
        if (force) {
          toast({ tone: "success", title: `${sym} 证据链研报已重新生成` });
        }
      } catch (e) {
        if (controller.signal.aborted || reqId !== reqSeqRef.current) return;
        const err = e as ApiError;
        setBrief(null);
        setFundamentals(null);
        setError({ message: err.message || "生成研报失败", code: err.code });
      } finally {
        if (!controller.signal.aborted && reqId === reqSeqRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [toast],
  );

  useEffect(() => {
    if (activeSym) loadAll(activeSym, false);
    return () => abortRef.current?.abort();
  }, [activeSym, loadAll]);

  // 结构化评分 / 概率模型 / 结构性价位 / 真实日线：按标的分键，旧标的响应不会覆盖新标的
  const scoreRes = useResource<ScoreResult>({
    queryKey: ["research", "score", activeSym.toUpperCase()],
    queryFn: ({ signal }) => fetchScore(activeSym, { signal }),
    freshness: "standard",
    enabled: Boolean(activeSym),
  });
  const predictionRes = useResource<SymbolPredictionResponse>({
    queryKey: queryKeys.prediction({ symbol: activeSym }),
    queryFn: ({ signal }) => fetchSymbolPrediction(activeSym, true, { signal }),
    freshness: "slow",
    enabled: Boolean(activeSym),
  });
  const srRes = useResource<SrAnchorResponse>({
    queryKey: ["research", "sr-anchors", activeSym.toUpperCase()],
    queryFn: () => fetchSrAnchors(activeSym),
    freshness: "standard",
    enabled: Boolean(activeSym),
  });
  const barsRes = useResource<Bar[]>({
    queryKey: queryKeys.bars({ symbol: activeSym, period: "3mo" }),
    queryFn: ({ signal }) => fetchBars(activeSym, "3mo", "1d", { signal }),
    freshness: "standard",
    enabled: Boolean(activeSym),
  });

  const applySymbol = useCallback(
    (raw: string) => {
      const check = isValidNavigableSymbol(raw);
      if (!check.valid) return;
      const next = check.normalized;
      rememberSymbol(next);
      if (onSymbolChange) {
        onSymbolChange(next);
        return;
      }
      setInnerSymbol(next);
      router.push(`/predictions?view=report&symbol=${encodeURIComponent(next)}`);
    },
    [onSymbolChange, router],
  );

  const handleStressTest = useCallback(async () => {
    if (!activeSym) return;
    if (!canAccessPrivate) {
      const nextTarget = embedded
        ? `/stock/${encodeURIComponent(activeSym)}?tab=research`
        : `/predictions?view=report&symbol=${activeSym}`;
      router.push(`/login?next=${encodeURIComponent(nextTarget)}`);
      return;
    }
    if (embedded) setEmbeddedTab("arguments");
    setStressLoading(true);
    setStressError(null);
    try {
      const res = await runResearchStressTest(activeSym, false);
      setStressTest(res);
      setStressOpen(true);
      toast({
        tone: res.verdict === "HIGH_VULNERABILITY" ? "warn" : "info",
        title: `${activeSym} 反方压力测试完成`,
        description: `评估结论：${res.verdict_label}（脆弱度 ${res.vulnerability_score}/100）`,
      });
    } catch (e) {
      const msg = (e as ApiError).message || "反方压力测试失败";
      setStressError(msg);
      toast({ tone: "danger", title: "压力测试失败", description: msg });
    } finally {
      setStressLoading(false);
    }
  }, [activeSym, canAccessPrivate, embedded, router, toast]);

  const handleCopyMarkdown = async () => {
    if (!brief) return;
    const md = buildResearchMarkdown(brief, fundamentals);
    try {
      await navigator.clipboard.writeText(md);
      toast({ tone: "success", title: "已复制完整 Markdown 研报（含证据链与免责声明）", durationMs: 2400 });
    } catch {
      toast({ tone: "danger", title: "复制失败，请使用「导出文档」按钮" });
    }
  };

  const handleDownloadMarkdown = () => {
    if (!brief) return;
    const md = buildResearchMarkdown(brief, fundamentals);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const dateTag = (brief.generated_at || "").slice(0, 10) || "latest";
    a.href = url;
    a.download = `QuantPilot_Research_${brief.canonical_symbol}_${dateTag}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    toast({ tone: "success", title: `已导出 ${brief.canonical_symbol} 研报 (.md)`, durationMs: 2200 });
  };

  const focusEvidence = (evId: string) => {
    if (activeEvidence === evId) {
      setActiveEvidence(null);
      return;
    }
    setActiveEvidence(evId);
    const node = document.getElementById(`evidence-card-${evId}`);
    node?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const filteredDimensions = useMemo<ResearchDimension[]>(() => {
    const dims = brief?.ten_dimensions || [];
    if (dimFilter === "all") return dims;
    return dims.filter((d) => d.type === dimFilter);
  }, [brief, dimFilter]);

  const isCryptoAsset =
    brief?.asset_class === "CRYPTO" ||
    fundamentals?.asset_class === "CRYPTO" ||
    fundamentals?.fundamentals_applicable === false ||
    activeSym.endsWith("-USDT") ||
    activeSym.endsWith("-USD");

  const fundRows = useMemo(() => {
    if (!fundamentals || fundamentals.fundamentals_applicable === false) return [];
    const tradingCcy = fundamentals.currency;
    const finCcy = fundamentals.financial_currency || fundamentals.currency;
    return [
      { label: "行业板块", value: fundamentals.sector || "数据暂缺" },
      { label: "细分行业", value: fundamentals.industry || "数据暂缺" },
      {
        label: `总市值 (${tradingCcy})`,
        value:
          fundamentals.market_cap && fundamentals.market_cap > 0
            ? fmtCompact(fundamentals.market_cap, tradingCcy)
            : "数据暂缺",
      },
      {
        label: `总营收 (${finCcy})`,
        value:
          fundamentals.total_revenue && fundamentals.total_revenue > 0
            ? fmtCompact(fundamentals.total_revenue, finCcy)
            : "数据暂缺",
      },
      {
        label: `自由现金流 (${finCcy})`,
        value: fundamentals.free_cash_flow != null ? fmtCompact(fundamentals.free_cash_flow, finCcy) : "数据暂缺",
      },
      { label: "FCF / 营收", value: fmtPctRatio(fundamentals.fcf_to_revenue) },
      {
        label: "市盈率 PE (TTM)",
        value: formatPe(fundamentals.pe_ttm, fundamentals.net_income, fundamentals.asset_class),
      },
      {
        label: "远期 PE",
        value: fundamentals.forward_pe && fundamentals.forward_pe > 0 ? fmtOptNum(fundamentals.forward_pe, 2, "x") : "数据暂缺",
      },
      { label: "市净率 PB", value: fundamentals.pb && fundamentals.pb > 0 ? fmtOptNum(fundamentals.pb, 2, "x") : "数据暂缺" },
      { label: "市销率 PS (TTM)", value: fundamentals.ps_ttm && fundamentals.ps_ttm > 0 ? fmtOptNum(fundamentals.ps_ttm, 2, "x") : "数据暂缺" },
      { label: "EV / EBITDA", value: fundamentals.ev_ebitda && fundamentals.ev_ebitda > 0 ? fmtOptNum(fundamentals.ev_ebitda, 2, "x") : "数据暂缺" },
      { label: "PEG", value: fundamentals.peg_ratio && fundamentals.peg_ratio > 0 ? fmtOptNum(fundamentals.peg_ratio, 2) : "数据暂缺" },
      { label: "毛利率", value: fmtPctRatio(fundamentals.gross_margin) },
      { label: "营业利润率", value: fmtPctRatio(fundamentals.operating_margin) },
      { label: "净资产收益率 ROE", value: fmtPctRatio(fundamentals.roe) },
      { label: "营收同比增速", value: fmtPctRatio(fundamentals.revenue_growth_yoy, true) },
      { label: "利润同比增速", value: fmtPctRatio(fundamentals.earnings_growth_yoy, true) },
      { label: "资产负债比 D/E", value: fmtOptNum(fundamentals.debt_to_equity, 1, "%") },
      { label: "流动比率", value: fmtOptNum(fundamentals.current_ratio, 2, "x") },
      { label: "股息率", value: fmtPctRatio(fundamentals.dividend_yield) },
      { label: "Beta 系数", value: fmtOptNum(fundamentals.beta, 2) },
      {
        label: "距下次财报",
        value: fundamentals.next_earnings_days != null ? `${fundamentals.next_earnings_days} 天` : "数据暂缺",
      },
    ];
  }, [fundamentals]);

  const showingMatchedBrief = brief && brief.canonical_symbol === activeSym ? brief : null;
  const argumentGroups = useMemo(
    () => deriveArgumentGroups(showingMatchedBrief, scoreRes.data ?? null),
    [showingMatchedBrief, scoreRes.data],
  );

  const dataStatusPill = (() => {
    const quality = showingMatchedBrief?.data_quality?.quote_quality || "";
    if (loading && !showingMatchedBrief) return <Pill tone="neutral">数据加载中</Pill>;
    if (error && !showingMatchedBrief) return <Pill tone="caution">数据不可用</Pill>;
    if (quality === "REALTIME") return <Pill tone="positive">实时行情 · 真实数据</Pill>;
    if (quality === "EOD") return <Pill tone="neutral">收盘行情 · 真实数据</Pill>;
    if (quality) return <Pill tone="caution">延迟行情 · 真实数据</Pill>;
    return <Pill tone="neutral">真实数据</Pill>;
  })();

  const headerActions = showingMatchedBrief ? (
    <>
      <Button
        size="sm"
        variant="ghost"
        onClick={handleCopyMarkdown}
        icon={<ClipboardCopy className="h-3.5 w-3.5" aria-hidden />}
        title="复制带数据来源与时间戳的完整研报"
      >
        复制全文
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={handleDownloadMarkdown}
        icon={<Download className="h-3.5 w-3.5" aria-hidden />}
        title="导出本地研报文档"
      >
        导出文档
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => window.print()}
        icon={<Printer className="h-3.5 w-3.5" aria-hidden />}
        title="打印或另存为 PDF 研报"
      >
        打印
      </Button>
      <Button
        size="sm"
        variant="secondary"
        onClick={handleStressTest}
        loading={stressLoading}
        title={!canAccessPrivate ? "登录后可运行反方质询压力测试" : "站在空头视角寻找结论漏洞"}
        icon={
          !canAccessPrivate ? (
            <Lock className="h-3.5 w-3.5 text-muted" aria-hidden />
          ) : (
            <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
          )
        }
      >
        反方质询
      </Button>
      {!embedded ? (
        <Button
          size="sm"
          variant="secondary"
          href={`/stock/${encodeURIComponent(activeSym || "NVDA")}`}
          icon={<ChartCandlestick className="h-3.5 w-3.5" aria-hidden />}
        >
          个股详情
        </Button>
      ) : null}
      <Button
        size="sm"
        variant="primary"
        onClick={() => loadAll(activeSym, true)}
        loading={refreshing}
        disabled={!activeSym}
        icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
      >
        重新生成
      </Button>
    </>
  ) : null;

  return (
    <div className="space-y-3">
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-line/80 bg-panelSolid/80 px-3.5 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="text-label font-semibold text-ink">{activeSym} 证据链深度研报</span>
            {dataStatusPill}
          </div>
          <div className="flex flex-wrap items-center gap-1.5">{headerActions}</div>
        </div>
      ) : (
        <>
          <ResearchPageHeader
            activeTab="research"
            symbol={activeSym}
            title="投研分析"
            badge={dataStatusPill}
            actions={headerActions}
            onSelectTab={onSelectHubTab}
          />

          <ResearchSymbolBar symbol={activeSym} onSelectSymbol={applySymbol} variant="report" />
        </>
      )}

      <div className={clsx("space-y-3 transition-opacity duration-fast", refreshing && "opacity-80")}>
        {loading && !showingMatchedBrief ? (
          <Card>
            <LoadingBlock
              label={`正在拉取 ${activeSym} 真实行情、财报口径与证据链结论…`}
              rows={6}
            />
          </Card>
        ) : error && !showingMatchedBrief ? (
          <Card>
            <ErrorBlock
              title={`无法生成 ${activeSym} 研报`}
              message={`${error.message}${error.code ? `（${error.code}）` : ""}`}
              onRetry={() => loadAll(activeSym, true)}
            />
          </Card>
        ) : showingMatchedBrief && embedded ? (
          <>
            {/* 嵌入模式三级子页签：显著压缩滚屏高度，移除与量化/财务重复的 5D 估值与财务摘要表 */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-1">
              <SegmentedTabs<EmbeddedResearchTab>
                ariaLabel="研报子视角"
                variant="underline"
                size="sm"
                value={embeddedTab}
                onChange={setEmbeddedTab}
                items={EMBEDDED_RESEARCH_TABS}
              />
              {!showingMatchedBrief.llm_configured ? (
                <span className="text-nano text-muted">
                  确定性证据简报（实盘口径）
                  {canAccessPrivate ? (
                    <>
                      {" · "}
                      <Link href="/settings" className="font-medium text-accent hover:underline">
                        配置大模型 →
                      </Link>
                    </>
                  ) : null}
                </span>
              ) : null}
            </div>

            {showingMatchedBrief.llm_status === "error_fallback" && showingMatchedBrief.llm_error ? (
              <Notice tone="warn" title="大模型调用异常，已安全回退至确定性证据简报">
                错误信息：{showingMatchedBrief.llm_error}。下方所有实盘数据与结构化分析均完整有效。
              </Notice>
            ) : null}

            {embeddedTab === "arguments" ? (
              <div className="space-y-3">
                <ResearchCoreConclusion
                  brief={showingMatchedBrief}
                  loading={loading}
                  errorMessage={error?.message || null}
                  onRetry={() => loadAll(activeSym, true)}
                />

                {stressError ? (
                  <Notice tone="danger" shake>
                    {stressError}
                  </Notice>
                ) : null}

                <Collapsible open={Boolean(stressTest) && stressOpen}>
                  {stressTest ? (
                    <Card className="border-caution/45 bg-cautionSoft/20">
                      <CardHeader
                        title={
                          <span className="flex items-center gap-1.5 text-body text-ink">
                            <ShieldAlert className="h-4 w-4 text-caution" aria-hidden />
                            反方质询与 6 个月风险预演
                          </span>
                        }
                        aside={
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Pill
                              tone={
                                stressTest.verdict === "HIGH_VULNERABILITY"
                                  ? "negative"
                                  : stressTest.verdict === "MODERATE_VULNERABILITY"
                                    ? "caution"
                                    : "positive"
                              }
                            >
                              {stressTest.verdict_label}
                            </Pill>
                            <span className="num text-micro font-semibold text-ink">
                              脆弱度 {stressTest.vulnerability_score}/100
                            </span>
                            <button
                              type="button"
                              onClick={() => setStressOpen(false)}
                              aria-label="收起反方压力测试"
                              className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
                            >
                              <X className="h-3.5 w-3.5" aria-hidden />
                            </button>
                          </div>
                        }
                      />
                      <div className="space-y-3 border-t border-caution/25 p-3">
                        <div className="grid gap-3 md:grid-cols-2">
                          <div className="rounded-control border border-line bg-panelSolid p-2.5">
                            <div className="mb-1.5 text-micro font-semibold text-positive">正方多头核心依据</div>
                            <ul className="space-y-1.5 text-micro text-inkSoft">
                              {stressTest.bull_case.map((b, i) => (
                                <li key={i}>
                                  <span className="font-semibold text-ink">{b.title}：</span>
                                  {b.point}
                                </li>
                              ))}
                            </ul>
                          </div>
                          <div className="rounded-control border border-negative/30 bg-panelSolid p-2.5">
                            <div className="mb-1.5 text-micro font-semibold text-negative">反方观点与证据缺口</div>
                            <ul className="space-y-1.5 text-micro text-inkSoft">
                              {stressTest.devils_advocate.map((d, i) => (
                                <li key={i}>
                                  <Badge
                                    tone={d.severity === "CRITICAL" || d.severity === "HIGH" ? "negative" : "caution"}
                                    className="mr-1.5"
                                  >
                                    {d.category}
                                  </Badge>
                                  {d.challenge}{" "}
                                  <span className="text-muted">
                                    {d.evidence_note ?? d.evidence_refs.filter((ref) => !d.challenge.includes(`[${ref}]`)).map((ref) => `[${ref}]`).join(" ")}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        </div>

                        <div>
                          <div className="mb-1.5 text-micro font-semibold text-ink">
                            6 个月风险预演（30% 回撤潜在路径）
                          </div>
                          <div className="grid gap-2 md:grid-cols-3">
                            {stressTest.pre_mortem_scenarios.map((pm, idx) => (
                              <div key={idx} className="rounded-control border border-line bg-panelSolid p-2.5 text-nano">
                                <div className="flex items-center justify-between gap-1">
                                  <span className="text-micro font-semibold text-ink">{pm.title}</span>
                                  <Badge tone="neutral">{pm.probability_tier}</Badge>
                                </div>
                                <p className="mt-1 leading-relaxed text-inkSoft">{pm.failure_path} {pm.evidence_note}</p>
                                <div className="mt-1.5 border-t border-line pt-1 text-caution">
                                  <strong>早期预警：</strong>
                                  {pm.early_warning_trigger}
                                </div>
                                <div className="mt-0.5 text-negative">
                                  <strong>证伪红线：</strong>
                                  {pm.falsification_threshold}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>

                        {stressTest.ai_adversarial_debate ? (
                          <div className="rounded-control border border-accent/35 bg-panelSolid p-2.5">
                            <div className="mb-1 flex items-center justify-between">
                              <span className="inline-flex items-center gap-1 text-micro font-semibold text-accent">
                                <Sparkles className="h-3.5 w-3.5" aria-hidden />
                                AI 投委会对抗辩论总结（{stressTest.ai_adversarial_debate.provider} /{" "}
                                {stressTest.ai_adversarial_debate.model}）
                              </span>
                              <Badge tone="accent">可选 AI 对抗合成</Badge>
                            </div>
                            <p className="whitespace-pre-line text-micro leading-relaxed text-inkSoft">
                              {stressTest.ai_adversarial_debate.content}
                            </p>
                          </div>
                        ) : null}
                      </div>
                    </Card>
                  ) : null}
                </Collapsible>

                {showingMatchedBrief.ai_interpretation ? (
                  <Card className="border-accent/40 bg-accentSoft/20">
                    <CardHeader
                      title={
                        <span className="flex flex-wrap items-center gap-1.5 text-body text-accentStrong">
                          <Sparkles className="h-4 w-4" aria-hidden />
                          <span>AI 深度解读（基于已核验证据 · 非投资建议）</span>
                          {showingMatchedBrief.ai_interpretation.risk_override_applied ? (
                            <Pill tone="negative">硬风控覆盖</Pill>
                          ) : null}
                        </span>
                      }
                      aside={
                        <span className="num text-nano text-accentStrong">
                          {showingMatchedBrief.ai_interpretation.provider} / {showingMatchedBrief.ai_interpretation.model}
                        </span>
                      }
                    />
                    <div className="border-t border-accent/20 px-3 py-2.5">
                      <p className="whitespace-pre-line text-body leading-relaxed text-ink">
                        {showingMatchedBrief.ai_interpretation.content}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-nano">
                        <span className="text-muted">引用证据：</span>
                        {showingMatchedBrief.ai_interpretation.evidence_refs.map((id) => (
                          <button
                            key={id}
                            type="button"
                            onClick={() => focusEvidence(id)}
                            aria-pressed={activeEvidence === id}
                            className={clsx(
                              "pressable num rounded border px-1.5 py-0.5 font-semibold transition-colors duration-fast",
                              activeEvidence === id
                                ? "border-accent bg-accent text-onAccent"
                                : "border-accent/40 bg-panelSolid text-accent hover:bg-accent hover:text-onAccent",
                            )}
                          >
                            [{id}]
                          </button>
                        ))}
                      </div>
                    </div>
                  </Card>
                ) : null}

                {/* 左右双栏：投资论证与可核验证据链 */}
                <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] xl:items-start">
                  <div className="min-w-0">
                    <ResearchArgumentChain
                      groups={argumentGroups}
                      loading={loading && !showingMatchedBrief}
                      onFocusEvidence={focusEvidence}
                      activeEvidence={activeEvidence}
                    />
                  </div>
                  <div className="min-w-0">
                    <ResearchEvidenceSources
                      evidences={showingMatchedBrief.evidences || []}
                      unavailableMetrics={showingMatchedBrief.unavailable_metrics || []}
                      activeEvidence={activeEvidence}
                      onSelectEvidence={setActiveEvidence}
                      loading={loading}
                    />
                  </div>
                </div>

                {/* 分维度全文 + 核心证伪红线（默认折叠以控制首屏高度，点击一键展开全部） */}
                <Card>
                  <CardHeader
                    title={
                      <span className="flex items-center gap-1.5 text-body">
                        <BookOpenText className="h-4 w-4 text-accent" aria-hidden />
                        分维度结构化论据全文（{showingMatchedBrief.ten_dimensions.length} 条）
                      </span>
                    }
                    aside={
                      <div className="flex flex-wrap items-center gap-1.5">
                        {dimensionsExpanded ? (
                          <SegmentedTabs
                            ariaLabel="信息类型筛选"
                            size="xs"
                            value={dimFilter}
                            onChange={setDimFilter}
                            items={[
                              { id: "all" as DimFilter, label: `全部 (${showingMatchedBrief.ten_dimensions.length})` },
                              { id: "fact" as DimFilter, label: `事实 (${showingMatchedBrief.facts.length})` },
                              { id: "inference" as DimFilter, label: `推断 (${showingMatchedBrief.inferences.length})` },
                              { id: "falsification" as DimFilter, label: "证伪" },
                            ]}
                          />
                        ) : null}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setDimensionsExpanded((v) => !v)}
                        >
                          <ChevronToggle open={dimensionsExpanded} />
                          {dimensionsExpanded ? "收起全文" : "展开全部论据"}
                        </Button>
                      </div>
                    }
                  />

                  <Collapsible open={dimensionsExpanded}>
                    <MotionPanel panelKey={`${showingMatchedBrief.canonical_symbol}-${dimFilter}`}>
                      <ol className="divide-y divide-line border-t border-line">
                        {filteredDimensions.map((dim) => {
                          const meta = DIM_TYPE_META[dim.type] || DIM_TYPE_META.fact;
                          return (
                            <li key={dim.index} className="px-3 py-2.5">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span className="num flex h-5 w-5 items-center justify-center rounded-full bg-panelAlt text-nano font-semibold text-muted">
                                    {dim.index}
                                  </span>
                                  <span className="text-label font-semibold text-ink">{dim.title}</span>
                                  <Badge tone={meta.tone}>{meta.label}</Badge>
                                </div>
                                <div className="flex flex-wrap gap-1">
                                  {dim.evidence_refs.map((id) => (
                                    <button
                                      key={id}
                                      type="button"
                                      onClick={() => focusEvidence(id)}
                                      aria-pressed={activeEvidence === id}
                                      className={clsx(
                                        "pressable num rounded border px-1.5 py-0.5 text-nano font-semibold transition-colors duration-fast",
                                        activeEvidence === id
                                          ? "border-accent bg-accent text-onAccent"
                                          : "border-lineStrong bg-panelAlt text-accent hover:border-accent",
                                      )}
                                    >
                                      [{id}]
                                    </button>
                                  ))}
                                </div>
                              </div>
                              <p className="mt-1.5 pl-7 text-body leading-relaxed text-inkSoft">{dim.content}</p>
                            </li>
                          );
                        })}
                      </ol>
                    </MotionPanel>
                  </Collapsible>

                  {showingMatchedBrief.falsification_conditions.length > 0 ? (
                    <div className="border-t border-line bg-cautionSoft/30 px-3 py-2.5">
                      <div className="flex items-center gap-1.5 text-label font-semibold text-caution">
                        <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                        核心证伪红线（何时推翻以上判断）
                      </div>
                      <ul className="mt-1.5 list-disc space-y-1 pl-5 text-micro text-inkSoft">
                        {showingMatchedBrief.falsification_conditions.map((c, idx) => (
                          <li key={idx}>{c}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </Card>
              </div>
            ) : null}

            {embeddedTab === "intel" ? (
              <div className="print:hidden">
                <CompanyIntelligencePanel symbol={showingMatchedBrief.canonical_symbol} />
              </div>
            ) : null}

            {embeddedTab === "events" ? (
              <div className="space-y-3.5 print:hidden">
                <NewsFeedPanel
                  symbol={showingMatchedBrief.canonical_symbol}
                  title={`${showingMatchedBrief.canonical_symbol} 近期动态与事件影响分析`}
                  limit={8}
                />
                <ResearchScenarioCard
                  prediction={predictionRes.data ?? null}
                  predictionLoading={predictionRes.loading}
                  predictionError={predictionRes.errorMessage}
                  bars={barsRes.data ?? []}
                  srAnchors={srRes.data ?? null}
                  symbol={activeSym}
                />
              </div>
            ) : null}
          </>
        ) : showingMatchedBrief ? (
          <>
            {/* 首屏：结论优先，左证据链与风险 / 右五维量化与基本面 */}
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-[minmax(0,1.82fr)_minmax(0,1fr)] xl:items-start">
              <div className="min-w-0 space-y-3.5">
                <ResearchCoreConclusion
                  brief={showingMatchedBrief}
                  loading={loading}
                  errorMessage={error?.message || null}
                  onRetry={() => loadAll(activeSym, true)}
                />
                <ResearchArgumentChain
                  groups={argumentGroups}
                  loading={loading && !showingMatchedBrief}
                  onFocusEvidence={focusEvidence}
                  activeEvidence={activeEvidence}
                />
              </div>
              <div className="min-w-0">
                <ResearchFiveDimensionCard
                  score={scoreRes.data ?? null}
                  fundamentals={fundamentals}
                  brief={showingMatchedBrief}
                  loading={scoreRes.loading}
                />
              </div>
            </div>

            {/* 首屏第二行：证据来源与适用情景 */}
            <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] xl:items-stretch">
              <div className="min-w-0">
                <ResearchEvidenceSources
                  evidences={showingMatchedBrief.evidences || []}
                  unavailableMetrics={showingMatchedBrief.unavailable_metrics || []}
                  activeEvidence={activeEvidence}
                  onSelectEvidence={setActiveEvidence}
                  loading={loading}
                />
              </div>
              <div className="min-w-0">
                <ResearchScenarioCard
                  prediction={predictionRes.data ?? null}
                  predictionLoading={predictionRes.loading}
                  predictionError={predictionRes.errorMessage}
                  bars={barsRes.data ?? []}
                  srAnchors={srRes.data ?? null}
                  symbol={activeSym}
                />
              </div>
            </div>

            {/* 以下为研报明细：保留全部既有能力（反方质询、AI 解读、分维度全文、财务快照、公司情报、新闻） */}
            <div className="flex flex-wrap items-center justify-between gap-2 px-0.5 pt-1">
              <h2 className="text-lead font-semibold tracking-tight text-ink">研报明细与深度证据</h2>
              <span className="text-nano text-muted">
                首屏结论的完整推导、原始指标与外部事件，全部保留在下方的可展开区域
              </span>
            </div>

            {!showingMatchedBrief.llm_configured ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-line bg-panelAlt/70 px-3 py-2 text-micro text-muted">
                <span>
                  当前运行免费的「确定性证据链简报」，所有财务、趋势与证伪条件均基于实盘数据计算。
                </span>
                {canAccessPrivate ? (
                  <Link href="/settings" className="font-medium text-accent hover:underline">
                    前往系统配置接入可选大模型 →
                  </Link>
                ) : null}
              </div>
            ) : null}

            {showingMatchedBrief.llm_status === "error_fallback" && showingMatchedBrief.llm_error ? (
              <Notice tone="warn" title="大模型调用异常，已安全回退至确定性证据简报">
                错误信息：{showingMatchedBrief.llm_error}。下方所有实盘数据与结构化分析均完整有效。
              </Notice>
            ) : null}

            {stressError ? (
              <Notice tone="danger" shake>
                {stressError}
              </Notice>
            ) : null}

            <Collapsible open={Boolean(stressTest) && stressOpen}>
              {stressTest ? (
                <Card className="border-caution/45 bg-cautionSoft/20">
                  <CardHeader
                    title={
                      <span className="flex items-center gap-1.5 text-body text-ink">
                        <ShieldAlert className="h-4 w-4 text-caution" aria-hidden />
                        反方质询与 6 个月风险预演
                      </span>
                    }
                    description="站在空头视角寻找核心逻辑漏洞，并推演最可能导致 30% 回撤的 3 条路径。"
                    aside={
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Pill
                          tone={
                            stressTest.verdict === "HIGH_VULNERABILITY"
                              ? "negative"
                              : stressTest.verdict === "MODERATE_VULNERABILITY"
                                ? "caution"
                                : "positive"
                          }
                        >
                          {stressTest.verdict_label}
                        </Pill>
                        <span className="num text-micro font-semibold text-ink">
                          脆弱度 {stressTest.vulnerability_score}/100
                        </span>
                        <button
                          type="button"
                          onClick={() => setStressOpen(false)}
                          aria-label="收起反方压力测试"
                          className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
                        >
                          <X className="h-3.5 w-3.5" aria-hidden />
                        </button>
                      </div>
                    }
                  />
                  <div className="space-y-3 border-t border-caution/25 p-3">
                    <div className="grid gap-3 md:grid-cols-2">
                      <div className="rounded-control border border-line bg-panelSolid p-2.5">
                        <div className="mb-1.5 text-micro font-semibold text-positive">正方多头核心依据</div>
                        <ul className="space-y-1.5 text-micro text-inkSoft">
                          {stressTest.bull_case.map((b, i) => (
                            <li key={i}>
                              <span className="font-semibold text-ink">{b.title}：</span>
                              {b.point}
                            </li>
                          ))}
                        </ul>
                      </div>
                      <div className="rounded-control border border-negative/30 bg-panelSolid p-2.5">
                        <div className="mb-1.5 text-micro font-semibold text-negative">反方观点与证据缺口</div>
                        <ul className="space-y-1.5 text-micro text-inkSoft">
                          {stressTest.devils_advocate.map((d, i) => (
                            <li key={i}>
                              <Badge
                                tone={d.severity === "CRITICAL" || d.severity === "HIGH" ? "negative" : "caution"}
                                className="mr-1.5"
                              >
                                {d.category}
                              </Badge>
                              {d.challenge}{" "}
                                  <span className="text-muted">
                                    {d.evidence_note ?? d.evidence_refs.filter((ref) => !d.challenge.includes(`[${ref}]`)).map((ref) => `[${ref}]`).join(" ")}
                                  </span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </div>

                    <div>
                      <div className="mb-1.5 text-micro font-semibold text-ink">
                        6 个月风险预演：假设未来半年亏损 30%，最可能来自哪些路径？
                      </div>
                      <div className="grid gap-2 md:grid-cols-3">
                        {stressTest.pre_mortem_scenarios.map((pm, idx) => (
                          <div key={idx} className="rounded-control border border-line bg-panelSolid p-2.5 text-nano">
                            <div className="flex items-center justify-between gap-1">
                              <span className="text-micro font-semibold text-ink">{pm.title}</span>
                              <Badge tone="neutral">{pm.probability_tier}</Badge>
                            </div>
                            <p className="mt-1 leading-relaxed text-inkSoft">{pm.failure_path} {pm.evidence_note}</p>
                            <div className="mt-1.5 border-t border-line pt-1 text-caution">
                              <strong>早期预警：</strong>
                              {pm.early_warning_trigger}
                            </div>
                            <div className="mt-0.5 text-negative">
                              <strong>证伪红线：</strong>
                              {pm.falsification_threshold}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>

                    {stressTest.ai_adversarial_debate ? (
                      <div className="rounded-control border border-accent/35 bg-panelSolid p-2.5">
                        <div className="mb-1 flex items-center justify-between">
                          <span className="inline-flex items-center gap-1 text-micro font-semibold text-accent">
                            <Sparkles className="h-3.5 w-3.5" aria-hidden />
                            AI 投委会对抗辩论总结（{stressTest.ai_adversarial_debate.provider} /{" "}
                            {stressTest.ai_adversarial_debate.model}）
                          </span>
                          <Badge tone="accent">可选 AI 对抗合成</Badge>
                        </div>
                        <p className="whitespace-pre-line text-micro leading-relaxed text-inkSoft">
                          {stressTest.ai_adversarial_debate.content}
                        </p>
                      </div>
                    ) : null}
                  </div>
                </Card>
              ) : null}
            </Collapsible>

            {showingMatchedBrief.ai_interpretation ? (
              <Card className="border-accent/40 bg-accentSoft/25">
                <CardHeader
                  title={
                    <span className="flex flex-wrap items-center gap-1.5 text-body text-accentStrong">
                      <Sparkles className="h-4 w-4" aria-hidden />
                      <span>AI 深度解读（基于已核验证据生成 · 非投资建议）</span>
                      {showingMatchedBrief.ai_interpretation.risk_override_applied ? (
                        <Pill tone="negative">硬风控后置覆盖已介入</Pill>
                      ) : null}
                    </span>
                  }
                  aside={
                    <span className="num text-nano text-accentStrong">
                      {showingMatchedBrief.ai_interpretation.provider} / {showingMatchedBrief.ai_interpretation.model}
                    </span>
                  }
                />
                <div className="border-t border-accent/20 px-3 py-3">
                  <p className="whitespace-pre-line text-body leading-relaxed text-ink">
                    {showingMatchedBrief.ai_interpretation.content}
                  </p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-nano">
                    <span className="text-muted">引用证据：</span>
                    {showingMatchedBrief.ai_interpretation.evidence_refs.map((id) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => focusEvidence(id)}
                        aria-pressed={activeEvidence === id}
                        className={clsx(
                          "pressable num rounded border px-1.5 py-0.5 font-semibold transition-colors duration-fast",
                          activeEvidence === id
                            ? "border-accent bg-accent text-onAccent"
                            : "border-accent/40 bg-panelSolid text-accent hover:bg-accent hover:text-onAccent",
                        )}
                      >
                        [{id}]
                      </button>
                    ))}
                  </div>
                </div>
              </Card>
            ) : null}

            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <BookOpenText className="h-4 w-4 text-accent" aria-hidden />
                    分维度结构化分析（{showingMatchedBrief.ten_dimensions.length} 条论据全文）
                  </span>
                }
                description="首屏「投资论证」只放每组前 3 条；这里是后端返回的全部论据原文。点击 [E#] 可定位到「证据与来源」表中的对应行。"
                aside={
                  <SegmentedTabs
                    ariaLabel="信息类型筛选"
                    size="xs"
                    value={dimFilter}
                    onChange={setDimFilter}
                    items={[
                      { id: "all" as DimFilter, label: `全部 (${showingMatchedBrief.ten_dimensions.length})` },
                      { id: "fact" as DimFilter, label: `实盘事实 (${showingMatchedBrief.facts.length})` },
                      { id: "inference" as DimFilter, label: `量化推断 (${showingMatchedBrief.inferences.length})` },
                      { id: "falsification" as DimFilter, label: "证伪条件" },
                    ]}
                  />
                }
              />

              <MotionPanel panelKey={`${showingMatchedBrief.canonical_symbol}-${dimFilter}`}>
                <ol className="divide-y divide-line border-t border-line">
                  {filteredDimensions.map((dim) => {
                    const meta = DIM_TYPE_META[dim.type] || DIM_TYPE_META.fact;
                    return (
                      <li key={dim.index} className="px-3 py-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="num flex h-5 w-5 items-center justify-center rounded-full bg-panelAlt text-nano font-semibold text-muted">
                              {dim.index}
                            </span>
                            <span className="text-label font-semibold text-ink">{dim.title}</span>
                            <Badge tone={meta.tone}>{meta.label}</Badge>
                          </div>
                          <div className="flex flex-wrap gap-1">
                            {dim.evidence_refs.map((id) => (
                              <button
                                key={id}
                                type="button"
                                onClick={() => focusEvidence(id)}
                                aria-pressed={activeEvidence === id}
                                className={clsx(
                                  "pressable num rounded border px-1.5 py-0.5 text-nano font-semibold transition-colors duration-fast",
                                  activeEvidence === id
                                    ? "border-accent bg-accent text-onAccent"
                                    : "border-lineStrong bg-panelAlt text-accent hover:border-accent",
                                )}
                              >
                                [{id}]
                              </button>
                            ))}
                          </div>
                        </div>
                        <p className="mt-1.5 pl-7 text-body leading-relaxed text-inkSoft">{dim.content}</p>
                      </li>
                    );
                  })}
                </ol>
              </MotionPanel>

              {showingMatchedBrief.falsification_conditions.length > 0 ? (
                <div className="border-t border-line bg-cautionSoft/35 px-3 py-2.5">
                  <div className="flex items-center gap-1.5 text-label font-semibold text-caution">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                    核心证伪条件（何时推翻以上判断）
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-5 text-micro text-inkSoft">
                    {showingMatchedBrief.falsification_conditions.map((c, idx) => (
                      <li key={idx}>{c}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </Card>

            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <FileSpreadsheet className="h-4 w-4 text-accent" aria-hidden />
                    {isCryptoAsset ? "公司财务估值适用性说明" : "真实财务与估值指标快照"}
                  </span>
                }
                description={
                  isCryptoAsset
                    ? "加密现货资产无上市公司利润表与资产负债表，不适用 PE / PB / ROE / 股息率指标。"
                    : fundamentals?.financial_currency && fundamentals.financial_currency !== fundamentals.currency
                      ? `市值按交易币种 ${fundamentals.currency} 计价，总营收与自由现金流按财报披露币种 ${fundamentals.financial_currency} 计价；未披露项显示「数据暂缺」，绝不用 0 替代。`
                      : "全部取自多源财报接口；未披露或不可用字段严格显示「数据暂缺」，绝不用 0 替代。"
                }
                aside={
                  !isCryptoAsset && fundRows.length > 0 ? (
                    <Button size="sm" variant="ghost" onClick={() => setFundamentalsOpen((v) => !v)} className="print:hidden">
                      <ChevronToggle open={fundamentalsOpen} />
                      {fundamentalsOpen ? "收起明细" : `展开 ${fundRows.length} 项`}
                    </Button>
                  ) : null
                }
              />
              {isCryptoAsset ? (
                <div className="border-t border-line px-4 py-3 text-micro leading-relaxed text-inkSoft">
                  <Badge tone="neutral" className="mr-2">
                    N/A · 非公司股权资产
                  </Badge>
                  {fundamentals?.reason_zh ||
                    "加密现货资产不适用公司财报估值体系（PE / PB / ROE / 营收均标为 N/A），系统已自动将该标的的评估权重切换至趋势动量、波动率回撤与成交流动性维度。"}
                </div>
              ) : fundRows.length === 0 ? (
                <EmptyBlock title="暂无财报明细快照" description="上游财报源暂不可达。" />
              ) : (
                <Collapsible open={fundamentalsOpen}>
                  <dl className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3 lg:grid-cols-4">
                    {fundRows.map((row) => (
                      <div key={row.label} className="bg-panel px-3 py-2">
                        <dt className="text-nano text-muted">{row.label}</dt>
                        <dd
                          className={clsx(
                            "num mt-0.5 text-label font-semibold",
                            row.value === "数据暂缺" ? "font-normal text-mutedSoft" : "text-ink",
                          )}
                        >
                          {row.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </Collapsible>
              )}
            </Card>

            <div className="print:hidden">
              <CompanyIntelligencePanel symbol={showingMatchedBrief.canonical_symbol} />
            </div>

            <div className="print:hidden">
              <NewsFeedPanel
                symbol={showingMatchedBrief.canonical_symbol}
                title={`${showingMatchedBrief.canonical_symbol} 近期动态与事件影响分析`}
                limit={8}
              />
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
}

export function AiResearchBriefView(props: AiResearchBriefViewProps) {
  return (
    <Suspense
      fallback={
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">投研分析</h1>
          </div>
          <LoadingBlock label="正在初始化投研分析工作台…" rows={5} />
        </div>
      }
    >
      <ResearchWorkbenchInner {...props} />
    </Suspense>
  );
}

export default AiResearchBriefView;
