import type { RuntimeMode } from "@/lib/viewer";

export type TradingAccountScopeLike = {
  broker?: string | null;
  environment?: string | null;
};

export type TradingOrderScopeLike = {
  broker?: string | null;
  environment?: string | null;
};

export type TradingWriteCapabilities = {
  runtimeMode: RuntimeMode;
  isLocalResearchMode: boolean;
  /** Whether local_paper order intent / confirm / cancel are allowed. */
  canTradeLocalPaper: boolean;
  /** Whether non-local_paper / external broker / live accounts may receive orders. */
  canTradeExternalOrLive: boolean;
  /** Whether kill-switch button is enabled (scoped to local_paper in local_research). */
  canTriggerKillSwitch: boolean;
  killSwitchLocalPaperOnly: boolean;
  /** Broker account CRUD / test / sync. */
  canMutateAccounts: boolean;
  /** Risk policy / execution mode / unlock-live mutations. */
  canMutateRiskPolicy: boolean;
  canUnlockLive: boolean;
  /** OMS reconcile mutation. */
  canReconcileOrders: boolean;
  /** Autonomous trading bots CRUD / run mutations. */
  canMutateBots: boolean;
  /** Strategy live approval issue / revoke mutations. */
  canMutateApprovals: boolean;
  /** Onchain asset registry upsert mutation. */
  canMutateOnchainRegistry: boolean;
  canTradeAccount: (account?: TradingAccountScopeLike | null) => boolean;
  canTradeOrder: (order?: TradingOrderScopeLike | null) => boolean;
  bannerTitleZh: string;
  bannerDescriptionZh: string;
  frozenAdminReasonZh: string;
  frozenNonPaperOrderReasonZh: string;
  killSwitchLocalPaperNoteZh: string;
};

export function isLocalPaperAccountLike(target?: TradingAccountScopeLike | null): boolean {
  if (!target) return false;
  const broker = String(target.broker || "").trim().toLowerCase();
  const env = String(target.environment || "").trim().toUpperCase();
  return broker === "local_paper" && env === "PAPER";
}

/**
 * Single source of truth for `/trading` write controls across `local_research`,
 * `development`, and `cloud` modes. Matches `backend/security/local_auth.py`.
 */
export function resolveTradingWriteCapabilities(
  runtimeMode: RuntimeMode,
): TradingWriteCapabilities {
  const isLocalResearchMode = runtimeMode === "local_research";

  const canTradeAccount = (account?: TradingAccountScopeLike | null): boolean => {
    if (!isLocalResearchMode) return true;
    return isLocalPaperAccountLike(account);
  };

  const canTradeOrder = (order?: TradingOrderScopeLike | null): boolean => {
    if (!isLocalResearchMode) return true;
    return isLocalPaperAccountLike(order);
  };

  return {
    runtimeMode,
    isLocalResearchMode,
    canTradeLocalPaper: true,
    canTradeExternalOrLive: !isLocalResearchMode,
    canTriggerKillSwitch: true,
    killSwitchLocalPaperOnly: isLocalResearchMode,
    canMutateAccounts: !isLocalResearchMode,
    canMutateRiskPolicy: !isLocalResearchMode,
    canUnlockLive: !isLocalResearchMode,
    canReconcileOrders: !isLocalResearchMode,
    canMutateBots: !isLocalResearchMode,
    canMutateApprovals: !isLocalResearchMode,
    canMutateOnchainRegistry: !isLocalResearchMode,
    canTradeAccount,
    canTradeOrder,
    bannerTitleZh: "本地研究模式（local_research）· 仅开放本地模拟盘交易与急停",
    bannerDescriptionZh:
      "已放行本地模拟盘（local_paper）下单、确认、撤单与模拟盘急停；真实券商账户及账户接入/测试/同步、风控参数修改、实盘解锁、对账、策略机器人、实盘授权与链上登记已禁用。",
    frozenAdminReasonZh:
      "本地研究模式已禁用该管理/写操作（后端将返回 403 LOCAL_ADMIN_FORBIDDEN），仅允许在云端管理员或可写环境下执行。",
    frozenNonPaperOrderReasonZh:
      "本地研究模式仅放行本地模拟盘（local_paper）下单、确认与撤单，真实账户及外部券商账户已禁止操作。",
    killSwitchLocalPaperNoteZh:
      "本地研究模式下此急停仅作用于本地模拟盘（local_paper），用于冻结模拟盘新开仓并撤销模拟盘挂单，不会影响真实或云端账户。",
  };
}
