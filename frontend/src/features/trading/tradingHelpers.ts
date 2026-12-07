import type { BrokerAccountItem, ExecutionOrderItem } from "@/lib/api";
import { labelOrderStatus } from "@/lib/format";
import type { PillTone } from "@/components/ui";

export type TradingTab =
  | "overview"
  | "arena"
  | "portfolio_risk"
  | "onchain"
  | "accounts"
  | "risk"
  | "orders"
  | "shadow"
  | "bots"
  | "journal";

export const VALID_TABS: TradingTab[] = [
  "overview",
  "arena",
  "portfolio_risk",
  "onchain",
  "accounts",
  "risk",
  "orders",
  "shadow",
  "bots",
  "journal",
];

export const INPUT_CLS =
  "w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export function envTone(env: string): PillTone {
  if (env === "LIVE") return "negative";
  if (env === "TESTNET") return "caution";
  return "accent";
}

export function orderStatusMeta(status: string): { label: string; tone: PillTone } {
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

export type TradingConfirm =
  | { kind: "delete_account"; acct: BrokerAccountItem }
  | { kind: "enable_live_account"; acct: BrokerAccountItem }
  | { kind: "unlock_kill" }
  | { kind: "switch_live_auto" }
  | { kind: "approve_order"; ord: ExecutionOrderItem }
  | { kind: "cancel_order"; ord: ExecutionOrderItem }
  | { kind: "submit_live_order" };
