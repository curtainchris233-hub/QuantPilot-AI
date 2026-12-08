"use client";

import { Fragment } from "react";
import dynamic from "next/dynamic";
import clsx from "clsx";
import { CheckCircle2, RefreshCw, Send, XCircle } from "lucide-react";
import { ChevronToggle, Collapsible } from "@/components/motion";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyBlock,
  LoadingBlock,
  Notice,
  Pill,
  TableWrap,
  Td,
  Th,
  fmtMoney,
  formatDateTime,
} from "@/components/ui";
import { inferCurrencyFromSymbol, labelOrderSide } from "@/lib/format";
import type { TradingHubState } from "./useTradingHubState";
import { INPUT_CLS, envTone, orderStatusMeta } from "./tradingHelpers";

const TradeLawsChecklistCard = dynamic(
  () => import("@/components/TradeLawsChecklistCard").then((m) => m.TradeLawsChecklistCard),
  { ssr: false, loading: () => <LoadingBlock label="正在加载交易纪律自检清单…" rows={4} /> },
);

export function TradingOrdersTab({ th }: { th: TradingHubState }) {
  const {
    policy,
    writeCaps,
    accounts,
    orders,
    pendingOrders,
    orderForm,
    setOrderForm,
    selectedOrderAccount,
    orderPreview,
    fetchingOrderQuote,
    submittingOrder,
    lastOrderEval,
    enforceTradeLaws,
    setEnforceTradeLaws,
    latestLawsEval,
    setLatestLawsEval,
    orderErr,
    expandedOrderId,
    setExpandedOrderId,
    busyOrderId,
    reconciling,
    setConfirmState,
    handleAutoQuoteOrder,
    handleOrderFormSubmit,
    handleReconcileOrders,
  } = th;

  return (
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
                      disabled={!writeCaps.canTradeOrder(ord)}
                      title={!writeCaps.canTradeOrder(ord) ? writeCaps.frozenNonPaperOrderReasonZh : undefined}
                      icon={<XCircle className="h-3.5 w-3.5 text-negative" aria-hidden />}
                    >
                      驳回撤销
                    </Button>
                    <Button
                      size="sm"
                      variant={ord.environment === "LIVE" ? "danger" : "primary"}
                      onClick={() => setConfirmState({ kind: "approve_order", ord })}
                      loading={busyOrderId === ord.id}
                      disabled={!writeCaps.canTradeOrder(ord)}
                      title={!writeCaps.canTradeOrder(ord) ? writeCaps.frozenNonPaperOrderReasonZh : undefined}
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
          {writeCaps.isLocalResearchMode ? (
            <Notice tone="info" title="本地研究模式仅开放本地模拟盘（local_paper）委托">
              选中本地模拟盘可正常提交委托、人工确认与撤单；真实券商与外部账户下单及全渠道对账已禁用。
            </Notice>
          ) : null}
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">目标账户</label>
              <select
                value={orderForm.account_id}
                onChange={(e) => setOrderForm((f) => ({ ...f, account_id: e.target.value }))}
                className={INPUT_CLS}
              >
                {accounts.map((a) => {
                  const blockedInLocal = !writeCaps.canTradeAccount(a);
                  return (
                    <option key={a.id} value={a.id} disabled={a.access_mode === "READ_ONLY" || blockedInLocal}>
                      {a.name} ({a.environment === "LIVE" ? "实盘 LIVE" : a.environment} ·{" "}
                      {blockedInLocal
                        ? "本地研究模式禁止"
                        : a.access_mode === "READ_ONLY"
                          ? "只读不可下单"
                          : "可交易"}
                      )
                    </option>
                  );
                })}
              </select>
              {!writeCaps.canTradeAccount(selectedOrderAccount) ? (
                <p className="mt-1 text-nano text-caution">{writeCaps.frozenNonPaperOrderReasonZh}</p>
              ) : selectedOrderAccount?.access_mode === "READ_ONLY" ? (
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
                className={INPUT_CLS}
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
                  className={INPUT_CLS}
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
                  className={INPUT_CLS}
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
                className={clsx(INPUT_CLS, "num")}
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
                  className={clsx(INPUT_CLS, "num")}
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
                  className={clsx(INPUT_CLS, "num bg-panelAlt/50")}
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
                onChange={(e) => setOrderForm((f) => ({ ...f, stop_loss_price: e.target.value }))}
                className={clsx(INPUT_CLS, "num")}
              />
            </div>
            <div>
              <label className="mb-1 block text-micro font-medium text-inkSoft">止盈目标价（可选）</label>
              <input
                type="number"
                step="any"
                value={orderForm.take_profit_price}
                onChange={(e) => setOrderForm((f) => ({ ...f, take_profit_price: e.target.value }))}
                className={clsx(INPUT_CLS, "num")}
              />
            </div>
            <div className="flex items-end">
              <Button
                type="submit"
                size="md"
                variant={selectedOrderAccount?.environment === "LIVE" ? "danger" : "primary"}
                className="w-full"
                loading={submittingOrder}
                disabled={
                  selectedOrderAccount?.access_mode === "READ_ONLY" ||
                  !writeCaps.canTradeAccount(selectedOrderAccount)
                }
                title={
                  !writeCaps.canTradeAccount(selectedOrderAccount)
                    ? writeCaps.frozenNonPaperOrderReasonZh
                    : undefined
                }
                icon={<Send className="h-3.5 w-3.5" aria-hidden />}
              >
                提交并执行风控校验
              </Button>
            </div>
          </div>

          {orderPreview.notional !== null ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-line bg-panelAlt/70 px-3 py-1.5 text-micro text-inkSoft">
              <span className="num">
                预计委托金额：
                <strong className="text-ink">{fmtMoney(orderPreview.notional, 2, orderPreview.ccy)}</strong>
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
                  <span className="num text-nano text-muted">委托号：{lastOrderEval.order.client_order_id}</span>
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
              disabled={!writeCaps.canReconcileOrders}
              title={!writeCaps.canReconcileOrders ? writeCaps.frozenAdminReasonZh : undefined}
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
                          <div
                            className="mt-0.5 max-w-[220px] truncate text-nano text-negative"
                            title={ord.reject_reason}
                          >
                            {ord.reject_reason}
                          </div>
                        ) : null}
                      </Td>
                      <Td align="right">
                        <div className="inline-flex items-center justify-end gap-2">
                          {ord.status === "SUBMITTED" || ord.status === "PARTIALLY_FILLED" ? (
                            <span onClick={(e) => e.stopPropagation()}>
                              <Button
                                size="sm"
                                variant="secondary"
                                loading={busyOrderId === ord.id}
                                disabled={!writeCaps.canTradeOrder(ord)}
                                title={
                                  !writeCaps.canTradeOrder(ord) ? writeCaps.frozenNonPaperOrderReasonZh : undefined
                                }
                                onClick={() => setConfirmState({ kind: "cancel_order", ord })}
                              >
                                撤单
                              </Button>
                            </span>
                          ) : null}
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
                        </div>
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
  );
}
