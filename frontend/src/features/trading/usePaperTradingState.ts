"use client";

/**
 * 06 模拟交易 — 影子策略组合数据层。
 *
 * 数据来源（全部为现有后端接口，不新增契约）：
 * - `/api/engine/autopilot/status`：模拟车队总览、部署清单、真实汇率、成交与拦截统计
 * - `/api/engine/autopilot/arena`：策略排行真实评分与分层
 * - `/api/engine/autopilot/monitor-feed`：实时巡检（L1 风控离场 / L2 调仓 / L3 异动）
 * - `/api/engine/deployments/{id}/virtual-account`：每套影子策略的逐日净值、持仓、成交流水
 *
 * 逐个账本请求带并发上限；任何单账本失败都只标记该账本「不可用」，不让整页进入错误态。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchEngineVirtualAccount,
  fetchShadowArena,
  fetchShadowAutopilotStatus,
  fetchShadowMonitorFeed,
  type EngineAutopilotStatusResponse,
  type EngineShadowArenaResponse,
  type EngineShadowMonitorFeedResponse,
} from "@/lib/api";
import { buildCompositeQueryKey } from "@/lib/queryClient";
import { useResource } from "@/hooks/useResource";
import {
  buildFleet,
  buildFleetAggregate,
  buildRiskAlerts,
  deploymentsInScope,
  mapWithConcurrency,
  type FleetAccountState,
  type FleetAggregate,
  type FleetDeployment,
  type FleetScope,
  type RiskAlertRow,
} from "./paperTradingHelpers";

const STATUS_KEY = buildCompositeQueryKey({ domain: "paper.trading.status" });
const ARENA_KEY = buildCompositeQueryKey({ domain: "paper.trading.arena" });
const FEED_KEY = buildCompositeQueryKey({ domain: "paper.trading.monitor" });

const LEDGER_CONCURRENCY = 5;

export type PaperTradingState = {
  scope: FleetScope;
  setScope: (next: FleetScope) => void;
  enabled: boolean;
  /** 首次加载（总览接口）未完成。 */
  loading: boolean;
  /** 任一数据源刷新中。 */
  refreshing: boolean;
  /** 总览接口错误信息。 */
  error: string | null;
  /** 影子账本逐日净值加载中（组合净值曲线 / 持仓 / 成交依赖）。 */
  ledgerLoading: boolean;
  status: EngineAutopilotStatusResponse | null;
  arena: EngineShadowArenaResponse | null;
  feed: EngineShadowMonitorFeedResponse | null;
  fleet: FleetDeployment[];
  scopedDeployments: FleetDeployment[];
  aggregate: FleetAggregate | null;
  alerts: RiskAlertRow[];
  failedLedgerIds: number[];
  /** 组合净值曲线不可用的原因（真实缺口，不是占位）。 */
  curveGapReason: string | null;
  refresh: () => Promise<void>;
};

