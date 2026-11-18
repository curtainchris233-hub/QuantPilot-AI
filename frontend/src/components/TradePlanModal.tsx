"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import clsx from "clsx";
import { ApiError, confirmOrder, type OrderResult, type TradePlan } from "@/lib/api";
import { Badge, Button, Notice, fmtMoney, fmtNumber, fmtPct } from "@/components/ui";

type Props = {
  plan: TradePlan;
  open: boolean;
  onClose: () => void;
  onExecuted?: (order: OrderResult) => void;
};

function makeKey(plan: TradePlan) {
  return `qp-${plan.symbol}-${plan.suggested_shares}-${plan.entry_price}-${Date.now()}-${Math.random()
    .toString(36)
    .slice(2, 8)}`;
}

export default function TradePlanModal({ plan, open, onClose, onExecuted }: Props) {
  const [shares, setShares] = useState<string>("");
  const [price, setPrice] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(null);
  const [result, setResult] = useState<OrderResult | null>(null);
  const [touched, setTouched] = useState(false);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const firstFieldRef = useRef<HTMLInputElement | null>(null);
  const idemRef = useRef<string>("");

  const reset = useCallback(() => {
    setShares(plan.suggested_shares != null ? String(plan.suggested_shares) : "");
    setPrice(plan.entry_price != null ? String(plan.entry_price) : "");
    setError(null);
    setResult(null);
    setTouched(false);
    setSubmitting(false);
    idemRef.current = "";
  }, [plan.entry_price, plan.suggested_shares]);

  useEffect(() => {
    if (open) reset();
  }, [open, reset]);

  // Focus trap, Escape, scroll lock, focus restore
  useEffect(() => {
    if (!open) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const node = dialogRef.current;
    const focusables = () =>
      Array.from(
        node?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])',
        ) || [],
      ).filter((el) => el.offsetParent !== null);

    const t = window.setTimeout(() => firstFieldRef.current?.focus(), 30);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== "Tab") return;
      const items = focusables();
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(t);
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = bodyOverflow;
      (previouslyFocused || null)?.focus?.();
    };
  }, [open, onClose]);

  const parsedShares = Number(shares);
  const parsedPrice = Number(price);

  const validation = useMemo(() => {
    const issues: string[] = [];
    if (!shares || !Number.isFinite(parsedShares) || parsedShares <= 0) issues.push("股数必须为大于 0 的数字");
    if (parsedShares !== Math.floor(parsedShares)) issues.push("模拟盘仅支持整数股");
    if (!price || !Number.isFinite(parsedPrice) || parsedPrice <= 0) issues.push("委托价格必须为大于 0 的数字");
    if (plan.entry_price == null) issues.push("交易计划缺少入场价，不能提交");
    if (plan.status !== "PENDING") issues.push(`交易计划状态为 ${plan.status}，不可执行`);
    return issues;
  }, [shares, price, parsedShares, parsedPrice, plan.entry_price, plan.status]);

  const estAmount =
    Number.isFinite(parsedShares) && Number.isFinite(parsedPrice) && parsedShares > 0 && parsedPrice > 0
      ? parsedShares * parsedPrice
      : null;

  const cashAvailable = plan.cash_available ?? null;
  const insufficientCash =
    estAmount != null && cashAvailable != null && estAmount + 1 > cashAvailable;

  const canSubmit = validation.length === 0 && !submitting && !result && !insufficientCash;

  const submit = async () => {
    setTouched(true);
    if (!canSubmit) return;
    setError(null);
    setSubmitting(true);
    if (!idemRef.current) idemRef.current = makeKey(plan);
    try {
      const order = await confirmOrder({
        symbol: plan.symbol,
        side: "BUY",
        shares: parsedShares,
        price: parsedPrice,
        plan_id: null,
        idempotency_key: idemRef.current,
        note: `plan:${plan.method || "rule_v1"}`,
      });
      setResult(order);
      onExecuted?.(order);
    } catch (e) {
      const apiErr = e as ApiError;
      setError({
        code: apiErr.code,
        message: apiErr.message || "下单失败，请稍后重试。",
      });
    } finally {
      setSubmitting(false);
    }
  };

  if (!open) return null;

  const showValidation = touched && validation.length > 0;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4">
      <div className="absolute inset-0 bg-ink/50" onClick={onClose} aria-hidden />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="trade-plan-title"
        aria-describedby="trade-plan-desc"
        className="relative flex max-h-[92vh] w-full max-w-lg flex-col overflow-hidden rounded-t-card bg-panel shadow-raised sm:rounded-card"
      >
        <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-3.5">
          <div className="min-w-0">
            <h2 id="trade-plan-title" className="text-lead font-semibold text-ink">
              复核交易计划 · {plan.symbol}
            </h2>
            <p id="trade-plan-desc" className="mt-0.5 text-label text-muted">
              模拟盘下单，不会发送至真实券商。请核对价格与股数后再提交。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-control p-1 text-muted hover:bg-canvas hover:text-ink"
            aria-label="关闭对话框"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {result ? (
            <div className="space-y-3" role="status" aria-live="polite">
              <div className="flex items-start gap-2.5 rounded-control border border-positive/25 bg-positiveSoft px-3 py-2.5">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden />
                <div>
                  <div className="text-body font-medium text-positive">
                    {result.duplicate ? "订单已存在，未重复提交" : "模拟成交"}
                  </div>
                  <div className="mt-0.5 text-label text-inkSoft">
                    订单号 #{result.order_id} · {result.side} {result.shares} 股 @ {fmtMoney(result.filled_price)}
                  </div>
                </div>
              </div>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-label">
                <Row label="成交金额" value={fmtMoney(result.notional ?? result.shares * result.filled_price)} />
                <Row label="手续费" value={fmtMoney(result.commission)} />
                <Row label="滑点成本" value={fmtMoney(result.slippage)} />
                <Row label="成交后现金" value={fmtMoney(result.cash_after)} />
              </dl>
              <Notice tone="info">
                成交记录已写入模拟账户，可在「工作台 → 模拟账户」或本页「最近订单」中查看。
              </Notice>
            </div>
          ) : (
            <div className="space-y-4">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-label">
                <Row label="入场参考价" value={fmtMoney(plan.entry_price)} />
                <Row label="止损价" value={fmtMoney(plan.stop_loss)} />
                <Row label="第一目标" value={fmtMoney(plan.target_1)} />
                <Row label="盈亏比" value={plan.risk_reward_ratio != null ? `1 : ${plan.risk_reward_ratio}` : "—"} />
                <Row label="建议股数" value={plan.suggested_shares != null ? `${plan.suggested_shares} 股` : "—"} />
                <Row label="最大风险金额" value={fmtMoney(plan.max_risk_dollars)} />
                <Row label="账户权益" value={fmtMoney(plan.account_equity ?? null)} />
                <Row label="可用现金" value={fmtMoney(cashAvailable)} />
                <Row label="计划有效期" value={plan.expiry_date || "—"} />
                <Row label="行情时间" value={plan.price_as_of ? new Date(plan.price_as_of).toLocaleString("zh-CN") : "—"} />
              </dl>

              {plan.status !== "PENDING" ? (
                <Notice tone="warn" title={`该计划当前不可执行（${plan.status}）`}>
                  {plan.reason || "计划缺少必要字段，请重新生成。"}
                </Notice>
              ) : null}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="order-shares" className="block text-label font-medium text-inkSoft">
                    股数
                  </label>
                  <input
                    id="order-shares"
                    ref={firstFieldRef}
                    type="number"
                    min={1}
                    step={1}
                    inputMode="numeric"
                    value={shares}
                    onChange={(e) => {
                      setShares(e.target.value);
                      setError(null);
                    }}
                    disabled={submitting}
                    aria-invalid={showValidation && validation.some((v) => v.includes("股数"))}
                    className="num mt-1 w-full rounded-control border border-lineStrong px-3 py-2 text-body focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
                  />
                </div>
                <div>
                  <label htmlFor="order-price" className="block text-label font-medium text-inkSoft">
                    委托价格（USD）
                  </label>
                  <input
                    id="order-price"
                    type="number"
                    min={0.01}
                    step="0.01"
                    inputMode="decimal"
                    value={price}
                    onChange={(e) => {
                      setPrice(e.target.value);
                      setError(null);
                    }}
                    disabled={submitting}
                    aria-invalid={showValidation && validation.some((v) => v.includes("价格"))}
                    className="num mt-1 w-full rounded-control border border-lineStrong px-3 py-2 text-body focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30"
                  />
                </div>
              </div>

              <div className="rounded-control bg-canvas px-3 py-2 text-label text-inkSoft">
                预计金额 <span className="num font-medium text-ink">{fmtMoney(estAmount)}</span>
                {insufficientCash ? (
                  <span className="ml-2 text-negative">现金不足（可用 {fmtMoney(cashAvailable)}）</span>
                ) : null}
              </div>

              {showValidation ? (
                <ul className="space-y-0.5 text-label text-negative" role="alert">
                  {validation.map((v) => (
                    <li key={v}>· {v}</li>
                  ))}
                </ul>
              ) : null}

              {error ? (
                <div className="flex items-start gap-2 rounded-control border border-negative/25 bg-negativeSoft px-3 py-2 text-label text-inkSoft" role="alert">
                  <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                  <span>
                    {error.message}
                    {error.code ? <span className="ml-1 text-muted">（{error.code}）</span> : null}
                  </span>
                </div>
              ) : null}

              {plan.thesis ? (
                <div className="rounded-control border border-line bg-panelAlt px-3 py-2 text-label text-inkSoft">
                  <span className="font-medium text-ink">计划说明（规则生成）</span>
                  <p className="mt-1">{plan.thesis}</p>
                  {plan.invalidation_condition ? (
                    <p className="mt-1 text-muted">失效条件：{plan.invalidation_condition}</p>
                  ) : null}
                </div>
              ) : null}

              <p className="text-micro text-muted">
                提交即视为确认这是一笔模拟交易。数据来源于上方「行情时间」所示时刻；若价格已变化请重新生成计划。
              </p>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-line bg-panelAlt px-5 py-3">
          {result ? (
            <>
              <Button variant="secondary" onClick={onClose}>
                关闭
              </Button>
              <Button variant="primary" onClick={onClose}>
                完成
              </Button>
            </>
          ) : (
            <>
              <Button variant="secondary" onClick={onClose} disabled={submitting}>
                取消
              </Button>
              <Button
                variant="primary"
                onClick={submit}
                loading={submitting}
                disabled={!canSubmit}
                title={
                  insufficientCash
                    ? "可用现金不足"
                    : validation.length
                      ? "请先修正输入"
                      : "确认模拟买入"
                }
              >
                确认模拟买入
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-2 border-b border-line/60 pb-1">
      <dt className="text-muted">{label}</dt>
      <dd className="num font-medium text-ink">{value}</dd>
    </div>
  );
}
