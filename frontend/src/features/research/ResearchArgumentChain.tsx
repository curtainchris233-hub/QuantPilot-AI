"use client";

import { useState } from "react";
import clsx from "clsx";
import { AlertTriangle, BarChart3, ChevronDown, Layers, TrendingUp } from "lucide-react";
import type { ArgumentGroup, ArgumentGroupId } from "@/features/research/researchDerive";

const GROUP_ICON: Record<ArgumentGroupId, typeof BarChart3> = {
  fundamental: BarChart3,
  technical: TrendingUp,
  flow_event: Layers,
  risk: AlertTriangle,
};

const VERDICT_STYLE: Record<"positive" | "neutral" | "negative", string> = {
  positive: "bg-positiveSoft text-positive",
  neutral: "bg-panelAlt text-inkSoft",
  negative: "bg-negativeSoft text-negative",
};

/**
 * 区域「投资论证（证据链）」——参考图首屏左侧主体：
 * 基本面 / 技术面 / 资金与事件 / 主要风险四行论证，左列图标+判定徽标+证据编号，右列论据。
 * 首屏只放每组前 3 条（单条最多两行），完整原文在下方「分维度结构化分析」中原样保留。
 */
export function ResearchArgumentChain({
  groups,
  loading,
  onFocusEvidence,
  activeEvidence,
}: {
  groups: ArgumentGroup[];
  loading: boolean;
  onFocusEvidence?: (id: string) => void;
  activeEvidence?: string | null;
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  return (
    <section data-design-region="投资论证" aria-label="投资论证" className="glass-card min-w-0">
      <div className="px-3.5 pb-0.5 pt-1.5">
        <h2 className="text-[15px] font-semibold tracking-tight text-ink">投资论证（证据链）</h2>
      </div>

      {loading ? (
        <div className="space-y-1.5 px-3.5 pb-3">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div key={idx} className="glacier-skeleton h-12 w-full rounded-subcard" />
          ))}
        </div>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {groups.map((group) => {
            const Icon = GROUP_ICON[group.id];
            const isRisk = group.id === "risk";
            const isOpen = Boolean(expanded[group.id]);
            const visible = isOpen ? group.points : group.points.slice(0, 3);
            const hiddenCount = Math.max(0, group.points.length - 3);

            return (
              <li
                key={group.id}
                className="grid grid-cols-1 gap-x-3.5 gap-y-0.5 px-3.5 py-0.5 md:grid-cols-[176px_minmax(0,1fr)] md:items-start"
              >
                <div className="flex min-w-0 flex-col gap-1">
                  <div className="flex items-center gap-2">
                    <span
                      className={clsx(
                        "flex h-8 w-8 shrink-0 items-center justify-center rounded-subcard",
                        isRisk ? "bg-negativeSoft text-negative" : "bg-accentSoft text-accent",
                      )}
                      aria-hidden
                    >
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className={clsx("text-body font-semibold", isRisk ? "text-negative" : "text-ink")}>
                      {group.title}
                    </span>
                    {group.verdict ? (
                      <span
                        title={group.verdict.basis}
                        className={clsx(
                          "rounded-pill px-1.5 py-0.5 text-[11px] font-medium",
                          VERDICT_STYLE[group.verdict.tone],
                        )}
                      >
                        {group.verdict.text}
                      </span>
                    ) : null}
                  </div>
                  {group.evidenceIds.length > 0 || hiddenCount > 0 ? (
                    <div className="flex flex-wrap items-center gap-1">
                      {group.evidenceIds.map((id) => (
                        <button
                          key={id}
                          type="button"
                          onClick={() => onFocusEvidence?.(id)}
                          aria-pressed={activeEvidence === id}
                          title={`定位证据 ${id} 的来源与时间`}
                          className={clsx(
                            "pressable num rounded border px-1 py-px text-[10.5px] font-semibold leading-4 transition-colors duration-fast",
                            activeEvidence === id
                              ? "border-accent bg-accent text-onAccent"
                              : "border-line bg-panelAlt text-accent hover:border-accent",
                          )}
                        >
                          {id}
                        </button>
                      ))}
                      {hiddenCount > 0 ? (
                        <button
                          type="button"
                          onClick={() => setExpanded((prev) => ({ ...prev, [group.id]: !isOpen }))}
                          aria-expanded={isOpen}
                          title={isOpen ? "收起多余论据" : `展开该组全部 ${group.total} 条论据`}
                          className="pressable inline-flex items-center gap-0.5 rounded-pill px-1 text-[10.5px] font-medium leading-4 text-accent hover:underline"
                        >
                          {isOpen ? "收起" : `全部 ${group.total} 条`}
                          <ChevronDown
                            className={clsx("h-2.5 w-2.5 transition-transform duration-fast", isOpen && "rotate-180")}
                            aria-hidden
                          />
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                </div>

                <div className="min-w-0">
                  {visible.length > 0 ? (
                    <ul className="space-y-0.5">
                      {visible.map((point, idx) => (
                        <li
                          key={`${group.id}-${idx}`}
                          className="flex gap-1.5 text-label leading-[19px] text-inkSoft"
                          title={point}
                        >
                          <span
                            className={clsx(
                              "mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full",
                              isRisk ? "bg-negative" : "bg-positive",
                            )}
                            aria-hidden
                          />
                          <span className={clsx("min-w-0", !isOpen && "line-clamp-3 xl:line-clamp-1")}>{point}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-label leading-[19px] text-muted">{group.emptyReason || "本次拉取无该类论据。"}</p>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