export function usePaperTradingState(options: { enabled: boolean; refreshSignal?: number }): PaperTradingState {
  const { enabled, refreshSignal = 0 } = options;
  const [scope, setScope] = useState<FleetScope>("all");
  const [accounts, setAccounts] = useState<Record<number, FleetAccountState | null>>({});
  const [failedLedgerIds, setFailedLedgerIds] = useState<number[]>([]);
  const [ledgerLoading, setLedgerLoading] = useState(false);
  const [ledgerRefresh, setLedgerRefresh] = useState(0);

  const statusResource = useResource<EngineAutopilotStatusResponse>({
    queryKey: STATUS_KEY,
    queryFn: () => fetchShadowAutopilotStatus(),
    enabled,
    freshness: "standard",
  });
  const arenaResource = useResource<EngineShadowArenaResponse>({
    queryKey: ARENA_KEY,
    queryFn: () => fetchShadowArena(),
    enabled,
    freshness: "standard",
  });
  const feedResource = useResource<EngineShadowMonitorFeedResponse>({
    queryKey: FEED_KEY,
    queryFn: () => fetchShadowMonitorFeed({ include_anomalies: true }),
    enabled,
    freshness: "standard",
  });

  const status = statusResource.data ?? null;
  const arena = arenaResource.data ?? null;
  const feed = feedResource.data ?? null;

  const { deployments: fleet, cnyRate } = useMemo(() => buildFleet(status), [status]);
  const scopedDeployments = useMemo(() => deploymentsInScope(fleet, scope), [fleet, scope]);
  const ledgerTargetsKey = useMemo(
    () =>
      fleet
        .filter((dep) => dep.hasLedger || Number(dep.total_virtual_trades) > 0)
        .map((dep) => dep.id)
        .join(","),
    [fleet],
  );

  /* ------------------------- 逐账本净值 / 持仓 / 成交 ------------------------- */
  useEffect(() => {
    if (!enabled || !status || ledgerTargetsKey === "") {
      setAccounts({});
      setFailedLedgerIds([]);
      return;
    }
    let cancelled = false;
    const ids = ledgerTargetsKey
      .split(",")
      .map((raw) => Number(raw))
      .filter((id) => Number.isFinite(id) && id > 0);
    setLedgerLoading(true);
    void mapWithConcurrency(ids, LEDGER_CONCURRENCY, async (id) => {
      try {
        const data = await fetchEngineVirtualAccount(id);
        return {
          id,
          ok: Boolean(data && data.deployment && Array.isArray(data.equity_curve)),
          state: {
            deploymentId: id,
            curve: Array.isArray(data?.equity_curve) ? data.equity_curve : [],
            positions: Array.isArray(data?.positions) ? data.positions : [],
            orders: Array.isArray(data?.orders) ? data.orders : [],
            disclosures: Array.isArray(data?.disclosures_zh) ? data.disclosures_zh : [],
            constantLedger: !Array.isArray(data?.equity_curve) || data.equity_curve.length === 0,
          } satisfies FleetAccountState,
        };
      } catch {
        return { id, ok: false, state: null };
      }
    }).then((results) => {
      if (cancelled) return;
      const next: Record<number, FleetAccountState | null> = {};
      const failed: number[] = [];
      for (const item of results) {
        next[item.id] = item.ok ? item.state : null;
        if (!item.ok) failed.push(item.id);
      }
      setAccounts(next);
      setFailedLedgerIds(failed);
      setLedgerLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [enabled, status, ledgerTargetsKey, ledgerRefresh]);

  /* -------------------------------- 聚合结果 -------------------------------- */
  const aggregate = useMemo<FleetAggregate | null>(() => {
    if (!status) return null;
    return buildFleetAggregate({
      deployments: scopedDeployments,
      accounts,
      cnyRate,
      status,
      arena,
      scope,
      failedLedgerIds,
    });
  }, [status, scopedDeployments, accounts, cnyRate, arena, scope, failedLedgerIds]);

  const alerts = useMemo(() => buildRiskAlerts(feed, aggregate), [feed, aggregate]);

  const curveGapReason = useMemo(() => {
    if (!status) return "模拟组合总览未加载";
    if (!aggregate) return "模拟组合数据不可用";
    if (aggregate.totalCount === 0) return "当前范围没有影子策略账本";
    if (aggregate.ledgerCount === 0) {
      return ledgerLoading ? "正在读取影子策略逐日净值…" : "后端未返回任何逐日净值序列";
    }
    if (aggregate.failedLedgerIds.length > 0) {
      return `${aggregate.failedLedgerIds.length} 套账本净值读取失败，曲线按可用账本绘制`;
    }
    if (aggregate.curve.length < 2) return "可用净值点不足 2 个";
    return null;
  }, [status, aggregate, ledgerLoading]);

  const refresh = useCallback(async () => {
    setLedgerRefresh((tick) => tick + 1);
    await Promise.all([statusResource.refetch(), arenaResource.refetch(), feedResource.refetch()]);
  }, [statusResource, arenaResource, feedResource]);

  // 页面级「刷新总览」通过 refreshSignal 广播；忽略初始 0，避免首屏重复请求。
  useEffect(() => {
    if (refreshSignal > 0 && enabled) {
      void refresh();
    }
    // refresh 内部使用 React Query 的稳定 refetch，不需要作为依赖触发重复请求。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshSignal, enabled]);

  const refreshing =
    statusResource.refreshing ||
    arenaResource.refreshing ||
    feedResource.refreshing ||
    ledgerLoading;

  return {
    scope,
    setScope: (next) => setScope(next),
    enabled,
    loading: statusResource.loading,
    refreshing,
    error: statusResource.errorMessage,
    ledgerLoading,
    status,
    arena,
    feed,
    fleet,
    scopedDeployments,
    aggregate,
    alerts,
    failedLedgerIds,
    curveGapReason,
    refresh,
  };
}
