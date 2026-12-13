import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  Lock,
  Plus,
  RefreshCw,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import { SegmentedControl } from "@/components/SegmentedControl";
import {
  allocatePortfolio,
  createHypothesis,
  fetchA09Opportunities,
  fetchHypotheses,
  fetchPortfolioBookDetail,
  fetchPortfolioBooks,
  fetchPortfolioJournal,
  importManualCsv,
  saveHypothesisPostmortem,
  updateJournalNote,
  type V2A09OpportunityItem,
  type V2DualTrackScorecardTrack,
  type V2HypothesisRecord,
  type V2PortfolioAllocateResponse,
  type V2PortfolioBookDetailResponse,
  type V2TradeJournalEntry,
} from "@/lib/apiV2";
import { useRouter, type PortfolioSubTab } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import "./hero2.css";

type BookSwitcherKey = "local_paper" | "manual_imported" | "broker_readonly";
type A09StageFilter = "ALL" | "TRIGGERED" | "NEAR" | "WATCH" | "EXPIRED";
type ScorecardTrackId = "v2_multi_h" | "v1_legacy_12bar";
type AllocMethod = "equal_weight" | "inv_vol" | "risk_parity" | "hrp" | "min_cvar";

export const ALLOCATION_METHOD_OPTIONS: ReadonlyArray<{
  readonly value: AllocMethod;
  readonly label: string;
  readonly desc: string;
}> = [
  { value: "equal_weight", label: "等权 1/N", desc: "纯等权基准配置（无协方差估计误差）" },
  { value: "inv_vol", label: "反波动率", desc: "按历史日度波动率倒数加权" },
  { value: "risk_parity", label: "风险平价", desc: "凸优化等风险贡献 (ERC)" },
  { value: "hrp", label: "层次风险平价 HRP", desc: "层次聚类 + 树状二分风险配权" },
  { value: "min_cvar", label: "最小 CVaR", desc: "95% 条件在险价值尾部最小化" },
];

function formatAllocMethodLabelZh(method: string): string {
  const found = ALLOCATION_METHOD_OPTIONS.find((opt) => opt.value === method);
  return found ? found.label : method;
}

function formatAllocEngineZh(engine: string | undefined): string {
  const e = String(engine || "").toLowerCase();
  if (e.includes("skfolio")) return "凸优化求解引擎";
  if (e.includes("numpy") || e.includes("scipy")) return "数值优化引擎";
  return "本地组合优化引擎";
}

const POSTMORTEM_ATTRIBUTION_OPTIONS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "THESIS_RIGHT_TIMING_RIGHT", label: "逻辑与择时均吻合" },
  { value: "THESIS_RIGHT_TIMING_WRONG", label: "逻辑正确但择时偏早/晚" },
  { value: "THESIS_WRONG_FUNDAMENTAL", label: "基本面或核心假设证伪" },
  { value: "VALUATION_COMPRESSION", label: "估值倍数压缩" },
  { value: "REGIME_SHIFT", label: "宏观或市场体制切换" },
  { value: "UNFORESEEN_BLACK_SWAN", label: "不可预见黑天鹅冲击" },
  { value: "EXECUTION_DISCIPLINE", label: "执行纪律与仓位偏差" },
  { value: "UNATTRIBUTED", label: "待归因" },
];

const INVALIDATION_RULE_OPTIONS: ReadonlyArray<{ value: string; label: string; needsThreshold: boolean }> = [
  { value: "PRICE_BELOW", label: "收盘价跌破阈值", needsThreshold: true },
  { value: "PRICE_ABOVE", label: "收盘价突破阈值（做空失效）", needsThreshold: true },
  { value: "EMA_LOSS", label: "收盘失守 Wilder EMA20", needsThreshold: false },
  { value: "STRUCTURE_BREAK", label: "关键波段结构破坏", needsThreshold: false },
  { value: "REGIME_SHIFT", label: "市场体制切换至下行高波", needsThreshold: false },
  { value: "GROSS_MARGIN_BELOW", label: "财报毛利率低于阈值", needsThreshold: true },
  { value: "EVENT_RISK", label: "重大事件/监管风险触发", needsThreshold: false },
];

const SAMPLE_MANUAL_CSV = `date,symbol,side,shares,price,fee,currency,note
2026-12-08,NVDA,BUY,5,138.40,1.25,USD,手工账本示例买入
2026-12-10,SPY,BUY,2,601.50,1.00,USD,大盘底仓示例`;

