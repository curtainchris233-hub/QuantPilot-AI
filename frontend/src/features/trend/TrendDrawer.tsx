"use client";

import { useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import clsx from "clsx";
import { X } from "lucide-react";

/**
 * 右侧抽屉：窄屏（≤1279px）承载「趋势与动量」分析列，以及结构交易计划、新变化、
 * 方向记分卡等深度内容。只做展示容器，所有内容都是真实数据与真实动作。
 */
export function TrendDrawer({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  widthClass = "sm:max-w-[430px]",
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  widthClass?: string;
}) {
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, [open, onClose]);

  if (!mounted || !open) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[90] flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label={typeof title === "string" ? title : "详情面板"}
    >
      <button
        type="button"
        aria-label="关闭面板"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-[rgba(17,24,39,0.32)] backdrop-blur-[1px]"
      />
      <div
        className={clsx(
          "relative z-10 flex h-full w-full flex-col border-l border-line bg-panelSolid shadow-2xl",
          widthClass,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-2 border-b border-line px-3.5 py-2.5">
          <div className="min-w-0">
            <h2 className="text-lead font-semibold tracking-tight text-ink">{title}</h2>
            {description ? <p className="mt-0.5 text-nano text-muted">{description}</p> : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭"
            className="pressable shrink-0 rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-3">{children}</div>
        {footer ? (
          <div className="shrink-0 border-t border-line bg-panelAlt/60 px-3.5 py-2">{footer}</div>
        ) : null}
      </div>
    </div>,
    document.body,
  );
}
