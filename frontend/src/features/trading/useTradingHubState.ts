"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  ApiError,
  cancelExecutionOrder,
  confirmExecutionOrder,
  createBrokerAccount,
  deleteBrokerAccount,
  fetchBrokerAccounts,
  fetchEngineDeployments,
  fetchEngineDeviationAudit,
  fetchExecutionOrders,
  fetchProtectionsStatus,
  fetchQuote,
  fetchStrategyPositions,
  fetchTradingPortfolioOverview,
  reconcileExecutionOrders,
  submitOrderIntent,
  syncBrokerAccount,
  testBrokerAccount,
  toggleKillSwitch,
  unlockLiveAutoTrading,
  updateBrokerAccount,
  updateRiskPolicy,
  type AggregatedPortfolioResponse,
  type BrokerAccountItem,
  type BrokerCatalogItem,
  type EngineDeploymentItem,
  type EngineDeviationOwnershipAuditResponse,
  type ExecutionOrderItem,
  type ProtectionsStatusResponse,
  type RiskEvaluationData,
  type RiskPolicyData,
  type StrategyPositionRow,
  type TradeLawsEvaluationResponse,
} from "@/lib/api";
import { inferCurrencyFromSymbol, normalizeSymbolInput } from "@/lib/format";
import { useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import { resolveTradingWriteCapabilities } from "@/lib/tradingWritePolicy";
import { useViewer } from "@/lib/viewer";
import { fmtMoney } from "@/components/ui";
import { TRADING_MODE_META } from "./TradingVisitorHub";
import type { BotPrefillDraft } from "@/components/TradingBotsPanel";
import {
  VALID_TABS,
  orderStatusMeta,
  type TradingConfirm,
  type TradingTab,
} from "./tradingHelpers";

const MODE_META = TRADING_MODE_META;

export function useTradingHubState() {
  const searchParams = useSearchParams();
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();
  const { ready, canAccessPrivate, runtimeMode } = useViewer();
  const writeCaps = useMemo(() => resolveTradingWriteCapabilities(runtimeMode), [runtimeMode]);
  const submittingOrderRef = useRef(false);

  const rawTab = searchParams.get("tab") as TradingTab | null;
  const initialTab: TradingTab = rawTab && VALID_TABS.includes(rawTab) ? rawTab : "overview";

  const [tab, setTabState] = useState<TradingTab>(initialTab);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const [overview, setOverview] = useState<AggregatedPortfolioResponse | null>(null);
  const [catalog, setCatalog] = useState<BrokerCatalogItem[]>([]);
  const [orders, setOrders] = useState<ExecutionOrderItem[]>([]);
  const [strategyPositions, setStrategyPositions] = useState<StrategyPositionRow[]>([]);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [protections, setProtections] = useState<ProtectionsStatusResponse | null>(null);
  const [reconciling, setReconciling] = useState(false);

  const [showAddForm, setShowAddForm] = useState(false);
  const [newBroker, setNewBroker] = useState("okx");
  const [newName, setNewName] = useState("");
  const [newEnv, setNewEnv] = useState("TESTNET");
  const [newAccess, setNewAccess] = useState("READ_ONLY");
  const [newCreds, setNewCreds] = useState<Record<string, string>>({});
  const [newCfg, setNewCfg] = useState<Record<string, string>>({});
  const [creatingAcct, setCreatingAcct] = useState(false);
  const [busyAcctId, setBusyAcctId] = useState<number | null>(null);

  const [policyDraft, setPolicyDraft] = useState({
    max_risk_per_trade_pct: "1.5",
    max_position_pct: "20",
    max_gross_exposure_pct: "95",
    max_daily_loss_pct: "4",
    halve_drawdown_pct: "5",
    max_total_drawdown_pct: "10",
    max_adv_pct: "2",
    max_daily_orders: "15",
    pending_order_ttl_minutes: "60",
    require_stop_loss: true,
    symbol_whitelist: "",
  });
  const [savingPolicy, setSavingPolicy] = useState(false);
  const [showUnlockBox, setShowUnlockBox] = useState(false);
  const [unlockPhrase, setUnlockPhrase] = useState("");
  const [unlocking, setUnlocking] = useState(false);
  const [killReason, setKillReason] = useState("");
  const [togglingKill, setTogglingKill] = useState(false);
  const [killArmSeconds, setKillArmSeconds] = useState(0);

  const [orderForm, setOrderForm] = useState({
    account_id: "",
    symbol: "BTC-USDT",
    side: "BUY" as "BUY" | "SELL",
    order_type: "LIMIT" as "LIMIT" | "MARKET",
    quantity: "0.05",
    limit_price: "90000",
    stop_loss_price: "86000",
    take_profit_price: "98000",
    note: "",
  });
  const [fetchingOrderQuote, setFetchingOrderQuote] = useState(false);
  const [submittingOrder, setSubmittingOrder] = useState(false);
  const [lastOrderEval, setLastOrderEval] = useState<{
    order: ExecutionOrderItem;
    risk: RiskEvaluationData | null;
    laws?: TradeLawsEvaluationResponse | null;
  } | null>(null);
  const [enforceTradeLaws, setEnforceTradeLaws] = useState(false);
  const [latestLawsEval, setLatestLawsEval] = useState<TradeLawsEvaluationResponse | null>(null);
  const [orderErr, setOrderErr] = useState<string | null>(null);
  const [expandedOrderId, setExpandedOrderId] = useState<number | null>(null);
  const [busyOrderId, setBusyOrderId] = useState<number | null>(null);

  const [botPrefill, setBotPrefill] = useState<BotPrefillDraft | null>(null);
  const [confirmState, setConfirmState] = useState<TradingConfirm | null>(null);
  const [engineDeps, setEngineDeps] = useState<EngineDeploymentItem[]>([]);
  const [engineAudit, setEngineAudit] = useState<EngineDeviationOwnershipAuditResponse | null>(null);

  const lastPushedTabRef = useRef<TradingTab | null>(null);

  useEffect(() => {
    if (lastPushedTabRef.current && rawTab === lastPushedTabRef.current) {
      lastPushedTabRef.current = null;
      return;
    }
    if (rawTab && VALID_TABS.includes(rawTab)) {
      setTabState(rawTab);
    } else if (!rawTab && lastPushedTabRef.current === null) {
      setTabState("overview");
    }
  }, [rawTab]);

  const setTab = useCallback((next: TradingTab) => {
    lastPushedTabRef.current = next;
    setTabState(next);
    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      qs.set("tab", next);
      window.history.replaceState(window.history.state, "", `/trading?${qs.toString()}`);
    }
  }, []);

  useEffect(() => {
    if (killArmSeconds <= 0) return;
    const id = window.setTimeout(() => setKillArmSeconds((s) => Math.max(0, s - 1)), 1000);
    return () => window.clearTimeout(id);
  }, [killArmSeconds]);

  const loadAll = useCallback(async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    setError(null);
    try {
      const [ov, acctsRes, ordRes, protRes, stratPosRes, depsRes, auditRes] = await Promise.all([
        fetchTradingPortfolioOverview(),
        fetchBrokerAccounts(),
        fetchExecutionOrders({ limit: 80 }),
        fetchProtectionsStatus().catch(() => null),
        fetchStrategyPositions().catch(() => ({ count: 0, items: [] as StrategyPositionRow[] })),
        fetchEngineDeployments().catch(() => null),
        fetchEngineDeviationAudit().catch(() => null),
      ]);
      setOverview(ov);
      setCatalog(acctsRes.catalog || []);
      setOrders(ordRes.orders || []);
      setStrategyPositions(stratPosRes.items || []);
      setPendingCount(ordRes.pending_confirm_count || 0);
      if (protRes) setProtections(protRes);
      if (depsRes) setEngineDeps(depsRes.items || []);
      if (auditRes) setEngineAudit(auditRes);

      if (ov.risk_policy) {
        const p = ov.risk_policy;
        setPolicyDraft({
          max_risk_per_trade_pct: String(p.max_risk_per_trade_pct),
          max_position_pct: String(p.max_position_pct),
          max_gross_exposure_pct: String(p.max_gross_exposure_pct ?? 95),
          max_daily_loss_pct: String(p.max_daily_loss_pct),
          halve_drawdown_pct: String(p.halve_drawdown_pct ?? 5),
          max_total_drawdown_pct: String(p.max_total_drawdown_pct),
          max_adv_pct: String(p.max_adv_pct ?? 2),
          max_daily_orders: String(p.max_daily_orders),
          pending_order_ttl_minutes: String(p.pending_order_ttl_minutes ?? 60),
          require_stop_loss: p.require_stop_loss,
          symbol_whitelist: (p.symbol_whitelist || []).join(", "),
        });
      }
      setOrderForm((prev) => {
        if (!ov.accounts.length) return prev;
        if (writeCaps.isLocalResearchMode) {
          const current = ov.accounts.find((a) => String(a.id) === prev.account_id);
          if (current && writeCaps.canTradeAccount(current)) return prev;
          const paperAcct = ov.accounts.find((a) => writeCaps.canTradeAccount(a));
          return paperAcct ? { ...prev, account_id: String(paperAcct.id) } : prev;
        }
        if (prev.account_id) return prev;
        const firstTradable = ov.accounts.find((a) => a.access_mode !== "READ_ONLY") || ov.accounts[0];
        return { ...prev, account_id: String(firstTradable.id) };
      });
    } catch (e) {
      setError((e as ApiError).message || "加载交易中心数据失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [writeCaps]);

  useEffect(() => {
    if (!ready || !canAccessPrivate) return;
    void loadAll(false);
  }, [ready, canAccessPrivate, loadAll]);

  const handleGlobalRefresh = async () => {
    setRefreshSignal((s) => s + 1);
    await loadAll(true);
    toast({ tone: "success", title: "交易总览与当前面板已刷新" });
  };

  const policy: RiskPolicyData | null = overview?.risk_policy ?? null;
  const accounts: BrokerAccountItem[] = useMemo(() => overview?.accounts ?? [], [overview]);
  const pendingOrders = useMemo(
    () => orders.filter((o) => o.status === "PENDING_CONFIRM"),
    [orders],
  );
  const selectedCatalog = useMemo(
    () => catalog.find((c) => c.broker === newBroker) || null,
    [catalog, newBroker],
  );
  const selectedOrderAccount = useMemo(
    () => accounts.find((a) => String(a.id) === orderForm.account_id) || null,
    [accounts, orderForm.account_id],
  );

  const orderPreview = useMemo(() => {
    const qty = Number(orderForm.quantity);
    const refPx = Number(orderForm.limit_price);
    const slPx = Number(orderForm.stop_loss_price);
    const ccy = inferCurrencyFromSymbol(orderForm.symbol);
    const notional = Number.isFinite(qty) && qty > 0 && Number.isFinite(refPx) && refPx > 0 ? qty * refPx : null;
    const stopLossAmt =
      notional !== null && Number.isFinite(slPx) && slPx > 0 ? Math.abs(refPx - slPx) * qty : null;
    const acctEquity = selectedOrderAccount?.latest_snapshot?.total_equity ?? null;
    const riskPct =
      stopLossAmt !== null && acctEquity && acctEquity > 0 ? (stopLossAmt / acctEquity) * 100 : null;
    return { ccy, notional, stopLossAmt, riskPct };
  }, [orderForm.quantity, orderForm.limit_price, orderForm.stop_loss_price, orderForm.symbol, selectedOrderAccount]);

  const handleBrokerSelect = (brokerId: string) => {
    setNewBroker(brokerId);
    const meta = catalog.find((c) => c.broker === brokerId);
    setNewEnv(meta?.environments[0] || "TESTNET");
    setNewAccess("READ_ONLY");
    setNewCreds({});
    setNewCfg({});
  };

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setCreatingAcct(true);
    try {
      const res = await createBrokerAccount({
        name: newName.trim() || `${selectedCatalog?.name || newBroker} (${newEnv})`,
        broker: newBroker,
        environment: newEnv,
        access_mode: newAccess,
        credentials: newCreds,
        config: newCfg,
      });
      toast({
        tone: "success",
        title: `已安全加密保存账户「${res.account.name}」`,
        description: "可点击「测试连通」校验 API 权限。",
      });
      setShowAddForm(false);
      setNewName("");
      setNewCreds({});
      setNewCfg({});
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "创建账户失败", description: (err as ApiError).message });
    } finally {
      setCreatingAcct(false);
    }
  };

  const handleTestAccount = async (acct: BrokerAccountItem) => {
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setBusyAcctId(acct.id);
    try {
      const res = await testBrokerAccount(acct.id);
      toast({
        tone: res.ok ? "success" : "danger",
        title: `${acct.name}：${res.ok ? "连通正常" : "连通失败"}（${res.latency_ms}ms）`,
        description: res.message,
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "连通测试失败", description: (err as ApiError).message });
    } finally {
      setBusyAcctId(null);
    }
  };

  const handleSyncAccount = async (acct: BrokerAccountItem) => {
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setBusyAcctId(acct.id);
    try {
      const res = await syncBrokerAccount(acct.id);
      toast({
        tone: "success",
        title: `已同步「${acct.name}」资产快照`,
        description: `净值 ${fmtMoney(res.snapshot.total_equity, 2, res.snapshot.base_currency)} · 持仓 ${res.snapshot.positions.length} 项`,
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "资产同步失败", description: (err as ApiError).message });
    } finally {
      setBusyAcctId(null);
    }
  };

  const executeToggleAccountAccess = async (acct: BrokerAccountItem) => {
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setBusyAcctId(acct.id);
    setConfirmState(null);
    const nextMode = acct.access_mode === "READ_ONLY" ? "TRADE_ENABLED" : "READ_ONLY";
    try {
      await updateBrokerAccount(acct.id, { access_mode: nextMode });
      toast({
        tone: "info",
        title: `「${acct.name}」已切换为${nextMode === "READ_ONLY" ? "仅只读同步" : "可交易"}`,
        description: nextMode === "TRADE_ENABLED" ? "仍受全局三档安全模式与硬风控闸门约束。" : undefined,
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "更新权限失败", description: (err as ApiError).message });
    } finally {
      setBusyAcctId(null);
    }
  };

  const handleToggleAccountAccess = (acct: BrokerAccountItem) => {
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    if (acct.environment === "LIVE" && acct.access_mode === "READ_ONLY") {
      setConfirmState({ kind: "enable_live_account", acct });
      return;
    }
    void executeToggleAccountAccess(acct);
  };

  const executeDeleteAccount = async (acct: BrokerAccountItem) => {
    if (!writeCaps.canMutateAccounts) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setBusyAcctId(acct.id);
    setConfirmState(null);
    try {
      await deleteBrokerAccount(acct.id);
      toast({ tone: "warn", title: `已移除账户「${acct.name}」及其加密凭证` });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "删除账户失败", description: (err as ApiError).message });
    } finally {
      setBusyAcctId(null);
    }
  };

  const executeModeSwitch = async (nextMode: string) => {
    if (!writeCaps.canMutateRiskPolicy) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setSavingPolicy(true);
    setConfirmState(null);
    try {
      await updateRiskPolicy({ execution_mode: nextMode });
      setShowUnlockBox(false);
      toast({
        tone: nextMode === "LIVE_AUTO" ? "warn" : "success",
        title: `执行模式已切换：${MODE_META[nextMode]?.short || nextMode}`,
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "切换执行模式失败", description: (err as ApiError).message });
    } finally {
      setSavingPolicy(false);
    }
  };

  const handleModeClick = (nextMode: string) => {
    if (!writeCaps.canMutateRiskPolicy) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    if (nextMode === policy?.execution_mode) return;
    if (nextMode === "LIVE_AUTO") {
      if (!policy?.live_unlocked) {
        setShowUnlockBox(true);
        toast({
          tone: "warn",
          title: "需输入确认短语解锁实盘全自动",
          description: "请在下方输入 ENABLE LIVE AUTO 完成首次解锁。",
        });
        return;
      }
      setConfirmState({ kind: "switch_live_auto" });
      return;
    }
    executeModeSwitch(nextMode);
  };

  const handleUnlockLive = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writeCaps.canUnlockLive) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setUnlocking(true);
    try {
      await unlockLiveAutoTrading(unlockPhrase);
      setUnlockPhrase("");
      setShowUnlockBox(false);
      toast({
        tone: "warn",
        title: "已切换至「受控全自动实盘」",
        description: "所有实盘单仍强制经过硬风控闸门与 Kill-Switch 保护。",
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "解锁失败", description: (err as ApiError).message });
    } finally {
      setUnlocking(false);
    }
  };

  const handleSavePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writeCaps.canMutateRiskPolicy) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setSavingPolicy(true);
    try {
      await updateRiskPolicy({
        max_risk_per_trade_pct: Number(policyDraft.max_risk_per_trade_pct),
        max_position_pct: Number(policyDraft.max_position_pct),
        max_gross_exposure_pct: Number(policyDraft.max_gross_exposure_pct),
        max_daily_loss_pct: Number(policyDraft.max_daily_loss_pct),
        halve_drawdown_pct: Number(policyDraft.halve_drawdown_pct),
        max_total_drawdown_pct: Number(policyDraft.max_total_drawdown_pct),
        max_adv_pct: Number(policyDraft.max_adv_pct),
        max_daily_orders: Number(policyDraft.max_daily_orders),
        pending_order_ttl_minutes: Number(policyDraft.pending_order_ttl_minutes),
        require_stop_loss: policyDraft.require_stop_loss,
        symbol_whitelist: policyDraft.symbol_whitelist,
      });
      toast({ tone: "success", title: "硬风控参数已保存并实时生效" });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "保存风控参数失败", description: (err as ApiError).message });
    } finally {
      setSavingPolicy(false);
    }
  };

  const handleReconcileOrders = async () => {
    if (!writeCaps.canReconcileOrders) {
      toast({ tone: "warn", title: "本地研究模式已禁用", description: writeCaps.frozenAdminReasonZh });
      return;
    }
    setReconciling(true);
    try {
      const res = await reconcileExecutionOrders({ expire_pending: true });
      const errNote = res.errors.length > 0 ? `（部分异常：${res.errors[0]}）` : "";
      toast({
        tone: res.errors.length > 0 ? "warn" : "success",
        title: "订单对账与过期清理完成",
        description: `清理过期 ${res.expired_pending_count} 笔 · 核对已报单 ${res.checked_submitted_count} 笔（成交 ${res.reconciled_filled_count} · 撤单 ${res.reconciled_cancelled_count}）${errNote}`,
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "订单对账失败", description: (err as ApiError).message });
    } finally {
      setReconciling(false);
    }
  };

  const executeKillSwitch = async (activate: boolean) => {
    setTogglingKill(true);
    setKillArmSeconds(0);
    setConfirmState(null);
    try {
      const res = await toggleKillSwitch({
        active: activate,
        reason: activate
          ? killReason.trim() ||
            (writeCaps.killSwitchLocalPaperOnly
              ? "用户触发本地模拟盘急停（local_paper Kill-Switch）"
              : "用户触发一键急停（Kill-Switch）")
          : "",
        cancel_open_orders: true,
        scope: writeCaps.killSwitchLocalPaperOnly ? "local_paper" : undefined,
      });
      setKillReason("");
      toast({
        tone: activate ? "danger" : "success",
        title: writeCaps.killSwitchLocalPaperOnly
          ? activate
            ? "本地模拟盘急停已锁定（仅 local_paper）"
            : "本地模拟盘急停已解除"
          : activate
            ? "全局急停 Kill-Switch 已锁定"
            : "全局急停已人工解除",
        description: activate
          ? res.scope?.summary_zh ||
            res.scope?.scope_note_zh ||
            `已阻止一切新开仓，自动撤销 ${res.cancelled_orders} 笔在途/部分成交挂单${
              res.halted_bots ? `，暂停 ${res.halted_bots} 个机器人` : ""
            }（不自动市价清仓已有持仓）。`
          : "系统已恢复按当前安全模式运行。",
      });
      await loadAll(true);
    } catch (err) {
      toast({ tone: "danger", title: "操作 Kill-Switch 失败", description: (err as ApiError).message });
    } finally {
      setTogglingKill(false);
    }
  };

  const handleKillButtonClick = () => {
    if (policy?.kill_switch_active) {
      setConfirmState({ kind: "unlock_kill" });
      return;
    }
    if (killArmSeconds > 0) {
      executeKillSwitch(true);
    } else {
      setKillArmSeconds(5);
    }
  };

  const handleAutoQuoteOrder = async () => {
    const cleanSym = normalizeSymbolInput(orderForm.symbol);
    if (!cleanSym) return;
    setFetchingOrderQuote(true);
    setOrderErr(null);
    try {
      const q = await fetchQuote(cleanSym);
      if (q.price && Number.isFinite(q.price) && q.price > 0) {
        const px = q.price;
        const dec = px >= 100 ? 2 : px >= 1 ? 3 : 4;
        const sl = orderForm.side === "BUY" ? px * 0.95 : px * 1.05;
        const tp = orderForm.side === "BUY" ? px * 1.12 : px * 0.88;
        setOrderForm((prev) => ({
          ...prev,
          symbol: cleanSym,
          limit_price: px.toFixed(dec),
          stop_loss_price: sl.toFixed(dec),
          take_profit_price: tp.toFixed(dec),
        }));
        toast({ tone: "success", title: `已取 ${cleanSym} 现价并测算止损/止盈` });
      } else {
        toast({ tone: "warn", title: `暂未取得 ${cleanSym} 有效报价` });
      }
    } catch (err) {
      toast({ tone: "danger", title: "获取报价失败", description: (err as ApiError).message });
    } finally {
      setFetchingOrderQuote(false);
    }
  };

  const executeSubmitOrderIntent = async () => {
    if (submittingOrderRef.current) return;
    if (!writeCaps.canTradeAccount(selectedOrderAccount)) {
      toast({ tone: "warn", title: "本地研究模式已禁止非模拟盘下单", description: writeCaps.frozenNonPaperOrderReasonZh });
      return;
    }
    const cleanSym = normalizeSymbolInput(orderForm.symbol);
    if (!cleanSym) return;
    if (cleanSym !== orderForm.symbol) {
      setOrderForm((prev) => ({ ...prev, symbol: cleanSym }));
    }
    submittingOrderRef.current = true;
    setSubmittingOrder(true);
    setConfirmState(null);
    setOrderErr(null);
    setLastOrderEval(null);
    const isMarket = orderForm.order_type === "MARKET";
    const clientOrderId = `QP-UI-${Date.now().toString(36).toUpperCase()}-${Math.random().toString(36).slice(2, 8).toUpperCase()}`;
    try {
      const res = await submitOrderIntent({
        account_id: orderForm.account_id ? Number(orderForm.account_id) : undefined,
        client_order_id: clientOrderId,
        symbol: cleanSym,
        side: orderForm.side,
        order_type: orderForm.order_type,
        quantity: Number(orderForm.quantity),
        limit_price: isMarket ? null : orderForm.limit_price ? Number(orderForm.limit_price) : null,
        reference_price: null,
        stop_loss_price: orderForm.stop_loss_price ? Number(orderForm.stop_loss_price) : null,
        take_profit_price: orderForm.take_profit_price ? Number(orderForm.take_profit_price) : null,
        source: "MANUAL",
        note: orderForm.note.trim() || undefined,
        laws_result:
          enforceTradeLaws && latestLawsEval && latestLawsEval.symbol === cleanSym
            ? (latestLawsEval as unknown as Record<string, unknown>)
            : null,
        enforce_trade_laws: enforceTradeLaws,
      });
      setLastOrderEval({
        order: res.order,
        risk: res.risk_evaluation,
        laws: res.laws_evaluation ?? null,
      });
      if (res.laws_evaluation) {
        setLatestLawsEval(res.laws_evaluation);
      }
      const sm = orderStatusMeta(res.order.status);
      toast({
        tone: sm.tone === "positive" ? "success" : sm.tone === "negative" ? "danger" : "info",
        title: `委托校验完成：${sm.label}`,
        description:
          res.risk_evaluation?.summary || res.laws_evaluation?.summary || res.order.reject_reason || undefined,
      });
      await loadAll(true);
    } catch (err) {
      const msg = (err as ApiError).message || "提交委托意图失败";
      setOrderErr(msg);
      toast({ tone: "danger", title: "提交委托失败", description: msg });
    } finally {
      submittingOrderRef.current = false;
      setSubmittingOrder(false);
    }
  };

  const handleOrderFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (submittingOrderRef.current) return;
    if (!writeCaps.canTradeAccount(selectedOrderAccount)) {
      toast({ tone: "warn", title: "本地研究模式已禁止非模拟盘下单", description: writeCaps.frozenNonPaperOrderReasonZh });
      return;
    }
    if (selectedOrderAccount?.access_mode === "READ_ONLY") {
      toast({ tone: "warn", title: "该账户为只读模式", description: "请切换为可交易账户后再提交。" });
      return;
    }
    if (selectedOrderAccount?.environment === "LIVE") {
      setConfirmState({ kind: "submit_live_order" });
      return;
    }
    executeSubmitOrderIntent();
  };

  const executeConfirmOrder = async (ord: ExecutionOrderItem) => {
    if (!writeCaps.canTradeOrder(ord)) {
      toast({ tone: "warn", title: "本地研究模式已禁止确认非模拟盘委托", description: writeCaps.frozenNonPaperOrderReasonZh });
      return;
    }
    setBusyOrderId(ord.id);
    setConfirmState(null);
    setOrderErr(null);
    try {
      const res = await confirmExecutionOrder(ord.id);
      setLastOrderEval({ order: res.order, risk: res.risk_evaluation });
      toast({
        tone: "success",
        title: `已批准执行 ${ord.symbol}（${orderStatusMeta(res.order.status).label}）`,
      });
      await loadAll(true);
    } catch (err) {
      const msg = (err as ApiError).message || "确认委托失败";
      setOrderErr(msg);
      toast({ tone: "danger", title: "批准委托失败", description: msg });
    } finally {
      setBusyOrderId(null);
    }
  };

  const executeCancelOrder = async (ord: ExecutionOrderItem) => {
    if (!writeCaps.canTradeOrder(ord)) {
      toast({ tone: "warn", title: "本地研究模式已禁止撤销非模拟盘委托", description: writeCaps.frozenNonPaperOrderReasonZh });
      return;
    }
    setBusyOrderId(ord.id);
    setConfirmState(null);
    setOrderErr(null);
    try {
      await cancelExecutionOrder(ord.id);
      toast({ tone: "info", title: `已驳回撤销 ${ord.symbol} 待审委托` });
      await loadAll(true);
    } catch (err) {
      const msg = (err as ApiError).message || "撤销委托失败";
      setOrderErr(msg);
      toast({ tone: "danger", title: "撤销委托失败", description: msg });
    } finally {
      setBusyOrderId(null);
    }
  };

  const handlePromoteShadowToBot = useCallback(
    (draft: BotPrefillDraft) => {
      setBotPrefill(draft);
      setTab("bots");
    },
    [setTab],
  );

  const modeInfo = MODE_META[policy?.execution_mode || "READ_ONLY_PAPER"] || MODE_META.READ_ONLY_PAPER;
  const currencyTotals = Object.entries(overview?.totals_by_currency || {});

  return {
    ready,
    canAccessPrivate,
    runtimeMode,
    writeCaps,
    privacyMasked,
    rawTab,
    tab,
    setTab,
    loading,
    refreshing,
    refreshSignal,
    error,
    overview,
    catalog,
    orders,
    strategyPositions,
    pendingCount,
    protections,
    reconciling,
    showAddForm,
    setShowAddForm,
    newBroker,
    newName,
    setNewName,
    newEnv,
    setNewEnv,
    newAccess,
    setNewAccess,
    newCreds,
    setNewCreds,
    newCfg,
    setNewCfg,
    creatingAcct,
    busyAcctId,
    policyDraft,
    setPolicyDraft,
    savingPolicy,
    showUnlockBox,
    setShowUnlockBox,
    unlockPhrase,
    setUnlockPhrase,
    unlocking,
    killReason,
    setKillReason,
    togglingKill,
    killArmSeconds,
    setKillArmSeconds,
    orderForm,
    setOrderForm,
    fetchingOrderQuote,
    submittingOrder,
    lastOrderEval,
    enforceTradeLaws,
    setEnforceTradeLaws,
    latestLawsEval,
    setLatestLawsEval,
    orderErr,
    expandedOrderId,
    setExpandedOrderId,
    busyOrderId,
    botPrefill,
    setBotPrefill,
    confirmState,
    setConfirmState,
    engineDeps,
    engineAudit,
    policy,
    accounts,
    pendingOrders,
    selectedCatalog,
    selectedOrderAccount,
    orderPreview,
    modeInfo,
    currencyTotals,
    loadAll,
    handleGlobalRefresh,
    handleBrokerSelect,
    handleCreateAccount,
    handleTestAccount,
    handleSyncAccount,
    executeToggleAccountAccess,
    handleToggleAccountAccess,
    executeDeleteAccount,
    executeModeSwitch,
    handleModeClick,
    handleUnlockLive,
    handleSavePolicy,
    handleReconcileOrders,
    executeKillSwitch,
    handleKillButtonClick,
    handleAutoQuoteOrder,
    executeSubmitOrderIntent,
    handleOrderFormSubmit,
    executeConfirmOrder,
    executeCancelOrder,
    handlePromoteShadowToBot,
  };
}

export type TradingHubState = ReturnType<typeof useTradingHubState>;
