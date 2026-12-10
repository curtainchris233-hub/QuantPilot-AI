"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import clsx from "clsx";
import { BellRing, CheckCheck, Lock, RefreshCw, Send, Settings2, ShieldAlert } from "lucide-react";
import { fmtRiskReward, labelTrendChange } from "@/lib/format";
import { Collapsible, InfoTip } from "@/components/motion";
import {
  Button,
  Notice,
  Pill,
  SegmentedTabs,
  fmtMoney,
} from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { TrendDrawer } from "./TrendDrawer";
import { planActionTone, severityTone } from "./trendHelpers";
import { relativeTimeZh } from "@/lib/format";

const PineExportAction = dynamic(
  () => import("@/components/PineExportModal").then((m) => m.PineExportAction),
  { ssr: false },
);

/** 结构交易计划抽屉：原有「结构交易计划」全部能力（含送入风控交易队列、Pine 导出）。 */
export function TrendPlanDrawer({ tw }: { tw: TrendWorkbenchState }) {
  const {
    matchedAnalysis,
    ccy,
    isReplayActive,
    preset,
    allowShort,
    setAllowShort,
    loading,
    canAccessPrivate,
    brokerAccounts,
    sendPanelOpen,
    sendAccountId,
    setSendAccountId,
    sendQty,
    setSendQty,
    sendingIntent,
    sendFeedback,
    selectedSendAccount,
    hasTradableAccount,
    planDrawerOpen,
    setPlanDrawerOpen,
    handleOpenSendPlan,
    handleSendFormSubmit,
  } = tw;

  const plan = matchedAnalysis?.plan ?? null;
  const sym = matchedAnalysis?.canonical_symbol || tw.symbol;

  return (
    <TrendDrawer
      open={planDrawerOpen}
      onClose={() => setPlanDrawerOpen(false)}
      title={`结构交易计划 · ${sym}`}
      description="按当前周期缠论结构、中枢与风控规则生成；仅为交易计划，不构成收益承诺。"
      footer={
        matchedAnalysis ? (
          <div className="flex items-center justify-between gap-2 text-nano text-muted">
            <span>
              计划方向：
              {plan?.direction === "LONG" ? "做多" : plan?.direction === "SHORT" ? "做空" : "观望防守"} ·
              盈亏比 {fmtRiskReward(plan?.risk_reward_ratio)}
            </span>
            <SegmentedTabs
              ariaLabel="计划多空模式"
              size="xs"
              value={allowShort ? "short" : "long"}
              onChange={(v) => setAllowShort(v === "short")}
              items={[
                { id: "long", label: "多头优先" },
                { id: "short", label: "允许做空" },
              ]}
            />
          </div>
        ) : null
      }
    >
      {!matchedAnalysis || !plan ? (
        <p className="text-micro text-muted">{loading ? "正在计算结构交易计划…" : "暂无可用的结构交易计划。"}</p>
      ) : (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt px-2.5 py-2">
            <div className="flex items-center gap-1.5">
              <Pill tone={planActionTone(plan.action)}>{plan.action_label}</Pill>
              <span className="text-nano text-muted">
                {plan.direction === "LONG" ? "做多计划" : plan.direction === "SHORT" ? "做空计划" : "观望防守"}
              </span>
            </div>
            <span className="num text-micro font-semibold text-ink">
              盈亏比 {fmtRiskReward(plan.risk_reward_ratio)}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-control border border-line bg-panelSolid p-2">
              <div className="text-nano text-muted">建议入场区间</div>
              <div className="num mt-0.5 text-label font-semibold text-accentStrong">
                {plan.entry_zone
                  ? `${fmtMoney(plan.entry_zone[0], 2, ccy)} ~ ${fmtMoney(plan.entry_zone[1], 2, ccy)}`
                  : "当前不开新仓"}
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelSolid p-2">
              <div className="text-nano text-muted">止损防守位</div>
              <div className="num mt-0.5 text-label font-semibold text-negative">
                {plan.stop_loss !== null ? fmtMoney(plan.stop_loss, 2, ccy) : "不可用"}
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelSolid p-2">
              <div className="text-nano text-muted">第一止盈 T1</div>
              <div className="num mt-0.5 text-label font-semibold text-positive">
                {plan.target_1 !== null ? fmtMoney(plan.target_1, 2, ccy) : "不可用"}
              </div>
            </div>
            <div className="rounded-control border border-line bg-panelSolid p-2">
              <div className="text-nano text-muted">第二止盈 T2</div>
              <div className="num mt-0.5 text-label font-semibold text-positive">
                {plan.target_2 !== null ? fmtMoney(plan.target_2, 2, ccy) : "不可用"}
              </div>
            </div>
          </div>

          <div className="rounded-control border border-accent/25 bg-accentSoft/35 p-2.5 text-micro">
            <div className="font-semibold text-ink">触发执行条件</div>
            <p className="mt-0.5 text-inkSoft">{plan.trigger_condition}</p>
          </div>

          {plan.invalidation_condition ? (
            <div className="flex items-start gap-1.5 rounded-control border border-negative/20 bg-negativeSoft/45 p-2 text-nano text-inkSoft">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
              <span>
                <strong className="font-medium text-negative">结构证伪：</strong>
                {plan.invalidation_condition}
              </span>
            </div>
          ) : null}

          <p className="text-nano leading-relaxed text-muted">{plan.rationale}</p>
          {typeof plan.rule_disclosure_zh === "string" && plan.rule_disclosure_zh ? (
            <p className="text-nano leading-relaxed text-muted">{plan.rule_disclosure_zh}</p>
          ) : null}
          {Array.isArray(plan.fallback_used) && plan.fallback_used.length > 0 ? (
            <p className="text-nano leading-relaxed text-caution">
              本次使用兜底口径：
              {plan.fallback_used
                .map((code: unknown) => {
                  if (code === "risk_floor_1pct") return "结构风险不足，按收盘价 1% 计最小风险距离";
                  if (code === "target_close_plus_5pct") return "没有结构高点，按收盘价 +5% 作为最低参考";
                  if (code === "target_close_minus_6pct") return "没有结构低点，按收盘价 -6% 作为最低参考";
                  return String(code);
                })
                .join("；")}
            </p>
          ) : null}

          {isReplayActive ? (
            <div className="flex items-start gap-2 rounded-control border border-caution/45 bg-cautionSoft/40 px-2.5 py-2 text-nano text-ink">
              <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
              <span>
                <strong>历史回放已锁定下单动作：</strong>
                当前处于历史截点视角，严禁送入交易队列；退出回放后恢复。
              </span>
            </div>
          ) : null}

          {!isReplayActive && plan.entry_zone && plan.stop_loss !== null ? (
            <div className="space-y-2 border-t border-line pt-2.5">
              <Button
                size="sm"
                variant={sendPanelOpen ? "secondary" : "primary"}
                className="w-full"
                onClick={handleOpenSendPlan}
                icon={
                  !canAccessPrivate ? (
                    <Lock className="h-3.5 w-3.5" aria-hidden />
                  ) : (
                    <Send className="h-3.5 w-3.5" aria-hidden />
                  )
                }
              >
                {!canAccessPrivate
                  ? "登录解锁送入风控交易队列"
                  : sendPanelOpen
                    ? "收起风控发单面板"
                    : `送入风控交易队列（${sym}）`}
              </Button>

              {canAccessPrivate ? (
                <Collapsible open={sendPanelOpen}>
                  <form
                    onSubmit={handleSendFormSubmit}
                    className="mt-1 space-y-2 rounded-control border border-lineStrong bg-panelAlt p-2.5 text-micro"
                  >
                    <div>
                      <label className="mb-1 block text-nano font-medium text-inkSoft">
                        目标账户（受三档模式与硬风控保护）
                      </label>
                      <select
                        value={sendAccountId}
                        onChange={(e) => setSendAccountId(e.target.value)}
                        className="w-full rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                      >
                        {brokerAccounts.map((a) => (
                          <option key={a.id} value={a.id} disabled={a.access_mode === "READ_ONLY"}>
                            {a.name} ({a.environment === "LIVE" ? "实盘 LIVE" : a.environment} ·{" "}
                            {a.access_mode === "READ_ONLY" ? "只读不可下单" : "可交易"})
                          </option>
                        ))}
                      </select>
                      {!hasTradableAccount ? (
                        <p className="mt-1 text-nano text-caution">
                          当前所有账户均为只读模式，请前往「模拟交易」开启可交易权限。
                        </p>
                      ) : selectedSendAccount?.environment === "LIVE" ? (
                        <p className="mt-1 text-nano font-medium text-negative">
                          注意：已选择实盘账户（LIVE），提交前将进行二次确认。
                        </p>
                      ) : null}
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="mb-1 block text-nano font-medium text-inkSoft">委托数量</label>
                        <input
                          type="number"
                          step="any"
                          min="0.000001"
                          value={sendQty}
                          onChange={(e) => setSendQty(e.target.value)}
                          className="num w-full rounded-control border border-lineStrong bg-panelSolid px-2 py-1 text-micro text-ink outline-none focus:border-accent"
                          required
                        />
                      </div>
                      <div>
                        <div className="mb-1 text-nano font-medium text-inkSoft">附带风控止损 / T1</div>
                        <div className="num rounded bg-panelSolid px-2 py-1 text-nano text-inkSoft">
                          SL {fmtMoney(plan.stop_loss, 2, ccy)} / T1{" "}
                          {plan.target_1 !== null ? fmtMoney(plan.target_1, 2, ccy) : "—"}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <Link href="/trading?tab=orders" className="text-nano font-medium text-accent hover:underline">
                        打开自动交易队列 →
                      </Link>
                      <Button
                        type="submit"
                        size="sm"
                        variant={selectedSendAccount?.environment === "LIVE" ? "danger" : "primary"}
                        loading={sendingIntent}
                        disabled={!hasTradableAccount || selectedSendAccount?.access_mode === "READ_ONLY"}
                      >
                        提交风控校验
                      </Button>
                    </div>
                  </form>
                </Collapsible>
              ) : null}

              {sendFeedback ? (
                <Notice tone={sendFeedback.tone}>
                  {sendFeedback.text}{" "}
                  <Link href="/trading?tab=orders" className="font-medium text-accent underline">
                    前往交易队列查看
                  </Link>
                </Notice>
              ) : null}
            </div>
          ) : null}

          <div className="border-t border-line pt-2.5">
            <PineExportAction
              symbol={matchedAnalysis.canonical_symbol}
              interval={matchedAnalysis.effective_interval}
              allowShort={allowShort}
              preset={preset}
            />
          </div>
        </div>
      )}
    </TrendDrawer>
  );
}

