"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import Link from "next/link";
import clsx from "clsx";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  HelpCircle,
  Info,
  X,
} from "lucide-react";
import { useLatestDefined, usePrefersReducedMotion, usePresence } from "@/lib/motion";

/* ────────────────────────────────────────────────────────────────────────── *
 * 1. Global Frosted Glass Toast System (Non-blocking, auto-dismiss, Undo CTA)
 * ────────────────────────────────────────────────────────────────────────── */

export type ToastTone = "success" | "info" | "warn" | "danger";

export type ToastInput = {
  tone?: ToastTone;
  title: string;
  description?: string;
  durationMs?: number;
  action?: {
    label: string;
    onClick?: () => void;
    href?: string;
  };
};

type ToastItem = ToastInput & {
  id: string;
  tone: ToastTone;
  closing: boolean;
};

type ToastContextValue = {
  toast: (input: ToastInput) => string;
  dismiss: (id: string) => void;
};

const ToastContext = createContext<ToastContextValue | null>(null);

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    return {
      toast: () => "",
      dismiss: () => {},
    };
  }
  return ctx;
}

const TOAST_TONE_META: Record<
  ToastTone,
  { icon: typeof CheckCircle2; iconCls: string; accentBar: string; role: "status" | "alert" }
> = {
  success: {
    icon: CheckCircle2,
    iconCls: "text-positive animate-qp-check-pop",
    accentBar: "bg-positive",
    role: "status",
  },
  info: {
    icon: Info,
    iconCls: "text-accent",
    accentBar: "bg-accent",
    role: "status",
  },
  warn: {
    icon: AlertTriangle,
    iconCls: "text-caution",
    accentBar: "bg-caution",
    role: "alert",
  },
  danger: {
    icon: AlertCircle,
    iconCls: "text-negative",
    accentBar: "bg-negative",
    role: "alert",
  },
};

