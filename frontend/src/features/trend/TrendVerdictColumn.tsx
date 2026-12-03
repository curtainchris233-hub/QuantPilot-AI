"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import clsx from "clsx";
import { Activity, Lock, Send, ShieldAlert, Target } from "lucide-react";
import type { ChanlunSignal, TimeframeStage } from "@/lib/api";
import { fmtRiskReward } from "@/lib/format";
import { Collapsible, InfoTip } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Notice,
  Pill,
  SegmentedTabs,
  fmtMoney,
  type PillTone,
} from "@/components/ui";
import type { TrendWorkbenchState } from "./useTrendWorkbenchState";
import { planActionTone, stanceShort, stanceTone } from "./trendHelpers";

const PineExportAction = dynamic(
  () => import("@/components/PineExportModal").then((m) => m.PineExportAction),
  { ssr: false },
);

export function TrendVerdictColumn({ tw }: { tw: TrendWorkbenchState }) {
  const {
    canAccessPrivate,
    preset,
    allowShort,
    setAllowShort,
    loading,
    matchedAnalysis,
    isReplayActive,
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
    ccy,
    reversedSignals,
    enterReplay,
    handleOpenSendPlan,
    handleSendFormSubmit,
  } = tw;

  return (
    <aside className="order-2 min-w-0 space-y-3 xl:order-3 xl:sticky xl:top-[76px]">
      {/* Card 1: Multi-Timeframe Resonance Verdict */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Activity className="h-4 w-4 text-accent" aria-hidden />
              多周期多空阶段判断
            </span>
          }
          aside={
            matchedAnalysis ? (
              <span className="inline-flex items-center gap-1">
                <Pill tone={stanceTone(matchedAnalysis.resonance.stance)}>
                  共振强度 <span className="num">{matchedAnalysis.resonance.confidence}</span> 分（规则评分）
                </Pill>
                <InfoTip text="基于周线/日线/60分钟三周期结构一致性计算的规则评分（0–100），用于衡量结构共振强度，不代表样本外胜率概率。" />
              </span>
            ) : null
          }
        />

        {!matchedAnalysis && loading ? (
          <LoadingBlock rows={4} />
        ) : matchedAnalysis ? (
          <div className="space-y-2.5 px-3 pb-3">
            <div className="rounded-control border border-line bg-panelAlt p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-lead font-semibold text-ink">
                  {matchedAnalysis.resonance.verdict_label}
                </span>
                <Badge tone={stanceTone(matchedAnalysis.resonance.stance)}>
                  {stanceShort(matchedAnalysis.resonance.stance)}
                </Badge>
              </div>
              <p className="mt-1 text-micro text-inkSoft">{matchedAnalysis.resonance.summary}</p>
              {matchedAnalysis.resonance.degraded_note ? (
                <p className="mt-1 text-nano text-muted">{matchedAnalysis.resonance.degraded_note}</p>
              ) : null}
            </div>

            <ul className="divide-y divide-line rounded-control border border-line">
              {(matchedAnalysis.resonance.levels || []).map((lv: TimeframeStage) => (
                <li key={lv.interval} className="px-2.5 py-2">
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-panelAlt px-1.5 py-0.5 text-nano font-semibold text-ink">
                        {lv.interval_label}
                      </span>
                      <span className="text-label font-medium text-ink">{lv.stage_label}</span>
                    </div>
                    <div className="flex items-center gap-1">
                      {lv.latest_signal ? (
                        <Badge tone={lv.latest_signal.side === "BUY" ? "positive" : "negative"}>
                          {lv.latest_signal.code}
                        </Badge>
                      ) : null}
                      <Pill tone={stanceTone(lv.stance)}>{stanceShort(lv.stance)}</Pill>
                    </div>
                  </div>

                  <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                    <span>
                      {lv.latest_zhongshu
                        ? `${lv.latest_zhongshu.label} [${fmtMoney(lv.latest_zhongshu.zd, 2, ccy)} ~ ${fmtMoney(lv.latest_zhongshu.zg, 2, ccy)}]`
                        : "尚未构筑三笔中枢"}
                    </span>
                    {lv.active_stroke_dir ? (
                      <span
                        className={clsx(
                          "font-medium",
                          lv.active_stroke_dir === "UP" ? "text-positive" : "text-negative",
                        )}
                      >
                        {lv.active_stroke_dir === "UP" ? "向上一笔 ↑" : "向下一笔 ↓"}
                      </span>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-nano text-inkSoft">{lv.summary}</p>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Card>

      {/* Card 2: Auto Structural Execution Plan */}
      <Card>
        <CardHeader
          title={
            <span className="flex items-center gap-1.5 text-body">
              <Target className="h-4 w-4 text-accent" aria-hidden />
              结构交易计划
            </span>
          }
          aside={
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
          }
        />

        {!matchedAnalysis && loading ? (
          <LoadingBlock rows={4} />
        ) : matchedAnalysis ? (
          <div className="space-y-2.5 px-3 pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt px-2.5 py-2">
              <div className="flex items-center gap-1.5">
                <Pill tone={planActionTone(matchedAnalysis.plan.action)}>
                  {matchedAnalysis.plan.action_label}
                </Pill>
                <span className="text-nano text-muted">
                  {matchedAnalysis.plan.direction === "LONG"
                    ? "做多计划"
                    : matchedAnalysis.plan.direction === "SHORT"
                      ? "做空计划"
                      : "观望防守"}
                </span>
              </div>
              <span className="num text-micro font-semibold text-ink">
                盈亏比 {fmtRiskReward(matchedAnalysis.plan.risk_reward_ratio)}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-control border border-line bg-panelSolid p-2">
                <div className="text-nano text-muted">建议入场区间</div>
                <div className="num mt-0.5 text-label font-semibold text-accentStrong">
                  {matchedAnalysis.plan.entry_zone
                    ? `${fmtMoney(matchedAnalysis.plan.entry_zone[0], 2, ccy)} ~ ${fmtMoney(matchedAnalysis.plan.entry_zone[1], 2, ccy)}`
                    : "当前不开新仓"}
                </div>
              </div>

              <div className="rounded-control border border-line bg-panelSolid p-2">
                <div className="text-nano text-muted">止损防守位</div>
                <div className="num mt-0.5 text-label font-semibold text-negative">
                  {matchedAnalysis.plan.stop_loss !== null ? fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy) : "—"}
                </div>
              </div>

              <div className="rounded-control border border-line bg-panelSolid p-2">
                <div className="text-nano text-muted">第一止盈 T1</div>
                <div className="num mt-0.5 text-label font-semibold text-positive">
                  {matchedAnalysis.plan.target_1 !== null ? fmtMoney(matchedAnalysis.plan.target_1, 2, ccy) : "—"}
                </div>
              </div>

              <div className="rounded-control border border-line bg-panelSolid p-2">
                <div className="text-nano text-muted">第二止盈 T2</div>
                <div className="num mt-0.5 text-label font-semibold text-positive">
                  {matchedAnalysis.plan.target_2 !== null ? fmtMoney(matchedAnalysis.plan.target_2, 2, ccy) : "—"}
                </div>
              </div>
            </div>

            <div className="rounded-control border border-accent/25 bg-accentSoft/35 p-2.5 text-micro">
              <div className="font-semibold text-ink">触发执行条件</div>
              <p className="mt-0.5 text-inkSoft">{matchedAnalysis.plan.trigger_condition}</p>
            </div>

            {matchedAnalysis.plan.invalidation_condition ? (
              <div className="flex items-start gap-1.5 rounded-control border border-negative/20 bg-negativeSoft/45 p-2 text-nano text-inkSoft">
                <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                <span>
                  <strong className="font-medium text-negative">结构证伪：</strong>
                  {matchedAnalysis.plan.invalidation_condition}
                </span>
              </div>
            ) : null}

            <p className="text-nano leading-relaxed text-muted">{matchedAnalysis.plan.rationale}</p>

            {isReplayActive ? (
              <div className="flex items-start gap-2 rounded-control border border-caution/45 bg-cautionSoft/40 px-2.5 py-2 text-nano text-ink">
                <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
                <span>
                  <strong>历史回放已锁定下单动作：</strong>
                  当前处于历史截点视角，严禁送入交易队列；退出回放后恢复。
                </span>
              </div>
            ) : null}

            {!isReplayActive && matchedAnalysis.plan.entry_zone && matchedAnalysis.plan.stop_loss !== null ? (
              <div className="space-y-2 border-t border-line pt-2.5">
                <Button
                  size="sm"
                  variant={sendPanelOpen ? "secondary" : "primary"}
                  className="w-full"
                  disabled={loading || !matchedAnalysis}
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
                      : `送入风控交易队列 (${matchedAnalysis.canonical_symbol})`}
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
                            当前所有账户均为只读模式，请前往「自动交易」开启可交易权限。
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
                            SL {fmtMoney(matchedAnalysis.plan.stop_loss, 2, ccy)} / T1{" "}
                            {matchedAnalysis.plan.target_1 !== null
                              ? fmtMoney(matchedAnalysis.plan.target_1, 2, ccy)
                              : "—"}
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <Link
                          href="/trading?tab=orders"
                          className="text-nano font-medium text-accent hover:underline"
                        >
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
        ) : null}
      </Card>

      {/* Card 3: Current Timeframe Chanlun Signals Log */}
      {matchedAnalysis ? (
        <Card>
          <CardHeader
            title={`当前${matchedAnalysis.interval_label}买卖点记录`}
            description="附带因果质量评分（0–100）与方向一致的结构止损，点击可回放至产生当刻。"
          />
          {reversedSignals.length === 0 ? (
            <EmptyBlock title="当前窗口未出现标准 1/2/3 类买卖点" description="结构演进中，不强行编造信号。" />
          ) : (
            <ul className="max-h-80 divide-y divide-line overflow-y-auto border-t border-line">
              {reversedSignals.slice(0, 8).map((sig: ChanlunSignal) => {
                const qScore = sig.quality_score;
                const qTone: PillTone =
                  qScore == null ? "neutral" : qScore >= 75 ? "positive" : qScore >= 50 ? "caution" : "neutral";
                const bd = sig.quality_breakdown;
                const qHint = bd
                  ? `质量分拆分：结构/背驰 ${bd.divergence_pts} + 中枢成熟度 ${bd.zhongshu_pts} + 趋势顺向 ${bd.trend_pts}${bd.orderflow_bonus > 0 ? ` + 订单流共振 ${bd.orderflow_bonus}` : ""}`
                  : undefined;
                const stopDistLabel =
                  sig.stop_direction_label_zh ||
                  (sig.stop_distance_pct != null
                    ? sig.side === "SELL"
                      ? `上方止损 +${Math.abs(sig.stop_distance_pct).toFixed(1)}%`
                      : `下方止损 -${Math.abs(sig.stop_distance_pct).toFixed(1)}%`
                    : "");
                return (
                  <li key={`${sig.code}-${sig.bar_idx}`} className="px-3 py-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge tone={sig.side === "BUY" ? "positive" : "negative"}>
                          {sig.code} · {sig.name}
                        </Badge>
                        {qScore != null ? (
                          <Pill tone={qTone} title={qHint}>
                            ★ {qScore}
                          </Pill>
                        ) : null}
                        {sig.orderflow_resonance?.confirmed ? (
                          <Pill
                            tone="accent"
                            title={`因果订单流共振加分 +${sig.orderflow_resonance.bonus_pts}（${sig.orderflow_resonance.label_zh}）`}
                          >
                            {sig.orderflow_resonance.label_zh} +{sig.orderflow_resonance.bonus_pts}
                          </Pill>
                        ) : null}
                        {sig.filtered_by && sig.filtered_by.length > 0 ? (
                          <Pill tone="caution" title="与因果 MA60 趋势方向相反，仅供参考谨慎介入">
                            MA60 逆势
                          </Pill>
                        ) : null}
                      </div>
                      <span className="num shrink-0 text-label font-semibold text-ink">
                        {fmtMoney(sig.price, 2, ccy)}
                      </span>
                    </div>

                    <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-nano text-muted">
                      <span className="num">{sig.label}</span>
                      {sig.stop_ref != null ? (
                        <span className="num text-negative">
                          参考止损 {fmtMoney(sig.stop_ref, 2, ccy)}
                          {stopDistLabel ? ` (${stopDistLabel})` : ""}
                        </span>
                      ) : null}
                    </div>

                    <p className="mt-1 text-nano leading-relaxed text-inkSoft">{sig.reason}</p>

                    {sig.bar_idx >= 10 && sig.bar_idx < matchedAnalysis.replay.total_bars - 1 ? (
                      <div className="mt-1 text-right">
                        <button
                          type="button"
                          onClick={() => enterReplay(sig.bar_idx)}
                          className="pressable text-nano font-medium text-accent hover:underline"
                        >
                          回放至当刻验证 →
                        </button>
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      ) : null}
    </aside>
  );
}
