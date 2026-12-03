"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  AlertTriangle,
  BookOpenText,
  ChartCandlestick,
  CheckCircle2,
  ClipboardCopy,
  Compass,
  Download,
  FileSpreadsheet,
  Lock,
  Printer,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  fetchFundamentals,
  fetchResearch,
  fetchWatchlist,
  runResearchStressTest,
  type FundamentalSnapshot,
  type ResearchBrief,
  type ResearchDimension,
  type ResearchStressTestResponse,
  type WatchlistItem,
} from "@/lib/api";
import {
  getLastSymbol,
  inferMarketLabel,
  isValidNavigableSymbol,
  labelMetricKey,
  normalizeSymbolInput,
} from "@/lib/format";
import { guardSymbolIdentity } from "@/lib/queryClient";
import { useViewer } from "@/lib/viewer";
import { rememberSymbolGlobal as rememberSymbol } from "@/lib/format";
import { ResearchHubSwitch } from "@/components/ResearchHubSwitch";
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
  PageHead,
  Pill,
  SegmentedTabs,
  fmtCompact,
  fmtNumber,
  formatDateTime,
} from "@/components/ui";

type DimFilter = "all" | "fact" | "inference" | "falsification";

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
    lines.push("## 一、三分钟核心研究结论");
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

  lines.push("## 二、10 维度结构化分析");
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
  onSymbolChange?: (symbol: string) => void;
}

