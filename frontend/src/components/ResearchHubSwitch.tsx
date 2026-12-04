"use client";

import Link from "next/link";
import clsx from "clsx";
import { RESEARCH_HUB_TABS, type ResearchHubTab } from "@/lib/navigation";

function buildHref(tab: ResearchHubTab, symbol?: string): string {
  const clean = (symbol || "").trim().toUpperCase();
  if (!clean) return tab.href;
  const sep = tab.href.includes("?") ? "&" : "?";
  return `${tab.href}${sep}symbol=${encodeURIComponent(clean)}`;
}

/**
 * Unified top-level hub switcher for「投研分析」(/predictions & /research),
 * preserving the active symbol seamlessly when moving between Quant, AI Brief, and 5Y Probability views.
 *
 * 视觉按已批准参考图（03-research.png）：纯文字下划线页签，当前项为品牌蓝文字 + 2px 下划线，
 * 不使用胶囊/图标底；切换语义、文案、URL 与 data-testid 保持原样。
 */
export function ResearchHubSwitch({
  active,
  symbol,
  onSelectLocalTab,
}: {
  active: ResearchHubTab["id"];
  symbol?: string;
  /** Optional in-page handler when staying on /predictions (switching quant <-> research <-> ml_5y without full nav). */
  onSelectLocalTab?: (id: ResearchHubTab["id"]) => void;
}) {
  const tabClass = (isCurrent: boolean) =>
    clsx(
      "pressable relative inline-flex min-h-[32px] items-center whitespace-nowrap pb-2 pt-1 text-[15px] font-medium leading-6 transition-colors duration-fast",
      "after:absolute after:inset-x-0 after:-bottom-px after:h-[2px] after:rounded-full after:transition-colors",
      isCurrent
        ? "text-accentStrong after:bg-accent"
        : "text-inkSoft after:bg-transparent hover:text-ink hover:after:bg-lineStrong",
    );

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="research-hub-switcher">
      <nav
        aria-label="投研分析视角切换"
        className="flex flex-wrap items-center gap-x-7 border-b border-transparent"
      >
        {RESEARCH_HUB_TABS.map((tab) => {
          const isCurrent = tab.id === active;
          const canHandleLocally = onSelectLocalTab != null;

          if (canHandleLocally) {
            return (
              <button
                key={tab.id}
                type="button"
                aria-current={isCurrent ? "page" : undefined}
                onClick={() => onSelectLocalTab(tab.id)}
                title={tab.desc}
                data-design-tab={tab.id}
                className={tabClass(isCurrent)}
              >
                {tab.label}
              </button>
            );
          }

          return (
            <Link
              key={tab.id}
              href={buildHref(tab, symbol)}
              aria-current={isCurrent ? "page" : undefined}
              title={tab.desc}
              data-design-tab={tab.id}
              className={tabClass(isCurrent)}
            >
              {tab.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
