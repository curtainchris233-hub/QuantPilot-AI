"use client";

import { useState } from "react";
import { Button, Card, CardHeader, Pill } from "@/components/ui";
import { DirectionScorecardPanel } from "@/components/DirectionScorecardPanel";
import { useTrendWorkbenchState } from "@/features/trend/useTrendWorkbenchState";
import { TrendPlanDrawer, TrendScorecardDrawer } from "@/features/trend/TrendPanels";

function StockReplayScorecardInner() {
  const tw = useTrendWorkbenchState();
  return (
    <div className="space-y-2.5 border-t border-line px-4 py-3 text-micro">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone={tw.isReplayActive ? "caution" : "accent"}>
            {tw.isReplayActive ? "防泄密复盘模式 · 锁定下单" : "多周期结构实时模式"}
          </Pill>
          <span className="text-muted">
            标的 {tw.symbol} · 周期 {tw.interval}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => tw.setPlanDrawerOpen(true)}>
            结构交易计划
          </Button>
          <Button size="sm" variant="secondary" onClick={() => tw.setScorecardDrawerOpen(true)}>
            方向记分卡
          </Button>
        </div>
      </div>

      <TrendPlanDrawer tw={tw} />
      <TrendScorecardDrawer tw={tw} ScorecardPanel={DirectionScorecardPanel} />
    </div>
  );
}

/**
 * 保留原 `/trend` 页面的防泄密历史复盘、结构交易计划（复盘期锁单）与方向记分卡能力，
 * 在统一个股研究 `/stock/[symbol]` 的「量化分析」页签按需展开，不增加默认加载负担。
 */
export function StockReplayScorecardPanel({ symbol }: { symbol: string }) {
  const [open, setOpen] = useState(false);

  return (
    <Card className="min-w-0">
      <CardHeader
        className="!px-3.5 !pb-2 !pt-3"
        title="多周期复盘与方向记分卡"
        description={`展开 ${symbol} 的结构交易计划（复盘期自动锁定委托）与 12 根 K 线方向记分卡。`}
        aside={
          <Button size="sm" variant="secondary" onClick={() => setOpen((v) => !v)}>
            {open ? "收起复盘抽屉" : "展开复盘与记分卡"}
          </Button>
        }
      />
      {open ? <StockReplayScorecardInner /> : null}
    </Card>
  );
}
