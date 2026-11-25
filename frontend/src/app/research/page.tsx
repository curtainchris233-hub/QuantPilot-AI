"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  AlertTriangle,
  BookOpenText,
  ChartCandlestick,
  FileSpreadsheet,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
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
import { rememberSymbol } from "@/components/Navbar";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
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

function ResearchWorkbenchInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const paramSym = (searchParams.get("symbol") || "NVDA").trim().toUpperCase();

  const [inputSym, setInputSym] = useState(paramSym);
  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [brief, setBrief] = useState<ResearchBrief | null>(null);
  const [fundamentals, setFundamentals] = useState<FundamentalSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; code?: string } | null>(null);

  const [dimFilter, setDimFilter] = useState<DimFilter>("all");
  const [activeEvidence, setActiveEvidence] = useState<string | null>(null);
  const [stressTest, setStressTest] = useState<ResearchStressTestResponse | null>(null);
  const [stressLoading, setStressLoading] = useState(false);
  const [stressError, setStressError] = useState<string | null>(null);

  useEffect(() => {
    setInputSym(paramSym);
    if (paramSym) rememberSymbol(paramSym);
  }, [paramSym]);

  useEffect(() => {
    fetchWatchlist()
      .then((res) => setWatchlist(res.items || []))
      .catch(() => {});
  }, []);

  const loadAll = useCallback(
    async (sym: string, force = false) => {
      if (!sym) return;
      if (force) setRefreshing(true);
      else setLoading(true);
      setError(null);
      setActiveEvidence(null);
      setStressTest(null);
      setStressError(null);
      try {
        const [resBrief, resFund] = await Promise.all([
          fetchResearch(sym, force),
          fetchFundamentals(sym, force).catch(() => null),
        ]);
        setBrief(resBrief);
        setFundamentals(resFund);
      } catch (e) {
        const err = e as ApiError;
        setBrief(null);
        setFundamentals(null);
        setError({ message: err.message || "生成研报失败", code: err.code });
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [],
  );

  const handleStressTest = useCallback(async () => {
    if (!paramSym) return;
    setStressLoading(true);
    setStressError(null);
    try {
      const res = await runResearchStressTest(paramSym, false);
      setStressTest(res);
    } catch (e) {
      setStressError((e as ApiError).message || "魔鬼代言人压力测试失败");
    } finally {
      setStressLoading(false);
    }
  }, [paramSym]);

  useEffect(() => {
    loadAll(paramSym, false);
  }, [paramSym, loadAll]);

  const submitSymbol = (e: React.FormEvent) => {
    e.preventDefault();
    const sym = inputSym.trim().toUpperCase();
    if (!sym) return;
    router.push(`/research?symbol=${encodeURIComponent(sym)}`);
  };

  const focusEvidence = (evId: string) => {
    setActiveEvidence(evId);
    const node = document.getElementById(`evidence-card-${evId}`);
    node?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };

  const filteredDimensions = useMemo<ResearchDimension[]>(() => {
    const dims = brief?.ten_dimensions || [];
    if (dimFilter === "all") return dims;
    return dims.filter((d) => d.type === dimFilter);
  }, [brief, dimFilter]);

  const fundRows = useMemo(() => {
    if (!fundamentals) return [];
    const ccy = fundamentals.currency;
    return [
      { label: "行业板块", value: fundamentals.sector || "数据暂缺" },
      { label: "细分行业", value: fundamentals.industry || "数据暂缺" },
      { label: "总市值", value: fundamentals.market_cap ? fmtCompact(fundamentals.market_cap, ccy) : "数据暂缺" },
      { label: "总营收", value: fundamentals.total_revenue ? fmtCompact(fundamentals.total_revenue, ccy) : "数据暂缺" },
      { label: "自由现金流 (FCF)", value: fundamentals.free_cash_flow != null ? fmtCompact(fundamentals.free_cash_flow, ccy) : "数据暂缺" },
      { label: "FCF / 营收", value: fmtPctRatio(fundamentals.fcf_to_revenue) },
      { label: "市盈率 PE (TTM)", value: fmtOptNum(fundamentals.pe_ttm, 2, "x") },
      { label: "远期 PE", value: fmtOptNum(fundamentals.forward_pe, 2, "x") },
      { label: "市净率 PB", value: fmtOptNum(fundamentals.pb, 2, "x") },
      { label: "市销率 PS (TTM)", value: fmtOptNum(fundamentals.ps_ttm, 2, "x") },
      { label: "EV / EBITDA", value: fmtOptNum(fundamentals.ev_ebitda, 2, "x") },
      { label: "PEG", value: fmtOptNum(fundamentals.peg_ratio, 2) },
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

  return (
    <div className="space-y-3">
      <PageHead
        title="AI 证据链深度研报"
        subtitle="严格分离【实盘事实】【量化推断】【证伪条件】与【AI 解读】，每条核心论断均可回溯至 [E1]..[En] 实盘证据。"
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              onClick={handleStressTest}
              loading={stressLoading}
              disabled={!brief}
            >
              <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
              魔鬼代言人压测
            </Button>
            <Button
              size="sm"
              variant="secondary"
              href={`/stock/${encodeURIComponent(paramSym)}`}
            >
              <ChartCandlestick className="h-3.5 w-3.5" aria-hidden />
              打开 K 线与计划
            </Button>
            <Button
              size="sm"
              variant="primary"
              onClick={() => loadAll(paramSym, true)}
              loading={refreshing}
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              重新生成
            </Button>
          </div>
        }
      />

      {/* Symbol Switcher + Watchlist Pills */}
      <Card>
        <div className="flex flex-col gap-2 p-3 md:flex-row md:items-center">
          <form onSubmit={submitSymbol} className="flex flex-1 items-center gap-2">
            <div className="relative flex-1">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                aria-hidden
              />
              <input
                value={inputSym}
                onChange={(e) => setInputSym(e.target.value)}
                placeholder="输入代码切换研报（如 NVDA / 0700.HK / 600519.SH）"
                autoComplete="off"
                spellCheck={false}
                className="h-9 w-full rounded-control border border-lineStrong bg-white pl-9 pr-3 text-body uppercase text-ink placeholder:normal-case placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
              />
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
                  href={`/research?symbol=${encodeURIComponent(w.canonical_symbol)}`}
                  className={clsx(
                    "num rounded-pill px-2 py-0.5 text-micro font-medium transition-colors",
                    w.canonical_symbol === paramSym
                      ? "bg-accent text-white"
                      : "bg-canvas text-inkSoft hover:bg-accentSoft hover:text-accent",
                  )}
                >
                  {w.canonical_symbol}
                </Link>
              ))}
            </div>
          ) : null}
        </div>
      </Card>

      {loading && !brief ? (
        <Card>
          <LoadingBlock label={`正在单次拉取 ${paramSym} 实盘行情、22 项财报与证据链研报…`} rows={6} />
        </Card>
      ) : error ? (
        <Card>
          <ErrorBlock
            title={`无法生成 ${paramSym} 研报`}
            message={`${error.message}${error.code ? `（${error.code}）` : ""}`}
            onRetry={() => loadAll(paramSym, true)}
          />
        </Card>
      ) : brief ? (
        <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start lg:gap-4">
          {/* Left: Report Content */}
          <div className="min-w-0 space-y-3">
            {/* Identity & Generation Mode Banner */}
            <Card>
              <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="num text-h3 font-semibold text-ink">
                    {brief.canonical_symbol}
                  </span>
                  <span className="text-body text-inkSoft">{brief.name}</span>
                  <Badge tone="neutral">{brief.currency}</Badge>
                  <Badge tone="neutral">{brief.market}</Badge>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {brief.generation_mode === "llm_synthesized" ? (
                    <Pill tone="positive">
                      LLM 证据解读 · {brief.llm_provider}/{brief.llm_model}
                    </Pill>
                  ) : (
                    <Pill tone="neutral">确定性证据简报（免费本地模式）</Pill>
                  )}
                  <span className="num text-nano text-muted">
                    生成于 {formatDateTime(brief.generated_at)}
                  </span>
                </div>
              </div>

              {!brief.llm_configured ? (
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-panelAlt px-3 py-2 text-micro text-muted">
                  <span>
                    当前未配置大模型 API Key，系统已自动运行免费的「10 维度实盘证据链简报」。
                  </span>
                  <Link href="/settings" className="font-medium text-accent hover:underline">
                    前往设置配置 DeepSeek / OpenAI Key →
                  </Link>
                </div>
              ) : null}

              {brief.llm_status === "error_fallback" && brief.llm_error ? (
                <div className="border-t border-line p-3">
                  <Notice tone="warn" title="大模型调用异常，已安全回退至确定性证据简报">
                    错误信息：{brief.llm_error}。下方所有实盘数据与 10 维度结构化分析均完整有效。
                  </Notice>
                </div>
              ) : null}
            </Card>

            {/* 0. Devil's Advocate & 6-Month Pre-Mortem Stress-Test Panel (TradingAgents-inspired) */}
            {stressError ? <Notice tone="danger">{stressError}</Notice> : null}
            {stressTest ? (
              <Card className="border-caution/45 bg-cautionSoft/20">
                <CardHeader
                  title={
                    <span className="flex items-center gap-1.5 text-body text-ink">
                      <ShieldAlert className="h-4 w-4 text-caution" aria-hidden />
                      魔鬼代言人（Devil&apos;s Advocate）与 6 个月事前验尸压力测试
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
                    </div>
                  }
                />
                <div className="space-y-3 border-t border-caution/25 p-3">
                  {/* Bull vs Devil's Advocate */}
                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="rounded-control border border-line bg-white p-2.5">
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

                    <div className="rounded-control border border-negative/30 bg-white p-2.5">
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

                  {/* 6-Month Pre-Mortem Scenarios */}
                  <div>
                    <div className="mb-1.5 text-micro font-semibold text-ink">
                      事前验尸（Pre-Mortem）：假设 6 个月后亏损 30%，最可能死于哪些路径？
                    </div>
                    <div className="grid gap-2 md:grid-cols-3">
                      {stressTest.pre_mortem_scenarios.map((pm, idx) => (
                        <div key={idx} className="rounded-control border border-line bg-white p-2.5 text-nano">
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

                  {/* Optional Separated LLM Adversarial Debate */}
                  {stressTest.ai_adversarial_debate ? (
                    <div className="rounded-control border border-accent/35 bg-white p-2.5">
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

            {/* 1. AI Interpretation Block (strictly separated, shown ONLY when present) */}
            {brief.ai_interpretation ? (
              <Card className="border-accent/40 bg-accentSoft/30">
                <CardHeader
                  title={
                    <span className="flex items-center gap-1.5 text-body text-accentStrong">
                      <Sparkles className="h-4 w-4" aria-hidden />
                      AI 深度解读（基于已核验证据生成 · 非投资建议）
                    </span>
                  }
                  aside={
                    <span className="num text-nano text-accentStrong">
                      {brief.ai_interpretation.provider} / {brief.ai_interpretation.model}
                    </span>
                  }
                />
                <div className="border-t border-accent/20 px-3 py-3">
                  <p className="whitespace-pre-line text-body leading-relaxed text-ink">
                    {brief.ai_interpretation.content}
                  </p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-nano">
                    <span className="text-muted">引用证据：</span>
                    {brief.ai_interpretation.evidence_refs.map((id) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => focusEvidence(id)}
                        className="num rounded border border-accent/40 bg-white px-1.5 py-0.5 font-semibold text-accent hover:bg-accent hover:text-white"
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
                description="点击每条论断后的 [E#] 编号，可在右侧证据链抽屉中高亮核对原始数据与来源。"
                aside={
                  <div className="flex flex-wrap gap-1" role="tablist" aria-label="信息类型筛选">
                    {(
                      [
                        { id: "all", label: `全部 (${brief.ten_dimensions.length})` },
                        { id: "fact", label: `实盘事实 (${brief.facts.length})` },
                        { id: "inference", label: `量化推断 (${brief.inferences.length})` },
                        { id: "falsification", label: "证伪条件" },
                      ] as { id: DimFilter; label: string }[]
                    ).map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        role="tab"
                        aria-selected={dimFilter === f.id}
                        onClick={() => setDimFilter(f.id)}
                        className={clsx(
                          "rounded-control px-2 py-0.5 text-micro font-medium transition-colors",
                          dimFilter === f.id
                            ? "bg-accent text-white"
                            : "bg-canvas text-inkSoft hover:text-ink",
                        )}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                }
              />

              <ol className="divide-y divide-line border-t border-line">
                {filteredDimensions.map((dim) => {
                  const meta = DIM_TYPE_META[dim.type] || DIM_TYPE_META.fact;
                  return (
                    <li key={dim.index} className="px-3 py-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="num flex h-5 w-5 items-center justify-center rounded-full bg-canvas text-nano font-semibold text-muted">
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
                              className={clsx(
                                "num rounded border px-1.5 py-0.5 text-nano font-semibold transition-colors",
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

              {/* Falsification Callout */}
              {brief.falsification_conditions.length > 0 ? (
                <div className="border-t border-line bg-cautionSoft/40 px-3 py-2.5">
                  <div className="flex items-center gap-1.5 text-label font-semibold text-caution">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
                    核心证伪条件（何时推翻以上判断）
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-5 text-micro text-inkSoft">
                    {brief.falsification_conditions.map((c, idx) => (
                      <li key={idx}>{c}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </Card>

            {/* 3. 22-Field Real Fundamentals Table */}
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <FileSpreadsheet className="h-4 w-4 text-accent" aria-hidden />
                    22 项真实财务与估值指标快照
                  </span>
                }
                description="全部取自多源财报接口；未披露或不可用字段严格显示「数据暂缺」，绝不用 0 替代。"
              />
              {fundRows.length === 0 ? (
                <EmptyBlock title="暂无财报明细快照" description="上游财报源暂不可达。" />
              ) : (
                <dl className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3 lg:grid-cols-4">
                  {fundRows.map((row) => (
                    <div key={row.label} className="bg-panel px-3 py-2">
                      <dt className="text-nano text-muted">{row.label}</dt>
                      <dd
                        className={clsx(
                          "num mt-0.5 text-label font-semibold",
                          row.value === "数据暂缺" ? "text-mutedSoft font-normal" : "text-ink",
                        )}
                      >
                        {row.value}
                      </dd>
                    </div>
                  ))}
                </dl>
              )}
            </Card>

            {/* 4. Linked News & Event Impact for this Symbol */}
            <NewsFeedPanel
              symbol={brief.canonical_symbol}
              title={`${brief.canonical_symbol} 近期动态与事件影响分析`}
              limit={8}
            />
          </div>

          {/* Right Rail: Evidence Chain Audit Drawer */}
          <aside className="mt-3 space-y-3 lg:sticky lg:top-4 lg:mt-0">
            <Card>
              <CardHeader
                title={
                  <span className="flex items-center gap-1.5 text-body">
                    <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
                    可核验证据链（{brief.evidences.length} 条）
                  </span>
                }
                description="每一项均保留数据源与采集时间，确保任何推断都可回溯审计。"
              />
              <ul className="divide-y divide-line border-t border-line">
                {brief.evidences.map((ev) => {
                  const isHighlighted = activeEvidence === ev.id;
                  return (
                    <li
                      key={ev.id}
                      id={`evidence-card-${ev.id}`}
                      className={clsx(
                        "px-3 py-2.5 transition-colors",
                        isHighlighted ? "bg-accentSoft/60 ring-1 ring-inset ring-accent" : "hover:bg-panelAlt",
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

            {brief.unavailable_metrics.length > 0 ? (
              <Card>
                <CardHeader
                  title="数据缺口诚实披露"
                  description="以下字段在本次拉取中缺失，评分与研报中已按中性降级或标注暂缺。"
                />
                <div className="flex flex-wrap gap-1.5 border-t border-line px-3 py-2.5">
                  {brief.unavailable_metrics.map((m) => (
                    <Badge key={m} tone="caution">
                      {m}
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

export default function ResearchPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化 AI 研报工作台…" rows={5} />}>
      <ResearchWorkbenchInner />
    </Suspense>
  );
}
