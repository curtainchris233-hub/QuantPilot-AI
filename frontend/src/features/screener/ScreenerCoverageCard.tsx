"use client";

import { Globe2 } from "lucide-react";
import type { MarketCapabilityRow } from "@/lib/api";
import { Card, CardHeader, TableWrap, Td, Th } from "@/components/ui";
import { Collapsible, ChevronToggle } from "@/components/motion";
import { CapBadge } from "./ScreenerComponents";

/**
 * 各市场数据与功能覆盖说明（原有能力，保留在首屏之下）。
 * 不支持的指标一律显示真实降级标签，不估算、不伪造。
 */
export function ScreenerCoverageCard({
  capabilities,
  open,
  onToggle,
  loading,
}: {
  capabilities: MarketCapabilityRow[];
  open: boolean;
  onToggle: () => void;
  loading: boolean;
}) {
  return (
    <Card>
      <CardHeader
        title={
          <span className="flex items-center gap-1.5 text-body">
            <Globe2 className="h-4 w-4 text-accent" aria-hidden />
            各市场数据与功能覆盖
          </span>
        }
        description="明示美股、港股、A 股与加密现货当前已支持的数据范围与边界，不支持的指标一律留空，不作估算伪造。"
        aside={
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={open}
            className="pressable inline-flex items-center gap-1 rounded-control border border-line bg-panelSolid px-3 py-1.5 text-micro font-medium text-inkSoft hover:border-accent/45 hover:text-accentStrong"
          >
            <ChevronToggle open={open} />
            {open ? "收起明细" : "展开明细"}
          </button>
        }
      />
      <Collapsible open={open}>
        {capabilities.length === 0 ? (
          <div className="border-t border-line px-4 py-3 text-micro text-muted">
            {loading ? "正在加载跨市场能力覆盖清单…" : "后端未返回跨市场能力覆盖清单（不可用）。"}
          </div>
        ) : (
          <TableWrap minWidth="min-w-[820px]">
            <thead>
              <tr>
                <Th>市场</Th>
                <Th>行情 K 线</Th>
                <Th>财务估值</Th>
                <Th>深度研报</Th>
                <Th>5Y 预测</Th>
                <Th>真实成本回测</Th>
                <Th>模拟与影子盘</Th>
                <Th>边界说明</Th>
              </tr>
            </thead>
            <tbody>
              {capabilities.map((cap) => (
                <tr key={cap.market} className="border-t border-line/70">
                  <Td className="font-semibold text-ink">{cap.label_zh}</Td>
                  <Td><CapBadge ok={cap.quote} /></Td>
                  <Td><CapBadge ok={cap.valuation_applicable} naLabel="不适用 (N/A)" /></Td>
                  <Td><CapBadge ok={cap.research} /></Td>
                  <Td><CapBadge ok={cap.prediction_5y} /></Td>
                  <Td><CapBadge ok={cap.backtest} /></Td>
                  <Td><CapBadge ok={cap.shadow_paper} /></Td>
                  <Td className="max-w-[20rem] text-micro text-muted">{cap.notes_zh}</Td>
                </tr>
              ))}
            </tbody>
          </TableWrap>
        )}
      </Collapsible>
    </Card>
  );
}
