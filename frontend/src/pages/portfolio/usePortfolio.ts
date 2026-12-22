import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
  type V2DualTrackScorecardTrack,
  type V2HypothesisRecord,
  type V2PortfolioAllocateResponse,
  type V2TradeJournalEntry,
} from "@/lib/apiV2";
import { useRouter, type PortfolioSubTab } from "@/lib/router";
import { useWorkbench } from "@/lib/workbenchContext";
import {
  type BookSwitcherKey,
  type A09StageFilter,
  type ScorecardTrackId,
  type AllocMethod,
  formatAllocMethodLabelZh,
  INVALIDATION_RULE_OPTIONS,
  SAMPLE_MANUAL_CSV,
  computeSectorConcentration,
} from "./portfolioModel";

export function usePortfolio() {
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

  return {
    activeTab,
    openWorkspace,
    booksQuery,
    csvModalOpen,
    hypModalOpen,
    opportunities: {
      openSymbol,
      a09StageFilter,
      setA09StageFilter,
      scorecardTrack,
      setScorecardTrack,
      setHypModalOpen,
      a09Query,
      hypothesesQuery,
      a09Data,
      allA09Opportunities,
      a09StageCounts,
      filteredA09,
      activeScorecardTrack,
      hypotheses,
      directionalHypotheses,
      neutralHypotheses,
    },
    books: {
      openSymbol,
      activeBook,
      setActiveBook,
      setCsvModalOpen,
      bookDetailQuery,
      bookDetail,
      booksMap,
      sectorRows,
    },
    allocation: {
      allocMethod,
      setAllocMethod,
      allocSymbolsText,
      setAllocSymbolsText,
      allocMinWeight,
      setAllocMinWeight,
      allocMaxWeight,
      setAllocMaxWeight,
      allocMaxTurnover,
      setAllocMaxTurnover,
      allocNotional,
      setAllocNotional,
      allocResult,
      allocateMutation,
    },
    journal: {
      navigate,
      openSymbol,
      journalBookFilter,
      setJournalBookFilter,
      setJournalDrafts,
      setPostmortemDrafts,
      setHypModalOpen,
      hypothesesQuery,
      journalQuery,
      journalNoteMutation,
      postmortemMutation,
      hypotheses,
      journalEntries,
      getJournalDraft,
      getPostmortemDraft,
    },
    csv: {
      setCsvModalOpen,
      csvText,
      setCsvText,
      csvCurrency,
      setCsvCurrency,
      csvInitialCash,
      setCsvInitialCash,
      csvMutation,
    },
    hypothesis: {
      setHypModalOpen,
      newHypSymbol,
      setNewHypSymbol,
      newHypDir,
      setNewHypDir,
      newHypThesis,
      setNewHypThesis,
      newHypRuleType,
      setNewHypRuleType,
      newHypThreshold,
      setNewHypThreshold,
      newHypAnchor,
      setNewHypAnchor,
      newHypHorizon,
      setNewHypHorizon,
      createHypMutation,
    },
  };
}

export type Portfolio = ReturnType<typeof usePortfolio>;
