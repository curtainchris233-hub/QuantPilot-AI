"use client";

import dynamic from "next/dynamic";
import { ShieldAlert } from "lucide-react";
import { Collapsible, ConfirmDialog } from "@/components/motion";
import { Button } from "@/components/ui";
import { useWorkbenchState } from "@/features/workbench/useWorkbenchState";
import { WorkbenchHeroAndPulse } from "@/features/workbench/WorkbenchHeroAndPulse";
import { WorkbenchLeftColumn } from "@/features/workbench/WorkbenchLeftColumn";
import { WorkbenchWatchlistColumn } from "@/features/workbench/WorkbenchWatchlistColumn";
import { WorkbenchRiskColumn } from "@/features/workbench/WorkbenchRiskColumn";

const OnboardingGuide = dynamic(
  () => import("@/components/OnboardingGuide").then((m) => m.OnboardingGuide),
  { loading: () => <div className="min-h-[44px]" /> },
);

const ShadowAutopilotCockpit = dynamic(
  () => import("@/components/ShadowAutopilotCockpit").then((m) => m.ShadowAutopilotCockpit),
  {
    loading: () => (
      <div className="glass-card min-h-[230px] p-4">
        <div className="glacier-skeleton h-5 w-52 rounded-control" />
        <div className="glacier-skeleton mt-3 h-36 w-full rounded-subcard" />
      </div>
    ),
  },
);

const ThemeRotationCard = dynamic(
  () => import("@/components/ThemeRotationCard").then((m) => m.ThemeRotationCard),
  {
    loading: () => (
      <div className="glass-card min-h-[290px] p-4">
        <div className="glacier-skeleton h-5 w-48 rounded-control" />
        <div className="glacier-skeleton mt-3 h-48 w-full rounded-subcard" />
      </div>
    ),
  },
);

const WorkbenchBottomRow = dynamic(
  () => import("@/features/workbench/WorkbenchBottomRow").then((m) => m.WorkbenchBottomRow),
  {
    loading: () => (
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12">
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
        <div className="glass-card min-h-[320px] p-4 xl:col-span-4" />
      </div>
    ),
  },
);

const TradePlanModal = dynamic(() => import("@/components/TradePlanModal"), { ssr: false });

export default function GlacierWorkbenchPage() {
  const wb = useWorkbenchState();
  const {
    canAccessPrivate,
    policy,
    activePlan,
    setActivePlan,
    groupToDelete,
    setGroupToDelete,
    deletingGroupBusy,
    confirmDeleteGroup,
    loadPortfolio,
    loadSignals,
    loadPrivateTradingMeta,
  } = wb;

  return (
    <div className="space-y-3.5">
      {/* L1 / Kill-Switch Above-the-Fold Urgent Banner */}
      <Collapsible open={Boolean(canAccessPrivate && policy?.kill_switch_active)}>
        {canAccessPrivate && policy?.kill_switch_active ? (
          <div
            role="alert"
            className="glass-card flex flex-wrap items-center justify-between gap-2 border-negative/40 bg-negativeSoft/90 px-4 py-2.5"
          >
            <div className="flex items-center gap-2 text-body font-semibold text-negative">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden />
              <span>全局 Kill-Switch 急停已激活：{policy.kill_switch_reason || "新开仓已锁定"}</span>
            </div>
            <Button size="sm" variant="danger" href="/trading?tab=risk">
              前往风控中心排查
            </Button>
          </div>
        ) : null}
      </Collapsible>

      {/* Row 1 (Above the Fold): Task Summary (7 cols) + Market Overview (5 cols) */}
      <WorkbenchHeroAndPulse wb={wb} />

      {/* Slim expandable onboarding strip */}
      <OnboardingGuide />

      {/* Row 2: Portfolio/Public Hub (5) | Score + Opps (4) | Risk + Heatmap (3) */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-12 xl:items-start">
        <WorkbenchLeftColumn wb={wb} />
        <WorkbenchWatchlistColumn wb={wb} />
        <WorkbenchRiskColumn wb={wb} />
      </div>

      {/* Row 2.2: Compact Autonomous Shadow Cockpit Summary */}
      <ShadowAutopilotCockpit mode="compact" />

      {/* Row 2.5: Multi-Horizon Theme Rotation & Breadth */}
      <ThemeRotationCard compact />

      {/* Row 3: Actionable Signals/Movers | Live News | AI Daily Highlights + Trust Strip */}
      <WorkbenchBottomRow wb={wb} />

      {/* Trade Plan Confirmation Modal */}
      <TradePlanModal
        plan={activePlan?.trade_plan ?? null}
        open={Boolean(activePlan?.trade_plan)}
        onClose={() => setActivePlan(null)}
        onExecuted={() => {
          setActivePlan(null);
          void loadPortfolio();
          void loadSignals();
          void loadPrivateTradingMeta();
        }}
      />

      <ConfirmDialog
        open={Boolean(groupToDelete)}
        tone="danger"
        title="确认删除该自选分组？"
        description={
          groupToDelete
            ? `将删除自定义分组「${groupToDelete.name}」（包含 ${groupToDelete.count} 只标的）。全部自选池中的标的记录不受影响。`
            : ""
        }
        confirmLabel="确认删除分组"
        loading={deletingGroupBusy}
        onConfirm={confirmDeleteGroup}
        onCancel={() => setGroupToDelete(null)}
      />
    </div>
  );
}
