"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { AlertTriangle, BellPlus, CheckCircle2, TrendingDown, TrendingUp, X } from "lucide-react";
import { ApiError, createPriceAlert, type PriceAlertItem } from "@/lib/api";
import { usePresence } from "@/lib/motion";
import { InfoTip, MotionTabs, useToast } from "@/components/motion";
import { Button, fmtMoney } from "@/components/ui";

const SMA_PERIODS: { value: 20 | 50 | 100 | 200; label: string; hint: string }[] = [
  { value: 20, label: "MA20", hint: "短期趋势线" },
  { value: 50, label: "MA50", hint: "中期生命线" },
  { value: 100, label: "MA100", hint: "季度均线" },
  { value: 200, label: "MA200", hint: "牛熊分界线" },
];

export function PriceAlertModal({
  open,
  defaultSymbol = "",
  currentPrice,
  currency = "USD",
  onClose,
  onCreated,
}: {
  open: boolean;
  defaultSymbol?: string;
  currentPrice?: number | null;
  currency?: string;
  onClose: () => void;
  onCreated?: (alert: PriceAlertItem) => void;
}) {
  const { toast } = useToast();
  const { mounted, state } = usePresence(open, 190);
  const titleId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);

  const [symbol, setSymbol] = useState(defaultSymbol.toUpperCase());
  const [targetType, setTargetType] = useState<"PRICE" | "SMA">("PRICE");
  const [condition, setCondition] = useState<"ABOVE" | "BELOW">("ABOVE");
  const [targetPrice, setTargetPrice] = useState("");
  const [smaPeriod, setSmaPeriod] = useState<20 | 50 | 100 | 200>(50);
  const [note, setNote] = useState("");
  const [notifyWebhook, setNotifyWebhook] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    setSymbol(defaultSymbol.toUpperCase());
    setErrMsg(null);
    if (currentPrice && currentPrice > 0) {
      const suggested = condition === "ABOVE" ? currentPrice * 1.05 : currentPrice * 0.95;
      setTargetPrice(suggested.toFixed(2));
    } else {
      setTargetPrice("");
    }
    const timer = window.setTimeout(() => inputRef.current?.focus(), 40);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !submitting) {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "Tab" && formRef.current) {
        const focusables = Array.from(
          formRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), a[href], input:not([disabled]), [tabindex]:not([tabindex="-1"])',
          ),
        );
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", onKey);
      prevFocus?.focus?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, defaultSymbol]);

  if (!mounted || typeof document === "undefined") return null;

  const isVisible = state === "open";
  const parsedPrice = Number(targetPrice);
  const hasValidTarget = Number.isFinite(parsedPrice) && parsedPrice > 0;
  const hasLivePrice =
    typeof currentPrice === "number" && Number.isFinite(currentPrice) && currentPrice > 0;

  const distancePct =
    targetType === "PRICE" && hasValidTarget && hasLivePrice
      ? ((parsedPrice - (currentPrice as number)) / (currentPrice as number)) * 100
      : null;

  const alreadyMet =
    targetType === "PRICE" &&
    hasValidTarget &&
    hasLivePrice &&
    ((condition === "ABOVE" && (currentPrice as number) >= parsedPrice) ||
      (condition === "BELOW" && (currentPrice as number) <= parsedPrice));

  const applyQuickOffset = (pct: number) => {
    if (!hasLivePrice) return;
    const next = (currentPrice as number) * (1 + pct / 100);
    setTargetPrice(next.toFixed(2));
    setCondition(pct >= 0 ? "ABOVE" : "BELOW");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanSym = symbol.trim().toUpperCase();
    if (!cleanSym) {
      setErrMsg("请输入股票代码（如 NVDA、0700.HK 或 600519.SH）");
      return;
    }
    if (targetType === "PRICE" && !hasValidTarget) {
      setErrMsg("请填写大于 0 的目标价格");
      return;
    }

    setSubmitting(true);
    setErrMsg(null);
    try {
      const res = await createPriceAlert({
        symbol: cleanSym,
        target_type: targetType,
        condition,
        target_price: targetType === "PRICE" ? parsedPrice : undefined,
        sma_period: targetType === "SMA" ? smaPeriod : undefined,
        note: note.trim() || undefined,
        notify_webhook: notifyWebhook,
      });
      toast({
        tone: "success",
        title: `已创建预警：${res.alert.summary_zh}`,
        description: res.alert.notify_webhook
          ? "已联动站内提醒与 Webhook 外部推送。"
          : "触发后将在信号中心提示。",
      });
      onCreated?.(res.alert);
      onClose();
    } catch (err) {
      const apiErr = err as ApiError;
      setErrMsg(apiErr.message || "创建预警失败，请检查输入");
    } finally {
      setSubmitting(false);
    }
  };

  return createPortal(
    <div
      className="fixed inset-0 z-[80] flex items-end justify-center p-3 sm:items-center"
      role="presentation"
    >
      <div
        onClick={() => !submitting && onClose()}
        className={clsx(
          "absolute inset-0 bg-[#112440]/38 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
          isVisible ? "opacity-100" : "opacity-0",
        )}
        aria-hidden
      />
      <form
        ref={formRef}
        onSubmit={handleSubmit}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={clsx(
          "glass-card-dense relative z-10 w-full max-w-md p-5 shadow-raised will-change-transform",
          "transition-[transform,opacity] duration-normal ease-out-expo",
          isVisible
            ? "translate-y-0 scale-100 opacity-100"
            : "translate-y-3 scale-[0.965] opacity-0",
        )}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accentSoft text-accentStrong">
              <BellPlus className="h-4.5 w-4.5" aria-hidden />
            </span>
            <div>
              <h3 id={titleId} className="text-lead font-semibold text-ink">
                创建价格 / 均线穿越预警
              </h3>
              <p className="text-micro text-muted">
                支持目标价位突破与 MA20/50/100/200 均线真实穿越检测
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="关闭弹窗"
            className="pressable flex h-7 w-7 items-center justify-center rounded-full text-muted hover:bg-panelAlt hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>

        <div className="mt-4 space-y-3.5">
          {/* Symbol + Type Switch */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="text-micro font-medium text-inkSoft">监控标的</span>
              <input
                ref={inputRef}
                value={symbol}
                onChange={(e) => setSymbol(e.target.value.toUpperCase())}
                placeholder="NVDA / 0700.HK / 600519.SH"
                className="num mt-1 h-9 w-full rounded-control border border-lineStrong bg-panelSolid px-3 text-body font-semibold text-ink placeholder:font-normal placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
              />
            </label>
            <div>
              <span className="flex items-center gap-1 text-micro font-medium text-inkSoft">
                预警类型
                <InfoTip text="「价格阈值」在现价触达目标价时立即触发；「均线穿越」会记录创建时所处均线上下侧，仅在发生真实上穿或下穿时触发，避免误报。" />
              </span>
              <div className="mt-1">
                <MotionTabs
                  ariaLabel="预警类型"
                  size="sm"
                  value={targetType}
                  onChange={setTargetType}
                  items={[
                    { id: "PRICE", label: "目标价格" },
                    { id: "SMA", label: "均线穿越" },
                  ]}
                />
              </div>
            </div>
          </div>

          {/* Direction */}
          <div>
            <span className="text-micro font-medium text-inkSoft">触发方向</span>
            <div className="mt-1.5 grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setCondition("ABOVE")}
                className={clsx(
                  "pressable flex items-center justify-center gap-1.5 rounded-control border py-2 text-label font-medium",
                  condition === "ABOVE"
                    ? "border-positive/40 bg-positiveSoft text-positive shadow-subcard"
                    : "border-line bg-panelSolid text-inkSoft hover:bg-panelAlt",
                )}
              >
                <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                {targetType === "SMA" ? "向上突破均线" : "涨至 / 高于目标价"}
              </button>
              <button
                type="button"
                onClick={() => setCondition("BELOW")}
                className={clsx(
                  "pressable flex items-center justify-center gap-1.5 rounded-control border py-2 text-label font-medium",
                  condition === "BELOW"
                    ? "border-negative/40 bg-negativeSoft text-negative shadow-subcard"
                    : "border-line bg-panelSolid text-inkSoft hover:bg-panelAlt",
                )}
              >
                <TrendingDown className="h-3.5 w-3.5" aria-hidden />
                {targetType === "SMA" ? "向下跌破均线" : "跌至 / 低于目标价"}
              </button>
            </div>
          </div>

          {/* Price Input OR SMA Period */}
          {targetType === "PRICE" ? (
            <div>
              <div className="flex items-center justify-between">
                <span className="text-micro font-medium text-inkSoft">
                  目标价格（{currency}）
                </span>
                {hasLivePrice ? (
                  <span className="num text-micro text-muted">
                    当前参考价 {fmtMoney(currentPrice as number, 2, currency)}
                    {distancePct !== null ? (
                      <span
                        className={clsx(
                          "ml-1.5 font-semibold",
                          distancePct >= 0 ? "text-positive" : "text-negative",
                        )}
                      >
                        ({distancePct >= 0 ? "+" : ""}
                        {distancePct.toFixed(1)}%)
                      </span>
                    ) : null}
                  </span>
                ) : null}
              </div>
              <input
                type="number"
                step="any"
                min="0"
                value={targetPrice}
                onChange={(e) => setTargetPrice(e.target.value)}
                placeholder="输入目标价，例如 150.00"
                className="num mt-1 h-9 w-full rounded-control border border-lineStrong bg-panelSolid px-3 text-body font-semibold text-ink focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
              />
              {hasLivePrice ? (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {[-10, -5, 5, 10].map((pct) => (
                    <button
                      key={pct}
                      type="button"
                      onClick={() => applyQuickOffset(pct)}
                      className="pressable num rounded-pill border border-line bg-panelSolid px-2.5 py-0.5 text-[11px] font-medium text-inkSoft hover:border-accent/40 hover:text-accentStrong"
                    >
                      {pct > 0 ? `+${pct}%` : `${pct}%`}
                    </button>
                  ))}
                </div>
              ) : null}
              {alreadyMet ? (
                <div className="mt-2 flex items-start gap-1.5 rounded-[10px] border border-caution/30 bg-cautionSoft/80 px-2.5 py-1.5 text-micro text-caution">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                  <span>当前现价已满足该阈值条件，下次检测将立即触发提醒。</span>
                </div>
              ) : null}
            </div>
          ) : (
            <div>
              <span className="text-micro font-medium text-inkSoft">选择均线周期</span>
              <div className="mt-1.5 grid grid-cols-4 gap-1.5">
                {SMA_PERIODS.map((p) => (
                  <button
                    key={p.value}
                    type="button"
                    onClick={() => setSmaPeriod(p.value)}
                    className={clsx(
                      "pressable flex flex-col items-center rounded-control border py-2",
                      smaPeriod === p.value
                        ? "border-accent/50 bg-accentSoft text-accentStrong shadow-subcard"
                        : "border-line bg-panelSolid text-inkSoft hover:bg-panelAlt",
                    )}
                  >
                    <span className="num text-label font-semibold">{p.label}</span>
                    <span className="text-[10px] text-muted">{p.hint}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Note & Webhook Toggle */}
          <label className="block">
            <span className="text-micro font-medium text-inkSoft">备忘说明（可选）</span>
            <input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              maxLength={120}
              placeholder="例如：放量突破前高考虑建仓 / 跌破止损线复核"
              className="mt-1 h-9 w-full rounded-control border border-lineStrong bg-panelSolid px-3 text-label text-ink placeholder:text-mutedSoft focus:border-accent focus:outline-none focus:ring-2 focus:ring-focus/25"
            />
          </label>

          <label className="flex cursor-pointer items-center justify-between rounded-[11px] border border-line bg-panelSolid px-3 py-2">
            <span className="text-micro font-medium text-inkSoft">
              触发时同步发送至 Webhook（飞书 / 钉钉 / Bark / Telegram）
            </span>
            <input
              type="checkbox"
              checked={notifyWebhook}
              onChange={(e) => setNotifyWebhook(e.target.checked)}
              className="h-4 w-4 rounded border-lineStrong text-accent focus:ring-accent"
            />
          </label>

          {errMsg ? (
            <div className="rounded-[10px] border border-negative/30 bg-negativeSoft px-3 py-2 text-micro text-negative">
              {errMsg}
            </div>
          ) : null}
        </div>

        <div className="mt-5 flex items-center justify-end gap-2">
          <Button type="button" variant="secondary" disabled={submitting} onClick={onClose}>
            取消
          </Button>
          <Button
            type="submit"
            variant="primary"
            loading={submitting}
            icon={<CheckCircle2 className="h-4 w-4" />}
          >
            确认创建预警
          </Button>
        </div>
      </form>
    </div>,
    document.body,
  );
}
