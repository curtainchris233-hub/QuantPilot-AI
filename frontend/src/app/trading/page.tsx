"use client";

import { Fragment, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import {
  AlertOctagon,
  BookOpenCheck,
  CheckCircle2,
  Coins,
  Eye,
  Grid3X3,
  KeyRound,
  Lock,
  PlugZap,
  Plus,
  RefreshCw,
  Save,
  Send,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
  Unlock,
  Wallet,
  XCircle,
} from "lucide-react";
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
import {
  inferCurrencyFromSymbol,
  labelOrderSide,
  labelOrderStatus,
  normalizeSymbolInput,
  relativeTimeZh,
} from "@/lib/format";
import {
  AnimatedNumber,
  ChevronToggle,
  Collapsible,
  ConfirmDialog,
  InfoTip,
  MotionPanel,
  useToast,
} from "@/components/motion";
import { usePreferences } from "@/lib/preferences";
import { useViewer } from "@/lib/viewer";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  DeltaText,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  PageHead,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  type PillTone,
  fmtMoney,
  fmtNumber,
  fmtPrivateMoney,
  formatDateTime,
  maskMoney,
} from "@/components/ui";
import ShadowTradingPanel from "@/components/ShadowTradingPanel";
import { ShadowAutopilotCockpit } from "@/components/ShadowAutopilotCockpit";
import { ShadowAlphaArenaPanel } from "@/components/ShadowAlphaArenaPanel";
import { FormalSignalsAndVirtualAccountPanel } from "@/components/FormalSignalsAndVirtualAccountPanel";
import PortfolioRiskRadarPanel from "@/components/PortfolioRiskRadarPanel";
import { TradeLawsChecklistCard } from "@/components/TradeLawsChecklistCard";
import TradingBotsPanel, { type BotPrefillDraft } from "@/components/TradingBotsPanel";
import TradeJournalPanel from "@/components/TradeJournalPanel";
import StrategyApprovalPanel from "@/components/StrategyApprovalPanel";
import OnchainSpotRiskPanel from "@/components/OnchainSpotRiskPanel";

type TradingTab =
  | "accounts"
  | "portfolio_risk"
  | "risk"
  | "orders"
  | "onchain"
  | "shadow"
  | "bots"
  | "journal";

const VALID_TABS: TradingTab[] = [
  "accounts",
  "portfolio_risk",
  "risk",
  "orders",
  "onchain",
  "shadow",
  "bots",
  "journal",
];

type VisitorTradingTab = "shadow_autopilot" | "portfolio_risk" | "onchain" | "safety_arch";

const INPUT =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

const MODE_META: Record<
  string,
  { label: string; short: string; tone: PillTone; desc: string }
> = {
  READ_ONLY_PAPER: {
    label: "档位 1 · 只读 + 模拟/测试网",
    short: "只读 + 模拟盘",
    tone: "accent",
    desc: "真实账户仅允许同步持仓；策略与试单仅允许路由至本地模拟盘 / OKX Demo / 币安 Testnet / IBKR Paper，代码层硬拦截任何 LIVE 实盘下单。",
  },
  SEMI_AUTO: {
    label: "档位 2 · 半自动人工确认",
    short: "半自动确认",
    tone: "caution",
    desc: "所有通过硬风控的委托先进入「待人工确认」队列，必须由你核对价位、止损与风险敞口后点击「批准执行」才发往交易所/券商。",
  },
  LIVE_AUTO: {
    label: "档位 3 · 受控全自动实盘",
    short: "受控全自动",
    tone: "negative",
    desc: "需通过显式确认短语解锁并持有单策略实盘授权书（StrategyApproval）；通过全部硬风控闸门的委托方才发往目标账户。",
  },
};

function envTone(env: string): PillTone {
  if (env === "LIVE") return "negative";
  if (env === "TESTNET") return "caution";
  return "accent";
}

function orderStatusMeta(status: string): { label: string; tone: PillTone } {
  switch (status) {
    case "FILLED":
      return { label: "已成交", tone: "positive" };
    case "PARTIALLY_FILLED":
      return { label: "部分成交", tone: "caution" };
    case "SUBMITTED":
      return { label: "已报单", tone: "accent" };
    case "PENDING_CONFIRM":
      return { label: "待人工确认", tone: "caution" };
    case "RISK_REJECTED":
      return { label: "风控拦截", tone: "negative" };
    case "VETO_BLOCKED":
      return { label: "AI 黑天鹅拦截", tone: "negative" };
    case "LAWS_BLOCKED":
      return { label: "交易法则拦截", tone: "negative" };
    case "CANCELLED":
      return { label: "已撤销", tone: "neutral" };
    case "EXPIRED":
      return { label: "已过期作废", tone: "neutral" };
    case "FAILED":
      return { label: "执行失败", tone: "negative" };
    default:
      return { label: labelOrderStatus(status), tone: "neutral" };
  }
}

