"use client";

import dynamic from "next/dynamic";
import clsx from "clsx";
import { AlertOctagon, Save, ShieldAlert, ShieldCheck, Unlock } from "lucide-react";
import { Collapsible, InfoTip } from "@/components/motion";
import { Button, Card, CardHeader, LoadingBlock, Pill, formatDateTime } from "@/components/ui";
import { TRADING_MODE_META } from "./TradingVisitorHub";
import type { TradingHubState } from "./useTradingHubState";
import { INPUT_CLS } from "./tradingHelpers";

const StrategyApprovalPanel = dynamic(
  () => import("@/components/StrategyApprovalPanel"),
  { ssr: false, loading: () => <LoadingBlock label="正在加载分策略实盘授权面板…" rows={4} /> },
);

const MODE_META = TRADING_MODE_META;

export function TradingRiskTab({ th }: { th: TradingHubState }) {
  const {
    policy,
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
    protections,
    accounts,
    setConfirmState,
    loadAll,
    handleModeClick,
    handleUnlockLive,
    handleSavePolicy,
    executeKillSwitch,
  } = th;

  if (!policy) return null;

  return (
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
                className={clsx(INPUT_CLS, "max-w-xs")}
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
                  className={clsx(INPUT_CLS, "num")}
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
                  onChange={(e) => setPolicyDraft((p) => ({ ...p, max_position_pct: e.target.value }))}
                  className={clsx(INPUT_CLS, "num")}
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
                  onChange={(e) => setPolicyDraft((p) => ({ ...p, max_daily_loss_pct: e.target.value }))}
                  className={clsx(INPUT_CLS, "num")}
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
                  className={clsx(INPUT_CLS, "num")}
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
                  onChange={(e) => setPolicyDraft((p) => ({ ...p, max_daily_orders: e.target.value }))}
                  className={clsx(INPUT_CLS, "num")}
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
                  onChange={(e) => setPolicyDraft((p) => ({ ...p, halve_drawdown_pct: e.target.value }))}
                  className={clsx(INPUT_CLS, "num")}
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
                  className={clsx(INPUT_CLS, "num")}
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
                  onChange={(e) => setPolicyDraft((p) => ({ ...p, max_adv_pct: e.target.value }))}
                  className={clsx(INPUT_CLS, "num")}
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
                  className={clsx(INPUT_CLS, "num")}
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
                onChange={(e) => setPolicyDraft((p) => ({ ...p, symbol_whitelist: e.target.value }))}
                placeholder="留空不限，或输入 BTC-USDT, NVDA"
                className={clsx(INPUT_CLS, "uppercase placeholder:normal-case")}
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
                  className={INPUT_CLS}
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

          <Card>
            <CardHeader
              title="可组合交易保护插件"
              description="在触发全局急停前，自动隔离连亏标的与连损时段。"
              aside={
                protections ? (
                  <Pill tone={protections.active_count > 0 ? "negative" : "positive"}>
                    {protections.active_count > 0 ? `锁定 ${protections.active_count} 项` : "全部放行中"}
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
                  <div key={rule.plugin} className="glass-subcard px-3 py-2 text-micro">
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

      <StrategyApprovalPanel accounts={accounts} onChanged={() => loadAll(true)} />
    </div>
  );
}
