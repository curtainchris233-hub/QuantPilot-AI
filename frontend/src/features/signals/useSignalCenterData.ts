"use client";

import { useMemo } from "react";
import {
  fetchBars,
  fetchEngineFormalSignals,
  fetchHealth,
  fetchQuote,
  fetchShadowAutopilotStatus,
  type Bar,
  type EngineAutopilotStatusResponse,
  type EngineFormalSignalItem,
  type EngineFormalSignalsListResponse,
  type Quote,
} from "@/lib/api";
import { useResource, type UseResourceResult } from "@/hooks/useResource";
import {
  SIGNAL_DETAIL_INTERVALS,
  SIGNAL_LEDGER_LIMIT,
  actionsQueryForDirection,
  classificationQueryForScope,
  type SignalDetailInterval,
  type SignalDirectionFilter,
  type SignalMarketFilter,
  type SignalScope,
  type SignalStatusFilter,
} from "./signalTabs";

export {
  SIGNAL_LEDGER_LIMIT,
  deriveOverviewStats,
  deriveStrategyOptions,
  filterSignalsByDirection,
  resolveNotificationChannelState,
} from "./signalTabs";

export type SignalLedgerParams = {
  scope: SignalScope;
  market: SignalMarketFilter;
  status: SignalStatusFilter;
  deploymentId: number | null;
  /** 服务端分页：当前页从 offset 开始，limit 为本页条数。 */
  direction?: SignalDirectionFilter;
  offset?: number;
  limit?: number;
};

/**
 * 正式信号账本查询。
 * classification 永远由后端过滤（口径 → 真实枚举）；风险口径取 ALL 后按后端真实 action 精确筛选，
 * 因此分类字段不会被前端改写。
 */
export function useSignalLedger(
  params: SignalLedgerParams,
  options: { enabled?: boolean } = {},
): UseResourceResult<EngineFormalSignalsListResponse> {
  const classification = classificationQueryForScope(params.scope);
  const action = actionsQueryForDirection(params.direction ?? "ALL");
  return useResource<EngineFormalSignalsListResponse>({
    queryKey: [
      "signals",
      "ledger",
      {
        classification,
        status: params.status,
        market: params.market,
        deploymentId: params.deploymentId,
        action,
        offset: params.offset ?? 0,
        limit: params.limit ?? SIGNAL_LEDGER_LIMIT,
      },
    ],
    queryFn: async () =>
      fetchEngineFormalSignals({
        classification,
        opportunity_status: params.status,
        market: params.market === "ALL" ? undefined : params.market,
        deployment_id: params.deploymentId ?? undefined,
        action: action ?? undefined,
        offset: params.offset ?? 0,
        limit: params.limit ?? SIGNAL_LEDGER_LIMIT,
      }),
    freshness: "standard",
    enabled: options.enabled !== false,
  });
}

/** 统计卡口径：不受列表筛选影响的「有效期内 + 新触发」全集（与列表默认筛选同 queryKey，自动去重）。 */
export function useSignalOverview(): UseResourceResult<EngineFormalSignalsListResponse> {
  return useSignalLedger({
    scope: "ALL",
    market: "ALL",
    status: "ACTIVE_OR_NEW",
    deploymentId: null,
  });
}

export function useAutopilotStatus(): UseResourceResult<EngineAutopilotStatusResponse> {
  return useResource<EngineAutopilotStatusResponse>({
    queryKey: ["signals", "autopilot-status"],
    queryFn: async () => fetchShadowAutopilotStatus(),
    freshness: "slow",
  });
}

export function useSignalQuote(symbol: string | null): UseResourceResult<Quote> {
  return useResource<Quote>({
    queryKey: ["signals", "quote", symbol || ""],
    queryFn: async ({ signal }) => fetchQuote(String(symbol), false, { signal }),
    freshness: "realtime",
    enabled: Boolean(symbol),
  });
}

/** 详情 K 线：与个股详情页同源（/api/market/bars），只取收盘价口径的日/周/月线。 */
export function useSignalBars(
  symbol: string | null,
  interval: SignalDetailInterval,
): UseResourceResult<Bar[]> {
  const spec =
    SIGNAL_DETAIL_INTERVALS.find((item) => item.id === interval) ?? SIGNAL_DETAIL_INTERVALS[0];
  return useResource<Bar[]>({
    queryKey: ["signals", "bars", symbol || "", interval],
    queryFn: async ({ signal }) => fetchBars(String(symbol), spec.period, interval, { signal }),
    freshness: "slow",
    enabled: Boolean(symbol),
  });
}

/** 选中信号：列表里找不到时回落到第一行，保证右侧详情始终对应可点中的列表项。 */
export function useSelectedSignal(
  items: EngineFormalSignalItem[],
  signalUid: string | null,
): EngineFormalSignalItem | null {
  return useMemo(() => {
    if (!signalUid) return items[0] || null;
    return items.find((item) => item.signal_uid === signalUid) || items[0] || null;
  }, [items, signalUid]);
}

/** 通知通道状态：只认后端 subsystems_v2.notification_channels，没读到就是未知。 */
export function useSignalHealth() {
  return useResource<Awaited<ReturnType<typeof fetchHealth>>>({
    queryKey: ["signals", "settings-health"],
    queryFn: async () => fetchHealth(),
    freshness: "slow",
  });
}