function TradingVisitorHub({ initialTab }: { initialTab: VisitorTradingTab }) {
  const [vTab, setVTab] = useState<VisitorTradingTab>(initialTab);
  const [refreshTick, setRefreshTick] = useState(0);

  return (
    <div className="space-y-3.5">
      <PageHead
        title="自动影子虚拟盘与风控中心"
        subtitle={
          <span className="inline-flex flex-wrap items-center gap-1.5">
            <span>系统默认自动运行多策略影子虚拟盘，按真实市场规则次日开盘模拟下单并发送 Resend 交易机会提醒；真实资金券商通道默认安全锁定。</span>
            <Pill tone="positive">默认自动影子盘 · 零真金风险</Pill>
          </span>
        }
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button href="/signals" variant="primary" size="sm">
              交易机会台账 & 邮件提醒 →
            </Button>
            <Button href="/strategy" variant="secondary" size="sm">
              研发新策略投入影子盘
            </Button>
          </div>
        }
      />

      <SegmentedTabs<VisitorTradingTab>
        ariaLabel="自动影子虚拟盘与风控视图"
        size="md"
        value={vTab}
        onChange={setVTab}
        items={[
          {
            id: "shadow_autopilot",
            label: "自动影子虚拟盘（默认实战）",
            icon: <Wallet className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "portfolio_risk",
            label: "组合压测 & 相关性矩阵",
            icon: <Grid3X3 className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "onchain",
            label: "链上 DEX 六维风控模拟",
            icon: <Coins className="h-3.5 w-3.5" aria-hidden />,
          },
          {
            id: "safety_arch",
            label: "实盘通道安全锁定说明",
            icon: <Eye className="h-3.5 w-3.5" aria-hidden />,
          },
        ]}
      />

      <MotionPanel panelKey={vTab}>
        {vTab === "shadow_autopilot" ? (
          <div className="space-y-4">
            <ShadowAutopilotCockpit mode="full" onAfterRun={() => setRefreshTick((t) => t + 1)} />
            <ShadowAlphaArenaPanel
              refreshKey={refreshTick}
              onAfterPrune={() => setRefreshTick((t) => t + 1)}
            />
            <FormalSignalsAndVirtualAccountPanel key={refreshTick} />
            <ShadowTradingPanel refreshSignal={refreshTick} />
          </div>
        ) : null}
        {vTab === "portfolio_risk" ? <PortfolioRiskRadarPanel /> : null}
        {vTab === "onchain" ? <OnchainSpotRiskPanel /> : null}
        {vTab === "safety_arch" ? (
          <div className="space-y-3.5">
            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>三档渐进资金安全架构 & 单策略实盘准入规范</span>
                    <Badge tone="caution">架构说明与演示样例 · 无下单入口</Badge>
                  </span>
                }
                description="真实下单默认关闭；严禁未经样本外盲测检验、独立虚拟盘观察与人工独立授权的策略直接触碰真实资金。"
              />
              <div className="grid gap-3 border-t border-line p-4 lg:grid-cols-3">
                {(["READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO"] as const).map((m) => {
                  const meta = MODE_META[m];
                  return (
                    <div
                      key={m}
                      className="flex flex-col justify-between rounded-subcard border border-line bg-panelSolid p-3.5"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-body font-semibold text-ink">{meta.label}</span>
                          <Pill tone={meta.tone}>{meta.short}</Pill>
                        </div>
                        <p className="mt-1.5 text-micro leading-relaxed text-inkSoft">{meta.desc}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="grid gap-3 border-t border-line bg-panelAlt/45 p-4 md:grid-cols-2">
                <div className="rounded-subcard border border-line bg-panelSolid p-3 text-micro">
                  <div className="font-semibold text-ink">
                    全局急停（Kill-Switch）精确作用边界
                  </div>
                  <p className="mt-1 leading-relaxed text-inkSoft">
                    触发后立即：① 拦截一切新开仓委托；② 自动撤销待人工确认、已报未成及部分成交（PARTIALLY_FILLED）挂单；③ 暂停全部运行中机器人并强制退回半自动模式；④{" "}
                    <strong>不自动市价清仓已有持仓</strong>（保留人工减仓平仓通道，防止极端流动性枯竭时市价倾泻造成二次滑点踩踏）。
                  </p>
                </div>
                <div className="rounded-subcard border border-line bg-panelSolid p-3 text-micro">
                  <div className="font-semibold text-ink">
                    单策略实盘授权（StrategyApproval）与持仓归因
                  </div>
                  <p className="mt-1 leading-relaxed text-inkSoft">
                    实盘委托除通过全局硬风控与 18 条交易法则外，必须匹配未过期的单策略授权书（限定策略版本、账户、标的白名单、分配资金上限与单笔风险）；一旦策略退役或实盘漂移超限，系统自动吊销授权并停机。
                  </p>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <span>委托风控审计链只读示意</span>
                    <Badge tone="caution">演示数据 · 非真实委托记录</Badge>
                  </span>
                }
                description="展示管理员视角下每一笔委托经过硬风控、AI Veto 与部分成交状态机（OMS）的留痕格式。"
              />
              <TableWrap>
                <thead>
                  <tr>
                    <Th>演示场景</Th>
                    <Th>标的 / 方向</Th>
                    <Th>环境</Th>
                    <Th>OMS 状态</Th>
                    <Th>风控闸门审计结论（示例）</Th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <Td className="text-micro text-muted">样例 1 · 半自动待复核</Td>
                    <Td className="num font-semibold text-ink">NVDA · 买入</Td>
                    <Td>
                      <Pill tone="accent">PAPER</Pill>
                    </Td>
                    <Td>
                      <Pill tone="caution">待人工确认</Pill>
                    </Td>
                    <Td className="text-micro text-inkSoft">
                      通过单笔风险 ≤ 1.5% 与 20 日 ADV 流动性校验，等待人工复核批准
                    </Td>
                  </tr>
                  <tr>
                    <Td className="text-micro text-muted">样例 2 · 无止损硬拦截</Td>
                    <Td className="num font-semibold text-ink">BTC-USDT · 买入</Td>
                    <Td>
                      <Pill tone="caution">TESTNET</Pill>
                    </Td>
                    <Td>
                      <Pill tone="negative">风控拦截</Pill>
                    </Td>
                    <Td className="text-micro text-negative">
                      开仓缺少有效止损防守价（require_stop_loss=true），已在本地网关拒绝
                    </Td>
                  </tr>
                </tbody>
              </TableWrap>
            </Card>
          </div>
        ) : null}
      </MotionPanel>
    </div>
  );
}

type TradingConfirm =
  | { kind: "delete_account"; acct: BrokerAccountItem }
  | { kind: "enable_live_account"; acct: BrokerAccountItem }
  | { kind: "unlock_kill" }
  | { kind: "switch_live_auto" }
  | { kind: "approve_order"; ord: ExecutionOrderItem }
  | { kind: "cancel_order"; ord: ExecutionOrderItem }
  | { kind: "submit_live_order" };

function TradingHubInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();
  const { ready, canAccessPrivate } = useViewer();

  const rawTab = searchParams.get("tab") as TradingTab | null;
  const initialTab: TradingTab = rawTab && VALID_TABS.includes(rawTab) ? rawTab : "accounts";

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

  // Add account drawer state
  const [showAddForm, setShowAddForm] = useState(false);
  const [newBroker, setNewBroker] = useState("okx");
  const [newName, setNewName] = useState("");
  const [newEnv, setNewEnv] = useState("TESTNET");
  const [newAccess, setNewAccess] = useState("READ_ONLY");
  const [newCreds, setNewCreds] = useState<Record<string, string>>({});
  const [newCfg, setNewCfg] = useState<Record<string, string>>({});
  const [creatingAcct, setCreatingAcct] = useState(false);
  const [busyAcctId, setBusyAcctId] = useState<number | null>(null);

  // Risk policy draft state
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
  // Fast 2-step inline countdown for activating Kill-Switch (zero fat-finger, <1s emergency)
  const [killArmSeconds, setKillArmSeconds] = useState(0);

  // Quick manual order / RiskGuard test ticket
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

  // Cross-tab Shadow -> Bot promotion prefill & Unified ConfirmDialog state
  const [botPrefill, setBotPrefill] = useState<BotPrefillDraft | null>(null);
  const [confirmState, setConfirmState] = useState<TradingConfirm | null>(null);
  const [engineDeps, setEngineDeps] = useState<EngineDeploymentItem[]>([]);
  const [engineAudit, setEngineAudit] = useState<EngineDeviationOwnershipAuditResponse | null>(null);

  const lastPushedTabRef = useRef<TradingTab | null>(null);

  // Sync URL ?tab= reactively (ignores stale echoes from rapid clicks; resets to default when returning to /trading)
  useEffect(() => {
    if (lastPushedTabRef.current && rawTab === lastPushedTabRef.current) {
      lastPushedTabRef.current = null;
      return;
    }
    if (rawTab && VALID_TABS.includes(rawTab)) {
      setTabState(rawTab);
    } else if (!rawTab && lastPushedTabRef.current === null) {
      setTabState("accounts");
    }
  }, [rawTab]);

  const setTab = useCallback(
    (next: TradingTab) => {
      lastPushedTabRef.current = next;
      setTabState(next);
      router.replace(`/trading?tab=${encodeURIComponent(next)}`, { scroll: false });
    },
    [router],
  );

  // Countdown timer for armed Kill-Switch trigger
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
        if (prev.account_id || !ov.accounts.length) return prev;
        const firstTradable = ov.accounts.find((a) => a.access_mode !== "READ_ONLY") || ov.accounts[0];
        return { ...prev, account_id: String(firstTradable.id) };
      });
    } catch (e) {
      setError((e as ApiError).message || "加载交易中心数据失败");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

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

  // Live notional & stop-loss risk preview for manual order form
  const orderPreview = useMemo(() => {
    const qty = Number(orderForm.quantity);
    const refPx = Number(orderForm.limit_price);
    const slPx = Number(orderForm.stop_loss_price);
    const ccy = inferCurrencyFromSymbol(orderForm.symbol);
    const notional = Number.isFinite(qty) && qty > 0 && Number.isFinite(refPx) && refPx > 0 ? qty * refPx : null;
    const stopLossAmt =
      notional !== null && Number.isFinite(slPx) && slPx > 0
        ? Math.abs(refPx - slPx) * qty
        : null;
    const acctEquity = selectedOrderAccount?.latest_snapshot?.total_equity ?? null;
    const riskPct =
      stopLossAmt !== null && acctEquity && acctEquity > 0
        ? (stopLossAmt / acctEquity) * 100
        : null;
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
    if (acct.environment === "LIVE" && acct.access_mode === "READ_ONLY") {
      setConfirmState({ kind: "enable_live_account", acct });
      return;
    }
    void executeToggleAccountAccess(acct);
  };

  const executeDeleteAccount = async (acct: BrokerAccountItem) => {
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
      // Anti-misclick guard: always confirm switching back into LIVE_AUTO even when previously unlocked!
      setConfirmState({ kind: "switch_live_auto" });
      return;
    }
    executeModeSwitch(nextMode);
  };

  const handleUnlockLive = async (e: React.FormEvent) => {
    e.preventDefault();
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
        reason: activate ? killReason.trim() || "用户触发一键急停（Kill-Switch）" : "",
        cancel_open_orders: true,
      });
      setKillReason("");
      toast({
        tone: activate ? "danger" : "success",
        title: activate ? "全局急停 Kill-Switch 已锁定" : "全局急停已人工解除",
        description: activate
          ? res.scope?.summary_zh ||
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
    const cleanSym = normalizeSymbolInput(orderForm.symbol);
    if (!cleanSym) return;
    if (cleanSym !== orderForm.symbol) {
      setOrderForm((prev) => ({ ...prev, symbol: cleanSym }));
    }
    setSubmittingOrder(true);
    setConfirmState(null);
    setOrderErr(null);
    setLastOrderEval(null);
    const isMarket = orderForm.order_type === "MARKET";
    try {
      const res = await submitOrderIntent({
        account_id: orderForm.account_id ? Number(orderForm.account_id) : undefined,
        symbol: cleanSym,
        side: orderForm.side,
        order_type: orderForm.order_type,
        quantity: Number(orderForm.quantity),
        limit_price: isMarket ? null : orderForm.limit_price ? Number(orderForm.limit_price) : null,
        reference_price: orderForm.limit_price ? Number(orderForm.limit_price) : null,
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
          res.risk_evaluation?.summary ||
          res.laws_evaluation?.summary ||
          res.order.reject_reason ||
          undefined,
      });
      await loadAll(true);
    } catch (err) {
      const msg = (err as ApiError).message || "提交委托意图失败";
      setOrderErr(msg);
      toast({ tone: "danger", title: "提交委托失败", description: msg });
    } finally {
      setSubmittingOrder(false);
    }
  };

  const handleOrderFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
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

  if (!ready) {
    return <LoadingBlock label="正在核验自动交易与风控访问权限…" rows={6} />;
  }

  if (!canAccessPrivate) {
    const initialVTab: VisitorTradingTab =
      rawTab === "onchain"
        ? "onchain"
        : rawTab === "portfolio_risk"
          ? "portfolio_risk"
          : rawTab === "risk"
            ? "safety_arch"
            : "shadow_autopilot";
    return <TradingVisitorHub initialTab={initialVTab} />;
  }

  const modeInfo = MODE_META[policy?.execution_mode || "READ_ONLY_PAPER"] || MODE_META.READ_ONLY_PAPER;
  const currencyTotals = Object.entries(overview?.totals_by_currency || {});

  return (
    <div className="space-y-3">
      <PageHead
        title="自动交易"
        subtitle="多券商/交易所统一接入（本地模拟 · OKX · 币安 · 长桥 · IBKR · 链上 DEX 现货风控）· 单策略实盘授权 · 三档安全模式与硬风控熔断"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={handleGlobalRefresh}
              loading={refreshing}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
            >
              刷新总览
            </Button>

            {/* Visually separated Kill-Switch with 2-step arming anti-misclick guard */}
            <div className="flex items-center gap-1.5 border-l border-line pl-2.5">
              {policy?.kill_switch_active ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleKillButtonClick}
                  loading={togglingKill}
                  icon={<Unlock className="h-3.5 w-3.5 text-positive" aria-hidden />}
                >
                  解除急停锁定
                </Button>
              ) : killArmSeconds > 0 ? (
                <>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={handleKillButtonClick}
                    loading={togglingKill}
                    icon={<AlertOctagon className="h-3.5 w-3.5" aria-hidden />}
                  >
                    再次点击确认急停 ({killArmSeconds}s)
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setKillArmSeconds(0)}
                  >
                    取消
                  </Button>
                </>
              ) : (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={handleKillButtonClick}
                  loading={togglingKill}
                  icon={<AlertOctagon className="h-3.5 w-3.5" aria-hidden />}
                >
                  紧急急停 Kill-Switch
                </Button>
              )}
            </div>
          </div>
        }
      />

      {/* Global Safety Mode & Kill-Switch Banner */}
      {policy ? (
        <Card
          className={clsx(
            "transition-colors duration-normal",
            policy.kill_switch_active && "border-negative/50 bg-negativeSoft/30",
          )}
        >
          <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              {policy.kill_switch_active ? (
                <Pill tone="negative">
                  <AlertOctagon className="h-3 w-3" aria-hidden />
                  Kill-Switch 急停锁定中
                </Pill>
              ) : (
                <Pill tone="positive">
                  <ShieldCheck className="h-3 w-3" aria-hidden />
                  硬风控在线保护中
                </Pill>
              )}
              <Pill tone={modeInfo.tone}>{modeInfo.label}</Pill>
              <span className="num text-micro text-muted">
                单笔风险 ≤ {policy.max_risk_per_trade_pct}% · 单标仓位 ≤ {policy.max_position_pct}% · 单日熔断 -{policy.max_daily_loss_pct}% · 总回撤 -{policy.max_total_drawdown_pct}%
              </span>
            </div>
            <div className="flex items-center gap-2 text-micro">
              {pendingCount > 0 ? (
                <button
                  type="button"
                  onClick={() => setTab("orders")}
                  className="pressable inline-flex items-center gap-1 rounded-pill bg-cautionSoft px-2 py-0.5 font-medium text-caution hover:underline"
                >
                  待人工确认 <span className="num font-semibold">{pendingCount}</span> 笔 →
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => setTab("risk")}
                className="pressable text-micro font-medium text-accent hover:underline"
              >
                调整风控与授权
              </button>
            </div>
          </div>
          <Collapsible open={Boolean(policy.kill_switch_active && policy.kill_switch_reason)}>
            <div className="border-t border-negative/25 px-3 py-1.5 text-micro text-negative">
              急停原因：{policy.kill_switch_reason}（作用边界：已拦截全部新开仓、撤销在途/部分成交挂单并暂停运行中机器人；不自动市价清仓已有持仓，保留人工卖出降险通道）
            </div>
          </Collapsible>
        </Card>
      ) : null}

      {/* V5.4: 5 Human-First Primary Section Tabs (100% backward-compatible with all 8 ?tab= routes) */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SegmentedTabs
            ariaLabel="自动交易导航"
            size="md"
            value={
              tab === "onchain"
                ? "portfolio_risk"
                : tab === "bots" || tab === "shadow"
                  ? "journal"
                  : tab
            }
            onChange={(nextPrimary) => setTab(nextPrimary as TradingTab)}
            items={[
              {
                id: "accounts",
                label: "账户与虚拟盘",
                icon: <Wallet className="h-3.5 w-3.5" aria-hidden />,
              },
              {
                id: "orders",
                label: "委托与审计",
                icon: <ShieldCheck className="h-3.5 w-3.5" aria-hidden />,
                badge: pendingCount > 0 ? pendingCount : undefined,
                badgeTone: pendingCount > 0 ? "danger" : "neutral",
              },
              {
                id: "portfolio_risk",
                label: "组合与链上压测",
                icon: <Grid3X3 className="h-3.5 w-3.5" aria-hidden />,
              },
              {
                id: "risk",
                label: "风控与授权",
                icon: <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden />,
              },
              {
                id: "journal",
                label: "复盘与自动化",
                icon: <BookOpenCheck className="h-3.5 w-3.5" aria-hidden />,
              },
            ]}
          />

          <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
            <Link
              href="/signals?tab=formal"
              className="pressable rounded-pill border border-lineStrong bg-panelSolid px-2.5 py-0.5 font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
            >
              策略信号账本 & 虚拟盘 →
            </Link>
            <Link
              href="/strategy"
              className="pressable rounded-pill border border-accent/35 bg-accentSoft/60 px-2.5 py-0.5 font-medium text-accent hover:underline"
            >
              策略中心 · 四步检验 →
            </Link>
          </div>
        </div>

        {(tab === "portfolio_risk" || tab === "onchain") ? (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano"
            aria-label="组合与链上风控子视图"
          >
            <span className="font-medium text-muted">风控压测子视图：</span>
            {(
              [
                { id: "portfolio_risk" as TradingTab, label: "跨市场组合情景压测" },
                { id: "onchain" as TradingTab, label: "链上现货六维风控" },
              ] as const
            ).map((sub) => (
              <button
                key={sub.id}
                type="button"
                onClick={() => setTab(sub.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                  tab === sub.id
                    ? "border-accent bg-accent text-white"
                    : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                )}
              >
                {sub.label}
              </button>
            ))}
          </div>
        ) : null}

        {(tab === "journal" || tab === "bots" || tab === "shadow") ? (
          <div
            className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt/45 px-2.5 py-1.5 text-nano"
            aria-label="复盘日志与自动化归档子视图"
          >
            <span className="font-medium text-muted">复盘与自动化：</span>
            {(
              [
                { id: "journal" as TradingTab, label: "复盘日志 (FIFO)" },
                { id: "bots" as TradingTab, label: "自动执行机器人" },
                { id: "shadow" as TradingTab, label: "单标影子盘归档" },
              ] as const
            ).map((sub) => (
              <button
                key={sub.id}
                type="button"
                onClick={() => setTab(sub.id)}
                className={clsx(
                  "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                  tab === sub.id
                    ? "border-accent bg-accent text-white"
                    : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
                )}
              >
                {sub.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      {(tab === "accounts" || tab === "risk" || tab === "orders") && loading && !overview ? (
        <Card>
          <LoadingBlock label="正在加载多账户快照与风控策略…" rows={6} />
        </Card>
      ) : (tab === "accounts" || tab === "risk" || tab === "orders") && error ? (
        <Card>
          <ErrorBlock title="加载交易中心失败" message={error} onRetry={() => loadAll(false)} />
        </Card>
      ) : null}

      <MotionPanel panelKey={tab} className={clsx(refreshing && "opacity-80 transition-opacity duration-fast")}>

      {/* ================================================= TAB 1: ACCOUNTS & ASSETS */}
      {tab === "accounts" && overview ? (
        <div className="space-y-3">
          {/* Currency-honest aggregated totals */}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {currencyTotals.length === 0 ? (
              <Card className="sm:col-span-2 lg:col-span-4">
                <EmptyBlock
                  title="尚无已同步的账户资产快照"
                  description="点击账户卡片的「同步资产」拉取余额与持仓。"
                />
              </Card>
            ) : (
              currencyTotals.map(([ccy, tot]) => (
                <Card key={ccy} className="p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-micro font-medium text-muted">汇总净值（{ccy}）</span>
                    <Badge tone="accent">{ccy}</Badge>
                  </div>
                  <div className="num mt-1 text-h2 font-semibold text-ink">
                    {privacyMasked ? (
                      <span>{maskMoney(ccy)}</span>
                    ) : (
                      <AnimatedNumber value={tot.total_equity} format={(v) => fmtMoney(v, 2, ccy)} />
                    )}
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                    <span className="num">可用 {fmtPrivateMoney(tot.available_cash, 2, ccy, privacyMasked)}</span>
                    <span className="num">持仓 {fmtPrivateMoney(tot.holdings_value, 2, ccy, privacyMasked)}</span>
                  </div>
                </Card>
              ))
            )}
          </div>

          {/* V5.3 / V5.4: Independent Multi-Symbol Strategy Virtual Accounts & Manual Core Position Protection */}
          <Card>
            <CardHeader
              title="独立多标策略虚拟盘 & 底仓归属保护概览"
              description="每条固化策略版本拥有独立虚拟资金账本（次日开盘成交 + 真实佣金滑点）；同时严格保护人工长期底仓（manual），禁止自动策略误卖。"
              aside={
                <Button size="sm" variant="secondary" href="/signals?tab=formal">
                  管理策略虚拟盘与正式信号 →
                </Button>
              }
            />
            <div className="grid gap-2.5 border-t border-line p-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
                <div className="text-nano text-muted">运行中独立虚拟盘 / 部署</div>
                <div className="num mt-0.5 text-h3 font-semibold text-ink">
                  {engineDeps.filter((d) => d.status === "RUNNING").length}
                  <span className="ml-1 text-micro font-normal text-muted">
                    / 共 {engineDeps.length} 个
                  </span>
                </div>
              </div>
              <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
                <div className="text-nano text-muted">人工保护底仓笔数（禁止策略平仓）</div>
                <div className="num mt-0.5 text-h3 font-semibold text-positive">
                  {
                    (engineAudit?.position_ownership || strategyPositions).filter(
                      (p) => p.strategy_id === "manual",
                    ).length
                  }
                </div>
              </div>
              <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
                <div className="text-nano text-muted">虚拟盘平均开盘滑点偏差</div>
                <div className="num mt-0.5 text-h3 font-semibold text-ink">
                  {engineAudit?.virtual_execution_audit?.avg_open_slippage_bps != null
                    ? `${fmtNumber(engineAudit.virtual_execution_audit.avg_open_slippage_bps, 1)} bps`
                    : "—"}
                </div>
              </div>
              <div className="rounded-control border border-line bg-panelAlt/45 p-2.5">
                <div className="text-nano text-muted">策略健康守护预警 / 自动暂停</div>
                <div className="num mt-0.5 text-h3 font-semibold text-ink">
                  {(engineAudit?.guardian_alerts || []).length}
                </div>
              </div>
            </div>
          </Card>

          {/* Connected Broker Accounts */}
          <Card>
            <CardHeader
              title="已接入账户（加密凭证隔离存储）"
              description="所有 API Key / Secret / Passphrase 均通过服务端静态加密存储，页面仅展示脱敏摘要。"
              aside={
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setShowAddForm((s) => !s)}
                  icon={
                    <Plus
                      className={clsx(
                        "h-3.5 w-3.5 transition-transform duration-fast ease-snappy",
                        showAddForm && "rotate-45",
                      )}
                      aria-hidden
                    />
                  }
                >
                  {showAddForm ? "收起接入表单" : "接入券商 / 交易所"}
                </Button>
              }
            />

            {/* Collapsible Add New Broker Form */}
            <Collapsible open={showAddForm}>
              <form
                onSubmit={handleCreateAccount}
                className="mx-3 mb-3 space-y-3 rounded-control border border-accent/35 bg-panelAlt p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-body font-semibold text-ink">
                    <KeyRound className="h-4 w-4 text-accent" aria-hidden />
                    绑定外部交易账户（OKX / 币安 / 长桥 / IBKR）
                  </div>
                  <span className="text-nano text-muted">默认开启「仅只读同步」与测试/模拟环境</span>
                </div>

                {/* Broker selector pills */}
                <div className="flex flex-wrap gap-1.5">
                  {catalog
                    .filter((c) => c.broker !== "local_paper")
                    .map((c) => (
                      <button
                        key={c.broker}
                        type="button"
                        onClick={() => handleBrokerSelect(c.broker)}
                        className={clsx(
                          "pressable rounded-control border px-3 py-1.5 text-label font-medium transition-colors duration-fast",
                          newBroker === c.broker
                            ? "border-accent bg-accent text-white"
                            : "border-lineStrong bg-panelSolid text-inkSoft hover:border-accent",
                        )}
                      >
                        {c.name}
                      </button>
                    ))}
                </div>

                {selectedCatalog ? (
                  <Notice tone="info">{selectedCatalog.security_note}</Notice>
                ) : null}

                <div className="grid gap-3 md:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">账户备注名</label>
                    <input
                      value={newName}
                      onChange={(e) => setNewName(e.target.value)}
                      placeholder={`例如：我的 ${selectedCatalog?.name || newBroker} 模拟盘`}
                      className={INPUT}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">运行环境</label>
                    <select
                      value={newEnv}
                      onChange={(e) => setNewEnv(e.target.value)}
                      className={INPUT}
                    >
                      {(selectedCatalog?.environments || ["TESTNET", "LIVE"]).map((ev) => (
                        <option key={ev} value={ev}>
                          {ev === "LIVE" ? "LIVE（实盘账户）" : `${ev}（模拟 / 测试网）`}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">账户权限</label>
                    <select
                      value={newAccess}
                      onChange={(e) => setNewAccess(e.target.value)}
                      className={INPUT}
                    >
                      <option value="READ_ONLY">仅只读同步（推荐先核对资产）</option>
                      <option value="TRADE_ENABLED">允许路由下单（仍受全局三档模式与硬风控保护）</option>
                    </select>
                  </div>
                </div>

                {selectedCatalog && selectedCatalog.credential_fields.length > 0 ? (
                  <div className="grid gap-3 md:grid-cols-3">
                    {selectedCatalog.credential_fields.map((f) => (
                      <div key={f.key}>
                        <label className="mb-1 block text-micro font-medium text-inkSoft">
                          {f.label} {f.required ? <span className="text-negative">*</span> : null}
                        </label>
                        <input
                          type="password"
                          autoComplete="new-password"
                          value={newCreds[f.key] || ""}
                          onChange={(e) => setNewCreds((prev) => ({ ...prev, [f.key]: e.target.value }))}
                          required={Boolean(f.required)}
                          placeholder={`输入 ${f.label}（加密保存，永不明文回显）`}
                          className={INPUT}
                        />
                      </div>
                    ))}
                  </div>
                ) : null}

                {selectedCatalog && selectedCatalog.config_fields.length > 0 ? (
                  <div className="grid gap-3 md:grid-cols-2">
                    {selectedCatalog.config_fields.map((f) => (
                      <div key={f.key}>
                        <label className="mb-1 block text-micro font-medium text-inkSoft">{f.label}</label>
                        <input
                          value={newCfg[f.key] || ""}
                          onChange={(e) => setNewCfg((prev) => ({ ...prev, [f.key]: e.target.value }))}
                          placeholder={f.placeholder || ""}
                          className={INPUT}
                        />
                      </div>
                    ))}
                  </div>
                ) : null}

                <div className="flex justify-end gap-2">
                  <Button type="button" size="sm" variant="secondary" onClick={() => setShowAddForm(false)}>
                    取消
                  </Button>
                  <Button
                    type="submit"
                    size="sm"
                    variant="primary"
                    loading={creatingAcct}
                    icon={<Lock className="h-3.5 w-3.5" aria-hidden />}
                  >
                    加密保存账户
                  </Button>
                </div>
              </form>
            </Collapsible>

            {/* Account Cards Grid */}
            <div className="grid gap-3 p-3 md:grid-cols-2">
              {accounts.map((acct) => {
                const snap = acct.latest_snapshot;
                const busy = busyAcctId === acct.id;
                return (
                  <div
                    key={acct.id}
                    className="flex flex-col justify-between rounded-control border border-line bg-panelSolid p-3"
                  >
                    <div>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <span className="text-body font-semibold text-ink">{acct.name}</span>
                          <Badge tone="neutral">{acct.broker.toUpperCase()}</Badge>
                        </div>
                        <div className="flex items-center gap-1">
                          <Pill tone={envTone(acct.environment)}>
                            {acct.environment === "LIVE" ? "实盘 LIVE" : acct.environment}
                          </Pill>
                          <Pill tone={acct.access_mode === "READ_ONLY" ? "neutral" : "positive"}>
                            {acct.access_mode === "READ_ONLY" ? "仅只读" : "可交易"}
                          </Pill>
                        </div>
                      </div>

                      {snap ? (
                        <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-control bg-panelAlt p-2 text-micro">
                          <div>
                            <div className="text-nano text-muted">账户净值</div>
                            <div className="num font-semibold text-ink">
                              {fmtPrivateMoney(snap.total_equity, 2, snap.base_currency, privacyMasked)}
                            </div>
                          </div>
                          <div>
                            <div className="text-nano text-muted">可用现金</div>
                            <div className="num font-medium text-inkSoft">
                              {fmtPrivateMoney(snap.available_cash, 2, snap.base_currency, privacyMasked)}
                            </div>
                          </div>
                          <div>
                            <div className="text-nano text-muted">持仓市值</div>
                            <div className="num font-medium text-inkSoft">
                              {fmtPrivateMoney(snap.holdings_value, 2, snap.base_currency, privacyMasked)}
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div className="mt-2 rounded-control bg-panelAlt px-2.5 py-2 text-nano text-muted">
                          尚未同步资产快照，请点击下方「测试连通」或「同步资产」。
                        </div>
                      )}

                      {Object.keys(acct.credentials_masked || {}).length > 0 ? (
                        <div className="mt-2 flex flex-wrap gap-1.5 text-nano text-muted">
                          {Object.entries(acct.credentials_masked).map(([k, v]) => (
                            <span key={k} className="num rounded bg-canvas px-1.5 py-0.5">
                              {k}: {v}
                            </span>
                          ))}
                        </div>
                      ) : null}

                      {acct.last_error ? (
                        <div className="mt-2 rounded border border-negative/25 bg-negativeSoft/50 px-2 py-1 text-nano text-negative">
                          最近错误：{acct.last_error}
                        </div>
                      ) : null}
                    </div>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2.5">
                      <span className="num text-nano text-muted">
                        {acct.last_sync_at ? `同步于 ${relativeTimeZh(acct.last_sync_at)}` : "待同步"}
                      </span>
                      <div className="flex flex-wrap items-center gap-1">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => handleTestAccount(acct)}
                          loading={busy}
                          icon={<PlugZap className="h-3 w-3" aria-hidden />}
                        >
                          测试连通
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => handleSyncAccount(acct)}
                          loading={busy}
                          icon={<RefreshCw className="h-3 w-3" aria-hidden />}
                        >
                          同步资产
                        </Button>
                        {!acct.is_default ? (
                          <>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleToggleAccountAccess(acct)}
                              disabled={busy}
                              title="切换该账户只读/允许交易权限"
                            >
                              {acct.access_mode === "READ_ONLY" ? "开启交易" : "切回只读"}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setConfirmState({ kind: "delete_account", acct })}
                              disabled={busy}
                              ariaLabel="删除账户"
                            >
                              <Trash2 className="h-3.5 w-3.5 text-negative" aria-hidden />
                            </Button>
                          </>
                        ) : null}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          {/* Aggregated Cross-Broker Positions Table */}
          <Card>
            <CardHeader
              title={`跨账户持仓明细（${overview.positions.length}）`}
              description="自动聚合所有已同步账户的股票与加密现货持仓，点击代码可直达 K 线趋势页检查离场/加仓结构。"
            />
            {overview.positions.length === 0 ? (
              <EmptyBlock
                title="暂无持仓记录"
                description="可在「委托与审计」或 K 线趋势页向模拟盘/测试网提交合规委托。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>标的</Th>
                    <Th>所属账户</Th>
                    <Th align="right">持有数量</Th>
                    <Th align="right">持仓均价</Th>
                    <Th align="right">最新现价</Th>
                    <Th align="right">市值</Th>
                    <Th align="right">未实现盈亏</Th>
                    <Th align="right">操作</Th>
                  </tr>
                </thead>
                <tbody>
                  {overview.positions.map((pos, idx) => {
                    const ccy = inferCurrencyFromSymbol(pos.symbol, pos.currency);
                    return (
                      <tr key={`${pos.account_id}-${pos.symbol}-${idx}`} className="hover:bg-panelAlt">
                        <Td>
                          <span className="num font-semibold text-ink">{pos.symbol}</span>
                          <span className="ml-1.5 text-nano text-muted">{pos.market}</span>
                        </Td>
                        <Td>
                          <span className="text-label">{pos.account_name}</span>
                          <Pill tone={envTone(pos.environment || "PAPER")} className="ml-1.5">
                            {pos.environment}
                          </Pill>
                        </Td>
                        <Td align="right" className="num">
                          {privacyMasked ? "••••" : fmtNumber(pos.quantity, pos.market === "crypto" ? 4 : 0)}
                        </Td>
                        <Td align="right" className="num">
                          {fmtMoney(pos.avg_cost, 2, ccy)}
                        </Td>
                        <Td align="right" className="num">
                          {fmtMoney(pos.market_price, 2, ccy)}
                        </Td>
                        <Td align="right" className="num font-medium text-ink">
                          {fmtPrivateMoney(pos.market_value, 2, ccy, privacyMasked)}
                        </Td>
                        <Td align="right">
                          <div className="num">{fmtPrivateMoney(pos.unrealized_pnl, 2, ccy, privacyMasked, true)}</div>
                          <DeltaText value={pos.pnl_percent} />
                        </Td>
                        <Td align="right">
                          <Link
                            href={`/trend?symbol=${encodeURIComponent(pos.symbol)}`}
                            className="text-micro font-medium text-accent hover:underline"
                          >
                            看缠论结构 →
                          </Link>
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </TableWrap>
            )}
          </Card>

          {/* Strategy-Level Position Attribution Table (M4 · StrategyPosition) */}
          <Card>
            <CardHeader
              title={`单策略级持仓归因台账（M4 · StrategyPosition · ${strategyPositions.length} 项）`}
              description="按 (账户, 策略标识, 标的) 独立核算各策略子仓位与已实现损益，严防机器人平仓误卖手动或其他策略仓位。"
            />
            {strategyPositions.length === 0 ? (
              <EmptyBlock
                title="暂无单策略归因持仓"
                description="当委托或自动机器人成交（含部分成交增量入账）后，系统将在此精确追踪各策略独立持仓份额。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>策略标识 / 版本</Th>
                    <Th>标的</Th>
                    <Th>所属账户</Th>
                    <Th align="right">归属持仓数量</Th>
                    <Th align="right">开仓均价</Th>
                    <Th align="right">累计已实现盈亏</Th>
                    <Th align="right">更新时间</Th>
                  </tr>
                </thead>
                <tbody>
                  {strategyPositions.map((sp) => {
                    const ccy = inferCurrencyFromSymbol(sp.symbol, sp.currency);
                    return (
                      <tr key={sp.id} className="hover:bg-panelAlt">
                        <Td>
                          <span className="font-mono text-micro font-semibold text-ink">
                            {sp.strategy_id}
                          </span>
                          {sp.strategy_version_id ? (
                            <Badge tone="neutral" className="ml-1.5">
                              v#{sp.strategy_version_id}
                            </Badge>
                          ) : null}
                        </Td>
                        <Td className="num font-semibold text-ink">{sp.symbol}</Td>
                        <Td className="text-micro text-inkSoft">
                          {sp.account_name || `账户 #${sp.account_id}`}
                        </Td>
                        <Td align="right" className="num">
                          {privacyMasked
                            ? "••••"
                            : fmtNumber(sp.quantity, sp.market === "crypto" ? 4 : 0)}
                        </Td>
                        <Td align="right" className="num">
                          {fmtMoney(sp.avg_entry_price, 2, ccy)}
                        </Td>
                        <Td align="right" className="num">
                          {fmtPrivateMoney(sp.realized_pnl, 2, ccy, privacyMasked, true)}
                        </Td>
                        <Td align="right" className="num text-nano text-muted">
                          {formatDateTime(sp.updated_at) || "—"}
                        </Td>
                      </tr>
                    );
                  })}
                </tbody>
              </TableWrap>
            )}
          </Card>
        </div>
      ) : null}

      {/* ================================================= TAB 2: RISK GUARD & KILL-SWITCH */}
      {tab === "risk" && policy ? (
        <div className="space-y-3">
          {/* Three-Tier Execution Safety Mode Selector */}
          <Card>
            <CardHeader
              title="三档渐进资金安全模式"
              description="代码层严格执行权限分级：任何模式下的订单均不可绕过硬风控闸门。"
            />
            <div className="grid gap-3 p-3 lg:grid-cols-3">
              {(["READ_ONLY_PAPER", "SEMI_AUTO", "LIVE_AUTO"] as const).map((m) => {
                const meta = MODE_META[m];
                const active = policy.execution_mode === m;
                return (
                  <button
                    key={m}
                    type="button"
                    disabled={savingPolicy}
                    onClick={() => handleModeClick(m)}
                    className={clsx(
                      "pressable-tile flex flex-col justify-between rounded-control border p-3 text-left transition-colors duration-fast",
                      active
                        ? "border-accent bg-accentSoft/35 ring-1 ring-accent"
                        : "border-line bg-panelSolid hover:border-lineStrong hover:bg-panelAlt",
                    )}
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-body font-semibold text-ink">{meta.label}</span>
                        {active ? <Pill tone={meta.tone}>当前生效</Pill> : null}
                      </div>
                      <p className="mt-1.5 text-micro leading-relaxed text-inkSoft">{meta.desc}</p>
                    </div>
                    {m === "LIVE_AUTO" ? (
                      <div className="mt-2.5 text-nano font-medium text-negative">
                        {policy.live_unlocked
                          ? `已于 ${formatDateTime(policy.live_unlocked_at)} 解锁（切入仍需二次确认）`
                          : "🔒 未解锁：点击后需输入显式确认短语"}
                      </div>
                    ) : null}
                  </button>
                );
              })}
            </div>

            <Collapsible open={showUnlockBox}>
              <form
                onSubmit={handleUnlockLive}
                className="mx-3 mb-3 space-y-2 rounded-control border border-negative/35 bg-negativeSoft/45 p-3"
              >
                <div className="flex items-center gap-1.5 text-label font-semibold text-negative">
                  <ShieldAlert className="h-4 w-4" aria-hidden />
                  显式实盘全自动解锁确认
                </div>
                <p className="text-micro text-inkSoft">
                  请确认你已核验硬风控阈值并理解实盘自动交易风险。输入以下短语精确解锁：
                  <code className="mx-1 rounded bg-panelSolid px-1.5 py-0.5 font-mono font-semibold text-negative">
                    ENABLE LIVE AUTO
                  </code>
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={unlockPhrase}
                    onChange={(e) => setUnlockPhrase(e.target.value)}
                    placeholder="输入 ENABLE LIVE AUTO"
                    className={clsx(INPUT, "max-w-xs")}
                  />
                  <Button type="submit" size="sm" variant="danger" loading={unlocking}>
                    确认解锁实盘全自动
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    onClick={() => setShowUnlockBox(false)}
                  >
                    取消
                  </Button>
                </div>
              </form>
            </Collapsible>
          </Card>

          <div className="grid gap-3 lg:grid-cols-3">
            {/* Hard Risk Guardrail Parameters */}
            <Card className="lg:col-span-2">
              <CardHeader
                title="硬风控参数（带不可突破安全天花板）"
                description="所有阈值均在后端强制校验边界，防止误填导致失控仓位。"
              />
              <form onSubmit={handleSavePolicy} className="space-y-3 px-3 pb-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      单笔最大风险敞口（%，范围 0.1 ~ 5.0）
                    </label>
                    <input
                      type="number"
                      step="0.1"
                      min="0.1"
                      max="5"
                      value={policyDraft.max_risk_per_trade_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_risk_per_trade_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      单一标的最高仓位（%，范围 1 ~ 50）
                    </label>
                    <input
                      type="number"
                      step="1"
                      min="1"
                      max="50"
                      value={policyDraft.max_position_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_position_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      单日最大亏损熔断（%，范围 0.5 ~ 15）
                    </label>
                    <input
                      type="number"
                      step="0.5"
                      min="0.5"
                      max="15"
                      value={policyDraft.max_daily_loss_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_daily_loss_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      总回撤熔断自动急停（%，范围 2 ~ 30）
                    </label>
                    <input
                      type="number"
                      step="0.5"
                      min="2"
                      max="30"
                      value={policyDraft.max_total_drawdown_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_total_drawdown_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      单日最大委托笔数上限（1 ~ 100）
                    </label>
                    <input
                      type="number"
                      step="1"
                      min="1"
                      max="100"
                      value={policyDraft.max_daily_orders}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_daily_orders: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center gap-1 text-micro font-medium text-inkSoft">
                      <span>分级回撤半仓减速线（%，需 &lt; 总回撤线）</span>
                      <InfoTip text="账户累计回撤触及此线但尚未触发总熔断时，系统自动把新开仓单笔风险预算减半，防止连亏扩大。" />
                    </label>
                    <input
                      type="number"
                      step="0.5"
                      min="1"
                      max="25"
                      value={policyDraft.halve_drawdown_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, halve_drawdown_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      账户总仓位敞口上限（%，范围 10 ~ 100）
                    </label>
                    <input
                      type="number"
                      step="1"
                      min="10"
                      max="100"
                      value={policyDraft.max_gross_exposure_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_gross_exposure_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center gap-1 text-micro font-medium text-inkSoft">
                      <span>单笔流动性 ADV 上限（%，0.1 ~ 20）</span>
                      <InfoTip text="ADV 为近 20 日日均成交额。限制单笔委托不超过日均成交额的一定比例，防止在流动性不足的小盘股上产生巨大冲击成本。" />
                    </label>
                    <input
                      type="number"
                      step="0.1"
                      min="0.1"
                      max="20"
                      value={policyDraft.max_adv_pct}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, max_adv_pct: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center gap-1 text-micro font-medium text-inkSoft">
                      <span>待审委托有效期 TTL（分钟，5 ~ 1440）</span>
                      <InfoTip text="半自动模式下进入待人工确认队列的委托，若超过此时长仍未处理将自动作废，避免以过时价格追单。" />
                    </label>
                    <input
                      type="number"
                      step="5"
                      min="5"
                      max="1440"
                      value={policyDraft.pending_order_ttl_minutes}
                      onChange={(e) =>
                        setPolicyDraft((p) => ({ ...p, pending_order_ttl_minutes: e.target.value }))
                      }
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                  <div className="flex items-end pb-1">
                    <label className="inline-flex cursor-pointer items-center gap-2 text-label font-medium text-ink">
                      <input
                        type="checkbox"
                        checked={policyDraft.require_stop_loss}
                        onChange={(e) =>
                          setPolicyDraft((p) => ({ ...p, require_stop_loss: e.target.checked }))
                        }
                        className="h-4 w-4 accent-accent"
                      />
                      强制开仓必须附带有效止损价
                    </label>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    允许交易白名单（留空代表不限制，逗号分隔如 BTC-USDT, ETH-USDT, NVDA, 0700.HK）
                  </label>
                  <input
                    value={policyDraft.symbol_whitelist}
                    onChange={(e) =>
                      setPolicyDraft((p) => ({ ...p, symbol_whitelist: e.target.value }))
                    }
                    placeholder="留空不限，或输入 BTC-USDT, NVDA"
                    className={clsx(INPUT, "uppercase placeholder:normal-case")}
                  />
                </div>

                <div className="flex justify-end">
                  <Button
                    type="submit"
                    size="sm"
                    variant="primary"
                    loading={savingPolicy}
                    icon={<Save className="h-3.5 w-3.5" aria-hidden />}
                  >
                    保存硬风控配置
                  </Button>
                </div>
              </form>
            </Card>

            {/* Right Rail: Kill-Switch + Composable Protections Status */}
            <div className="flex flex-col gap-3">
              <Card className={clsx(policy.kill_switch_active && "border-negative/50")}>
                <CardHeader
                  title={
                    <span className="flex items-center gap-1.5 text-negative">
                      <AlertOctagon className="h-4 w-4" aria-hidden />
                      紧急熔断 Kill-Switch
                    </span>
                  }
                  description="触发后立即：① 阻止一切新开仓；② 自动撤销待确认/未成交/部分成交挂单；③ 实盘全自动降级回半自动并暂停机器人；④ 若已配 Webhook 自动发紧急通知；⑤ 不自动市价清仓已有持仓（存量仓位由人工决策处置）。"
                />
                <div className="space-y-3 px-4 pb-4">
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">急停备注原因（可选）</label>
                    <input
                      value={killReason}
                      onChange={(e) => setKillReason(e.target.value)}
                      placeholder="例如：突发宏观黑天鹅 / 暂停排查策略"
                      className={INPUT}
                    />
                  </div>
                  {policy.kill_switch_active ? (
                    <Button
                      variant="secondary"
                      className="w-full"
                      onClick={() => setConfirmState({ kind: "unlock_kill" })}
                      loading={togglingKill}
                      icon={<Unlock className="h-4 w-4 text-positive" aria-hidden />}
                    >
                      确认风险已排查 · 解除急停锁定
                    </Button>
                  ) : killArmSeconds > 0 ? (
                    <div className="flex items-center gap-2">
                      <Button
                        variant="danger"
                        className="flex-1"
                        onClick={() => executeKillSwitch(true)}
                        loading={togglingKill}
                        icon={<AlertOctagon className="h-4 w-4" aria-hidden />}
                      >
                        再次点击立即急停 ({killArmSeconds}s)
                      </Button>
                      <Button variant="secondary" onClick={() => setKillArmSeconds(0)}>
                        取消
                      </Button>
                    </div>
                  ) : (
                    <Button
                      variant="danger"
                      className="w-full"
                      onClick={() => setKillArmSeconds(5)}
                      loading={togglingKill}
                      icon={<AlertOctagon className="h-4 w-4" aria-hidden />}
                    >
                      触发全局 Kill-Switch（需二次点击）
                    </Button>
                  )}
                </div>
              </Card>

              {/* Composable Trading Protections Status */}
              <Card>
                <CardHeader
                  title="可组合交易保护插件"
                  description="在触发全局急停前，自动隔离连亏标的与连损时段。"
                  aside={
                    protections ? (
                      <Pill tone={protections.active_count > 0 ? "negative" : "positive"}>
                        {protections.active_count > 0
                          ? `锁定 ${protections.active_count} 项`
                          : "全部放行中"}
                      </Pill>
                    ) : null
                  }
                />
                <div className="space-y-2.5 px-4 pb-4">
                  {protections && (protections.global_locks.length > 0 || protections.symbol_locks.length > 0) ? (
                    <div className="space-y-1.5">
                      {[...protections.global_locks, ...protections.symbol_locks].map((lk, idx) => (
                        <div
                          key={`${lk.plugin}-${lk.symbol || "global"}-${idx}`}
                          className="rounded-subcard border border-negative/35 bg-negativeSoft/70 px-3 py-2 text-micro text-negative"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                            <span>
                              [{lk.label}] {lk.symbol ? `标的 ${lk.symbol}` : "全局账户锁"}
                            </span>
                            {lk.locked_until ? (
                              <span className="num text-nano font-normal">
                                解锁：{formatDateTime(lk.locked_until)}
                              </span>
                            ) : null}
                          </div>
                          <div className="mt-0.5 text-nano">{lk.reason}</div>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  <div className="space-y-2">
                    {(protections?.rules || []).map((rule) => (
                      <div
                        key={rule.plugin}
                        className="glass-subcard px-3 py-2 text-micro"
                      >
                        <div className="flex flex-wrap items-center gap-1.5 font-semibold text-ink">
                          <ShieldCheck className="h-3.5 w-3.5 text-accent" aria-hidden />
                          <span>{rule.label}</span>
                        </div>
                        <p className="mt-1 text-nano text-inkSoft">{rule.description}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </Card>
            </div>
          </div>

          {/* M4 Per-Strategy Live Authorization Matrix */}
          <StrategyApprovalPanel accounts={accounts} onChanged={() => loadAll(true)} />
        </div>
      ) : null}

      {/* ================================================= TAB 3: ORDERS & RISK AUDIT */}
      {tab === "orders" ? (
        <div className="space-y-3">
          {/* Pending Human Confirmation Queue */}
          {pendingOrders.length > 0 ? (
            <Card className="border-caution/40">
              <CardHeader
                title={`待人工确认队列（${pendingOrders.length} 笔）`}
                description="半自动模式下，以下委托已通过硬风控初审，点击「批准执行」后将二次复核风控并路由至目标账户。"
              />
              <div className="divide-y divide-line border-t border-line">
                {pendingOrders.map((ord) => {
                  const ccy = inferCurrencyFromSymbol(ord.symbol, ord.currency);
                  return (
                    <div
                      key={ord.id}
                      className="flex flex-wrap items-center justify-between gap-3 px-3 py-2.5"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Pill tone={ord.side === "BUY" ? "positive" : "negative"}>
                            {labelOrderSide(ord.side)}
                          </Pill>
                          <span className="num text-body font-semibold text-ink">{ord.symbol}</span>
                          <Badge tone={ord.environment === "LIVE" ? "negative" : "neutral"}>
                            {ord.broker.toUpperCase()} · {ord.environment === "LIVE" ? "实盘 LIVE" : ord.environment}
                          </Badge>
                          <span className="num text-label text-inkSoft">
                            数量 {ord.quantity} @ {fmtMoney(ord.limit_price || ord.reference_price, 2, ccy)}
                          </span>
                        </div>
                        <div className="num text-nano text-muted">
                          止损 {ord.stop_loss_price ? fmtMoney(ord.stop_loss_price, 2, ccy) : "—"} · 止盈{" "}
                          {ord.take_profit_price ? fmtMoney(ord.take_profit_price, 2, ccy) : "—"} · 来源{" "}
                          {ord.source} · {formatDateTime(ord.created_at)}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setConfirmState({ kind: "cancel_order", ord })}
                          loading={busyOrderId === ord.id}
                          icon={<XCircle className="h-3.5 w-3.5 text-negative" aria-hidden />}
                        >
                          驳回撤销
                        </Button>
                        <Button
                          size="sm"
                          variant={ord.environment === "LIVE" ? "danger" : "primary"}
                          onClick={() => setConfirmState({ kind: "approve_order", ord })}
                          loading={busyOrderId === ord.id}
                          icon={<CheckCircle2 className="h-3.5 w-3.5" aria-hidden />}
                        >
                          批准执行
                        </Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          ) : null}

          {/* Quick Order Intent & RiskGuard Tester */}
          <Card>
            <CardHeader
              title="提交委托意图（全程经过硬风控闸门）"
              description="支持一键「取现价」自动测算止损/止盈，并在提交前实时预估委托金额与止损风险占比。"
            />
            <form onSubmit={handleOrderFormSubmit} className="space-y-3 px-3 pb-3">
              <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">目标账户</label>
                  <select
                    value={orderForm.account_id}
                    onChange={(e) => setOrderForm((f) => ({ ...f, account_id: e.target.value }))}
                    className={INPUT}
                  >
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id} disabled={a.access_mode === "READ_ONLY"}>
                        {a.name} ({a.environment === "LIVE" ? "实盘 LIVE" : a.environment} ·{" "}
                        {a.access_mode === "READ_ONLY" ? "只读不可下单" : "可交易"})
                      </option>
                    ))}
                  </select>
                  {selectedOrderAccount?.access_mode === "READ_ONLY" ? (
                    <p className="mt-1 text-nano text-caution">当前账户为只读，请先切换为可交易账户。</p>
                  ) : selectedOrderAccount?.environment === "LIVE" ? (
                    <p className="mt-1 text-nano font-medium text-negative">实盘账户：提交前将弹窗二次确认。</p>
                  ) : null}
                </div>
                <div>
                  <div className="mb-1 flex items-center justify-between">
                    <label className="text-micro font-medium text-inkSoft">标的代码</label>
                    <button
                      type="button"
                      onClick={handleAutoQuoteOrder}
                      disabled={fetchingOrderQuote}
                      className="pressable text-nano font-medium text-accent hover:underline disabled:opacity-50"
                    >
                      {fetchingOrderQuote ? "拉取中…" : "取现价"}
                    </button>
                  </div>
                  <input
                    value={orderForm.symbol}
                    onChange={(e) => setOrderForm((f) => ({ ...f, symbol: e.target.value }))}
                    placeholder="BTC-USDT / NVDA / 腾讯"
                    className={INPUT}
                    required
                  />
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">方向 & 类型</label>
                  <div className="grid grid-cols-2 gap-1.5">
                    <select
                      value={orderForm.side}
                      onChange={(e) =>
                        setOrderForm((f) => ({ ...f, side: e.target.value as "BUY" | "SELL" }))
                      }
                      className={INPUT}
                    >
                      <option value="BUY">买入</option>
                      <option value="SELL">卖出</option>
                    </select>
                    <select
                      value={orderForm.order_type}
                      onChange={(e) =>
                        setOrderForm((f) => ({
                          ...f,
                          order_type: e.target.value as "LIMIT" | "MARKET",
                        }))
                      }
                      className={INPUT}
                    >
                      <option value="LIMIT">限价</option>
                      <option value="MARKET">市价</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">数量（加密支持小数）</label>
                  <input
                    type="number"
                    step="any"
                    min="0.000001"
                    value={orderForm.quantity}
                    onChange={(e) => setOrderForm((f) => ({ ...f, quantity: e.target.value }))}
                    className={clsx(INPUT, "num")}
                    required
                  />
                </div>
                {orderForm.order_type === "LIMIT" ? (
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">限价委托价</label>
                    <input
                      type="number"
                      step="any"
                      value={orderForm.limit_price}
                      onChange={(e) => setOrderForm((f) => ({ ...f, limit_price: e.target.value }))}
                      placeholder="留空自动拉取最新价"
                      className={clsx(INPUT, "num")}
                    />
                  </div>
                ) : (
                  <div>
                    <label className="mb-1 block text-micro font-medium text-inkSoft">
                      市价参考价（用于风控测算）
                    </label>
                    <input
                      type="number"
                      step="any"
                      value={orderForm.limit_price}
                      onChange={(e) => setOrderForm((f) => ({ ...f, limit_price: e.target.value }))}
                      placeholder="留空自动拉取现价"
                      className={clsx(INPUT, "num bg-panelAlt/50")}
                    />
                  </div>
                )}
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">
                    止损防守价{policy?.require_stop_loss ? "（必填）" : "（可选）"}
                  </label>
                  <input
                    type="number"
                    step="any"
                    value={orderForm.stop_loss_price}
                    onChange={(e) =>
                      setOrderForm((f) => ({ ...f, stop_loss_price: e.target.value }))
                    }
                    className={clsx(INPUT, "num")}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-micro font-medium text-inkSoft">止盈目标价（可选）</label>
                  <input
                    type="number"
                    step="any"
                    value={orderForm.take_profit_price}
                    onChange={(e) =>
                      setOrderForm((f) => ({ ...f, take_profit_price: e.target.value }))
                    }
                    className={clsx(INPUT, "num")}
                  />
                </div>
                <div className="flex items-end">
                  <Button
                    type="submit"
                    size="md"
                    variant={selectedOrderAccount?.environment === "LIVE" ? "danger" : "primary"}
                    className="w-full"
                    loading={submittingOrder}
                    disabled={selectedOrderAccount?.access_mode === "READ_ONLY"}
                    icon={<Send className="h-3.5 w-3.5" aria-hidden />}
                  >
                    提交并执行风控校验
                  </Button>
                </div>
              </div>

              {/* Live Notional & Stop-Loss Risk Preview Strip */}
              {orderPreview.notional !== null ? (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt/70 px-3 py-1.5 text-micro text-inkSoft">
                  <span className="num">
                    预计委托金额：
                    <strong className="text-ink">
                      {fmtMoney(orderPreview.notional, 2, orderPreview.ccy)}
                    </strong>
                    {orderForm.order_type === "MARKET" ? "（按参考价估算市价单）" : ""}
                  </span>
                  {orderPreview.stopLossAmt !== null ? (
                    <span className="num">
                      触发止损预计亏损：
                      <strong className="text-negative">
                        -{fmtMoney(orderPreview.stopLossAmt, 2, orderPreview.ccy)}
                      </strong>
                      {orderPreview.riskPct !== null ? (
                        <span
                          className={clsx(
                            "ml-1 font-medium",
                            policy && orderPreview.riskPct > policy.max_risk_per_trade_pct
                              ? "text-negative"
                              : "text-muted",
                          )}
                        >
                          （占该账户净值 {orderPreview.riskPct.toFixed(2)}%
                          {policy && orderPreview.riskPct > policy.max_risk_per_trade_pct
                            ? `，已超单笔上限 ${policy.max_risk_per_trade_pct}%`
                            : ""}
                          ）
                        </span>
                      ) : null}
                    </span>
                  ) : null}
                </div>
              ) : null}

              {orderErr ? (
                <Notice tone="danger" shake>
                  {orderErr}
                </Notice>
              ) : null}

              <Collapsible open={Boolean(lastOrderEval)}>
                {lastOrderEval ? (
                  <div className="rounded-control border border-lineStrong bg-panelAlt p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Pill tone={orderStatusMeta(lastOrderEval.order.status).tone}>
                          {orderStatusMeta(lastOrderEval.order.status).label}
                        </Pill>
                        <span className="text-label font-medium text-ink">
                          {lastOrderEval.risk?.summary || lastOrderEval.order.reject_reason || "已处理"}
                        </span>
                      </div>
                      <span className="num text-nano text-muted">
                        委托号：{lastOrderEval.order.client_order_id}
                      </span>
                    </div>
                    {lastOrderEval.risk?.checks ? (
                      <div className="mt-2 grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
                        {lastOrderEval.risk.checks.map((ck) => (
                          <div
                            key={ck.rule}
                            className={clsx(
                              "rounded border px-2 py-1 text-nano",
                              ck.passed
                                ? "border-positive/25 bg-panelSolid text-inkSoft"
                                : "border-negative/35 bg-negativeSoft text-negative",
                            )}
                          >
                            <div className="font-medium">
                              {ck.passed ? "✓" : "✕"} {ck.label}
                            </div>
                            <div className="mt-0.5 opacity-90">{ck.detail}</div>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </Collapsible>
            </form>
          </Card>

          {/* Post-LLM 18-Law Deterministic Discipline Gate */}
          <TradeLawsChecklistCard
            symbol={orderForm.symbol}
            side={orderForm.side}
            accountId={orderForm.account_id ? Number(orderForm.account_id) : undefined}
            quantity={Number(orderForm.quantity) || 0}
            entryPrice={orderForm.limit_price ? Number(orderForm.limit_price) : null}
            stopLossPrice={orderForm.stop_loss_price ? Number(orderForm.stop_loss_price) : null}
            takeProfitPrice={orderForm.take_profit_price ? Number(orderForm.take_profit_price) : null}
            enforceOnSubmit={enforceTradeLaws}
            onToggleEnforce={setEnforceTradeLaws}
            latestEvaluation={latestLawsEval}
            onEvaluated={setLatestLawsEval}
          />

          {/* Unified Order Audit Table */}
          <Card>
            <CardHeader
              title={`全渠道委托与风控审计记录（${orders.length}）`}
              description="记录每一笔触发、拦截、待审与成交单的完整风控校验链，点击任意行可展开审计明细。"
              aside={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={handleReconcileOrders}
                  loading={reconciling}
                  icon={<RefreshCw className="h-3.5 w-3.5 text-accent" aria-hidden />}
                >
                  对账与清理过期委托
                </Button>
              }
            />
            {orders.length === 0 ? (
              <EmptyBlock
                title="暂无委托审计记录"
                description="可通过上方试单面板或在 K 线趋势页点击「一键送入风控交易队列」发起首笔模拟委托。"
              />
            ) : (
              <TableWrap>
                <thead>
                  <tr>
                    <Th>时间</Th>
                    <Th>标的 / 方向</Th>
                    <Th>账户</Th>
                    <Th align="right">数量 / 价位</Th>
                    <Th align="right">止损 / 止盈</Th>
                    <Th>状态</Th>
                    <Th align="right">风控审计</Th>
                  </tr>
                </thead>
                <tbody>
                  {orders.map((ord) => {
                    const sm = orderStatusMeta(ord.status);
                    const expanded = expandedOrderId === ord.id;
                    const ccy = inferCurrencyFromSymbol(ord.symbol, ord.currency);
                    return (
                      <Fragment key={ord.id}>
                        <tr
                          onClick={() => setExpandedOrderId(expanded ? null : ord.id)}
                          className="cursor-pointer transition-colors duration-fast hover:bg-panelAlt"
                        >
                          <Td className="num text-nano">{formatDateTime(ord.created_at)}</Td>
                          <Td>
                            <div className="flex items-center gap-1.5">
                              <Pill tone={ord.side === "BUY" ? "positive" : "negative"}>
                                {labelOrderSide(ord.side)}
                              </Pill>
                              <span className="num font-semibold text-ink">{ord.symbol}</span>
                              <span className="text-nano text-muted">{ord.source}</span>
                            </div>
                          </Td>
                          <Td>
                            <span className="text-micro">{ord.broker.toUpperCase()}</span>
                            <Pill tone={envTone(ord.environment)} className="ml-1">
                              {ord.environment === "LIVE" ? "实盘 LIVE" : ord.environment}
                            </Pill>
                          </Td>
                          <Td align="right" className="num">
                            <div>
                              {ord.status === "PARTIALLY_FILLED" ||
                              ((ord.filled_qty ?? 0) > 0 && (ord.filled_qty ?? 0) < ord.quantity)
                                ? `已成 ${ord.filled_qty ?? 0} / ${ord.quantity}`
                                : ord.quantity}
                            </div>
                            <div className="text-nano text-muted">
                              {fmtMoney(ord.filled_avg_price || ord.limit_price || ord.reference_price, 2, ccy)}
                            </div>
                          </Td>
                          <Td align="right" className="num text-nano">
                            <div className="text-negative">
                              SL {ord.stop_loss_price ? fmtMoney(ord.stop_loss_price, 2, ccy) : "—"}
                            </div>
                            <div className="text-positive">
                              TP {ord.take_profit_price ? fmtMoney(ord.take_profit_price, 2, ccy) : "—"}
                            </div>
                          </Td>
                          <Td>
                            <Pill tone={sm.tone}>{sm.label}</Pill>
                            {ord.status === "PARTIALLY_FILLED" ? (
                              <div className="mt-0.5 num text-nano text-caution">
                                剩余 {(ord.quantity - (ord.filled_qty ?? 0)).toFixed(4).replace(/\.?0+$/, "")} 待成
                              </div>
                            ) : null}
                            {ord.reject_reason ? (
                              <div className="mt-0.5 max-w-[220px] truncate text-nano text-negative" title={ord.reject_reason}>
                                {ord.reject_reason}
                              </div>
                            ) : null}
                          </Td>
                          <Td align="right">
                            <button
                              type="button"
                              aria-expanded={expanded}
                              onClick={(e) => {
                                e.stopPropagation();
                                setExpandedOrderId(expanded ? null : ord.id);
                              }}
                              className="inline-flex items-center gap-0.5 text-micro font-medium text-accent hover:underline"
                            >
                              明细
                              <ChevronToggle open={expanded} />
                            </button>
                          </Td>
                        </tr>
                        {expanded ? (
                          <tr>
                            <td colSpan={7} className="border-b border-line bg-panelAlt px-3 py-2.5">
                              <div className="flex flex-wrap items-center justify-between gap-2 text-micro font-medium text-ink">
                                <span>硬风控与委托审计（委托号 {ord.client_order_id}）</span>
                                {ord.broker_order_id ? (
                                  <span className="num text-nano font-normal text-muted">
                                    外部单号：{ord.broker_order_id}
                                  </span>
                                ) : null}
                              </div>
                              {ord.risk_check && ord.risk_check.checks.length > 0 ? (
                                <div className="mt-1.5 grid gap-1.5 sm:grid-cols-2 lg:grid-cols-3">
                                  {ord.risk_check.checks.map((ck) => (
                                    <div
                                      key={ck.rule}
                                      className={clsx(
                                        "rounded border px-2 py-1 text-nano",
                                        ck.passed
                                          ? "border-positive/25 bg-panelSolid text-inkSoft"
                                          : "border-negative/35 bg-negativeSoft text-negative",
                                      )}
                                    >
                                      <span className="font-semibold">
                                        {ck.passed ? "✓" : "✕"} {ck.label}：
                                      </span>
                                      {ck.detail}
                                    </div>
                                  ))}
                                </div>
                              ) : (
                                <div className="mt-1.5 rounded border border-line bg-panelSolid px-2.5 py-1.5 text-nano text-inkSoft">
                                  {ord.reject_reason
                                    ? `说明：${ord.reject_reason}`
                                    : ord.note
                                      ? `备注：${ord.note}`
                                      : `当前状态：${sm.label}（该记录未附带逐项规则明细）。`}
                                </div>
                              )}
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </TableWrap>
            )}
          </Card>
        </div>
      ) : null}

      {/* ================================================= TAB 4: SHADOW TRADING & MORTALITY */}
      {tab === "shadow" ? (
        <div className="space-y-4">
          <ShadowAutopilotCockpit mode="full" onAfterRun={() => void loadAll(true)} />
          <ShadowAlphaArenaPanel
            refreshKey={refreshSignal}
            onAfterPrune={() => void loadAll(true)}
          />
          <ShadowTradingPanel
            refreshSignal={refreshSignal}
            onPromoteToBot={handlePromoteShadowToBot}
          />
        </div>
      ) : null}

      {/* ================================================= TAB 5: AUTONOMOUS BOTS & AI VETO */}
      {tab === "bots" ? (
        <TradingBotsPanel
          accounts={accounts}
          onOrdersChanged={() => loadAll(true)}
          refreshSignal={refreshSignal}
          prefillBot={botPrefill}
          onPrefillConsumed={() => setBotPrefill(null)}
        />
      ) : null}

      {/* ================================================= TAB 6: TRADE JOURNAL & REVIEW */}
      {tab === "journal" ? (
        <TradeJournalPanel accounts={accounts} refreshSignal={refreshSignal} />
      ) : null}

      {/* ================================================= TAB 7: CROSS-SYMBOL PORTFOLIO RISK RADAR */}
      {tab === "portfolio_risk" ? <PortfolioRiskRadarPanel /> : null}

      {/* ================================================= TAB 8: M4 ON-CHAIN SPOT DEX RISK GATE */}
      {tab === "onchain" ? <OnchainSpotRiskPanel /> : null}

      </MotionPanel>

      {/* Unified Anti-Misclick ConfirmDialog for All Destructive & LIVE Operations */}
      <ConfirmDialog
        open={confirmState !== null}
        tone={
          confirmState?.kind === "delete_account" ||
          confirmState?.kind === "enable_live_account" ||
          confirmState?.kind === "switch_live_auto" ||
          confirmState?.kind === "submit_live_order" ||
          (confirmState?.kind === "approve_order" && confirmState.ord.environment === "LIVE")
            ? "danger"
            : confirmState?.kind === "unlock_kill" || confirmState?.kind === "cancel_order"
              ? "warn"
              : "primary"
        }
        title={
          confirmState?.kind === "delete_account"
            ? `确认移除账户「${confirmState.acct.name}」？`
            : confirmState?.kind === "enable_live_account"
              ? `确认为实盘账户「${confirmState.acct.name}」开启交易权限？`
              : confirmState?.kind === "unlock_kill"
                ? "确认解除全局 Kill-Switch 急停锁定？"
                : confirmState?.kind === "switch_live_auto"
                  ? "确认切回「受控全自动实盘（LIVE_AUTO）」？"
                  : confirmState?.kind === "approve_order"
                    ? `确认批准执行 ${labelOrderSide(confirmState.ord.side)} ${confirmState.ord.symbol}？`
                    : confirmState?.kind === "cancel_order"
                      ? `确认驳回撤销 ${confirmState.ord.symbol} 待审委托？`
                      : "确认向实盘账户（LIVE）提交委托？"
        }
        description={
          confirmState?.kind === "delete_account" ? (
            `移除后该账户的加密 API 凭证将被永久清除，历史委托记录仍会保留用于审计。`
          ) : confirmState?.kind === "enable_live_account" ? (
            `开启后该实盘账户（${confirmState.acct.broker.toUpperCase()} · LIVE）将允许接收来自本终端的委托路由；下单仍受全局三档安全模式与硬风控闸门约束。`
          ) : confirmState?.kind === "unlock_kill" ? (
            <div className="space-y-1">
              <p>
                解除后系统将立即恢复运行模式：<strong>{modeInfo.label}</strong>。
              </p>
              <p className="text-micro text-muted">
                请确认引发急停的市场风险或策略异常已排查完毕；已暂停的机器人需手动重新启动。
              </p>
            </div>
          ) : confirmState?.kind === "switch_live_auto" ? (
            "切入「受控全自动实盘」后，通过硬风控与 AI Veto 的委托将自动发往实盘券商/交易所，不再经过人工确认队列。"
          ) : confirmState?.kind === "approve_order" ? (
            <div className="space-y-1">
              <p>
                目标账户：<strong>{confirmState.ord.broker.toUpperCase()} · {confirmState.ord.environment === "LIVE" ? "实盘 LIVE" : confirmState.ord.environment}</strong>
              </p>
              <p className="num">
                {labelOrderSide(confirmState.ord.side)} {confirmState.ord.symbol} · 数量 {confirmState.ord.quantity} @{" "}
                {fmtMoney(
                  confirmState.ord.limit_price || confirmState.ord.reference_price,
                  2,
                  inferCurrencyFromSymbol(confirmState.ord.symbol, confirmState.ord.currency),
                )}
                {confirmState.ord.stop_loss_price
                  ? ` · 止损 ${fmtMoney(confirmState.ord.stop_loss_price, 2, inferCurrencyFromSymbol(confirmState.ord.symbol, confirmState.ord.currency))}`
                  : ""}
              </p>
            </div>
          ) : confirmState?.kind === "cancel_order" ? (
            `撤销后该笔待确认委托将标记为已撤销，不会路由至券商或交易所。`
          ) : (
            <div className="space-y-1">
              <p>
                目标账户：<strong>{selectedOrderAccount?.name}</strong>（实盘 LIVE）。
              </p>
              <p className="num">
                {labelOrderSide(orderForm.side)} {normalizeSymbolInput(orderForm.symbol)} · 数量 {orderForm.quantity}
                {orderPreview.notional !== null
                  ? ` · 预计 ${fmtMoney(orderPreview.notional, 2, orderPreview.ccy)}`
                  : ""}
              </p>
            </div>
          )
        }
        confirmLabel={
          confirmState?.kind === "delete_account"
            ? "确认移除账户"
            : confirmState?.kind === "enable_live_account"
              ? "确认开启实盘交易权限"
              : confirmState?.kind === "unlock_kill"
                ? "确认解除急停"
                : confirmState?.kind === "switch_live_auto"
                  ? "确认切入全自动实盘"
                  : confirmState?.kind === "approve_order"
                    ? "确认批准执行"
                    : confirmState?.kind === "cancel_order"
                      ? "确认驳回撤销"
                      : "确认提交实盘校验"
        }
        cancelLabel="取消"
        loading={
          busyAcctId !== null ||
          togglingKill ||
          savingPolicy ||
          busyOrderId !== null ||
          submittingOrder
        }
        onConfirm={() => {
          if (!confirmState) return;
          if (confirmState.kind === "delete_account") executeDeleteAccount(confirmState.acct);
          else if (confirmState.kind === "enable_live_account") executeToggleAccountAccess(confirmState.acct);
          else if (confirmState.kind === "unlock_kill") executeKillSwitch(false);
          else if (confirmState.kind === "switch_live_auto") executeModeSwitch("LIVE_AUTO");
          else if (confirmState.kind === "approve_order") executeConfirmOrder(confirmState.ord);
          else if (confirmState.kind === "cancel_order") executeCancelOrder(confirmState.ord);
          else if (confirmState.kind === "submit_live_order") executeSubmitOrderIntent();
        }}
        onCancel={() => setConfirmState(null)}
      />
    </div>
  );
}

export default function TradingHubPage() {
  return (
    <Suspense fallback={<LoadingBlock label="正在初始化自动交易工作台…" rows={6} />}>
      <TradingHubInner />
    </Suspense>
  );
}
