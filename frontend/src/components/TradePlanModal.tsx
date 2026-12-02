"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import clsx from "clsx";
import { ApiError, confirmOrder, type OrderResult, type TradePlan } from "@/lib/api";
import {
  Button,
  Notice,
  Pill,
  fmtMoney,
  fmtPrivateMoney,
  fmtRiskReward,
  inferCurrencyFromSymbol,
} from "@/components/ui";
import { labelOrderSide } from "@/lib/format";
import { resolveTradePlanOrderMeta } from "@/lib/tradePlanOrder";
import { useLatestDefined, usePresence } from "@/lib/motion";
import { useToast } from "@/components/motion";
import { usePreferences } from "@/lib/preferences";

type Props = {
  plan: TradePlan | null;
  open: boolean;
  onClose: () => void;
  onExecuted?: (order: OrderResult) => void;
};

function makeKey(plan: TradePlan) {
  return `qp-${plan.symbol}-${plan.suggested_shares}-${plan.entry_price}-${Date.now()}-${Math.random()
    .toString(36)
    .slice(2, 8)}`;
}

const STATUS_LABEL: Record<TradePlan["status"], string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

/** 非 PENDING 的计划一律不可提交，并且必须给出人能读懂的原因。 */
function blockReason(plan: TradePlan): string | null {
  if (plan.status === "UNAVAILABLE") return "行情不可用：缺有效价格，无法确定入场价与股数，禁止提交。";
  if (plan.status === "NO_EQUITY") {
    return "当前模拟账户无可用权益，请先前往「自动交易 → 账户与跨平台资产」检查或初始化模拟账户。";
  }
  if (plan.status === "TOO_SMALL") return "仓位过小：按当前风险预算算出的股数不足 1 股，禁止提交。";
  if (plan.status !== "PENDING") return `计划状态异常（${plan.status}），不可提交。`;
  return null;
}

