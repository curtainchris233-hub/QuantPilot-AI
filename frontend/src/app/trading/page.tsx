"use client";

import dynamic from "next/dynamic";
import { Suspense, useCallback, useRef } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertOctagon,
  Coins,
  Grid3X3,
  RefreshCw,
  ShieldCheck,
  Trophy,
  Unlock,
  Wallet,
} from "lucide-react";
import { Collapsible, ConfirmDialog, MotionPanel } from "@/components/motion";
import {
  Button,
  Card,
  ErrorBlock,
  LoadingBlock,
  PageHead,
  Pill,
  SegmentedTabs,
  fmtMoney,
} from "@/components/ui";
import { inferCurrencyFromSymbol, labelOrderSide, normalizeSymbolInput } from "@/lib/format";
import {
  ExecutionSafetySummaryCard,
  TradingVisitorHub,
  type VisitorTradingTab,
} from "@/features/trading/TradingVisitorHub";
import { useTradingHubState } from "@/features/trading/useTradingHubState";
import { usePaperTradingState } from "@/features/trading/usePaperTradingState";
import { PaperTradingDashboard } from "@/features/trading/PaperTradingDashboard";
import type { TradingTab } from "@/features/trading/tradingHelpers";

const TradingAccountsTab = dynamic(
  () => import("@/features/trading/TradingAccountsTab").then((m) => m.TradingAccountsTab),
  { loading: () => <LoadingBlock label="正在加载多账户快照与虚拟盘…" rows={5} /> },
);
const TradingRiskTab = dynamic(
  () => import("@/features/trading/TradingRiskTab").then((m) => m.TradingRiskTab),
  { loading: () => <LoadingBlock label="正在加载三档安全模式与硬风控参数…" rows={5} /> },
);
const TradingOrdersTab = dynamic(
  () => import("@/features/trading/TradingOrdersTab").then((m) => m.TradingOrdersTab),
  { loading: () => <LoadingBlock label="正在加载委托队列与风控审计…" rows={5} /> },
);
const ShadowTradingPanel = dynamic(() => import("@/components/ShadowTradingPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载单标影子盘归档…" rows={5} />,
});
const ShadowAutopilotCockpit = dynamic(
  () => import("@/components/ShadowAutopilotCockpit").then((m) => m.ShadowAutopilotCockpit),
  { ssr: false, loading: () => <LoadingBlock label="正在加载自动影子驾驶舱…" rows={4} /> },
);
const ShadowAlphaArenaPanel = dynamic(
  () => import("@/components/ShadowAlphaArenaPanel").then((m) => m.ShadowAlphaArenaPanel),
  { ssr: false, loading: () => <LoadingBlock label="正在加载策略影子竞技场…" rows={4} /> },
);
const PortfolioRiskRadarPanel = dynamic(() => import("@/components/PortfolioRiskRadarPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载组合风控与相关性雷达…" rows={5} />,
});
const TradingBotsPanel = dynamic(() => import("@/components/TradingBotsPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载受控策略执行机器人…" rows={5} />,
});
const TradeJournalPanel = dynamic(() => import("@/components/TradeJournalPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载交易复盘与资金日志…" rows={5} />,
});
const OnchainSpotRiskPanel = dynamic(() => import("@/components/OnchainSpotRiskPanel"), {
  ssr: false,
  loading: () => <LoadingBlock label="正在加载链上现货风控模块…" rows={5} />,
});

