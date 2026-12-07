"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import clsx from "clsx";
import {
  Activity,
  BarChart3,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  ApiError,
  fetchEngineDeployments,
  fetchEngineDeviationAudit,
  fetchEngineFormalSignals,
  fetchSignalCalibration,
  type EngineDeploymentItem,
  type EngineDeviationOwnershipAuditResponse,
  type EngineFormalSignalItem,
  type EngineFormalSignalsListResponse,
  type SignalCalibrationReportResponse,
} from "@/lib/api";
import { BrierCalibrationCard } from "@/components/BrierCalibrationCard";
import { InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  inferCurrencyFromSymbol,
  type PillTone,
} from "@/components/ui";
import {
  MIN_WIN_RATE_SAMPLES,
  formatWinRateText,
  labelClassificationZh,
  resolveSignalDirection,
} from "./signalTabs";

type ValidationFilter = "ALL" | "FORMAL" | "RESEARCH_OBSERVE" | "RISK_BLOCKED";

function isRiskOrBlockedSignal(item: EngineFormalSignalItem): boolean {
  const act = String(item.action || "").toUpperCase();
  const exec = String(item.execution_status || "").toUpperCase();
  return (
    act === "RISK_STOP" ||
    exec === "BLOCKED_BY_GUARDIAN" ||
    exec === "VIRTUAL_REJECTED" ||
    exec === "DATA_BLOCKED"
  );
}

function outcomeMeta(status?: string | null): { label: string; tone: PillTone } {
  switch (String(status || "").toUpperCase()) {
    case "EVALUATED":
      return { label: "已完整结算", tone: "positive" };
    case "PARTIAL":
      return { label: "5 日已结 · 20 日跟踪中", tone: "accent" };
    case "PENDING_WINDOW":
      return { label: "窗口观察中", tone: "neutral" };
    case "MISSING_DATA":
      return { label: "行情缺失", tone: "caution" };
    default:
      return { label: "待结算", tone: "neutral" };
  }
}

function guardianStateMeta(state?: string | null): { label: string; tone: PillTone } {
  switch (String(state || "").toUpperCase()) {
    case "HEALTHY":
      return { label: "风控健康", tone: "positive" };
    case "WATCH":
      return { label: "回撤观察", tone: "caution" };
    case "PAUSED_BY_GUARDIAN":
      return { label: "风控已暂停", tone: "negative" };
    case "RETIRED":
      return { label: "已退役", tone: "neutral" };
    default:
      return { label: "待评估", tone: "neutral" };
  }
}

function rejectionReasonZh(key: string): string {
  const upper = key.toUpperCase();
  if (upper.includes("GUARDIAN")) return "回撤守护暂停新开仓";
  if (upper.includes("DATA") || upper.includes("STALE")) return "行情缺失或过期拦截";
  if (upper.includes("CASH") || upper.includes("BUYING_POWER")) return "虚拟可用资金不足";
  if (upper.includes("LIMIT") || upper.includes("CAP") || upper.includes("WEIGHT")) return "单标仓位上限拦截";
  if (upper.includes("STOP") || upper.includes("RISK")) return "风控止损规则拦截";
  if (upper.includes("COOLDOWN") || upper.includes("STREAK")) return "连亏冷静期拦截";
  return "风控规则拦截";
}

function fmtSignedPct(val?: number | null): string {
  if (val == null || !Number.isFinite(val)) return "—";
  return `${val >= 0 ? "+" : ""}${val.toFixed(2)}%`;
}