/** 结构新变化抽屉：原有「新变化」时间线、扫描与全部已读能力。 */
export function TrendAlertsDrawer({ tw }: { tw: TrendWorkbenchState }) {
  const {
    alertsDrawerOpen,
    setAlertsDrawerOpen,
    alertsData,
    alertsLoading,
    scanning,
    unreadCount,
    canAccessPrivate,
    nextLoginUrl,
    loadRadarAndAlerts,
    handleScanWatchlist,
    handleMarkAllRead,
    handleAlertClick,
  } = tw;

  return (
    <TrendDrawer
      open={alertsDrawerOpen}
      onClose={() => setAlertsDrawerOpen(false)}
      title="结构新变化"
      description="只有出现新 1/2/3 类买卖点、中枢突破/跌破或多空共振反转时才提醒。"
      footer={
        <div className="flex items-center justify-between gap-2 text-nano text-muted">
          <span>未读 {unreadCount} 条</span>
          <Link href="/settings" className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
            <Settings2 className="h-3 w-3" aria-hidden />
            推送设置
          </Link>
        </div>
      }
    >
      {!canAccessPrivate ? (
        <div className="space-y-2 text-micro text-muted">
          <p>登录后可接收自选标的的结构变化提醒（飞书 / 钉钉 / Telegram）。</p>
          <Button href={nextLoginUrl} size="sm" variant="primary" icon={<Lock className="h-3.5 w-3.5" aria-hidden />}>
            登录解锁结构提醒
          </Button>
        </div>
      ) : (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-nano text-muted">仅结构新变化才提醒</span>
            <div className="flex items-center gap-1">
              {unreadCount > 0 ? (
                <button
                  type="button"
                  onClick={handleMarkAllRead}
                  className="pressable inline-flex items-center gap-0.5 rounded-control px-1.5 py-0.5 text-nano font-medium text-inkSoft hover:bg-panelAlt hover:text-ink"
                >
                  <CheckCheck className="h-3 w-3" aria-hidden />
                  全部已读
                </button>
              ) : null}
              <Button
                size="sm"
                variant="secondary"
                onClick={handleScanWatchlist}
                loading={scanning}
                className="!px-2 !py-0.5 !text-nano"
                icon={<RefreshCw className="h-3 w-3" aria-hidden />}
              >
                扫描新变化
              </Button>
            </div>
          </div>

          {alertsLoading ? (
            <div className="space-y-2">
              {[0, 1, 2].map((i) => (
                <div key={i} className="glacier-skeleton h-14 w-full rounded-control" />
              ))}
            </div>
          ) : !alertsData || alertsData.items.length === 0 ? (
            <div className="rounded-control border border-line bg-panelAlt/40 p-3 text-micro text-muted">
              暂无结构新变化。首次建立基准指纹后，系统只在结构真正改变时提醒。
              <div className="mt-2">
                <Button size="sm" variant="secondary" onClick={() => loadRadarAndAlerts(true)}>
                  重新读取
                </Button>
              </div>
            </div>
          ) : (
            <ul className="divide-y divide-line overflow-hidden rounded-control border border-line">
              {alertsData.items.map((al) => (
                <li key={al.id}>
                  <button
                    type="button"
                    onClick={() => handleAlertClick(al)}
                    className={clsx(
                      "pressable w-full px-2.5 py-2 text-left transition-colors duration-fast hover:bg-panelAlt",
                      !al.is_read && "bg-accentSoft/25",
                    )}
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5">
                        {!al.is_read ? (
                          <span className="h-2 w-2 shrink-0 rounded-full bg-accent" aria-label="未读" />
                        ) : (
                          <BellRing className="h-3 w-3 text-muted" aria-hidden />
                        )}
                        <span className="num text-label font-semibold text-ink">{al.symbol}</span>
                        <Pill tone={severityTone(al.severity)}>{labelTrendChange(al.change_type)}</Pill>
                      </div>
                      <span className="num text-nano text-muted">{relativeTimeZh(al.created_at)}</span>
                    </div>
                    <div className="mt-0.5 text-label font-medium text-ink">{al.title}</div>
                    <p className="mt-0.5 line-clamp-2 text-nano text-muted">{al.summary}</p>
                    {al.prev_state_label ? (
                      <div className="mt-0.5 text-nano text-inkSoft">
                        {al.prev_state_label} → <span className="font-medium">{al.new_state_label}</span>
                      </div>
                    ) : null}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </TrendDrawer>
  );
}

export function TrendScorecardDrawer({
  tw,
  ScorecardPanel,
}: {
  tw: TrendWorkbenchState;
  ScorecardPanel: React.ComponentType<{
    symbol: string;
    interval: string;
    anchorPrice: number;
    stopPrice?: number | null;
    targetPrice?: number | null;
    defaultDirection?: "UP" | "DOWN" | "NEUTRAL";
    currency?: string | null;
    canMutate?: boolean;
    onJumpToCutoffUtc?: (cutoffUtc: string, tf: string) => void;
  }>;
}) {
  const {
    matchedAnalysis,
    ccy,
    canMutateLocalResearch,
    scorecardDrawerOpen,
    setScorecardDrawerOpen,
    interval,
    handleJumpToScorecardCutoff,
  } = tw;

  return (
    <TrendDrawer
      open={scorecardDrawerOpen}
      onClose={() => setScorecardDrawerOpen(false)}
      title="方向记分卡"
      description="记录历史方向判断，并按之后真实走势评估对错，用于校准自己的看盘直觉。"
      widthClass="sm:max-w-[560px]"
    >
      {matchedAnalysis ? (
        <ScorecardPanel
          symbol={matchedAnalysis.canonical_symbol}
          interval={matchedAnalysis.effective_interval || interval}
          anchorPrice={matchedAnalysis.replay.cutoff_close}
          stopPrice={matchedAnalysis.plan.stop_loss}
          targetPrice={matchedAnalysis.plan.target_1}
          defaultDirection={
            matchedAnalysis.resonance.stance === "BULLISH"
              ? "UP"
              : matchedAnalysis.resonance.stance === "BEARISH"
                ? "DOWN"
                : "NEUTRAL"
          }
          currency={ccy}
          canMutate={canMutateLocalResearch}
          onJumpToCutoffUtc={handleJumpToScorecardCutoff}
        />
      ) : (
        <p className="text-micro text-muted">正在同步结构数据…</p>
      )}
    </TrendDrawer>
  );
}

export function TrendInfoChip({ text, hint }: { text: string; hint: string }) {
  return (
    <span className="inline-flex items-center gap-1 text-nano text-muted">
      {text}
      <InfoTip text={hint} />
    </span>
  );
}