export default function TradePlanModal({ plan: rawPlan, open, onClose, onExecuted }: Props) {
  const plan = useLatestDefined(rawPlan);
  const { mounted, state } = usePresence(open && Boolean(rawPlan), 200);
  const { toast } = useToast();
  const { privacyMasked } = usePreferences();

  const [shares, setShares] = useState<string>("");
  const [price, setPrice] = useState<string>("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(null);
  const [result, setResult] = useState<OrderResult | null>(null);
  const [touched, setTouched] = useState(false);
  const [shakeCount, setShakeCount] = useState(0);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const firstFieldRef = useRef<HTMLInputElement | null>(null);
  const idemRef = useRef<string>("");
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  const reset = useCallback(() => {
    if (!plan) return;
    // 后端在 UNAVAILABLE / NO_EQUITY / TOO_SMALL 时均返回 suggested_shares: null，
    // 这里仍保留 > 0 防线，绝不把 0 或缺失值预填进股数输入框。
    const sharesSeed =
      plan.suggested_shares != null && plan.suggested_shares > 0 ? String(plan.suggested_shares) : "";
    setShares(sharesSeed);
    setPrice(plan.entry_price != null ? String(plan.entry_price) : "");
    setError(null);
    setResult(null);
    setTouched(false);
    setSubmitting(false);
    idemRef.current = "";
  }, [plan]);

  useEffect(() => {
    if (open && rawPlan) reset();
  }, [open, rawPlan, reset]);

  // Focus trap, Escape, scroll lock, focus restore (reads dialogRef lazily after portal mount)
  useEffect(() => {
    if (!open || !mounted || !plan) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const bodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const focusables = () =>
      Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])',
        ) || [],
      ).filter((el) => el.offsetParent !== null);

    const planExecutable = plan.status === "PENDING";
    const t = window.setTimeout(() => {
      if (planExecutable && firstFieldRef.current && !firstFieldRef.current.disabled) {
        firstFieldRef.current.focus();
      } else {
        dialogRef.current?.focus();
      }
    }, 30);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const node = dialogRef.current;
      const items = focusables();
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      const insideDialog = node?.contains(document.activeElement) ?? false;
      if (!insideDialog || document.activeElement === node) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
        return;
      }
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
  }, [open, mounted, plan]);

  const parsedShares = Number(shares);
  const parsedPrice = Number(price);

  const blocked = plan ? blockReason(plan) : null;
  const executable = plan?.status === "PENDING";
  const ccy = inferCurrencyFromSymbol(plan?.symbol);

  const validation = useMemo(() => {
    const issues: string[] = [];
    if (!shares || !Number.isFinite(parsedShares) || parsedShares <= 0) issues.push("股数必须为大于 0 的数字");
    if (parsedShares !== Math.floor(parsedShares)) issues.push("模拟盘仅支持整数股");
    if (!price || !Number.isFinite(parsedPrice) || parsedPrice <= 0) issues.push("委托价格必须为大于 0 的数字");
    if (plan?.entry_price == null) issues.push("交易计划缺少入场价，不能提交");
    return issues;
  }, [shares, price, parsedShares, parsedPrice, plan?.entry_price]);

  const estAmount =
    Number.isFinite(parsedShares) && Number.isFinite(parsedPrice) && parsedShares > 0 && parsedPrice > 0
      ? parsedShares * parsedPrice
      : null;

  const orderMeta = useMemo(() => resolveTradePlanOrderMeta(plan?.side), [plan?.side]);

  const cashAvailable = plan?.cash_available ?? null;
  const insufficientCash =
    orderMeta.requiresCashCheck &&
    estAmount != null &&
    cashAvailable != null &&
    estAmount + 1 > cashAvailable;

  const canSubmit =
    Boolean(plan) && executable && !blocked && validation.length === 0 && !submitting && !result && !insufficientCash;

  const submit = async () => {
    if (!plan) return;
    setTouched(true);
    if (!canSubmit) {
      setShakeCount((c) => c + 1);
      return;
    }
    setError(null);
    setSubmitting(true);
    if (!idemRef.current) idemRef.current = makeKey(plan);
    try {
      const order = await confirmOrder({
        symbol: plan.symbol,
        side: orderMeta.side,
        shares: parsedShares,
        price: parsedPrice,
        plan_id: null,
        idempotency_key: idemRef.current,
        note: `plan:${plan.method || "rule_v1"}`,
      });
      setResult(order);
      onExecuted?.(order);
      toast({
        tone: "success",
        title: order.duplicate ? "订单已存在，未重复提交" : `模拟盘已成交 · ${plan.symbol}`,
        description: `${labelOrderSide(order.side)} ${order.shares} 股 @ ${fmtMoney(order.filled_price, 2, ccy)}`,
      });
    } catch (e) {
      const apiErr = e as ApiError;
      setShakeCount((c) => c + 1);
      setError({
        code: apiErr.code,
        message: apiErr.message || "下单失败，请稍后重试。",
      });
    } finally {
      setSubmitting(false);
    }
  };

  if (!mounted || !plan || typeof document === "undefined") return null;

  const showValidation = touched && validation.length > 0;
  const isVisible = state === "open";

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-3">
      <div
        className={clsx(
          "absolute inset-0 bg-[#112440]/42 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
          isVisible ? "opacity-100" : "opacity-0",
        )}
        onClick={onClose}
        aria-hidden
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="trade-plan-title"
        aria-describedby="trade-plan-desc"
        tabIndex={-1}
        className={clsx(
          "glass-card-dense relative flex max-h-[92vh] w-full max-w-xl flex-col overflow-hidden rounded-t-card shadow-raised outline-none will-change-transform sm:rounded-card",
          "transition-[transform,opacity] duration-normal ease-out-expo",
          isVisible
            ? "translate-y-0 scale-100 opacity-100"
            : "translate-y-6 opacity-0 sm:translate-y-2 sm:scale-[0.965]",
        )}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2
              id="trade-plan-title"
              className="flex flex-wrap items-center gap-1.5 text-lead font-semibold leading-tight text-ink"
            >
              <span className="num">{plan.symbol}</span>
              <span className="text-label font-normal text-muted">复核交易计划</span>
              <Pill tone={executable ? "accent" : "negative"} title={plan.status}>
                {STATUS_LABEL[plan.status] ?? plan.status}
              </Pill>
            </h2>
            <p id="trade-plan-desc" className="mt-0.5 text-micro text-muted">
              模拟盘下单，不会发送至真实券商。请核对价格与股数后再确认。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="pressable rounded-control p-1.5 text-muted hover:bg-panelAlt hover:text-ink"
            aria-label="关闭对话框"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          {result ? (
            <div className="animate-qp-fade-up space-y-2.5" role="status" aria-live="polite">
              <div className="flex items-start gap-2.5 rounded-subcard border border-positive/25 bg-positiveSoft/90 px-3 py-2.5">
                <CheckCircle2 className="animate-qp-check-pop mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden />
                <div className="min-w-0">
                  <div className="text-label font-semibold text-positive">
                    {result.duplicate ? "订单已存在，未重复提交" : "模拟成交"}
                  </div>
                  <div className="mt-0.5 num text-micro text-inkSoft">
                    #{result.order_id} · {labelOrderSide(result.side)} {privacyMasked ? "•••" : result.shares} 股 @{" "}
                    {fmtMoney(result.filled_price, 2, ccy)}
                  </div>
                </div>
              </div>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-micro">
                <Row
                  label="成交金额"
                  value={fmtPrivateMoney(result.notional ?? result.shares * result.filled_price, 2, ccy, privacyMasked)}
                />
                <Row label="手续费" value={fmtPrivateMoney(result.commission, 2, "USD", privacyMasked)} />
                <Row label="滑点成本" value={fmtPrivateMoney(result.slippage, 2, "USD", privacyMasked)} />
                <Row label="成交后可用现金" value={fmtPrivateMoney(result.cash_after, 2, "USD", privacyMasked)} />
              </dl>
              <Notice tone="info">
                成交记录已写入模拟账户，可前往「自动交易 → 委托队列与审计」查看完整记录。
              </Notice>
            </div>
          ) : (
            <div className="space-y-3">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-micro">
                <Row label="入场参考价" value={fmtMoney(plan.entry_price, 2, ccy)} />
                <Row label="止损防守价" value={fmtMoney(plan.stop_loss, 2, ccy)} />
                <Row label="第一目标价" value={fmtMoney(plan.target_1, 2, ccy)} />
                <Row label="收益风险比（盈:亏）" value={fmtRiskReward(plan.risk_reward_ratio, 2)} />
                <Row
                  label="建议股数"
                  value={
                    plan.suggested_shares != null && plan.suggested_shares > 0
                      ? privacyMasked
                        ? "••• 股"
                        : `${plan.suggested_shares} 股`
                      : plan.status === "TOO_SMALL"
                        ? "不足 1 股"
                        : "无法给出可行仓位"
                  }
                />
                <Row label="最大风险预算" value={fmtPrivateMoney(plan.max_risk_dollars, 2, "USD", privacyMasked)} />
                <Row label="账户权益" value={fmtPrivateMoney(plan.account_equity ?? null, 2, "USD", privacyMasked)} />
                <Row label="可用现金" value={fmtPrivateMoney(cashAvailable, 2, "USD", privacyMasked)} />
                <Row label="计划有效期" value={plan.expiry_date || "—"} />
                <Row
                  label="行情时间"
                  value={plan.price_as_of ? new Date(plan.price_as_of).toLocaleString("zh-CN") : "不可用"}
                />
              </dl>

              {blocked ? (
                <Notice tone="warn" title={`该计划不可提交（${STATUS_LABEL[plan.status] ?? plan.status}）`}>
                  {plan.reason || blocked}
                </Notice>
              ) : null}

              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label htmlFor="order-shares" className="block text-micro font-medium text-inkSoft">
                    委托股数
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
                    disabled={submitting || !executable}
                    aria-invalid={showValidation && validation.some((v) => v.includes("股数"))}
                    className={clsx(
                      "num mt-1 w-full rounded-control border bg-panelSolid px-2.5 py-1.5 text-right text-label tabular-nums focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30",
                      showValidation && validation.some((v) => v.includes("股数"))
                        ? "border-negative/50"
                        : "border-lineStrong",
                      (submitting || !executable) && "bg-canvas text-muted",
                    )}
                  />
                </div>
                <div>
                  <label htmlFor="order-price" className="block text-micro font-medium text-inkSoft">
                    委托价格（{ccy}）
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
                    disabled={submitting || !executable}
                    aria-invalid={showValidation && validation.some((v) => v.includes("价格"))}
                    className={clsx(
                      "num mt-1 w-full rounded-control border bg-panelSolid px-2.5 py-1.5 text-right text-label tabular-nums focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30",
                      showValidation && validation.some((v) => v.includes("价格"))
                        ? "border-negative/50"
                        : "border-lineStrong",
                      (submitting || !executable) && "bg-canvas text-muted",
                    )}
                  />
                </div>
              </div>

              <div className="space-y-1 rounded-subcard bg-panelAlt/90 px-3 py-2 text-micro text-inkSoft">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span>预计委托金额</span>
                  <span className="num text-label font-semibold text-ink">
                    {fmtPrivateMoney(estAmount, 2, ccy, privacyMasked)}
                  </span>
                </div>
                {ccy !== "USD" ? (
                  <div className="text-nano text-muted">
                    标价币种 {ccy} · 本地模拟账户以 USD 记账，请结合当前汇率核对仓位。
                  </div>
                ) : null}
                {insufficientCash ? (
                  <div className="num text-negative">
                    可用现金不足（当前可用 {fmtPrivateMoney(cashAvailable, 2, "USD", privacyMasked)}）
                  </div>
                ) : null}
              </div>

              {showValidation ? (
                <ul key={`val-${shakeCount}`} className="animate-qp-shake space-y-0.5 text-micro text-negative" role="alert">
                  {validation.map((v) => (
                    <li key={v}>· {v}</li>
                  ))}
                </ul>
              ) : null}

              {error ? (
                <div
                  key={`err-${shakeCount}`}
                  className="animate-qp-shake flex items-start gap-2 rounded-subcard border border-negative/25 bg-negativeSoft px-3 py-2 text-micro text-inkSoft"
                  role="alert"
                >
                  <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-negative" aria-hidden />
                  <span>
                    {error.message}
                    {error.code ? <span className="ml-1 text-muted">（{error.code}）</span> : null}
                  </span>
                </div>
              ) : null}

              {plan.thesis ? (
                <div className="rounded-subcard border border-line bg-panelAlt/80 px-3 py-2 text-micro text-inkSoft">
                  <span className="text-label font-medium text-ink">规则生成依据</span>
                  <p className="mt-0.5 leading-relaxed">{plan.thesis}</p>
                  {plan.invalidation_condition ? (
                    <p className="mt-1 text-muted">失效条件：{plan.invalidation_condition}</p>
                  ) : null}
                </div>
              ) : null}

              <p className="text-nano text-muted">
                提交即视为确认这是一笔模拟盘交易。数据来源于上方「行情时间」；若市场价格已波动请重新生成计划。
              </p>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-line bg-panelAlt/80 px-4 py-2.5">
          {result ? (
            <>
              <Button variant="secondary" size="sm" href="/trading?tab=orders" onClick={onClose}>
                查看委托记录
              </Button>
              <Button variant="primary" size="sm" onClick={onClose}>
                完成
              </Button>
            </>
          ) : (
            <>
              {!executable ? (
                <span className="mr-auto text-nano text-negative">
                  {STATUS_LABEL[plan.status] ?? plan.status} · 提交已禁用
                </span>
              ) : null}
              <Button variant="secondary" size="sm" onClick={onClose} disabled={submitting}>
                取消
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={submit}
                loading={submitting}
                disabled={!canSubmit}
                title={
                  !executable
                    ? blocked || "该计划不可提交"
                    : insufficientCash
                      ? "可用现金不足"
                      : validation.length
                        ? "请先修正输入"
                        : orderMeta.confirmLabel
                }
              >
                {orderMeta.confirmLabel}
              </Button>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-2 border-b border-line/60 py-0.5">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="num truncate text-right font-medium text-ink">{value}</dd>
    </div>
  );
}