function ToastCard({
  item,
  index,
  onDismiss,
}: {
  item: ToastItem;
  index: number;
  onDismiss: (id: string) => void;
}) {
  const meta = TOAST_TONE_META[item.tone];
  const Icon = meta.icon;
  const initialMs =
    item.durationMs ??
    (item.tone === "danger" || item.tone === "warn" ? 5600 : item.action ? 5200 : 3800);
  const remainingRef = useRef<number>(initialMs);
  const startedAtRef = useRef<number>(Date.now());
  const timerRef = useRef<number | null>(null);

  const scheduleDismiss = useCallback(() => {
    if (remainingRef.current <= 0) return;
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    startedAtRef.current = Date.now();
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      onDismiss(item.id);
    }, remainingRef.current);
  }, [item.id, onDismiss]);

  const pauseDismiss = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
      const elapsed = Date.now() - startedAtRef.current;
      remainingRef.current = Math.max(800, remainingRef.current - elapsed);
    }
  }, []);

  useEffect(() => {
    if (initialMs <= 0) return;
    remainingRef.current = initialMs;
    scheduleDismiss();
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [initialMs, scheduleDismiss]);

  return (
    <div
      role={meta.role}
      onMouseEnter={pauseDismiss}
      onMouseLeave={scheduleDismiss}
      style={{
        transform: item.closing
          ? "translate3d(18px, 0, 0) scale(0.96)"
          : `translate3d(0, 0, 0) scale(${Math.max(0.94, 1 - index * 0.025)})`,
        opacity: item.closing ? 0 : 1,
      }}
      className={clsx(
        "glass-card-dense pointer-events-auto relative flex w-full max-w-[360px] items-start gap-2.5 overflow-hidden px-3.5 py-3 shadow-raised",
        "transition-[transform,opacity] duration-normal ease-out-expo animate-qp-fade-up",
      )}
    >
      <span className={clsx("absolute bottom-2 left-0 top-2 w-[3px] rounded-r-full", meta.accentBar)} aria-hidden />
      <Icon className={clsx("mt-0.5 h-4 w-4 shrink-0", meta.iconCls)} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="text-label font-semibold text-ink">{item.title}</div>
        {item.description ? (
          <p className="mt-0.5 text-micro leading-relaxed text-inkSoft">{item.description}</p>
        ) : null}
        {item.action ? (
          <div className="mt-2">
            {item.action.href ? (
              <Link
                href={item.action.href}
                onClick={() => onDismiss(item.id)}
                className="inline-flex items-center gap-1 rounded-pill bg-accentSoft px-2.5 py-1 text-micro font-semibold text-accentStrong transition-colors duration-instant hover:bg-accent hover:text-onAccent"
              >
                {item.action.label}
              </Link>
            ) : (
              <button
                type="button"
                onClick={() => {
                  item.action?.onClick?.();
                  onDismiss(item.id);
                }}
                className="pressable inline-flex items-center gap-1 rounded-pill bg-accentSoft px-2.5 py-1 text-micro font-semibold text-accentStrong hover:bg-accent hover:text-onAccent"
              >
                {item.action.label}
              </button>
            )}
          </div>
        ) : null}
      </div>
      <button
        type="button"
        onClick={() => onDismiss(item.id)}
        aria-label="关闭通知"
        className="pressable -mr-1 -mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-muted hover:bg-panelAlt hover:text-ink"
      >
        <X className="h-3.5 w-3.5" aria-hidden />
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const reduced = usePrefersReducedMotion();

  const dismiss = useCallback(
    (id: string) => {
      if (reduced) {
        setItems((prev) => prev.filter((x) => x.id !== id));
        return;
      }
      setItems((prev) => prev.map((x) => (x.id === id ? { ...x, closing: true } : x)));
      window.setTimeout(() => {
        setItems((prev) => prev.filter((x) => x.id !== id));
      }, 200);
    },
    [reduced],
  );

  const toast = useCallback((input: ToastInput) => {
    const id = `t-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const next: ToastItem = {
      ...input,
      id,
      tone: input.tone || "info",
      closing: false,
    };
    setItems((prev) => [next, ...prev.filter((x) => !x.closing)].slice(0, 3));
    return id;
  }, []);

  return (
    <ToastContext.Provider value={{ toast, dismiss }}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 right-3 z-[70] flex w-[calc(100vw-24px)] max-w-[360px] flex-col-reverse gap-2 md:bottom-5 md:right-5"
      >
        {items.map((item, idx) => (
          <ToastCard key={item.id} item={item} index={idx} onDismiss={dismiss} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 2. Accessible Non-Blocking ConfirmDialog (Anti-Misclick Guard)
 * ────────────────────────────────────────────────────────────────────────── */

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = "确认执行",
  cancelLabel = "取消",
  tone = "danger",
  loading = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "danger" | "warn" | "primary";
  loading?: boolean;
  onConfirm: () => void | Promise<void>;
  onCancel: () => void;
}) {
  const { mounted, state } = usePresence(open, 190);
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const onCancelRef = useRef(onCancel);
  const loadingRef = useRef(loading);
  onCancelRef.current = onCancel;
  loadingRef.current = loading;

  // Freeze copy during the 190ms exit fade so callers clearing confirmState never flash "undefined" or wrong text.
  const snap = useLatestDefined(
    open ? { title, description, confirmLabel, cancelLabel, tone } : null,
  );

  useEffect(() => {
    if (!open || !mounted) return;
    const prev = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => cancelRef.current?.focus(), 20);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !loadingRef.current) {
        e.preventDefault();
        onCancelRef.current();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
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
      prev?.focus?.();
    };
  }, [open, mounted]);

  if (!mounted || !snap || typeof document === "undefined") return null;

  const isVisible = state === "open";
  const confirmCls =
    snap.tone === "danger"
      ? "bg-negative text-onSolid hover:bg-[#AE243A] border border-white/25 shadow-[0_5px_16px_rgba(199,50,73,0.28)]"
      : snap.tone === "warn"
        ? "bg-caution text-onSolid hover:bg-[#8B4D0A] border border-white/25 shadow-[0_5px_16px_rgba(161,91,14,0.26)]"
        : "btn-glacier-primary";

  return createPortal(
    <div
      className="fixed inset-0 z-[80] flex items-end justify-center p-3 sm:items-center"
      role="presentation"
    >
      <div
        onClick={() => !loading && onCancel()}
        className={clsx(
          "absolute inset-0 bg-[#112440]/38 backdrop-blur-[2px] transition-opacity duration-normal ease-out-expo",
          isVisible ? "opacity-100" : "opacity-0",
        )}
        aria-hidden
      />
      <div
        ref={dialogRef}
        role="alertdialog"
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
        <div className="flex items-start gap-3">
          <span
            className={clsx(
              "mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full",
              snap.tone === "danger"
                ? "bg-negativeSoft text-negative"
                : snap.tone === "warn"
                  ? "bg-cautionSoft text-caution"
                  : "bg-accentSoft text-accentStrong",
            )}
          >
            {snap.tone === "danger" ? (
              <AlertCircle className="h-5 w-5" aria-hidden />
            ) : snap.tone === "warn" ? (
              <AlertTriangle className="h-5 w-5" aria-hidden />
            ) : (
              <Info className="h-5 w-5" aria-hidden />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <h3 id={titleId} className="text-lead font-semibold text-ink">
              {snap.title}
            </h3>
            <div className="mt-1.5 text-body leading-relaxed text-inkSoft">{snap.description}</div>
          </div>
        </div>
        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            disabled={loading}
            onClick={onCancel}
            className="btn-glacier-secondary inline-flex h-9 items-center justify-center rounded-control px-4 text-body font-medium disabled:opacity-50"
          >
            {snap.cancelLabel}
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={onConfirm}
            className={clsx(
              "pressable inline-flex h-9 items-center justify-center gap-1.5 rounded-control px-4 text-body font-semibold disabled:opacity-50",
              confirmCls,
            )}
          >
            {snap.confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 3. InfoTip — Self-Explanatory Plain-Chinese Quant Glossary Tooltip (Portaled)
 * ────────────────────────────────────────────────────────────────────────── */

export function InfoTip({
  text,
  label = "查看术语说明",
  className,
}: {
  text: string;
  label?: string;
  className?: string;
}) {
  const tipId = useId();
  const [hovered, setHovered] = useState(false);
  const [pinned, setPinned] = useState(false);
  const open = hovered || pinned;
  const { mounted, state } = usePresence(open, 140);
  const wrapRef = useRef<HTMLSpanElement | null>(null);
  const [pos, setPos] = useState<{ left: number; top: number; placement: "top" | "bottom" } | null>(
    null,
  );

  const updatePos = useCallback(() => {
    const el = wrapRef.current;
    if (!el || typeof window === "undefined") return;
    const rect = el.getBoundingClientRect();
    const tipWidth = 224;
    const margin = 12;
    const center = rect.left + rect.width / 2;
    const left = Math.max(margin, Math.min(window.innerWidth - tipWidth - margin, center - tipWidth / 2));
    const placeBelow = rect.top < 110;
    setPos({
      left,
      top: placeBelow ? rect.bottom + 8 : rect.top - 8,
      placement: placeBelow ? "bottom" : "top",
    });
  }, []);

  useLayoutEffect(() => {
    if (mounted) updatePos();
  }, [mounted, open, updatePos]);

  useEffect(() => {
    if (!open) return;
    const closeAll = () => {
      setPinned(false);
      setHovered(false);
    };
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) closeAll();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeAll();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", updatePos, true);
    window.addEventListener("resize", updatePos);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", updatePos, true);
      window.removeEventListener("resize", updatePos);
    };
  }, [open, updatePos]);

  return (
    <span
      ref={wrapRef}
      className={clsx("relative inline-flex items-center align-middle", className)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? tipId : undefined}
        onFocus={() => setHovered(true)}
        onBlur={() => setHovered(false)}
        onClick={(e) => {
          e.stopPropagation();
          setPinned((v) => !v);
        }}
        className="pressable inline-flex h-5 w-5 items-center justify-center rounded-full text-mutedSoft hover:text-accent focus-visible:text-accent"
      >
        <HelpCircle className="h-3.5 w-3.5" aria-hidden />
      </button>
      {mounted && pos && typeof document !== "undefined"
        ? createPortal(
            <span
              id={tipId}
              role="tooltip"
              style={{
                left: pos.left,
                top: pos.top,
                transform:
                  pos.placement === "top"
                    ? state === "open"
                      ? "translate3d(0, -100%, 0)"
                      : "translate3d(0, calc(-100% + 4px), 0)"
                    : state === "open"
                      ? "translate3d(0, 0, 0)"
                      : "translate3d(0, -4px, 0)",
              }}
              className={clsx(
                "glass-card-dense pointer-events-none fixed z-[90] w-56 rounded-[11px] px-3 py-2 text-left text-micro font-normal leading-relaxed text-ink shadow-raised",
                "transition-[transform,opacity] duration-fast ease-out-expo",
                state === "open" ? "opacity-100" : "opacity-0",
              )}
            >
              {text}
            </span>,
            document.body,
          )
        : null}
    </span>
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 4. MotionTabs — Measured GPU Sliding Indicator (Pill / Frosted / Underline)
 * ────────────────────────────────────────────────────────────────────────── */

export type MotionTabItem<T extends string> = {
  id: T;
  label: ReactNode;
  icon?: ReactNode;
  badge?: number | string | null;
  badgeTone?: "neutral" | "danger" | "accent";
};

function stableMotionTabsId(ariaLabel: string | undefined, items: MotionTabItem<string>[]): string {
  const source = `${ariaLabel || "tabs"}|${items.map((item) => item.id).join("|")}`;
  let hash = 2166136261;
  for (let index = 0; index < source.length; index += 1) {
    hash ^= source.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `tabs-${(hash >>> 0).toString(36)}`;
}

export function MotionTabs<T extends string>({
  items,
  value,
  onChange,
  size = "sm",
  variant = "pill",
  underlineSurface = false,
  className,
  ariaLabel,
  panelIdPrefix,
}: {
  items: MotionTabItem<T>[];
  value: T;
  onChange: (next: T) => void;
  size?: "xs" | "sm" | "md";
  variant?: "pill" | "frosted" | "underline";
  /** underline 变体的选中页签是否带浅色底（设计原图 04 策略中心的页签样式），默认只显示下划线。 */
  underlineSurface?: boolean;
  className?: string;
  ariaLabel?: string;
  panelIdPrefix?: string;
}) {
  // React useId values can differ when a Suspense boundary resolves into a different
  // client tree shape. These ids are only accessibility wiring, so derive them from
  // the visible tab contract to keep server and client markup identical.
  const tabGroupId = panelIdPrefix || stableMotionTabsId(ariaLabel, items);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const itemRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const hasMeasuredRef = useRef(false);
  const [indicator, setIndicator] = useState<{
    x: number;
    y: number;
    w: number;
    h: number;
    ready: boolean;
    animate: boolean;
  }>({ x: 0, y: 0, w: 0, h: 0, ready: false, animate: false });

  const measure = useCallback(
    (animate: boolean) => {
      const el = itemRefs.current[value];
      if (!el) return;
      const x = el.offsetLeft;
      const y = el.offsetTop;
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      setIndicator((prev) => {
        if (prev.ready && prev.x === x && prev.y === y && prev.w === w && prev.h === h) {
          return prev;
        }
        return { x, y, w, h, ready: true, animate: animate && hasMeasuredRef.current };
      });
      hasMeasuredRef.current = true;
    },
    [value],
  );

  const itemsKey = useMemo(
    () =>
      items
        .map((it) => `${it.id}:${typeof it.badge === "string" || typeof it.badge === "number" ? it.badge : ""}`)
        .join("|"),
    [items],
  );

  useLayoutEffect(() => {
    measure(true);
  }, [measure, itemsKey]);

  useEffect(() => {
    const node = containerRef.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measure(false));
    ro.observe(node);
    return () => ro.disconnect();
  }, [measure]);

  const handleTabKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLButtonElement>, currentIdx: number) => {
      if (!items.length) return;
      let nextIdx = -1;
      if (e.key === "ArrowRight") {
        nextIdx = (currentIdx + 1) % items.length;
      } else if (e.key === "ArrowLeft") {
        nextIdx = (currentIdx - 1 + items.length) % items.length;
      } else if (e.key === "Home") {
        nextIdx = 0;
      } else if (e.key === "End") {
        nextIdx = items.length - 1;
      }
      if (nextIdx >= 0) {
        e.preventDefault();
        const target = items[nextIdx];
        if (target) {
          onChange(target.id);
          itemRefs.current[target.id]?.focus();
        }
      }
    },
    [items, onChange],
  );

  const padCls =
    size === "xs"
      ? "px-2.5 py-1 text-nano min-h-[30px]"
      : size === "md"
        ? "px-3.5 py-2 text-label min-h-[40px] sm:min-h-[36px]"
        : "px-3 py-1.5 text-micro min-h-[34px]";

  if (variant === "underline") {
    return (
      <div
        ref={containerRef}
        role="tablist"
        aria-label={ariaLabel}
        className={clsx("relative flex items-center gap-1 overflow-x-auto border-b border-line", className)}
      >
        {indicator.ready ? (
          <span
            aria-hidden
            style={{
              width: indicator.w,
              transform: `translate3d(${indicator.x}px, 0, 0)`,
            }}
            className={clsx(
              "pointer-events-none absolute bottom-0 left-0 h-[2.5px] rounded-full bg-gradient-to-r from-[#26C9BF] to-[#165EC4] will-change-transform",
              indicator.animate && "transition-[transform,width] duration-normal ease-spring",
            )}
          />
        ) : null}
        {items.map((it, idx) => {
          const active = it.id === value;
          return (
            <button
              key={it.id}
              id={`${tabGroupId}-tab-${it.id}`}
              aria-controls={panelIdPrefix ? `${panelIdPrefix}-${it.id}` : undefined}
              ref={(el) => {
                itemRefs.current[it.id] = el;
              }}
              type="button"
              role="tab"
              aria-selected={active}
              tabIndex={active ? 0 : -1}
              onKeyDown={(e) => handleTabKeyDown(e, idx)}
              onClick={() => onChange(it.id)}
              className={clsx(
                "pressable relative z-10 inline-flex min-h-[44px] sm:min-h-[40px] shrink-0 items-center gap-1.5 whitespace-nowrap px-3 py-2.5 text-body font-medium",
                active
                  ? underlineSurface
                    ? "rounded-t-control bg-accentSoft/55 text-accentStrong"
                    : "text-accentStrong"
                  : "text-muted hover:text-ink",
              )}
            >
              {it.icon}
              <span>{it.label}</span>
              {it.badge !== undefined && it.badge !== null ? (
                <span
                  className={clsx(
                    "num rounded-pill px-1.5 py-0.5 text-nano font-semibold leading-none",
                    it.badgeTone === "danger"
                      ? "bg-negative text-onSolid"
                      : active
                        ? "bg-accentSoft text-accentStrong"
                        : "bg-panelAlt text-muted",
                  )}
                >
                  {it.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      role="tablist"
      aria-label={ariaLabel}
      className={clsx(
        "relative inline-flex max-w-full flex-wrap items-center gap-0.5 rounded-pill border border-line bg-[#E7F2FC]/85 p-0.5 shadow-[inset_0_1px_2px_rgba(50,96,150,0.08)] dark:border-line dark:bg-panelAlt/90",
        className,
      )}
    >
      {indicator.ready ? (
        <span
          aria-hidden
          style={{
            width: indicator.w,
            height: indicator.h,
            transform: `translate3d(${indicator.x}px, ${indicator.y}px, 0)`,
          }}
          className={clsx(
            "pointer-events-none absolute left-0 top-0 rounded-pill will-change-transform",
            variant === "frosted"
              ? "bg-panelSolid shadow-subcard ring-1 ring-lineStrong"
              : "bg-gradient-to-r from-[#1B6FD8] to-[#1454B0] shadow-[0_3px_10px_rgba(20,84,176,0.28)]",
            indicator.animate && "transition-[transform,width,height] duration-normal ease-spring",
          )}
        />
      ) : null}
      {items.map((it, idx) => {
        const active = it.id === value;
        return (
          <button
            key={it.id}
            id={`${tabGroupId}-tab-${it.id}`}
            aria-controls={panelIdPrefix ? `${panelIdPrefix}-${it.id}` : undefined}
            ref={(el) => {
              itemRefs.current[it.id] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onKeyDown={(e) => handleTabKeyDown(e, idx)}
            onClick={() => onChange(it.id)}
            className={clsx(
              "pressable relative z-10 inline-flex items-center gap-1.5 whitespace-nowrap rounded-pill font-medium",
              padCls,
              active
                ? variant === "frosted"
                  ? "text-accentStrong"
                  : "text-white"
                : "text-inkSoft hover:text-ink",
            )}
          >
            {it.icon}
            <span>{it.label}</span>
            {it.badge !== undefined && it.badge !== null ? (
              <span
                className={clsx(
                  "num rounded-pill px-1.5 py-0.5 text-nano font-semibold leading-none",
                  it.badgeTone === "danger"
                    ? "bg-negative text-onSolid"
                    : active && variant === "pill"
                      ? "bg-panelSolid text-accentStrong"
                      : "bg-panelSolid text-inkSoft",
                )}
              >
                {it.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 5. Collapsible — Zero-JS-Height CSS Grid Smooth Accordion / Expandable
 * ────────────────────────────────────────────────────────────────────────── */

export function Collapsible({
  open,
  children,
  className,
}: {
  open: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      aria-hidden={!open}
      className={clsx(
        "grid transition-[grid-template-rows,opacity,visibility] duration-gentle ease-out-expo",
        open
          ? "visible grid-rows-[1fr] opacity-100"
          : "invisible pointer-events-none grid-rows-[0fr] opacity-0",
        className,
      )}
    >
      <div className="min-h-0 overflow-hidden">{children}</div>
    </div>
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 6. AnimatedNumber — Smooth rAF Tabular-Nums Interpolator
 * ────────────────────────────────────────────────────────────────────────── */

export function AnimatedNumber({
  value,
  format,
  duration = 440,
  animateOnMount = false,
  className,
}: {
  value: number | null | undefined;
  format: (n: number) => string;
  duration?: number;
  animateOnMount?: boolean;
  className?: string;
}) {
  const reduced = usePrefersReducedMotion();
  const valid = value !== null && value !== undefined && Number.isFinite(value);
  const [display, setDisplay] = useState<number | null>(
    valid ? (animateOnMount && !reduced ? 0 : value) : null,
  );
  const prevRef = useRef<number | null>(valid ? (animateOnMount && !reduced ? 0 : value) : null);

  useEffect(() => {
    if (!valid) {
      setDisplay(null);
      prevRef.current = null;
      return;
    }
    const target = value as number;
    const from = prevRef.current;
    if (reduced || from === null || Math.abs(target - from) < 1e-6) {
      prevRef.current = target;
      setDisplay(target);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - t0) / duration);
      const eased = p === 1 ? 1 : 1 - Math.pow(2, -10 * p);
      const cur = from + (target - from) * eased;
      prevRef.current = cur;
      setDisplay(cur);
      if (p < 1) {
        raf = window.requestAnimationFrame(step);
      } else {
        prevRef.current = target;
      }
    };
    raf = window.requestAnimationFrame(step);
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, [value, valid, duration, reduced]);

  return <span className={clsx("num", className)}>{display === null ? "—" : format(display)}</span>;
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 7. IconSwap, ChevronToggle, MotionBar (GPU scaleX), MotionPanel
 * ────────────────────────────────────────────────────────────────────────── */

export function ChevronToggle({ open, className }: { open: boolean; className?: string }) {
  return (
    <ChevronDown
      aria-hidden
      className={clsx(
        "h-3.5 w-3.5 shrink-0 transition-transform duration-fast ease-snappy",
        open && "rotate-180",
        className,
      )}
    />
  );
}

export function IconSwap({
  active,
  onIcon,
  offIcon,
  className,
}: {
  active: boolean;
  onIcon: ReactNode;
  offIcon: ReactNode;
  className?: string;
}) {
  return (
    <span className={clsx("relative inline-flex h-4 w-4 items-center justify-center", className)} aria-hidden>
      <span
        className={clsx(
          "absolute inset-0 flex items-center justify-center transition-[transform,opacity] duration-fast ease-spring",
          active ? "scale-100 rotate-0 opacity-100" : "scale-75 -rotate-45 opacity-0",
        )}
      >
        {onIcon}
      </span>
      <span
        className={clsx(
          "absolute inset-0 flex items-center justify-center transition-[transform,opacity] duration-fast ease-spring",
          active ? "scale-75 rotate-45 opacity-0" : "scale-100 rotate-0 opacity-100",
        )}
      >
        {offIcon}
      </span>
    </span>
  );
}

export function MotionBar({
  percent,
  barClassName,
  trackClassName,
}: {
  percent: number | null | undefined;
  barClassName?: string;
  trackClassName?: string;
}) {
  const clamped = percent != null && Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
  return (
    <div className={clsx("h-2 w-full overflow-hidden rounded-full bg-[#DCEBF9] dark:bg-[#192E49]", trackClassName)}>
      <div
        className={clsx(
          "h-full w-full origin-left rounded-full transition-transform duration-data ease-out-expo will-change-transform",
          barClassName || "bg-gradient-to-r from-[#26C9BF] to-[#2486EC]",
        )}
        style={{ transform: `scaleX(${clamped / 100})` }}
      />
    </div>
  );
}

export function MotionPanel({
  panelKey,
  children,
  className,
}: {
  panelKey: string | number;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div key={panelKey} className={clsx("animate-qp-fade-up", className)}>
      {children}
    </div>
  );
}

/* ────────────────────────────────────────────────────────────────────────── *
 * 8. PriceFlash — Subtle 900ms Live Price Tick Tint (OpenStock-inspired)
 * ────────────────────────────────────────────────────────────────────────── */

export function PriceFlash({
  value,
  children,
  className,
}: {
  value: number | null | undefined;
  children: ReactNode;
  className?: string;
}) {
  const reduced = usePrefersReducedMotion();
  const prevRef = useRef<number | null>(
    typeof value === "number" && Number.isFinite(value) ? value : null,
  );
  const [flash, setFlash] = useState<{ dir: "up" | "down"; tick: number } | null>(null);

  useEffect(() => {
    if (typeof value !== "number" || !Number.isFinite(value)) return;
    const prev = prevRef.current;
    prevRef.current = value;
    if (reduced || prev === null || Math.abs(value - prev) < 1e-6) return;
    const dir = value > prev ? "up" : "down";
    setFlash((cur) => ({ dir, tick: (cur?.tick ?? 0) + 1 }));
    const timer = window.setTimeout(() => setFlash(null), 920);
    return () => window.clearTimeout(timer);
  }, [value, reduced]);

  return (
    <span
      key={flash ? `${flash.dir}-${flash.tick}` : "steady"}
      style={
        flash
          ? {
              animation: `${flash.dir === "up" ? "qp-flash-up" : "qp-flash-down"} 900ms var(--ease-out-expo) both`,
            }
          : undefined
      }
      className={clsx("inline-flex items-baseline rounded-[6px] px-0.5 -mx-0.5", className)}
    >
      {children}
    </span>
  );
}
