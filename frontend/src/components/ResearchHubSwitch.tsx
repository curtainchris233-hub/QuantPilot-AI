"use client";

import Link from "next/link";
import clsx from "clsx";
import { BookOpenText, Compass, Sparkles } from "lucide-react";
import { RESEARCH_HUB_TABS, type ResearchHubTab } from "@/lib/navigation";

const TAB_ICONS: Record<ResearchHubTab["id"], typeof Compass> = {
  quant: Compass,
  research: BookOpenText,
  ml_5y: Sparkles,
};

function buildHref(tab: ResearchHubTab, symbol?: string): string {
  const clean = (symbol || "").trim().toUpperCase();
  if (!clean) return tab.href;
  const sep = tab.href.includes("?") ? "&" : "?";
  return `${tab.href}${sep}symbol=${encodeURIComponent(clean)}`;
}

/**
 * Unified top-level hub switcher for「投研分析」(/predictions & /research),
 * preserving the active symbol seamlessly when moving between Quant, AI Brief, and 5Y Probability views.
 */
export function ResearchHubSwitch({
  active,
  symbol,
  onSelectLocalTab,
}: {
  active: ResearchHubTab["id"];
  symbol?: string;
  /** Optional in-page handler when staying on /predictions (switching quant <-> ml_5y without full nav). */
  onSelectLocalTab?: (id: "quant" | "ml_5y") => void;
}) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-2"
      data-testid="research-hub-switcher"
    >
      <nav
        aria-label="投研分析视角切换"
        className="inline-flex flex-wrap items-center gap-1 rounded-[14px] border border-line bg-panelAlt/90 p-1 shadow-subcard backdrop-blur-sm"
      >
        {RESEARCH_HUB_TABS.map((tab) => {
          const isCurrent = tab.id === active;
          const Icon = TAB_ICONS[tab.id];
          const canHandleLocally =
            onSelectLocalTab != null && (tab.id === "quant" || tab.id === "ml_5y");

          const className = clsx(
            "pressable inline-flex min-h-[36px] items-center gap-1.5 rounded-[10px] px-3 py-1.5 text-micro font-medium transition-colors duration-fast",
            isCurrent
              ? "bg-gradient-to-r from-[#45B9F5] to-[#2474E9] text-white shadow-cta"
              : "text-inkSoft hover:bg-panelSolid/80 hover:text-ink",
          );

          if (canHandleLocally) {
            return (
              <button
                key={tab.id}
                type="button"
                aria-current={isCurrent ? "page" : undefined}
                onClick={() => onSelectLocalTab(tab.id as "quant" | "ml_5y")}
                title={tab.desc}
                className={className}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
                <span>{tab.label}</span>
              </button>
            );
          }

          return (
            <Link
              key={tab.id}
              href={buildHref(tab, symbol)}
              aria-current={isCurrent ? "page" : undefined}
              title={tab.desc}
              className={className}
            >
              <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>{tab.label}</span>
            </Link>
          );
        })}
      </nav>
      {symbol ? (
        <span className="text-nano text-muted">
          当前标的：<strong className="num text-ink">{symbol.toUpperCase()}</strong>（三视角联动）
        </span>
      ) : null}
    </div>
  );
}