function ResearchWorkbenchInner({
  onSelectHubTab,
  onSymbolChange,
}: AiResearchBriefViewProps = {}) {
  const router = useRouter();
  const { toast } = useToast();
  const { canAccessPrivate, ready: viewerReady } = useViewer();
  const searchParams = useSearchParams();
  const rawQuerySym = searchParams.get("symbol")?.trim() || "";

  const [activeSym, setActiveSym] = useState<string>(() =>
    rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "",
  );
  const [inputSym, setInputSym] = useState<string>(() =>
    rawQuerySym ? normalizeSymbolInput(rawQuerySym) : "",
  );
  const [inputError, setInputError] = useState<string | null>(null);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [brief, setBrief] = useState<ResearchBrief | null>(null);
  const [fundamentals, setFundamentals] = useState<FundamentalSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);

  const [dimFilter, setDimFilter] = useState<DimFilter>("all");
  const [fundamentalsOpen, setFundamentalsOpen] = useState(true);
  const [activeEvidence, setActiveEvidence] = useState<string | null>(null);
  const [flashNonce, setFlashNonce] = useState(0);
  const [stressTest, setStressTest] = useState<ResearchStressTestResponse | null>(null);
  const [stressOpen, setStressOpen] = useState(false);
  const [stressLoading, setStressLoading] = useState(false);
  const [stressError, setStressError] = useState<string | null>(null);
  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // Sync URL query param or fallback to last inspected symbol on client mount before fetching
  useEffect(() => {
    if (rawQuerySym) {
      const check = isValidNavigableSymbol(rawQuerySym);
      const resolved = check.normalized || normalizeSymbolInput(rawQuerySym);
      setActiveSym(resolved);
      setInputSym(resolved);
      setInputError(null);
      if (check.valid && resolved) rememberSymbol(resolved);
    } else {
      const fallback = getLastSymbol("NVDA");
      setActiveSym(fallback);
      setInputSym(fallback);
      if (fallback) rememberSymbol(fallback);
    }
  }, [rawQuerySym]);

  useEffect(() => {
    if (!viewerReady || !canAccessPrivate) {
      setWatchlist([]);
      return;
    }
    fetchWatchlist()
      .then((res) => setWatchlist(res.items || []))
      .catch(() => {});
  }, [viewerReady, canAccessPrivate]);

  const loadAll = useCallback(
    async (sym: string, force = false) => {
      if (!sym) return;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const reqId = ++reqSeqRef.current;
      // P0-05: Immediately clear stale symbol brief/fundamentals when switching symbols!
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

  const handleStressTest = useCallback(async () => {
    if (!activeSym) return;
    if (!canAccessPrivate) {
      router.push(`/login?next=${encodeURIComponent(`/predictions?view=report&symbol=${activeSym}`)}`);
      return;
    }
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
  }, [activeSym, canAccessPrivate, router, toast]);

  const submitSymbol = (e: React.FormEvent) => {
    e.preventDefault();
    const check = isValidNavigableSymbol(inputSym);
    if (!check.valid) {
      setInputError(check.reason || "请输入有效的股票或加密资产代码");
      return;
    }
    setInputError(null);
    setInputSym(check.normalized);
    rememberSymbol(check.normalized);
    onSymbolChange?.(check.normalized);
    router.push(`/predictions?view=report&symbol=${encodeURIComponent(check.normalized)}`);
  };

  const handleCopyMarkdown = async () => {
    if (!brief) return;
    const md = buildResearchMarkdown(brief, fundamentals);
    try {
      await navigator.clipboard.writeText(md);
      toast({ tone: "success", title: "已复制完整 Markdown 研报（含证据链与免责声明）", durationMs: 2400 });
    } catch {
      toast({ tone: "danger", title: "复制失败，请使用「下载 .md」按钮" });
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

  const handlePrintPdf = () => {
    window.print();
  };

  const focusEvidence = (evId: string) => {
    if (activeEvidence === evId) {
      setActiveEvidence(null);
      return;
    }
    setActiveEvidence(evId);
    setFlashNonce((n) => n + 1);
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
        value: fundamentals.market_cap && fundamentals.market_cap > 0 ? fmtCompact(fundamentals.market_cap, tradingCcy) : "数据暂缺",
      },
      {
        label: `总营收 (${finCcy})`,
        value: fundamentals.total_revenue && fundamentals.total_revenue > 0 ? fmtCompact(fundamentals.total_revenue, finCcy) : "数据暂缺",
      },
      {
        label: `自由现金流 (${finCcy})`,
        value: fundamentals.free_cash_flow != null ? fmtCompact(fundamentals.free_cash_flow, finCcy) : "数据暂缺",
      },
      { label: "FCF / 营收", value: fmtPctRatio(fundamentals.fcf_to_revenue) },
      {
        label: "市盈率 PE (TTM)",
        value:
          fundamentals.pe_ttm != null && fundamentals.pe_ttm > 0
            ? fmtOptNum(fundamentals.pe_ttm, 2, "x")
            : fundamentals.pe_ttm != null && fundamentals.pe_ttm < 0
              ? `亏损 (${fundamentals.pe_ttm.toFixed(1)}x)`
              : "数据暂缺",
      },
      { label: "远期 PE", value: fundamentals.forward_pe && fundamentals.forward_pe > 0 ? fmtOptNum(fundamentals.forward_pe, 2, "x") : "数据暂缺" },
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
        value:
          fundamentals.next_earnings_days != null
            ? `${fundamentals.next_earnings_days} 天`
            : "数据暂缺",
      },
    ];
  }, [fundamentals]);

  const showingMatchedBrief = brief && brief.canonical_symbol === activeSym ? brief : null;
  const execSummary = showingMatchedBrief?.executive_summary;

  return (
    <div className="space-y-3">
      <PageHead
        stage="深度分析 · 投研分析"
        title="AI 证据链研报"
        subtitle="三分钟看懂核心研究结论、看多依据、风险清单与证伪条件，每条判断均可定位到原始数据来源。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            {showingMatchedBrief ? (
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
                  onClick={handlePrintPdf}
                  icon={<Printer className="h-3.5 w-3.5" aria-hidden />}
                  title="打印或另存为 PDF 研报"
                >
                  打印 / PDF
                </Button>
              </>
            ) : null}
            <Button
              size="sm"
              variant="secondary"
              onClick={handleStressTest}
              loading={stressLoading}
              disabled={!showingMatchedBrief}
              title={!canAccessPrivate ? "登录后可运行反方质询压力测试" : undefined}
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
            <Button
              size="sm"
              variant="secondary"
              href={`/stock/${encodeURIComponent(activeSym || "NVDA")}`}
              icon={<ChartCandlestick className="h-3.5 w-3.5" aria-hidden />}
            >
              查看个股详情
            </Button>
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
          </div>
        }
      />

      <ResearchHubSwitch
        active="research"
        symbol={activeSym}
        onSelectLocalTab={onSelectHubTab}
      />

      {/* Symbol Switcher + Watchlist Pills */}
      <Card className="print:hidden">
        <div className="flex flex-col gap-2 p-3 md:flex-row md:items-center">
          <form onSubmit={submitSymbol} className="flex flex-1 items-center gap-2">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                aria-label="输入代码或名称生成研报"
                value={inputSym}
                onChange={(e) => {
                  setInputSym(e.target.value);
                  if (inputError) setInputError(null);
                }}
                placeholder="输入代码或中文名（如 NVDA / 腾讯 / 600519 / BTC-USDT）"
                autoComplete="off"
                spellCheck={false}
                className="h-9 w-full rounded-control border border-lineStrong bg-panelSolid pl-9 pr-8 text-body text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
              />
              {inputSym ? (
                <button
                  type="button"
                  onClick={() => {
                    setInputSym("");
                    setInputError(null);
                  }}
                  aria-label="清空输入"
                  className="pressable absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-0.5 text-muted hover:bg-accentSoft/60 hover:text-ink"
                >
                  <X className="h-3.5 w-3.5" aria-hidden />
                </button>
              ) : null}
            </div>
            <Button type="submit" size="sm" variant="primary">
              生成研报
            </Button>
          </form>

          {watchlist.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-nano text-muted">自选切换：</span>
              {watchlist.slice(0, 8).map((w) => (
                <Link
                  key={w.canonical_symbol}
                  href={`/predictions?view=report&symbol=${encodeURIComponent(w.canonical_symbol)}`}
                  onClick={() => onSymbolChange?.(w.canonical_symbol)}
                  className={clsx(
                    "pressable num rounded-pill px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast",
                    w.canonical_symbol === activeSym
                      ? "bg-accent text-white shadow-sm"
                      : "bg-panelAlt text-inkSoft hover:bg-accentSoft hover:text-accent",
                  )}
                >
                  {w.canonical_symbol}
                </Link>
              ))}
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-nano text-muted">代表标的：</span>
              {["NVDA", "0700.HK", "600519.SH", "BTC-USDT"].map((sym) => (
                <Link
                  key={sym}
                  href={`/predictions?view=report&symbol=${encodeURIComponent(sym)}`}
                  onClick={() => onSymbolChange?.(sym)}
                  className={clsx(
                    "pressable num rounded-pill px-2.5 py-0.5 text-micro font-medium transition-colors duration-fast",
                    sym === activeSym
                      ? "bg-accent text-white shadow-sm"
                      : "bg-panelAlt text-inkSoft hover:bg-accentSoft hover:text-accent",
                  )}
                >
                  {sym}
                </Link>
              ))}
            </div>
          )}
        </div>
        {inputError ? (
          <div className="border-t border-line px-3 py-2 text-micro text-negative" role="alert">
            {inputError}
          </div>
        ) : null}
      </Card>

      {loading && !showingMatchedBrief ? (
        <Card>
          <LoadingBlock label={`正在单次拉取 ${activeSym} 实盘行情、财务口径与三分钟证据链结论…`} rows={6} />
        </Card>
      ) : error ? (
        <Card>
          <ErrorBlock
            title={`无法生成 ${activeSym} 研报`}
            message={`${error.message}${error.code ? `（${error.code}）` : ""}`}
            onRetry={() => loadAll(activeSym, true)}
          />
        </Card>
      ) : showingMatchedBrief ? (
        <div
          className={clsx(
            "transition-opacity duration-fast lg:grid lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start lg:gap-4",
            refreshing && "opacity-70",
          )}
        >
          {/* Left: Report Content */}
          <div className="min-w-0 space-y-3">
            {/* Identity & Generation Mode Banner */}
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="num text-h3 font-semibold text-ink">
                    {showingMatchedBrief.canonical_symbol}
                  </span>
                  <span className="text-body text-inkSoft">{showingMatchedBrief.name}</span>
                  <Badge tone="neutral">交易币种 {showingMatchedBrief.currency}</Badge>
                  {showingMatchedBrief.financial_currency &&
                  showingMatchedBrief.financial_currency !== showingMatchedBrief.currency &&
                  !isCryptoAsset ? (
                    <Badge tone="accent">财报币种 {showingMatchedBrief.financial_currency}</Badge>
                  ) : null}
                  <Badge tone="neutral">
                    {inferMarketLabel(showingMatchedBrief.market || showingMatchedBrief.canonical_symbol)}
                  </Badge>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {showingMatchedBrief.generation_mode === "llm_synthesized" ? (
                    <Pill tone="positive">
                      AI 证据解读 · {showingMatchedBrief.llm_provider}/{showingMatchedBrief.llm_model}
                    </Pill>
                  ) : (
                    <Pill tone="neutral">确定性证据简报（免费本地模式）</Pill>
                  )}
                  <span className="num text-nano text-muted">
                    生成于 {formatDateTime(showingMatchedBrief.generated_at)}
                  </span>
                </div>
              </div>

              {!showingMatchedBrief.llm_configured ? (
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt px-3 py-2 text-micro text-muted print:hidden">
                  <span>
                    当前运行免费的「10 维度确定性证据链简报」，所有财务、趋势与证伪条件均基于实盘数据计算。
                  </span>
                  {canAccessPrivate ? (
                    <Link href="/settings" className="font-medium text-accent hover:underline">
                      前往系统配置接入可选大模型 →
                    </Link>
                  ) : null}
                </div>
              ) : null}

              {showingMatchedBrief.llm_status === "error_fallback" && showingMatchedBrief.llm_error ? (
                <div className="border-t border-line p-3">
                  <Notice tone="warn" title="大模型调用异常，已安全回退至确定性证据简报">
                    错误信息：{showingMatchedBrief.llm_error}。下方所有实盘数据与 10 维度结构化分析均完整有效。
                  </Notice>
                </div>
              ) : null}
            </Card>

            {/* P1-10 / T26: Top 3-Minute Executive Conclusion Card */}
            {execSummary ? (
              <Card className="border-accent/35">
                <CardHeader
                  title={
                    <span className="flex items-center gap-1.5 text-body font-semibold text-ink">
                      <Compass className="h-4 w-4 text-accent" aria-hidden />
                      三分钟核心研究结论（先看结论与边界，再查证据明细）
                    </span>
                  }
                  aside={
                    <Pill
                      tone={
                        execSummary.worth_continuing_status === "YES_PRIORITY" ||
                        execSummary.worth_continuing_status === "YES_WATCH"
                          ? "positive"
                          : execSummary.worth_continuing_status === "PAUSE_HIGH_RISK"
                            ? "negative"
                            : "caution"
                      }
                    >
                      {execSummary.worth_continuing_label_zh}
                    </Pill>
                  }
                />
                <div className="space-y-3 border-t border-line p-3">
                  <div className="rounded-control border border-line bg-panelAlt/70 px-3 py-2.5">
                    <div className="text-nano font-semibold uppercase tracking-wide text-muted">
                      一句话核心判断
                    </div>
                    <p className="mt-1 text-body font-semibold leading-relaxed text-ink">
                      {execSummary.one_line_conclusion}
                    </p>
                    <p className="mt-1 text-micro text-inkSoft">
                      跟踪判定依据：{execSummary.worth_continuing_reason_zh}
                    </p>
                  </div>

                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="rounded-control border border-line bg-panelSolid p-2.5">
                      <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-positive">
                        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />
                        潜在机会依据（最多 3 条）
                      </div>
                      {execSummary.opportunity_drivers.length > 0 ? (
                        <ul className="space-y-1.5 text-micro leading-relaxed text-inkSoft">
                          {execSummary.opportunity_drivers.map((item, idx) => (
                            <li key={idx} className="flex gap-1.5">
                              <span className="num font-semibold text-positive">{idx + 1}.</span>
                              <span>{item}</span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-micro leading-relaxed text-muted">
                          当前可核验多头证据不足，系统不强行凑齐正面理由，建议保持观望或等待新财报/右侧结构确认。
                        </p>
                      )}
                    </div>

                    <div className="rounded-control border border-negative/30 bg-panelSolid p-2.5">
                      <div className="mb-1.5 flex items-center gap-1.5 text-micro font-semibold text-negative">
                        <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                        主要风险与反例（最多 3 条）
                      </div>
                      <ul className="space-y-1.5 text-micro leading-relaxed text-inkSoft">
                        {execSummary.key_risks.map((item, idx) => (
                          <li key={idx} className="flex gap-1.5">
                            <span className="num font-semibold text-negative">{idx + 1}.</span>
                            <span>{item}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div className="grid gap-2 text-micro sm:grid-cols-3">
                    <div className="rounded-control border border-line bg-panelAlt/50 p-2">
                      <div className="text-nano font-semibold text-muted">估值与同业/历史位置</div>
                      <div className="mt-0.5 leading-relaxed text-inkSoft">
                        {execSummary.peer_valuation_context}
                      </div>
                    </div>
                    <div className="rounded-control border border-line bg-panelAlt/50 p-2">
                      <div className="text-nano font-semibold text-muted">下一步关键观察事件</div>
                      <div className="mt-0.5 leading-relaxed text-inkSoft">
                        {execSummary.next_watch_event}
                      </div>
                    </div>
                    <div className="rounded-control border border-caution/35 bg-cautionSoft/25 p-2">
                      <div className="text-nano font-semibold text-caution">核心证伪红线</div>
                      <div className="mt-0.5 leading-relaxed text-inkSoft">
                        {Array.isArray(execSummary.falsification_summary)
                          ? execSummary.falsification_summary.join("；")
                          : execSummary.falsification_summary}
                      </div>
                    </div>
                  </div>
                </div>
              </Card>
            ) : null}

            {/* 0. Devil's Advocate & 6-Month Pre-Mortem Stress-Test Panel */}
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
                        反方质询与 6 个月风险预演（Devil&apos;s Advocate）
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
                        <div className="mb-1.5 text-micro font-semibold text-negative">反方魔鬼代言人质询</div>
                        <ul className="space-y-1.5 text-micro text-inkSoft">
                          {stressTest.devils_advocate.map((d, i) => (
                            <li key={i}>
                              <Badge
                                tone={
                                  d.severity === "CRITICAL" || d.severity === "HIGH"
                                    ? "negative"
                                    : "caution"
                                }
                                className="mr-1.5"
                              >
                                {d.category}
                              </Badge>
                              {d.challenge}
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
                            <p className="mt-1 leading-relaxed text-inkSoft">{pm.failure_path}</p>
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
                            AI 投委会对抗辩论总结（{stressTest.ai_adversarial_debate.provider} / {stressTest.ai_adversarial_debate.model}）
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

            {/* 1. Hard Risk Lock Banner (shown ONLY when active) */}
            {showingMatchedBrief.risk_lock?.active ? (
              <Notice tone="danger" title="系统代码级硬风控锁定生效">
                {showingMatchedBrief.risk_lock.reasons.join("；")}。当前严禁左侧接飞刀或激进重仓抄底，请优先以防守与等待右侧企稳为准。
              </Notice>
            ) : null}

            {/* 1b. AI Interpretation Block */}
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
                            ? "border-accent bg-accent text-white"
                            : "border-accent/40 bg-panelSolid text-accent hover:bg-accent hover:text-white",
                        )}
                      >
                        [{id}]
                      </button>
                    ))}
                  </div>
                </div>
              </Card>
            ) : null}

            {/* 2. 10-Dimension Structured Brief */}
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <BookOpenText className="h-4 w-4 text-accent" aria-hidden />
                    10 维度结构化研报
                  </span>
                }
                description="点击论断后的 [E#] 编号高亮右侧原始证据；再次点击同一编号可取消高亮。"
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
                                    ? "border-accent bg-accent text-white"
                                    : "border-lineStrong bg-panelAlt text-accent hover:border-accent",
                                )}
                              >
                                [{id}]
                              </button>
                            ))}
                          </div>
                        </div>
                        <p className="mt-1.5 pl-7 text-body leading-relaxed text-inkSoft">
                          {dim.content}
                        </p>
                      </li>
                    );
                  })}
                </ol>
              </MotionPanel>

              {/* Falsification Callout */}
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

            {/* 3. 22-Field Real Fundamentals Table or Crypto Non-Applicable Notice */}
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <FileSpreadsheet className="h-4 w-4 text-accent" aria-hidden />
                    {isCryptoAsset ? "公司财务估值适用性说明" : "22 项真实财务与估值指标快照"}
                  </span>
                }
                description={
                  isCryptoAsset
                    ? "加密现货资产无上市公司利润表与资产负债表，不适用 PE / PB / ROE / 股息率指标。"
                    : fundamentals?.financial_currency &&
                        fundamentals.financial_currency !== fundamentals.currency
                      ? `市值按交易币种 ${fundamentals.currency} 计价，总营收与自由现金流按财报披露币种 ${fundamentals.financial_currency} 计价；未披露项显示「数据暂缺」，绝不用 0 替代。`
                      : "全部取自多源财报接口；未披露或不可用字段严格显示「数据暂缺」，绝不用 0 替代。"
                }
                aside={
                  !isCryptoAsset && fundRows.length > 0 ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setFundamentalsOpen((v) => !v)}
                      className="print:hidden"
                    >
                      <ChevronToggle open={fundamentalsOpen} />
                      {fundamentalsOpen ? "收起明细" : "展开 22 项"}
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

            {/* 4. Official Company Filings, Industry KPIs & Short/ATS Honesty (v4.6) */}
            <div className="print:hidden">
              <CompanyIntelligencePanel symbol={showingMatchedBrief.canonical_symbol} />
            </div>

            {/* 5. Linked News & Event Impact for this Symbol */}
            <div className="print:hidden">
              <NewsFeedPanel
                symbol={showingMatchedBrief.canonical_symbol}
                title={`${showingMatchedBrief.canonical_symbol} 近期动态与事件影响分析`}
                limit={8}
              />
            </div>
          </div>

          {/* Right Rail: Evidence Chain Audit Drawer */}
          <aside className="mt-3 space-y-3 lg:sticky lg:top-[76px] lg:mt-0">
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                    可核验证据链（{showingMatchedBrief.evidences.length} 条）
                  </span>
                }
                description="每一项均保留数据源与采集时间，确保任何推断都可回溯审计。"
                aside={
                  activeEvidence ? (
                    <button
                      type="button"
                      onClick={() => setActiveEvidence(null)}
                      className="pressable text-nano font-medium text-accent hover:underline"
                    >
                      取消高亮
                    </button>
                  ) : null
                }
              />
              <ul className="divide-y divide-line border-t border-line">
                {showingMatchedBrief.evidences.map((ev) => {
                  const isHighlighted = activeEvidence === ev.id;
                  return (
                    <li
                      key={isHighlighted ? `${ev.id}-${flashNonce}` : ev.id}
                      id={`evidence-card-${ev.id}`}
                      onClick={() => setActiveEvidence(isHighlighted ? null : ev.id)}
                      className={clsx(
                        "cursor-pointer px-3 py-2.5 transition-colors duration-fast",
                        isHighlighted
                          ? "qp-evidence-flash bg-accentSoft/60 ring-1 ring-inset ring-accent"
                          : "hover:bg-panelAlt",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2 text-nano">
                        <span className="font-semibold text-accent">
                          <span className="num">[{ev.id}]</span> {ev.category}
                        </span>
                        <span className="num text-muted">{formatDateTime(ev.as_of)}</span>
                      </div>
                      <p className="mt-1 text-micro leading-relaxed text-inkSoft">{ev.fact}</p>
                      <div className="mt-1 text-nano text-muted">来源：{ev.source}</div>
                    </li>
                  );
                })}
              </ul>
            </Card>

            {!isCryptoAsset && showingMatchedBrief.unavailable_metrics.length > 0 ? (
              <Card>
                <CardHeader
                  title="数据缺口诚实披露"
                  description="以下字段在本次拉取中缺失，评分与研报中已按中性降级或标注暂缺。"
                />
                <div className="flex flex-wrap gap-1.5 border-t border-line px-3 py-2.5">
                  {showingMatchedBrief.unavailable_metrics.map((m) => (
                    <Badge key={m} tone="caution">
                      {labelMetricKey(m)}
                    </Badge>
                  ))}
                </div>
              </Card>
            ) : null}
          </aside>
        </div>
      ) : null}
    </div>
  );
}

export function AiResearchBriefView(props: AiResearchBriefViewProps) {
  return (
    <Suspense
      fallback={
        <div className="space-y-3.5">
          <PageHead
            stage="深度分析 · 投研分析"
            title="AI 证据链研报"
            subtitle="三分钟看懂核心研究结论、看多依据、风险清单与证伪条件，每条判断均可定位到原始数据来源。"
          />
          <LoadingBlock label="正在初始化 AI 研报工作台…" rows={5} />
        </div>
      }
    >
      <ResearchWorkbenchInner {...props} />
    </Suspense>
  );
}

export default AiResearchBriefView;