export function SignalValidationBoard({ refreshKey = 0 }: { refreshKey?: number }) {
  const [filter, setFilter] = useState<ValidationFilter>("ALL");

  const [ledger, setLedger] = useState<EngineFormalSignalsListResponse | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState(true);
  const [ledgerError, setLedgerError] = useState<string | null>(null);

  const [calibration, setCalibration] = useState<SignalCalibrationReportResponse | null>(null);
  const [calLoading, setCalLoading] = useState(true);

  const [deployments, setDeployments] = useState<EngineDeploymentItem[]>([]);
  const [audit, setAudit] = useState<EngineDeviationOwnershipAuditResponse | null>(null);
  const [auditLoading, setAuditLoading] = useState(true);

  const loadAll = useCallback(async () => {
    setLedgerLoading(true);
    setCalLoading(true);
    setAuditLoading(true);
    setLedgerError(null);

    const [sigRes, calRes, depRes, auditRes] = await Promise.allSettled([
      fetchEngineFormalSignals({
        classification: "ALL",
        opportunity_status: "ALL",
        limit: 120,
      }),
      fetchSignalCalibration({ days: 90 }),
      fetchEngineDeployments(),
      fetchEngineDeviationAudit(),
    ]);

    if (sigRes.status === "fulfilled") {
      setLedger(sigRes.value);
    } else {
      setLedgerError((sigRes.reason as ApiError)?.message || "读取历史信号验证明细失败");
    }
    setLedgerLoading(false);

    if (calRes.status === "fulfilled") {
      setCalibration(calRes.value);
    } else {
      setCalibration(null);
    }
    setCalLoading(false);

    if (depRes.status === "fulfilled") {
      setDeployments(Array.isArray(depRes.value.items) ? depRes.value.items : []);
    }
    if (auditRes.status === "fulfilled") {
      setAudit(auditRes.value);
    } else {
      setAudit(null);
    }
    setAuditLoading(false);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll, refreshKey]);

  const allItems = useMemo(() => (Array.isArray(ledger?.items) ? ledger!.items : []), [ledger]);

  const categoryCounts = useMemo(() => {
    let formal = 0;
    let research = 0;
    let riskBlocked = 0;
    for (const item of allItems) {
      if (isRiskOrBlockedSignal(item)) {
        riskBlocked += 1;
      } else if (String(item.classification || "").toUpperCase() === "FORMAL") {
        formal += 1;
      } else {
        research += 1;
      }
    }
    return { total: allItems.length, formal, research, riskBlocked };
  }, [allItems]);

  const filteredItems = useMemo(() => {
    return allItems.filter((item) => {
      if (filter === "ALL") return true;
      if (filter === "RISK_BLOCKED") return isRiskOrBlockedSignal(item);
      if (filter === "FORMAL") {
        return String(item.classification || "").toUpperCase() === "FORMAL" && !isRiskOrBlockedSignal(item);
      }
      return String(item.classification || "").toUpperCase() === "RESEARCH_OBSERVE" && !isRiskOrBlockedSignal(item);
    });
  }, [allItems, filter]);

  const posterior = ledger?.posterior_stats;
  const eval5Count = posterior?.evaluated_5d_count ?? 0;
  const eval20Count = posterior?.evaluated_20d_count ?? 0;
  const winRate5Text = formatWinRateText(posterior?.win_rate_5d_pct, eval5Count);
  const winRate20Text = formatWinRateText(posterior?.win_rate_20d_pct, eval20Count);

  const execAudit = audit?.virtual_execution_audit;
  const guardianAlerts = audit?.guardian_alerts ?? [];
  const rejectionEntries = Object.entries(execAudit?.rejection_breakdown || {}).filter(
    ([, count]) => Number(count) > 0,
  );

  return (
    <div className="space-y-4" data-testid="signal-validation-board">
      {/* ================================================================= */}
      {/* 1. 已结算信号 5 日 / 20 日事后收益与验证明细                         */}
      {/* ================================================================= */}
      <Card>
        <CardHeader
          className="!px-4 !pb-2.5 !pt-3"
          title={
            <span className="flex flex-wrap items-center gap-2">
              <BarChart3 className="h-4 w-4 text-accent" aria-hidden />
              <span>历史信号事后验证（5 日 / 20 日收益明细）</span>
              <InfoTip text="按信号触发次日起的实际闭合日线自动核算 5 日与 20 日事后收益，清晰区分正式信号、研究观察与风控拦截记录；当已结算样本不足 10 笔时仅展示样本数与均收益，不展示误导性胜率百分比。" />
            </span>
          }
          description="只按闭合日线事后检验，绝不修改历史触发价与信号级别。"
          aside={
            <Button
              size="sm"
              variant="secondary"
              loading={ledgerLoading}
              icon={<RefreshCw className="h-3.5 w-3.5" aria-hidden />}
              onClick={() => void loadAll()}
            >
              刷新验证
            </Button>
          }
        />

        <div className="space-y-3 border-t border-line p-4">
          {/* 4 枚事后统计概览 */}
          <div className="num grid grid-cols-2 gap-2.5 lg:grid-cols-4">
            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">5 日事后收益 / 命中率</div>
              <div
                className={clsx(
                  "mt-1 text-body font-bold",
                  (posterior?.avg_ret_5d_pct ?? 0) >= 0 ? "text-up" : "text-down",
                )}
              >
                {fmtSignedPct(posterior?.avg_ret_5d_pct)}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                已结 {eval5Count} 笔 ·{" "}
                {winRate5Text ? `胜率 ${winRate5Text}` : `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">20 日事后收益 / 命中率</div>
              <div
                className={clsx(
                  "mt-1 text-body font-bold",
                  (posterior?.avg_ret_20d_pct ?? 0) >= 0 ? "text-up" : "text-down",
                )}
              >
                {fmtSignedPct(posterior?.avg_ret_20d_pct)}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                已结 {eval20Count} 笔 ·{" "}
                {winRate20Text ? `胜率 ${winRate20Text}` : `样本不足（<${MIN_WIN_RATE_SAMPLES} 笔）`}
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">信号分类分布</div>
              <div className="mt-1 text-body font-bold text-ink">
                正式 {categoryCounts.formal} · 观察 {categoryCounts.research}
              </div>
              <div className="mt-0.5 text-nano text-muted">
                共归档 {categoryCounts.total} 条策略信号
              </div>
            </div>

            <div className="rounded-subcard border border-line bg-panelSolid p-3">
              <div className="text-nano text-muted">风控拦截 / 止损退出</div>
              <div className="mt-1 text-body font-bold text-caution">
                {categoryCounts.riskBlocked} 条
              </div>
              <div className="mt-0.5 text-nano text-muted">
                含回撤守护拦截与触发止损记录
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <SegmentedTabs<ValidationFilter>
              ariaLabel="按信号类别筛选历史验证明细"
              size="sm"
              value={filter}
              onChange={setFilter}
              items={[
                { id: "ALL", label: `全部 (${categoryCounts.total})` },
                { id: "FORMAL", label: `正式信号 (${categoryCounts.formal})` },
                { id: "RESEARCH_OBSERVE", label: `研究观察 (${categoryCounts.research})` },
                { id: "RISK_BLOCKED", label: `风控拦截 (${categoryCounts.riskBlocked})` },
              ]}
            />
            <span className="text-nano text-muted">
              显示最近 {Math.min(filteredItems.length, 30)} 条（共 {filteredItems.length} 条）
            </span>
          </div>

          {ledgerLoading && !ledger ? (
            <LoadingBlock label="正在核算历史信号 5 日/20 日事后表现…" rows={4} />
          ) : ledgerError && !ledger ? (
            <ErrorBlock title="历史信号明细加载失败" message={ledgerError} onRetry={() => void loadAll()} />
          ) : filteredItems.length === 0 ? (
            <EmptyBlock
              title="当前分类下暂无历史信号记录"
              description="当模拟策略触发新信号并走完 5 日/20 日观察窗口后，事后收益将自动归档至此。"
            />
          ) : (
            <TableWrap>
              <thead>
                <tr>
                  <Th>标的 / 策略</Th>
                  <Th>类别与方向</Th>
                  <Th>触发日 / 参考价</Th>
                  <Th align="right">5 日收益</Th>
                  <Th align="right">20 日收益</Th>
                  <Th align="right">20 日浮盈 / 浮亏</Th>
                  <Th align="right">验证状态</Th>
                </tr>
              </thead>
              <tbody>
                {filteredItems.slice(0, 30).map((item) => {
                  const clsMeta = labelClassificationZh(item.classification);
                  const dirMeta = resolveSignalDirection(item.action);
                  const blocked = isRiskOrBlockedSignal(item);
                  const outMeta = outcomeMeta(item.outcome_status);
                  const ccy = inferCurrencyFromSymbol(item.symbol);
                  return (
                    <tr
                      key={item.signal_uid}
                      className="transition-colors duration-fast hover:bg-accent/[0.04]"
                    >
                      <Td>
                        <div className="flex items-center gap-1.5">
                          <Link
                            href={`/stock/${encodeURIComponent(item.symbol)}`}
                            className="num font-bold text-ink hover:text-accentStrong hover:underline"
                          >
                            {item.symbol}
                          </Link>
                          <span className="truncate text-nano text-muted">{item.symbol_name}</span>
                        </div>
                        <div className="mt-0.5 max-w-[14rem] truncate text-nano text-muted">
                          {item.strategy_name_zh}
                        </div>
                      </Td>
                      <Td>
                        <div className="flex flex-wrap items-center gap-1">
                          {blocked ? (
                            <Badge tone="negative">风控拦截</Badge>
                          ) : (
                            <Badge tone={clsMeta.tone}>{clsMeta.label}</Badge>
                          )}
                          <Badge tone={dirMeta.tone}>{dirMeta.label}</Badge>
                        </div>
                      </Td>
                      <Td className="num text-micro">
                        <div className="text-ink">{item.bar_date}</div>
                        <div className="text-nano text-muted">
                          {fmtMoney(item.reference_price, 2, ccy)}
                        </div>
                      </Td>
                      <Td
                        align="right"
                        className={clsx(
                          "num font-semibold",
                          item.ret_5d_pct == null
                            ? "text-muted"
                            : item.ret_5d_pct >= 0
                              ? "text-up"
                              : "text-down",
                        )}
                      >
                        {fmtSignedPct(item.ret_5d_pct)}
                      </Td>
                      <Td
                        align="right"
                        className={clsx(
                          "num font-semibold",
                          item.ret_20d_pct == null
                            ? "text-muted"
                            : item.ret_20d_pct >= 0
                              ? "text-up"
                              : "text-down",
                        )}
                      >
                        {fmtSignedPct(item.ret_20d_pct)}
                      </Td>
                      <Td align="right" className="num text-nano">
                        <span className="text-up">{fmtSignedPct(item.mfe_20d_pct)}</span>
                        <span className="mx-1 text-muted">/</span>
                        <span className="text-down">{fmtSignedPct(item.mae_20d_pct)}</span>
                      </Td>
                      <Td align="right">
                        <Pill tone={outMeta.tone}>{outMeta.label}</Pill>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </TableWrap>
          )}
        </div>
      </Card>

      {/* ================================================================= */}
      {/* 2. 策略命中率与 Brier 校准曲线                                      */}
      {/* ================================================================= */}
      <Card>
        <CardHeader
          className="!px-4 !pb-2.5 !pt-3"
          title={
            <span className="flex flex-wrap items-center gap-2">
              <Scale className="h-4 w-4 text-accent" aria-hidden />
              <span>策略命中率与概率校准曲线</span>
            </span>
          }
          description="对照预测胜率区间与真实结算命中率，满 20 笔样本后启用「只降不升」的保守概率校准。"
        />
        <div className="border-t border-line p-4">
          {calLoading ? (
            <LoadingBlock label="正在读取历史概率校准统计…" rows={3} />
          ) : calibration ? (
            <BrierCalibrationCard calibration={calibration} />
          ) : (
            <EmptyBlock
              title="暂无历史概率校准样本"
              description="待策略信号完成止盈/止损结算窗口后，将自动展示各概率分桶的真实命中率与 Brier 得分。"
            />
          )}
        </div>
      </Card>

      {/* ================================================================= */}
      {/* 3. 模拟部署偏差审计与风控拦截复盘                                   */}
      {/* ================================================================= */}
      <Card>
        <CardHeader
          className="!px-4 !pb-2.5 !pt-3"
          title={
            <span className="flex flex-wrap items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-accent" aria-hidden />
              <span>模拟部署偏差审计与风控拦截复盘</span>
              <InfoTip text="追踪每套运行中模拟策略的信号参考价与次日开盘模拟成交价之间的滑点偏离（基点 bps），并复盘回撤红线暂停与风控拦截原因。" />
            </span>
          }
          description="核验模拟盘执行滑点、信号到成交偏离及各策略回撤守护状态。"
          aside={
            <Button size="sm" variant="ghost" href="/trading">
              查看模拟交易详情 →
            </Button>
          }
        />

        <div className="space-y-3 border-t border-line p-4">
          {auditLoading && !audit && deployments.length === 0 ? (
            <LoadingBlock label="正在拉取部署偏差审计与风控拦截记录…" rows={3} />
          ) : (
            <>
              {execAudit ? (
                <div className="num grid grid-cols-2 gap-2.5 lg:grid-cols-4">
                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="text-nano text-muted">模拟委托（成交 / 拦截）</div>
                    <div className="mt-1 text-body font-bold text-ink">
                      {execAudit.filled_count ?? 0} /{" "}
                      <span className="text-caution">{execAudit.rejected_count ?? 0}</span>
                    </div>
                    <div className="mt-0.5 text-nano text-muted">
                      总模拟委托 {execAudit.total_orders ?? 0} 笔
                    </div>
                  </div>
                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="text-nano text-muted">平均开盘滑点</div>
                    <div className="mt-1 text-body font-bold text-ink">
                      {execAudit.avg_open_slippage_bps != null
                        ? `${execAudit.avg_open_slippage_bps.toFixed(1)} 基点`
                        : "—"}
                    </div>
                    <div className="mt-0.5 text-nano text-muted">
                      最大单笔{" "}
                      {execAudit.max_open_slippage_bps != null
                        ? `${execAudit.max_open_slippage_bps.toFixed(1)} 基点`
                        : "—"}
                    </div>
                  </div>
                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="text-nano text-muted">信号至成交平均偏离</div>
                    <div className="mt-1 text-body font-bold text-ink">
                      {execAudit.avg_signal_to_fill_bps != null
                        ? `${execAudit.avg_signal_to_fill_bps.toFixed(1)} 基点`
                        : "—"}
                    </div>
                    <div className="mt-0.5 text-nano text-muted">含隔夜跳空与成交滑点</div>
                  </div>
                  <div className="rounded-subcard border border-line bg-panelSolid p-3">
                    <div className="text-nano text-muted">风控守护触发</div>
                    <div
                      className={clsx(
                        "mt-1 text-body font-bold",
                        guardianAlerts.length > 0 ? "text-negative" : "text-positive",
                      )}
                    >
                      {guardianAlerts.length > 0 ? `${guardianAlerts.length} 套预警` : "全部正常"}
                    </div>
                    <div className="mt-0.5 text-nano text-muted">
                      监控中模拟部署 {deployments.length} 套
                    </div>
                  </div>
                </div>
              ) : (
                <Notice tone="info" title="偏差审计摘要">
                  <span className="text-micro">
                    当前以公开快照模式展示运行中模拟部署的回撤守护状态；完整逐笔滑点明细由云端对账流水线定时归档。
                  </span>
                </Notice>
              )}

              {guardianAlerts.length > 0 || rejectionEntries.length > 0 ? (
                <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
                  {guardianAlerts.length > 0 ? (
                    <div className="space-y-1.5 rounded-subcard border border-caution/35 bg-cautionSoft/35 p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <ShieldAlert className="h-3.5 w-3.5 text-caution" aria-hidden />
                        <span>回撤守护告警复盘</span>
                      </div>
                      <ul className="space-y-1 text-nano text-inkSoft">
                        {guardianAlerts.map((g) => (
                          <li key={g.deployment_id} className="flex flex-wrap items-center justify-between gap-1">
                            <span className="font-medium text-ink">{g.name_zh}</span>
                            <span className="num text-negative">
                              回撤 -{g.max_drawdown_pct.toFixed(1)}% / 红线 -{g.max_allowed_dd_pct}%
                            </span>
                            {g.reason_zh ? (
                              <span className="w-full text-muted">{g.reason_zh}</span>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {rejectionEntries.length > 0 ? (
                    <div className="space-y-1.5 rounded-subcard border border-line bg-panelAlt/45 p-3">
                      <div className="flex items-center gap-1.5 text-micro font-semibold text-ink">
                        <Activity className="h-3.5 w-3.5 text-accent" aria-hidden />
                        <span>风控拦截原因分布</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {rejectionEntries.map(([reasonKey, count]) => (
                          <Badge key={reasonKey} tone="caution">
                            {rejectionReasonZh(reasonKey)} · {count} 笔
                          </Badge>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}

              {deployments.length > 0 ? (
                <TableWrap>
                  <thead>
                    <tr>
                      <Th>模拟部署策略</Th>
                      <Th align="right">累计收益</Th>
                      <Th align="right">最大回撤 / 红线</Th>
                      <Th align="right">模拟成交 / 信号</Th>
                      <Th align="right">守护状态</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {deployments.slice(0, 10).map((dep) => {
                      const guard = guardianStateMeta(dep.guardian_state);
                      const ddRatio =
                        dep.max_allowed_dd_pct > 0
                          ? dep.max_drawdown_pct / dep.max_allowed_dd_pct
                          : 0;
                      return (
                        <tr
                          key={dep.id}
                          className="transition-colors duration-fast hover:bg-accent/[0.04]"
                        >
                          <Td>
                            <div className="font-semibold text-ink">{dep.name_zh}</div>
                            <div className="num text-nano text-muted">
                              基准 {dep.benchmark_symbol} · 更新至 {dep.last_watermark_date || "最新"}
                            </div>
                          </Td>
                          <Td
                            align="right"
                            className={clsx(
                              "num font-semibold",
                              dep.total_return_pct >= 0 ? "text-up" : "text-down",
                            )}
                          >
                            {fmtSignedPct(dep.total_return_pct)}
                          </Td>
                          <Td align="right" className="num text-micro">
                            <span className={ddRatio >= 0.85 ? "font-semibold text-negative" : "text-inkSoft"}>
                              -{dep.max_drawdown_pct.toFixed(1)}%
                            </span>
                            <span className="text-muted"> / -{dep.max_allowed_dd_pct}%</span>
                          </Td>
                          <Td align="right" className="num text-micro text-inkSoft">
                            {dep.total_virtual_trades} / {dep.total_signals}
                          </Td>
                          <Td align="right">
                            <Pill tone={guard.tone}>{guard.label}</Pill>
                          </Td>
                        </tr>
                      );
                    })}
                  </tbody>
                </TableWrap>
              ) : null}
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