function TradingHubInner() {
  const th = useTradingHubState();
  const paper = usePaperTradingState({
    enabled: th.ready && th.canAccessPrivate,
    refreshSignal: th.refreshSignal,
  });
  const managementRef = useRef<HTMLElement | null>(null);
  const openManagement = useCallback(
    (next?: TradingTab) => {
      if (next) th.setTab(next);
      window.requestAnimationFrame(() => {
        managementRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    },
    [th],
  );
  const {
    ready,
    canAccessPrivate,
    writeCaps,
    rawTab,
    tab,
    setTab,
    loading,
    refreshing,
    refreshSignal,
    error,
    overview,
    policy,
    pendingCount,
    accounts,
    modeInfo,
    togglingKill,
    killArmSeconds,
    setKillArmSeconds,
    botPrefill,
    setBotPrefill,
    confirmState,
    setConfirmState,
    selectedOrderAccount,
    orderForm,
    orderPreview,
    busyAcctId,
    savingPolicy,
    busyOrderId,
    submittingOrder,
    loadAll,
    handleGlobalRefresh,
    handleKillButtonClick,
    handlePromoteShadowToBot,
    executeDeleteAccount,
    executeToggleAccountAccess,
    executeKillSwitch,
    executeModeSwitch,
    executeConfirmOrder,
    executeCancelOrder,
    executeSubmitOrderIntent,
  } = th;

  if (!ready) {
    return (
      <div className="space-y-3">
        <PageHead
          stage="策略与执行 · 模拟跟单与风控"
          title="模拟交易（影子盘）与风控"
          subtitle="默认使用虚拟资金自动模拟下单、跟踪策略排行与组合风控压测，真实资金券商通道默认关闭锁定。"
        />
        <LoadingBlock label="正在核验模拟盘与风控访问模式…" rows={5} />
      </div>
    );
  }

  if (!canAccessPrivate) {
    const initialVTab: VisitorTradingTab =
      rawTab === "arena"
        ? "arena"
        : rawTab === "portfolio_risk"
          ? "portfolio_risk"
          : rawTab === "onchain" || rawTab === "risk"
            ? "onchain"
            : "overview";
    return <TradingVisitorHub initialTab={initialVTab} />;
  }

  return (
    <div className="space-y-3">
      <PaperTradingDashboard
        state={paper}
        policy={policy}
        overviewAccounts={accounts.map((acct) => ({
          environment: acct.environment,
          access_mode: acct.access_mode,
        }))}
        refreshing={refreshing || paper.refreshing}
        onRefresh={handleGlobalRefresh}
        onOpenManagement={openManagement}
      />

      <section
        ref={managementRef}
        id="trading-management"
        aria-label="账户与风控管理"
        className="space-y-3 border-t border-line pt-3"
      >
      {writeCaps.isLocalResearchMode ? (
        <div
          data-testid="local-research-trading-scope-banner"
          className="rounded-subcard border border-accent/35 bg-accentSoft/45 px-4 py-2.5 text-micro text-ink"
        >
          <div className="flex flex-wrap items-center gap-2 font-semibold text-accentStrong">
            <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden />
            <span>{writeCaps.bannerTitleZh}</span>
          </div>
          <p className="mt-1 text-nano leading-relaxed text-inkSoft">{writeCaps.bannerDescriptionZh}</p>
        </div>
      ) : (
        <div
          data-testid="page-admin-authorized-banner"
          className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-positive/35 bg-positiveSoft/50 px-4 py-2 text-micro text-positive"
        >
          <span className="inline-flex items-center gap-2 font-medium">
            <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden />
            <span>管理员已授权 · 共享模拟盘、风控策略与实盘闸门变更将自动写入审计日志</span>
          </span>
        </div>
      )}

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-h3 font-semibold tracking-tight text-ink">账户、委托与风控管理</h2>
          <p className="mt-0.5 max-w-[820px] text-nano leading-relaxed text-muted">
            集中管理多策略模拟交易（影子盘）、组合风控压测与券商账户；实盘变更需独立授权与硬风控校验，并写入审计日志。
            实盘通道默认关闭，本页第一屏不提供任何一键开启实盘的入口。
          </p>
        </div>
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

            <div className="flex items-center gap-1.5 border-l border-line pl-2.5">
              {policy?.kill_switch_active ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={handleKillButtonClick}
                  loading={togglingKill}
                  title={writeCaps.killSwitchLocalPaperOnly ? writeCaps.killSwitchLocalPaperNoteZh : undefined}
                  icon={<Unlock className="h-3.5 w-3.5 text-positive" aria-hidden />}
                >
                  {writeCaps.killSwitchLocalPaperOnly ? "解除模拟盘急停" : "解除急停锁定"}
                </Button>
              ) : killArmSeconds > 0 ? (
                <>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={handleKillButtonClick}
                    loading={togglingKill}
                    title={writeCaps.killSwitchLocalPaperOnly ? writeCaps.killSwitchLocalPaperNoteZh : undefined}
                    icon={<AlertOctagon className="h-3.5 w-3.5" aria-hidden />}
                  >
                    {writeCaps.killSwitchLocalPaperOnly
                      ? `再次点击确认模拟盘急停 (${killArmSeconds}s)`
                      : `再次点击确认急停 (${killArmSeconds}s)`}
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => setKillArmSeconds(0)}>
                    取消
                  </Button>
                </>
              ) : (
                <Button
                  variant="danger"
                  size="sm"
                  onClick={handleKillButtonClick}
                  loading={togglingKill}
                  title={writeCaps.killSwitchLocalPaperOnly ? writeCaps.killSwitchLocalPaperNoteZh : undefined}
                  icon={<AlertOctagon className="h-3.5 w-3.5" aria-hidden />}
                >
                  {writeCaps.killSwitchLocalPaperOnly ? "模拟盘急停 Kill-Switch" : "紧急急停 Kill-Switch"}
                </Button>
              )}
            </div>
        </div>
      </div>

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

      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <SegmentedTabs<"overview" | "arena" | "portfolio_risk" | "onchain">
            ariaLabel="模拟交易四维工作台"
            size="md"
            value={
              tab === "arena"
                ? "arena"
                : tab === "portfolio_risk"
                  ? "portfolio_risk"
                  : tab === "onchain" || tab === "risk"
                    ? "onchain"
                    : "overview"
            }
            onChange={(nextPrimary) => setTab(nextPrimary)}
            items={[
              { id: "overview", label: "组合总览与持仓", icon: <Wallet className="h-3.5 w-3.5" aria-hidden /> },
              { id: "arena", label: "多策略竞技榜单", icon: <Trophy className="h-3.5 w-3.5" aria-hidden /> },
              { id: "portfolio_risk", label: "组合风控与压测", icon: <Grid3X3 className="h-3.5 w-3.5" aria-hidden /> },
              { id: "onchain", label: "链上与执行风控", icon: <Coins className="h-3.5 w-3.5" aria-hidden /> },
            ]}
          />

          <div className="flex flex-wrap items-center gap-1.5 text-nano text-muted">
            <Link
              href="/signals?tab=formal"
              className="pressable rounded-pill border border-lineStrong bg-panelSolid px-2.5 py-0.5 font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
            >
              交易信号账本 →
            </Link>
            <Link
              href="/strategy"
              className="pressable rounded-pill border border-accent/35 bg-accentSoft px-2.5 py-0.5 font-medium text-accentStrong hover:underline"
            >
              策略实验室 →
            </Link>
          </div>
        </div>

        {/* 管理员专属执行与账户管理快捷条（保留全部私有 OMS 能力，不挤占 4 个主工作台页签） */}
        <div
          className="flex flex-wrap items-center gap-1.5 rounded-control border border-line bg-panelAlt px-2.5 py-1.5 text-nano"
          aria-label="管理员账户与风控子视图"
        >
          <span className="font-medium text-muted">管理子视图：</span>
          {(
            [
              { id: "onchain" as TradingTab, label: "链上现货六维风控" },
              { id: "risk" as TradingTab, label: "硬风控与实盘闸门" },
              { id: "accounts" as TradingTab, label: "多账户管理" },
              {
                id: "orders" as TradingTab,
                label: pendingCount > 0 ? `委托与审计 (${pendingCount})` : "委托与审计",
              },
              { id: "bots" as TradingTab, label: "策略机器人" },
              { id: "journal" as TradingTab, label: "复盘日志" },
            ] as const
          ).map((sub) => (
            <button
              key={sub.id}
              type="button"
              onClick={() => setTab(sub.id)}
              className={clsx(
                "pressable rounded-pill border px-2.5 py-0.5 font-medium transition-colors duration-fast",
                tab === sub.id
                  ? "border-accent bg-accent text-onAccent"
                  : "border-line bg-panelSolid text-inkSoft hover:border-accent/45",
              )}
            >
              {sub.label}
            </button>
          ))}
        </div>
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
        {tab === "overview" ? (
          <ShadowAutopilotCockpit mode="full" hideEmailCard onAfterRun={() => void loadAll(true)} />
        ) : null}
        {tab === "arena" ? (
          <ShadowAlphaArenaPanel refreshKey={refreshSignal} onAfterPrune={() => void loadAll(true)} />
        ) : null}
        {tab === "accounts" && overview ? <TradingAccountsTab th={th} /> : null}
        {tab === "risk" && policy ? <TradingRiskTab th={th} /> : null}
        {tab === "orders" ? <TradingOrdersTab th={th} /> : null}
        {tab === "shadow" ? (
          <div className="space-y-4">
            <ShadowAutopilotCockpit mode="full" hideEmailCard onAfterRun={() => void loadAll(true)} />
            <ShadowAlphaArenaPanel refreshKey={refreshSignal} onAfterPrune={() => void loadAll(true)} />
            <ShadowTradingPanel refreshSignal={refreshSignal} onPromoteToBot={handlePromoteShadowToBot} />
          </div>
        ) : null}
        {tab === "bots" ? (
          <TradingBotsPanel
            accounts={accounts}
            onOrdersChanged={() => loadAll(true)}
            refreshSignal={refreshSignal}
            prefillBot={botPrefill}
            onPrefillConsumed={() => setBotPrefill(null)}
          />
        ) : null}
        {tab === "journal" ? <TradeJournalPanel accounts={accounts} refreshSignal={refreshSignal} /> : null}
        {tab === "portfolio_risk" ? <PortfolioRiskRadarPanel /> : null}
        {tab === "onchain" ? (
          <div className="space-y-3.5">
            <OnchainSpotRiskPanel />
            <ExecutionSafetySummaryCard />
          </div>
        ) : null}
      </MotionPanel>

      </section>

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
                目标账户：
                <strong>
                  {confirmState.ord.broker.toUpperCase()} ·{" "}
                  {confirmState.ord.environment === "LIVE" ? "实盘 LIVE" : confirmState.ord.environment}
                </strong>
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
                {orderPreview.notional !== null ? ` · 预计 ${fmtMoney(orderPreview.notional, 2, orderPreview.ccy)}` : ""}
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
        loading={busyAcctId !== null || togglingKill || savingPolicy || busyOrderId !== null || submittingOrder}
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
    <Suspense
      fallback={
        <div className="space-y-3">
          <PageHead
            stage="策略与执行 · 模拟跟单与风控"
            title="模拟交易（影子盘）与风控"
            subtitle="默认使用虚拟资金自动模拟下单、跟踪策略排行与组合风控压测，真实资金券商通道默认关闭锁定。"
          />
          <LoadingBlock label="正在初始化模拟交易工作台…" rows={6} />
        </div>
      }
    >
      <TradingHubInner />
    </Suspense>
  );
}
