"use client";

import { AlertTriangle, ShieldCheck } from "lucide-react";
import clsx from "clsx";
import type { ResearchBrief } from "@/lib/api";
import { formatDateTime } from "@/components/ui";
import { evidenceCategoryZh } from "@/features/research/researchDerive";

function conclusionTone(status?: string | null): { text: string; tone: "positive" | "caution" | "negative" | "neutral" } {
  if (status === "YES_PRIORITY") return { text: "重点跟踪", tone: "positive" };
  if (status === "YES_WATCH") return { text: "观察", tone: "positive" };
  if (status === "PAUSE_HIGH_RISK") return { text: "暂缓 · 高风险", tone: "negative" };
  if (status === "INSUFFICIENT_DATA") return { text: "证据不足", tone: "caution" };
  return { text: "待评估", tone: "neutral" };
}

/**
 * 区域「核心结论」——参考图首屏左上角：一句话结论优先，附来源与时间。
 * 结论文字、判定标签、时间全部取后端 research 简报，不做二次改写。
 */
export function ResearchCoreConclusion({
  brief,
  loading,
  errorMessage,
  onRetry,
}: {
  brief: ResearchBrief | null;
  loading: boolean;
  errorMessage: string | null;
  onRetry?: () => void;
}) {
  const exec = brief?.executive_summary;
  const tone = conclusionTone(exec?.worth_continuing_status);

  const source = (() => {
    const evidences = Array.isArray(brief?.evidences) ? brief.evidences : [];
    if (evidences.length === 0) return null;
    const categories: string[] = [];
    evidences.forEach((ev) => {
      const zh = evidenceCategoryZh(ev.category);
      if (!categories.includes(zh)) categories.push(zh);
    });
    return {
      short: `研究来源：${brief?.generation_mode === "llm_synthesized" ? "AI 证据链综合" : "确定性证据链"} · ${evidences.length} 条证据`,
      full: `研究来源：${brief?.generation_mode === "llm_synthesized" ? "AI 证据链综合" : "确定性证据链简报"}（${categories.join("、")}）`,
    };
  })();

  const toneStyles: Record<string, string> = {
    positive: "bg-positiveSoft text-positive",
    caution: "bg-cautionSoft text-caution",
    negative: "bg-negativeSoft text-negative",
    neutral: "bg-panelAlt text-inkSoft",
  };

  return (
    <section
      data-design-region="核心结论"
      aria-label="核心结论"
      className="glass-card min-w-0 p-2"
    >
      {loading && !brief ? (
        <div className="flex min-h-[64px] items-center gap-3">
          <div className="glacier-skeleton h-12 w-[132px] rounded-subcard" />
          <div className="min-w-0 flex-1 space-y-2">
            <div className="glacier-skeleton h-4 w-full rounded-control" />
            <div className="glacier-skeleton h-3 w-3/4 rounded-control" />
          </div>
        </div>
      ) : errorMessage && !brief ? (
        <div className="flex min-h-[64px] flex-wrap items-center gap-2 text-micro text-negative">
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
          <span>核心结论不可用：{errorMessage}</span>
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="pressable rounded-pill border border-negative/40 px-2 py-0.5 text-nano font-medium text-negative hover:bg-negativeSoft"
            >
              重试
            </button>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-col gap-2 lg:flex-row lg:items-stretch">
          <div className="flex w-full shrink-0 flex-col items-center justify-center rounded-subcard bg-positiveSoft/70 px-3 py-1.5 lg:w-[124px]">
            <span className="text-nano font-medium text-positive">核心结论</span>
            <span className="mt-0.5 text-[17px] font-bold leading-6 text-positive">{tone.text}</span>
          </div>

          <div className="min-w-0 flex-1">
            <p className="line-clamp-4 text-body font-semibold leading-6 text-ink sm:line-clamp-3 xl:line-clamp-2" title={exec?.one_line_conclusion || undefined}>
              {exec?.one_line_conclusion || "后端未返回一句话结论（研究简报字段缺失），不展示推测内容。"}
            </p>

            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-nano">
              {source ? (
                <span
                  className="inline-flex min-w-0 max-w-[62%] items-center gap-1 rounded-control bg-accentSoft px-1.5 py-0.5 text-accentStrong"
                  title={source.full}
                >
                  <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden />
                  <span className="truncate">{source.short}</span>
                </span>
              ) : null}
              <span className="num text-muted">
                {brief?.generated_at ? `更新时间：${formatDateTime(brief.generated_at)}` : "更新时间：不可用"}
              </span>
              <span
                className={clsx(
                  "rounded-pill px-1.5 py-0.5 font-medium",
                  toneStyles[tone.tone] || toneStyles.neutral,
                )}
                title={exec?.worth_continuing_reason_zh || undefined}
              >
                {exec?.worth_continuing_label_zh || tone.text}
              </span>
            </div>
          </div>
        </div>
      )}

      {brief?.risk_lock?.active ? (
        <div className="mt-3 flex flex-wrap items-center gap-1.5 rounded-control border border-negative/35 bg-negativeSoft px-2.5 py-1.5 text-micro text-negative">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="font-semibold">硬风控锁定生效：</span>
          <span>{(brief.risk_lock.reasons || []).join("；") || "后端标记风控锁定但未返回原因"}</span>
        </div>
      ) : null}
    </section>
  );
}
