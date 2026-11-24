"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import clsx from "clsx";
import { ApiError, confirmOrder, type OrderResult, type TradePlan } from "@/lib/api";
import { Button, Notice, Pill, fmtMoney, fmtNumber } from "@/components/ui";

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

const STATUS_LABEL: Record<TradePlan["status"], string> = {
  PENDING: "待复核",
  UNAVAILABLE: "行情不可用",
  NO_EQUITY: "无账户权益",
  TOO_SMALL: "仓位过小",
};

/** 非 PENDING 的计划一律不可提交，并且必须给出人能读懂的原因。 */
function blockReason(plan: TradePlan): string | null {
  if (plan.status === "UNAVAILABLE") return "行情不可用：缺有效价格，无法确定入场价与股数，禁止提交。";
  if (plan.status === "NO_EQUITY") return "无账户权益：算不出仓位规模，禁止提交。请先在「数据与设置」录入模拟账户权益。";
  if (plan.status === "TOO_SMALL") return "仓位过小：按当前风险预算算出的股数不足 1 股，禁止提交。";
  if (plan.status !== "PENDING") return `计划状态为 ${plan.status}，不可提交。`;
  return null;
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

    // 计划不可执行时股数输入框是 disabled 的，.focus() 对 disabled 元素是 no-op，
    // 焦点会留在遮罩后面的触发按钮上，aria-modal 的焦点承诺就失效了。
    // 这时退到 dialog 容器本身（tabIndex=-1），屏幕阅读器会先朗读标题与不可提交原因。
    const planExecutable = plan.status === "PENDING";
    const t = window.setTimeout(() => {
      if (planExecutable && firstFieldRef.current && !firstFieldRef.current.disabled) {
        firstFieldRef.current.focus();
      } else {
        node?.focus();
      }
    }, 30);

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
      // 焦点可能停在 dialog 容器本身（tabIndex=-1）或意外落在遮罩外，
      // 这两种情况下 activeElement 既不等于 first 也不等于 last，原逻辑不会接管。
      // 统一把 Tab / Shift+Tab 拉回对话框内的首尾两端。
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
  }, [open, onClose, plan.status]);

  const parsedShares = Number(shares);
  const parsedPrice = Number(price);

  const blocked = blockReason(plan);
  const executable = plan.status === "PENDING";

  // 输入层面的校验与「计划本身不可执行」分开：前者逐条列红字，后者用 Notice 说明原因。
  const validation = useMemo(() => {
    const issues: string[] = [];
    if (!shares || !Number.isFinite(parsedShares) || parsedShares <= 0) issues.push("股数必须为大于 0 的数字");
    if (parsedShares !== Math.floor(parsedShares)) issues.push("模拟盘仅支持整数股");
    if (!price || !Number.isFinite(parsedPrice) || parsedPrice <= 0) issues.push("委托价格必须为大于 0 的数字");
    if (plan.entry_price == null) issues.push("交易计划缺少入场价，不能提交");
    return issues;
  }, [shares, price, parsedShares, parsedPrice, plan.entry_price]);

  const estAmount =
    Number.isFinite(parsedShares) && Number.isFinite(parsedPrice) && parsedShares > 0 && parsedPrice > 0
      ? parsedShares * parsedPrice
      : null;

  const cashAvailable = plan.cash_available ?? null;
  const insufficientCash =
    estAmount != null && cashAvailable != null && estAmount + 1 > cashAvailable;

  const canSubmit =
    executable && !blocked && validation.length === 0 && !submitting && !result && !insufficientCash;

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
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-3">
      <div className="absolute inset-0 bg-ink/50" onClick={onClose} aria-hidden />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="trade-plan-title"
        aria-describedby="trade-plan-desc"
        tabIndex={-1}
        className="relative flex max-h-[92vh] w-full max-w-xl flex-col overflow-hidden rounded-t-card bg-panel shadow-raised outline-none sm:rounded-card"
      >
        <div className="flex items-start justify-between gap-3 border-b border-line px-3 py-2">
          <div className="min-w-0">
            <h2 id="trade-plan-title" className="flex flex-wrap items-center gap-1.5 text-lead font-semibold leading-tight text-ink">
              <span className="num">{plan.symbol}</span>
              <span className="text-label font-normal text-muted">复核交易计划</span>
              <Pill tone={executable ? "accent" : "negative"}>{STATUS_LABEL[plan.status] ?? plan.status}</Pill>
              <span className="num text-nano font-normal text-mutedSoft">{plan.status}</span>
            </h2>
            <p id="trade-plan-desc" className="mt-0.5 text-micro text-muted">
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

        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2.5">
          {result ? (
            <div className="space-y-2" role="status" aria-live="polite">
              <div className="flex items-start gap-2 rounded-control border border-positive/25 bg-positiveSoft px-2.5 py-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-positive" aria-hidden />
                <div className="min-w-0">
                  <div className="text-label font-medium text-positive">
                    {result.duplicate ? "订单已存在，未重复提交" : "模拟成交"}
                  </div>
                  <div className="mt-0.5 num text-micro text-inkSoft">
                    #{result.order_id} · {result.side} {result.shares} 股 @ {fmtMoney(result.filled_price)}
                  </div>
                </div>
              </div>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-micro">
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
            <div className="space-y-2.5">
              <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-micro">
                <Row label="入场参考价" value={fmtMoney(plan.entry_price)} />
                <Row label="止损价" value={fmtMoney(plan.stop_loss)} />
                <Row label="第一目标" value={fmtMoney(plan.target_1)} />
                <Row label="盈亏比" value={plan.risk_reward_ratio != null ? `1 : ${fmtNumber(plan.risk_reward_ratio, 2)}` : "—"} />
                <Row
                  label="建议股数"
                  value={
                    plan.suggested_shares != null && plan.suggested_shares > 0
                      ? `${plan.suggested_shares} 股`
                      : plan.status === "TOO_SMALL"
                        ? "不足 1 股"
                        : "无法给出可行仓位"
                  }
                />
                <Row label="最大风险金额" value={fmtMoney(plan.max_risk_dollars)} />
                <Row label="账户权益" value={fmtMoney(plan.account_equity ?? null)} />
                <Row label="可用现金" value={fmtMoney(cashAvailable)} />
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

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label htmlFor="order-shares" className="block text-micro font-medium text-inkSoft">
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
                    disabled={submitting || !executable}
                    aria-invalid={showValidation && validation.some((v) => v.includes("股数"))}
                    className={clsx(
                      "num mt-0.5 w-full rounded-control border px-2 py-1 text-right text-label tabular-nums focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30",
                      showValidation && validation.some((v) => v.includes("股数"))
                        ? "border-negative/40"
                        : "border-lineStrong",
                      (submitting || !executable) && "bg-canvas text-muted",
                    )}
                  />
                </div>
                <div>
                  <label htmlFor="order-price" className="block text-micro font-medium text-inkSoft">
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
                    disabled={submitting || !executable}
                    aria-invalid={showValidation && validation.some((v) => v.includes("价格"))}
                    className={clsx(
                      "num mt-0.5 w-full rounded-control border px-2 py-1 text-right text-label tabular-nums focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/30",
                      showValidation && validation.some((v) => v.includes("价格"))
                        ? "border-negative/40"
                        : "border-lineStrong",
                      (submitting || !executable) && "bg-canvas text-muted",
                    )}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-baseline justify-between gap-2 rounded-control bg-canvas px-2 py-1 text-micro text-inkSoft">
                <span>预计金额</span>
                <span className="num text-label font-medium text-ink">{fmtMoney(estAmount)}</span>
                {insufficientCash ? (
                  <span className="num text-negative">现金不足（可用 {fmtMoney(cashAvailable)}）</span>
                ) : null}
              </div>

              {showValidation ? (
                <ul className="space-y-0.5 text-micro text-negative" role="alert">
                  {validation.map((v) => (
                    <li key={v}>· {v}</li>
                  ))}
                </ul>
              ) : null}

              {error ? (
                <div
                  className="flex items-start gap-2 rounded-control border border-negative/25 bg-negativeSoft px-2 py-1.5 text-micro text-inkSoft"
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
                <div className="rounded-control border border-line bg-panelAlt px-2 py-1.5 text-micro text-inkSoft">
                  <span className="text-label font-medium text-ink">计划说明（规则生成）</span>
                  <p className="mt-0.5">{plan.thesis}</p>
                  {plan.invalidation_condition ? (
                    <p className="mt-0.5 text-muted">失效条件：{plan.invalidation_condition}</p>
                  ) : null}
                </div>
              ) : null}

              <p className="text-nano text-muted">
                提交即视为确认这是一笔模拟交易。数据来源于上方「行情时间」所示时刻；若价格已变化请重新生成计划。
              </p>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-1.5 border-t border-line bg-panelAlt px-3 py-2">
          {result ? (
            <>
              <Button variant="secondary" size="sm" onClick={onClose}>
                关闭
              </Button>
              <Button variant="primary" size="sm" onClick={onClose}>
                完成
              </Button>
            </>
          ) : (
            <>
              {!executable ? (
                <span className="mr-auto text-nano text-negative">{STATUS_LABEL[plan.status] ?? plan.status} · 提交已禁用</span>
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
                title={!executable ? blocked || "该计划不可提交" : insufficientCash ? "可用现金不足" : validation.length ? "请先修正输入" : "确认模拟买入"}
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
    <div className="flex items-baseline justify-between gap-2 border-b border-line/60 py-px">
      <dt className="shrink-0 text-muted">{label}</dt>
      <dd className="num truncate text-right font-medium text-ink">{value}</dd>
    </div>
  );
}
