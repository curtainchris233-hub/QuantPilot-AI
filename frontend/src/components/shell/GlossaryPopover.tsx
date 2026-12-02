"use client";

import clsx from "clsx";
import { X } from "lucide-react";
import { INVESTOR_GLOSSARY } from "@/lib/navigation";

export function GlossaryPopover({
  mounted,
  state,
  onClose,
}: {
  mounted: boolean;
  state: "open" | "entering" | "exiting" | "closed";
  onClose: () => void;
}) {
  if (!mounted) return null;

  return (
    <div
      role="dialog"
      aria-label="常用投资与风控术语速查"
      className={clsx(
        "glass-card-dense absolute right-0 top-11 z-50 w-[min(410px,calc(100vw-24px))] origin-top-right overflow-hidden shadow-raised",
        "transition-[transform,opacity] duration-fast ease-out-expo",
        state === "open"
          ? "translate-y-0 scale-100 opacity-100"
          : "-translate-y-1.5 scale-[0.96] opacity-0",
      )}
    >
      <div className="flex items-center justify-between border-b border-line px-3.5 py-2.5">
        <div>
          <div className="text-label font-semibold text-ink">常用术语与风控边界速查</div>
          <div className="text-[10.5px] text-muted">用大白话讲清每个指标的含义与使用边界</div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭术语速查"
          className="pressable rounded-full p-1 text-muted hover:bg-panelAlt hover:text-ink"
        >
          <X className="h-3.5 w-3.5" aria-hidden />
        </button>
      </div>
      <div className="max-h-[400px] space-y-2 overflow-y-auto p-3">
        {INVESTOR_GLOSSARY.map((g) => (
          <div
            key={g.term}
            className="rounded-subcard border border-line/80 bg-panelAlt/75 px-3 py-2 text-micro"
          >
            <div className="font-semibold text-ink">{g.term}</div>
            <p className="mt-0.5 leading-relaxed text-inkSoft">{g.summary}</p>
            <p className="mt-1 text-[10.5px] text-muted">风险边界：{g.boundary}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
