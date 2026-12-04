"use client";

import type { ReactNode } from "react";
import { ResearchHubSwitch } from "@/components/ResearchHubSwitch";
import type { ResearchHubTab } from "@/lib/navigation";

/**
 * 投研分析统一页头（03 参考图第一行）：
 * 第一行：标题 + 数据状态徽标 + 三视图下划线页签（页签紧跟标题，切换视图时不跳动），
 * 第二行：视图副标题（可选），右侧为本视图的真实动作区。
 * 页签语义与 URL 由 ResearchHubSwitch 负责，本组件只管排版。
 */
export function ResearchPageHeader({
  activeTab,
  symbol,
  title,
  badge,
  subtitle,
  actions,
  onSelectTab,
}: {
  activeTab: ResearchHubTab["id"];
  symbol?: string;
  title: string;
  badge?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  onSelectTab?: (id: ResearchHubTab["id"]) => void;
}) {
  return (
    <div
      className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-0.5"
      data-testid="research-page-header"
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-9 gap-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-[24px] font-bold leading-8 tracking-tight text-ink">{title}</h1>
            {badge}
          </div>
          <ResearchHubSwitch active={activeTab} symbol={symbol} onSelectLocalTab={onSelectTab} />
        </div>
        {subtitle ? <p className="mt-0.5 max-w-[860px] text-nano leading-5 text-muted">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-1.5">{actions}</div> : null}
    </div>
  );
}
