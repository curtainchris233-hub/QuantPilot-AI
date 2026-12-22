import React from "react";
import { SegmentedControl } from "@/components/SegmentedControl";
import type { StrategyStudioMode } from "./strategy/strategyComparison";
import { StrategyLibrary } from "./strategy/StrategyLibrary";
import { ComparisonMatrix } from "./strategy/ComparisonMatrix";
import { FactorLab } from "./strategy/FactorLab";
import { StrategyEditor } from "./strategy/StrategyEditor";
import { BacktestResults } from "./strategy/BacktestResults";
import { PlateauPanel } from "./strategy/PlateauPanel";
import { VerificationPanel } from "./strategy/VerificationPanel";
import { HorizonTable } from "./strategy/HorizonTable";
import { MortalityDialog } from "./strategy/MortalityDialog";
import { useStrategyStudio } from "./strategy/useStrategyStudio";
import "./hero2.css";

export {
  type CanonicalFactorOption,
  CANONICAL_FACTOR_OPTIONS,
  toggleFactorSelection,
  isSurvivorshipBiased,
  isVifCollinearityBlocked,
  formatFactorDecaySummary,
} from "./strategy/factorAnalysis";
export { MORTALITY_REASON_CODE_OPTIONS } from "./strategy/MortalityDialog";
export { NL_STRATEGY_PRESETS, type WorkshopDraft, buildStrategySpecYaml } from "./strategy/workshopDraft";
export {
  type PlateauCellTone,
  classifyPlateauCellTone,
  formatPlateauVerdictZh,
  formatTwelveStageStatusZh,
  summarizeTwelveStageBadge,
  computeAnnualizedCagrPct,
} from "./strategy/strategyVerification";
export {
  type VerdictDisplayMeta,
  formatVerdictMeta,
  VALIDATION_BADGE_LABELS,
  toggleCompareSelection,
} from "./strategy/strategyComparison";

export const StrategyPage: React.FC = () => {
  const {
    mode,
    setMode,
    registry,
    registryQuery,
    tableStrategies,
    counts,
    mortalityOpen,
    library,
    comparison,
    factors,
    editor,
    results,
    plateau,
    verification,
    horizons,
    mortality,
  } = useStrategyStudio();

  return (
    <section className="ws-view-active" aria-label="策略库">
      <div className="editorial-wrap-wide">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">策略库</h1>
            <p className="masthead-sub">
              <span>
                {registry?.core_family_count ?? 6} 大策略家族 · 当前{" "}
                <strong>{registry?.validated_label || "0/6 通过样本外门禁"}</strong>
                {tableStrategies.length > 0
                  ? ` · ${counts.watch} 观察 · ${counts.demote} 降权 · ${counts.retired} 淘汰`
                  : ""}
              </span>
              {registryQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>
          <SegmentedControl<StrategyStudioMode>
            ariaLabel="策略库模式切换"
            value={mode}
            onChange={setMode}
            options={[
              { value: "compare", label: "策略对比库" },
              { value: "workshop", label: "策略工坊与回测" },
              { value: "factor-lab", label: "因子实验室" },
            ]}
          />
        </div>

        {mode === "compare" ? (
          <>
            <StrategyLibrary {...library} />
            <ComparisonMatrix {...comparison} />
          </>
        ) : mode === "factor-lab" ? (
          <FactorLab {...factors} />
        ) : (
          <div className="workshop-grid">
            <StrategyEditor {...editor} />
            <div className="surface-card">
              <BacktestResults {...results} />
              <PlateauPanel {...plateau} />
              <VerificationPanel {...verification} />
              <HorizonTable {...horizons} />
            </div>
          </div>
        )}
      </div>

      {mortalityOpen ? <MortalityDialog {...mortality} /> : null}
    </section>
  );
};

export default StrategyPage;