export function formatCurrencyValue(
  amount: number | null | undefined,
  currency = "USD",
  symbol?: string,
): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return "—";
  const ccy = String(currency || "USD").toUpperCase();
  const sym = String(symbol || "").toUpperCase();
  const prefix =
    ccy === "CNY" || ccy === "RMB" || sym.endsWith(".SH") || sym.endsWith(".SZ")
      ? "¥"
      : ccy === "HKD" || sym.endsWith(".HK")
        ? "HK$"
        : "$";
  const sign = amount < 0 ? "-" : "";
  const absFormatted = Math.abs(amount).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${sign}${prefix}${absFormatted}`;
}

export function formatAttributionZh(tag: string): string {
  const code = String(tag || "").toUpperCase();
  if (code === "ATTRIBUTED_STRICT") return "严格归因";
  if (code === "ATTRIBUTED_DEVIATED") return "偏离计划";
  if (code === "UNATTRIBUTED") return "未归因";
  return tag || "未归因";
}

export interface SectorConcentrationRow {
  readonly sector: string;
  readonly weightPct: number;
  readonly marketValue: number;
  readonly exceedsThreshold: boolean;
}

export function computeSectorConcentration(
  positions: V2PortfolioBookDetailResponse["positions"],
  thresholdRatio = 0.45,
): SectorConcentrationRow[] {
  const totalMv = positions.reduce((sum, p) => sum + Math.max(0, p.market_value || 0), 0);
  if (totalMv <= 0) return [];
  const bySector = new Map<string, number>();
  for (const pos of positions) {
    const sec = (pos.sector || "Unknown").trim() || "Unknown";
    bySector.set(sec, (bySector.get(sec) || 0) + Math.max(0, pos.market_value || 0));
  }
  return Array.from(bySector.entries())
    .map(([sector, mv]) => {
      const ratio = mv / totalMv;
      return {
        sector,
        weightPct: Number((ratio * 100).toFixed(1)),
        marketValue: mv,
        exceedsThreshold: ratio >= thresholdRatio - 1e-9,
      };
    })
    .sort((a, b) => b.weightPct - a.weightPct);
}

export function formatA09StageMeta(stage: string): { label: string; pillClass: string } {
  const s = String(stage || "").toUpperCase();
  if (s === "TRIGGERED") return { label: "已触发 Triggered", pillClass: "status-pill-ok" };
  if (s === "NEAR") return { label: "接近触发 Near", pillClass: "status-pill-warn" };
  if (s === "PLAN") return { label: "已转计划 Plan", pillClass: "diff-tag" };
  if (s === "EXECUTED") return { label: "已执行 Executed", pillClass: "status-pill-ok" };
  if (s === "EXPIRED") return { label: "已过期 Expired", pillClass: "status-pill-err" };
  return { label: "观察 Watch", pillClass: "delta-pill delta-neutral" };
}

export function formatA09ProximityLabel(
  item: Pick<V2A09OpportunityItem, "stage" | "proximity_state" | "atr_distance" | "proximity_label_zh">,
): string {
  if (item.proximity_label_zh && item.proximity_label_zh.trim()) {
    return item.proximity_label_zh;
  }
  const st = String(item.stage || "").toUpperCase();
  if (st === "EXPIRED") return "已过期";
  if (st === "TRIGGERED" || item.proximity_state === "TRIGGERED") return "已满足触发条件";
  if (typeof item.atr_distance === "number" && Number.isFinite(item.atr_distance)) {
    return st === "NEAR"
      ? `${item.atr_distance.toFixed(2)}× ATR 距突破`
      : `${item.atr_distance.toFixed(2)}× ATR 观察中`;
  }
  return "预热中";
}

export function formatScorecardWinRate(
  sampleCount: number,
  winRatePct: number | null | undefined,
  minSamples = 10,
): string {
  if (sampleCount < minSamples || typeof winRatePct !== "number" || !Number.isFinite(winRatePct)) {
    return `样本不足 (N<${minSamples})`;
  }
  return `${winRatePct.toFixed(1)}%`;
}

export function buildResearchPlanLinkQuery(
  item: Pick<V2A09OpportunityItem, "entry_price" | "stop_loss_price" | "take_profit_price">,
): Record<string, string | null | undefined> {
  return {
    entry: typeof item.entry_price === "number" && item.entry_price > 0 ? item.entry_price.toFixed(2) : undefined,
    stop:
      typeof item.stop_loss_price === "number" && item.stop_loss_price > 0
        ? item.stop_loss_price.toFixed(2)
        : undefined,
    target:
      typeof item.take_profit_price === "number" && item.take_profit_price > 0
        ? item.take_profit_price.toFixed(2)
        : undefined,
    rightTab: "plan",
  };
}

function currencyForMarket(market: string, symbol: string): string {
  const m = market.toUpperCase();
  const s = symbol.toUpperCase();
  if (m === "CN" || s.endsWith(".SH") || s.endsWith(".SZ")) return "CNY";
  if (m === "HK" || s.endsWith(".HK")) return "HKD";
  return "USD";
}

function directionLabelZh(dir: string): string {
  const d = String(dir || "").toUpperCase();
  if (d === "BULL" || d === "LONG") return "看多 (BULL)";
  if (d === "BEAR" || d === "SHORT") return "看空 (BEAR)";
  return "中性观察 (WATCH)";
}

function hypothesisStatusZh(status: string): { label: string; pillClass: string } {
  const s = String(status || "").toUpperCase();
  if (s === "ACTIVE") return { label: "追踪中", pillClass: "delta-accent" };
  if (s === "WARNING") return { label: "触发预警", pillClass: "delta-warn" };
  if (s === "INVALIDATED") return { label: "已证伪失效", pillClass: "delta-down" };
  if (s === "REALIZED") return { label: "已兑现", pillClass: "delta-up" };
  if (s === "CLOSED_POSTMORTEM") return { label: "已结案复盘", pillClass: "delta-neutral" };
  return { label: s || "归档", pillClass: "delta-neutral" };
}

export const PortfolioPage: React.FC = () => {
  const queryClient = useQueryClient();
  const { route, navigate, openWorkspace, openSymbol } = useRouter();
  const { showToast } = useWorkbench();

  const activeTab: PortfolioSubTab = route.portfolioTab;

  // Tab 1 state (WS05 A09 Opportunity Center & Dual-Track Scorecard)
  const [a09StageFilter, setA09StageFilter] = useState<A09StageFilter>("ALL");
  const [scorecardTrack, setScorecardTrack] = useState<ScorecardTrackId>("v2_multi_h");

  // Tab 2 state
  const [activeBook, setActiveBook] = useState<BookSwitcherKey>("local_paper");
  const [csvModalOpen, setCsvModalOpen] = useState(false);
  const [csvText, setCsvText] = useState<string>(SAMPLE_MANUAL_CSV);
  const [csvCurrency, setCsvCurrency] = useState<string>("USD");
  const [csvInitialCash, setCsvInitialCash] = useState<string>("10000");

  // Allocator studio state
  const [allocMethod, setAllocMethod] = useState<AllocMethod>("risk_parity");
  const [allocSymbolsText, setAllocSymbolsText] = useState<string>("SPY, QQQ, NVDA, AAPL, MSFT");
  const [allocMinWeight, setAllocMinWeight] = useState<string>("0.05");
  const [allocMaxWeight, setAllocMaxWeight] = useState<string>("0.40");
  const [allocMaxTurnover, setAllocMaxTurnover] = useState<string>("");
  const [allocNotional, setAllocNotional] = useState<string>("100000");
  const [allocResult, setAllocResult] = useState<V2PortfolioAllocateResponse | null>(null);

  // Tab 3 state
  const [journalBookFilter, setJournalBookFilter] = useState<string>("all");
  const [journalDrafts, setJournalDrafts] = useState<
    Record<number, { reason: string; deviation: string; nextRule: string }>
  >({});
  const [postmortemDrafts, setPostmortemDrafts] = useState<
    Record<string, { note: string; attribution: string }>
  >({});
  const [hypModalOpen, setHypModalOpen] = useState(false);
  const [newHypSymbol, setNewHypSymbol] = useState("NVDA");
  const [newHypDir, setNewHypDir] = useState<"BULL" | "BEAR" | "WATCH">("BULL");
  const [newHypThesis, setNewHypThesis] = useState("");
  const [newHypRuleType, setNewHypRuleType] = useState("PRICE_BELOW");
  const [newHypThreshold, setNewHypThreshold] = useState("120");
  const [newHypAnchor, setNewHypAnchor] = useState("135");
  const [newHypHorizon, setNewHypHorizon] = useState("30");

  // Real Queries
  const booksQuery = useQuery({
    queryKey: ["v2-portfolio-books"],
    queryFn: ({ signal }) => fetchPortfolioBooks(signal),
    staleTime: 15_000,
    retry: false,
  });

  const bookDetailQuery = useQuery({
    queryKey: ["v2-portfolio-book-detail", activeBook],
    queryFn: ({ signal }) => fetchPortfolioBookDetail(activeBook, signal),
    enabled: activeTab === "books",
    staleTime: 15_000,
    retry: false,
  });

  const a09Query = useQuery({
    queryKey: ["v2-a09-opportunities"],
    queryFn: ({ signal }) => fetchA09Opportunities({ timeframe: "1d", limit: 80 }, signal),
    enabled: activeTab === "opportunities",
    staleTime: 25_000,
    retry: false,
  });

  const hypothesesQuery = useQuery({
    queryKey: ["v2-hypotheses"],
    queryFn: ({ signal }) => fetchHypotheses(undefined, signal),
    enabled: activeTab === "opportunities" || activeTab === "journal",
    staleTime: 15_000,
    retry: false,
  });

  const journalQuery = useQuery({
    queryKey: ["v2-portfolio-journal", journalBookFilter],
    queryFn: ({ signal }) =>
      fetchPortfolioJournal(
        {
          book_type: journalBookFilter === "all" ? undefined : journalBookFilter,
          limit: 80,
        },
        signal,
      ),
    enabled: activeTab === "journal",
    staleTime: 15_000,
    retry: false,
  });

  // Auto-seed allocator symbols from active book holdings when >= 2 holdings exist
  const bookDetail = bookDetailQuery.data?.data;
  useEffect(() => {
    if (bookDetail?.positions && bookDetail.positions.length >= 2) {
      const syms = Array.from(new Set(bookDetail.positions.map((p) => p.symbol)));
      if (syms.length >= 2) {
        setAllocSymbolsText(syms.join(", "));
      }
    }
  }, [activeBook, bookDetail?.positions?.length]);

  // Mutations
  const csvMutation = useMutation({
    mutationFn: () =>
      importManualCsv(csvText, {
        currency: csvCurrency,
        initial_cash: Number(csvInitialCash) || undefined,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-portfolio-books"] });
      queryClient.invalidateQueries({ queryKey: ["v2-portfolio-book-detail"] });
      queryClient.invalidateQueries({ queryKey: ["v2-portfolio-journal"] });
      showToast(
        `CSV 导入完成：新增 ${res.data.imported_count} 笔，幂等去重 ${res.data.deduped_count} 笔`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`CSV 导入失败：${err.message}`, "warn");
    },
  });

  const allocateMutation = useMutation({
    mutationFn: (override?: {
      method?: AllocMethod;
      minWeight?: number;
      maxWeight?: number;
      maxTurnover?: number | null;
    }) => {
      const syms = allocSymbolsText
        .split(/[\s,，]+/)
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const currentWeights: Record<string, number> = {};
      if (bookDetail?.positions?.length) {
        for (const p of bookDetail.positions) {
          if (syms.includes(p.symbol)) {
            currentWeights[p.symbol] = p.weight;
          }
        }
      }
      const minW = override?.minWeight ?? Number(allocMinWeight);
      const maxW = override?.maxWeight ?? Number(allocMaxWeight);
      const maxTurn =
        override?.maxTurnover !== undefined
          ? override.maxTurnover
          : allocMaxTurnover.trim() !== ""
            ? Number(allocMaxTurnover)
            : null;
      return allocatePortfolio({
        method: override?.method ?? allocMethod,
        symbols: syms,
        current_weights: Object.keys(currentWeights).length > 0 ? currentWeights : undefined,
        min_weight: Number.isFinite(minW) ? minW : 0.0,
        max_weight: Number.isFinite(maxW) ? maxW : 1.0,
        max_turnover: maxTurn !== null && Number.isFinite(maxTurn) ? maxTurn : null,
        notional: Number(allocNotional) || 100_000,
      });
    },
    onSuccess: (res) => {
      setAllocResult(res.data);
      if (res.data.status === "INFEASIBLE") {
        showToast("当前组合约束条件不可行，已如实返回诊断说明", "warn");
      } else {
        showToast(`配置优化完成（${formatAllocMethodLabelZh(res.data.method)}）`, "positive");
      }
    },
    onError: (err: Error) => {
      showToast(`配置优化失败：${err.message}`, "warn");
    },
  });

  const journalNoteMutation = useMutation({
    mutationFn: ({
      entryId,
      reason,
      deviation,
      nextRule,
    }: {
      entryId: number;
      reason: string;
      deviation: string;
      nextRule: string;
    }) =>
      updateJournalNote(entryId, {
        reason_note: reason || null,
        deviation_note: deviation || null,
        next_rule_to_test: nextRule || null,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-portfolio-journal"] });
      showToast(
        res.data.frozen_judgment_preserved
          ? "事后复盘备注已保存（原始冻结哈希完整保留）"
          : "复盘备注已保存",
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`保存复盘备注失败：${err.message}`, "warn");
    },
  });

  const postmortemMutation = useMutation({
    mutationFn: ({ id, noteText, attributionTag }: { id: string; noteText: string; attributionTag: string }) =>
      saveHypothesisPostmortem(id, {
        note_text: noteText,
        attribution_tag: attributionTag,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-hypotheses"] });
      showToast(
        `假设复盘已保存 · 原始冻结哈希 #${res.data.frozen_judgment_hash.slice(0, 10)} 保持不变`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`保存假设复盘失败：${err.message}`, "warn");
    },
  });

  const createHypMutation = useMutation({
    mutationFn: () => {
      const ruleMeta = INVALIDATION_RULE_OPTIONS.find((r) => r.value === newHypRuleType);
      const ruleObj: Record<string, unknown> = { type: newHypRuleType };
      if (ruleMeta?.needsThreshold) {
        ruleObj.threshold = Number(newHypThreshold);
      } else {
        ruleObj.description = ruleMeta?.label || newHypRuleType;
      }
      return createHypothesis({
        symbol: newHypSymbol.trim().toUpperCase(),
        direction: newHypDir,
        thesis_text: newHypThesis.trim(),
        horizon_days: Number(newHypHorizon) || 30,
        anchor_price: Number(newHypAnchor) > 0 ? Number(newHypAnchor) : undefined,
        invalidation_rules: [ruleObj],
        book_type: "RESEARCH_ONLY",
      });
    },
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["v2-hypotheses"] });
      setHypModalOpen(false);
      setNewHypThesis("");
      showToast(
        `已记下 ${res.data.symbol} 客观投资假设 · 哈希 #${res.data.frozen_judgment_hash.slice(0, 10)}`,
        "positive",
      );
    },
    onError: (err: Error) => {
      showToast(`新建假设失败：${err.message}`, "warn");
    },
  });

  // Live A09 Opportunity Center rows & Dual-Track Scorecard
  const a09Data = a09Query.data?.data;
  const allA09Opportunities = a09Data?.opportunities ?? [];
  const a09StageCounts = a09Data?.stage_counts ?? {};
  const filteredA09 = useMemo(() => {
    if (a09StageFilter === "ALL") return allA09Opportunities;
    return allA09Opportunities.filter((item) => String(item.stage).toUpperCase() === a09StageFilter);
  }, [allA09Opportunities, a09StageFilter]);

  const activeScorecardTrack: V2DualTrackScorecardTrack | null = useMemo(() => {
    const sc = a09Data?.scorecard;
    if (!sc) return null;
    return scorecardTrack === "v1_legacy_12bar" ? sc.v1_legacy_12bar : sc.v2_multi_h;
  }, [a09Data?.scorecard, scorecardTrack]);

  const hypotheses = hypothesesQuery.data?.data?.items ?? [];
  const directionalHypotheses = useMemo(
    () => hypotheses.filter((h) => h.direction !== "WATCH"),
    [hypotheses],
  );
  const neutralHypotheses = useMemo(
    () => hypotheses.filter((h) => h.direction === "WATCH"),
    [hypotheses],
  );

  const booksMap = booksQuery.data?.data?.books;
  const sectorRows = useMemo(
    () =>
      computeSectorConcentration(
        bookDetail?.positions ?? [],
        bookDetail?.concentration_threshold ?? 0.45,
      ),
    [bookDetail],
  );

  const journalEntries: V2TradeJournalEntry[] = journalQuery.data?.data?.entries ?? [];

  const getJournalDraft = (entry: V2TradeJournalEntry) =>
    journalDrafts[entry.entry_id] ?? {
      reason: entry.post_trade_note?.reason_note ?? "",
      deviation: entry.post_trade_note?.deviation_note ?? "",
      nextRule: entry.post_trade_note?.next_rule_to_test ?? "",
    };

  const getPostmortemDraft = (hyp: V2HypothesisRecord) =>
    postmortemDrafts[hyp.id] ?? {
      note: hyp.postmortem?.note_text ?? "",
      attribution: hyp.postmortem?.attribution_tag ?? "UNATTRIBUTED",
    };

  return (
    <section className="ws-view-active" aria-label="机会与复盘">
      <div className="editorial-wrap-wide">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">机会与复盘</h1>
            <p className="masthead-sub">
              <span>客观信号台账 · 物理隔离三账本（严禁跨账本加总）· 实盘下单永久锁闭</span>
              {booksQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>
          <SegmentedControl<PortfolioSubTab>
            ariaLabel="机会与复盘子视图"
            value={activeTab}
            onChange={(nextTab) => openWorkspace("portfolio", { portfolioTab: nextTab })}
            options={[
              { value: "opportunities", label: "机会与记分卡" },
              { value: "books", label: "三账本组合" },
              { value: "journal", label: "复盘与假设" },
            ]}
          />
        </div>

        {/* ============================================================
            TAB 1: WS05 A09 交易机会中心 & 双轨记分卡
            ============================================================ */}
        {activeTab === "opportunities" ? (
          <>
            <div className="theme-row" style={{ paddingBottom: 12, marginBottom: 8 }} role="group" aria-label="A09 机会阶段筛选">
              {(
                [
                  { id: "ALL", label: "全部", count: allA09Opportunities.length },
                  { id: "TRIGGERED", label: "已触发 Triggered", count: a09StageCounts.TRIGGERED ?? 0 },
                  { id: "NEAR", label: "接近触发 Near", count: a09StageCounts.NEAR ?? 0 },
                  { id: "WATCH", label: "观察 Watch", count: a09StageCounts.WATCH ?? 0 },
                  { id: "EXPIRED", label: "已过期 Expired", count: a09StageCounts.EXPIRED ?? 0 },
                ] as const
              ).map((st) => (
                <button
                  key={st.id}
                  type="button"
                  className={`chip ${a09StageFilter === st.id ? "active" : ""}`}
                  aria-pressed={a09StageFilter === st.id}
                  onClick={() => setA09StageFilter(st.id)}
                >
                  <span>{st.label}</span>
                  <span className="theme-chip-meta tabular">{st.count}</span>
                </button>
              ))}
            </div>

            <section className="surface-card" style={{ padding: "16px 20px", marginBottom: 24 }}>
              <div className="section-head">
                <h2 className="section-title">
                  A09 交易机会中心
                  <span className="section-meta tabular">
                    · {filteredA09.length} 条 · 已扫描 {a09Data?.scanned_symbols.length ?? 0} 标的
                  </span>
                </h2>
                <div className="hero2-toolbar-group">
                  <span className="section-meta">
                    确定性 Wilder ATR 距离 · 已收盘 K 线因果规则 · 无主观拼盘总分
                  </span>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={() => a09Query.refetch()}
                    title="刷新 A09 因果扫描"
                  >
                    <RefreshCw size={12} strokeWidth={1.8} aria-hidden="true" />
                    刷新
                  </button>
                </div>
              </div>

              <div className="clean-table-wrap">
                <table className="clean-table" aria-label="A09 交易机会台账">
                  <thead>
                    <tr>
                      <th>标的 / 周期</th>
                      <th>策略与阶段</th>
                      <th>ATR 确定性距离</th>
                      <th className="num">入场 / 止损 / 目标 (R:R)</th>
                      <th style={{ textAlign: "right" }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {a09Query.isLoading ? (
                      <tr>
                        <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 24 }}>
                          正在通过 A09 信号中枢因果扫描本地已收盘行情并计算 Wilder ATR 距离…
                        </td>
                      </tr>
                    ) : filteredA09.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="txt-muted" style={{ textAlign: "center", padding: 24 }}>
                          当前阶段筛选下暂无匹配机会，可切换「全部」或在市场发现补齐本机分区。
                        </td>
                      </tr>
                    ) : (
                      filteredA09.map((item) => {
                        const ccy = currencyForMarket(item.market, item.symbol);
                        const stageMeta = formatA09StageMeta(item.stage);
                        const proxLabel = formatA09ProximityLabel(item);
                        const planQuery = buildResearchPlanLinkQuery(item);
                        return (
                          <tr key={item.opportunity_id}>
                            <td>
                              <div style={{ fontWeight: 620 }}>{item.symbol}</div>
                              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                                {item.timeframe} · {item.bar_close_utc ? item.bar_close_utc.slice(0, 10) : "最新收盘"}
                              </div>
                            </td>
                            <td style={{ maxWidth: 320 }}>
                              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                                <span style={{ fontWeight: 560 }}>{item.strategy_title}</span>
                                <span className={`status-pill-nowrap ${stageMeta.pillClass}`} style={{ fontSize: 10.5, padding: "1px 7px" }}>
                                  {stageMeta.label}
                                </span>
                              </div>
                              <div
                                className="txt-muted"
                                style={{
                                  fontSize: 11.5,
                                  marginTop: 2,
                                  whiteSpace: "nowrap",
                                  overflow: "hidden",
                                  textOverflow: "ellipsis",
                                }}
                                title={item.rule_summary_zh}
                              >
                                {item.expiry_reason ? `过期原因：${item.expiry_reason} · ` : ""}
                                {item.rule_summary_zh}
                              </div>
                            </td>
                            <td className="tabular">
                              <div
                                className={
                                  item.stage === "TRIGGERED"
                                    ? "txt-up"
                                    : item.stage === "NEAR"
                                      ? "txt-warn"
                                      : item.stage === "EXPIRED"
                                        ? "txt-down"
                                        : "txt-secondary"
                                }
                                style={{ fontWeight: 580, fontSize: 12.5 }}
                              >
                                {proxLabel}
                              </div>
                              <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                                {typeof item.close_price === "number"
                                  ? `收 ${formatCurrencyValue(item.close_price, ccy, item.symbol)}`
                                  : "—"}
                                {typeof item.atr_14 === "number"
                                  ? ` · ATR ${formatCurrencyValue(item.atr_14, ccy, item.symbol)}`
                                  : ""}
                              </div>
                            </td>
                            <td className="num tabular">
                              <div className="a09-plan-lines">
                                <span style={{ fontWeight: 580 }}>
                                  入 {formatCurrencyValue(item.entry_price, ccy, item.symbol)}
                                  {typeof item.risk_reward_ratio === "number"
                                    ? ` · ${item.risk_reward_ratio.toFixed(1)}R`
                                    : ""}
                                </span>
                                <span className="a09-plan-sub">
                                  损 {formatCurrencyValue(item.stop_loss_price, ccy, item.symbol)} / 盈{" "}
                                  {formatCurrencyValue(item.take_profit_price, ccy, item.symbol)}
                                </span>
                              </div>
                            </td>
                            <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                              <button
                                type="button"
                                className="ghost-btn"
                                onClick={() => openSymbol(item.symbol, planQuery)}
                              >
                                研究与计划线 →
                              </button>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Dual-Track Scorecard (v2 Multi-Horizon vs Read-Only v1 Legacy 12-Bar) & Frozen Hypotheses */}
            <section className="surface-card" style={{ padding: "16px 20px" }}>
              <div className="section-head">
                <div>
                  <h2 className="section-title">
                    双轨记分卡与冻结判断
                    <span className="section-meta tabular">
                      · 方向判断 {directionalHypotheses.length} · 中性观察 {neutralHypotheses.length}
                    </span>
                  </h2>
                </div>
                <div className="hero2-toolbar-group">
                  <SegmentedControl<ScorecardTrackId>
                    ariaLabel="双轨记分卡轨道切换"
                    value={scorecardTrack}
                    onChange={setScorecardTrack}
                    options={[
                      { value: "v2_multi_h", label: "v2 多周期因果" },
                      { value: "v1_legacy_12bar", label: "v1 历史归档（只读）" },
                    ]}
                  />
                  <button
                    type="button"
                    className="btn btn-subtle"
                    onClick={() => setHypModalOpen(true)}
                  >
                    <Plus size={13} strokeWidth={1.8} />
                    记下当前判断
                  </button>
                </div>
              </div>

              {activeScorecardTrack ? (
                <>
                  <div className="scorecard-track-strip" aria-label="当前记分卡轨道统计">
                    <div className="scorecard-track-cell">
                      <div className="hero-kpi-lbl">统计轨道</div>
                      <div className="scorecard-track-val" style={{ fontSize: 13.5 }}>
                        {activeScorecardTrack.label_zh}
                      </div>
                      <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                        {activeScorecardTrack.read_only ? "历史只读归档 · 禁止混算" : "严格归因前向样本"}
                      </div>
                    </div>
                    <div className="scorecard-track-cell">
                      <div className="hero-kpi-lbl">已成熟样本数</div>
                      <div className="scorecard-track-val tabular">
                        {activeScorecardTrack.sample_count} 笔
                      </div>
                      <div className="txt-muted tabular" style={{ fontSize: 11, marginTop: 2 }}>
                        胜率公开门槛 ≥ {activeScorecardTrack.min_sample_threshold} 笔
                      </div>
                    </div>
                    <div className="scorecard-track-cell">
                      <div className="hero-kpi-lbl">客观胜率</div>
                      <div
                        className={`scorecard-track-val tabular ${
                          activeScorecardTrack.sample_sufficient ? "" : "txt-muted"
                        }`}
                      >
                        {formatScorecardWinRate(
                          activeScorecardTrack.sample_count,
                          activeScorecardTrack.win_rate_pct,
                          activeScorecardTrack.min_sample_threshold,
                        )}
                      </div>
                      <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                        {activeScorecardTrack.sample_sufficient ? "满足最小样本门槛" : "严禁小样本伪造胜率"}
                      </div>
                    </div>
                    <div className="scorecard-track-cell">
                      <div className="hero-kpi-lbl">平均净收益</div>
                      <div
                        className={`scorecard-track-val tabular ${
                          typeof activeScorecardTrack.avg_net_return_pct === "number"
                            ? activeScorecardTrack.avg_net_return_pct >= 0
                              ? "txt-up"
                              : "txt-down"
                            : "txt-muted"
                        }`}
                      >
                        {typeof activeScorecardTrack.avg_net_return_pct === "number"
                          ? `${activeScorecardTrack.avg_net_return_pct > 0 ? "+" : ""}${activeScorecardTrack.avg_net_return_pct.toFixed(2)}%`
                          : "—"}
                      </div>
                      <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                        已扣除真实撮合摩擦
                      </div>
                    </div>
                  </div>

                  <div className="scorecard-horizons-row">
                    {activeScorecardTrack.horizons.map((hz) => (
                      <span key={hz.horizon_label} className="scorecard-horizon-chip tabular">
                        <strong>{hz.horizon_label}</strong>
                        <span className="txt-muted">N={hz.sample_count}</span>
                        <span>
                          {formatScorecardWinRate(
                            hz.sample_count,
                            hz.win_rate_pct,
                            activeScorecardTrack.min_sample_threshold,
                          )}
                        </span>
                      </span>
                    ))}
                    <span className="txt-muted" style={{ fontSize: 11.5, marginLeft: "auto" }}>
                      {activeScorecardTrack.disclosure_zh}
                    </span>
                  </div>
                </>
              ) : null}

              <div className="clean-table-wrap">
                <table className="clean-table">
                  <thead>
                    <tr>
                      <th>记录日期</th>
                      <th>标的</th>
                      <th>方向</th>
                      <th className="num">锚定价</th>
                      <th>验证窗口 / 核查</th>
                      <th>冻结哈希</th>
                      <th>状态</th>
                      <th style={{ textAlign: "right" }}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {hypothesesQuery.isLoading ? (
                      <tr>
                        <td colSpan={8} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                          正在读取本机冻结判断记分卡…
                        </td>
                      </tr>
                    ) : hypotheses.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="txt-muted" style={{ textAlign: "center", padding: 22 }}>
                          暂无已冻结方向判断。可点击右上角「记下当前判断」建立不可篡改的客观假设快照。
                        </td>
                      </tr>
                    ) : (
                      [...directionalHypotheses, ...neutralHypotheses].map((hyp) => {
                        const st = hypothesisStatusZh(hyp.status);
                        const lastRun = hyp.check_runs[0];
                        return (
                          <tr key={hyp.id}>
                            <td className="tabular txt-muted">{hyp.created_at_utc.slice(0, 10)}</td>
                            <td style={{ fontWeight: 600 }}>{hyp.symbol}</td>
                            <td>
                              <span
                                className={`delta-pill ${
                                  hyp.direction === "BULL"
                                    ? "delta-up"
                                    : hyp.direction === "BEAR"
                                      ? "delta-down"
                                      : "delta-neutral"
                                }`}
                              >
                                {directionLabelZh(hyp.direction)}
                              </span>
                            </td>
                            <td className="num">
                              {formatCurrencyValue(hyp.anchor_price, currencyForMarket("US", hyp.symbol), hyp.symbol)}
                            </td>
                            <td className="txt-secondary tabular" style={{ fontSize: 12 }}>
                              {hyp.horizon_days} 天 · {hyp.check_runs.length} 次核查
                              {lastRun ? ` (${lastRun.outcome})` : ""}
                            </td>
                            <td>
                              <span className="hash-pill" title={hyp.frozen_judgment_hash}>
                                <Lock size={10} strokeWidth={1.8} />
                                {hyp.frozen_judgment_hash.slice(0, 10)}
                              </span>
                            </td>
                            <td>
                              <span className={`delta-pill ${st.pillClass}`}>{st.label}</span>
                            </td>
                            <td style={{ textAlign: "right" }}>
                              <button
                                type="button"
                                className="ghost-btn"
                                onClick={() => openSymbol(hyp.symbol)}
                              >
                                研究 →
                              </button>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        ) : null}

        {/* ============================================================
            TAB 2: 三账本组合
            ============================================================ */}
        {activeTab === "books" ? (
          <>
            <div className="hero2-toolbar">
              <SegmentedControl<BookSwitcherKey>
                ariaLabel="物理隔离三账本切换"
                value={activeBook}
                onChange={setActiveBook}
                options={[
                  {
                    value: "local_paper",
                    label: `本地模拟盘${
                      booksMap?.local_paper
                        ? ` (${formatCurrencyValue(booksMap.local_paper.equity)})`
                        : ""
                    }`,
                  },
                  {
                    value: "manual_imported",
                    label: `手工账本${
                      booksMap?.manual_imported
                        ? ` (${formatCurrencyValue(booksMap.manual_imported.equity)})`
                        : ""
                    }`,
                  },
                  {
                    value: "broker_readonly",
                    label: "券商只读 · 实盘已锁闭",
                  },
                ]}
              />

              <div className="hero2-toolbar-group">
                <span className="status-pill-nowrap status-pill-ok">
                  <Lock size={11} strokeWidth={1.9} />
                  实盘永久锁闭
                </span>
                <button
                  type="button"
                  className="btn btn-subtle"
                  onClick={() => setCsvModalOpen(true)}
                >
                  <Upload size={13} strokeWidth={1.8} />
                  CSV 幂等导入
                </button>
              </div>
            </div>

            <section className="surface-card" style={{ marginBottom: 22 }}>
              <div className="kpi-strip-4">
                <div>
                  <div className="hero-kpi-lbl">单账本总净值（不跨账本加总）</div>
                  <div className="hero-kpi-val">
                    {formatCurrencyValue(bookDetail?.equity)}
                  </div>
                </div>
                <div>
                  <div className="hero-kpi-lbl">可用现金</div>
                  <div className="hero-kpi-val">
                    {formatCurrencyValue(bookDetail?.cash)}
                  </div>
                </div>
                <div>
                  <div className="hero-kpi-lbl">持仓市值</div>
                  <div className="hero-kpi-val">
                    {formatCurrencyValue(bookDetail?.holdings_value)}
                  </div>
                </div>
                <div>
                  <div className="hero-kpi-lbl">当前持仓与归因</div>
                  <div className="hero-kpi-val tabular">
                    {bookDetail?.positions.length ?? 0} 笔
                  </div>
                  <div className="txt-muted" style={{ fontSize: 11.5, marginTop: 3 }}>
                    {formatAttributionZh(bookDetail?.attribution_state || "UNATTRIBUTED")}
                  </div>
                </div>
              </div>

              {bookDetailQuery.isLoading ? (
                <div className="txt-muted" style={{ padding: "14px 0", fontSize: 12.5 }}>
                  正在读取隔离账本持仓与现金明细…
                </div>
              ) : (bookDetail?.positions.length ?? 0) > 0 ? (
                <div className="clean-table-wrap">
                  <table className="clean-table">
                    <thead>
                      <tr>
                        <th>标的</th>
                        <th>行业</th>
                        <th className="num">持仓股数</th>
                        <th className="num">均价</th>
                        <th className="num">参考价</th>
                        <th className="num">市值</th>
                        <th className="num">权重</th>
                        <th>归因状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {bookDetail!.positions.map((pos, idx) => (
                        <tr
                          key={`${pos.symbol}-${pos.account_id ?? idx}`}
                          className="is-clickable"
                          onClick={() => openSymbol(pos.symbol)}
                        >
                          <td>
                            <strong>{pos.symbol}</strong>
                            <div className="txt-muted" style={{ fontSize: 11 }}>
                              {pos.strategy_id}
                            </div>
                          </td>
                          <td className="txt-secondary">{pos.sector || "Unknown"}</td>
                          <td className="num">{pos.quantity.toLocaleString("en-US", { maximumFractionDigits: 4 })}</td>
                          <td className="num">
                            {formatCurrencyValue(pos.avg_entry_price, pos.currency, pos.symbol)}
                          </td>
                          <td className="num">
                            {formatCurrencyValue(pos.mark_price, pos.currency, pos.symbol)}
                          </td>
                          <td className="num" style={{ fontWeight: 580 }}>
                            {formatCurrencyValue(pos.market_value, pos.currency, pos.symbol)}
                          </td>
                          <td className="num">{(pos.weight * 100).toFixed(1)}%</td>
                          <td>
                            <span
                              className={`delta-pill ${
                                pos.attribution_state === "ATTRIBUTED_STRICT"
                                  ? "delta-up"
                                  : pos.attribution_state === "ATTRIBUTED_DEVIATED"
                                    ? "delta-warn"
                                    : "delta-neutral"
                              }`}
                            >
                              {formatAttributionZh(pos.attribution_state)}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="txt-muted" style={{ padding: "12px 0", fontSize: 12.5 }}>
                  {activeBook === "broker_readonly"
                    ? "当前只读券商快照账本暂无持仓同步记录 · 所有实盘委托接口已在数据库级永久锁闭。"
                    : activeBook === "manual_imported"
                      ? "当前手工账本暂无持仓 · 可点击右上角「CSV 幂等导入」安全导入历史成交记录。"
                      : "当前本地模拟盘暂无在途持仓 · 可从证券研究「交易计划」发起本地模拟盘记录。"}
                </div>
              )}
            </section>

            {/* 45% Sector Concentration Monitor */}
            <section className="surface-card" style={{ marginBottom: 22 }}>
              <div className="section-head">
                <h3 className="section-title">行业集中度监控</h3>
                <span className="section-meta tabular">
                  单行业软阈值 {Math.round((bookDetail?.concentration_threshold ?? 0.45) * 100)}% 刻度
                </span>
              </div>

              {sectorRows.length > 0 ? (
                <>
                  {sectorRows.map((row) => (
                    <div key={row.sector} style={{ marginBottom: 14 }}>
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                        <span>{row.sector}</span>
                        <span
                          className={`tabular ${row.exceedsThreshold ? "txt-warn" : ""}`}
                          style={{ fontWeight: 600 }}
                        >
                          {row.weightPct.toFixed(1)}%{" "}
                          <span className="txt-muted" style={{ fontWeight: 400 }}>
                            / 阈值 45% · {formatCurrencyValue(row.marketValue)}
                          </span>
                        </span>
                      </div>
                      <div className="concentration-bar">
                        <div
                          className={`concentration-fill ${row.exceedsThreshold ? "is-warn" : ""}`}
                          style={{ width: `${Math.min(100, row.weightPct)}%` }}
                        />
                        <div
                          className="concentration-tick"
                          style={{ left: "45%" }}
                          title="单行业集中度软阈值 45%"
                        />
                      </div>
                    </div>
                  ))}
                  {(bookDetail?.concentration_warnings ?? []).map((w) => (
                    <div key={w.sector} className="audit-banner audit-banner-warn">
                      <AlertTriangle size={13} style={{ display: "inline", marginRight: 6 }} />
                      {w.message}
                    </div>
                  ))}
                </>
              ) : (
                <div className="txt-muted" style={{ fontSize: 12.5 }}>
                  当前账本暂无持仓，导入或记录持仓后自动启用 45% 行业集中度阈值监控。
                </div>
              )}
            </section>

            {/* Allocation Studio */}
            <section className="surface-card">
              <div className="section-head">
                <div>
                  <h3 className="section-title">组合再平衡与风险平价工坊</h3>
                  <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                    当前权重 → 目标权重优化 · 换手摩擦拖累由统一撮合模型核算 · 约束冲突如实提示不可行
                  </p>
                </div>
                <div className="hero2-toolbar-group">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={allocateMutation.isPending}
                    onClick={() => allocateMutation.mutate(undefined)}
                  >
                    <RefreshCw size={13} strokeWidth={1.8} />
                    {allocateMutation.isPending ? "优化求解中…" : "计算目标权重"}
                  </button>
                </div>
              </div>

              <div className="theme-row" style={{ paddingBottom: 10, marginBottom: 4 }}>
                {ALLOCATION_METHOD_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`chip ${allocMethod === opt.value ? "active" : ""}`}
                    title={opt.desc}
                    onClick={() => setAllocMethod(opt.value)}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="alloc-studio-controls">
                <div className="field alloc-field-full">
                  <label htmlFor="alloc-symbols">资产篮子（逗号分隔，读取本机 Parquet 日线）</label>
                  <input
                    id="alloc-symbols"
                    type="text"
                    value={allocSymbolsText}
                    onChange={(e) => setAllocSymbolsText(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="alloc-min">单标的最小权重</label>
                  <input
                    id="alloc-min"
                    type="number"
                    step={0.05}
                    min={0}
                    max={0.9}
                    value={allocMinWeight}
                    onChange={(e) => setAllocMinWeight(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="alloc-max">单标的最大权重</label>
                  <input
                    id="alloc-max"
                    type="number"
                    step={0.05}
                    min={0.05}
                    max={1}
                    value={allocMaxWeight}
                    onChange={(e) => setAllocMaxWeight(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="alloc-turnover">单边换手上限（留空不限）</label>
                  <input
                    id="alloc-turnover"
                    type="number"
                    step={0.05}
                    min={0.01}
                    max={1}
                    placeholder="如 0.30"
                    value={allocMaxTurnover}
                    onChange={(e) => setAllocMaxTurnover(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="alloc-notional">名义规模 (USD)</label>
                  <input
                    id="alloc-notional"
                    type="number"
                    step={5000}
                    min={1000}
                    value={allocNotional}
                    onChange={(e) => setAllocNotional(e.target.value)}
                  />
                </div>
              </div>

              {allocResult ? (
                allocResult.status === "INFEASIBLE" ? (
                  <div className="audit-banner audit-banner-err" role="status">
                    <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                      <AlertTriangle size={14} strokeWidth={1.9} />
                      <span>约束条件不可行（严禁静默降级至等权）</span>
                    </div>
                    <p style={{ margin: "6px 0 0", fontSize: 12.5 }}>
                      {allocResult.infeasibility_reason || "请检查上下限权重与本地历史日线重叠长度。"}
                    </p>
                  </div>
                ) : (
                  <div style={{ marginTop: 14 }}>
                    <div className="kpi-strip-4" style={{ marginBottom: 14, paddingBottom: 14 }}>
                      <div>
                        <div className="hero-kpi-lbl">求解方法 / 引擎</div>
                        <div className="hero-kpi-val" style={{ fontSize: 16 }}>
                          {formatAllocMethodLabelZh(allocResult.method)}
                        </div>
                        <div className="txt-muted" style={{ fontSize: 11, marginTop: 2 }}>
                          {formatAllocEngineZh(allocResult.engine)}
                        </div>
                      </div>
                      <div>
                        <div className="hero-kpi-lbl">预期年化波动率</div>
                        <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                          {typeof allocResult.expected_annual_vol === "number"
                            ? `${(allocResult.expected_annual_vol * 100).toFixed(2)}%`
                            : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="hero-kpi-lbl">预期 95% CVaR</div>
                        <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                          {typeof allocResult.expected_cvar_95 === "number"
                            ? `${(allocResult.expected_cvar_95 * 100).toFixed(2)}%`
                            : "—"}
                        </div>
                      </div>
                      <div>
                        <div className="hero-kpi-lbl">再平衡摩擦拖累</div>
                        <div className="hero-kpi-val" style={{ fontSize: 20 }}>
                          {allocResult.estimated_cost_drag_bps.toFixed(1)} bps
                        </div>
                        <div className="txt-muted tabular" style={{ fontSize: 11 }}>
                          约{" "}
                          {formatCurrencyValue(
                            allocResult.estimated_cost_drag *
                              Math.max(1000, Number(allocNotional) || 100000),
                          )}{" "}
                          · 单边换手{" "}
                          {typeof allocResult.one_way_turnover === "number"
                            ? `${(allocResult.one_way_turnover * 100).toFixed(1)}%`
                            : "—"}
                        </div>
                      </div>
                    </div>

                    <div>
                      {Object.entries(allocResult.weights)
                        .sort((a, b) => b[1] - a[1])
                        .map(([sym, targetW]) => {
                          const curW = allocResult.current_weights?.[sym] ?? 0;
                          const deltaW = allocResult.deltas?.[sym] ?? targetW - curW;
                          return (
                            <div key={sym} className="alloc-bar-row">
                              <div className="alloc-bar-head">
                                <strong>{sym}</strong>
                                <span className="tabular">
                                  <span className="txt-muted">{(curW * 100).toFixed(1)}%</span>
                                  {" → "}
                                  <strong>{(targetW * 100).toFixed(1)}%</strong>{" "}
                                  <span
                                    className={`delta-pill ${
                                      deltaW > 0.0005
                                        ? "delta-up"
                                        : deltaW < -0.0005
                                          ? "delta-down"
                                          : "delta-neutral"
                                    }`}
                                  >
                                    {deltaW >= 0 ? "+" : ""}
                                    {(deltaW * 100).toFixed(1)}%
                                  </span>
                                </span>
                              </div>
                              <div className="alloc-bar-track">
                                <div
                                  className="alloc-bar-target"
                                  style={{ width: `${Math.min(100, targetW * 100)}%` }}
                                />
                                {curW > 0 ? (
                                  <div
                                    className="alloc-bar-current-marker"
                                    style={{ left: `${Math.min(100, curW * 100)}%` }}
                                    title={`当前权重 ${(curW * 100).toFixed(1)}%`}
                                  />
                                ) : null}
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  </div>
                )
              ) : (
                <div className="txt-muted" style={{ fontSize: 12.5, paddingTop: 4 }}>
                  选择配置算法与单标的权重约束后，点击「计算目标权重」运行组合优化与换手成本核算。
                </div>
              )}
            </section>
          </>
        ) : null}

        {/* ============================================================
            TAB 3: 复盘与假设
            ============================================================ */}
        {activeTab === "journal" ? (
          <>
            <section className="surface-card" style={{ marginBottom: 24 }}>
              <div className="section-head">
                <div>
                  <h2 className="section-title">
                    交易复盘日志
                    <span className="section-meta tabular">· {journalEntries.length} 条</span>
                  </h2>
                  <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                    原始决策快照哈希只读冻结 · 事后反思备注独立保存且永不篡改历史判断
                  </p>
                </div>

                <div className="hero2-toolbar-group">
                  {(
                    [
                      { id: "all", label: "全部账本" },
                      { id: "local_paper", label: "本地模拟盘" },
                      { id: "manual_imported", label: "手工账本" },
                      { id: "broker_readonly", label: "券商只读" },
                    ] as const
                  ).map((b) => (
                    <button
                      key={b.id}
                      type="button"
                      className={`chip ${journalBookFilter === b.id ? "active" : ""}`}
                      onClick={() => setJournalBookFilter(b.id)}
                    >
                      {b.label}
                    </button>
                  ))}
                </div>
              </div>

              {journalQuery.isLoading ? (
                <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                  正在加载本地交易复盘日志…
                </div>
              ) : journalEntries.length === 0 ? (
                <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                  暂无交易复盘记录。导入手工 CSV 或在本地模拟盘记录成交后将在此展示不可篡改快照与一键回放入口。
                </div>
              ) : (
                journalEntries.map((entry) => {
                  const jd = getJournalDraft(entry);
                  const execPrice = entry.filled_avg_price ?? entry.reference_price;
                  return (
                    <div key={entry.entry_id} className="journal-item">
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 12,
                          flexWrap: "wrap",
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <strong>{entry.symbol}</strong>
                          <span
                            className={`delta-pill ${
                              entry.side === "BUY" ? "delta-up" : "delta-down"
                            }`}
                          >
                            {entry.side}
                          </span>
                          <span className="txt-muted tabular" style={{ fontSize: 12 }}>
                            {entry.quantity} 股 @ {formatCurrencyValue(execPrice, entry.currency, entry.symbol)} ·
                            费 {formatCurrencyValue(entry.fee, entry.currency, entry.symbol)} · {entry.book_type}
                          </span>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <span className="delta-pill delta-neutral">
                            {formatAttributionZh(entry.attribution_tag)}
                          </span>
                          <span className="hash-pill" title={`frozen_judgment_hash: ${entry.frozen_judgment_hash}`}>
                            <Lock size={10} strokeWidth={1.8} />
                            {entry.frozen_judgment_hash.slice(0, 10)}
                          </span>
                          <button
                            type="button"
                            className="ghost-btn"
                            onClick={() => navigate(entry.replay_jump_url)}
                          >
                            回放入场 K 线
                            <ArrowUpRight size={12} strokeWidth={1.8} />
                          </button>
                        </div>
                      </div>

                      <div className="frozen-note">
                        <strong>原始冻结快照（不可篡改）：</strong>
                        入场时间 {entry.entry_bar_timestamp_utc || "—"} · 状态 {entry.status} ·
                        归因 {formatAttributionZh(entry.attribution_tag)}
                      </div>

                      <div className="journal-edit-grid">
                        <div className="field">
                          <label htmlFor={`jn-reason-${entry.entry_id}`}>事后复盘原因</label>
                          <input
                            id={`jn-reason-${entry.entry_id}`}
                            type="text"
                            placeholder="记录当时触发与事后观察…"
                            value={jd.reason}
                            onChange={(e) =>
                              setJournalDrafts((prev) => ({
                                ...prev,
                                [entry.entry_id]: { ...jd, reason: e.target.value },
                              }))
                            }
                          />
                        </div>
                        <div className="field">
                          <label htmlFor={`jn-dev-${entry.entry_id}`}>计划偏差说明</label>
                          <input
                            id={`jn-dev-${entry.entry_id}`}
                            type="text"
                            placeholder="是否严格按止损/入场执行…"
                            value={jd.deviation}
                            onChange={(e) =>
                              setJournalDrafts((prev) => ({
                                ...prev,
                                [entry.entry_id]: { ...jd, deviation: e.target.value },
                              }))
                            }
                          />
                        </div>
                        <div className="field">
                          <label htmlFor={`jn-next-${entry.entry_id}`}>下一条待验规则</label>
                          <div style={{ display: "flex", gap: 6 }}>
                            <input
                              id={`jn-next-${entry.entry_id}`}
                              style={{ flex: 1 }}
                              type="text"
                              placeholder="沉淀到策略工坊的改进规则…"
                              value={jd.nextRule}
                              onChange={(e) =>
                                setJournalDrafts((prev) => ({
                                  ...prev,
                                  [entry.entry_id]: { ...jd, nextRule: e.target.value },
                                }))
                              }
                            />
                            <button
                              type="button"
                              className="btn btn-subtle"
                              disabled={journalNoteMutation.isPending}
                              onClick={() =>
                                journalNoteMutation.mutate({
                                  entryId: entry.entry_id,
                                  reason: jd.reason,
                                  deviation: jd.deviation,
                                  nextRule: jd.nextRule,
                                })
                              }
                            >
                              保存
                            </button>
                          </div>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </section>

            {/* 3-Table Investment Hypothesis Ledger */}
            <section className="surface-card">
              <div className="section-head">
                <div>
                  <h2 className="section-title">
                    三表投资假设台账
                    <span className="section-meta tabular">· {hypotheses.length} 条假设</span>
                  </h2>
                  <p className="txt-muted" style={{ margin: "3px 0 0", fontSize: 12 }}>
                    核心假设与客观证伪规则物理冻结 · 事后复盘写入独立附表且严格校验哈希不变
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => setHypModalOpen(true)}
                >
                  <Plus size={13} strokeWidth={1.9} />
                  新建客观假设
                </button>
              </div>

              {hypothesesQuery.isLoading ? (
                <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                  正在加载三表投资假设台账…
                </div>
              ) : hypotheses.length === 0 ? (
                <div className="txt-muted" style={{ padding: "16px 0", fontSize: 12.5 }}>
                  暂无投资假设。点击「新建客观假设」记下带结构化证伪条件的投资判断。
                </div>
              ) : (
                hypotheses.map((hyp) => {
                  const st = hypothesisStatusZh(hyp.status);
                  const pm = getPostmortemDraft(hyp);
                  return (
                    <div key={hyp.id} className="journal-item">
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: 10,
                          flexWrap: "wrap",
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <strong>{hyp.symbol}</strong>
                          <span className={`delta-pill ${st.pillClass}`}>{st.label}</span>
                          <span className="txt-muted tabular" style={{ fontSize: 12 }}>
                            {directionLabelZh(hyp.direction)} · 周期 {hyp.horizon_days} 天 · 锚定价{" "}
                            {formatCurrencyValue(hyp.anchor_price, currencyForMarket("US", hyp.symbol), hyp.symbol)}
                          </span>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <span className="hash-pill" title={hyp.frozen_judgment_hash}>
                            <Lock size={10} strokeWidth={1.8} />
                            {hyp.frozen_judgment_hash.slice(0, 10)}
                          </span>
                          <button
                            type="button"
                            className="ghost-btn"
                            onClick={() => openSymbol(hyp.symbol)}
                          >
                            研究 →
                          </button>
                        </div>
                      </div>

                      <div className="frozen-note">
                        <div>
                          <strong>冻结核心假设：</strong>
                          {hyp.thesis_text}
                        </div>
                        <div className="txt-muted" style={{ marginTop: 4, fontSize: 11.5 }}>
                          <strong>客观证伪规则：</strong>
                          {hyp.invalidation_rules
                            .map((r) => `${String(r.type || "RULE")}${r.threshold !== undefined ? ` (${r.threshold})` : ""}`)
                            .join(" · ") || "—"}
                        </div>
                      </div>

                      <div
                        style={{
                          display: "grid",
                          gridTemplateColumns: "200px minmax(0, 1fr) auto",
                          gap: 8,
                          marginTop: 10,
                          alignItems: "end",
                        }}
                      >
                        <div className="field">
                          <label htmlFor={`pm-attr-${hyp.id}`}>复盘归因标签</label>
                          <select
                            id={`pm-attr-${hyp.id}`}
                            value={pm.attribution}
                            onChange={(e) =>
                              setPostmortemDrafts((prev) => ({
                                ...prev,
                                [hyp.id]: { ...pm, attribution: e.target.value },
                              }))
                            }
                          >
                            {POSTMORTEM_ATTRIBUTION_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="field">
                          <label htmlFor={`pm-note-${hyp.id}`}>事后复盘结论（独立附表）</label>
                          <input
                            id={`pm-note-${hyp.id}`}
                            type="text"
                            placeholder="记录假设兑现或证伪后的客观复盘…"
                            value={pm.note}
                            onChange={(e) =>
                              setPostmortemDrafts((prev) => ({
                                ...prev,
                                [hyp.id]: { ...pm, note: e.target.value },
                              }))
                            }
                          />
                        </div>

                        <button
                          type="button"
                          className="btn btn-subtle"
                          disabled={postmortemMutation.isPending || !pm.note.trim()}
                          onClick={() =>
                            postmortemMutation.mutate({
                              id: hyp.id,
                              noteText: pm.note.trim(),
                              attributionTag: pm.attribution,
                            })
                          }
                        >
                          保存复盘
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </section>
          </>
        ) : null}
      </div>

      {/* Centered Idempotent CSV Import Modal */}
      {csvModalOpen ? (
        <div
          className="modal-overlay is-open"
          role="dialog"
          aria-modal="true"
          aria-label="手工账本 CSV 幂等导入"
          onClick={(e) => {
            if (e.target === e.currentTarget) setCsvModalOpen(false);
          }}
        >
          <div className="modal-dialog hero2-modal-wide">
            <div className="section-head" style={{ marginBottom: 12 }}>
              <div>
                <h2 className="sheet-title">手工账本 CSV 幂等导入</h2>
                <p className="sheet-subtitle">
                  严格写入手工导入账本 · 按成交明细 SHA-256 去重 · 绝不混入本地模拟盘
                </p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="关闭导入弹窗"
                onClick={() => setCsvModalOpen(false)}
              >
                <X size={16} strokeWidth={1.6} />
              </button>
            </div>

            <div className="field-grid" style={{ marginBottom: 12 }}>
              <div className="field">
                <label htmlFor="csv-ccy">默认币种</label>
                <select
                  id="csv-ccy"
                  value={csvCurrency}
                  onChange={(e) => setCsvCurrency(e.target.value)}
                >
                  <option value="USD">USD ($)</option>
                  <option value="HKD">HKD (HK$)</option>
                  <option value="CNY">CNY (¥)</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="csv-cash">初始现金基数（可选）</label>
                <input
                  id="csv-cash"
                  type="number"
                  min={0}
                  value={csvInitialCash}
                  onChange={(e) => setCsvInitialCash(e.target.value)}
                />
              </div>
            </div>

            <div className="field" style={{ marginBottom: 12 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <label htmlFor="csv-content">成交 CSV 内容</label>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => setCsvText(SAMPLE_MANUAL_CSV)}
                >
                  填充示例 CSV
                </button>
              </div>
              <textarea
                id="csv-content"
                className="csv-textarea"
                value={csvText}
                onChange={(e) => setCsvText(e.target.value)}
              />
            </div>

            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
              <span className="txt-muted" style={{ fontSize: 11.5 }}>
                重复提交相同 CSV 将自动幂等拦截（0 条重复写入）
              </span>
              <button
                type="button"
                className="btn btn-primary"
                disabled={csvMutation.isPending || !csvText.trim()}
                onClick={() => csvMutation.mutate()}
              >
                {csvMutation.isPending ? "导入核算中…" : "提交幂等导入"}
              </button>
            </div>

            {csvMutation.data ? (
              <div className="audit-banner audit-banner-ok" style={{ marginTop: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                  <ShieldCheck size={14} strokeWidth={1.8} />
                  <span>
                    处理 {csvMutation.data.data.total_processed} 行 · 新增入账{" "}
                    {csvMutation.data.data.imported_count} 笔 · 幂等去重{" "}
                    {csvMutation.data.data.deduped_count} 笔
                  </span>
                </div>
                {csvMutation.data.data.errors.length > 0 ? (
                  <ul className="audit-issue-list">
                    {csvMutation.data.data.errors.map((errItem) => (
                      <li key={errItem.row}>
                        第 {errItem.row} 行：{errItem.message}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Centered New Hypothesis Modal */}
      {hypModalOpen ? (
        <div
          className="modal-overlay is-open"
          role="dialog"
          aria-modal="true"
          aria-label="新建客观投资假设"
          onClick={(e) => {
            if (e.target === e.currentTarget) setHypModalOpen(false);
          }}
        >
          <div className="modal-dialog">
            <div className="section-head" style={{ marginBottom: 14 }}>
              <div>
                <h2 className="sheet-title">记下客观投资假设</h2>
                <p className="sheet-subtitle">
                  提交后立即生成 SHA-256 冻结哈希 · 仅接受客观价格/结构/财报证伪条件
                </p>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="关闭新建假设弹窗"
                onClick={() => setHypModalOpen(false)}
              >
                <X size={16} strokeWidth={1.6} />
              </button>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="hyp-sym">标的</label>
                  <input
                    id="hyp-sym"
                    type="text"
                    value={newHypSymbol}
                    onChange={(e) => setNewHypSymbol(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="field">
                  <label htmlFor="hyp-dir">方向判断</label>
                  <select
                    id="hyp-dir"
                    value={newHypDir}
                    onChange={(e) => setNewHypDir(e.target.value as "BULL" | "BEAR" | "WATCH")}
                  >
                    <option value="BULL">看多 (BULL)</option>
                    <option value="BEAR">看空 (BEAR)</option>
                    <option value="WATCH">中性观察 (WATCH)</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="hyp-anchor">锚定参考价</label>
                  <input
                    id="hyp-anchor"
                    type="number"
                    step={0.1}
                    value={newHypAnchor}
                    onChange={(e) => setNewHypAnchor(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="hyp-horizon">验证窗口（自然日）</label>
                  <input
                    id="hyp-horizon"
                    type="number"
                    min={1}
                    max={365}
                    value={newHypHorizon}
                    onChange={(e) => setNewHypHorizon(e.target.value)}
                  />
                </div>
              </div>

              <div className="field">
                <label htmlFor="hyp-thesis">核心研究论点（提交后只读冻结）</label>
                <textarea
                  id="hyp-thesis"
                  rows={3}
                  placeholder="例如：上行常态体制下站稳 Wilder EMA20，放量突破前 20 日结构高点…"
                  value={newHypThesis}
                  onChange={(e) => setNewHypThesis(e.target.value)}
                />
              </div>

              <div className="field-grid">
                <div className="field">
                  <label htmlFor="hyp-rule">客观证伪规则类型</label>
                  <select
                    id="hyp-rule"
                    value={newHypRuleType}
                    onChange={(e) => setNewHypRuleType(e.target.value)}
                  >
                    {INVALIDATION_RULE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>
                {INVALIDATION_RULE_OPTIONS.find((r) => r.value === newHypRuleType)?.needsThreshold ? (
                  <div className="field">
                    <label htmlFor="hyp-threshold">证伪数值阈值</label>
                    <input
                      id="hyp-threshold"
                      type="number"
                      step={0.1}
                      value={newHypThreshold}
                      onChange={(e) => setNewHypThreshold(e.target.value)}
                    />
                  </div>
                ) : null}
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
                <button type="button" className="btn btn-subtle" onClick={() => setHypModalOpen(false)}>
                  取消
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={createHypMutation.isPending || !newHypThesis.trim() || !newHypSymbol.trim()}
                  onClick={() => createHypMutation.mutate()}
                >
                  {createHypMutation.isPending ? "写入冻结中…" : "记下并冻结哈希"}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
};

export default PortfolioPage;
